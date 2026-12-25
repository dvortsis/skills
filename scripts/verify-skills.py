"""Validate the Git catalog, verify local links, or export managed project copies.

Front-matter validation supports the repository's documented restricted subset
(exact `---` delimiter lines, UTF-8 with optional BOM, LF/CRLF normalized to LF,
single-line scalar properties, and one-level `metadata:` mappings). It does not
claim arbitrary full YAML compatibility.
"""
import argparse
from datetime import date
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "skills-manifest.json").read_text(encoding="utf-8"))
MARKER = ".skill-sync.json"
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
KEY_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")
SEMVER_RE = re.compile(
    r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)
ISO_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
BOOL_NULL_RE = re.compile(r"(?:true|false|null|~|yes|no|on|off)", re.IGNORECASE)
AMBIGUOUS_NUM_RE = re.compile(
    r"[+-]?(?:0x[0-9a-f_]+|0o[0-7_]+|0b[01_]+|\.inf|\.nan"
    r"|(?:\d[\d_]*(?:\.[\d_]*)?|\.\d[\d_]*)(?:e[+-]?\d[\d_]*)?"
    r"|\d[\d_]*(?::[0-5]?\d)+(?:\.[\d_]*)?)", re.IGNORECASE
)
SUPPORTED_TOP_KEYS = {"name", "description", "compatibility", "version", "metadata"}


def git(*args):
    return subprocess.check_output(["git", "-C", ROOT, *args])


def _check_string_chars(value: str, source: str, field: str) -> None:
    for ch in value:
        code = ord(ch)
        if code < 0x20 or 0x7F <= code <= 0x9F or code in (0x2028, 0x2029, 0xFFFE, 0xFFFF):
            raise ValueError(f"{source} [{field}]: control character U+{code:04X} is not allowed")
        if 0xD800 <= code <= 0xDFFF:
            raise ValueError(f"{source} [{field}]: unpaired surrogate U+{code:04X} is not allowed")


