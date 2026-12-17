"""Validate the Git catalog, verify local links, or export managed project copies."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "skills-manifest.json").read_text(encoding="utf-8"))
MARKER = ".skill-sync.json"
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def git(*args):
    return subprocess.check_output(["git", "-C", ROOT, *args])


def catalog():
    result = {}
    paths = CONFIG["collections"]
    if git("status", "--porcelain", "--untracked-files=all", "--", *paths):
        raise ValueError("Commit or set aside skill edits before syncing.")
    for collection in paths:
        tracked = git("ls-files", "-z", "--", collection).decode().split("\0")
        folders = [Path(f).parent for f in tracked if f.endswith("/SKILL.md")]
        if not folders:
            raise ValueError(f"No skills in {collection}")
        for folder in folders:
            name = folder.name
            if folder.parent != Path(collection) or not NAME.fullmatch(name) or name in result:
                raise ValueError(f"Invalid or duplicate skill: {folder}")
            source = ROOT / folder
            header = (source / "SKILL.md").read_text(encoding="utf-8-sig").split("---", 2)
            if len(header) != 3 or header[0].strip() or not re.search(
                rf"""(?m)^name:\s*["']?{name}["']?\s*$""", header[1]
            ) or not re.search(r"(?m)^description:\s*\S", header[1]):
                raise ValueError(f"Check front matter in {folder}")
            files = [Path(f).relative_to(folder) for f in tracked if f.startswith(folder.as_posix() + "/")]
            for rel in files:
                path = source / rel
                if not path.is_file() or path.resolve() != path or rel.name == MARKER:
                    raise ValueError(f"Unsupported skill file: {path}")
            result[name] = (source, files)
    return result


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


def export(skills, project):
    project = project.resolve(strict=True)
    changes = []
    with tempfile.TemporaryDirectory(prefix="skills-") as tmp:
        for name, (source, files) in skills.items():
            staged = Path(tmp) / name
            for rel in files:
                (staged / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source / rel, staged / rel)
            expected = {rel.as_posix(): hashlib.sha256((source / rel).read_bytes()).hexdigest()
                        for rel in files}
            if fingerprint(staged) != expected:
                raise ValueError(f"Staging verification failed: {name}")
            (staged / MARKER).write_text(json.dumps(expected, indent=2) + "\n", encoding="utf-8")
            for base in (".agents", ".claude"):
                dest = project / base / "skills" / name
                if dest.resolve() != dest or linked(dest):
                    raise ValueError(f"Refusing redirected destination: {dest}")
                if dest.exists():
                    marker = dest / MARKER
                    actual = fingerprint(dest)
                    if not marker.is_file() or json.loads(marker.read_text(encoding="utf-8")) != actual:
                        raise ValueError(f"Unmanaged or edited skill: {dest}")
                    if expected == actual:
                        continue
                changes.append((staged, dest, expected))
        # Check every destination before replacing any. Keep old copies outside discovery.
        backup = project.parent / ".skill-sync-backups" / uuid.uuid4().hex
        if backup.resolve() != backup:
            raise ValueError(f"Redirected backup path: {backup}")
        for staged, dest, expected in changes:
            dest.parent.mkdir(parents=True, exist_ok=True)
            previous = backup / dest.relative_to(project)
            with tempfile.TemporaryDirectory(dir=dest.parent) as work:
                incoming = Path(work) / "incoming"
                shutil.copytree(staged, incoming)
                if fingerprint(incoming) != expected:
                    raise ValueError(f"Copy verification failed: {dest}")
                if dest.exists():
                    previous.parent.mkdir(parents=True, exist_ok=True)
                    dest.rename(previous)
                try:
                    incoming.rename(dest)
                except OSError:
                    if previous.exists():
                        previous.rename(dest)
                    raise
        if backup.exists():
            print(f"Previous versions saved to {backup}")
        print(f"Updated {len(changes)} of {2 * len(skills)} project skill folders.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify-links", type=Path, metavar="PROFILE")
    mode.add_argument("--project", type=Path)
    mode.add_argument("--list", action="store_true")
    args = parser.parse_args()
    skills = catalog()
    if args.list:
        print(json.dumps({name: str(source) for name, (source, _) in skills.items()}))
    elif args.project:
        export(skills, args.project)
    elif args.verify_links:
        verify_links(skills, args.verify_links)
    else:
        print(f"Validated {len(skills)} Git skills.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from error
