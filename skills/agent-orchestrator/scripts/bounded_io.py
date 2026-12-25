"""Bounded subprocess capture shared by CLI workers, discovery and JSON-RPC."""
from __future__ import annotations

import codecs
import os
import queue
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable

LIMIT = 16 * 1024 * 1024
CHUNK = 32768


class TerminationUnconfirmed(RuntimeError):
    """A child or its pipe owners may still be running."""


@dataclass
class Result:
    returncode: int
    stdout: str
    stderr: str
    error_kind: str = ""


def _terminate(proc: subprocess.Popen, deadline: float) -> bool:
    def remaining():
        return max(0.0, deadline - time.monotonic())

    confirmed = True
    try:
        if os.name == "nt":
            if proc.poll() is not None:
                return False  # launcher exited with open pipes, ancestry lost
            killer = subprocess.Popen(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            try:
                confirmed = killer.wait(timeout=remaining() / 2) == 0
            except subprocess.TimeoutExpired:
                killer.kill()
                try:
                    killer.wait(timeout=remaining() / 2)
                except subprocess.TimeoutExpired:
                    pass
                confirmed = False
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError:
        confirmed = False
    try:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=remaining())
    except (OSError, subprocess.TimeoutExpired):
        return False
    return confirmed


def run(cmd: list[str], *, input: str = "", timeout: float, cwd=None, env=None,
        on_line: Callable[[str, bool], None] | None = None, limit: int = LIMIT,
        requests: queue.Queue | None = None, finished: threading.Event | None = None) -> Result:
    """Capture limit bytes across pipes while parsing later events independently.

    Interactive callbacks queue the next request and signal finished. Each pipe
    has one owner since closing another thread's blocked stream can itself hang.
    """
    deadline = time.monotonic() + timeout
    if timeout <= 0:
        raise subprocess.TimeoutExpired(cmd, timeout)
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            cwd=cwd, env=env, bufsize=0, start_new_session=os.name != "nt",
                            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0)
    stop = threading.Event()
    invalid = threading.Event()
    oversized = threading.Event()
    guard = threading.Lock()
    captured = [bytearray(), bytearray()]
    remaining = limit

    def feed():
        try:
            with proc.stdin as stream:
                data = input
                while not stop.is_set():
                    view = memoryview(data.encode("utf-8"))
                    while view and not stop.is_set():
                        count = stream.write(view[:CHUNK])
                        if not count:
                            raise BrokenPipeError
                        view = view[count:]
                    if requests is None:
                        return
                    try:
                        data = requests.get(timeout=0.03)
                    except queue.Empty:
                        data = ""
        except (OSError, ValueError):
            if not stop.is_set():
                invalid.set()

    def drain(stream, err):
        nonlocal remaining
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        parts = []
        size = 0
        try:
            with stream:
                while True:
                    chunk = stream.read(CHUNK)
                    if chunk:
                        with guard:
                            keep = min(remaining, len(chunk))
                            captured[err].extend(chunk[:keep])
                            remaining -= keep
                            if keep < len(chunk):
                                oversized.set()
                    if on_line:
                        pieces = chunk.split(b"\n")
                        for i, piece in enumerate(pieces):
                            end = not chunk or i < len(pieces) - 1
                            size += len(piece)
                            if size <= limit:
                                parts.append(decoder.decode(piece, final=end))
                                if end and size:
                                    on_line("".join(parts), err)
                            else:
                                oversized.set()
                            if end:
                                decoder.reset()
                                parts.clear()
                                size = 0
                    if not chunk:
                        return
        except Exception:
            invalid.set()

    threads = [threading.Thread(target=target, args=args, daemon=True)
               for target, args in ((drain, (proc.stdout, False)), (drain, (proc.stderr, True)), (feed, ()))]
    started = []
    kind = ""
    try:
        for thread in threads:
            thread.start()
            started.append(thread)
        while True:
            if finished is not None and finished.is_set():
                # App servers normally exit on EOF. Wait only within the I/O
                # deadline, then fall through to bounded tree cleanup.
                stop.set()
                grace = min(deadline, time.monotonic() + 0.5)
                while time.monotonic() < grace and (proc.poll() is None or any(t.is_alive() for t in started)):
                    time.sleep(0.01)
                break
            if proc.poll() is not None:
                stop.set()
                if not any(thread.is_alive() for thread in started):
                    break
            if invalid.is_set():
                kind = "invalid_response"
                break
            left = deadline - time.monotonic()
            if left <= 0:
                kind = "timeout"
                break
            time.sleep(min(0.01, left))
    finally:
        stop.set()
        cleanup = time.monotonic() + 2
        if proc.poll() is None or any(t.is_alive() for t in started[:2]):
            if not _terminate(proc, cleanup):
                kind = "termination_unconfirmed"
        for thread in started:
            thread.join(max(0, cleanup - time.monotonic()))
            if thread.is_alive():
                kind = "termination_unconfirmed"
    if not kind and oversized.is_set():
        kind = "oversized_output"
    if not kind and invalid.is_set():
        kind = "invalid_response"
    return Result(proc.returncode if proc.returncode is not None else -1,
                  *(data.decode("utf-8", "replace") for data in captured), error_kind=kind)