def _parse_scalar(raw: str, source: str, field: str) -> str:
    if raw == "":
        raise ValueError(f"{source} [{field}]: value must not be empty")
    if raw[0] in (" ", "\t"):
        raise ValueError(f"{source} [{field}]: unexpected leading whitespace in value")
    trimmed = raw.rstrip(" \t")
    if trimmed == "":
        raise ValueError(f"{source} [{field}]: value must not be empty")

    if trimmed.startswith('"'):
        try:
            decoded = json.loads(trimmed)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{source} [{field}]: invalid double-quoted string ({exc.msg})") from exc
        if not isinstance(decoded, str):
            raise ValueError(f"{source} [{field}]: double-quoted scalar must decode to a string")
        _check_string_chars(decoded, source, field)
        if not decoded.strip():
            raise ValueError(f"{source} [{field}]: quoted value must not be empty or whitespace-only")
        return decoded

    if trimmed.startswith("'"):
        if len(trimmed) < 2 or not trimmed.endswith("'"):
            raise ValueError(f"{source} [{field}]: unterminated single-quoted string")
        inner = trimmed[1:-1]
        # Walk inner text so escaped '' is allowed, stray single ' is rejected.
        out = []
        i = 0
        while i < len(inner):
            ch = inner[i]
            if ch == "'":
                if i + 1 < len(inner) and inner[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                raise ValueError(f"{source} [{field}]: unescaped single quote or trailing content")
            out.append(ch)
            i += 1
        decoded = "".join(out)
        _check_string_chars(decoded, source, field)
        if not decoded.strip():
            raise ValueError(f"{source} [{field}]: quoted value must not be empty or whitespace-only")
        return decoded

    if trimmed.startswith("#"):
        raise ValueError(f"{source} [{field}]: comment-only value is not allowed")
    if trimmed[0] in ("[", "{", "&", "*", "!", "|", ">", "]", "}", ",", "%", "@", "`"):
        raise ValueError(f"{source} [{field}]: unsupported YAML syntax starting with {trimmed[0]!r}")
    if BOOL_NULL_RE.fullmatch(trimmed):
        raise ValueError(f"{source} [{field}]: ambiguous boolean/null literal {trimmed!r}; quote it if intended as text")
    if re.search(r"(?:^[-?]|:)(?: |$)| #", trimmed):
        raise ValueError(f"{source} [{field}]: quote mapping, sequence or comment syntax")
    if field != "metadata.updated" and re.match(r"^\d{4}-\d\d?-\d\d?(?:$|[Tt ]\d)", trimmed):
        raise ValueError(f"{source} [{field}]: quote date and timestamp literals")
    if AMBIGUOUS_NUM_RE.fullmatch(trimmed):
        raise ValueError(f"{source} [{field}]: ambiguous numeric scalar {trimmed!r}; quote it if intended as text")
    _check_string_chars(trimmed, source, field)
    return trimmed


def parse_front_matter(text: str, source_label: str) -> dict:
    """Parse and validate the repository's restricted front-matter subset.

    Supports exact `---` delimiter lines, UTF-8 with optional BOM, LF/CRLF
    line endings, single-line scalar properties (`name`, `description`,
    `compatibility`, `version`), and one-level `metadata:` mappings with 2-space
    indentation. Rejects unsupported YAML constructs explicitly.
    """
    if text.startswith("\ufeff"):
        text = text[1:]
    if "\r" in text:
        normalized = text.replace("\r\n", "\n")
        if "\r" in normalized:
            raise ValueError(f"{source_label}: lone CR line ending is not allowed")
        text = normalized

    lines = text.split("\n")
    if not lines or lines[0] != "---":
        raise ValueError(f"{source_label}: missing exact opening '---' front-matter delimiter")

    close_idx = None
    for idx in range(1, len(lines)):
        if lines[idx] == "---":
            close_idx = idx
            break
    if close_idx is None:
        raise ValueError(f"{source_label}: missing exact closing '---' front-matter delimiter")

    fm_lines = lines[1:close_idx]
    for number, line in enumerate(fm_lines, 2):
        _check_string_chars(line, source_label, f"line {number}")
    data: dict = {}
    i = 0
    while i < len(fm_lines):
        line = fm_lines[i]
        if not line.strip():
            i += 1
            continue
        if line.lstrip().startswith("#"):
            raise ValueError(f"{source_label} [line {i + 2}]: comments are not supported in front matter")
        if line[0] in (" ", "\t"):
            raise ValueError(f"{source_label} [line {i + 2}]: unexpected indentation")
        if "\t" in line.split(":", 1)[0]:
            raise ValueError(f"{source_label} [line {i + 2}]: tabs are not supported in front matter")
        if ":" not in line:
            raise ValueError(f"{source_label} [line {i + 2}]: expected 'key: value' mapping entry")

        key, rest = line.split(":", 1)
        if not KEY_RE.fullmatch(key):
            raise ValueError(f"{source_label} [{key}]: invalid front-matter key")
        if key not in SUPPORTED_TOP_KEYS:
            raise ValueError(f"{source_label} [{key}]: unsupported front-matter key")
        if key in data:
            raise ValueError(f"{source_label} [{key}]: duplicate top-level key")

        if key == "metadata":
            if rest.strip() != "":
                raise ValueError(f"{source_label} [metadata]: must be a one-level indented mapping")
            meta: dict[str, str] = {}
            i += 1
            while i < len(fm_lines):
                sub = fm_lines[i]
                if not sub.strip():
                    i += 1
                    continue
                if not sub.startswith("  "):
                    break
                if sub.startswith("   ") or sub.startswith("  \t"):
                    raise ValueError(f"{source_label} [metadata line {i + 2}]: invalid indentation (expected 2 spaces)")
                inner = sub[2:]
                if inner.startswith("- "):
                    raise ValueError(f"{source_label} [metadata line {i + 2}]: lists are not supported")
                if ":" not in inner:
                    raise ValueError(f"{source_label} [metadata line {i + 2}]: expected 'key: value' entry")
                subkey, subrest = inner.split(":", 1)
                if not KEY_RE.fullmatch(subkey) or BOOL_NULL_RE.fullmatch(subkey):
                    raise ValueError(f"{source_label} [metadata.{subkey}]: invalid metadata key")
                if subkey in meta:
                    raise ValueError(f"{source_label} [metadata.{subkey}]: duplicate metadata key")
                if subrest == "":
                    raise ValueError(f"{source_label} [metadata.{subkey}]: value must not be empty")
                if not subrest.startswith(" "):
                    raise ValueError(f"{source_label} [metadata.{subkey}]: expected space after ':'")
                val = _parse_scalar(
                    subrest[1:],
                    source_label,
                    f"metadata.{subkey}",
                )
                meta[subkey] = val
                i += 1
            if not meta:
                raise ValueError(f"{source_label} [metadata]: mapping must not be empty")
            data["metadata"] = meta
            continue

        if rest == "":
            raise ValueError(f"{source_label} [{key}]: value must not be empty")
        if not rest.startswith(" "):
            raise ValueError(f"{source_label} [{key}]: expected space after ':'")
        val = _parse_scalar(
            rest[1:],
            source_label,
            key,
        )
        data[key] = val
        i += 1

    name = data.get("name")
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError(f"{source_label} [name]: required and must match {NAME.pattern}")

    description = data.get("description")
    if not isinstance(description, str) or not description.strip():
        raise ValueError(f"{source_label} [description]: required non-empty string")
    if not any(ch.isalnum() for ch in description):
        raise ValueError(f"{source_label} [description]: must contain human-readable text")

    if "compatibility" in data and not any(ch.isalnum() for ch in data["compatibility"]):
        raise ValueError(f"{source_label} [compatibility]: expected readable requirements")
    meta = data.get("metadata", {})
    for field, value in (("version", data.get("version")), ("metadata.version", meta.get("version"))):
        if value is not None and not SEMVER_RE.fullmatch(value):
            raise ValueError(f"{source_label} [{field}]: expected major.minor.patch with optional suffix")
    if "updated" in meta:
        try:
            if not ISO_DATE_RE.fullmatch(meta["updated"]):
                raise ValueError
            date.fromisoformat(meta["updated"])
        except ValueError as exc:
            raise ValueError(f"{source_label} [metadata.updated]: expected valid YYYY-MM-DD") from exc

    return data


def _parse_ls_files_stage(output: bytes) -> list[tuple[str, str]]:
    """Return list of (git_mode, posix_path) from `git ls-files -s -z`."""
    entries = []
    for raw in output.split(b"\0"):
        if not raw:
            continue
        meta, path_bytes = raw.split(b"\t", 1)
        mode = meta.split(b" ", 1)[0].decode("ascii")
        entries.append((mode, path_bytes.decode("utf-8")))
    return entries


def _validate_skill_entries(
    collection: str,
    rel_paths: list[str],
    seen_skills: dict,
    local_only: set[str],
    root: Path,
) -> None:
    if not rel_paths:
        raise ValueError(f"No skills in {collection}")
    col_path = Path(collection)
    skill_files: dict[str, list[Path]] = {}
    for rel_str in rel_paths:
        rel = Path(rel_str)
        try:
            inside = rel.relative_to(col_path)
        except ValueError as exc:
            raise ValueError(f"Unexpected path outside collection {collection}: {rel_str}") from exc
        if len(inside.parts) < 2:
            raise ValueError(f"Unexpected top-level file in collection {collection}: {rel_str}")
        skill_name = inside.parts[0]
        if not NAME.fullmatch(skill_name):
            raise ValueError(f"Invalid skill directory name in {collection}: {skill_name}")
        skill_files.setdefault(skill_name, []).append(inside)

    for skill_name in sorted(skill_files):
        entries = skill_files[skill_name]
        if not any(entry.as_posix() == f"{skill_name}/SKILL.md" for entry in entries):
            raise ValueError(f"Orphan skill directory missing SKILL.md: {collection}/{skill_name}")
        if skill_name in seen_skills:
            raise ValueError(f"Duplicate skill name across collections: {skill_name}")
        if skill_name in local_only:
            raise ValueError(f"Git-managed skill collides with localOnly: {skill_name}")

        folder = col_path / skill_name
        source = root / folder
        if linked(source) or source.resolve() != source:
            raise ValueError(f"Unsupported linked skill directory: {source}")

        skill_md = source / "SKILL.md"
        if not skill_md.is_file() or linked(skill_md) or skill_md.resolve() != skill_md:
            raise ValueError(f"Unsupported SKILL.md file: {skill_md}")
        # Universal newline translation would hide invalid lone CR delimiters.
        try:
            text = skill_md.read_bytes().decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"{skill_md} [encoding]: invalid UTF-8 at byte {exc.start}") from exc
        header = parse_front_matter(text, skill_md.as_posix())
        if header["name"] != skill_name:
            raise ValueError(
                f"{folder.as_posix()}/SKILL.md [name]: {header['name']!r} does not match directory {skill_name!r}"
            )

        files = []
        portable_paths = set()
        for inside in sorted(entries):
            rel = Path(*inside.parts[1:])
            portable_key = rel.as_posix().casefold()
            if portable_key in portable_paths or rel.name.casefold() == MARKER:
                raise ValueError(f"Reserved or colliding skill path: {source / rel}")
            portable_paths.add(portable_key)
            path = source / rel
            if linked(path) or not path.is_file() or path.resolve() != path:
                raise ValueError(f"Unsupported skill file: {path}")
            files.append(rel)
        seen_skills[skill_name] = (source, files)


