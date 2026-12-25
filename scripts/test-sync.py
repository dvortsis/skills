"""Exercise real exports in a disposable project, including conflict recovery."""
import hashlib
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("verify-skills.py")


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
            self.assertTrue((roots[0] / "application-interface-design/references/workflows-and-patterns.md").is_file())
            self.assertTrue((roots[1] / "application-interface-design/references/workflows-and-patterns.md").is_file())
            self.assertTrue((roots[0] / "data-visualization-design/references/tremor-implementation.md").is_file())
            self.assertTrue((roots[1] / "data-visualization-design/references/tremor-implementation.md").is_file())
            self.assertFalse((roots[0] / "lodestar-fleet").exists())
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


if __name__ == "__main__":
    unittest.main()
