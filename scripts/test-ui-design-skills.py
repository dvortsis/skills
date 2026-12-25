"""Standard-library validation, export-safety, and UI package contract tests.

Test classes are intentionally separated:
- ValidatorAndExportTests: runs on both baseline and completed packages.
- UiDesignPackageContractTests: runs after ui-design-skills remediation stages.
Note: Structural tests verify catalog, front-matter, contract, and export integrity;
they do NOT prove live cross-provider trigger behavior or rendered UI quality.
"""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
VERIFY_SCRIPT = ROOT / "scripts" / "verify-skills.py"
UI_ROOT = ROOT / "ui-design-skills"
UI_SKILLS = UI_ROOT / "skills"

EXPECTED_UI_SKILLS = sorted([
    "analytics-chart-selection",
    "analytics-validation",
    "application-interface-design",
    "component-geometry",
    "dashboard-storytelling",
    "data-visualization-design",
    "design-review",
    "iconography-ui",
    "infographic-design",
    "layout-grids",
    "layout-spacing",
    "minimalist-visual-style",
    "motion-ui",
    "responsive-layout",
    "typography-ui",
])

EXPECTED_REFERENCES = sorted([
    "application-interface-design/references/workflows-and-patterns.md",
    "application-interface-design/references/accessibility-and-resilience.md",
    "application-interface-design/references/visual-direction-and-components.md",
    "application-interface-design/references/tailwind-daisyui.md",
    "design-review/references/verification-and-failure-modes.md",
    "analytics-chart-selection/references/chart-selection-and-craft.md",
    "dashboard-storytelling/references/narrative-and-interactions.md",
    "data-visualization-design/references/tremor-implementation.md",
    "analytics-validation/references/validation-scenarios.md",
    "infographic-design/references/antv-implementation.md",
])

LEGACY_REDIRECTS = [
    "designing-application-interfaces",
    "designing-tremor-charts",
]

SHARED_AUTHORITY_BLOCK = """## Authority and precedence

Apply decisions in this order:

1. Hard constraints: safety, security, privacy, truthful data, and essential functional correctness.
2. Explicit user requirements and applicable accessibility obligations; when a requirement conflicts with accessibility, data clarity, or core operability, surface the conflict explicitly and propose an accessible way to meet the user's goal rather than silently violating either.
3. Task, analytical, and platform requirements necessary to complete the user's goal and preserve meaning.
4. Established coherent product system or explicitly selected design language within the authorized scope, evaluated per subject (`preserve`, `improve within conventions`, `fill unresolved gap`, or `replace under explicit redesign authority`).
5. Canonical subject-owner defaults for decisions still unresolved by levels 1–4.
6. Optional aesthetic refinements consistent with the selected direction.

- **Ownership vs. authority:** Subject ownership determines *which skill resolves an unresolved decision*; precedence determines *what existing constraints that decision must respect*.
- **Explicit style selection:** An explicit user request sets the scope and design direction at level 2; a style skill supplies aesthetic guidance within that authorization.
- **Color ownership:** No skill imposes a product hue palette or forces light/dark mode. Color choices belong to the user, product, or project."""

TREMOR_LEAK_TOKENS = [
    "customTooltip",
    "tooltipCallback",
    "onValueChange",
    "startEndOnly",
    "npm.tremor.so",
    "CategoryBar",
    "MarkerBar",
    "DeltaBar",
    "FunnelChart",
    "Tracker",
    "ComboChart",
    "LineChart",
    "BarChart",
    "AreaChart",
    "DonutChart",
    "ScatterChart",
]

REQUIRED_SCENARIO_MARKERS = [
    "Dense operational workspace",
    "Existing branded product",
    "Greenfield application",
    "Linked analytical dashboard",
    "Consequential mobile form",
    "Non-Tremor visualization",
    "Small isolated adjustment",
]


def load_verify_module():
    spec = importlib.util.spec_from_file_location("verify_skills", VERIFY_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    with mock.patch.object(sys, "dont_write_bytecode", True):
        spec.loader.exec_module(module)
    return module


def run_git(cwd: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(cwd), *args])


