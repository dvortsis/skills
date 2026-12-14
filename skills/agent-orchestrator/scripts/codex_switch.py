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
import subprocess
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
LOCK_STALE_SECONDS = 120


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
            out.append(ch)
            i += 1
    cleaned = re.sub(r",(\s*[}\]])", r"\1", "".join(out))
    return json.loads(cleaned) if cleaned.strip() else {}


def read_settings(user_dir: Path) -> dict[str, Any]:
    path = user_dir / "settings.json"
    try:
        loaded = load_jsonc(path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except (OSError, ValueError):
        return {}


def resolve_storage_mode(settings: dict[str, Any], env: dict[str, str] | None = None) -> str:
    """Mirror the extension: auto -> remoteFiles in SSH remote sessions, otherwise secretStorage."""
    env = os.environ if env is None else env
    mode = settings.get("codexSwitch.storageMode", "auto")
    if mode in ("remoteFiles", "secretStorage"):
        return mode
    return "remoteFiles" if env.get("SSH_CONNECTION") and env.get("VSCODE_IPC_HOOK_CLI") else "secretStorage"


def codex_home(home: Path, env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    value = env.get("CODEX_HOME", "").strip()
    return Path(value).expanduser() if value else home / ".codex"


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
    return [p for p in (profiles or []) if isinstance(p, dict) and p.get("id")]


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
    ident = {
        "chatgptUserId": openai.get("chatgpt_user_id"),
        "userId": openai.get("user_id"),
        "subject": claims.get("sub"),
        "accountId": tokens.get("account_id") or openai.get("chatgpt_account_id"),
        "email": claims.get("email"),
    }
    return {k: str(v) for k, v in ident.items() if isinstance(v, str) and v}


def match_profile(identity: dict[str, str], profiles: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Identity-first match (user ids / JWT sub), then accountId + email."""
    if not identity:
        return None
    for key in ("chatgptUserId", "userId", "subject"):
        value = identity.get(key)
        if value:
            for p in profiles:
                if p.get(key) == value:
                    return p
    if identity.get("accountId") and identity.get("email"):
        for p in profiles:
            if p.get("accountId") == identity["accountId"] and str(p.get("email", "")).lower() == identity["email"].lower():
                return p
    return None


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Usage
# ---------------------------------------------------------------------------

def _window(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    used = raw.get("usedPercent", raw.get("used_percent"))
    if not isinstance(used, (int, float)):
        return None
    resets = raw.get("resetsAt", raw.get("resets_at"))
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
    return {
        "primary": _window(limits.get("primary")),
        "secondary": _window(limits.get("secondary")),
        "reached_type": limits.get("rateLimitReachedType"),
        "ordinary_usage_allowed": result.get("ordinaryUsageAllowed", True) is not False,
        "reset_credits_available": int(credits.get("availableCount") or 0),
    }


def normalize_cached(state: Any) -> dict[str, Any]:
    """Normalize a Codex Switch maintenance-cache profile state."""
    state = state if isinstance(state, dict) else {}
    limits = state.get("rateLimits") if isinstance(state.get("rateLimits"), dict) else {}
    return {
        "primary": _window(limits.get("primary")),
        "secondary": _window(limits.get("secondary")),
        "reached_type": None,
        "ordinary_usage_allowed": True,
        "reset_credits_available": 0,
    }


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


def probe_live_usage(codex_exe: str, codex_home_dir: Path, timeout: float = 45.0) -> dict[str, Any]:
    """Read live usage for the account in <codex_home>/auth.json via `codex app-server`."""
    env = dict(os.environ, CODEX_HOME=str(codex_home_dir))
    proc = subprocess.Popen(
        codex_app_server_cmd(codex_exe), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding="utf-8", errors="replace", env=env,
    )
    deadline = time.monotonic() + timeout

    def request(req_id: int, method: str, params: Any = None) -> dict[str, Any]:
        msg: dict[str, Any] = {"id": req_id, "method": method}
        if params is not None:
            msg["params"] = params
        assert proc.stdin and proc.stdout
        proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line:
                raise RuntimeError("codex app-server exited before replying")
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if isinstance(obj, dict) and obj.get("id") == req_id:
                if "error" in obj:
                    raise RuntimeError(f"{method} failed: {obj['error']}")
                return obj.get("result") or {}
        raise TimeoutError(f"timed out waiting for {method}")

    try:
        request(1, "initialize", {
            "clientInfo": {"name": "agent-orchestrator", "title": None, "version": "1"},
            "capabilities": {"experimentalApi": False, "optOutNotificationMethods": []},
        })
        return normalize_live(request(2, "account/rateLimits/read"))
    finally:
        try:
            proc.kill()
            proc.wait(timeout=5)
        except Exception:
            pass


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
        self.home = home or Path.home()
        self.clock = clock
        self.settle_seconds = 1.5  # let the extension's auth.json watcher reconcile
        self.capture_wait_seconds = 6.0  # max wait for the extension to save refreshed live tokens
        self.codex_exe = codex_exe or shutil.which("codex") or "codex"
        self.prober = prober or probe_live_usage
        self.extension = find_extension(self.home)
        self.vscode = is_vscode_session(self.env)
        self.user_dir = vscode_user_dir(self.home, self.env)
        self.settings = read_settings(self.user_dir)
        self.storage_mode = resolve_storage_mode(self.settings, self.env)
        self.codex_home = codex_home(self.home, self.env)
        self.auth_path = self.codex_home / "auth.json"
        self.wsl = sys.platform == "win32" and self.settings.get("chatgpt.runCodexInWindowsSubsystemForLinux") is True
        self.profiles = load_profiles(profiles_index_path(self.storage_mode, self.home, self.user_dir))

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
        if self.storage_mode != "remoteFiles":
            return ("Codex Switch stores tokens in VS Code SecretStorage, which a terminal cannot read. "
                    "Ask the user to switch from the status bar, or to move to remoteFiles once: "
                    "'Codex Switch: Export Settings' -> set codexSwitch.storageMode to remoteFiles -> "
                    "'Codex Switch: Import Settings'.")
        if len(self.profiles) < 2:
            return "Fewer than two Codex Switch profiles are saved."
        return ""

    # -- state --------------------------------------------------------------
    def active_profile(self) -> dict[str, Any] | None:
        return match_profile(auth_identity(read_json(self.auth_path)), self.profiles)

    def live_usage(self) -> dict[str, Any]:
        return self.prober(self.codex_exe, self.codex_home)

    def status(self, live: bool = True) -> dict[str, Any]:
        now = self.clock()
        active = self.active_profile()
        live_usage: dict[str, Any] | None = None
        live_error = ""
        if live and self.auth_path.is_file():
            try:
                live_usage = self.live_usage()
            except Exception as exc:  # noqa: BLE001 - report, don't crash
                live_error = str(exc)
        rows = []
        for p in self.profiles:
            is_active = bool(active) and p["id"] == active["id"]
            if is_active and live_usage is not None:
                usage, source, age = live_usage, "live", 0.0
            else:
                usage, last = cached_usage(self.home, p["id"])
                source, age = "cache", (round(now - last) if last else None)
            rows.append(_profile_row(p, is_active, usage, source, age, now))
        if active is None and live_usage is not None:
            rows.append(_profile_row({"name": "(unsaved live account)"}, True, live_usage, "live", 0.0, now))
        waits = [r["available_at_epoch"] for r in rows if r["exhausted"] and r["available_at_epoch"]]
        any_available = any(not r["exhausted"] for r in rows if r["usage_known"])
        return {
            "ok": True,
            "codex_switch_available": self.available,
            "can_switch_from_terminal": not self.switch_blocker(),
            "switch_blocker": self.switch_blocker(),
            "extension": self.extension.name if self.extension else "",
            "vscode_session": self.vscode,
            "storage_mode": self.storage_mode,
            "codex_home": str(self.codex_home),
            "active_profile": active.get("name") if active else None,
            "live_error": live_error,
            "profiles": rows,
            "any_available": any_available,
            "next_available_at": _iso(min(waits)) if waits and not any_available else None,
            "next_available_epoch": min(waits) if waits and not any_available else None,
        }

    # -- switching ----------------------------------------------------------
    def _profile_auth(self, profile: dict[str, Any]) -> dict[str, Any] | None:
        stored = read_json(self.home / ".codex-switch" / "profiles" / f"{profile['id']}.json")
        if not isinstance(stored, dict):
            return None
        if isinstance(stored.get("authJson"), dict):
            return stored["authJson"]
        if all(isinstance(stored.get(k), str) and stored[k] for k in ("idToken", "accessToken", "refreshToken")):
            tokens = {"id_token": stored["idToken"], "access_token": stored["accessToken"], "refresh_token": stored["refreshToken"]}
            if isinstance(stored.get("accountId"), str) and stored["accountId"].strip():
                tokens["account_id"] = stored["accountId"]
            return {"tokens": tokens}
        return None

    def _live_tokens_saved(self, active: dict[str, Any]) -> bool:
        """True once the extension has captured the live auth.json tokens into the active profile.

        Overwriting auth.json before that would drop a freshly rotated refresh token.
        """
        def token_tuple(auth: Any) -> tuple[Any, ...]:
            tokens = auth.get("tokens") if isinstance(auth, dict) and isinstance(auth.get("tokens"), dict) else {}
            return tuple(tokens.get(k) for k in ("id_token", "access_token", "refresh_token"))

        deadline = time.monotonic() + self.capture_wait_seconds
        while True:
            if token_tuple(read_json(self.auth_path)) == token_tuple(self._profile_auth(active)):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.5)

    def choose_target(self, target: str, exclude_active: bool = True) -> dict[str, Any] | None:
        """Resolve 'next', 'best', or a profile name to a saved profile."""
        active = self.active_profile()
        others = [p for p in self.profiles if not (exclude_active and active and p["id"] == active["id"])]
        if target == "next":
            if not active:
                return others[0] if others else None
            ids = [p["id"] for p in self.profiles]
            idx = ids.index(active["id"])
            return self.profiles[(idx + 1) % len(self.profiles)] if len(self.profiles) > 1 else None
        if target == "best":
            now = self.clock()
            scored = []
            for p in others:
                usage, _ = cached_usage(self.home, p["id"])
                if usage is None:
                    scored.append((1, 0.0, p))
                elif not is_exhausted(usage, now):
                    head = min(100 - (w["used_percent"] if w else 0) for w in (usage["primary"], usage["secondary"]))
                    scored.append((0, -head, p))
            scored.sort(key=lambda t: (t[0], t[1]))
            return scored[0][2] if scored else None
        for p in self.profiles:
            if str(p.get("name", "")).lower() == target.lower():
                return p
        return None

    def switch(self, target: str = "best", force: bool = False) -> dict[str, Any]:
        blocker = self.switch_blocker()
        if blocker:
            return {"ok": False, "error": blocker}
        with _SwitchLock(self.codex_home):
            return self._switch_locked(target, force)

    def rotate(self) -> dict[str, Any]:
        """Switch to the best other profile only if the live account is still exhausted.

        Safe for parallel dispatchers: the first one switches, the rest see usage and keep going.
        """
        blocker = self.switch_blocker()
        if blocker:
            return {"ok": False, "error": blocker}
        with _SwitchLock(self.codex_home):
            try:
                usage = self.live_usage()
                if not is_exhausted(usage, self.clock()):
                    active = self.active_profile()
                    return {"ok": True, "switched": False, "to": active.get("name") if active else None,
                            "note": "Live account already has usage (another dispatcher may have switched)."}
            except Exception:  # noqa: BLE001 - unknown usage: try switching anyway
                pass
            return self._switch_locked("best", False)

    def _switch_locked(self, target: str, force: bool) -> dict[str, Any]:
        active = self.active_profile()
        if active is None and self.auth_path.is_file() and not force:
            return {"ok": False, "error": "The live Codex account is not saved in Codex Switch; save it first "
                                          "(Codex Switch: Manage Profiles -> import current auth.json) or pass --force."}
        profile = self.choose_target(target)
        if profile is None:
            return {"ok": False, "error": f"No profile matches '{target}' (or no other profile has usage left)."}
        if active and profile["id"] == active["id"]:
            return {"ok": True, "switched": False, "from": active.get("name"), "to": profile.get("name")}
        auth = self._profile_auth(profile)
        if auth is None:
            return {"ok": False, "error": f"Stored auth for profile '{profile.get('name')}' is missing; recover it in Codex Switch."}
        if active and not self._live_tokens_saved(active):
            return {"ok": False, "error": "Codex Switch has not saved the current account's latest tokens yet "
                                          "(auth.json was refreshed); retry in a few seconds."}
        write_auth_atomic(self.auth_path, auth)
        time.sleep(self.settle_seconds)
        now_active = self.active_profile()
        verified = bool(now_active) and now_active["id"] == profile["id"]
        return {"ok": verified, "switched": verified, "from": active.get("name") if active else None,
                "to": profile.get("name"),
                **({} if verified else {"error": "auth.json changed again after the switch (another Codex process may "
                                                  "have rewritten it); retry or switch from the status bar."})}

    # -- waiting ------------------------------------------------------------
    def wait_for_usage(self, max_wait: float = 6 * 3600, poll: float = 900, buffer: float = 60,
                       sleeper: Callable[[float], None] = time.sleep) -> dict[str, Any]:
        """Block until some profile has usage (switching to it when possible) or max_wait elapses."""
        started = self.clock()
        if self.switch_blocker():
            poll = min(poll, 120)  # the user may switch from the status bar; notice it quickly
        while True:
            st = self.status(live=True)
            active_row = next((r for r in st["profiles"] if r["active"]), None)
            if active_row and active_row["usage_known"] and not active_row["exhausted"]:
                return {"ok": True, "waited_sec": round(self.clock() - started), "active_profile": st["active_profile"]}
            if st["switch_blocker"]:
                ready = [r for r in st["profiles"] if not r["active"] and r["usage_known"] and not r["exhausted"]]
                if ready:  # another account has usage, but only the user can switch to it
                    return {"ok": False, "error_kind": "usage_limit_manual_switch", "profile_with_usage": ready[0]["name"],
                            "switch_blocker": st["switch_blocker"], "waited_sec": round(self.clock() - started)}
            if not st["switch_blocker"] and any(not r["exhausted"] for r in st["profiles"] if not r["active"]):
                res = self.rotate()
                if res.get("ok"):
                    try:
                        if not is_exhausted(self.live_usage(), self.clock()):
                            return {"ok": True, "waited_sec": round(self.clock() - started), "active_profile": res["to"]}
                    except Exception:  # noqa: BLE001
                        pass
            elapsed = self.clock() - started
            if elapsed >= max_wait:
                return {"ok": False, "timed_out": True, "waited_sec": round(elapsed),
                        "next_available_at": st["next_available_at"], "error": "No Codex profile regained usage within --max-wait."}
            target = st["next_available_epoch"]
            delay = poll if not target else max(30.0, target + buffer - self.clock())
            sleeper(max(1.0, min(delay, poll, max_wait - elapsed)))


def _profile_row(p: dict[str, Any], active: bool, usage: dict[str, Any] | None, source: str,
                 age: float | None, now: float) -> dict[str, Any]:
    row: dict[str, Any] = {"name": p.get("name"), "active": active, "source": source, "age_sec": age,
                           "usage_known": usage is not None}
    if usage is None:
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


def write_auth_atomic(path: Path, auth_json: dict[str, Any]) -> None:
    """Write auth.json like the extension does: temp file in the same dir, then replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f"auth.json.tmp.{os.getpid()}.{int(time.time() * 1000)}"
    tmp.write_text(json.dumps(auth_json, indent=2) + "\n", encoding="utf-8")
    try:
        if os.name != "nt":
            os.chmod(tmp, 0o600)
        try:
            os.replace(tmp, path)
        except OSError:
            shutil.copyfile(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


class _SwitchLock:
    """Best-effort cross-process lock so parallel dispatchers don't flip profiles back and forth."""

    def __init__(self, directory: Path) -> None:
        self.path = directory / ".orchestrator-switch.lock"

    def __enter__(self) -> "_SwitchLock":
        deadline = time.monotonic() + 60
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > LOCK_STALE_SECONDS:
                        self.path.unlink()
                        continue
                except OSError:
                    continue
                if time.monotonic() > deadline:
                    raise TimeoutError("another orchestrator process is switching Codex profiles")
                time.sleep(0.5)

    def __exit__(self, *exc: Any) -> None:
        try:
            self.path.unlink()
        except OSError:
            pass
