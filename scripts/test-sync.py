"""Exercise real exports in a disposable project, including conflict recovery."""
import hashlib
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
import zipfile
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
            self.assertEqual(len(entries), 25)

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


if __name__ == "__main__":
    unittest.main()
