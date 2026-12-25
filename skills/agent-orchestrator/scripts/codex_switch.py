#!/usr/bin/env python3
"""Codex Switch (VS Code extension) helpers: detect, read usage, switch profiles, wait for resets.

Used by dispatch.py (--codex-status, --codex-switch, --codex-wait, --auto-switch).
Never prints tokens, emails, or account identifiers: profiles are reported by display name only.

Background (Codex Switch 1.4.x, extension id woozy-masta.codex-switch):
- Profile metadata: profiles.json (remoteFiles: ~/.codex-switch/; secretStorage: VS Code globalStorage).
- Profile tokens: remoteFiles -> ~/.codex-switch/profiles/<id>.json ({..., "authJson": {...}});
  secretStorage -> VS Code SecretStorage (not readable from a terminal).
- Cached usage: ~/.codex-switch/maintenance/v1/<scope>/profiles/<sha256(profile id)>.json.
- The extension watches <CODEX_HOME>/auth.json; when it changes and matches a saved profile, that
  profile becomes active and refreshed tokens are written back to it.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import errno
import math
import queue
import secrets
import threading
from contextlib import ExitStack, contextmanager, suppress

import bounded_io
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

EXTENSION_PREFIX = "woozy-masta.codex-switch-"
USAGE_LIMIT_PATTERNS = (
    re.compile(r"usage_limit_exceeded", re.IGNORECASE),
    re.compile(r"hit your usage limit", re.IGNORECASE),
)
SLOT_COUNT = 8


# ---------------------------------------------------------------------------
# Environment discovery
# ---------------------------------------------------------------------------

def is_vscode_session(env: dict[str, str] | None = None) -> bool:
    """True when running inside VS Code (integrated terminal or an extension-hosted agent)."""
    env = os.environ if env is None else env
    if env.get("TERM_PROGRAM", "").lower() == "vscode":
        return True
    return any(env.get(k) for k in ("VSCODE_PID", "VSCODE_IPC_HOOK", "VSCODE_IPC_HOOK_CLI", "VSCODE_GIT_IPC_HANDLE"))


def find_extension(home: Path) -> Path | None:
    """Return the newest installed Codex Switch extension directory, if any."""
    found: list[Path] = []
    for base in (".vscode", ".vscode-insiders", ".vscode-server", ".vscode-server-insiders"):
        ext_dir = home / base / "extensions"
        if ext_dir.is_dir():
            found.extend(p for p in ext_dir.iterdir() if p.is_dir() and p.name.startswith(EXTENSION_PREFIX))
    if not found:
        return None
    return sorted(found, key=lambda p: _version_key(p.name[len(EXTENSION_PREFIX):]))[-1]


def _version_key(text: str) -> tuple[int, ...]:
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r"[.\-]", text))


def vscode_user_dir(home: Path, env: dict[str, str] | None = None) -> Path:
    """VS Code (stable) user data directory for the current platform."""
    env = os.environ if env is None else env
    if sys.platform == "win32":
        return Path(env.get("APPDATA", str(home / "AppData" / "Roaming"))) / "Code" / "User"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Code" / "User"
    return home / ".config" / "Code" / "User"


def load_jsonc(text: str) -> Any:
    """Parse VS Code settings JSON with // and /* */ comments and trailing commas."""
    out: list[str] = []
    i, n, in_str = 0, len(text), False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            if ch in "]}":
                j = len(out) - 1
                while j >= 0 and out[j].isspace():
                    j -= 1
                if j >= 0 and out[j] == ",":
                    del out[j]
            out.append(ch)
            i += 1
    cleaned = "".join(out)
    return json.loads(cleaned) if cleaned.strip() else {}


