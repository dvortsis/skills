#!/usr/bin/env python3
"""Headless dispatcher for Codex, Claude Code, and Antigravity CLIs."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
from contextlib import nullcontext, suppress
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

if __name__ == "__main__":
    sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import bounded_io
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
        raise ValueError("Cannot read agy permissions safely.") from exc
    permissions = saved.get("permissions", {}) if isinstance(saved, dict) else None
    deny = permissions.get("deny", []) if isinstance(permissions, dict) else None
    if not isinstance(deny, list) or not all(isinstance(rule, str) for rule in deny):
        raise ValueError("Invalid agy permissions.")
    return json.dumps({"permissions": {**permissions, "deny": list(dict.fromkeys([*deny, "write_file(*)", "edit_file(*)"]))}})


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

    if mode == "readonly" and allow_dangerous:
        raise ValueError("Readonly mode forbids permission bypass.")
    spec = model_catalog.validate_request(model, effort)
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
        if mode == "readonly" and spec.family == "haiku" and not spec.concrete:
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


class Events:
    """Keep authoritative fields independently of aggregate capture truncation."""

    def __init__(self, agent):
        self.agent = agent
        self.session = self.reply = ""
        self.priority = 99
        self.failed = self.quota = self.stderr_quota = self.unavailable = self.other_failure = False
        self.invalid = self.started = self.seen = False
        self.observed = None

    def line(self, line, stderr=False):
        if stderr:
            if codex_switch.is_usage_limit_text("", line):
                self.stderr_quota = True
            return
        if not line.lstrip().startswith(("{", "[")):
            return
        try:
            parsed = json.loads(line)
        except (ValueError, RecursionError):
            self.invalid = True
            return
        for obj in parsed if isinstance(parsed, list) else [parsed]:
            if isinstance(obj, dict):
                self.event(obj)

    def event(self, obj):
        self.seen = True
        kind = obj.get("type", "")
        for rank, key in enumerate(("conversation_id", "session_id", "thread_id", "id")):
            if key == "id" and (kind or self.agent != "agy"):
                continue
            value = obj.get(key)
            if rank < self.priority and isinstance(value, str) and re.fullmatch(r"[\w.:-]{1,256}", value):
                self.priority, self.session = rank, value
        if kind in ("item.started", "item.completed", "turn.completed"):
            self.started = True
        model = obj.get("model")
        if kind in ("result", "turn.completed", "thread.started") and isinstance(model, str) and re.fullmatch(
                r"[\w.\[\]-]{1,128}", model):
            self.observed = model
        failed = (kind in ("error", "turn.failed", "task.failed") or obj.get("is_error") is True
                  or obj.get("error") or str(obj.get("status")).lower() in ("error", "failed", "failure", "cancelled")
                  or str(obj.get("subtype", "")).startswith("error"))
        if failed:
            self.failed = True
            error = obj.get("error")
            code = error.get("code") if isinstance(error, dict) else obj.get("code")
            unavailable = code in ("thread_not_found", "session_not_found", "session_unavailable")
            quota = codex_switch.is_usage_limit_text(json.dumps(obj))
            self.other_failure |= not (unavailable or quota)
            self.unavailable |= unavailable
            self.quota |= quota
            return
        if self.agent == "codex":
            item = obj.get("item")
            if kind == "item.completed" and isinstance(item, dict) and item.get("type") == "agent_message":
                text = item.get("text")
            else:
                text = obj.get("last_message")
        else:
            text = next((obj[k] for k in ("result", "response", "text", "content", "message")
                         if isinstance(obj.get(k), str)), None)
        if isinstance(text, str):
            if self.agent == "agy" and "result" not in obj and "response" not in obj:
                if len(self.reply) + len(text) < bounded_io.LIMIT:
                    self.reply = (self.reply + "\n" + text).strip()
            else:
                self.reply = text.strip()

    def consume(self, text):
        # Single pretty-printed JSON is valid too.
        try:
            obj = json.loads(text)
        except (ValueError, RecursionError):
            for line in text.splitlines():
                self.line(line)
        else:
            for event in obj if isinstance(obj, list) else [obj]:
                if isinstance(event, dict):
                    self.event(event)


def _bounded_reply(path):
    with open(path, "rb") as stream:
        data = stream.read(bounded_io.LIMIT + 1)
    if len(data) > bounded_io.LIMIT:
        raise OverflowError
    return data.decode("utf-8").replace("\r\n", "\n").strip()


def parse_output(agent, stdout_text, out_file_path=""):
    events = Events(agent)
    events.consume(stdout_text)
    reply = events.reply
    if agent == "codex" and out_file_path and Path(out_file_path).is_file():
        reply = _bounded_reply(out_file_path) or reply
    if agent == "agy" and not events.seen and not events.invalid:
        reply = stdout_text.strip()
    return events.session, "" if events.failed else reply


def check_clis():
    results = {}
    for agent in SUPPORTED_AGENTS:
        exe = shutil.which(agent)
        entry = {"installed": bool(exe), "path": exe or "", "version": ""}
        if exe:
            try:
                result = bounded_io.run([exe, "--version"], timeout=10)
                version = re.search(r"\b\d+(?:\.\d+){1,3}\b", result.stdout or result.stderr)
                if version and not result.error_kind:
                    entry["version"] = version[0]
                elif result.error_kind:
                    entry["error"] = result.error_kind
            except OSError:
                entry["error"] = "Version check failed."
        results[agent] = entry
    return {"ok": True, "agents": results}


def list_models(agent):
    try:
        cs = codex_switch.CodexSwitch() if agent == "codex" else None
        with cs.worker_slot() if cs else nullcontext():
            rows = model_catalog.list_for_agent(agent, executable=cs.codex_exe if cs else resolve_executable(agent),
                                                env=cs.env if cs else None)
        return dict(ok=bool(rows), agent=agent, models=rows, newest_by_family=model_catalog.newest_by_family(rows),
                    **({} if rows else {"error": "No eligible models found."}))
    except (bounded_io.TerminationUnconfirmed, codex_switch.CoordinationTimeout) as exc:
        return codex_switch.coordination_failure(exc)
    except (OSError, ValueError, TypeError, AttributeError):
        return codex_switch.failure("discovery_failed", "Model discovery failed.")


def output_path(value, prompt_file="", cs=None):
    if not value:
        return ""
    out = Path(value).expanduser().resolve()
    if os.name == "nt" and any(":" in part for part in out.parts[1:]):
        raise ValueError("Invalid output stream.")
    home = cs.home if cs else Path.home().resolve()
    codex = cs.codex_home if cs else codex_switch.codex_home(home)
    locks = codex / ".orchestrator-locks"
    profiles = home / ".codex-switch"
    user = cs.user_dir if cs else codex_switch.vscode_user_dir(home)
    protected = [codex / "auth.json", profiles / "profiles.json", locks / "gate.lock",
                 codex_switch.profiles_index_path("secretStorage", home, user),
                 *(locks / f"slot-{i}.lock" for i in range(codex_switch.SLOT_COUNT))]
    if prompt_file:
        protected.append(Path(prompt_file).expanduser().resolve())
    if out.is_relative_to(locks.resolve()) or out.is_relative_to(profiles.resolve()):
        raise ValueError("Protected output location.")
    if out.exists():
        protected.extend((profiles / "profiles").glob("*.json"))
    for path in protected:
        if out == path.resolve() or (out.exists() and path.exists() and out.samefile(path)):
            raise ValueError("Output collides with input or protected state.")
    return str(out)


def publish(out, reply):
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8", newline="\n")
    tmp = stream.name
    try:
        with stream:
            stream.write(reply)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        with suppress(OSError):
            os.unlink(tmp)


def _resolve(agent, model, effort, exact_model, cwd, exe, cs, model_resolver, default_model_reader, timeout):
    configured = default_model_reader(cwd) if agent == "claude" and not model else ""
    request = model or configured
    spec = model_catalog.validate_request(request, effort)
    if not request or (configured and spec.concrete):
        return model_catalog.Resolution("")
    if exact_model:
        resolved = model_catalog.Resolution(request)
    else:
        context = dict(executable=exe, env=cs.env if cs else None, cwd=cwd, timeout=timeout)
        if model_resolver is not model_catalog.resolve_model:
            context = {}
        value, note = model_resolver(agent, request, effort=effort, **context)
        resolved = model_catalog.Resolution(value, note)
    note = resolved.note
    if resolved.state == "unresolved_alias" and not note:
        note = "Alias passed through. Concrete model continuity unverified."
    if configured:
        note = "Default model from Claude Code settings. " + note
    return model_catalog.Resolution(resolved.model, note)


def _attempt(*, agent, prompt_text, resume, mode, effort, cwd, executable, timeout,
             strict_readonly, allow_dangerous, resolution, runner, env):
    temp = ""
    events = Events(agent)
    try:
        if agent == "codex" and not strict_readonly:
            fd, temp = tempfile.mkstemp(prefix="orchestrator-codex-", suffix=".md")
            os.close(fd)
        cmd = build_command(agent, mode=mode, model=resolution.model, effort=effort, cwd=cwd,
                            resume=resume, out_file=temp, executable=executable, allow_dangerous=allow_dangerous)
        kwargs = dict(input=prompt_text, cwd=cwd, timeout=timeout, env=env)
        if runner is None:
            proc = bounded_io.run(cmd, on_line=events.line, **kwargs)
        else:
            proc = runner(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **kwargs)
        kind = getattr(proc, "error_kind", "")
        if runner or (events.invalid and not kind):
            events = Events(agent)
            events.consume(proc.stdout or "")
            events.line(proc.stderr or "", True)
        if not kind and events.invalid:
            kind = "invalid_response"
        reply = events.reply
        if not kind and temp and not proc.returncode and not events.failed:
            try:
                reply = _bounded_reply(temp) or reply
            except OverflowError:
                kind = "oversized_output"
            except (OSError, UnicodeError):
                kind = "invalid_response"
        if not kind and (proc.returncode or events.failed or not reply.strip()):
            if events.other_failure:
                kind = "provider_error"
            elif events.unavailable and not events.started and not events.quota:
                kind = "session_unavailable"
            elif agent == "codex" and not events.unavailable and (events.quota or (events.stderr_quota and not events.failed and proc.returncode)):
                kind = "usage_limit"
            elif events.failed or proc.returncode:
                kind = "provider_error"
            else:
                kind = "empty_reply"
        pre = kind == "session_unavailable" or (kind == "usage_limit" and events.quota and not events.started)
        result = dict(ok=not kind, session_id=events.session or resume, exit_code=proc.returncode,
                      session_confirmed=bool(events.session),
                      reply=reply if not kind else "", error_kind=kind or None, model_observed=events.observed,
                      completion_state=("failed_pre_execution" if pre else "uncertain") if kind else "completed",
                      stderr_tail="Provider diagnostics withheld." if proc.stderr else "")
        if kind:
            result["error"] = kind.replace("_", " ").capitalize() + "."
        return result
    except subprocess.TimeoutExpired:
        return dict(codex_switch.failure("timeout", "Worker timed out."), completion_state="uncertain", session_id=resume)
    finally:
        if temp:
            with suppress(OSError):
                os.unlink(temp)


def continuation(original, mode, fresh=False):
    reason = "The previous session was unavailable." if fresh else "The previous attempt reached a usage limit."
    instruction = ("Continue the read-only analysis without changing state." if mode == "readonly" else
                   "Check git status and work already completed. Preserve finished steps.")
    return f"{original}\n\n{reason} {instruction} Follow all instructions above."


def dispatch_with_auto_switch(*, switcher, prompt_text, resume="", max_wait=21600,
                              max_rotations=8, max_attempts=9, turn=None, **kwargs):
    return dispatch_turn(agent="codex", switcher=switcher, prompt_text=prompt_text, resume=resume,
                         max_wait=max_wait, max_rotations=max_rotations, max_attempts=max_attempts,
                         turn=turn, auto_switch=True, **kwargs)


def dispatch_turn(*, agent, prompt_text, mode="readonly", model="", effort="", cwd="", resume="",
                  out_file="", timeout=300, allow_dangerous=False, runner=None, executable="",
                  exact_model=False, model_resolver=model_catalog.resolve_model,
                  default_model_reader=model_catalog.claude_default_model, strict_readonly=False,
                  codex_profile="", switcher=None, auto_switch=False, max_wait=21600,
                  max_rotations=8, max_attempts=9, turn=None, prompt_file="", overall_timeout=None):
    """One logical turn. Only this loop may schedule retries or request account changes."""
    start = time.monotonic()
    payload = dict(ok=False, agent=agent, session_id=resume, model=model, model_requested=model,
                   effort=effort, mode=mode, exit_code=-1, duration_sec=0, output_file=out_file, reply="",
                   stderr_tail="", error_kind=None, model_resolved=None, model_observed=None,
                   model_resolution="provider_default", model_continuity="unverified", codex_profile=None,
                   output_published=False, completion_state="not_started")
    log = []
    if auto_switch:
        payload["codex_switch"] = log
    deadline = start + (overall_timeout if overall_timeout is not None else
                        timeout * (max_attempts if auto_switch else 1) + (max_wait if auto_switch else 0) + 120)
    cs = None
    previous_deadline = None
    rotations = attempts = 0
    wait_left = max_wait
    resolution = None
    session, prompt = resume, prompt_text
    fresh = False
    expected = None

    def fail(kind, message):
        payload.update(codex_switch.failure(kind, message))
        return payload

    def rotate():
        nonlocal rotations, expected
        if rotations >= max_rotations or time.monotonic() >= deadline:
            return codex_switch.failure("recovery_limit", "Recovery budget exhausted.")
        rotations += 1
        result = cs.rotate()
        expected = cs.expected
        log.append({"event": ("switched_before_turn" if not attempts else "switched") if result.get("switched")
                    else result.get("outcome", result.get("error_kind", "switch_unavailable")), "to": result.get("to")})
        if result["ok"] and not expected:
            return codex_switch.failure("profile_unknown", "Could not establish selected account.")
        return result

    def recover():
        nonlocal expected, wait_left
        result = rotate()
        if result.get("error_kind") != "switch_unavailable":
            return result
        if cs.switch_blocker():
            status = cs.status(live=False)
            if not status["ok"]:
                return status
            manual = codex_switch.manual_switch(status)
            if manual:
                return manual
        if wait_left <= 0 or time.monotonic() >= deadline:
            return result
        before = time.monotonic()
        result = cs.wait_for_usage(max_wait=min(wait_left, deadline - before), rotate=rotate)
        wait_left = max(0, wait_left - (time.monotonic() - before))
        log.append({"event": "wait_done", "waited_sec": result.get("waited_sec", 0)})
        expected = cs.expected
        if result["ok"] and not expected:
            return codex_switch.failure("profile_unknown", "Cannot verify account after wait.")
        return result

    try:
        if (mode == "readonly" and allow_dangerous or strict_readonly and (mode != "readonly" or out_file or auto_switch)
                or auto_switch and codex_profile or (auto_switch or codex_profile) and agent != "codex"
                or timeout <= 0 or max_wait < 0 or max_attempts < 1):
            return fail("invalid_arguments", "Incompatible permissions, account options or budgets.")
        model_catalog.validate_request(model, effort)
        cwd = str(Path(cwd or os.getcwd()).expanduser().resolve())
        if agent == "codex":
            cs = switcher or codex_switch.CodexSwitch(codex_exe=executable or None)
            previous_deadline = cs.deadline
            cs.deadline = min(cs.deadline, deadline)
        out = output_path(out_file, prompt_file, cs)
        payload["output_file"] = out
        exe = cs.codex_exe if cs else executable or resolve_executable(agent)
        if codex_profile:
            expected = cs.pin(codex_profile)
            if not expected:
                return fail("profile_unknown", "Profile is unavailable or ambiguous.")
        if auto_switch and cs.available and not cs.switch_blocker() and max_rotations:
            pre = rotate()
            if not pre["ok"] and pre["error_kind"] != "switch_unavailable":
                payload.update(pre)
                return payload
        while attempts < max_attempts:
            if time.monotonic() >= deadline:
                return fail("overall_timeout", "Dispatch deadline reached.")
            mismatch = False
            with cs.worker_slot(strict_readonly) if cs else nullcontext():
                if cs:
                    cs.reload()
                    mismatch = expected is not None and (not cs.valid_index() or cs.identity() != expected)
                    payload["codex_profile"] = codex_switch.label(cs.active_profile())
                if not mismatch and resolution is None:
                    resolution = _resolve(agent, model, effort, exact_model, cwd, exe, cs, model_resolver,
                                          default_model_reader, min(30, deadline - time.monotonic()))
                    concrete = resolution.state == "resolved"
                    payload.update(model=resolution.model, model_resolution=resolution.state,
                                   model_resolved=resolution.model if concrete else None,
                                   model_continuity="fixed_request" if concrete else "unverified")
                    if resolution.note:
                        payload["model_note"] = resolution.note
                if expected and not mismatch:
                    cs.reload()
                    mismatch = not cs.valid_index() or cs.identity() != expected
                if not mismatch:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        return fail("overall_timeout", "Dispatch deadline reached.")
                    attempts += 1
                    began = time.monotonic()
                    options = dict(agent=agent, prompt_text=prompt, resume=session, mode=mode, cwd=cwd,
                                   effort=effort, executable=exe, timeout=min(timeout, left),
                                   allow_dangerous=allow_dangerous, strict_readonly=strict_readonly)
                    if turn:
                        result = turn(**options, model=resolution.model, exact_model=True)
                    else:
                        result = _attempt(**options, resolution=resolution, runner=runner, env=cs.env if cs else None)
                    payload.pop("error", None)
                    payload.update(error_kind=None, duration_sec=round(time.monotonic() - began, 3),
                                   completion_state="completed" if result["ok"] else "uncertain")
                    payload.update(result)
            # Worker slot and all pipe teardown are complete before any gate acquisition.
            if mismatch:
                if not attempts:
                    resolution = None
                if not auto_switch:
                    return fail("profile_mismatch", "Active account differs from the pinned profile.")
                selected = rotate()
                if not selected["ok"]:
                    payload.update(selected)
                    return payload
                continue
            if payload["ok"]:
                if out:
                    try:
                        publish(out, payload["reply"])
                        payload["output_published"] = True
                    except (OSError, ValueError):
                        return fail("output_publish_failed", "Turn completed. Could not publish the reply.")
                return payload
            if not auto_switch or attempts >= max_attempts or time.monotonic() >= deadline:
                break
            kind = payload["error_kind"]
            safe = mode == "readonly" or payload["completion_state"] == "failed_pre_execution"
            if not safe:
                break
            if kind == "session_unavailable" and session and not fresh:
                prompt, session, fresh = continuation(prompt_text, mode, True), "", True
                log.append({"event": "resume_failed_fresh_start"})
                continue
            if kind != "usage_limit" or (mode != "readonly" and not result.get("session_confirmed", result.get("session_id"))):
                break
            session = result.get("session_id") or session
            log.append({"event": "usage_limit"})
            recovered = recover()
            if not recovered["ok"]:
                payload.update(recovered)
                break
            prompt = continuation(prompt_text, mode) if session else prompt_text
        return payload
    except (codex_switch.CoordinationTimeout, bounded_io.TerminationUnconfirmed) as exc:
        payload.update(codex_switch.coordination_failure(exc))
        return payload
    except ValueError as exc:
        if "full model ID" in str(exc):
            return fail("invalid_arguments", "Readonly Haiku requires a full model ID.")
        return fail("invalid_arguments", "Invalid model, path or provider settings.")
    except OSError:
        return fail("strict_readonly_unavailable" if strict_readonly else "launch_failed",
                    "Could not access coordination files or launch the provider.")
    finally:
        if cs and previous_deadline is not None:
            cs.deadline = previous_deadline
        payload["total_duration_sec"] = round(time.monotonic() - start, 3)


def _read_prompt(args: argparse.Namespace) -> str:
    if args.prompt_file:
        return Path(args.prompt_file).read_text(encoding="utf-8")
    if args.prompt is not None:
        return args.prompt
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise ValueError("Provide --prompt, --prompt-file, or stdin input.")


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse messages can contain prompt text and credential paths.
        raise ValueError("Invalid arguments. See --help.")


def _main(argv):
    parser = Parser(description="Headless cross-agent orchestrator dispatcher", allow_abbrev=False,
                    argument_default=argparse.SUPPRESS)
    ops = parser.add_mutually_exclusive_group(required=True)
    ops.add_argument("--check", action="store_true", help="Probe codex, claude, and agy CLIs")
    ops.add_argument("--list-models", choices=SUPPORTED_AGENTS, help="List models for an agent")
    ops.add_argument("--agent", choices=SUPPORTED_AGENTS, help="Target agent CLI")
    parser.add_argument("--mode", choices=SUPPORTED_MODES, help="Execution permissions mode")
    parser.add_argument("--model", help="Model family (newest is used) or full model ID")
    parser.add_argument("--exact-model", action="store_true", help="Pass --model as given, without resolving a family")
    parser.add_argument("--effort", choices=SUPPORTED_EFFORTS, help="Optional reasoning effort")
    parser.add_argument("--cwd", help="Working directory for the worker")
    parser.add_argument("--resume", help="Previous session/conversation ID to resume")
    prompts = parser.add_mutually_exclusive_group()
    prompts.add_argument("--prompt", help="Prompt text")
    prompts.add_argument("--prompt-file", help="Path to UTF-8 prompt file")
    parser.add_argument("--out", help="Path to write full reply text")
    parser.add_argument("--timeout", type=int, help="Subprocess timeout in seconds")
    parser.add_argument("--allow-dangerous", action="store_true", help="Allow permission bypass flags")
    ops.add_argument("--codex-status", action="store_true", help="Report Codex Switch profiles and usage (live for the active one)")
    ops.add_argument("--codex-switch", metavar="TARGET", help="Switch profile: best | next | <profile name>")
    ops.add_argument("--codex-wait", action="store_true", help="Block until a profile has usage, switching to it when possible")
    parser.add_argument("--auto-switch", action="store_true", help="With --agent codex: rotate profiles / wait on usage limits and continue")
    parser.add_argument("--max-wait", type=int, help="Max seconds to wait for a usage reset (default 21600)")
    parser.add_argument("--force-switch", action="store_true", help="Compatibility option, never bypasses preservation checks")
    parser.add_argument("--codex-profile", help="Verify a unique saved profile without switching")
    parser.add_argument("--strict-readonly", action="store_true", help="Require explicit readonly, no output or rotation")
    opts = vars(parser.parse_args(argv))
    operations = {"agent", "check", "list_models", "codex_status", "codex_switch", "codex_wait"}
    op = next(iter(operations.intersection(opts)))
    allowed = {"codex_switch": {"force_switch"}, "codex_wait": {"max_wait"},
               "agent": {"mode", "model", "effort", "cwd", "resume", "prompt", "prompt_file", "out", "timeout",
                         "allow_dangerous", "exact_model", "strict_readonly", "auto_switch", "codex_profile"}}
    extras = set(opts) - {op} - allowed.get(op, set())
    if op == "agent" and opts.get("auto_switch"):
        extras.discard("max_wait")
    if (extras or opts.get("max_wait", 0) < 0 or opts.get("timeout", 300) <= 0
            or any(isinstance(v, str) and not v.strip() for v in opts.values())
            or opts.get("codex_profile") and opts.get("auto_switch")
            or opts.get("agent") != "codex" and ("auto_switch" in opts or "codex_profile" in opts)
            or opts.get("mode", "readonly") == "readonly" and opts.get("allow_dangerous")
            or opts.get("strict_readonly") and (opts.get("mode") != "readonly" or "out" in opts or "auto_switch" in opts)):
        parser.error("Incompatible modifiers")
    if op == "check":
        return check_clis()
    if op == "list_models":
        return list_models(opts[op])
    if op != "agent":
        cs = codex_switch.CodexSwitch()
        if op == "codex_switch":
            return cs.switch(opts[op], force=opts.get("force_switch", False))
        if op == "codex_wait":
            return cs.wait_for_usage(max_wait=opts.get("max_wait", 21600))
        return cs.status()
    opts.setdefault("prompt_file", "")
    opts.setdefault("prompt", None)
    opts["prompt_text"] = _read_prompt(argparse.Namespace(**opts))
    if not opts["prompt_text"].strip():
        parser.error("Empty prompt")
    del opts["prompt"]
    opts["out_file"] = opts.pop("out", "")
    return dispatch_turn(**opts)


def main(argv=None):
    try:
        result = _main(argv)
    except (ValueError, OSError, OverflowError, RecursionError):
        result = codex_switch.failure("invalid_arguments", "Invalid arguments or inaccessible input. See --help.")
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 2 if result.get("error_kind") == "invalid_arguments" else 1


if __name__ == "__main__":
    raise SystemExit(main())
