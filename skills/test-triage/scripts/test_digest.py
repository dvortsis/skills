#!/usr/bin/env python3
"""Tests for digest.py: masking, codes, clustering and caps."""
from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import digest  # noqa: E402


def run(text, **kw):
    return digest.digest(io.StringIO(text), **kw)


def everything(d) -> str:
    return json.dumps(d)


class TestMasking(unittest.TestCase):
    def test_shapes_are_masked(self):
        d = run("connect to 192.168.1.20:8080 from fe80::1:2:3 user a.person@example.com\n"
                "open /home/someone/data/run.db and C:\\Users\\someone\\x.log\n"
                "hash 0123456789abcdef0123 token QUJDREVGR0hJSktMTU5PUFFSU1RVVldY\n"
                "host db01.internal.lan said \"Secret Movie 2024\"\n")
        text = everything(d)
        for leak in ("192.168", "fe80", "a.person", "example.com", "someone", "0123456789abcdef",
                     "QUJDREVG", "db01", "Secret Movie"):
            self.assertNotIn(leak, text)

    def test_codes_survive(self):
        d = run("ERROR search failed status=503 error=search_timeout q=\"Matrix\"\n"
                "GET /x HTTP/1.1\" 404 12\nprocess exited with code 137\n")
        self.assertEqual(d["codes"]["http"], {"503": 1, "404": 1})
        self.assertEqual(d["codes"]["exit"], {"137": 1})
        self.assertEqual(d["codes"]["kept"], {"error=search_timeout": 1})
        self.assertNotIn("Matrix", everything(d))
        self.assertIn("error=search_timeout", d["templates"][0]["template"])

    def test_short_quoted_and_non_identifier_values_are_masked(self):
        d = run('WARN reason="Matrix Reloaded" kind=a0b1c2d3e4f5 code="ok_code"\n' * 2)
        text = everything(d)
        self.assertNotIn("Matrix", text)
        self.assertNotIn("a0b1c2d3e4f5", text)
        self.assertIn("code=ok_code", text)

    def test_terms_file(self):
        with tempfile.TemporaryDirectory() as d:
            t = Path(d) / "terms.txt"
            t.write_text("# names\nAcme Widget\n")
            out = run("INFO loaded Acme Widget config\n" * 2, terms=digest.load_terms(str(t)))
        self.assertNotIn("Acme", everything(out))

    def test_unquoted_varying_words_become_wildcards(self):
        lines = "".join(f"WARN slow lookup for {n} took 9ms\n" for n in ("Fargo", "Heat", "Alien"))
        d = run(lines)
        self.assertEqual(d["templates"][0]["template"], "WARN slow lookup for <*> took <n>ms")
        for n in ("Fargo", "Heat", "Alien"):
            self.assertNotIn(n, everything(d))

    def test_rare_templates_show_shape_unless_reviewed(self):
        text = "INFO stored 5 rows\nINFO stored 6 rows\nERROR torrent Fargo rejected\n"
        d = run(text)
        self.assertNotIn("Fargo", everything(d))
        self.assertIn("ERROR <w> <w> <w>", everything(d))
        self.assertEqual(d["masked"]["rare_templates_as_shape"], 2)
        shown = run(text, show_rare=True)
        self.assertIn("Fargo", everything(shown))

    def test_a_line_repeated_verbatim_is_still_rare(self):
        d = run("ERROR torrent Fargo rejected\n" * 3)
        self.assertNotIn("Fargo", everything(d))
        d = run("WARN cache miss rate high\n" * 5)
        self.assertEqual(d["templates"][0]["template"], "WARN cache miss rate high")

    def test_terms_are_masked_before_codes_are_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp) / "terms.txt"
            t.write_text("SecretProj\n")
            terms = digest.load_terms(str(t))
        d = run("ERROR error=SecretProj code=SecretProj_down reason=ok_reason\n", terms=terms)
        self.assertNotIn("SecretProj", everything(d))
        self.assertEqual(d["codes"]["kept"], {"reason=ok_reason": 1})

    def test_compressed_ipv6_is_masked(self):
        d = run("peer fe80::1ff:fe23:4567:890a%eth0 and ::1 and 2001:db8::8a2e:370:7334 at 12:30:45\n" * 5)
        text = everything(d)
        for leak in ("fe80", "1ff", "890a", "2001", "db8", "7334"):
            self.assertNotIn(leak, text)
        self.assertIn("<ip>", text)


class TestStructure(unittest.TestCase):
    def test_levels_order_and_times(self):
        text = ("2026-01-01T00:00:00Z INFO a 1\n2026-01-01T00:00:01Z INFO a 2\n"
                "2026-01-01T00:00:05Z ERROR b failed 7\n2026-01-01T00:00:09Z ERROR b failed 8\n")
        d = run(text)
        top = d["templates"][0]
        self.assertEqual((top["level"], top["count"], top["first"], top["last"]),
                         ("ERROR", 2, "2026-01-01T00:00:05Z", "2026-01-01T00:00:09Z"))
        self.assertEqual(d["levels"], {"INFO": 2, "ERROR": 2})

    def test_caps_count_dropped(self):
        text = "".join(f"INFO kind{i} alpha beta gamma\n" * 2 for i in range(10))
        text += "".join(f"x{i} {'y ' * i}\n" for i in range(10))
        d = run(text, max_templates=3)
        self.assertEqual(len(d["templates"]), 3)
        self.assertEqual(d["dropped"]["templates"], d["templates_total"] - 3)
        self.assertGreater(d["dropped"]["lines"], 0)

    def test_explicit_level_wins(self):
        d = run("INFO test result: ok. 10 passed; 0 failed\n"
                "level=info msg=retrying after error\n"
                "warning: 3 errors found\n"
                "DEBUG retry failed once\n")
        self.assertEqual(d["levels"], {"INFO": 3, "WARN": 1})

    def test_ansi_and_blank_lines(self):
        d = run("\x1b[31mERROR\x1b[0m boom\n\n")
        self.assertEqual(d["levels"], {"ERROR": 1})


class TestCli(unittest.TestCase):
    def test_cli_text_and_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.log"
            f.write_text("ERROR status=500 error=boom_code\n")
            r = subprocess.run([sys.executable, str(HERE / "digest.py"), str(f)], capture_output=True,
                               text=True, timeout=60, check=False)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("error=boom_code", r.stdout)
            r = subprocess.run([sys.executable, str(HERE / "digest.py"), str(Path(d) / "nope.log")],
                               capture_output=True, text=True, timeout=60, check=False)
            self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
