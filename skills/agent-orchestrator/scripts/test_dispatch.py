#!/usr/bin/env python3
"""Unit tests for the cross-agent headless dispatcher."""
from __future__ import annotations

import json
import contextlib
import io
import errno
import os
import threading
import time
from unittest import mock
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bounded_io
import codex_switch  # noqa: E402
import dispatch  # noqa: E402
import models  # noqa: E402


def setUpModule():
    isolation = contextlib.ExitStack()
    unittest.addModuleCleanup(isolation.close)
    home = Path(isolation.enter_context(tempfile.TemporaryDirectory())).resolve()
    env = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "COMSPEC") if key in os.environ}
    env.update(USERPROFILE=str(home), HOME=str(home), APPDATA=str(home), CODEX_HOME=str(home / "codex"),
               PATH=os.path.join(os.environ.get("SYSTEMROOT", ""), "System32"), PYTHONDONTWRITEBYTECODE="1")
    isolation.enter_context(mock.patch.dict(os.environ, env, clear=True))
    isolation.enter_context(mock.patch("shutil.which", return_value=None))
    isolation.enter_context(contextlib.chdir(home))
    original = subprocess.Popen

    def synthetic_only(cmd, *args, **kwargs):
        if cmd[0] not in (sys.executable, "taskkill"):
            raise AssertionError("Unexpected live executable")
        return original(cmd, *args, **kwargs)

    isolation.enter_context(mock.patch("subprocess.Popen", synthetic_only))


class TestBuildCommand(unittest.TestCase):
    def test_codex_start_and_resume(self) -> None:
        cmd_ro = dispatch.build_command(
            "codex",
            mode="readonly",
            model="o3",
            effort="high",
            cwd="/repo",
            out_file="/tmp/out.md",
        )
        self.assertEqual(
            cmd_ro,
            [
                "codex",
                "exec",
                "-s",
                "read-only",
                "-C",
                "/repo",
                "--skip-git-repo-check",
                "-m",
                "o3",
                "-c",
                "model_reasoning_effort=high",
                "--json",
                "-o",
                "/tmp/out.md",
                "-",
            ],
        )
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", cmd_ro)

        cmd_res = dispatch.build_command(
            "codex",
            mode="write",
            model="o3",
            resume="thread-123",
            out_file="/tmp/out2.md",
        )
        self.assertEqual(
            cmd_res,
            [
                "codex",
                "exec",
                "resume",
                "thread-123",
                "-c",
                'sandbox_mode="workspace-write"',
                "-m",
                "o3",
                "--json",
                "-o",
                "/tmp/out2.md",
                "-",
            ],
        )
        self.assertNotIn("--skip-git-repo-check", cmd_res)
        self.assertNotIn("-s", cmd_res)
        self.assertNotIn("-C", cmd_res)

    def test_codex_readonly_resume_stays_readonly(self) -> None:
        cmd = dispatch.build_command("codex", mode="readonly", resume="thread-123")
        self.assertIn('sandbox_mode="read-only"', cmd)

    def test_agy_readonly_settings_merge_and_refusal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            self.assertEqual(
                json.loads(dispatch.agy_readonly_settings(path)), {"permissions": {"deny": ["write_file(*)", "edit_file(*)"]}}
            )
            path.write_text('{"colorScheme": "x", "permissions": {"deny": ["command(rm)"], "allow": ["a"]}}', encoding="utf-8")
            self.assertEqual(
                json.loads(dispatch.agy_readonly_settings(path)),
                {"permissions": {"deny": ["command(rm)", "write_file(*)", "edit_file(*)"], "allow": ["a"]}},
            )
            for bad in ("{broken", "[]", '{"permissions": {"deny": "x"}}'):
                path.write_text(bad, encoding="utf-8")
                with self.assertRaises(ValueError):
                    dispatch.agy_readonly_settings(path)

    def test_readonly_empty_reply_is_not_ok(self) -> None:
        out = json.dumps({"conversation_id": "c1", "status": "SUCCESS", "response": "", "denied_actions": [{}]})
        res = dispatch.dispatch_turn(
            agent="agy", prompt_text="x", executable="agy",
            runner=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, out, ""),
        )
        self.assertEqual((res["ok"], res["error_kind"], res["session_id"]), (False, "empty_reply", "c1"))

    def test_claude_readonly_refuses_unresolved_haiku_alias(self) -> None:
        res = dispatch.dispatch_turn(
            agent="claude", prompt_text="x", model="haiku", executable="claude", exact_model=True,
            runner=lambda *a, **kw: self.fail("the turn must not run"),
        )
        self.assertFalse(res["ok"])
        self.assertIn("full model ID", res["error"])
        self.assertIn("claude-haiku-5-5", dispatch.build_command("claude", mode="readonly", model="claude-haiku-5-5"))
        self.assertIn("haiku", dispatch.build_command("claude", mode="write", model="haiku"))

    def test_claude_modes_and_dangerous_guard(self) -> None:
        cmd_ro = dispatch.build_command("claude", mode="readonly", model="sonnet", effort="medium")
        self.assertEqual(
            cmd_ro,
            [
                "claude",
                "-p",
                "--output-format",
                "json",
                "--permission-mode",
                "plan",
                "--model",
                "sonnet",
                "--effort",
                "medium",
            ],
        )
        self.assertNotIn("--dangerously-skip-permissions", cmd_ro)

        cmd_wr = dispatch.build_command("claude", mode="write", resume="sess-99", allow_dangerous=True)
        self.assertIn("acceptEdits", cmd_wr)
        self.assertIn("--resume", cmd_wr)
        self.assertIn("sess-99", cmd_wr)
        self.assertIn("--dangerously-skip-permissions", cmd_wr)

    def test_agy_sandbox_and_resume(self) -> None:
        cmd_ro = dispatch.build_command(
            "agy",
            mode="readonly",
            model="gemini-4-neon-high",
            effort="high",
        )
        self.assertEqual(
            cmd_ro,
            [
                "agy",
                "--output-format",
                "json",
                "--mode",
                "plan",
                "--sandbox",
                "--settings",
                dispatch.agy_readonly_settings(),
                "--model",
                "gemini-4-neon-high",
                "--effort",
                "high",
            ],
        )
        self.assertNotIn("--dangerously-skip-permissions", cmd_ro)

        cmd_wr = dispatch.build_command("agy", mode="write", resume="conv-42")
        self.assertIn("accept-edits", cmd_wr)
        self.assertNotIn("--sandbox", cmd_wr)
        self.assertIn("--conversation", cmd_wr)
        self.assertIn("conv-42", cmd_wr)


