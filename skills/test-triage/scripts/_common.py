"""Shared helpers for test-triage's scripts. Standard library only (Python 3.10+)."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

IS_LINUX = sys.platform.startswith("linux")


def utc_now() -> str:
    """UTC time with a Z suffix, to the second."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso(ts: float) -> str:
    """A Unix timestamp as UTC with a Z suffix, to the second."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def parse_utc(text: str) -> float:
    """Parse an ISO 8601 time (Z or an offset) into a Unix timestamp."""
    text = text.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def write_json_atomic(path: Path, data) -> None:
    """Write JSON so a reader never sees a half-written file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, sort_keys=True)
            f.write("\n")
        for attempt in range(20):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                # Windows refuses to replace a file another process has open; retry briefly.
                if attempt == 19:
                    raise
                time.sleep(0.05 * (attempt + 1))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def append_jsonl(path: Path, record: dict) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, sort_keys=True) + "\n")


def fingerprint() -> dict:
    """Describe the machine coarsely, without naming it: never a hostname, user, path or address.

    `id` hashes only the coarse fields (OS family, architecture, CPU model, logical cores,
    memory in whole GiB), so runs on the same kind of machine compare. `context` holds the
    finer versions that go into a comparison's context diff but not into `id`.
    """
    cpu = platform.processor() or platform.machine()
    if IS_LINUX:
        try:
            for line in Path("/proc/cpuinfo").read_text().splitlines():
                if line.startswith("model name"):
                    cpu = line.split(":", 1)[1].strip()
                    break
        except OSError:
            pass
    mem = meminfo().get("MemTotal") if IS_LINUX else None
    fp = {
        "os": platform.system(),
        "arch": platform.machine(),
        "cpu": cpu,
        "cores": os.cpu_count(),
        "mem_gib": round(mem / 2**30) if mem else None,
    }
    fp["id"] = hashlib.sha256(json.dumps(fp, sort_keys=True).encode()).hexdigest()[:12]
    fp["context"] = {"kernel": platform.release(), "python": platform.python_version()}
    return fp


def meminfo() -> dict:
    """/proc/meminfo in bytes (Linux only; empty elsewhere)."""
    out = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, _, rest = line.partition(":")
            parts = rest.split()
            if parts:
                out[key] = int(parts[0]) * (1024 if len(parts) > 1 else 1)
    except (OSError, ValueError):
        pass
    return out


def cpu_times() -> list[int] | None:
    """The aggregate 'cpu' line of /proc/stat (Linux only)."""
    try:
        with open("/proc/stat", encoding="ascii") as f:
            first = f.readline().split()
        return [int(x) for x in first[1:]] if first and first[0] == "cpu" else None
    except (OSError, ValueError):
        return None


def cpu_shares(before: list[int] | None, after: list[int] | None) -> dict | None:
    """Busy, iowait and steal shares of all cores between two /proc/stat reads."""
    if not before or not after:
        return None
    d = [b - a for a, b in zip(before, after)]
    total = sum(d)
    if total <= 0:
        return None
    # user nice system idle iowait irq softirq steal ...
    idle = d[3] if len(d) > 3 else 0
    iowait = d[4] if len(d) > 4 else 0
    steal = d[7] if len(d) > 7 else 0
    return {
        "busy": round((total - idle - iowait) / total, 4),
        "iowait": round(iowait / total, 4),
        "steal": round(steal / total, 4),
    }


def process_cpu_s(pid: int) -> float | None:
    """User + system CPU seconds of a process and its waited-for children (Linux only)."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    fields = raw[raw.rfind(")") + 2:].split()
    try:
        ticks = sum(int(fields[i]) for i in (11, 12, 13, 14))
    except (IndexError, ValueError):
        return None
    return ticks / os.sysconf("SC_CLK_TCK")


def process_rss(pid: int) -> int | None:
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def own_cpu_s() -> float:
    t = os.times()
    return t.user + t.system


monotonic = time.monotonic
