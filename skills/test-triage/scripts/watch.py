#!/usr/bin/env python3
"""Watch a running test from the side, so an agent doesn't have to.

Run it in the background next to a test or a long run. It reads the run's progress, applies
the rules in an expectations file, keeps status.json current, and exits only when an agent is
needed:

  0   the run finished
  10  a trigger whose action is stop or escalate fired (see packet.json)
  20  heartbeat: no new input (no new event line, log match or progress-command output) for
      --heartbeat seconds. A stall is different: input keeps arriving but `done` doesn't move.
  30  input lost: the events or log file vanished or can't be read, or the progress command
      can't run
  40  --max-wait reached (for hosts that need a capped blocking call; restart it to go on)

Annotate triggers never exit: they're recorded in status.json and watch-events.jsonl.
The watcher never signals or stops any process; stopping a run is the agent's decision.

Progress comes from exactly one source:
  --events FILE                JSON lines the test appends (see references/run-record.md)
  --log FILE --progress-regex  a regex with a named group `done` (and optionally `total`, `step`)
  --progress-cmd ARGV...       a command, run without a shell, printing a number or a JSON object

Standard library only. Process and machine sampling read /proc and work on Linux only;
elsewhere those rules are listed as inactive in status.json.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as c  # noqa: E402

DEFAULT_ACTIONS = {
    "deadline": "escalate", "stall": "escalate", "disk_low": "escalate", "rss_high": "escalate",
    "run_failed": "escalate", "rate_low": "annotate", "rate_high": "annotate",
    "trend_drop": "annotate", "efficiency_drop": "annotate", "error": "annotate",
}
EXIT_DONE, EXIT_TRIGGER, EXIT_HEARTBEAT, EXIT_LOST, EXIT_MAX_WAIT = 0, 10, 20, 30, 40


class Watcher:
    """The rules, separated from I/O so they can be driven with synthetic time in tests."""

    def __init__(self, expect: dict, *, start_wall: float, has_cpu: bool, linux: bool, has_pid: bool):
        self.x = expect
        self.steps = [s["name"] for s in expect.get("steps", [])]
        self.step_cfg = {s["name"]: s for s in expect.get("steps", [])}
        self.hyst = max(1, int(expect.get("hysteresis", 3)))
        self.stall_s = float(expect.get("stall_s", 1800))
        self.trend_drop = float(expect.get("trend_drop", 0.3))
        self.eff_drop = float(expect.get("efficiency_drop", 0.3))
        self.alpha = float(expect.get("ewma_alpha", 0.3))
        self.deadline = c.parse_utc(expect["deadline"]) if expect.get("deadline") else None
        margin = float(expect.get("deadline_margin", 0.1))
        self.margin_s = margin * (self.deadline - start_wall) if self.deadline else 0.0
        self.start_wall = start_wall
        self.step = None
        self.step_t0 = None
        self.samples: list[dict] = []  # of the current step
        self.ewma = None
        self.early = None  # {"rate": r, "eff": e} for the current step
        self.last_done = None
        self.last_move = None
        self.pending: dict[tuple, int] = {}
        self.fired: set[tuple] = set()
        self.annotations: list[dict] = []
        self.errors_seen: set[str] = set()
        self.inactive = []
        if not self.deadline:
            self.inactive.append("deadline")
        if not has_cpu:
            self.inactive.append("efficiency_drop")
        if not linux:
            self.inactive.append("machine")
        if not (has_pid and linux):
            self.inactive.append("rss_high")

    def action(self, trigger: str) -> str:
        a = self.x.get("actions", {}).get(trigger, {})
        return a.get("do", DEFAULT_ACTIONS.get(trigger, "annotate")) if isinstance(a, dict) else str(a)

    def _check(self, trigger: str, cond: bool, mono: float, wall: float, value, expected, out: list,
               immediate=False) -> None:
        key = (trigger, self.step)
        if key in self.fired:
            return
        if not cond:
            self.pending.pop(key, None)
            return
        n = self.pending.get(key, 0) + 1
        self.pending[key] = n
        if n >= (1 if immediate else self.hyst):
            self.fired.add(key)
            ev = {"trigger": trigger, "step": self.step, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(wall)),
                  "value": value, "expected": expected, "do": self.action(trigger)}
            out.append(ev)
            if ev["do"] == "annotate":
                self.annotations.append(ev)

    def _enter_step(self, step: str, mono: float) -> None:
        self.step, self.step_t0 = step, mono
        self.samples, self.ewma, self.early = [], None, None
        self.last_done, self.last_move = None, mono

    def observe(self, mono: float, wall: float, p: dict | None, cpu_s: float | None = None,
                rss: int | None = None, disk_free: int | None = None, new_input: bool = True) -> list[dict]:
        """One evaluation. `p` is the latest progress {step, done, total, cpu_s, errors, status}."""
        out: list[dict] = []
        if p is None:
            return out
        step = p.get("step") or (self.steps[0] if self.steps else "run")
        if step != self.step:
            self._enter_step(step, mono)
        done, total = p.get("done"), p.get("total")
        if p.get("cpu_s") is not None:
            cpu_s = p["cpu_s"]
        for code in p.get("errors", []):
            if code not in self.errors_seen:
                self.errors_seen.add(code)
                self._check("error", True, mono, wall, code, None, out, immediate=True)
                self.fired.discard(("error", self.step))
        if p.get("status") == "failed":
            self._check("run_failed", True, mono, wall, p.get("code"), None, out, immediate=True)
        if done is None:
            return out
        if self.last_done is None or done != self.last_done:
            self.last_done, self.last_move = done, mono
        s = {"mono": mono, "done": done, "total": total, "cpu_s": cpu_s}
        if self.samples:
            prev = self.samples[-1]
            dt = mono - prev["mono"]
            if dt > 0:
                inst = (done - prev["done"]) / dt
                self.ewma = inst if self.ewma is None else self.alpha * inst + (1 - self.alpha) * self.ewma
        self.samples.append(s)
        first = self.samples[0]
        # the step's own early reference: its first 10 % of work, or its first 5 intervals
        if self.early is None and len(self.samples) >= 3:
            enough = (total and done - first["done"] >= 0.1 * total) or (not total and len(self.samples) >= 6)
            if enough and mono > first["mono"]:
                rate = (done - first["done"]) / (mono - first["mono"])
                eff = None
                if cpu_s is not None and first["cpu_s"] is not None and cpu_s > first["cpu_s"]:
                    eff = (done - first["done"]) / (cpu_s - first["cpu_s"])
                self.early = {"rate": rate, "eff": eff, "at": len(self.samples)}
        # stall: input arrives, done doesn't move
        if new_input:
            self._check("stall", mono - self.last_move >= self.stall_s, mono, wall,
                        round(mono - self.last_move), self.stall_s, out, immediate=True)
        # recent window for trend and efficiency
        w = self.samples[-(self.hyst + 2):]
        recent_rate = recent_eff = None
        if len(w) >= 2 and w[-1]["mono"] > w[0]["mono"]:
            recent_rate = (w[-1]["done"] - w[0]["done"]) / (w[-1]["mono"] - w[0]["mono"])
            if w[-1]["cpu_s"] is not None and w[0]["cpu_s"] is not None and w[-1]["cpu_s"] > w[0]["cpu_s"]:
                recent_eff = (w[-1]["done"] - w[0]["done"]) / (w[-1]["cpu_s"] - w[0]["cpu_s"])
        cfg = self.step_cfg.get(self.step, {})
        if self.early and recent_rate is not None and len(self.samples) > self.early["at"]:
            ref = self.early["rate"]
            self._check("trend_drop", ref > 0 and recent_rate < (1 - self.trend_drop) * ref, mono, wall,
                        round(recent_rate, 3), round(ref, 3), out)
        eff_ref = cfg.get("efficiency", [None])[0] if isinstance(cfg.get("efficiency"), list) else None
        if eff_ref is None and self.early:
            eff_ref = self.early["eff"]
        if eff_ref and recent_eff is not None and (self.early is None or len(self.samples) > self.early["at"]):
            self._check("efficiency_drop", recent_eff < (1 - self.eff_drop) * eff_ref, mono, wall,
                        round(recent_eff, 3), round(eff_ref, 3), out)
        band = cfg.get("rate")
        if band and self.ewma is not None and len(self.samples) >= 3:
            lo, hi = band
            self._check("rate_low", lo is not None and self.ewma < lo, mono, wall, round(self.ewma, 3), band, out)
            self._check("rate_high", hi is not None and self.ewma > hi, mono, wall, round(self.ewma, 3), band, out)
        # projection: this step's ETA plus the expected time of every later step
        self.eta = None
        if total and self.ewma and self.ewma > 0:
            self.eta = max(0.0, (total - done) / self.ewma)
        elif cfg.get("budget_s"):
            self.eta = max(0.0, cfg["budget_s"] - (mono - self.step_t0))
        later = 0.0
        if self.step in self.steps:
            for name in self.steps[self.steps.index(self.step) + 1:]:
                later += float(self.step_cfg[name].get("expected_s", 0))
        self.projected_end = wall + self.eta + later if self.eta is not None else None
        if self.deadline and self.projected_end is not None and len(self.samples) >= 3:
            limit = self.deadline - self.margin_s
            self._check("deadline", self.projected_end > limit, mono, wall,
                        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.projected_end)),
                        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(limit)), out)
        limits = self.x.get("limits", {})
        if disk_free is not None and limits.get("disk_free_min_bytes"):
            self._check("disk_low", disk_free < limits["disk_free_min_bytes"], mono, wall, disk_free,
                        limits["disk_free_min_bytes"], out)
        if rss is not None and limits.get("rss_max_bytes"):
            self._check("rss_high", rss > limits["rss_max_bytes"], mono, wall, rss, limits["rss_max_bytes"], out)
        return out


# ---------------------------------------------------------------- progress sources

class EventsSource:
    def __init__(self, path: str):
        self.path, self.offset, self.seen = Path(path), 0, False
        self.latest: dict | None = None

    def read(self):
        """Return (progress, new_input, lost)."""
        try:
            size = self.path.stat().st_size
        except OSError:
            return self.latest, False, self.seen
        self.seen = True
        if size < self.offset:
            self.offset = 0
        if size == self.offset:
            return self.latest, False, False
        with open(self.path, "rb") as f:
            f.seek(self.offset)
            chunk = f.read()
        cut = chunk.rfind(b"\n") + 1
        self.offset += cut
        errors = []
        for line in chunk[:cut].decode("utf-8", "replace").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if not isinstance(e, dict):
                continue
            kind = e.get("kind", "progress")
            if kind == "error":
                errors.append(str(e.get("code", "error")))
                continue
            p = dict(self.latest or {})
            for k in ("step", "done", "total", "cpu_s"):
                if k in e:
                    p[k] = e[k]
            if kind in ("done", "failed"):
                p["status"] = kind
                p["code"] = e.get("code")
            self.latest = p
        if self.latest is not None:
            self.latest = dict(self.latest, errors=errors)
        elif errors:
            self.latest = {"errors": errors}
        return self.latest, cut > 0, False


class LogSource:
    def __init__(self, path: str, regex: str):
        self.path, self.offset, self.seen = Path(path), 0, False
        self.rx = re.compile(regex)
        if "done" not in self.rx.groupindex:
            raise ValueError("--progress-regex needs a named group 'done'")
        self.latest = None

    def read(self):
        try:
            size = self.path.stat().st_size
        except OSError:
            return self.latest, False, self.seen
        self.seen = True
        if size < self.offset:
            self.offset = 0
        if size == self.offset:
            return self.latest, False, False
        with open(self.path, "rb") as f:
            f.seek(self.offset)
            chunk = f.read()
        cut = chunk.rfind(b"\n") + 1
        self.offset += cut
        new = False
        for m in self.rx.finditer(chunk[:cut].decode("utf-8", "replace")):
            g = m.groupdict()
            p = {"done": float(g["done"])}
            if g.get("total"):
                p["total"] = float(g["total"])
            if g.get("step"):
                p["step"] = g["step"]
            self.latest, new = p, True
        return self.latest, new, False


class CmdSource:
    def __init__(self, argv: list[str], timeout: float):
        self.argv, self.timeout, self.latest, self.probe_s = argv, timeout, None, 0.0

    def read(self):
        t0 = time.monotonic()
        try:
            r = subprocess.run(self.argv, capture_output=True, text=True, timeout=self.timeout, check=False)
        except FileNotFoundError:
            return self.latest, False, True
        except (subprocess.TimeoutExpired, OSError):
            return self.latest, False, False
        finally:
            self.probe_s += time.monotonic() - t0
        if r.returncode != 0:
            return self.latest, False, False
        text = r.stdout.strip()
        try:
            v = json.loads(text)
        except ValueError:
            return self.latest, False, False
        p = {"done": v} if isinstance(v, (int, float)) else v if isinstance(v, dict) else None
        if p is None or (p.get("done") is None and "status" not in p):
            return self.latest, False, False
        self.latest = p
        return p, True, False


# ---------------------------------------------------------------- process tree (Linux)

def _children_map() -> dict[int, list[int]]:
    kids: dict[int, list[int]] = {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                raw = Path(f"/proc/{d}/stat").read_text()
                ppid = int(raw[raw.rfind(")") + 2:].split()[1])
            except (OSError, ValueError, IndexError):
                continue
            kids.setdefault(ppid, []).append(int(d))
    return kids


def tree_usage(pid: int) -> tuple[float | None, int | None]:
    """CPU seconds and RSS summed over a process and its descendants (Linux only)."""
    if not c.IS_LINUX or not Path(f"/proc/{pid}").exists():
        return None, None
    kids, todo, seen = _children_map(), [pid], set()
    cpu, rss = 0.0, 0
    while todo:
        p = todo.pop()
        if p in seen:
            continue
        seen.add(p)
        cpu += c.process_cpu_s(p) or 0.0
        rss += c.process_rss(p) or 0
        todo.extend(kids.get(p, []))
    return cpu, rss


def resolve_pid(args) -> int | None:
    if args.pid:
        return args.pid
    try:
        if args.pidfile:
            return int(Path(args.pidfile).read_text().split()[0])
        if args.pid_cmd:
            r = subprocess.run(args.pid_cmd, capture_output=True, text=True, timeout=10, check=False)
            return int(r.stdout.split()[0]) if r.returncode == 0 and r.stdout.strip() else None
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None
    return None


# ---------------------------------------------------------------- main loop

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--events", help="JSON-lines file the test appends")
    src.add_argument("--log", help="log file to scan with --progress-regex")
    src.add_argument("--progress-cmd", nargs=argparse.REMAINDER, help="command printing progress (last option)")
    ap.add_argument("--progress-regex", help="regex with a named group 'done' (and optionally 'total', 'step')")
    ap.add_argument("--progress-timeout", type=float, default=30.0, help="seconds before a progress command is abandoned")
    ap.add_argument("--expect", help="expectations.json (see references/run-record.md)")
    ap.add_argument("--out", required=True, help="folder for status.json, watch-events.jsonl and packet.json")
    pid = ap.add_mutually_exclusive_group()
    pid.add_argument("--pid", type=int, help="process to sample with its descendants (Linux)")
    pid.add_argument("--pidfile", help="file holding the pid, re-read every interval (survives restarts)")
    pid.add_argument("--pid-cmd", nargs="+", help="command printing the pid, re-run every interval")
    ap.add_argument("--disk-path", help="path whose free space is checked (default: the expectations' limits.disk_path)")
    ap.add_argument("--interval", type=float, default=60.0, help="seconds between checks (minimum 10, except in --test-fast)")
    ap.add_argument("--heartbeat", type=float, default=1800.0, help="seconds without new input before exit 20")
    ap.add_argument("--max-wait", type=float, help="exit 40 after this many seconds")
    ap.add_argument("--test-fast", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.log and not a.progress_regex:
        ap.error("--log needs --progress-regex")
    interval = a.interval if a.test_fast else max(10.0, a.interval)
    expect = json.loads(Path(a.expect).read_text(encoding="utf-8")) if a.expect else {}
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    try:
        source = (EventsSource(a.events) if a.events else LogSource(a.log, a.progress_regex) if a.log
                  else CmdSource(a.progress_cmd, a.progress_timeout))
    except ValueError as e:
        ap.error(str(e))
    has_pid = bool(a.pid or a.pidfile or a.pid_cmd)
    disk_path = a.disk_path or expect.get("limits", {}).get("disk_path")
    start_mono, start_wall = c.monotonic(), time.time()
    fp = c.fingerprint()
    w = Watcher(expect, start_wall=start_wall, has_cpu=has_pid and c.IS_LINUX, linux=c.IS_LINUX, has_pid=has_pid)
    last_input = start_mono
    history: list[dict] = []
    prev_cpu = c.cpu_times()
    probe_s = 0.0

    def write_status(state: str, extra=None) -> None:
        p = source.latest or {}
        st = {
            "updated": c.utc_now(), "state": state, "run": expect.get("run"),
            "step": w.step, "done": p.get("done"), "total": p.get("total"),
            "rate": round(w.ewma, 4) if w.ewma is not None else None,
            "eta_s": round(getattr(w, "eta", None)) if getattr(w, "eta", None) is not None else None,
            "projected_end": (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(w.projected_end))
                              if getattr(w, "projected_end", None) else None),
            "deadline": expect.get("deadline"),
            "annotations": w.annotations[-20:], "rules_inactive": w.inactive,
            "platform_limited": not c.IS_LINUX,
            "watcher_cpu_s": round(c.own_cpu_s(), 3),
            "probe_s": round(probe_s + getattr(source, "probe_s", 0.0), 3),
            "last": history[-1] if history else None,
        }
        if extra:
            st.update(extra)
        c.write_json_atomic(out / "status.json", st)

    def finish(code: int, reason: str, trigger=None) -> int:
        packet = {"exit": code, "reason": reason, "trigger": trigger, "at": c.utc_now(),
                  "run": expect.get("run"), "step": w.step, "progress": source.latest,
                  "projected_end": (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(w.projected_end))
                                    if getattr(w, "projected_end", None) else None),
                  "deadline": expect.get("deadline"), "annotations": w.annotations,
                  "rules_inactive": w.inactive, "fingerprint": fp, "samples": history[-20:]}
        c.write_json_atomic(out / "packet.json", packet)
        write_status({0: "done", 10: "triggered", 20: "stale", 30: "lost", 40: "waiting"}[code])
        return code

    write_status("starting")
    while True:
        now_mono, now_wall = c.monotonic(), time.time()
        p, new_input, lost = source.read()
        if lost:
            return finish(EXIT_LOST, "input lost")
        if new_input:
            last_input = now_mono
        t0 = c.monotonic()
        proc = None
        cpu = rss = None
        if has_pid:
            pidv = resolve_pid(a)
            if pidv is not None:
                cpu, rss = tree_usage(pidv)
            proc = {"pid_present": cpu is not None, "cpu_s": round(cpu, 2) if cpu is not None else None, "rss": rss}
        cur = c.cpu_times()
        machine = c.cpu_shares(prev_cpu, cur)
        prev_cpu = cur
        if machine is not None:
            machine["mem_available"] = c.meminfo().get("MemAvailable")
        disk_free = shutil.disk_usage(disk_path).free if disk_path else None
        probe_s += c.monotonic() - t0
        if p is not None and p.get("cpu_s") is not None and "efficiency_drop" in w.inactive:
            w.inactive.remove("efficiency_drop")
        events = w.observe(now_mono, now_wall, p, cpu_s=cpu, rss=rss, disk_free=disk_free,
                           new_input=new_input)
        history.append({"t": c.utc_now(), "done": (p or {}).get("done"), "step": w.step,
                        "rate": round(w.ewma, 4) if w.ewma is not None else None,
                        "machine": machine, "process": proc, "disk_free": disk_free})
        del history[:-60]
        for ev in events:
            c.append_jsonl(out / "watch-events.jsonl", ev)
        stop = next((ev for ev in events if ev["do"] in ("stop", "escalate")), None)
        if stop:
            return finish(EXIT_TRIGGER, f"{stop['trigger']} ({stop['do']})", stop)
        if p is not None and p.get("status") == "done":
            return finish(EXIT_DONE, "run finished")
        if now_mono - last_input >= a.heartbeat:
            return finish(EXIT_HEARTBEAT, "no new input for the heartbeat")
        if a.max_wait and now_mono - start_mono >= a.max_wait:
            return finish(EXIT_MAX_WAIT, "max wait reached")
        write_status("running", {"machine": machine, "process": proc})
        time.sleep(interval)


if __name__ == "__main__":
    sys.exit(main())