class TestParseOutput(unittest.TestCase):
    def test_codex_jsonl_and_outfile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "reply.md"
            out_path.write_text("AGREEMENT: YES\nLooks solid.", encoding="utf-8")
            stdout = "\n".join(
                [
                    json.dumps({"type": "thread.started", "thread_id": "0199-codex-uuid"}),
                    json.dumps({"type": "turn.completed", "usage": {"input_tokens": 100}}),
                ]
            )
            sid, reply = dispatch.parse_output("codex", stdout, str(out_path))
            self.assertEqual(sid, "0199-codex-uuid")
            self.assertEqual(reply, "AGREEMENT: YES\nLooks solid.")

    def test_claude_with_noisy_prefix(self) -> None:
        stdout = "debug log line\n" + json.dumps({"type": "result", "session_id": "claude-abc", "result": "Done."})
        sid, reply = dispatch.parse_output("claude", stdout)
        self.assertEqual(sid, "claude-abc")
        self.assertEqual(reply, "Done.")

    def test_agy_json_ndjson_and_fallback(self) -> None:
        sid1, rep1 = dispatch.parse_output(
            "agy",
            json.dumps({"conversation_id": "agy-1", "result": "Single JSON reply"}),
        )
        self.assertEqual((sid1, rep1), ("agy-1", "Single JSON reply"))

        ndjson = "\n".join(
            [
                json.dumps({"conversation_id": "agy-2", "text": "Part 1"}),
                json.dumps({"conversation_id": "agy-2", "result": "Final stream reply"}),
            ]
        )
        sid2, rep2 = dispatch.parse_output("agy", ndjson)
        self.assertEqual((sid2, rep2), ("agy-2", "Final stream reply"))

        sid3, rep3 = dispatch.parse_output("agy", "Plain text output")
        self.assertEqual((sid3, rep3), ("", "Plain text output"))


class TestDispatchEndToEnd(unittest.TestCase):
    def test_mocked_dispatch_writes_output_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "claude-reply.md"

            def fake_runner(cmd, **kwargs):
                self.assertIn("claude", cmd[0])
                self.assertEqual(kwargs["input"], "Review plan")
                return subprocess.CompletedProcess(
                    args=cmd,
                    returncode=0,
                    stdout=json.dumps({"session_id": "cl-777", "result": "Mock review complete"}),
                    stderr="",
                )

            res = dispatch.dispatch_turn(
                agent="claude",
                default_model_reader=lambda cwd: "",
                prompt_text="Review plan",
                mode="readonly",
                model="sonnet",
                cwd=tmp,
                out_file=str(out_file),
                runner=fake_runner,
                executable="claude",
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["session_id"], "cl-777")
            self.assertEqual(res["reply"], "Mock review complete")
            self.assertEqual(out_file.read_text(encoding="utf-8"), "Mock review complete")


def _write_catalog(folder: Path, fetched_at: int, models_list: list, alias_targets: dict | None = None) -> None:
    config = {"id": "cc", "models": models_list}
    if alias_targets is not None:
        config["provider_alias_targets"] = alias_targets
    (folder / f"user-{fetched_at}-cc.json").write_text(
        json.dumps({"version": 2, "fetchedAt": fetched_at, "catalog": {"surface": "cc", "config": config}}),
        encoding="utf-8",
    )


def _cm(model_id: str, family: str, **extra) -> dict:
    return {"id": model_id, "name": model_id, "runtime": {"family": family}, **extra}


