#!/usr/bin/env python3
"""Headless dispatcher for Codex, Claude Code, and Antigravity CLIs."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import codex_switch  # noqa: E402
import models as model_catalog  # noqa: E402

SUPPORTED_AGENTS = ("codex", "claude", "agy")
SUPPORTED_MODES = ("readonly", "write", "auto")
SUPPORTED_EFFORTS = ("low", "medium", "high", "xhigh", "max")


def resolve_executable(agent: str) -> str:
    """Resolve the CLI executable path for the given agent."""
    found = shutil.which(agent)
    return found if found else agent


def agy_readonly_settings(path: Path | None = None) -> str:
    """Session settings that stop agy's file tools from writing, keeping the user's own permission rules.

    `--mode plan --sandbox` limits the terminal but still lets write_file/edit_file change files. The rule
    needs the `(*)`; `--settings` replaces the saved permissions, so merge them instead of dropping them.
    """
    path = path or Path.home() / ".gemini" / "antigravity-cli" / "settings.json"
    try:
        saved = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        saved = {}
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read agy permission rules in {path}, so a readonly turn is not safe: {exc}") from exc
    permissions = saved.get("permissions", {}) if isinstance(saved, dict) else None
    deny = permissions.get("deny", []) if isinstance(permissions, dict) else None
    if not isinstance(deny, list):
        raise ValueError(f"Unexpected agy permission rules in {path}, so a readonly turn is not safe.")
    return json.dumps({"permissions": {**permissions, "deny": [*deny, "write_file(*)"]}})


def build_command(
    agent: str,
    *,
    mode: str = "readonly",
    model: str = "",
    effort: str = "",
    cwd: str = "",
    resume: str = "",
    out_file: str = "",
    allow_dangerous: bool = False,
    executable: str = "",
) -> list[str]:
    """Build the headless CLI argv list for codex, claude, or agy."""
    if agent not in SUPPORTED_AGENTS:
        raise ValueError(f"Unsupported agent: {agent}")
    if mode not in SUPPORTED_MODES:
        raise ValueError(f"Unsupported mode: {mode}")
    if effort and effort not in SUPPORTED_EFFORTS:
        raise ValueError(f"Unsupported effort: {effort}")

    cmd_exe = executable or agent
    work_dir = cwd or os.getcwd()

    if agent == "codex":
        sandbox = "read-only" if mode == "readonly" else "workspace-write"
        if resume:
            # Resume has no -s and does not keep the session's sandbox: it falls back to the config default,
            # which is writable in trusted projects. Set it on every turn.
            cmd = [cmd_exe, "exec", "resume", resume, "-c", f'sandbox_mode="{sandbox}"']
        else:
            cmd = [cmd_exe, "exec", "-s", sandbox, "-C", work_dir]
        if mode == "readonly":
            # Planning and review turns may run outside a Git repo; write turns keep Codex's check.
            cmd.append("--skip-git-repo-check")
        if model:
            cmd.extend(["-m", model])
        if effort:
            cmd.extend(["-c", f"model_reasoning_effort={effort}"])
        if allow_dangerous:
            cmd.append("--dangerously-bypass-approvals-and-sandbox")
        cmd.append("--json")
        if out_file:
            cmd.extend(["-o", out_file])
        cmd.append("-")
        return cmd

    if agent == "claude":
        if mode == "readonly" and model.strip().lower() == "haiku":
            # Plan mode silently runs this alias on Sonnet; the full model ID is honored.
            raise ValueError(
                "Claude Code runs the 'haiku' alias on Sonnet in readonly (plan) mode, and the alias could not be "
                "resolved from the model catalog. Pass the full model ID instead (see --list-models claude)."
            )
        perm_map = {"readonly": "plan", "write": "acceptEdits", "auto": "auto"}
        cmd = [
            cmd_exe,
            "-p",
            "--output-format",
            "json",
            "--permission-mode",
            perm_map[mode],
        ]
        if resume:
            cmd.extend(["--resume", resume])
        if model:
            cmd.extend(["--model", model])
        if effort:
            cmd.extend(["--effort", effort])
        if allow_dangerous:
            cmd.append("--dangerously-skip-permissions")
        return cmd

    # agy: no -p, because it takes the prompt as its value. Piped stdin selects print mode.
    mode_map = {"readonly": "plan", "write": "accept-edits", "auto": "auto"}
    cmd = [
        cmd_exe,
        "--output-format",
        "json",
        "--mode",
        mode_map[mode],
    ]
    if mode == "readonly":
        cmd.extend(["--sandbox", "--settings", agy_readonly_settings()])
    if resume:
        cmd.extend(["--conversation", resume])
    if model:
        cmd.extend(["--model", model])
    if effort:
        cmd.extend(["--effort", effort])
    if allow_dangerous:
        cmd.append("--dangerously-skip-permissions")
    return cmd


def _extract_codex_message(obj: dict[str, Any]) -> str:
    if obj.get("type") == "item.completed":
        item = obj.get("item")
        if isinstance(item, dict) and item.get("type") == "agent_message":
            text = item.get("text")
            if isinstance(text, str):
                return text
    for key in ("last_message", "result", "response", "text", "message"):
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            return val
    return ""


def _parse_json_objects(text: str) -> list[dict[str, Any]]:
    stripped = text.strip()
    if not stripped:
        return []
    try:
        loaded = json.loads(stripped)
        if isinstance(loaded, dict):
            return [loaded]
        if isinstance(loaded, list):
            return [x for x in loaded if isinstance(x, dict)]
    except json.JSONDecodeError:
        pass

    objs: list[dict[str, Any]] = []
    for line in stripped.splitlines():
        candidate = line.strip()
        if not candidate or not candidate.startswith("{"):
            continue
        try:
            loaded = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(loaded, dict):
            objs.append(loaded)
    return objs


def parse_output(agent: str, stdout_text: str, out_file_path: str = "") -> tuple[str, str]:
    """Extract (session_id, reply_text) from headless CLI output."""
    session_id = ""
    reply_text = ""

    if agent == "codex":
        last_msg = ""
        for obj in _parse_json_objects(stdout_text):
            if not session_id and isinstance(obj.get("thread_id"), str):
                session_id = obj["thread_id"]
            msg = _extract_codex_message(obj)
            if msg:
                last_msg = msg
        if out_file_path:
            p = Path(out_file_path)
            if p.is_file():
                file_text = p.read_text(encoding="utf-8", errors="replace").strip()
                if file_text:
                    reply_text = file_text
        if not reply_text:
            reply_text = last_msg.strip()
        return session_id, reply_text

    objs = _parse_json_objects(stdout_text)
    if agent == "claude":
        for obj in reversed(objs):
            if not session_id and isinstance(obj.get("session_id"), str):
                session_id = obj["session_id"]
            if not reply_text:
                for key in ("result", "response", "text", "message"):
                    val = obj.get(key)
                    if isinstance(val, str) and val:
                        reply_text = val
                        break
        if not reply_text:
            reply_text = stdout_text.strip()
        return session_id, reply_text

    # agy
    chunks: list[str] = []
    for obj in objs:
        if not session_id:
            for sid_key in ("conversation_id", "session_id", "thread_id", "id"):
                val = obj.get(sid_key)
                if isinstance(val, str) and val:
                    session_id = val
                    break
        for key in ("result", "response", "text", "content", "message"):
            val = obj.get(key)
            if isinstance(val, str) and val:
                chunks.append(val)
                break
    if chunks:
        # Prefer explicit final result if present in last object; otherwise join stream text.
        last_obj = objs[-1] if objs else {}
        if isinstance(last_obj.get("result"), str) and last_obj["result"]:
            reply_text = last_obj["result"]
        else:
            reply_text = "\n".join(chunks)
    elif any("response" in obj or "result" in obj for obj in objs):
        reply_text = ""  # a well-formed but empty answer, e.g. when a tool was denied
    else:
        reply_text = stdout_text.strip()
    return session_id, reply_text


def check_clis() -> dict[str, Any]:
    """Probe installed Codex, Claude Code, and Antigravity CLIs."""
    results: dict[str, Any] = {}
    for agent in SUPPORTED_AGENTS:
        exe = shutil.which(agent)
        entry: dict[str, Any] = {"installed": bool(exe), "path": exe or "", "version": ""}
        if exe:
            try:
                proc = subprocess.run(
                    [exe, "--version"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=10,
                )
                entry["version"] = (proc.stdout or proc.stderr or "").strip().splitlines()[0] if (proc.stdout or proc.stderr) else ""
            except Exception as exc:
                entry["error"] = str(exc)
        results[agent] = entry
    return {"ok": True, "agents": results}


def list_models(agent: str) -> dict[str, Any]:
    """List the models a CLI offers, with the newest model in each family."""
    if agent not in SUPPORTED_AGENTS:
        return {"ok": False, "agent": agent, "error": f"Unsupported agent: {agent}"}
    if agent != "claude" and not shutil.which(agent):
        return {"ok": False, "agent": agent, "error": f"{agent} executable not found on PATH"}
    try:
        models = model_catalog.list_for_agent(agent)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "agent": agent, "error": f"Could not read the {agent} model list: {exc}"}
    result: dict[str, Any] = {
        "ok": bool(models),
        "agent": agent,
        "newest_by_family": model_catalog.newest_by_family(models),
        "models": models,
    }
    if not models:
        result["error"] = f"No {agent} model list found; pass full model IDs."
    return result


def dispatch_turn(
    *,
    agent: str,
    prompt_text: str,
    mode: str = "readonly",
    model: str = "",
    effort: str = "",
    cwd: str = "",
    resume: str = "",
    out_file: str = "",
    timeout: int = 300,
    allow_dangerous: bool = False,
    runner=subprocess.run,
    executable: str = "",
    exact_model: bool = False,
    model_resolver=model_catalog.resolve_model,
    default_model_reader=model_catalog.claude_default_model,
) -> dict[str, Any]:
    """Execute one headless turn for the selected agent and return structured metadata.

    A bare family name (opus, sonnet, astra, neon, ...) runs on the newest model in that family unless
    exact_model is set; a full model ID is passed through as given. With no model, a Claude turn resolves
    the family set in Claude Code's settings, because the CLI's own alias can trail a new release.
    """
    exe = executable or resolve_executable(agent)
    work_dir = cwd or os.getcwd()
    model_requested = model
    model_note = ""
    if model and not exact_model:
        model, model_note = model_resolver(agent, model, effort=effort)
    elif not model and not exact_model and agent == "claude":
        configured = default_model_reader(work_dir)
        resolved, note = model_resolver(agent, configured, effort=effort) if configured else ("", "")
        if resolved and resolved != configured:
            model, model_note = resolved, f"Default model from Claude Code settings: {note}"
    temp_out_path = ""
    codex_out_path = out_file

    if agent == "codex" and not codex_out_path:
        fd, temp_out_path = tempfile.mkstemp(prefix="orchestrator-codex-", suffix=".md")
        os.close(fd)
        codex_out_path = temp_out_path

    started = time.monotonic()
    try:
        cmd = build_command(
            agent,
            mode=mode,
            model=model,
            effort=effort,
            cwd=work_dir,
            resume=resume,
            out_file=codex_out_path if agent == "codex" else "",
            allow_dangerous=allow_dangerous,
            executable=exe,
        )
        proc = runner(
            cmd,
            input=prompt_text,
            cwd=work_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(1, int(timeout)),
        )
        elapsed = round(time.monotonic() - started, 3)
        session_id, reply_text = parse_output(agent, proc.stdout or "", codex_out_path if agent == "codex" else "")
        if out_file and agent != "codex":
            out_p = Path(out_file)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(reply_text, encoding="utf-8")
        elif out_file and agent == "codex" and not Path(out_file).is_file() and reply_text:
            out_p = Path(out_file)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(reply_text, encoding="utf-8")

        stderr_lines = [ln for ln in (proc.stderr or "").strip().splitlines() if ln.strip()]
        stderr_tail = "\n".join(stderr_lines[-20:])
        usage_limited = agent == "codex" and codex_switch.is_usage_limit_text(proc.stdout or "", proc.stderr or "")
        empty_reply = proc.returncode == 0 and mode == "readonly" and not reply_text.strip()
        ok = proc.returncode == 0 and not usage_limited and not empty_reply
        payload: dict[str, Any] = {
            "ok": ok,
            "agent": agent,
            "session_id": session_id,
            "model": model,
            "model_requested": model_requested,
            "effort": effort,
            "mode": mode,
            "exit_code": proc.returncode,
            "duration_sec": elapsed,
            "output_file": out_file,
            "reply": reply_text,
            "stderr_tail": stderr_tail,
        }
        if usage_limited:
            payload["error_kind"] = "usage_limit"
            payload["error"] = "Codex account hit its usage limit."
        elif empty_reply:
            payload["error_kind"] = "empty_reply"
            payload["error"] = f"{agent} finished without an answer (a denied tool can cause this). Resume and ask again."
        elif not ok and not reply_text:
            payload["error"] = stderr_tail or f"{agent} exited with code {proc.returncode}"
        if model_note:
            payload["model_note"] = model_note
        return payload
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "agent": agent,
            "session_id": resume,
            "model": model,
            "effort": effort,
            "mode": mode,
            "exit_code": -1,
            "duration_sec": round(time.monotonic() - started, 3),
            "output_file": out_file,
            "reply": "",
            "stderr_tail": f"Timed out after {timeout}s",
            "error": f"Timed out after {timeout}s",
        }
    except ValueError as exc:
        return {"ok": False, "agent": agent, "session_id": resume, "mode": mode, "reply": "", "error": str(exc)}
    except FileNotFoundError as exc:
        return {
            "ok": False,
            "agent": agent,
            "session_id": resume,
            "model": model,
            "effort": effort,
            "mode": mode,
            "exit_code": -1,
            "duration_sec": round(time.monotonic() - started, 3),
            "output_file": out_file,
            "reply": "",
            "stderr_tail": str(exc),
            "error": f"Executable not found for {agent}: {exc}",
        }
    finally:
        if temp_out_path:
            try:
                os.unlink(temp_out_path)
            except OSError:
                pass


CONTINUE_PROMPT = (
    "Your previous turn stopped because the Codex account hit its usage limit; the orchestrator switched "
    "accounts (or waited for the limit to reset). Check `git status` and the work already done, then continue "
    "the same task from where it stopped. Do not redo finished steps."
)


def _fresh_start_prompt(original: str) -> str:
    return (
        "A previous Codex session working on this task stopped at a usage limit and could not be resumed. "
        "Check `git status` and the files already changed before you start, keep finished work, and complete "
        "the remaining steps.\n\nOriginal task:\n\n" + original
    )


def dispatch_with_auto_switch(
    *,
    switcher: "codex_switch.CodexSwitch",
    prompt_text: str,
    resume: str = "",
    max_wait: float = 6 * 3600,
    max_rotations: int = 8,
    turn=dispatch_turn,
    **turn_kwargs: Any,
) -> dict[str, Any]:
    """Run a Codex turn; on a usage limit switch Codex Switch profiles (or wait for a reset) and continue.

    The same thread is resumed under the new account; if that resume fails for another reason, a fresh
    session starts with a handoff prompt. Returns the last turn's payload plus a `codex_switch` log.
    """
    log: list[dict[str, Any]] = []
    if not switcher.switch_blocker():
        pre = switcher.rotate()  # no-op unless the live account is already exhausted
        if pre.get("switched"):
            log.append({"event": "switched_before_turn", "to": pre.get("to")})
    prompt, session = prompt_text, resume
    result: dict[str, Any] = {}
    after_switch = fresh_started = False
    for _ in range(max_rotations + 1):
        result = turn(agent="codex", prompt_text=prompt, resume=session, **turn_kwargs)
        limited = result.get("error_kind") == "usage_limit"
        if not result.get("ok") and not limited and after_switch and session and not fresh_started:
            # Resuming under a different account failed for a non-quota reason: start fresh once.
            log.append({"event": "resume_failed_fresh_start", "error": str(result.get("error", ""))[:300]})
            prompt, session, fresh_started = _fresh_start_prompt(prompt_text), "", True
            continue
        if not result.get("ok") and not limited:
            try:
                limited = codex_switch.is_exhausted(switcher.live_usage(), time.time())
            except Exception:  # noqa: BLE001
                limited = False
            if limited:
                result["error_kind"] = "usage_limit"
        if not limited:
            break
        log.append({"event": "usage_limit", "session_id": result.get("session_id", "")})
        blocker = switcher.switch_blocker()
        if blocker:
            st = switcher.status(live=False)
            if any(not r["exhausted"] for r in st["profiles"] if not r["active"] and r["usage_known"]):
                # Another profile has usage but this terminal cannot switch to it: hand back to the orchestrator.
                result["error_kind"] = "usage_limit_manual_switch"
                result["switch_blocker"] = blocker
                break
        rot = switcher.rotate()
        if rot.get("ok") and (rot.get("switched") or rot.get("note")):
            log.append({"event": "switched", "to": rot.get("to")})
        else:
            log.append({"event": "waiting", "reason": rot.get("error", "no other profile has usage")})
            waited = switcher.wait_for_usage(max_wait=max_wait)
            log.append({"event": "wait_done", **{k: v for k, v in waited.items() if k != "ok"}})
            if not waited.get("ok"):
                result["error_kind"] = waited.get("error_kind", "usage_limit_all_profiles")
                for key in ("next_available_at", "profile_with_usage", "switch_blocker"):
                    if waited.get(key):
                        result[key] = waited[key]
                break
        after_switch = True
        session = result.get("session_id") or session
        prompt = CONTINUE_PROMPT if session else (_fresh_start_prompt(prompt_text) if fresh_started else prompt_text)
    result["codex_switch"] = log
    return result


def _read_prompt(args: argparse.Namespace) -> str:
    if args.prompt_file:
        return Path(args.prompt_file).read_text(encoding="utf-8")
    if args.prompt is not None:
        return args.prompt
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise ValueError("Provide --prompt, --prompt-file, or stdin input.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Headless cross-agent orchestrator dispatcher")
    parser.add_argument("--check", action="store_true", help="Probe codex, claude, and agy CLIs")
    parser.add_argument("--list-models", choices=SUPPORTED_AGENTS, help="List models for an agent")
    parser.add_argument("--agent", choices=SUPPORTED_AGENTS, help="Target agent CLI")
    parser.add_argument("--mode", choices=SUPPORTED_MODES, default="readonly", help="Execution permissions mode")
    parser.add_argument("--model", default="", help="Model family (newest is used) or full model ID")
    parser.add_argument("--exact-model", action="store_true", help="Pass --model as given, without resolving a family")
    parser.add_argument("--effort", choices=SUPPORTED_EFFORTS, default="", help="Optional reasoning effort")
    parser.add_argument("--cwd", default="", help="Working directory for the worker")
    parser.add_argument("--resume", default="", help="Previous session/conversation ID to resume")
    parser.add_argument("--prompt", default=None, help="Prompt text")
    parser.add_argument("--prompt-file", default="", help="Path to UTF-8 prompt file")
    parser.add_argument("--out", default="", help="Path to write full reply text")
    parser.add_argument("--timeout", type=int, default=300, help="Subprocess timeout in seconds")
    parser.add_argument("--allow-dangerous", action="store_true", help="Allow permission bypass flags")
    cs = parser.add_argument_group("Codex Switch (VS Code extension) profile rotation")
    cs.add_argument("--codex-status", action="store_true", help="Report Codex Switch profiles and usage (live for the active one)")
    cs.add_argument("--codex-switch", metavar="TARGET", default="", help="Switch profile: best | next | <profile name>")
    cs.add_argument("--codex-wait", action="store_true", help="Block until a profile has usage, switching to it when possible")
    cs.add_argument("--auto-switch", action="store_true", help="With --agent codex: rotate profiles / wait on usage limits and continue")
    cs.add_argument("--max-wait", type=int, default=6 * 3600, help="Max seconds to wait for a usage reset (default 21600)")
    cs.add_argument("--force-switch", action="store_true", help="Switch even if the live account is not a saved profile")
    args = parser.parse_args(argv)

    if args.check:
        print(json.dumps(check_clis(), indent=2))
        return 0
    if args.codex_status or args.codex_switch or args.codex_wait:
        switcher = codex_switch.CodexSwitch()
        if args.codex_switch:
            res = switcher.switch(args.codex_switch, force=args.force_switch)
        elif args.codex_wait:
            res = switcher.wait_for_usage(max_wait=args.max_wait)
        else:
            res = switcher.status()
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok") else 1
    if args.list_models:
        res = list_models(args.list_models)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if not args.agent:
        parser.error("--agent is required unless --check or --list-models is used")

    prompt_text = _read_prompt(args)
    if not prompt_text.strip():
        print(json.dumps({"ok": False, "error": "Prompt text is empty"}))
        return 2

    turn_kwargs: dict[str, Any] = dict(
        mode=args.mode,
        model=args.model,
        effort=args.effort,
        cwd=args.cwd,
        out_file=args.out,
        timeout=args.timeout,
        allow_dangerous=args.allow_dangerous,
        exact_model=args.exact_model,
    )
    if args.auto_switch and args.agent == "codex":
        switcher = codex_switch.CodexSwitch()
        if switcher.available:
            result = dispatch_with_auto_switch(
                switcher=switcher, prompt_text=prompt_text, resume=args.resume, max_wait=args.max_wait, **turn_kwargs
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0 if result.get("ok") else 1
    result = dispatch_turn(agent=args.agent, prompt_text=prompt_text, resume=args.resume, **turn_kwargs)
    if args.auto_switch and args.agent == "codex":
        result["codex_switch"] = [{"event": "unavailable", "reason": "Codex Switch not detected (needs VS Code + extension)."}]
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