def _validate_cloud_exclude(skills) -> None:
    """Check the optional list of Git-managed skills withheld from project exports."""
    if "cloudExclude" not in CONFIG:
        return
    names = CONFIG["cloudExclude"]
    if not isinstance(names, list):
        raise ValueError("cloudExclude in skills-manifest.json must be a list of skill names")
    seen = set()
    for name in names:
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise ValueError(f"Invalid cloudExclude skill name in skills-manifest.json: {name!r}")
        if name in seen:
            raise ValueError(f"Duplicate cloudExclude skill name in skills-manifest.json: {name}")
        if name not in skills:
            raise ValueError(f"Unknown cloudExclude skill in skills-manifest.json: {name}")
        seen.add(name)


def catalog(working_tree: bool = False):
    result = {}
    paths = CONFIG["collections"]
    local_names = CONFIG.get("localOnly", [])
    if not all(isinstance(name, str) and NAME.fullmatch(name) for name in local_names):
        raise ValueError("Invalid localOnly skill name in skills-manifest.json")
    local_only = set(local_names)
    if len(local_names) != len(local_only):
        raise ValueError("Duplicate localOnly skill name in skills-manifest.json")

    unmerged = git("ls-files", "-u", "-z")
    if unmerged:
        raise ValueError("Unresolved merge conflicts exist in the repository.")

    if not working_tree:
        if git("status", "--porcelain", "--untracked-files=all", "--", "skills-manifest.json", *paths):
            raise ValueError("Commit or set aside skill edits before syncing.")
        for collection in paths:
            stage_entries = _parse_ls_files_stage(git("ls-files", "-s", "-z", "--", collection))
            rel_paths = []
            for mode, rel_str in stage_entries:
                if mode == "120000":
                    raise ValueError(f"Tracked symlink is not supported in skill collections: {rel_str}")
                if mode not in {"100644", "100755"}:
                    raise ValueError(f"Unsupported Git mode {mode}: {rel_str}")
                rel_paths.append(rel_str)
            _validate_skill_entries(collection, rel_paths, result, local_only, ROOT)
        _validate_cloud_exclude(result)
        return result, []

    # Read-only working-tree candidate enumeration (never permitted for export/distribution).
    untracked_all: list[str] = []
    for collection in paths:
        stage_entries = _parse_ls_files_stage(git("ls-files", "-s", "-z", "--", collection))
        tracked_existing = []
        for mode, rel_str in stage_entries:
            full_path = ROOT / rel_str
            if not full_path.exists() and not linked(full_path):
                continue
            if mode == "120000":
                raise ValueError(f"Tracked symlink is not supported in skill collections: {rel_str}")
            if mode not in {"100644", "100755"}:
                raise ValueError(f"Unsupported Git mode {mode}: {rel_str}")
            if linked(full_path):
                raise ValueError(f"Linked path is not supported in working-tree candidate: {rel_str}")
            # Respect working-tree deletions: include only existing tracked files.
            if not full_path.is_dir():
                tracked_existing.append(rel_str)
        untracked_raw = git("ls-files", "--others", "--exclude-standard", "-z", "--", collection)
        untracked_col = [p.decode("utf-8") for p in untracked_raw.split(b"\0") if p]
        untracked_all.extend(untracked_col)
        combined = sorted(set(tracked_existing) | set(untracked_col))
        _validate_skill_entries(collection, combined, result, local_only, ROOT)
    _validate_cloud_exclude(result)
    return result, sorted(set(untracked_all))