def read_settings(user_dir: Path) -> dict[str, Any]:
    path = user_dir / "settings.json"
    try:
        loaded = load_jsonc(path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {"codexSwitch.storageMode": "unsupported"}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return {"codexSwitch.storageMode": "unsupported"}


def resolve_storage_mode(settings: dict[str, Any], env: dict[str, str] | None = None) -> str:
    """Mirror the extension: auto -> remoteFiles in SSH remote sessions, otherwise secretStorage."""
    env = os.environ if env is None else env
    mode = settings.get("codexSwitch.storageMode", "auto")
    if mode in ("remoteFiles", "secretStorage"):
        return mode
    if mode != "auto":
        return "unsupported"
    return "remoteFiles" if env.get("SSH_CONNECTION") and env.get("VSCODE_IPC_HOOK_CLI") else "secretStorage"


def codex_home(home: Path, env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    value = env.get("CODEX_HOME", "").strip()
    return (Path(value).expanduser() if value else home / ".codex").resolve()


# ---------------------------------------------------------------------------
# Profiles and identity
# ---------------------------------------------------------------------------

def profiles_index_path(mode: str, home: Path, user_dir: Path) -> Path:
    if mode == "remoteFiles":
        return home / ".codex-switch" / "profiles.json"
    return user_dir / "globalStorage" / "woozy-masta.codex-switch" / "profiles.json"


def load_profiles(path: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    profiles = data.get("profiles") if isinstance(data, dict) else None
    if not isinstance(profiles, list) or any(not isinstance(p, dict) or not isinstance(p.get("id"), str)
                                            or not isinstance(p.get("name"), str) for p in profiles):
        return []
    return profiles


def _jwt_claims(token: Any) -> dict[str, Any]:
    if not isinstance(token, str) or token.count(".") < 2:
        return {}
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except (ValueError, json.JSONDecodeError):
        return {}
    return claims if isinstance(claims, dict) else {}


def auth_identity(auth_json: dict[str, Any] | None) -> dict[str, str]:
    """Identity fields from an auth.json payload (kept in memory only; never printed)."""
    if not isinstance(auth_json, dict):
        return {}
    tokens = auth_json.get("tokens") if isinstance(auth_json.get("tokens"), dict) else {}
    claims = _jwt_claims(tokens.get("id_token"))
    openai = claims.get("https://api.openai.com/auth") if isinstance(claims.get("https://api.openai.com/auth"), dict) else {}
    if tokens.get("account_id") and openai.get("chatgpt_account_id") not in (None, tokens["account_id"]):
        return {}
    ident = {
        "chatgptUserId": openai.get("chatgpt_user_id"),
        "userId": openai.get("user_id"),
        "subject": claims.get("sub"),
        "accountId": tokens.get("account_id") or openai.get("chatgpt_account_id"),
        "email": claims.get("email"),
    }
    return {k: str(v) for k, v in ident.items() if isinstance(v, str) and v}


def consistent(identity, profile):
    """Require positive user evidence and reject every overlapping conflict."""
    keys = ("chatgptUserId", "userId", "subject", "accountId", "email")
    shared = [k for k in keys if identity.get(k) and profile.get(k)]
    for k in shared:
        if not isinstance(profile[k], str):
            return False
        if k == "email":
            if identity[k].casefold() != profile[k].casefold():
                return False
        elif identity[k] != profile[k]:
            return False
    return bool(set(shared).intersection(keys[:3]) or {"accountId", "email"} <= set(shared))


def match_profile(identity: dict[str, str], profiles: list[dict[str, Any]]) -> dict[str, Any] | None:
    matches = [p for p in profiles if consistent(identity, p)]
    return matches[0] if len(matches) == 1 else None


def complete(auth):
    tokens = auth.get("tokens") if isinstance(auth, dict) else None
    return isinstance(tokens, dict) and all(isinstance(tokens.get(k), str) and tokens[k].strip()
                                            for k in ("id_token", "access_token", "refresh_token"))


def label(profile):
    name = (profile or {}).get("name", "")
    if not isinstance(name, str) or not re.fullmatch(r"[\w .()-]{1,80}", name) or name.startswith("sk-"):
        return None
    return name


def failure(kind, message):
    return {"ok": False, "error_kind": kind, "error": message}


def manual_switch(status):
    for row in status["profiles"]:
        if not row["active"] and row["usage_state"] == "available":
            return dict(failure("usage_limit_manual_switch", "Switch profiles in VS Code."),
                        profile_with_usage=row["name"], switch_blocker=status["switch_blocker"])
    return None


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None


# ---------------------------------------------------------------------------
# Usage
# ---------------------------------------------------------------------------

def _window(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    used = raw.get("usedPercent", raw.get("used_percent"))
    if type(used) not in (int, float) or not 0 <= used <= 100:
        return None
    resets = raw.get("resetsAt", raw.get("resets_at"))
    if resets is not None and (type(resets) not in (int, float) or not 0 <= resets <= 253402300799):
        return None
    return {
        "used_percent": float(used),
        "resets_at": int(resets) if isinstance(resets, (int, float)) else None,
        "window_mins": raw.get("windowDurationMins", raw.get("window_minutes")),
    }


def normalize_live(result: Any) -> dict[str, Any]:
    """Normalize an app-server account/rateLimits/read result."""
    result = result if isinstance(result, dict) else {}
    limits = result.get("rateLimits") if isinstance(result.get("rateLimits"), dict) else {}
    credits = result.get("rateLimitResetCredits") if isinstance(result.get("rateLimitResetCredits"), dict) else {}
    windows = {key: _window(limits.get(key)) for key in ("primary", "secondary")}
    allowed = result.get("ordinaryUsageAllowed", True)
    reached = limits.get("rateLimitReachedType")
    if (not any(windows.values()) or not isinstance(allowed, bool)
            or (reached is not None and not isinstance(reached, str))
            or any(limits.get(k) is not None and not w for k, w in windows.items())):
        return {}
    count = credits.get("availableCount")
    return dict(windows, reached_type=reached, ordinary_usage_allowed=allowed,
                reset_credits_available=count if type(count) is int else 0)


def normalize_cached(state: Any) -> dict[str, Any]:
    return normalize_live({"rateLimits": state.get("rateLimits")} if isinstance(state, dict) else {})


def usage_state(usage, now):
    if (not isinstance(usage, dict) or not (usage.get("primary") or usage.get("secondary"))
            or not isinstance(usage.get("ordinary_usage_allowed", True), bool)
            or (usage.get("reached_type") is not None and not isinstance(usage["reached_type"], str))):
        return "unknown"
    for key in ("primary", "secondary"):
        window = usage.get(key)
        if window is not None and (not isinstance(window, dict) or "resets_at" not in window
                                   or "used_percent" not in window or not _window(window)):
            return "unknown"
    return "exhausted" if is_exhausted(usage, now) else "available"


def exhausted_windows(usage: dict[str, Any], now: float) -> list[dict[str, Any]]:
    """Windows that are at 100% and have not reset yet."""
    out = []
    for key in ("primary", "secondary"):
        w = usage.get(key)
        if w and w["used_percent"] >= 100 and (w["resets_at"] is None or w["resets_at"] > now):
            out.append(w)
    return out


def is_exhausted(usage: dict[str, Any], now: float) -> bool:
    if exhausted_windows(usage, now):
        return True
    return bool(usage.get("reached_type")) or not usage.get("ordinary_usage_allowed", True)


def available_at(usage: dict[str, Any], now: float) -> int | None:
    """Unix time when an exhausted profile should have usage again (None if unknown or available)."""
    if not is_exhausted(usage, now):
        return None
    windows = exhausted_windows(usage, now)
    if not windows:  # reached_type set without a full window: fall back to the soonest known reset
        windows = [w for w in (usage.get("primary"), usage.get("secondary")) if w and w["resets_at"]]
        return min((w["resets_at"] for w in windows), default=None)
    resets = [w["resets_at"] for w in windows if w["resets_at"]]
    return max(resets) if resets else None


def cached_usage(home: Path, profile_id: str) -> tuple[dict[str, Any] | None, float | None]:
    """Freshest cached usage for a profile across maintenance scopes: (usage, last_success_epoch)."""
    root = home / ".codex-switch" / "maintenance" / "v1"
    name = hashlib.sha256(profile_id.encode("utf-8")).hexdigest() + ".json"
    best: tuple[dict[str, Any] | None, float | None] = (None, None)
    if not root.is_dir():
        return best
    for scope in root.iterdir():
        state = read_json(scope / "profiles" / name)
        if not isinstance(state, dict) or state.get("status") != "success":
            continue
        last = state.get("lastSuccessAt")
        last_s = float(last) / 1000.0 if isinstance(last, (int, float)) else 0.0
        if best[1] is None or last_s > best[1]:
            best = (normalize_cached(state), last_s)
    return best


def codex_app_server_cmd(codex_exe: str) -> list[str]:
    if sys.platform == "win32" and codex_exe.lower().endswith((".cmd", ".bat")):
        return ["cmd", "/d", "/c", codex_exe, "app-server"]
    return [codex_exe, "app-server"]


def probe_live_usage(codex_exe: str, codex_home_dir: Path, timeout: float = 45.0, *, env=None) -> dict:
    requests = queue.Queue()
    finished = threading.Event()
    result = {}
    expected = 1

    def receive(line, err):
        nonlocal expected, result
        if err or finished.is_set():
            return
        try:
            obj = json.loads(line)
        except ValueError:
            return
        if not isinstance(obj, dict) or obj.get("id") != expected:
            return
        if "error" in obj or not isinstance(obj.get("result"), dict):
            finished.set()
        elif expected == 1:
            expected = 2
            requests.put('{"id":2,"method":"account/rateLimits/read"}\n')
        else:
            result = normalize_live(obj["result"])
            finished.set()

    init = {"id": 1, "method": "initialize", "params": {
        "clientInfo": {"name": "agent-orchestrator", "title": None, "version": "1"},
        "capabilities": {"experimentalApi": False, "optOutNotificationMethods": []}}}
    proc = bounded_io.run(codex_app_server_cmd(codex_exe), timeout=timeout,
                          env=dict(os.environ if env is None else env, CODEX_HOME=str(codex_home_dir)),
                          input=json.dumps(init) + "\n", requests=requests, finished=finished, on_line=receive)
    if proc.error_kind == "termination_unconfirmed":
        raise bounded_io.TerminationUnconfirmed
    return {} if proc.error_kind else result


def is_usage_limit_text(stdout_text: str, stderr_text: str = "") -> bool:
    """Detect a Codex usage-limit failure from `codex exec --json` error events or stderr.

    Agent reply text is ignored so a worker *discussing* usage limits is not misread as a failure.
    """
    for line in (stdout_text or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict) or obj.get("type") not in ("error", "turn.failed", "task_complete", "turn.completed"):
            continue
        blob = json.dumps({k: v for k, v in obj.items() if k in ("message", "error", "codex_error_info")})
        if any(p.search(blob) for p in USAGE_LIMIT_PATTERNS):
            return True
    return any(p.search(stderr_text or "") for p in USAGE_LIMIT_PATTERNS)


# ---------------------------------------------------------------------------
# Context
# ---------------------------------------------------------------------------

class CodexSwitch:
    """Resolved Codex Switch context for this machine/session."""

    def __init__(self, home: Path | None = None, env: dict[str, str] | None = None,
                 codex_exe: str | None = None, prober: Callable[[str, Path], dict[str, Any]] | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self.env = dict(os.environ if env is None else env)
        self.home = (home or Path.home()).resolve()
        self.coordination_timeout = 60.0
        self.deadline = math.inf
        self.expected = None
        self.exhaustion = {}
        self.clock = clock
        self.settle_seconds = 1.5  # let the extension's auth.json watcher reconcile
        self.capture_wait_seconds = 6.0  # max wait for the extension to save refreshed live tokens
        self.codex_exe = codex_exe or shutil.which("codex") or "codex"
        self.prober = prober
        self.extension = find_extension(self.home)
        self.vscode = is_vscode_session(self.env)
        self.user_dir = vscode_user_dir(self.home, self.env)
        self.settings = read_settings(self.user_dir)
        self.storage_mode = resolve_storage_mode(self.settings, self.env)
        self.codex_home = codex_home(self.home, self.env)
        self.env["CODEX_HOME"] = str(self.codex_home)
        self.auth_path = self.codex_home / "auth.json"
        self.wsl = sys.platform == "win32" and self.settings.get("chatgpt.runCodexInWindowsSubsystemForLinux") is True
        self.index = profiles_index_path(self.storage_mode, self.home, self.user_dir)
        self.profiles = load_profiles(self.index)

    # -- capability ---------------------------------------------------------
    @property
    def available(self) -> bool:
        return bool(self.extension) and self.vscode and len(self.profiles) >= 1

    def switch_blocker(self) -> str:
        if not self.extension:
            return "Codex Switch extension is not installed."
        if not self.vscode:
            return "Not running inside VS Code."
        if self.wsl:
            return "chatgpt.runCodexInWindowsSubsystemForLinux is on; switch from the Codex Switch status bar instead."
        if self.storage_mode == "unsupported":
            return "Cannot establish Codex Switch storage mode."
        if self.storage_mode != "remoteFiles":
            return ("Codex Switch stores tokens in VS Code SecretStorage, which a terminal cannot read. "
                    "Ask the user to switch from the status bar, or to move to remoteFiles once: "
                    "'Codex Switch: Export Settings' -> set codexSwitch.storageMode to remoteFiles -> "
                    "'Codex Switch: Import Settings'.")
        if len(self.profiles) < 2:
            return "Fewer than two Codex Switch profiles are saved."
        return ""

    # -- state --------------------------------------------------------------
    def remaining(self, seconds):
        return min(seconds, max(0, self.deadline - time.monotonic()))

    def worker_slot(self, strict=False):
        return coordination(self.codex_home, strict=strict, timeout=self.remaining(self.coordination_timeout))

    def reload(self):
        self.profiles = load_profiles(self.index)

    def valid_index(self):
        names = [p["name"].strip().casefold() for p in self.profiles]
        ids = [p["id"].casefold() for p in self.profiles]
        return (all(names) and len(set(names)) == len(names) and len(set(ids)) == len(ids)
                and all(re.fullmatch(r"[a-z0-9_-]{1,128}", i) for i in ids))

    def active_profile(self):
        return match_profile(auth_identity(read_json(self.auth_path)), self.profiles)

    def _profile_path(self, profile):
        store = self.home / ".codex-switch" / "profiles"
        pid = profile["id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", pid):
            return None
        path = store / (pid + ".json")
        if path.resolve() != path or path.is_symlink():
            return None
        return path

    def _profile_auth(self, profile):
        path = self._profile_path(profile)
        stored = read_json(path) if path else None
        if not isinstance(stored, dict):
            return None
        if "authJson" in stored:
            return stored["authJson"] if complete(stored["authJson"]) else None
        tokens = {"id_token": stored.get("idToken"), "access_token": stored.get("accessToken"),
                  "refresh_token": stored.get("refreshToken"), "account_id": stored.get("accountId")}
        return {"tokens": tokens} if complete({"tokens": tokens}) else None

    def pin(self, name):
        self.reload()
        if self.storage_mode != "remoteFiles" or self.wsl or not self.valid_index():
            return None
        p = next((p for p in self.profiles if p["name"].strip().casefold() == name.strip().casefold()), None)
        identity = auth_identity(self._profile_auth(p)) if p else {}
        return (p["id"], identity) if p and match_profile(identity, self.profiles) == p else None

    def identity(self):
        if self.auth_path.resolve() != self.auth_path:
            return None
        live = read_json(self.auth_path)
        identity = auth_identity(live)
        p = match_profile(identity, self.profiles)
        if not complete(live) or not identity:
            return None
        return (p["id"] if p else None, identity)

    def live_usage(self):
        try:
            if self.prober:
                return self.prober(self.codex_exe, self.codex_home)
            return probe_live_usage(self.codex_exe, self.codex_home, self.remaining(45), env=self.env)
        except bounded_io.TerminationUnconfirmed:
            raise
        except Exception:
            return {}

    def _observe_locked(self):
        self.reload()
        before = self.identity()
        usage = self.live_usage() if self.auth_path.is_file() else {}
        if before != self.identity() or self.profiles != load_profiles(self.index):
            raise RefreshChanged
        self.expected = before
        state = usage_state(usage, self.clock())
        if before and before[0]:
            key = before[0]
            if state == "exhausted":
                self.exhaustion[key] = available_at(usage, self.clock()) or math.inf
            elif state == "available":
                self.exhaustion.pop(key, None)
        return usage if state != "unknown" else {}

    def status(self, live=True):
        try:
            with self.worker_slot():
                return self._status_locked(live)
        except Exception as exc:
            return coordination_failure(exc)

    def _status_locked(self, live):
        self.reload()
        usage = self._observe_locked() if live else {}
        now = self.clock()
        active = self.active_profile()
        rows = []
        for p in self.profiles:
            if p == active and live:
                rows.append(_profile_row(p, True, usage, "live", 0, now))
            else:
                cached, last = cached_usage(self.home, p["id"])
                rows.append(_profile_row(p, p == active, cached, "cache", round(now - last) if last else None, now))
        if not active and live:
            rows.append(_profile_row({"name": "(unsaved live account)"}, True, usage, "live", 0, now))
        waits = [r["available_at_epoch"] for r in rows if r["available_at_epoch"]]
        ready = any(r["usage_state"] == "available" for r in rows)
        at = min(waits) if waits and not ready else None
        return dict(ok=True, codex_switch_available=self.available, can_switch_from_terminal=not self.switch_blocker(),
                    switch_blocker=self.switch_blocker(), extension=bool(self.extension), vscode_session=self.vscode,
                    storage_mode=self.storage_mode, active_profile=label(active),
                    live_error="Live usage unknown." if live and not usage else "", profiles=rows,
                    any_available=ready, next_available_at=_iso(at), next_available_epoch=at)

    def choose_target(self, target, active, automatic=False):
        if target == "next":
            return self.profiles[(self.profiles.index(active) + 1) % len(self.profiles)]
        if target != "best":
            return next((p for p in self.profiles if p["name"].strip().casefold() == target.strip().casefold()), None)
        now = self.clock()
        scored = []
        for p in self.profiles:
            if p["id"] in self.exhaustion and self.exhaustion[p["id"]] <= now:
                del self.exhaustion[p["id"]]
            if p == active or p["id"] in self.exhaustion:
                continue
            usage, _ = cached_usage(self.home, p["id"])
            state = usage_state(usage, now)
            if state == "available":
                score = max(w["used_percent"] for w in (usage["primary"], usage["secondary"]) if w)
                scored.append((score, p))
            elif state == "unknown" and not automatic:
                scored.append((101, p))
        return min(scored, key=lambda pair: pair[0])[1] if scored else None

    def switch(self, target="best", force=False):
        # --force-switch is retained for CLI compatibility only.
        return self._exclusive(target, automatic=False)

    def rotate(self):
        return self._exclusive("best", automatic=True)

    def _exclusive(self, target, automatic):
        self.expected = None
        committed = None
        try:
            with coordination(self.codex_home, switch=True, timeout=self.remaining(self.coordination_timeout)):
                self.reload()
                if self.switch_blocker():
                    return failure("switch_unavailable", self.switch_blocker())
                if not self.valid_index() or self.auth_path.resolve() != self.auth_path:
                    return failure("profile_mismatch", "Invalid or ambiguous profile store.")
                if automatic:
                    usage = self._observe_locked()
                    state = usage_state(usage, self.clock())
                    if state == "unknown":
                        return failure("switch_unavailable", "Live usage unknown.")
                    if state == "available":
                        return unchanged(self.active_profile())
                committed = self._switch_locked(target, automatic)
                return committed
        except Exception as exc:
            if committed is not None and (committed.get("switched") or committed.get("error_kind") == "switch_state_uncertain"):
                return failure("switch_state_uncertain", "Could not confirm switch cleanup.")
            return coordination_failure(exc)

    def _live_tokens_saved(self, active, original=None):
        original = original or read_json(self.auth_path)
        if not complete(original):
            return False
        deadline = time.monotonic() + self.remaining(self.capture_wait_seconds)
        while True:
            if read_json(self.auth_path) != original:
                return False
            if self._live_tokens_match(active, original):
                return True
            left = deadline - time.monotonic()
            if left <= 0:
                return False
            time.sleep(min(0.25, left))

    def _switch_locked(self, target, automatic):
        original = read_json(self.auth_path)
        source_identity = auth_identity(original)
        active = match_profile(source_identity, self.profiles)
        if not active:
            return failure("unsaved_live_account", "Save the live account in Codex Switch first. --force-switch cannot bypass this.")
        if automatic and self.expected != (active["id"], source_identity):
            raise RefreshChanged
        profile = self.choose_target(target, active, automatic)
        if profile is None:
            return failure("switch_unavailable", "No eligible saved profile.")
        if profile == active:
            return unchanged(active)
        auth = self._profile_auth(profile)
        target_identity = auth_identity(auth)
        if not complete(auth) or match_profile(target_identity, self.profiles) != profile:
            return failure("profile_mismatch", "Stored credentials do not identify the selected profile.")
        if not self._live_tokens_saved(active, original):
            raise RefreshChanged
        source_path, target_path = self._profile_path(active), self._profile_path(profile)
        if not source_path or not target_path:
            raise RefreshChanged
        source_snapshot, target_snapshot = read_json(source_path), read_json(target_path)
        index_snapshot = read_json(self.index)

        def validate():
            if (time.monotonic() >= self.deadline or self.auth_path.resolve() != self.auth_path
                    or self._profile_path(active) != source_path or self._profile_path(profile) != target_path
                    or read_json(self.index) != index_snapshot or load_profiles(self.index) != self.profiles
                    or read_json(source_path) != source_snapshot or read_json(target_path) != target_snapshot
                    or self._profile_auth(profile) != auth or not self._live_tokens_match(active, original)
                    or read_json(self.auth_path) != original):
                raise RefreshChanged

        try:
            write_auth_atomic(self.auth_path, auth, validate)
        except UncertainWrite:
            return failure("switch_state_uncertain", "Replacement outcome unknown. Inspect the active account.")
        try:
            time.sleep(self.remaining(self.settle_seconds))
            self.reload()
            self.expected = (profile["id"], target_identity)
            if self.valid_index() and self.identity() == self.expected:
                return {"ok": True, "switched": True, "from": label(active), "to": label(profile),
                        "refreshed": read_json(self.auth_path) != auth}
        except Exception:
            pass
        return failure("switch_state_uncertain", "Could not verify the selected account after replacement.")

    def _live_tokens_match(self, active, original):
        saved = self._profile_auth(active)
        return (complete(saved) and auth_identity(saved) == auth_identity(original)
                and all(saved["tokens"][k] == original["tokens"][k]
                        for k in ("id_token", "access_token", "refresh_token")))

    def wait_for_usage(self, max_wait=6 * 3600, poll=900, buffer=60, sleeper=time.sleep, *, rotate=None):
        """Each status sample and switch owns its locks only for that operation."""
        started = time.monotonic()
        end = min(self.deadline, started + max_wait)
        rotations = 0
        while True:
            previous = self.deadline
            if max_wait > 0:
                self.deadline = end
            try:
                st = self.status()
            finally:
                self.deadline = previous
            if not st["ok"]:
                return st
            active = next((r for r in st["profiles"] if r["active"]), {})
            elapsed = round(time.monotonic() - started, 3)
            if active.get("usage_state") == "available":
                return dict(ok=True, waited_sec=elapsed, active_profile=st["active_profile"])
            if active.get("usage_state") == "exhausted":
                manual = manual_switch(st)
                if manual and st["switch_blocker"]:
                    return dict(manual, waited_sec=elapsed)
                if manual and rotations < 8 and time.monotonic() < end:
                    rotations += 1
                    self.deadline = end
                    try:
                        result = (rotate or self.rotate)()
                    finally:
                        self.deadline = previous
                    if result.get("ok"):
                        continue  # live confirmation under new admission
                    if result.get("error_kind") != "switch_unavailable":
                        return result
            left = end - time.monotonic()
            if left <= 0:
                return dict(failure("usage_limit_all_profiles", "No confirmed usage within --max-wait."),
                            timed_out=True, waited_sec=elapsed, next_available_at=st["next_available_at"])
            target = st["next_available_epoch"]
            delay = max(1, target + buffer - self.clock()) if target else poll
            sleeper(min(left, delay, poll, 120 if st["switch_blocker"] else poll))


def unchanged(active):
    return {"ok": True, "switched": False, "outcome": "switch_not_required",
            "from": label(active), "to": label(active)}


def coordination_failure(exc):
    if isinstance(exc, CoordinationTimeout):
        return failure("coordination_timeout", "Timed out waiting for Codex coordination.")
    if isinstance(exc, bounded_io.TerminationUnconfirmed):
        return failure("termination_unconfirmed", "Could not confirm process termination.")
    if isinstance(exc, RefreshChanged):
        return failure("refresh_not_captured", "Identity changed or latest tokens were not captured.")
    return failure("switch_failed_before_write", "Could not coordinate or prepare the credential update.")


def _profile_row(p: dict[str, Any], active: bool, usage: dict[str, Any] | None, source: str,
                 age: float | None, now: float) -> dict[str, Any]:
    state = usage_state(usage, now)
    row = dict(name=label(p), active=active, source=source, age_sec=age, usage_state=state,
               usage_known=state != "unknown")
    if state == "unknown":
        row.update(exhausted=False, available_at_epoch=None, available_at=None)
        return row
    for key in ("primary", "secondary"):
        w = usage.get(key)
        row[f"{key}_remaining_percent"] = None if not w else max(0.0, 100 - w["used_percent"])
        row[f"{key}_resets_at"] = _iso(w["resets_at"]) if w and w["resets_at"] else None
    at = available_at(usage, now)
    row.update(exhausted=is_exhausted(usage, now), available_at_epoch=at, available_at=_iso(at) if at else None)
    if usage.get("reset_credits_available"):
        row["reset_credits_available"] = usage["reset_credits_available"]  # informational; never redeem
    return row


def _iso(epoch: float | None) -> str | None:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat() if epoch else None



class CoordinationTimeout(TimeoutError):
    pass


class RefreshChanged(Exception):
    pass


class UncertainWrite(Exception):
    pass


def _transient(exc: OSError) -> bool:
    code = getattr(exc, "winerror", None)
    return code in (5, 32, 33) if code else exc.errno in (errno.EACCES, errno.EBUSY, errno.ETXTBSY)


def write_auth_atomic(path: Path, auth_json: dict, validate: Callable[[], None]) -> None:
    """No copy fallback. Unknown replacement failures may have committed."""
    tmp = path.with_name("auth.json.tmp." + secrets.token_hex(16))
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            fd = -1
            json.dump(auth_json, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(4):
            validate()
            try:
                os.replace(tmp, path)
                return
            except OSError as exc:
                if not _transient(exc) or not tmp.is_file():
                    raise UncertainWrite from exc
                if attempt == 3:
                    raise
                time.sleep(0.05 * (2 ** attempt))
    finally:
        if fd >= 0:
            with suppress(OSError):
                os.close(fd)
        with suppress(OSError):
            tmp.unlink()


def _pause(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise CoordinationTimeout
    time.sleep(min(0.04, left))


def _try_lock(path: Path, strict: bool) -> int | None:
    flags = os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    if path.is_symlink():
        raise OSError("Invalid coordination path")
    fd = os.open(path, flags if strict else flags | os.O_CREAT, 0o600)
    try:
        os.set_inheritable(fd, False)
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except BaseException as exc:
        os.close(fd)
        if isinstance(exc, OSError) and exc.errno in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
            return None
        raise


def _acquire(path, deadline, strict=False):
    while (fd := _try_lock(path, strict)) is None:
        _pause(deadline)
    return fd


@contextmanager
def coordination(home: Path, *, switch=False, timeout=60.0, strict=False):
    """Protocol v1. Release by closing non-inherited descriptors, never unlink."""
    deadline = time.monotonic() + timeout
    root = home / ".orchestrator-locks"
    if root.resolve() != root:
        raise OSError("Redirected coordination directory")
    if not strict:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    slots = [root / f"slot-{i}.lock" for i in range(SLOT_COUNT)]
    if not strict and not switch:
        for path in slots:
            if not path.exists() and not path.is_symlink():
                os.close(os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0), 0o600))
    if switch:
        with ExitStack() as locks:
            for path in [root / "gate.lock", *slots]:
                locks.callback(os.close, _acquire(path, deadline))
            yield
        return

    with ExitStack() as worker:
        while True:
            gate = _acquire(root / "gate.lock", deadline, strict)
            try:
                for path in slots:
                    fd = _try_lock(path, strict)
                    if fd is not None:
                        worker.callback(os.close, fd)
                        break
            finally:
                os.close(gate)
            if fd is not None:
                break
            _pause(deadline)
        yield
