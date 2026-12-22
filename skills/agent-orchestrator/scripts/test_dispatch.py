#!/usr/bin/env python3
"""Unit tests for the cross-agent headless dispatcher."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import codex_switch  # noqa: E402
import dispatch  # noqa: E402
import models  # noqa: E402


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
                json.loads(dispatch.agy_readonly_settings(path)), {"permissions": {"deny": ["write_file(*)"]}}
            )
            path.write_text('{"colorScheme": "x", "permissions": {"deny": ["command(rm)"], "allow": ["a"]}}', encoding="utf-8")
            self.assertEqual(
                json.loads(dispatch.agy_readonly_settings(path)),
                {"permissions": {"deny": ["command(rm)", "write_file(*)"], "allow": ["a"]}},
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
            self.assertEqual(models.resolve_model("claude", "claude-opus-5-5", catalog_dir=folder), ("claude-opus-5-5", ""))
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
        self.assertEqual(models.resolve_model("agy", "neon-xhigh", lister=lambda a: agy_list)[0], "neon-xhigh")

    def test_lookup_failure_never_blocks(self) -> None:
        def boom(agent: str) -> list:
            raise RuntimeError("offline")
        resolved, note = models.resolve_model("codex", "astra", lister=boom)
        self.assertEqual(resolved, "astra")
        self.assertIn("offline", note)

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
            self.assertFalse((fake.codex_home / ".orchestrator-switch.lock").exists())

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
                    return {"ok": False, "session_id": "thread-1", "error_kind": "usage_limit"}
                return {"ok": True, "session_id": kw["resume"], "reply": "done"}

            res = dispatch.dispatch_with_auto_switch(switcher=cs, prompt_text="Build it", turn=fake_turn, mode="write")
            self.assertTrue(res["ok"])
            self.assertEqual(calls[1]["resume"], "thread-1")
            self.assertEqual(calls[1]["prompt_text"], dispatch.CONTINUE_PROMPT)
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


if __name__ == "__main__":
    unittest.main()
