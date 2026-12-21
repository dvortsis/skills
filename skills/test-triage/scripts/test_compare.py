#!/usr/bin/env python3
"""Tests for compare.py."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import compare  # noqa: E402

FP = {"id": "aaaaaaaaaaaa", "context": {"kernel": "6.1", "python": "3.12"}}
OTHER = {"id": "bbbbbbbbbbbb", "context": {"kernel": "6.1", "python": "3.12"}}


def record(ts, value=None, samples=None, fp=FP, accepted=True, commit="c1", better="higher"):
    m = {"unit": "rows/s", "better": better, "gate": True}
    if samples is not None:
        m["samples"] = samples
    else:
        m["value"] = value
    return {"schema": 1, "run": "drain", "ts": ts, "build": {"commit": commit, "dirty": False},
            "config_hash": "x", "fingerprint": fp, "accepted": accepted, "metrics": {"rate": m}}


class TestCheck(unittest.TestCase):
    def test_repeats_use_bootstrap_and_gate(self):
        hist = [record(f"2026-01-0{i}T00:00:00Z", samples=[100, 101, 99, 100, 102]) for i in range(1, 4)]
        res = compare.check(record("2026-02-01T00:00:00Z", samples=[60, 61, 59, 62, 60], commit="c2"), hist)
        row = res["rows"][0]
        self.assertEqual((row["evidence"], row["verdict"]), ("n>=5", "worse"))
        self.assertTrue(res["gate_failed"])
        self.assertIn("build", res["context_diff"])
        again = compare.check(record("2026-02-01T00:00:00Z", samples=[60, 61, 59, 62, 60]), hist)
        self.assertEqual(again["rows"][0]["ci95"], row["ci95"])  # seeded

    def test_noise_inside_the_interval_is_same(self):
        hist = [record("2026-01-01T00:00:00Z", samples=[100, 90, 110, 95, 105, 100])]
        res = compare.check(record("2026-02-01T00:00:00Z", samples=[98, 104, 93, 108, 100]), hist)
        self.assertEqual(res["rows"][0]["verdict"], "same")
        self.assertFalse(res["gate_failed"])

    def test_single_sample_is_labelled(self):
        hist = [record("2026-01-01T00:00:00Z", value=100)]
        res = compare.check(record("2026-02-01T00:00:00Z", value=70), hist)
        row = res["rows"][0]
        self.assertEqual((row["evidence"], row["verdict"]), ("single-sample", "worse"))
        res = compare.check(record("2026-02-01T00:00:00Z", value=90), hist)
        self.assertEqual(res["rows"][0]["verdict"], "same")  # inside the 15 % few-sample band

    def test_other_machine_kind_never_gates(self):
        hist = [record("2026-01-01T00:00:00Z", value=100, fp=OTHER)]
        res = compare.check(record("2026-02-01T00:00:00Z", value=50), hist)
        self.assertEqual(res["rows"][0]["verdict"], "no-baseline")
        self.assertEqual(res["cross_environment"][0]["evidence"], "cross-environment")
        self.assertFalse(res["gate_failed"])
        self.assertEqual(res["gate_unchecked"], ["rate"])

    def test_only_last_k_accepted(self):
        hist = [record(f"2026-01-{i:02d}T00:00:00Z", value=v) for i, v in [(1, 10), (2, 100), (3, 100)]]
        res = compare.check(record("2026-02-01T00:00:00Z", value=100), hist, k=2)
        self.assertEqual(res["rows"][0]["baseline"], 100)
        with tempfile.TemporaryDirectory() as d:
            Path(d, "a.json").write_text(json.dumps(record("2026-01-01T00:00:00Z", value=1, accepted=False)))
            self.assertEqual(compare.load_history(Path(d)), [])

    def test_lower_is_better(self):
        hist = [record("2026-01-01T00:00:00Z", value=100, better="lower")]
        res = compare.check(record("2026-02-01T00:00:00Z", value=130, better="lower"), hist)
        self.assertEqual(res["rows"][0]["verdict"], "worse")


class TestFirstRun(unittest.TestCase):
    def test_log_log_prior_and_warn_only(self):
        priors = {"target_scale": 1e8, "metrics": {"rate": {"points": [
            {"scale": 1e6, "value": 1000}, {"scale": 1e7, "value": 800}]}}}
        self.assertAlmostEqual(compare.predict(priors["metrics"]["rate"]["points"], 1e8, "constant"), 640, places=3)
        res = compare.first_run(record("2026-02-01T00:00:00Z", value=300), priors)
        row = res["rows"][0]
        self.assertEqual((row["evidence"], row["verdict"]), ("prior", "worse"))
        self.assertFalse(res["gate_failed"])

    def test_single_point_scaling(self):
        self.assertEqual(compare.predict([{"scale": 10, "value": 5}], 100, "constant"), 5)
        self.assertEqual(compare.predict([{"scale": 10, "value": 5}], 100, "linear"), 50)


class TestCli(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([sys.executable, str(HERE / "compare.py"), *args],
                              capture_output=True, text=True, timeout=60, check=False)

    def test_accept_then_check_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            hist = Path(d) / "history"
            base = Path(d) / "base.json"
            base.write_text(json.dumps(record("2026-01-01T00:00:00Z", value=100, accepted=False)))
            self.assertEqual(self.cli("accept", str(base), "--history", str(hist), "--by", "runner").returncode, 0)
            stored = json.loads(next(hist.glob("*.json")).read_text())
            self.assertTrue(stored["accepted"] and stored["accepted_at"].endswith("Z"))
            slow = Path(d) / "slow.json"
            slow.write_text(json.dumps(record("2026-02-01T00:00:00Z", value=50, accepted=False)))
            r = self.cli("check", str(slow), "--history", str(hist))
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("single-sample", r.stdout)
            other = Path(d) / "other.json"
            other.write_text(json.dumps(record("2026-02-02T00:00:00Z", value=100, fp=OTHER, accepted=False)))
            self.assertEqual(self.cli("accept", str(other), "--history", str(hist), "--by", "runner").returncode, 2)
            self.assertEqual(self.cli("accept", str(other), "--history", str(hist), "--by", "runner",
                                      "--cross-env").returncode, 0)

    def test_unchecked_gate_exits_3_and_missing_history_exits_2(self):
        with tempfile.TemporaryDirectory() as d:
            hist = Path(d) / "history"
            hist.mkdir()
            run = Path(d) / "run.json"
            run.write_text(json.dumps(record("2026-02-01T00:00:00Z", value=50, accepted=False)))
            r = self.cli("check", str(run), "--history", str(hist))
            self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
            self.assertIn("gate unchecked: rate", r.stdout)
            r = self.cli("check", str(run), "--history", str(Path(d) / "typo"))
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_bad_input_exits_2(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "bad.json"
            bad.write_text("{not json")
            self.assertEqual(self.cli("check", str(bad), "--history", d).returncode, 2)


if __name__ == "__main__":
    unittest.main()
