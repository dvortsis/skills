"""Exercise real exports in a disposable project, including conflict recovery."""
import contextlib
import hashlib
import importlib.util
import io
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).with_name("verify-skills.py")
CONFIGURE = SCRIPT.with_name("configure-cloud-sync.py")
EXCLUDED = "agent-orchestrator"


AUDIT = runpy.run_path(str(SCRIPT.with_name("test-comprehensive-application-audit.py")))


class SyncTest(unittest.TestCase):
    def check_audit_exports(self, roots, command, outside):
        report = outside / "report"
        report.mkdir()
        for root in roots:
            skill = root / "comprehensive-application-audit"
            marker = skill / ".skill-sync.json"
            files = {p.relative_to(skill).as_posix() for p in skill.rglob("*") if p.is_file()}
            self.assertEqual(files, AUDIT["RUNTIME"] | {marker.name})
            self.assertEqual(json.loads(marker.read_bytes()), {
                path: hashlib.sha256((skill / path).read_bytes()).hexdigest()
                for path in AUDIT["RUNTIME"]
            })
            checker = skill / "scripts/validate_report.py"
            for expected in (0, 1):
                data = AUDIT["actionable"]()
                if expected:
                    data[AUDIT["PLAN"]] = "# Remediation roadmap\n"
                AUDIT["write_fixture"](report, data)
                before = AUDIT["snapshot"](outside)
                result = subprocess.run(
                    [sys.executable, "-I", "-B", checker, report, *AUDIT["FOCUSED"]],
                    cwd=outside, capture_output=True, timeout=30,
                )
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertEqual(AUDIT["snapshot"](outside), before)
                self.assertFalse(list(outside.rglob("__pycache__")))

        checker = roots[1] / "comprehensive-application-audit/scripts/validate_report.py"
        original = checker.read_bytes()
        edited = original + b"\n# local edit\n"
        checker.write_bytes(edited)
        result = subprocess.run(command, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"Unmanaged or edited", result.stderr)
        self.assertEqual(checker.read_bytes(), edited)
        checker.write_bytes(original)

    def test_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            command = [sys.executable, SCRIPT, "--project", project]
            subprocess.run(command, check=True)
            roots = [project / app / "skills" for app in (".agents", ".claude")]
            self.assertEqual({p.name for p in roots[0].iterdir()}, {p.name for p in roots[1].iterdir()})
            self.assertTrue((roots[0] / "github-docs/scripts/preflight.py").is_file())
            self.assertTrue((roots[0] / "semantic-versioning/SKILL.md").is_file())
            self.assertTrue((roots[1] / "semantic-versioning/SKILL.md").is_file())
            self.assertTrue((roots[0] / "application-interface-design/references/workflows-and-patterns.md").is_file())
            self.assertTrue((roots[1] / "application-interface-design/references/workflows-and-patterns.md").is_file())
            self.assertTrue((roots[0] / "data-visualization-design/references/tremor-implementation.md").is_file())
            self.assertTrue((roots[1] / "data-visualization-design/references/tremor-implementation.md").is_file())
            self.assertFalse((roots[0] / "lodestar-fleet").exists())
            for root in roots:
                self.assertFalse((root / EXCLUDED).exists())
            self.assertIn(b"Updated 0 of", subprocess.check_output(command))

            self.check_audit_exports(roots, command, project.parent)

            # Conflict detection on edited UI reference file.
            ui_ref = roots[0] / "application-interface-design/references/workflows-and-patterns.md"
            ui_ref_orig = ui_ref.read_bytes()
            ui_ref.write_bytes(ui_ref_orig + b"\n<!-- local ref edit -->\n")
            ref_result = subprocess.run(command, capture_output=True)
            self.assertNotEqual(ref_result.returncode, 0)
            self.assertIn(b"Unmanaged or edited", ref_result.stderr)
            ui_ref.write_bytes(ui_ref_orig)

            first, second = [root / "github-docs/SKILL.md" for root in roots]
            original = first.read_bytes()
            first.write_bytes(b"previous release")
            marker = first.parent / ".skill-sync.json"
            old = json.loads(marker.read_text())
            old["SKILL.md"] = hashlib.sha256(first.read_bytes()).hexdigest()
            marker.write_text(json.dumps(old))
            second.write_bytes(b"local edit")
            result = subprocess.run(command, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"Unmanaged or edited", result.stderr)
            self.assertEqual(second.read_bytes(), b"local edit")
            self.assertEqual(first.read_bytes(), b"previous release")
            second.write_bytes(original)
            subprocess.run(command, check=True)
            self.assertEqual(first.read_bytes(), original)
            backup = next((project.parent / ".skill-sync-backups").glob("*/.agents/skills/github-docs/SKILL.md"))
            self.assertEqual(backup.read_bytes(), b"previous release")

    def previous_exports(self, project):
        """Create intact copies of the excluded skill, as an earlier export would have."""
        folders = [project / app / "skills" / EXCLUDED for app in (".agents", ".claude")]
        for folder in folders:
            (folder / "scripts").mkdir(parents=True)
            files = {"SKILL.md": b"earlier export\n", "scripts/run.py": b"print('earlier')\n"}
            for path, content in files.items():
                (folder / path).write_bytes(content)
            (folder / ".skill-sync.json").write_text(json.dumps(
                {path: hashlib.sha256(content).hexdigest() for path, content in files.items()}))
        return folders

    def test_excluded_skill_is_backed_up_and_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            folders = self.previous_exports(project)
            before = [AUDIT["snapshot"](folder) for folder in folders]
            command = [sys.executable, SCRIPT, "--project", project]
            output = subprocess.check_output(command, text=True)
            self.assertIn("Removed 2 excluded project skill folders.", output)
            self.assertEqual(output.count("Backup directory created:"), 1)
            self.assertIn("Previous versions saved to", output)
            backups = list((Path(tmp) / ".skill-sync-backups").iterdir())
            self.assertEqual(len(backups), 1)
            for folder, original in zip(folders, before):
                self.assertFalse(folder.exists())
                self.assertTrue((folder.parent / "github-docs/SKILL.md").is_file())
                self.assertEqual(AUDIT["snapshot"](backups[0] / folder.relative_to(project)), original)

            repeat = subprocess.check_output(command, text=True)
            self.assertIn("Updated 0 of", repeat)
            self.assertNotIn("Removed", repeat)

    def test_unmanaged_excluded_skill_refuses_export(self):
        changes = {
            "edited": lambda folder: (folder / "SKILL.md").write_bytes(b"local edit"),
            "missing marker": lambda folder: (folder / ".skill-sync.json").unlink(),
            "invalid marker": lambda folder: (folder / ".skill-sync.json").write_bytes(b"{"),
        }
        for label, change in changes.items():
            with self.subTest(case=label), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp) / "project"
                # The intact first copy must also survive when the second is refused.
                change(self.previous_exports(project)[1])
                before = AUDIT["snapshot"](Path(tmp))
                result = subprocess.run([sys.executable, SCRIPT, "--project", project], capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"Unmanaged or edited skill", result.stderr)
                self.assertEqual(AUDIT["snapshot"](Path(tmp)), before)

    def test_zip_packaging(self):
        with tempfile.TemporaryDirectory() as tmp:
            out1 = Path(tmp) / "out1"
            out2 = Path(tmp) / "out2"
            subprocess.run([sys.executable, "-I", "-B", SCRIPT, "--zip", out1], check=True)
            subprocess.run([sys.executable, "-I", "-B", SCRIPT, "--zip", out2], check=True)

            sums1 = out1 / "SHA256SUMS.txt"
            sums2 = out2 / "SHA256SUMS.txt"
            self.assertEqual(sums1.read_bytes(), sums2.read_bytes())

            entries = []
            for line in sums1.read_text(encoding="utf-8").splitlines():
                digest, fname = line.split("  ", 1)
                entries.append((digest, fname))
            self.assertEqual(len(entries), 24)
            self.assertIn(f"{EXCLUDED}.zip", {fname for _, fname in entries})

            for digest, fname in entries:
                skill_name = fname[:-4]
                p1 = out1 / fname
                p2 = out2 / fname
                self.assertEqual(p1.read_bytes(), p2.read_bytes(), f"Non-deterministic zip: {fname}")
                self.assertEqual(hashlib.sha256(p1.read_bytes()).hexdigest(), digest)
                with zipfile.ZipFile(p1, "r") as zf:
                    self.assertIsNone(zf.testzip())
                    names = zf.namelist()
                    self.assertTrue(all(n.startswith(f"{skill_name}/") for n in names), fname)
                    self.assertIn(f"{skill_name}/SKILL.md", names)
                    self.assertFalse(any(n.endswith(".skill-sync.json") or "/__pycache__/" in n for n in names))

            with zipfile.ZipFile(out1 / "comprehensive-application-audit.zip", "r") as zf:
                expected = {f"comprehensive-application-audit/{p}" for p in AUDIT["RUNTIME"]}
                self.assertEqual(set(zf.namelist()), expected)

            # Stale managed zip is removed; unrelated zip is preserved.
            stale_name = "retired-skill.zip"
            (out1 / stale_name).write_bytes(b"stale")
            (out1 / "unrelated.zip").write_bytes(b"keep-me")
            sums1.write_bytes(sums1.read_bytes() + f"{'0' * 64}  {stale_name}\n".encode("utf-8"))
            subprocess.run([sys.executable, "-I", "-B", SCRIPT, "--zip", out1], check=True)
            self.assertFalse((out1 / stale_name).exists())
            self.assertEqual((out1 / "unrelated.zip").read_bytes(), b"keep-me")


