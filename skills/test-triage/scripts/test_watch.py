#!/usr/bin/env python3
"""Tests for watch.py. Rules are driven with synthetic time; the CLI is run end to end."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import _common as c  # noqa: E402
import watch  # noqa: E402

T0 = 1_800_000_000.0  # a fixed wall-clock origin for synthetic runs


def iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def run_series(w: watch.Watcher, step: str, total: float, rates, *, every=60.0, start=0.0,
               cores=3.9, work_per_cpu=None):
    """Feed one sample per interval; rates[i] is the rate during interval i. Returns events with their minute."""
    events, done, cpu = [], 0.0, 0.0
    for i, r in enumerate([None] + list(rates)):
        t = start + i * every
        if r is not None:
            done = min(total, done + r * every)
            cpu += cores * every if work_per_cpu is None else (r * every) / work_per_cpu(i)
        for ev in w.observe(t, T0 + t, {"step": step, "done": done, "total": total}, cpu_s=cpu):
            events.append((i, ev))
    return events


class TestRules(unittest.TestCase):
    def make(self, **over):
        x = {
            "run": "synthetic",
            "deadline": iso(T0 + 40 * 3600),
            "steps": [
                {"name": "write", "expected_s": 7 * 3600},
                {"name": "drain", "expected_s": 3.5 * 3600, "budget_s": 12 * 3600},
                {"name": "later", "expected_s": 25 * 3600},
            ],
            "hysteresis": 3,
        }
        x.update(over)
        return watch.Watcher(x, start_wall=T0, linux=True, has_pid=True)

    def test_slow_step_fires_projection_within_an_hour(self):
        # The drain starts at hour 7. At the expected rate it ends at 10.5 h and the run at 35.5 h.
        # At 0.6x the drain takes about 5.8 h; with 25 h after it the run ends past 40 h less 10 %.
        w = self.make()
        total = 29_000_000.0
        normal = total / (3.5 * 3600)
        events = run_series(w, "drain", total, [0.6 * normal] * 120, start=7 * 3600)
        deadline = [(i, e) for i, e in events if e["trigger"] == "deadline"]
        self.assertTrue(deadline, events)
        minute, ev = deadline[0]
        self.assertLessEqual(minute, 60)
        self.assertEqual(ev["do"], "escalate")

    def test_normal_step_does_not_fire(self):
        w = self.make()
        total = 29_000_000.0
        events = run_series(w, "drain", total, [total / (3.5 * 3600)] * 200, start=7 * 3600)
        self.assertEqual([e for _, e in events if e["trigger"] in ("deadline", "trend_drop")], [])

    def test_later_steps_count_in_the_projection(self):
        # The current step fits its own budget easily; only the later steps push the run past the deadline.
        x = {"deadline": iso(T0 + 10 * 3600), "deadline_margin": 0.0,
             "steps": [{"name": "a", "expected_s": 3600, "budget_s": 4 * 3600},
                       {"name": "b", "expected_s": 9.5 * 3600}]}
        w = watch.Watcher(x, start_wall=T0, linux=True, has_pid=False)
        events = run_series(w, "a", 1000.0, [1000.0 / 3600] * 10)
        self.assertIn("deadline", [e["trigger"] for _, e in events])

    def test_mid_step_drop_fires_trend_and_efficiency(self):
        w = self.make(deadline=None, window_s=300)  # a one-hour step: a five-minute window
        total = 1_000_000.0
        fast = total / 3600
        # 10 minutes at full rate, then 40 % slower while the CPU stays saturated
        rates = [fast] * 10 + [0.6 * fast] * 20
        events = run_series(w, "drain", total, rates)
        fired = {e["trigger"]: i for i, e in events}
        self.assertIn("trend_drop", fired)
        self.assertIn("efficiency_drop", fired)
        self.assertLessEqual(fired["trend_drop"], 10 + 6)
        self.assertEqual(w.action("trend_drop"), "annotate")
        self.assertTrue(all(e["do"] == "annotate" for _, e in events))

    def test_hysteresis_stops_flapping(self):
        x = {"steps": [{"name": "s", "rate": [90, None]}], "hysteresis": 3}
        w = watch.Watcher(x, start_wall=T0, linux=True, has_pid=False)
        w.alpha = 1.0  # the band sees each interval's rate directly
        rates = [100, 80, 100, 80, 100, 80, 100, 80, 100, 80]  # never three low in a row
        events = run_series(w, "s", 1e9, rates)
        self.assertNotIn("rate_low", [e["trigger"] for _, e in events])
        events = run_series(w, "s", 1e9, [80, 80, 80, 80], start=len(rates) * 60 + 60)
        self.assertEqual([e["trigger"] for _, e in events].count("rate_low"), 1)

    def test_stall_fires_once_and_respects_new_input(self):
        w = watch.Watcher({"stall_s": 600}, start_wall=T0, linux=True, has_pid=False)
        evs = []
        for i in range(30):
            evs += w.observe(i * 60.0, T0 + i * 60, {"step": "s", "done": 5, "total": 10})
        stalls = [e for e in evs if e["trigger"] == "stall"]
        self.assertEqual(len(stalls), 1)
        self.assertEqual(stalls[0]["do"], "escalate")

    def test_actions_table_overrides_defaults(self):
        x = {"actions": {"trend_drop": {"do": "stop", "authorised_by": "owner"}, "deadline": "annotate"}}
        w = watch.Watcher(x, start_wall=T0, linux=True, has_pid=False)
        self.assertEqual(w.action("trend_drop"), "stop")
        self.assertEqual(w.action("deadline"), "annotate")
        self.assertEqual(w.action("stall"), "escalate")

    def test_errors_annotate_once_per_code(self):
        w = watch.Watcher({}, start_wall=T0, linux=True, has_pid=False)
        evs = w.observe(0, T0, {"step": "s", "done": 1, "errors": ["search_timeout", "search_timeout"]})
        evs += w.observe(60, T0 + 60, {"step": "s", "done": 2, "errors": ["search_timeout", "disk_full"]})
        self.assertEqual([e["value"] for e in evs if e["trigger"] == "error"], ["search_timeout", "disk_full"])

    def test_failed_run_escalates(self):
        w = watch.Watcher({}, start_wall=T0, linux=True, has_pid=False)
        evs = w.observe(0, T0, {"step": "s", "done": 1, "status": "failed", "code": "oom"})
        self.assertEqual(evs[0]["trigger"], "run_failed")
        self.assertEqual(evs[0]["do"], "escalate")

    def test_inactive_rules_are_listed(self):
        w = watch.Watcher({}, start_wall=T0, linux=False, has_pid=False)
        for rule in ("deadline", "efficiency_drop", "machine", "rss_high"):
            self.assertIn(rule, w.inactive)


    def test_sparse_progress_does_not_fire(self):
        # Progress lands every fifth check (every 5 minutes, checks every minute) at the expected rate.
        # Read per check, four zero-rate intervals out of five would sink the rate and the projection.
        x = {"run": "sparse", "deadline": iso(T0 + 12 * 3600),
             "steps": [{"name": "s", "expected_s": 6 * 3600, "rate": [40.0, None]}]}
        w = watch.Watcher(x, start_wall=T0, linux=True, has_pid=False)
        total, rate, evs = 6 * 3600 * 50.0, 50.0, []
        for i in range(6 * 60):
            t = i * 60.0
            done = rate * (t - t % 300)
            evs += w.observe(t, T0 + t, {"step": "s", "done": done, "total": total}, new_input=(i % 5 == 0))
        self.assertEqual([e["trigger"] for e in evs], [])
        self.assertAlmostEqual(w.ewma, rate, delta=1)

    def test_sparse_progress_still_catches_a_real_drop(self):
        x = {"steps": [{"name": "s"}], "window_s": 600}
        w = watch.Watcher(x, start_wall=T0, linux=True, has_pid=False)
        done, evs = 0.0, []
        for i in range(240):
            t = i * 60.0
            if i % 5 == 0:
                done += (50.0 if i < 60 else 25.0) * 300
            evs += w.observe(t, T0 + t, {"step": "s", "done": done, "total": 1e9})
        fired = [e for e in evs if e["trigger"] == "trend_drop"]
        self.assertEqual(len(fired), 1)

    def test_state_round_trip_keeps_fired_and_early(self):
        x = {"run": "r1", "deadline": iso(T0 + 3600), "stall_s": 600, "steps": [{"name": "s"}]}
        w = watch.Watcher(x, start_wall=T0, linux=True, has_pid=False)
        evs = []
        for i in range(20):
            evs += w.observe(i * 60.0, T0 + i * 60, {"step": "s", "done": 10 * i if i < 8 else 70, "total": 1000})
        self.assertIn("stall", [e["trigger"] for e in evs])
        st = json.loads(json.dumps(w.save(19 * 60.0, T0 + 19 * 60)))
        # a new process: its monotonic clock starts somewhere else
        w2 = watch.Watcher(x, start_wall=T0 + 9999, linux=True, has_pid=False)
        w2.load(st, 5.0, T0 + 20 * 60)
        self.assertEqual(w2.start_wall, T0)
        self.assertEqual(w2.early, dict(w.early, mono=w2.early["mono"]))
        self.assertAlmostEqual(w2.last_move, 5.0 - (20 * 60 - 7 * 60))
        evs2 = w2.observe(65.0, T0 + 21 * 60, {"step": "s", "done": 70, "total": 1000})
        self.assertEqual(evs2, [])  # the stall already fired before the restart

    def test_mid_step_start_gets_an_early_reference(self):
        # The watcher (re)starts with the step 80 % done: six change points are enough.
        w = watch.Watcher({"steps": [{"name": "s"}]}, start_wall=T0, linux=True, has_pid=False)
        for i in range(7):
            w.observe(i * 60.0, T0 + i * 60, {"step": "s", "done": 800 + i, "total": 1000})
        self.assertIsNotNone(w.early)

    def test_unknown_step_and_partial_projection(self):
        x = {"deadline": iso(T0 + 99 * 3600),
             "steps": [{"name": "a", "expected_s": 60}, {"name": "b", "budget_s": 7200}, {"name": "c"}]}
        w = watch.Watcher(x, start_wall=T0, linux=True, has_pid=False)
        evs = []
        for i in range(5):
            evs += w.observe(i * 60.0, T0 + i * 60, {"step": "a", "done": i, "total": 100})
        self.assertTrue(w.projection_partial)
        self.assertGreaterEqual(w.projected_end, T0 + 4 * 60 + 7200)  # b's budget counts
        evs += w.observe(400.0, T0 + 400, {"step": "zz", "done": 1})
        self.assertEqual([e["trigger"] for e in evs], ["unknown_step"])

    def test_efficiency_inactive_until_cpu_is_seen(self):
        w = watch.Watcher({}, start_wall=T0, linux=True, has_pid=True)
        w.observe(0, T0, {"step": "s", "done": 1})
        self.assertIn("efficiency_drop", w.inactive)
        w.observe(60, T0 + 60, {"step": "s", "done": 2}, cpu_s=3.0)
        self.assertNotIn("efficiency_drop", w.inactive)

    def test_error_counts(self):
        w = watch.Watcher({}, start_wall=T0, linux=True, has_pid=False)
        w.observe(0, T0, {"step": "s", "done": 1, "errors": ["a", "a", "b"]})
        w.observe(60, T0 + 60, {"step": "s", "done": 1, "errors": ["a"]}, new_input=False)  # repeated read
        self.assertEqual(w.error_counts, {"a": 2, "b": 1})


class TestSources(unittest.TestCase):
    def test_events_source_reads_increments_and_detects_loss(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "events.jsonl"
            f.write_text('{"kind":"progress","step":"a","done":1,"total":4}\n{"kind":"error","code":"x"}\n')
            s = watch.EventsSource(str(f))
            p, new, lost = s.read()
            self.assertEqual((p["done"], p["errors"], new, lost), (1, ["x"], True, False))
            with open(f, "a") as h:
                h.write('{"kind":"done","step":"a","done":4,"total":4}\n{"kind":"progress","done":')
            p, new, lost = s.read()
            self.assertEqual((p["done"], p["status"], new), (4, "done", True))
            p, new, lost = s.read()
            self.assertFalse(new)  # the half-written last line waits for its newline
            f.unlink()
            self.assertTrue(s.read()[2])

    def test_log_source_regex(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "run.log"
            f.write_text("start\nstored 10 of 100\nnoise\nstored 25 of 100\n")
            s = watch.LogSource(str(f), r"stored (?P<done>\d+) of (?P<total>\d+)")
            p, new, _ = s.read()
            self.assertEqual((p["done"], p["total"], new), (25, 100, True))
            with self.assertRaises(ValueError):
                watch.LogSource(str(f), r"stored (\d+)")

    def test_cmd_source_number_json_timeout_and_missing(self):
        s = watch.CmdSource([sys.executable, "-c", "print(42)"], timeout=20)
        self.assertEqual(s.read()[0], {"done": 42})
        s = watch.CmdSource([sys.executable, "-c", "print('{\"done\": 3, \"total\": 9, \"step\": \"x\"}')"], 20)
        self.assertEqual(s.read()[0]["step"], "x")
        s = watch.CmdSource([sys.executable, "-c", "import time; time.sleep(30)"], timeout=0.5)
        p, new, lost = s.read()
        self.assertEqual((p, new, lost), (None, False, False))
        self.assertGreater(s.probe_s, 0.4)
        s = watch.CmdSource([sys.executable, "-c", "import json; print(json.dumps("
                             "{'done': 5, 'step': 'x', 'host': 'db1.corp', 'status': '/home/u/secret', 'code': 3}))"], 20)
        self.assertEqual(s.read()[0], {"done": 5, "step": "x", "code": 3})
        s = watch.CmdSource(["definitely-not-a-command-test-triage"], timeout=5)
        self.assertTrue(s.read()[2])


class TestPlatformAndSafety(unittest.TestCase):
    def test_never_signals_a_process(self):
        src = (HERE / "watch.py").read_text()
        for needle in ("os.kill", "send_signal", ".terminate(", ".kill(", "import signal"):
            self.assertNotIn(needle, src)

    def test_atomic_write_retries_on_permission_error(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "status.json"
            real = os.replace
            calls = {"n": 0}

            def flaky(a, b):
                calls["n"] += 1
                if calls["n"] < 3:
                    raise PermissionError("in use")
                return real(a, b)

            with mock.patch.object(c.os, "replace", flaky), mock.patch.object(c.time, "sleep", lambda s: None):
                c.write_json_atomic(target, {"ok": True})
            self.assertEqual(json.loads(target.read_text()), {"ok": True})
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["status.json"])

    def test_fingerprint_has_no_host_identity(self):
        fp = c.fingerprint()
        text = json.dumps(fp)
        import socket
        host = socket.gethostname()
        if host and len(host) > 3:
            self.assertNotIn(host, text)
        self.assertEqual(set(fp) - {"context"}, {"os", "arch", "cpu", "cores", "mem_gib", "id"})

    @unittest.skipUnless(c.IS_LINUX, "process sampling reads /proc")
    def test_tree_usage_includes_children(self):
        child = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)
        try:
            cpu, rss = watch.tree_usage(os.getpid())
            own = c.process_rss(os.getpid())
            deadline = time.monotonic() + 20
            while rss <= own and time.monotonic() < deadline:
                cpu, rss = watch.tree_usage(os.getpid())
            self.assertIsNotNone(cpu)
            self.assertGreater(rss, own)
        finally:
            child.communicate(b"")


class TestCli(unittest.TestCase):
    def run_watch(self, *args, timeout=60):
        return subprocess.run([sys.executable, str(HERE / "watch.py"), "--test-fast", "--interval", "0.05", *args],
                              capture_output=True, text=True, timeout=timeout, check=False)

    def test_done_exits_0_with_packet(self):
        with tempfile.TemporaryDirectory() as d:
            ev = Path(d) / "e.jsonl"
            ev.write_text('{"kind":"progress","step":"a","done":1,"total":2}\n{"kind":"done","step":"a","done":2}\n')
            r = self.run_watch("--events", str(ev), "--out", d, "--max-wait", "20")
            self.assertEqual(r.returncode, 0, r.stderr)
            packet = json.loads((Path(d) / "packet.json").read_text())
            self.assertEqual(packet["reason"], "run finished")
            status = json.loads((Path(d) / "status.json").read_text())
            self.assertEqual(status["state"], "done")
            self.assertTrue(status["updated"].endswith("Z"))

    def test_heartbeat_exits_20(self):
        with tempfile.TemporaryDirectory() as d:
            ev = Path(d) / "e.jsonl"
            ev.write_text('{"kind":"progress","step":"a","done":1}\n')
            r = self.run_watch("--events", str(ev), "--out", d, "--heartbeat", "0.3", "--max-wait", "20")
            self.assertEqual(r.returncode, 20, r.stderr)

    def test_annotate_does_not_exit(self):
        with tempfile.TemporaryDirectory() as d:
            ev = Path(d) / "e.jsonl"
            ev.write_text('{"kind":"error","code":"search_timeout"}\n{"kind":"progress","step":"a","done":1}\n')
            r = self.run_watch("--events", str(ev), "--out", d, "--max-wait", "1", "--heartbeat", "30")
            self.assertEqual(r.returncode, 40, r.stderr)
            status = json.loads((Path(d) / "status.json").read_text())
            self.assertEqual(status["annotations"][0]["value"], "search_timeout")

    def test_failed_run_exits_10(self):
        with tempfile.TemporaryDirectory() as d:
            ev = Path(d) / "e.jsonl"
            ev.write_text('{"kind":"failed","step":"a","done":1,"code":"oom"}\n')
            r = self.run_watch("--events", str(ev), "--out", d, "--max-wait", "20")
            self.assertEqual(r.returncode, 10, r.stderr)
            self.assertEqual(json.loads((Path(d) / "packet.json").read_text())["trigger"]["trigger"], "run_failed")

    def test_restart_resumes_without_refiring(self):
        with tempfile.TemporaryDirectory() as d:
            ev, ex = Path(d) / "e.jsonl", Path(d) / "x.json"
            ex.write_text(json.dumps({"run": "resume-test"}))
            ev.write_text('{"kind":"error","code":"search_timeout"}\n{"kind":"progress","step":"a","done":1}\n')
            r = self.run_watch("--events", str(ev), "--expect", str(ex), "--out", d, "--max-wait", "0.5")
            self.assertEqual(r.returncode, 40, r.stderr)
            self.assertTrue((Path(d) / "state.json").exists())
            (Path(d) / "watch-events.jsonl").unlink()
            r = self.run_watch("--events", str(ev), "--expect", str(ex), "--out", d, "--max-wait", "0.5")
            self.assertEqual(r.returncode, 40, r.stderr)
            self.assertFalse((Path(d) / "watch-events.jsonl").exists())  # nothing fired twice
            status = json.loads((Path(d) / "status.json").read_text())
            self.assertIsNotNone(status["resumed_from"])
            self.assertEqual(status["annotations"][0]["value"], "search_timeout")
            r = self.run_watch("--events", str(ev), "--expect", str(ex), "--out", d, "--max-wait", "0.5", "--fresh")
            self.assertTrue((Path(d) / "watch-events.jsonl").exists())

    def test_missing_progress_command_exits_30(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.run_watch("--out", d, "--max-wait", "20", "--progress-cmd", "definitely-not-a-command-test-triage")
            self.assertEqual(r.returncode, 30, r.stderr)


if __name__ == "__main__":
    unittest.main()