class TestModelResolution(unittest.TestCase):
    def test_parse_model_id(self) -> None:
        self.assertEqual(models.parse_model_id("claude-opus-5-6"), ("opus", (5, 6), ""))
        self.assertEqual(models.parse_model_id("claude-haiku-4-5-20251001"), ("haiku", (4, 5), ""))
        self.assertEqual(models.parse_model_id("gpt-6.3-astra"), ("astra", (6, 3), ""))
        self.assertEqual(models.parse_model_id("gemini-4-neon-high"), ("neon", (4,), "high"))
        self.assertEqual(models.parse_model_id("claude-opus-5-5-low"), ("opus", (5, 5), "low"))

    def test_claude_family_uses_catalog_alias_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _write_catalog(folder, 1, [_cm("claude-opus-5-5", "opus")], {"opus": {"default": "claude-opus-5-5"}})
            _write_catalog(folder, 2, [_cm("claude-opus-5-6", "opus")], {"opus": {"default": "claude-opus-5-6"}})
            self.assertEqual(models.resolve_model("claude", "opus", catalog_dir=folder)[0], "claude-opus-5-6")
            self.assertEqual(models.resolve_model("claude", "Opus[1m]", catalog_dir=folder)[0], "claude-opus-5-6[1m]")

    def test_claude_family_falls_back_to_highest_live_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _write_catalog(folder, 1, [
                _cm("claude-sonnet-5-5", "sonnet"),
                _cm("claude-sonnet-5-7", "sonnet", disabled=True),
                _cm("claude-sonnet-5-6", "sonnet"),
                _cm("claude-sonnet-5", "sonnet"),
            ])
            resolved, note = models.resolve_model("claude", "sonnet", catalog_dir=folder)
            self.assertEqual(resolved, "claude-sonnet-5-6")
            self.assertIn("claude-sonnet-5-6", note)

    def test_full_ids_and_unknown_names_pass_through(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _write_catalog(folder, 1, [_cm("claude-opus-5-6", "opus")], {"opus": {"default": "claude-opus-5-6"}})
            self.assertEqual(tuple(models.resolve_model("claude", "claude-opus-5-5", catalog_dir=folder)), ("claude-opus-5-5", ""))
            self.assertEqual(models.resolve_model("claude", "mystery", catalog_dir=folder)[0], "mystery")
            empty = Path(tmp) / "none"
            self.assertEqual(models.resolve_model("claude", "opus", catalog_dir=empty)[0], "opus")

    def test_codex_and_agy_families(self) -> None:
        codex_list = [{"id": i, "family": models.parse_model_id(i)[0]} for i in ("gpt-6.2-astra", "gpt-6.3-astra", "gpt-6-sol")]
        self.assertEqual(models.resolve_model("codex", "astra", lister=lambda a: codex_list)[0], "gpt-6.3-astra")
        self.assertEqual(models.resolve_model("codex", "o3", lister=lambda a: codex_list)[0], "o3")
        agy_list = models.agy_models(
            "Fetching available models...\n"
            "gemini-3-neon-high\tOld\ngemini-4-neon-medium\tM\ngemini-4-neon-high\tH\nclaude-opus-5-5-low\tL\n"
        )
        self.assertEqual(models.resolve_model("agy", "neon", lister=lambda a: agy_list)[0], "gemini-4-neon-high")
        self.assertEqual(models.resolve_model("agy", "neon", effort="medium", lister=lambda a: agy_list)[0], "gemini-4-neon-medium")
        self.assertEqual(models.resolve_model("agy", "opus", lister=lambda a: agy_list)[0], "claude-opus-5-5-low")
        with self.assertRaises(ValueError):
            models.resolve_model("agy", "neon-xhigh", lister=lambda a: agy_list)

    def test_lookup_failure_never_blocks(self) -> None:
        def boom(agent: str) -> list:
            raise RuntimeError("offline")
        resolved, note = models.resolve_model("codex", "astra", lister=boom)
        self.assertEqual(resolved, "astra")
        self.assertIn("unverified", note)

    def test_dispatch_turn_reports_resolution(self) -> None:
        seen: list[list[str]] = []

        def runner(cmd, **kw):
            seen.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"session_id": "s", "result": "ok"}), "")

        res = dispatch.dispatch_turn(
            agent="claude", prompt_text="x", model="haiku", executable="claude", runner=runner,
            model_resolver=lambda agent, model, effort="": ("claude-haiku-9-9", "resolved"),
        )
        self.assertTrue(res["ok"])
        self.assertEqual((res["model"], res["model_requested"], res["model_note"]), ("claude-haiku-9-9", "haiku", "resolved"))
        self.assertIn("claude-haiku-9-9", seen[0])
        pinned = dispatch.dispatch_turn(
            agent="claude", prompt_text="x", model="sonnet", executable="claude", runner=runner, exact_model=True,
            model_resolver=lambda *a, **kw: self.fail("exact_model must skip resolution"),
        )
        self.assertEqual(pinned["model"], "sonnet")

    def test_claude_default_model_family_is_resolved(self) -> None:
        seen: list[list[str]] = []

        def runner(cmd, **kw):
            seen.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"session_id": "s", "result": "ok"}), "")

        def resolver(agent, model, effort=""):
            return ("claude-opus-9-9[1m]", "resolved") if model == "opus[1m]" else (model, "")

        res = dispatch.dispatch_turn(
            agent="claude", prompt_text="x", executable="claude", runner=runner,
            model_resolver=resolver, default_model_reader=lambda cwd: "opus[1m]",
        )
        self.assertEqual((res["model"], res["model_requested"]), ("claude-opus-9-9[1m]", ""))
        self.assertIn("settings", res["model_note"])
        self.assertIn("claude-opus-9-9[1m]", seen[-1])
        pinned = dispatch.dispatch_turn(
            agent="claude", prompt_text="x", executable="claude", runner=runner,
            model_resolver=resolver, default_model_reader=lambda cwd: "claude-opus-5-5",
        )
        self.assertNotIn("--model", seen[-1])
        self.assertEqual(pinned["model"], "")

    def test_claude_default_model_lookup_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home, project = root / "home", root / "proj"
            (home / ".claude").mkdir(parents=True)
            (project / ".claude").mkdir(parents=True)
            (home / ".claude" / "settings.json").write_text(json.dumps({"model": "opus[1m]"}), encoding="utf-8")
            self.assertEqual(models.claude_default_model(str(project), home=home, env={}), "opus[1m]")
            (project / ".claude" / "settings.json").write_text(json.dumps({"model": "sonnet"}), encoding="utf-8")
            self.assertEqual(models.claude_default_model(str(project), home=home, env={}), "sonnet")
            self.assertEqual(models.claude_default_model(str(project), home=home, env={"ANTHROPIC_MODEL": "fable"}), "fable")


