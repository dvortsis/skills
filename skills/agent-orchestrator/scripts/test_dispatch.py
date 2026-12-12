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
import dispatch  # noqa: E402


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
                "-m",
                "o3",
                "--json",
                "-o",
                "/tmp/out2.md",
                "-",
            ],
        )
        self.assertNotIn("-s", cmd_res)
        self.assertNotIn("-C", cmd_res)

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
                "-p",
                "--output-format",
                "json",
                "--mode",
                "plan",
                "--sandbox",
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


if __name__ == "__main__":
    unittest.main()