def linked(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def verify_links(skills, profile):
    shared = profile / ".agents/skills"
    for name, (source, _) in skills.items():
        if not (shared / name).samefile(source):
            raise ValueError(f"Unexpected shared target: {name}")
    local = [name for name in CONFIG["localOnly"] if (shared / name).exists()]
    for name in list(skills) + local:
        source = shared / name
        if not (source / "SKILL.md").is_file():
            raise ValueError(f"Missing SKILL.md: {source}")
        for provider in CONFIG["providers"]:
            link = profile / provider / name
            if not link.samefile(source):
                raise ValueError(f"Unexpected provider target: {link}")
    print(f"Verified {len(skills)} Git and {len(local)} local skills in {len(CONFIG['providers'])} apps.")


def fingerprint(folder):
    hashes = {}
    for file in sorted(folder.rglob("*")):
        if linked(file):
            raise ValueError(f"Unexpected link: {file}")
        if file.is_file() and file != folder / MARKER and "__pycache__" not in file.parts:
            hashes[file.relative_to(folder).as_posix()] = hashlib.sha256(file.read_bytes()).hexdigest()
    return hashes


def _managed_fingerprint(dest):
    """Return the hashes of an intact managed copy, or None when dest does not exist."""
    if dest.resolve() != dest or linked(dest):
        raise ValueError(f"Refusing redirected destination: {dest}")
    if not dest.exists():
        return None
    marker = dest / MARKER
    actual = fingerprint(dest)
    try:
        recorded = json.loads(marker.read_text(encoding="utf-8")) if marker.is_file() else None
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Unmanaged or edited skill: {dest}") from exc
    if recorded != actual:
        raise ValueError(f"Unmanaged or edited skill: {dest}")
    return actual


def export(skills, project):
    project = project.resolve(strict=True)
    if not project.is_dir():
        raise ValueError(f"Expected project directory: {project}")
    excluded = CONFIG.get("cloudExclude", [])
    exported = {name: entry for name, entry in skills.items() if name not in excluded}
    changes = []
    removals = []
    with tempfile.TemporaryDirectory(prefix="skills-") as tmp:
        for name, (source, files) in exported.items():
            staged = Path(tmp) / name
            for rel in files:
                (staged / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source / rel, staged / rel)
            expected = {rel.as_posix(): hashlib.sha256((source / rel).read_bytes()).hexdigest()
                        for rel in files}
            if fingerprint(staged) != expected:
                raise ValueError(f"Staging verification failed: {name}")
            (staged / MARKER).write_bytes((json.dumps(expected, indent=2) + "\n").encode("utf-8"))
            for base in (".agents", ".claude"):
                dest = project / base / "skills" / name
                if _managed_fingerprint(dest) != expected:
                    changes.append((staged, dest, expected))
        for name in excluded:
            for base in (".agents", ".claude"):
                dest = project / base / "skills" / name
                if _managed_fingerprint(dest) is not None:
                    removals.append(dest)
        # Check every destination before replacing any. Keep old copies outside discovery.
        backup = project.parent / ".skill-sync-backups" / uuid.uuid4().hex
        if backup.resolve() != backup:
            raise ValueError(f"Redirected backup path: {backup}")
        completed: list[str] = []
        backed_up = False

        def back_up(dest, previous):
            nonlocal backed_up
            previous.parent.mkdir(parents=True, exist_ok=True)
            dest.rename(previous)
            if not backed_up:
                backed_up = True
                print(f"Backup directory created: {backup}", flush=True)

        def partial_failure(dest, previous, exc, restored=False):
            backup_note = (
                f"Prior copies were backed up to {backup}."
                if backed_up
                else "No prior copies were backed up (first-time installation or failure before backup)."
            )
            if restored:
                backup_note += " The failed destination's previous copy was restored."
            elif previous.exists():
                backup_note += f" The previous copy for this destination remains at {previous}."
            completed_note = ", ".join(completed) if completed else "none"
            return RuntimeError(
                f"Partial export failure at {dest}: {exc}. "
                f"Completed destinations ({len(completed)}): {completed_note}. "
                f"{backup_note} "
                "Inspect completed destinations and any backups. Fix the cause and rerun --project to skip intact copies."
            )

        for staged, dest, expected in changes:
            previous = backup / dest.relative_to(project)
            restored = False
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=dest.parent) as work:
                    incoming = Path(work) / "incoming"
                    shutil.copytree(staged, incoming)
                    if fingerprint(incoming) != expected:
                        raise ValueError(f"Copy verification failed: {dest}")
                    if dest.exists():
                        back_up(dest, previous)
                    try:
                        incoming.rename(dest)
                        completed.append(dest.relative_to(project).as_posix())
                    except OSError:
                        if previous.exists():
                            previous.rename(dest)
                            restored = True
                        raise
            except (OSError, ValueError) as exc:
                raise partial_failure(dest, previous, exc, restored) from exc
        for dest in removals:
            previous = backup / dest.relative_to(project)
            try:
                back_up(dest, previous)
                completed.append(dest.relative_to(project).as_posix())
            except OSError as exc:
                raise partial_failure(dest, previous, exc) from exc
        if backed_up:
            print(f"Previous versions saved to {backup}")
        print(f"Updated {len(changes)} of {2 * len(exported)} project skill folders.")
        if removals:
            print(f"Removed {len(removals)} excluded project skill folders.")