class ConfigureCloudSyncTest(unittest.TestCase):
    """Replace the gh wrapper throughout, so no test reaches GitHub."""

    def setUp(self):
        spec = importlib.util.spec_from_file_location("configure_cloud_sync", CONFIGURE)
        self.mod = importlib.util.module_from_spec(spec)
        with mock.patch.object(sys, "dont_write_bytecode", True):
            spec.loader.exec_module(self.mod)

    def run_main(self, *argv, secrets=("SKILL_SYNC_TOKEN",), renamed=None, failing=()):
        calls = []

        def fake_gh(*args):
            calls.append(args)
            if args[0] in failing:
                raise RuntimeError(f"gh {args[0]} failed")
            if args[:2] == ("secret", "list"):
                return json.dumps([{"name": name} for name in secrets])
            if args[:2] == ("repo", "view"):
                return json.dumps({"nameWithOwner": (renamed or {}).get(args[2], args[2])})
            if args[:2] in (("variable", "list"), ("run", "list")):
                return "[]"
            return ""

        output = io.StringIO()
        with mock.patch.object(self.mod, "gh", fake_gh), contextlib.redirect_stdout(output):
            code = self.mod.main(list(argv))
        return code, calls, output.getvalue()

    def test_validate_targets(self):
        validate = self.mod.validate_targets
        targets = ["owner/two", "Owner-1/one.site_x"]
        self.assertEqual(validate(targets, "dvortsis/skills"), targets)
        for label, bad, message in [
            ("empty", [], "at least one"),
            ("no owner", ["project"], "Invalid target"),
            ("extra segment", ["owner/project/extra"], "Invalid target"),
            ("leading hyphen", ["-owner/project"], "Invalid target"),
            ("trailing newline", ["owner/project\n"], "Invalid target"),
            ("shell syntax", ["owner/$(id)"], "Invalid target"),
            ("non-string", [None], "Invalid target"),
            ("duplicate", ["owner/project", "Owner/Project"], "Duplicate"),
            ("source", ["Dvortsis/Skills"], "source repository"),
        ]:
            with self.subTest(case=label), self.assertRaisesRegex(ValueError, message):
                validate(bad, "dvortsis/skills")

    def test_set_targets(self):
        code, calls, _ = self.run_main("--set-targets", "owner/a", "owner/b")
        self.assertEqual(code, 0)
        self.assertIn(("variable", "set", "SKILL_TARGETS", "--repo", "dvortsis/skills",
                       "--body", '["owner/a", "owner/b"]'), calls)
        # A renamed repository must not hide the source repository.
        with self.assertRaisesRegex(ValueError, "source repository"):
            self.run_main("--set-targets", "owner/old", renamed={"owner/old": "dvortsis/skills"})

    def test_auto_merge_and_trigger(self):
        code, calls, output = self.run_main("--auto-merge", "false", "--trigger", "--repo", "me/skills", secrets=())
        self.assertEqual(code, 0)
        self.assertIn(("variable", "set", "SKILL_AUTO_MERGE", "--repo", "me/skills", "--body", "false"), calls)
        self.assertEqual(calls[-1], ("workflow", "run", "sync-skills.yml", "--repo", "me/skills"))
        self.assertIn("WARNING", output)
        self.assertIn("gh secret set SKILL_SYNC_TOKEN --repo me/skills", output)

    def test_list_distinguishes_missing_from_unreadable_token(self):
        code, calls, output = self.run_main("--list", secrets=("OTHER",))
        self.assertEqual(code, 0)
        self.assertTrue(all(call[1] == "list" for call in calls))
        self.assertIn("Contents: Read and write", output)
        self.assertIn("Pull requests: Read and write", output)
        self.assertNotIn("OTHER", output)

        code, _, output = self.run_main("--list", failing=("secret",))
        self.assertEqual(code, 1)
        self.assertIn("could not be checked", output)
        self.assertNotIn("is missing", output)


if __name__ == "__main__":
    unittest.main()