def init_temp_repo(repo: Path) -> None:
    subprocess.run(["git", "init", str(repo)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    run_git(repo, "config", "core.autocrlf", "false")


def snapshot_fixture(repo: Path) -> None:
    """Give only the disposable repository a clean HEAD, without invoking commit hooks."""
    if repo.resolve() == ROOT or not (repo / ".git").is_dir():
        raise ValueError("Expected an isolated fixture")
    run_git(repo, "add", "-f", "--all")
    tree = run_git(repo, "write-tree").strip()
    identity = b"Fixture <fixture@example.invalid> 1000000000 +0000"
    payload = b"tree " + tree + b"\nauthor " + identity + b"\ncommitter " + identity + b"\n\nfixture\n"
    oid = subprocess.check_output(["git", "-C", repo, "hash-object", "-t", "commit", "-w", "--stdin"],
                                  input=payload).strip()
    run_git(repo, "update-ref", "HEAD", oid.decode("ascii"))


class ValidatorAndExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # A hook or worktree can supply an index outside the temporary repository.
        overrides = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                     "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX", "GIT_QUARANTINE_PATH"}
        env = {k: v for k, v in os.environ.items() if k not in overrides}
        isolation = mock.patch.dict(os.environ, env, clear=True)
        isolation.start()
        cls.addClassCleanup(isolation.stop)
        cls.mod = load_verify_module()

    def test_candidate_and_distribution_are_mutually_exclusive(self):
        for mode in (["--project", "."], ["--list"], ["--verify-links", "."], ["--zip"]):
            with self.subTest(mode=mode):
                result = subprocess.run([sys.executable, VERIFY_SCRIPT, "--working-tree", *mode],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn("--working-tree", result.stderr)

    def test_current_25_skill_headers_accepted(self):
        cfg = json.loads((ROOT / "skills-manifest.json").read_text(encoding="utf-8"))
        count = 0
        for col in cfg["collections"]:
            for skill_md in sorted((ROOT / col).glob("*/SKILL.md")):
                text = skill_md.read_text(encoding="utf-8")
                parsed = self.mod.parse_front_matter(text, skill_md.relative_to(ROOT).as_posix())
                self.assertEqual(parsed["name"], skill_md.parent.name)
                self.assertTrue(parsed["description"].strip())
                count += 1
        self.assertGreaterEqual(count, 25)

    def test_front_matter_negative_fixtures(self):
        bad_cases = [
            ("missing closing delimiter", "---\nname: demo\ndescription: Valid text.\n"),
            ("missing opening delimiter", "name: demo\ndescription: Valid text.\n---\n"),
            ("empty double quoted", '---\nname: "demo"\ndescription: ""\n---\n'),
            ("whitespace quoted", '---\nname: "demo"\ndescription: "   "\n---\n'),
            ("comment only", "---\nname: demo\ndescription: # comment\n---\n"),
            ("unterminated quote", '---\nname: demo\ndescription: "unterminated\n---\n'),
            ("blank before next key", "---\nname: demo\ndescription:\nversion: 1.0.0\n---\n"),
            ("duplicate top key", "---\nname: demo\ndescription: One.\ndescription: Two.\n---\n"),
            ("duplicate metadata key", "---\nname: demo\ndescription: Ok.\nmetadata:\n  version: 1.0.0\n  version: 2.0.0\n---\n"),
            ("malformed metadata indent", "---\nname: demo\ndescription: Ok.\nmetadata:\n    version: 1.0.0\n---\n"),
            ("multiline block scalar", "---\nname: demo\ndescription: |\n  text\n---\n"),
            ("ambiguous scientific number", "---\nname: demo\ndescription: 1e3\n---\n"),
            ("ambiguous hex number", "---\nname: demo\ndescription: 0x10\n---\n"),
            ("ambiguous underscored number", "---\nname: demo\ndescription: 123_456\n---\n"),
            ("ambiguous integer", "---\nname: demo\ndescription: 42\n---\n"),
            ("yaml bool", "---\nname: demo\ndescription: true\n---\n"),
            ("yaml null", "---\nname: demo\ndescription: null\n---\n"),
            ("embedded nul", '---\nname: demo\ndescription: "ok\\u0000"\n---\n'),
            ("unpaired surrogate", '---\nname: demo\ndescription: "\\ud800"\n---\n'),
            ("punctuation only description", '---\nname: demo\ndescription: "---"\n---\n'),
            ("invalid name", "---\nname: Bad_Name\ndescription: Valid text.\n---\n"),
            ("unsupported key", "---\nname: demo\ndescription: Valid text.\nunknown: value\n---\n"),
        ]
        for label, payload in bad_cases:
            with self.subTest(case=label):
                with self.assertRaises(ValueError):
                    self.mod.parse_front_matter(payload, f"fixture:{label}")

    def test_valid_variations_accepted(self):
        bom_crlf = '\ufeff---\r\nname: "demo-one"\r\ndescription: "A: B"\r\ncompatibility: "Any"\r\n---\r\n'
        parsed = self.mod.parse_front_matter(bom_crlf, "bom-crlf")
        self.assertEqual(parsed["description"], "A: B")

        single_q = "---\nname: 'demo-two'\ndescription: 'It''s valid'\n---\n"
        parsed2 = self.mod.parse_front_matter(single_q, "single-q")
        self.assertEqual(parsed2["description"], "It's valid")

    def test_orphan_dir_and_local_only_collision_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            orphan_dir = root / "skills" / "orphan-skill"
            orphan_dir.mkdir(parents=True)
            (orphan_dir / "notes.md").write_text("orphan", encoding="utf-8", newline="\n")
            with self.assertRaisesRegex(ValueError, "Orphan skill directory"):
                self.mod._validate_skill_entries("skills", ["skills/orphan-skill/notes.md"], {}, set(), root)

            valid_dir = root / "skills" / "my-local"
            valid_dir.mkdir(parents=True)
            (valid_dir / "SKILL.md").write_text("---\nname: my-local\ndescription: Valid skill.\n---\n", encoding="utf-8", newline="\n")
            with self.assertRaisesRegex(ValueError, "localOnly"):
                self.mod._validate_skill_entries("skills", ["skills/my-local/SKILL.md"], {}, {"my-local"}, root)

    def test_working_tree_dirty_export_refused_and_untracked_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            (repo / "scripts").mkdir()
            shutil.copy2(VERIFY_SCRIPT, repo / "scripts" / "verify-skills.py")
            (repo / "skills-manifest.json").write_text(
                json.dumps({"providers": [], "localOnly": [], "collections": ["skills"]}),
                encoding="utf-8",
            )
            sk = repo / "skills" / "alpha"
            sk.mkdir(parents=True)
            (sk / "SKILL.md").write_text("---\nname: alpha\ndescription: Alpha skill.\n---\n", encoding="utf-8", newline="\n")
            init_temp_repo(repo)
            snapshot_fixture(repo)

            # Add an untracked reference file.
            (sk / "references").mkdir()
            (sk / "references" / "extra.md").write_text("# Extra\n", encoding="utf-8", newline="\n")

            (repo / ".git" / "info" / "exclude").write_bytes(b"*.ignore\n")
            (sk / "ignored.ignore").write_bytes(b"ignored\n")

            # Working-tree candidate succeeds and lists untracked file.
            wt = subprocess.run(
                [sys.executable, str(repo / "scripts" / "verify-skills.py"), "--working-tree"],
                capture_output=True, text=True, check=True,
            )
            self.assertIn("working-tree candidate", wt.stdout)
            self.assertNotIn("ignored.ignore", wt.stdout)
            self.assertIn("skills/alpha/references/extra.md", wt.stdout)

            # Production export refuses dirty tree.
            dest = Path(tmp) / "dest"
            dest.mkdir()
            exp = subprocess.run(
                [sys.executable, str(repo / "scripts" / "verify-skills.py"), "--project", str(dest)],
                capture_output=True, text=True,
            )
            self.assertNotEqual(exp.returncode, 0)
            self.assertIn("Commit or set aside", exp.stderr)

            self.assertFalse(any(dest.iterdir()))
            # Respect working-tree deletion (deleting SKILL.md while leaving extra.md -> orphan error).
            (sk / "SKILL.md").unlink()
            wt_del = subprocess.run(
                [sys.executable, str(repo / "scripts" / "verify-skills.py"), "--working-tree"],
                capture_output=True, text=True,
            )
            self.assertNotEqual(wt_del.returncode, 0)
            self.assertIn("Orphan skill directory", wt_del.stderr)

    def test_merge_conflict_rejected_in_working_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            (repo / "scripts").mkdir()
            shutil.copy2(VERIFY_SCRIPT, repo / "scripts" / "verify-skills.py")
            (repo / "skills-manifest.json").write_text(
                json.dumps({"providers": [], "localOnly": [], "collections": ["skills"]}),
                encoding="utf-8",
            )
            sk = repo / "skills" / "alpha"
            sk.mkdir(parents=True)
            skill_file = sk / "SKILL.md"
            skill_file.write_text("---\nname: alpha\ndescription: Base.\n---\n", encoding="utf-8", newline="\n")
            init_temp_repo(repo)
            snapshot_fixture(repo)

            # Populate unmerged stages directly, independent of branch names or merge drivers.
            path = "skills/alpha/SKILL.md"
            oid = run_git(repo, "rev-parse", "HEAD:" + path).strip().decode("ascii")
            run_git(repo, "update-index", "--force-remove", path)
            stages = "".join(f"100644 {oid} {stage}\t{path}\n" for stage in (2, 3))
            subprocess.run(["git", "-C", repo, "update-index", "--index-info"],
                           input=stages.encode("ascii"), check=True)
            wt = subprocess.run(
                [sys.executable, str(repo / "scripts" / "verify-skills.py"), "--working-tree"],
                capture_output=True, text=True,
            )
            self.assertNotEqual(wt.returncode, 0)
            self.assertIn("Unresolved merge conflicts", wt.stderr)

    def test_disposable_source_candidate_export(self):
        # Validate current working-tree candidate directly via module helper.
        def real_snapshot():
            status = run_git(ROOT, "status", "--porcelain", "--untracked-files=all", "-z")
            paths = run_git(ROOT, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
            contents = {}
            for raw in paths.split(b"\0"):
                path = ROOT / raw.decode("utf-8")
                if raw and path.is_file() and not self.mod.linked(path):
                    contents[raw] = hashlib.sha256(path.read_bytes()).digest()
            return status, contents

        before = real_snapshot()
        self.addCleanup(lambda: self.assertEqual(before, real_snapshot(), "Real repository changed"))
        skills, _ = self.mod.catalog(working_tree=True)
        cfg = json.loads((ROOT / "skills-manifest.json").read_text(encoding="utf-8"))
        cloud_exclude = cfg.get("cloudExclude", [])
        exported_skills = {k: v for k, v in skills.items() if k not in cloud_exclude}

        with tempfile.TemporaryDirectory() as tmp:
            temp_src = Path(tmp) / "src"
            temp_dest = Path(tmp) / "dest"
            temp_src.mkdir()
            temp_dest.mkdir()
            (temp_src / "scripts").mkdir()
            shutil.copy2(VERIFY_SCRIPT, temp_src / "scripts" / "verify-skills.py")
            shutil.copy2(ROOT / "skills-manifest.json", temp_src / "skills-manifest.json")

            for name, (source, files) in skills.items():
                rel_dir = source.relative_to(ROOT)
                for rel in files:
                    dst = temp_src / rel_dir / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source / rel, dst)

            init_temp_repo(temp_src)
            snapshot_fixture(temp_src)

            fixture_verify = temp_src / "scripts" / "verify-skills.py"
            subprocess.run([sys.executable, str(fixture_verify)], check=True, stdout=subprocess.DEVNULL)
            out1 = subprocess.check_output([sys.executable, str(fixture_verify), "--project", str(temp_dest)], text=True)
            self.assertIn(f"Updated {2 * len(exported_skills)} of {2 * len(exported_skills)}", out1)

            agents_dir = temp_dest / ".agents" / "skills"
            claude_dir = temp_dest / ".claude" / "skills"
            self.assertEqual({p.name for p in agents_dir.iterdir()}, {p.name for p in claude_dir.iterdir()})
            self.assertEqual(len(list(agents_dir.iterdir())), len(exported_skills))

            self.assertIn("agent-orchestrator", skills)
            for provider in (agents_dir, claude_dir):
                self.assertFalse((provider / "agent-orchestrator").exists())
                self.assertEqual({p.name for p in provider.iterdir()}, set(exported_skills))
                for name, (source, files) in exported_skills.items():
                    for rel in files:
                        self.assertEqual((provider / name / rel).read_bytes(), (source / rel).read_bytes(),
                                         f"Export differs from candidate: {provider / name / rel}")
            for rel_ref in EXPECTED_REFERENCES:
                if (UI_SKILLS / rel_ref).exists():
                    self.assertIn(Path(rel_ref).relative_to(Path(rel_ref).parts[0]),
                                  skills[Path(rel_ref).parts[0]][1])

            # Idempotence check.
            out2 = subprocess.check_output([sys.executable, str(fixture_verify), "--project", str(temp_dest)], text=True)
            self.assertIn("Updated 0 of", out2)

            # Edit detection check.
            target_md = claude_dir / "application-interface-design" / "SKILL.md"
            target_md.write_text(target_md.read_text(encoding="utf-8") + "\n<!-- local edit -->\n", encoding="utf-8", newline="\n")
            conflict = subprocess.run(
                [sys.executable, str(fixture_verify), "--project", str(temp_dest)],
                capture_output=True, text=True,
            )
            self.assertNotEqual(conflict.returncode, 0)
            self.assertIn("Unmanaged or edited", conflict.stderr)

        self.assertEqual(len(cfg["collections"]), 3)

    def test_cloud_exclude_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve() / "repo"
            skill = repo / "skills" / "alpha"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_bytes(b"---\nname: alpha\ndescription: Alpha skill.\n---\n")
            init_temp_repo(repo)
            snapshot_fixture(repo)
            base = {"providers": [], "localOnly": ["local-skill"], "collections": ["skills"]}
            bad_cases = [
                ("unknown skill", ["missing-skill"], "Unknown cloudExclude"),
                ("local-only skill", ["local-skill"], "Unknown cloudExclude"),
                ("duplicate", ["alpha", "alpha"], "Duplicate cloudExclude"),
                ("invalid name", ["Bad_Name"], "Invalid cloudExclude"),
                ("non-string item", [["alpha"]], "Invalid cloudExclude"),
                ("string", "alpha", "must be a list"),
                ("null", None, "must be a list"),
            ]
            for working_tree in (False, True):
                for config in (base, {**base, "cloudExclude": []}, {**base, "cloudExclude": ["alpha"]}):
                    with mock.patch.multiple(self.mod, ROOT=repo, CONFIG=config):
                        self.assertEqual(set(self.mod.catalog(working_tree=working_tree)[0]), {"alpha"})
                for label, value, message in bad_cases:
                    with self.subTest(case=label, working_tree=working_tree), \
                            mock.patch.multiple(self.mod, ROOT=repo, CONFIG={**base, "cloudExclude": value}), \
                            self.assertRaisesRegex(ValueError, message):
                        self.mod.catalog(working_tree=working_tree)

    def test_excluded_removal_failure_and_redirect(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = root / "src" / "alpha"
            source.mkdir(parents=True)
            (source / "SKILL.md").write_bytes(b"alpha\n")
            skills = {"alpha": (source, [Path("SKILL.md")])}
            project = root / "project"
            project.mkdir()
            self.mod.export(skills, project)
            claude_copy = project / ".claude" / "skills" / "alpha"

            with mock.patch.dict(self.mod.CONFIG, {"cloudExclude": ["alpha"]}):
                linked = self.mod.linked
                with mock.patch.object(self.mod, "linked", lambda p: p == claude_copy or linked(p)):
                    with self.assertRaisesRegex(ValueError, "Refusing redirected destination"):
                        self.mod.export(skills, project)
                self.assertTrue((project / ".agents" / "skills" / "alpha").is_dir())

                rename = Path.rename

                def failing_rename(self_path, target):
                    if self_path == claude_copy:
                        raise OSError("simulated removal failure")
                    return rename(self_path, target)

                with mock.patch.object(Path, "rename", failing_rename):
                    with self.assertRaises(RuntimeError) as error:
                        self.mod.export(skills, project)
                message = str(error.exception)
                self.assertIn(f"Partial export failure at {claude_copy}", message)
                self.assertIn("Completed destinations (1): .agents/skills/alpha", message)
                self.assertIn("Prior copies were backed up to", message)
                self.assertEqual((claude_copy / "SKILL.md").read_bytes(), b"alpha\n")

                # Rerunning finishes the interrupted removal.
                self.mod.export(skills, project)
                self.assertFalse(claude_copy.exists())

    def test_partial_failure_reporting_upgrade_and_first_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            proj = Path(tmp) / "proj"
            proj.mkdir()
            s1 = src / "alpha"
            s2 = src / "beta"
            s1.mkdir(parents=True)
            s2.mkdir(parents=True)
            (s1 / "SKILL.md").write_text("---\nname: alpha\ndescription: A.\n---\nnew", encoding="utf-8", newline="\n")
            (s2 / "SKILL.md").write_text("---\nname: beta\ndescription: B.\n---\nnew", encoding="utf-8", newline="\n")
            skills = {
                "alpha": (s1, [Path("SKILL.md")]),
                "beta": (s2, [Path("SKILL.md")]),
            }

            # Case A: First-time install fails on beta (.agents/skills/beta).
            orig_rename = Path.rename
            fail_once = {"triggered": False}

            def failing_first_install(self_path: Path, target: Path):
                if not fail_once["triggered"] and target.name == "beta" and ".agents" in target.parts:
                    fail_once["triggered"] = True
                    raise OSError("simulated rename failure")
                return orig_rename(self_path, target)

            with mock.patch.object(Path, "rename", failing_first_install):
                with self.assertRaises(RuntimeError) as ctx:
                    self.mod.export(skills, proj)
            msg = str(ctx.exception)
            self.assertIn("No prior copies were backed up", msg)
            self.assertIn(".agents/skills/alpha", msg)
            self.assertIn(".claude/skills/alpha", msg)

            # Case B: Cleanly finish install, then simulate upgrade failure after first backup.
            proj2 = Path(tmp) / "proj2"
            proj2.mkdir()
            self.mod.export(skills, proj2)
            # Update source content to trigger upgrade.
            (s1 / "SKILL.md").write_text("---\nname: alpha\ndescription: A.\n---\nv2", encoding="utf-8", newline="\n")
            (s2 / "SKILL.md").write_text("---\nname: beta\ndescription: B.\n---\nv2", encoding="utf-8", newline="\n")
            fail_up = {"triggered": False}

            def failing_upgrade(self_path: Path, target: Path):
                if not fail_up["triggered"] and self_path.name == "incoming" and target.name == "beta":
                    fail_up["triggered"] = True
                    raise OSError("simulated upgrade failure")
                return orig_rename(self_path, target)

            with mock.patch.object(Path, "rename", failing_upgrade):
                with self.assertRaises(RuntimeError) as ctx2:
                    self.mod.export(skills, proj2)
            msg2 = str(ctx2.exception)
            self.assertIn("Prior copies were backed up to", msg2)
            self.assertIn("previous copy was restored", msg2)
            self.assertIn(str(proj2 / ".agents" / "skills" / "beta"), msg2)
            self.assertIn("rerun --project", msg2)
            self.assertIn(".agents/skills/alpha", msg2)
            # Prior beta copy must have been restored.
            self.assertIn("new", (proj2 / ".agents" / "skills" / "beta" / "SKILL.md").read_text(encoding="utf-8"))

    def test_lf_vs_crlf_fingerprint_behavior(self):
        lf = b"line one\nline two\n"
        crlf = b"line one\r\nline two\r\n"
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            file = folder / "example.md"
            file.write_bytes(lf)
            before = self.mod.fingerprint(folder)
            file.write_bytes(crlf)
            self.assertNotEqual(before, self.mod.fingerprint(folder))

    def test_catalog_reads_raw_bytes_and_exact_entry_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            path = root / "skills/demo/SKILL.md"
            path.parent.mkdir(parents=True)
            for invalid, diagnostic in [(b"---\rname: demo\rdescription: Hi\r---", "lone CR"),
                                        (b"\xff", "invalid UTF-8")]:
                path.write_bytes(invalid)
                with self.assertRaisesRegex(ValueError, "SKILL.md.*" + diagnostic):
                    self.mod._validate_skill_entries("skills", ["skills/demo/SKILL.md"], {}, set(), root)
            with self.assertRaisesRegex(ValueError, "Orphan"):
                self.mod._validate_skill_entries("skills", ["skills/demo/skill.md"], {}, set(), root)

    def test_portable_paths_and_duplicate_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            folder = root / "skills" / "demo"
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_bytes(b"---\nname: demo\ndescription: Demo\n---\n")
            files = ["skills/demo/SKILL.md"]
            seen = {}
            validate = self.mod._validate_skill_entries
            validate("skills", files, seen, set(), root)
            with self.assertRaisesRegex(ValueError, "Duplicate skill"):
                validate("skills", files, seen, set(), root)
            for other in ["skill.md", ".SKILL-SYNC.JSON"]:
                with self.assertRaisesRegex(ValueError, "colliding"):
                    validate("skills", files + ["skills/demo/" + other], {}, set(), root)

    def test_ambiguous_plain_scalars_and_special_fields(self):
        for value in [".NaN", "-.Inf", ".5", "1.", "1_234.5", "1:20", "2025-06-01", "key: value",
                      "good # comment", "- item", "? key", "bad\t", '"bad\\u0085"']:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "fixture.*\\["):
                self.mod.parse_front_matter(f"---\nname: demo\ndescription: {value}\n---", "fixture")
        for field in ["version: next", "metadata:\n  version: 1.2.3-",
                      "metadata:\n  updated: 2025-02-29", "compatibility: '...'"]:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "fixture.*\\["):
                self.mod.parse_front_matter(f"---\nname: demo\ndescription: Test\n{field}\n---", "fixture")

    def test_partial_failure_during_parent_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "project"
            project.mkdir()
            (root / "SKILL.md").write_bytes(b"example\n")
            (project / ".claude").write_bytes(b"occupied")
            with self.assertRaises(RuntimeError) as error:
                self.mod.export({"demo": (root, [Path("SKILL.md")])}, project)
            self.assertIn(".agents/skills/demo", str(error.exception))
            self.assertIn(".claude", str(error.exception))
            self.assertIn("rerun --project", str(error.exception))
            self.assertEqual((project / ".claude").read_bytes(), b"occupied")


class UiDesignPackageContractTests(unittest.TestCase):
    def _skill_text(self, name: str) -> str:
        return (UI_SKILLS / name / "SKILL.md").read_text(encoding="utf-8")

    def test_inventory_and_legacy_presence(self):
        actual = sorted(p.name for p in UI_SKILLS.iterdir() if p.is_dir())
        self.assertEqual(actual, EXPECTED_UI_SKILLS)
        for name in LEGACY_REDIRECTS + ["material-design-3-ui"]:
            self.assertTrue((ROOT / "skills" / name / "SKILL.md").is_file(), f"Missing root skill: {name}")

    def test_ui_front_matter_uses_quoted_scalars(self):
        for name in EXPECTED_UI_SKILLS:
            text = self._skill_text(name)
            lines = text.removeprefix("\ufeff").splitlines()
            self.assertEqual(lines[0], "---")
            for line in lines[1:lines.index("---", 1)]:
                if not line.strip() or line == "metadata:":
                    continue
                key, rest = line.split(":", 1)
                val = rest.strip()
                self.assertTrue(
                    val.startswith('"') and val.endswith('"'),
                    f"{name}: front-matter field {key!r} must use double-quoted scalar",
                )

    def test_authority_contract_synchronized_without_numeric_defaults(self):
        for name in EXPECTED_UI_SKILLS:
            text = self._skill_text(name)
            blocks = re.findall(r"^## Authority and precedence\n.*?(?=^## |\Z)", text, re.M | re.S)
            self.assertEqual([block.rstrip("\n") for block in blocks], [SHARED_AUTHORITY_BLOCK], name)
            # Ensure no duplicated numeric defaults leaked into the contract block itself.
            for forbidden in ["16px", "12px", "8px", "4px", "150–250ms", "Geist Sans", "SF Pro", "Phosphor"]:
                self.assertNotIn(forbidden, SHARED_AUTHORITY_BLOCK)

    def test_exact_10_references_and_links_resolve(self):
        actual_refs = sorted(
            p.relative_to(UI_SKILLS).as_posix()
            for p in UI_SKILLS.rglob("*.md") if "references" in p.relative_to(UI_SKILLS).parts
        )
        self.assertEqual(actual_refs, EXPECTED_REFERENCES)
        for rel in actual_refs:
            content = (UI_SKILLS / rel).read_text(encoding="utf-8")
            self.assertGreater(len(content.strip()), 200, f"Reference seems empty or stubby: {rel}")

        ref_link_re = re.compile(r"references/[A-Za-z0-9_.-]+\.md")
        for name in EXPECTED_UI_SKILLS:
            skill_dir = UI_SKILLS / name
            text = self._skill_text(name)
            matches = set(ref_link_re.findall(text))
            self.assertEqual({f"{name}/{path}" for path in matches},
                             {ref for ref in EXPECTED_REFERENCES if ref.startswith(name + "/")})
            for match in matches:
                target = (skill_dir / match).resolve()
                self.assertTrue(target.is_file(), f"{name}: broken reference link {match}")
                self.assertIn(skill_dir.resolve(), target.parents, f"{name}: escaping reference {match}")

    def test_cross_skill_routing_names_exist(self):
        known = set(EXPECTED_UI_SKILLS) | {"material-design-3-ui", "comprehensive-application-audit"}
        # Check backticked skill-like references only inside routing/companion tables and sections.
        for name in ["application-interface-design", "design-review", "analytics-chart-selection", "dashboard-storytelling", "data-visualization-design", "analytics-validation", "infographic-design"]:
            text = self._skill_text(name).split("## Provenance", 1)[0]
            for token in re.findall(r"`([a-z0-9-]+)`", text):
                if token.endswith(("-ui", "-design", "-review", "-selection", "-storytelling", "-validation", "-spacing", "-grids", "-layout", "-geometry", "-style")) and token not in {"design-only", "task-driven", "exception-first", "hover-only"}:
                    self.assertIn(token, known, f"{name}: unknown skill reference `{token}`")

    def test_targeted_anti_regression_assertions(self):
        # Zero Tremor API leakage in strategy skills.
        for strategy in ["analytics-chart-selection", "dashboard-storytelling"]:
            text = self._skill_text(strategy) + "".join(
                p.read_text(encoding="utf-8") for p in (UI_SKILLS / strategy / "references").glob("*.md"))
            for tok in TREMOR_LEAK_TOKENS:
                self.assertNotIn(tok, text, f"{strategy} leaked Tremor API token: {tok}")

        # Typography precedence & SF Pro Display fix.
        typo = self._skill_text("typography-ui")
        self.assertNotIn("does **not** automatically override this skill", typo)
        self.assertNotIn("SF Pro Display`, `Geist Sans`", typo)

        # Motion staged mounting fix.
        motion = self._skill_text("motion-ui")
        self.assertNotIn("sequence non-critical item mounts rather than mounting every staggered item simultaneously", motion)
        self.assertIn("immediately available", motion.lower())

        # Coordinator essentials.
        app = self._skill_text("application-interface-design")
        for needle in [
            "Focused adjustment",
            "Screen or workflow",
            "Product",
            "Testable Composition Hypothesis",
            "Composition-to-Render Comparison",
            "nonmodal",
            "Revisit an owner",
        ]:
            self.assertIn(needle, app, f"application-interface-design missing: {needle}")

        # Design review evidence & no mandatory strengths quota.
        review = self._skill_text("design-review")
        for status in ["Verified", "Failed", "Unverified", "Inapplicable"]:
            self.assertIn(status, review)
        self.assertNotIn("2–4 things done well", review)

        # Data visualization separates cross-filter, cross-highlight, highlight-only.
        dv = self._skill_text("data-visualization-design")
        for term in ["Cross-filter", "Cross-highlight", "Highlight-only"]:
            self.assertIn(term, dv, f"data-visualization-design missing: {term}")

        # Infographic quantitative validation handoff.
        info = self._skill_text("infographic-design")
        self.assertIn("analytics-validation", info)

        # Legacy redirects contain zero competing defaults.
        for legacy in LEGACY_REDIRECTS:
            ltext = (ROOT / "skills" / legacy / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("Legacy compatibility redirect", ltext)
            for forbidden in ["rounded-2xl", "Use the project's typeface", "tabular numerals", "base-100"]:
                self.assertNotIn(forbidden, ltext, f"Legacy redirect {legacy} still contains competing default: {forbidden}")

        # Material Design 3 interoperability.
        m3 = (ROOT / "skills" / "material-design-3-ui" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Interoperability with `ui-design-skills`", m3)
        self.assertIn("application-interface-design", m3)

    def test_behavioral_scenario_definitions_documented(self):
        readme = (UI_ROOT / "README.md").read_text(encoding="utf-8")
        scenarios = dict(re.findall(r"^\| \*\*(.+?)\*\* \| ([^|\n]+) \|$", readme, re.M))
        for marker in REQUIRED_SCENARIO_MARKERS:
            self.assertTrue(scenarios.get(marker, "").strip(), f"Scenario lacks expected outcome: {marker}")

    def test_analytical_outcomes_and_review_evidence(self):
        for name in ("analytics-validation", "design-review"):
            text = self._skill_text(name)
            for outcome in ("Known discrepancy", "Blocked", "Partially validated", "Validated"):
                self.assertIn(f"`{outcome}`", text)
            self.assertIn("every required check reconciles", text)
        reference = (UI_SKILLS / "design-review/references/verification-and-failure-modes.md").read_text(
            encoding="utf-8")
        questions = reference.split("and answer:", 1)[1].split("\n\n", 1)[0]
        self.assertEqual(len(re.findall(r"^\d\. .*\?", questions, re.M)), 5)
        for method in ("Rendered visual observation", "Keyboard exercise", "Assistive-technology assessment",
                       "Independent source-data reconciliation"):
            self.assertIn(method, reference)
        scenarios = (UI_SKILLS / "analytics-validation/references/validation-scenarios.md").read_text(
            encoding="utf-8")
        for ratio in ("20/100", "9/30", "9/100"):
            self.assertIn(ratio, scenarios)

    def test_lf_line_endings_hygiene(self):
        check_files = [
            VERIFY_SCRIPT,
            Path(__file__),
            ROOT / "scripts" / "test-sync.py",
            ROOT / "scripts" / "configure-cloud-sync.py",
            ROOT / "skills-manifest.json",
            ROOT / ".github" / "workflows" / "sync-skills.yml",
            ROOT / "README.md",
            UI_ROOT / "README.md",
            UI_ROOT / "MIGRATION.md",
            UI_ROOT / "CHANGELOG.md",
            ROOT / "skills" / "designing-application-interfaces" / "SKILL.md",
            ROOT / "skills" / "designing-tremor-charts" / "SKILL.md",
            ROOT / "skills" / "material-design-3-ui" / "SKILL.md",
        ]
        check_files.extend(UI_SKILLS.rglob("*.md"))
        for path in check_files:
            raw = path.read_bytes()
            self.assertNotIn(b"\r", raw, f"CR detected in {path.relative_to(ROOT).as_posix()}")


def main():
    args = sys.argv[1:]
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    if "--validator-only" in args:
        suite.addTests(loader.loadTestsFromTestCase(ValidatorAndExportTests))
    else:
        suite.addTests(loader.loadTestsFromTestCase(ValidatorAndExportTests))
        suite.addTests(loader.loadTestsFromTestCase(UiDesignPackageContractTests))
    runner = unittest.TextTestRunner(verbosity=2)
    res = runner.run(suite)
    raise SystemExit(0 if res.wasSuccessful() else 1)


if __name__ == "__main__":
    main()