def _parse_checksums(path: Path) -> set[str]:
    """Return previously managed single-filename .zip entries from SHA256SUMS.txt."""
    if not path.exists() and not linked(path):
        return set()
    if linked(path) or not path.is_file():
        raise ValueError(f"Unsupported checksums file: {path}")
    managed: set[str] = set()
    for line in path.read_bytes().decode("utf-8").splitlines():
        if not line.strip():
            continue
        parts = line.split("  ", 1)
        if len(parts) != 2:
            continue
        digest, filename = parts
        if (
            len(digest) == 64
            and all(ch in "0123456789abcdef" for ch in digest)
            and filename.endswith(".zip")
            and "/" not in filename
            and "\\" not in filename
            and filename not in (".", "..")
        ):
            managed.add(filename)
    return managed


def export_zips(skills, out_dir: Path) -> None:
    if out_dir.exists() or linked(out_dir):
        if linked(out_dir):
            raise ValueError(f"Refusing redirected output directory: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    if linked(out_dir):
        raise ValueError(f"Refusing redirected output directory: {out_dir}")
    resolved = out_dir.resolve(strict=True)
    if not resolved.is_dir():
        raise ValueError(f"Expected output directory: {resolved}")

    git_modes: dict[str, str] = {}
    for collection in CONFIG["collections"]:
        for mode, rel_str in _parse_ls_files_stage(git("ls-files", "-s", "-z", "--", collection)):
            git_modes[rel_str] = mode

    checksums_path = resolved / "SHA256SUMS.txt"
    previous_zips = _parse_checksums(checksums_path)
    current_zips: set[str] = set()
    checksum_lines: list[str] = []

    for name in sorted(skills):
        source, files = skills[name]
        zip_name = f"{name}.zip"
        current_zips.add(zip_name)
        target = resolved / zip_name
        if linked(target) or (target.exists() and not target.is_file()):
            raise ValueError(f"Unsupported existing archive target: {target}")

        sorted_files = sorted(files, key=lambda p: p.as_posix())
        expected_members = [f"{name}/{rel.as_posix()}" for rel in sorted_files]
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=resolved,
                prefix=f".{name}-",
                suffix=".zip.tmp",
                delete=False,
            ) as tmp_file:
                tmp_path = Path(tmp_file.name)
            with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
                for rel in sorted_files:
                    full_path = source / rel
                    repo_rel = full_path.relative_to(ROOT).as_posix()
                    git_mode = git_modes.get(repo_rel, "100644")
                    perm = 0o755 if git_mode == "100755" else 0o644
                    info = zipfile.ZipInfo(
                        filename=f"{name}/{rel.as_posix()}",
                        date_time=(2020, 1, 1, 0, 0, 0),
                    )
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.create_system = 3
                    info.external_attr = (0o100000 | perm) << 16
                    zf.writestr(info, full_path.read_bytes(), compresslevel=9)

            with zipfile.ZipFile(tmp_path, "r") as zf:
                corrupt = zf.testzip()
                if corrupt is not None:
                    raise ValueError(f"Archive integrity check failed for {zip_name}: {corrupt}")
                if zf.namelist() != expected_members:
                    raise ValueError(f"Archive member mismatch for {zip_name}")

            digest = hashlib.sha256(tmp_path.read_bytes()).hexdigest()
            os.replace(tmp_path, target)
            tmp_path = None
            checksum_lines.append(f"{digest}  {zip_name}\n")
        finally:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    for stale_name in sorted(previous_zips - current_zips):
        stale = resolved / stale_name
        if stale.exists() and not linked(stale) and stale.is_file():
            stale.unlink()

    checksums_tmp: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=resolved,
            prefix=".SHA256SUMS-",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            checksums_tmp = Path(tmp_file.name)
            tmp_file.write("".join(checksum_lines).encode("utf-8"))
        os.replace(checksums_tmp, checksums_path)
        checksums_tmp = None
    finally:
        if checksums_tmp is not None and checksums_tmp.exists():
            checksums_tmp.unlink(missing_ok=True)

    print(f"Packaged {len(skills)} skill archives into {resolved}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify-links", type=Path, metavar="PROFILE")
    mode.add_argument("--project", type=Path)
    mode.add_argument(
        "--zip",
        nargs="?",
        const=ROOT / "dist",
        type=Path,
        metavar="DIR",
        help="Package each validated Git skill as <name>.zip in DIR (default: dist/).",
    )
    mode.add_argument("--list", action="store_true")
    mode.add_argument(
        "--working-tree",
        action="store_true",
        help="Validate working-tree candidate (read-only; cannot be used for export or distribution).",
    )
    args = parser.parse_args()
    skills, untracked = catalog(working_tree=args.working_tree)
    if args.working_tree:
        print(f"Validated working-tree candidate: {len(skills)} skills (NOT distribution-ready until committed).")
        if untracked:
            print(f"Untracked candidate files ({len(untracked)}):")
            for rel in untracked:
                print(f"  - {rel}")
    elif args.list:
        print(json.dumps({name: str(source) for name, (source, _) in skills.items()}))
    elif args.project:
        export(skills, args.project)
    elif args.zip is not None:
        export_zips(skills, args.zip)
    elif args.verify_links:
        verify_links(skills, args.verify_links)
    else:
        print(f"Validated {len(skills)} Git skills.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from error