def _fake_jwt(claims: dict) -> str:
    import base64

    def enc(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    return f"{enc({'alg': 'none'})}.{enc(claims)}.sig"


def _auth_for(user: str) -> dict:
    claims = {"sub": f"sub-{user}", "https://api.openai.com/auth": {"chatgpt_user_id": f"user-{user}"}}
    return {"tokens": {"id_token": _fake_jwt(claims), "access_token": "a", "refresh_token": "r", "account_id": f"acct-{user}"}}


class FakeCodexSwitchHome:
    """Temporary HOME with a Codex Switch install, two profiles, and a separate CODEX_HOME."""

    def __init__(self, tmp: Path, storage_mode: str = "remoteFiles") -> None:
        self.tmp = tmp
        (tmp / ".vscode" / "extensions" / "woozy-masta.codex-switch-1.4.4").mkdir(parents=True)
        user_dir = codex_switch.vscode_user_dir(tmp, {"APPDATA": str(tmp / "AppData")})
        user_dir.mkdir(parents=True)
        (user_dir / "settings.json").write_text(
            '{\n  // comment\n  "codexSwitch.storageMode": "%s",\n}\n' % storage_mode, encoding="utf-8"
        )
        self.profiles = [
            {"id": "p-one", "name": "one", "chatgptUserId": "user-one"},
            {"id": "p-two", "name": "two", "chatgptUserId": "user-two"},
        ]
        index = codex_switch.profiles_index_path(storage_mode, tmp, user_dir)
        index.parent.mkdir(parents=True, exist_ok=True)
        index.write_text(json.dumps({"version": 1, "profiles": self.profiles}), encoding="utf-8")
        store = tmp / ".codex-switch" / "profiles"
        store.mkdir(parents=True, exist_ok=True)
        for p in self.profiles:
            user = p["name"]
            (store / f"{p['id']}.json").write_text(json.dumps({"authJson": _auth_for(user)}), encoding="utf-8")
        self.codex_home = tmp / "codex-home"
        self.codex_home.mkdir()
        (self.codex_home / "auth.json").write_text(json.dumps(_auth_for("one")), encoding="utf-8")
        self.env = {"VSCODE_PID": "1", "APPDATA": str(tmp / "AppData"), "CODEX_HOME": str(self.codex_home)}

    def cache_usage(self, profile_id: str, used_primary: float, resets_at: int, last_success: float) -> None:
        import hashlib

        d = self.tmp / ".codex-switch" / "maintenance" / "v1" / "scope" / "profiles"
        d.mkdir(parents=True, exist_ok=True)
        state = {
            "status": "success",
            "lastSuccessAt": int(last_success * 1000),
            "rateLimits": {
                "primary": {"usedPercent": used_primary, "resetsAt": resets_at, "windowDurationMins": 300},
                "secondary": {"usedPercent": 10, "resetsAt": resets_at + 86400, "windowDurationMins": 10080},
            },
        }
        (d / (hashlib.sha256(profile_id.encode()).hexdigest() + ".json")).write_text(json.dumps(state), encoding="utf-8")

    def switcher(self, live: dict, now: float = 1_000_000.0) -> "codex_switch.CodexSwitch":
        cs = codex_switch.CodexSwitch(
            home=self.tmp, env=self.env, codex_exe="codex",
            prober=lambda exe, home: live[codex_switch.match_profile(
                codex_switch.auth_identity(json.loads((home / "auth.json").read_text())), self.profiles)["name"]],
            clock=lambda: now,
        )
        cs.settle_seconds = 0
        return cs


def _live(used_primary: float, resets_at: int = 1_000_500) -> dict:
    return codex_switch.normalize_live({
        "ordinaryUsageAllowed": used_primary < 100,
        "rateLimits": {
            "primary": {"usedPercent": used_primary, "resetsAt": resets_at, "windowDurationMins": 300},
            "secondary": {"usedPercent": 10, "resetsAt": resets_at + 86400, "windowDurationMins": 10080},
            "rateLimitReachedType": "primary" if used_primary >= 100 else None,
        },
    })


class TestCodexSwitch(unittest.TestCase):
    def test_usage_limit_detection_ignores_agent_text(self) -> None:
        failed = json.dumps({"type": "error", "message": "You’ve hit your usage limit. Try again at 3:46 PM."})
        self.assertTrue(codex_switch.is_usage_limit_text(failed))
        info = json.dumps({"type": "turn.failed", "error": {"codex_error_info": "usage_limit_exceeded"}})
        self.assertTrue(codex_switch.is_usage_limit_text(info))
        chatter = json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "usage_limit_exceeded handling"}})
        self.assertFalse(codex_switch.is_usage_limit_text(chatter))
        self.assertTrue(codex_switch.is_usage_limit_text("", "ERROR: You've hit your usage limit."))

    def test_jsonc_and_exhaustion(self) -> None:
        self.assertEqual(codex_switch.load_jsonc('{"a": "x//y", /* c */ "b": [1,],}'), {"a": "x//y", "b": [1]})
        usage = _live(100, resets_at=1_000_500)
        self.assertTrue(codex_switch.is_exhausted(usage, 1_000_000))
        self.assertEqual(codex_switch.available_at(usage, 1_000_000), 1_000_500)
        self.assertFalse(codex_switch.is_exhausted(_live(40), 1_000_000))

    def test_status_and_switch_in_remote_files_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeCodexSwitchHome(Path(tmp))
            fake.cache_usage("p-two", 20, 1_000_900, last_success=999_000)
            cs = fake.switcher({"one": _live(100), "two": _live(20)})
            st = cs.status()
            self.assertTrue(st["can_switch_from_terminal"], st["switch_blocker"])
            self.assertEqual(st["active_profile"], "one")
            rows = {r["name"]: r for r in st["profiles"]}
            self.assertTrue(rows["one"]["exhausted"])
            self.assertEqual(rows["one"]["source"], "live")
            self.assertFalse(rows["two"]["exhausted"])
            self.assertEqual(rows["two"]["age_sec"], 1000)
            self.assertNotIn("user-one", json.dumps(st))  # identities never reported

            res = cs.rotate()
            self.assertTrue(res["ok"] and res["switched"], res)
            self.assertEqual(cs.active_profile()["name"], "two")
            self.assertEqual(cs.rotate().get("switched"), False)  # live account has usage: no flip-back
            self.assertEqual(len(list((fake.codex_home / ".orchestrator-locks").glob("*.lock"))), 9)

    def test_secret_storage_blocks_terminal_switch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeCodexSwitchHome(Path(tmp), storage_mode="secretStorage")
            cs = fake.switcher({"one": _live(100), "two": _live(20)})
            self.assertTrue(cs.available)
            res = cs.switch("best")
            self.assertFalse(res["ok"])
            self.assertIn("SecretStorage", res["error"])
            self.assertEqual(cs.active_profile()["name"], "one")

    def test_auto_switch_resumes_thread_after_rotation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeCodexSwitchHome(Path(tmp))
            fake.cache_usage("p-two", 20, 1_000_900, last_success=999_000)
            live = {"one": _live(40), "two": _live(20)}
            cs = fake.switcher(live)
            calls = []

            def fake_turn(**kw):
                calls.append(kw)
                if len(calls) == 1:
                    live["one"] = _live(100)
                    return {"ok": False, "session_id": "thread-1", "error_kind": "usage_limit",
                            "completion_state": "failed_pre_execution"}
                return {"ok": True, "session_id": kw["resume"], "reply": "done"}

            res = dispatch.dispatch_with_auto_switch(switcher=cs, prompt_text="Build it", turn=fake_turn, mode="write")
            self.assertTrue(res["ok"])
            self.assertEqual(calls[1]["resume"], "thread-1")
            self.assertIn("Build it", calls[1]["prompt_text"])
            self.assertIn("git status", calls[1]["prompt_text"])
            self.assertEqual(cs.active_profile()["name"], "two")
            self.assertIn("switched", [e["event"] for e in res["codex_switch"]])

    def test_wait_when_all_profiles_exhausted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeCodexSwitchHome(Path(tmp))
            now = [1_000_000.0]
            fake.cache_usage("p-two", 100, 1_000_900, last_success=999_900)
            live = {"one": _live(100, resets_at=1_000_300), "two": _live(100, resets_at=1_000_900)}
            cs = fake.switcher(live)
            cs.clock = lambda: now[0]
            slept = []

            def sleeper(sec: float) -> None:
                slept.append(sec)
                now[0] += sec
                live["one"] = _live(0, resets_at=now[0] + 18000)

            res = cs.wait_for_usage(max_wait=3600, sleeper=sleeper)
            self.assertTrue(res["ok"], res)
            self.assertEqual(slept, [360.0])  # earliest reset (300s) + 60s buffer
            self.assertEqual(res["active_profile"], "one")

    def test_wait_reports_manual_switch_when_other_profile_resets_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeCodexSwitchHome(Path(tmp), storage_mode="secretStorage")
            # Inactive profile's cached 5h window already reset; active one is still exhausted.
            fake.cache_usage("p-two", 100, 999_000, last_success=998_000)
            cs = fake.switcher({"one": _live(100, resets_at=1_005_000), "two": _live(0)})
            slept = []
            res = cs.wait_for_usage(max_wait=3600, sleeper=slept.append)
            self.assertFalse(res["ok"])
            self.assertEqual(res["error_kind"], "usage_limit_manual_switch")
            self.assertEqual(res["profile_with_usage"], "two")
            self.assertEqual(slept, [])

    def test_switch_refuses_until_refreshed_tokens_are_saved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeCodexSwitchHome(Path(tmp))
            refreshed = _auth_for("one")
            refreshed["tokens"]["refresh_token"] = "rotated"
            (fake.codex_home / "auth.json").write_text(json.dumps(refreshed), encoding="utf-8")
            cs = fake.switcher({"one": _live(100), "two": _live(20)})
            cs.capture_wait_seconds = 0
            res = cs.switch("two")
            self.assertFalse(res["ok"])
            self.assertIn("latest tokens", res["error"])
            self.assertEqual(json.loads((fake.codex_home / "auth.json").read_text())["tokens"]["refresh_token"], "rotated")



class SafetyFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.fake = FakeCodexSwitchHome(self.root)
        self.live = {"one": _live(10), "two": _live(30)}
        self.cs = self.fake.switcher(self.live)
        self.cs.capture_wait_seconds = 0
        self.cs.coordination_timeout = 2
        self.fake.cache_usage("p-two", 30, 1000500, 999900)
        self.store = self.root / ".codex-switch" / "profiles"

    def save(self, path, value):
        path.write_text(json.dumps(value), encoding="utf-8", newline="\n")

    def auto(self, turn, **options):
        return dispatch.dispatch_with_auto_switch(switcher=self.cs, turn=turn, max_wait=0,
                                                   prompt_text="SAFETY HEADER\nthis turn", **options)

    def test_jsonc_and_unknown(self):
        self.assertEqual(codex_switch.load_jsonc('["x,]", /*comment*/ ]'), ["x,]"])
        self.fake.cache_usage("p-one", 5, 1000500, 999990)
        for bad in ({}, None, {"primary": {"used_percent": "bad"}}, codex_switch.normalize_live({
                "rateLimits": {"primary": {"usedPercent": True}}})):
            self.live["one"] = bad
            self.assertEqual(self.cs.status()["profiles"][0]["usage_state"], "unknown")
            self.assertFalse(self.cs.wait_for_usage(max_wait=0)["ok"])
            self.assertEqual(self.cs.rotate()["error_kind"], "switch_unavailable")
        self.cs.prober = mock.Mock(side_effect=ValueError("danger@example.com sk-secret"))
        self.assertNotIn("danger@", json.dumps(self.cs.status()))
        self.assertFalse(self.cs.rotate()["ok"])

    def test_ambiguous_subject_and_name(self):
        p = [{"subject": "same", "accountId": "a"}, {"subject": "same", "accountId": "b"}]
        self.assertIs(codex_switch.match_profile(dict(p[1]), p), p[1])
        self.assertIsNone(codex_switch.match_profile({"subject": "same"}, p))
        self.assertIsNone(codex_switch.match_profile({"subject": "different", "accountId": "b"}, p))
        for patch in ({"name": " ONE "}, {"id": "../outside"}, {"id": "p-one"}):
            self.save(self.cs.index, {"profiles": [self.fake.profiles[0], dict(self.fake.profiles[1], **patch)]})
            self.assertEqual(self.cs.switch("two", force=True)["error_kind"], "profile_mismatch")
            self.assertIsNone(self.cs.pin("one"))

    def test_incomplete_wrong_and_unsaved(self):
        for auth in ({}, {"tokens": {}}, _auth_for("one"), _auth_for("other")):
            self.save(self.store / "p-two.json", {"authJson": auth})
            self.assertEqual(self.cs.switch("two", force=True)["error_kind"], "profile_mismatch")
        self.save(self.cs.auth_path, _auth_for("other"))
        self.assertEqual(self.cs.switch("two", force=True)["error_kind"], "unsaved_live_account")
        self.save(self.cs.auth_path, {"tokens": {}})
        self.save(self.store / "p-one.json", {"authJson": {"tokens": {}}})
        self.assertFalse(self.cs._live_tokens_saved(self.fake.profiles[0]))

    def test_every_retry_revalidates_all_snapshots(self):
        for path in (self.cs.auth_path, self.store / "p-one.json", self.store / "p-two.json", self.cs.index):
            original = codex_switch.read_json(path)

            def change(*args):
                self.save(path, dict(original, refreshed=True))
                raise PermissionError(errno.EACCES, "transient")

            with mock.patch("os.replace", side_effect=change) as replace:
                self.assertEqual(self.cs.switch("two")["error_kind"], "refresh_not_captured")
                self.assertEqual(replace.call_count, 1)
            self.save(path, original)
            self.assertFalse(list(self.cs.codex_home.glob("*.tmp.*")))

    def test_replace_failure_and_post_check(self):
        original = self.cs.auth_path.read_bytes()
        with mock.patch("os.replace", side_effect=OSError(errno.EIO, "ambiguous")) as replace, \
                mock.patch("shutil.copyfile") as copy:
            self.assertEqual(self.cs.switch("two")["error_kind"], "switch_state_uncertain")
            replace.assert_called_once()
            copy.assert_not_called()
        self.assertEqual(original, self.cs.auth_path.read_bytes())
        with mock.patch("os.fsync", side_effect=OSError):
            self.assertEqual(self.cs.switch("two")["error_kind"], "switch_failed_before_write")
        self.assertFalse(list(self.cs.codex_home.glob("*.tmp.*")))
        for user, ok in (("other", False), ("two", True)):
            self.save(self.cs.auth_path, _auth_for("one"))
            changed = _auth_for(user)
            changed["tokens"]["refresh_token"] = "new"
            with mock.patch("codex_switch.time.sleep", side_effect=lambda _: self.save(self.cs.auth_path, changed)):
                result = self.cs.switch("two")
                self.assertEqual(result["ok"], ok)
                if ok:
                    self.assertTrue(result["refreshed"])
                else:
                    self.assertEqual(result["error_kind"], "switch_state_uncertain")

    def test_worker_slots_and_cross_process_exclusion(self):
        root = self.cs.codex_home
        script = ("import sys;sys.path.insert(0,sys.argv[1]);import codex_switch as c;from pathlib import Path\n"
                  "try:\n with c.coordination(Path(sys.argv[2]),switch=True,timeout=.1):sys.exit(2)\n"
                  "except c.CoordinationTimeout:sys.exit(0)")
        with contextlib.ExitStack() as stack:
            for _ in range(8):
                stack.enter_context(self.cs.worker_slot())
            with self.assertRaises(codex_switch.CoordinationTimeout):
                with codex_switch.coordination(root, timeout=.08):
                    self.fail()
            proc = bounded_io.run([sys.executable, "-I", "-B", "-c", script, str(Path(dispatch.__file__).parent),
                                   str(root)], timeout=6)
            self.assertEqual((proc.returncode, proc.error_kind), (0, ""), proc.stderr)
        with codex_switch.coordination(root, switch=True, timeout=.2):
            self.assertEqual(len(list((root / ".orchestrator-locks").iterdir())), 9)
        with mock.patch("os.open", side_effect=OSError(errno.EIO, "fatal")) as opened:
            with self.assertRaises(OSError):
                with self.cs.worker_slot():
                    self.fail()
            opened.assert_called_once()

    def test_eight_workers_release_before_switch(self):
        barrier = threading.Barrier(8, timeout=5)
        outcomes = []
        root = self.cs.codex_home

        def worker():
            try:
                with self.cs.worker_slot():
                    barrier.wait()
                with codex_switch.coordination(root, switch=True, timeout=5):
                    time.sleep(.01)
                with self.cs.worker_slot():
                    outcomes.append(True)
            except Exception as exc:
                outcomes.append(type(exc).__name__)

        threads = [threading.Thread(target=worker, daemon=True) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(8)
        self.assertEqual(outcomes, [True] * 8)

    def test_wait_sleeps_without_slot(self):
        self.live["one"] = _live(100)
        self.fake.cache_usage("p-two", 100, 1000500, 999990)

        def sleep(_):
            with codex_switch.coordination(self.cs.codex_home, switch=True, timeout=.1):
                self.live["one"] = _live(0)
        self.assertTrue(self.cs.wait_for_usage(max_wait=5, sleeper=sleep)["ok"])

    def test_pinning_and_strict(self):
        run = mock.Mock(return_value=subprocess.CompletedProcess([], 0, json.dumps(
            {"type": "item.completed", "item": {"type": "agent_message", "text": "OK"}}), ""))

        def strict(name):
            return dispatch.dispatch_turn(agent="codex", prompt_text="p", switcher=self.cs, strict_readonly=True,
                                          codex_profile=name, runner=run)
        with mock.patch("tempfile.mkstemp", side_effect=AssertionError):
            self.assertEqual(strict("one")["error_kind"], "strict_readonly_unavailable")
            self.assertFalse((self.cs.codex_home / ".orchestrator-locks").exists())
            with self.cs.worker_slot():
                pass
            self.assertEqual(strict("missing")["error_kind"], "profile_unknown")
            self.assertEqual(strict("two")["error_kind"], "profile_mismatch")
            run.assert_not_called()
            self.assertTrue(strict("one")["ok"])
            self.assertNotIn("-o", run.call_args.args[0])
            self.assertEqual(run.call_args.kwargs["env"]["CODEX_HOME"], str(self.cs.codex_home))

    def test_expected_account_rechecked_after_admission(self):
        self.live["one"] = _live(100)
        original = self.cs.worker_slot
        visits = []

        @contextlib.contextmanager
        def interleave(strict):
            if not visits:
                self.assertTrue(self.cs.switch("one")["ok"])
            visits.append(True)
            with original(strict):
                yield

        def turn(**kw):
            self.assertEqual(self.cs.active_profile()["name"], "two")
            return dict(ok=True, reply="ok")

        with mock.patch.object(self.cs, "worker_slot", interleave):
            self.assertTrue(self.auto(turn)["ok"])
        self.assertEqual(len(visits), 2)

    def test_caps_and_frozen_resolution(self):
        turns = []
        resolver = mock.Mock(return_value=("gpt-6-astra", "resolved"))

        def turn(**options):
            turns.append(options)
            return dict(ok=False, error_kind="usage_limit", session_id="thread")

        with mock.patch.object(self.cs, "wait_for_usage", side_effect=AssertionError), \
                mock.patch.object(self.cs, "rotate", wraps=self.cs.rotate) as rotate:
            result = self.auto(turn, max_attempts=3, model="astra", model_resolver=resolver)
            self.assertEqual((len(turns), rotate.call_count, resolver.call_count), (3, 3, 1))
            self.assertEqual(result["model_resolved"], "gpt-6-astra")
            self.assertTrue(all("SAFETY HEADER" in t["prompt_text"] and "git status" not in t["prompt_text"]
                                and t["model"] == "gpt-6-astra" for t in turns))
            turns.clear()
            self.auto(turn, max_rotations=2)
            self.assertEqual(len(turns), 2)

    def test_unrecoverable_before_rotation(self):
        for kind, sid, state in (("usage_limit", "", "failed_pre_execution"), ("timeout", "s", "uncertain"),
                                 ("usage_limit", "s", "uncertain"), ("provider_error", "s", "uncertain"),
                                 ("termination_unconfirmed", "s", "uncertain"), ("empty_reply", "s", "uncertain")):
            turn = mock.Mock(return_value=dict(ok=False, error_kind=kind, session_id=sid, completion_state=state))
            with mock.patch.object(self.cs, "rotate", wraps=self.cs.rotate) as rotate:
                self.assertEqual(self.auto(turn, mode="write")["error_kind"], kind)
                self.assertEqual((turn.call_count, rotate.call_count), (1, 1))

    def test_one_confirmed_fallback_and_terminal_uncertainty(self):
        unavailable = dict(ok=False, error_kind="session_unavailable", completion_state="failed_pre_execution")
        turn = mock.Mock(return_value=unavailable)
        self.auto(turn, resume="old", mode="write")
        self.assertEqual(turn.call_count, 2)
        self.assertEqual(turn.call_args.kwargs["resume"], "")
        self.assertIn("SAFETY HEADER", turn.call_args.kwargs["prompt_text"])
        with mock.patch.object(self.cs, "rotate", return_value=dict(ok=False, error_kind="switch_state_uncertain")):
            self.assertEqual(self.auto(lambda **kw: self.fail())["error_kind"], "switch_state_uncertain")

    def test_output_collisions_publication_and_stale_file(self):
        out = self.root / "reply.txt"
        out.write_text("old")
        prompt = self.root / "prompt.txt"
        os.link(out, prompt)
        for path in (out, self.cs.auth_path, self.store / "p-one.json", self.cs.codex_home / ".orchestrator-locks/x"):
            with self.assertRaises(ValueError):
                dispatch.output_path(str(path), str(prompt), self.cs)

        def run(cmd, **kw):
            private = Path(cmd[cmd.index("-o") + 1])
            self.assertNotEqual(private, out)
            self.assertEqual(private.stat().st_size, 0)
            self.assertTrue(Path(kw["cwd"]).is_absolute())
            return subprocess.CompletedProcess(cmd, 0, "", "")
        result = dispatch.dispatch_turn(agent="codex", prompt_text="p", runner=run, switcher=self.cs, out_file=str(out))
        self.assertEqual(result["error_kind"], "empty_reply")
        with mock.patch("os.replace", side_effect=OSError):
            result = dispatch.dispatch_turn(agent="claude", prompt_text="p", out_file=str(out),
                                            runner=lambda *a, **kw: bounded_io.Result(0, '{"result":"done"}', ""))
        self.assertEqual((result["completion_state"], result["output_published"], result["error_kind"], result["reply"]),
                         ("completed", False, "output_publish_failed", "done"))
        self.assertEqual(out.read_text(), "old")

    def test_release_gate_when_full_and_reverse_partial_cleanup(self):
        root = self.cs.codex_home
        locks = root / ".orchestrator-locks"
        with contextlib.ExitStack() as stack:
            for _ in range(8):
                stack.enter_context(self.cs.worker_slot())
            def backoff(deadline):
                gate = codex_switch._try_lock(locks / "gate.lock", True)
                self.assertIsNotNone(gate)
                os.close(gate)
                raise codex_switch.CoordinationTimeout
            with mock.patch.object(codex_switch, "_pause", backoff), self.assertRaises(codex_switch.CoordinationTimeout):
                with self.cs.worker_slot():
                    self.fail()
        held = codex_switch._try_lock(locks / "slot-3.lock", True)
        try:
            with self.assertRaises(codex_switch.CoordinationTimeout):
                with codex_switch.coordination(root, switch=True, timeout=.05):
                    self.fail()
            for name in ("gate", "slot-0", "slot-1", "slot-2"):
                fd = codex_switch._try_lock(locks / (name + ".lock"), True)
                self.assertIsNotNone(fd)
                self.assertFalse(os.get_inheritable(fd))
                os.close(fd)
        finally:
            os.close(held)

    def test_reset_expiry_and_confirmation(self):
        self.live["one"] = _live(100, 1000500)
        self.cs.exhaustion["p-two"] = 1000001
        self.assertEqual(self.cs.rotate()["error_kind"], "switch_unavailable")
        self.cs.clock = lambda: 1000002
        self.assertTrue(self.cs.wait_for_usage(max_wait=5)["ok"])
        self.assertEqual(self.cs.active_profile()["name"], "two")
        self.assertNotIn("p-two", self.cs.exhaustion)

    def test_retry_success_and_secret_storage_manual_payload(self):
        replace = os.replace
        calls = []

        def transient(tmp, destination):
            calls.append(tmp)
            if len(calls) == 1:
                raise PermissionError(errno.EACCES, "transient")
            replace(tmp, destination)

        with mock.patch("os.replace", transient):
            self.assertTrue(self.cs.switch("two")["ok"])
        self.assertEqual(len(calls), 2)
        self.assertFalse(Path(calls[0]).exists())
        self.cs.storage_mode = "secretStorage"
        self.fake.cache_usage("p-one", 40, 1000500, 999998)
        result = self.auto(lambda **kw: {"ok": False, "error_kind": "usage_limit", "session_id": "s"})
        self.assertEqual(result["error_kind"], "usage_limit_manual_switch")
        self.assertEqual(result["profile_with_usage"], "one")

    def test_model_discovery_unconfirmed_is_terminal(self):
        with mock.patch.object(bounded_io, "run", return_value=bounded_io.Result(-1, "", "", "termination_unconfirmed")):
            result = self.auto(lambda **kw: self.fail(), model="astra")
        self.assertEqual(result["error_kind"], "termination_unconfirmed")

    def test_failed_rotation_after_worker_is_terminal(self):
        self.live["one"] = _live(20)
        def quota(**kw):
            self.live["one"] = _live(100)
            return dict(ok=False, error_kind="usage_limit", session_id="s")
        turn = mock.Mock(side_effect=quota)
        with mock.patch("os.replace", side_effect=OSError(errno.EIO, "ambiguous")), \
                mock.patch.object(self.cs, "wait_for_usage", side_effect=AssertionError):
            self.assertEqual(self.auto(turn)["error_kind"], "switch_state_uncertain")
            turn.assert_called_once()

    def test_bounded_private_output(self):
        def large(cmd, **kw):
            with open(cmd[cmd.index("-o") + 1], "wb") as stream:
                stream.truncate(bounded_io.LIMIT + 1)
            return bounded_io.Result(0, '{"last_message":"truncated"}', "")
        result = dispatch.dispatch_turn(agent="codex", switcher=self.cs, prompt_text="p", runner=large)
        self.assertEqual(result["error_kind"], "oversized_output")

    def test_cumulative_quota_wait_and_overall_limit(self):
        times = []
        def wait(**kw):
            times.append(kw["max_wait"])
            time.sleep(.03)
            self.cs.expected = self.cs.identity()
            return dict(ok=True)
        def quota(**kw):
            self.live["one"] = _live(100)
            return dict(ok=False, error_kind="usage_limit", session_id="s")
        self.fake.cache_usage("p-two", 100, 1000500, 999900)
        with mock.patch.object(self.cs, "wait_for_usage", wait):
            dispatch.dispatch_with_auto_switch(switcher=self.cs, prompt_text="p", max_wait=2,
                                               max_attempts=3, turn=quota)
        self.assertEqual(len(times), 2)
        self.assertLess(times[1], times[0])
        result = self.auto(lambda **kw: self.fail(), overall_timeout=0)
        self.assertIn(result["error_kind"], ("overall_timeout", "recovery_limit"))


class TestContracts(unittest.TestCase):
    def test_invalid_arguments_have_no_side_effects(self):
        with mock.patch.object(codex_switch, "CodexSwitch", side_effect=AssertionError):
            for cmd in ("--mode readonly --codex-switch best", "--check --agent codex", "--che",
                        "--codex-wait --force-switch", "--codex-status --timeout 2", "--agent agy --auto-switch",
                        "--agent codex --auto-switch --force-switch", "--agent codex --auto-switch --codex-profile x",
                        "--agent codex --mode readonly --allow-dangerous", "--agent codex --strict-readonly",
                        "--agent codex --mode readonly --strict-readonly --out x",
                        "--agent codex --mode readonly --strict-readonly --auto-switch"):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(dispatch.main(cmd.split()), 2, cmd)
                self.assertEqual(json.loads(out.getvalue())["error_kind"], "invalid_arguments")
            with contextlib.redirect_stdout(io.StringIO()) as help_text, self.assertRaises(SystemExit) as exited:
                dispatch.main(["--help"])
            self.assertEqual(exited.exception.code, 0)
            self.assertIn("--strict-readonly", help_text.getvalue())

    def test_provider_errors_and_diagnostics(self):
        for agent, event in (("claude", {"result": "oops", "is_error": True}),
                             ("claude", {}), ("agy", {"status": "ERROR", "response": "bad"})):
            result = dispatch.dispatch_turn(agent=agent, prompt_text="p", runner=lambda *a, **kw:
                                            bounded_io.Result(0, json.dumps(event), "sk-hidden test@example.net"))
            self.assertFalse(result["ok"])
            self.assertNotIn("sk-hidden", json.dumps(result))
        sid, reply = dispatch.parse_output("agy", '{"id":"event"}\n{"conversation_id":"s","result":"fine"}')
        self.assertEqual((sid, reply), ("s", "fine"))
        result = dispatch.dispatch_turn(agent="codex", prompt_text="p", runner=lambda *a, **kw:
                                        bounded_io.Result(0, '{"last_message":"ok"}', "usage_limit_exceeded"))
        self.assertTrue(result["ok"])

    def test_model_eligibility_and_context(self):
        rows = [{"id": "gemini-4-neon-high"}, {"id": "gemini-5-neon-low"},
                {"id": "gemini-6-neon-high", "disabled": True}]
        self.assertEqual(models.resolve_model("agy", "gemini-neon-high", lister=lambda _: rows).model,
                         "gemini-4-neon-high")
        for invalid in ("neon-high", "gemini-4-neon-high", "neon[1m][1m]", "neon[1m][2m]"):
            with self.assertRaises(ValueError):
                models.resolve_model("agy", invalid, effort="low", lister=lambda _: rows)
        self.assertEqual(models.newest_by_family(rows)["neon"], "gemini-5-neon-low")
        ids = ["claude-opus-4-5-20251231", "claude-opus-4-5-20260101[1m]"]
        self.assertEqual(models.resolve_model("claude", "opus[1m]", lister=lambda _: [{"id": i} for i in ids]).model,
                         ids[1])
        with tempfile.TemporaryDirectory() as tmp:
            _write_catalog(Path(tmp), 1, [_cm("claude-opus-5", "opus", disabled=True), _cm("claude-opus-4", "opus")],
                           {"opus": {"default": "claude-opus-5"}})
            self.assertEqual(models.resolve_model("claude", "opus", catalog_dir=Path(tmp)).model, "claude-opus-4")
        for request, state in (("", "provider_default"), ("unknown", "unresolved_alias")):
            self.assertEqual(models.resolve_model("codex", request, lister=lambda _: []).state, state)
        env = dict(os.environ, CODEX_HOME="relative")
        cs = codex_switch.CodexSwitch(env=env, codex_exe="synthetic")
        with mock.patch("bounded_io.run", return_value=bounded_io.Result(0, "{}", "")) as run:
            result = dispatch.dispatch_turn(agent="codex", prompt_text="p", model="astra", switcher=cs,
                                            runner=lambda *a, **kw: bounded_io.Result(0, '{"last_message":"ok"}', ""))
        self.assertEqual(run.call_args.args[0], ["synthetic", "debug", "models"])
        self.assertEqual(run.call_args.kwargs["env"]["CODEX_HOME"], str(Path("relative").resolve()))
        self.assertIsNone(result["model_resolved"])
        self.assertEqual(result["model_continuity"], "unverified")

    def test_unresolved_haiku_from_settings_and_argument(self):
        for value in (" Haiku[1m] ", "HAIKU", "claude-haiku[1m]"):
            for model in ("", value):
                result = dispatch.dispatch_turn(agent="claude", prompt_text="p", model=model,
                                                default_model_reader=lambda _: value,
                                                runner=lambda *a, **kw: self.fail())
                self.assertFalse(result["ok"])

    def test_bounded_duplex_and_terminal_event(self):
        script = ("import sys\nsys.stderr.buffer.write(b'z'*120000)\n"
                  "print('{\"thread_id\":\"s\"}')\nprint('x'*100000)\n"
                  "assert len(sys.stdin.buffer.read())==300000\n"
                  "print('{\"type\":\"turn.failed\",\"error\":\"usage_limit_exceeded\"}')")
        events = dispatch.Events("codex")
        result = bounded_io.run([sys.executable, "-I", "-B", "-c", script], input="a"*300000, timeout=6,
                                limit=4096, on_line=events.line)
        self.assertEqual(result.error_kind, "oversized_output")
        self.assertLessEqual(len(result.stdout) + len(result.stderr), 4096)
        self.assertEqual((events.session, events.failed, events.quota), ("s", True, True))

    def test_utf8_and_timeout_blocked_stdin(self):
        lines = []
        script = "import sys;sys.stdout.buffer.write(b'x'*32767 + bytes([226,130,172]))"
        result = bounded_io.run([sys.executable, "-I", "-B", "-c", script], timeout=5,
                                on_line=lambda line, err: lines.append(line))
        self.assertEqual(result.returncode, 0)
        self.assertTrue(lines[0].endswith("\u20ac"))
        start = time.monotonic()
        script = "import time,sys;sys.stdout.write('unfinished');sys.stdout.flush();time.sleep(30)"
        result = bounded_io.run([sys.executable, "-I", "-B", "-c", script], timeout=.3, input="z"*500000)
        self.assertIn(result.error_kind, ("timeout", "termination_unconfirmed"))
        self.assertLess(time.monotonic() - start, 5)

    def test_launcher_exit_with_inherited_pipes_is_bounded(self):
        script = ("import subprocess,sys;subprocess.Popen([sys.executable,'-I','-B','-c',"
                  "'import time; time.sleep(1.5)'])")
        start = time.monotonic()
        result = bounded_io.run([sys.executable, "-I", "-B", "-c", script], timeout=.4)
        self.assertIn(result.error_kind, ("timeout", "termination_unconfirmed"))
        self.assertLess(time.monotonic() - start, 5)

    def test_probe_protocol_and_timeout(self):
        script = ("import sys,json,time\n"
                  "for n in (1,2):\n"
                  " req=json.loads(sys.stdin.readline());assert req['id']==n\n"
                  " print(json.dumps(dict(id=n,result=dict(rateLimits=dict(primary=dict(usedPercent=20))))),flush=True)\n"
                  "sys.stdin.read()")
        with mock.patch.object(codex_switch, "codex_app_server_cmd",
                               return_value=[sys.executable, "-I", "-B", "-c", script]):
            self.assertEqual(codex_switch.probe_live_usage("fake", Path.home(), 4)["primary"]["used_percent"], 20)
        with mock.patch.object(bounded_io, "run", return_value=bounded_io.Result(-1, "", "", "termination_unconfirmed")):
            with self.assertRaises(bounded_io.TerminationUnconfirmed):
                codex_switch.probe_live_usage("fake", Path.home())


if __name__ == "__main__":
    unittest.main()
