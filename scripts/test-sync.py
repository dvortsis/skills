"""Exercise real exports in a disposable project, including conflict recovery."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("verify-skills.py")


class SyncTest(unittest.TestCase):
    def test_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            command = [sys.executable, SCRIPT, "--project", project]
            subprocess.run(command, check=True)
            roots = [project / app / "skills" for app in (".agents", ".claude")]
            self.assertEqual({p.name for p in roots[0].iterdir()}, {p.name for p in roots[1].iterdir()})
            self.assertTrue((roots[0] / "github-docs/scripts/preflight.py").is_file())
            self.assertFalse((roots[0] / "lodestar-fleet").exists())
            self.assertIn(b"Updated 0 of", subprocess.check_output(command))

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
