# Headless CLI Reference

Verified against installed versions: `codex-cli 0.171.0`, `claude 2.1.311`, `agy 1.5.3`.

## 1. Codex (`codex`)

- **Start (readonly / write):**
  ```text
  codex exec -s <read-only|workspace-write> -C <dir> [-m <model>] [-c model_reasoning_effort=<level>] --json -o <reply.md> -
  ```
  - Read prompt from stdin (`-`).
  - `--json` emits JSONL events; extract `thread_id` from `{"type":"thread.started","thread_id":"..."}`.
  - `-o <reply.md>` writes the final assistant message cleanly to disk.
- **Resume:**
  ```text
  codex exec resume <thread_id> [-m <model>] [-c model_reasoning_effort=<level>] --json -o <reply.md> -
  ```
  - `codex exec resume` inherits the existing session's sandbox/cwd and does not accept `-s` or `-C` (run subprocess with `cwd=<dir>`).
- **Dangerous bypass (only when explicitly requested):** `--dangerously-bypass-approvals-and-sandbox`.

## 2. Claude Code (`claude`)

- **Start:**
  ```text
  claude -p --output-format json --permission-mode <plan|acceptEdits|auto> [--model <model>] [--effort <level>]
  ```
  - Run with `cwd=<dir>` and pass prompt via stdin.
  - JSON response fields: `session_id` (for `--resume`) and `result` (final reply text).
- **Resume:**
  ```text
  claude -p --resume <session_id> --output-format json --permission-mode <plan|acceptEdits|auto> [--model <model>] [--effort <level>]
  ```
- **Model selection:** Pass `--model <alias-or-id>` (e.g., `sonnet`, `opus`, or full model ID).
- **Dangerous bypass (only when explicitly requested):** `--dangerously-skip-permissions`.

## 3. Antigravity (`agy`)

- **List available models:**
  ```text
  agy models
  ```
- **Start:**
  ```text
  agy -p --output-format json --mode <plan|accept-edits|auto> [--sandbox] [--model <model>] [--effort <level>]
  ```
  - Run with `cwd=<dir>` and pass prompt via stdin.
  - Use `--mode plan --sandbox` for `readonly`, `--mode accept-edits` for `write`, and `--mode auto` for `auto`.
  - Extract session ID from `conversation_id` (or `session_id`/`thread_id`) and reply text from `result` / `response` / `text` / `message` (supports single JSON object or NDJSON stream).
- **Resume:**
  ```text
  agy -p --conversation <conversation_id> --output-format json --mode <plan|accept-edits|auto> [--sandbox] [--model <model>] [--effort <level>]
  ```
- **Dangerous bypass (only when explicitly requested):** `--dangerously-skip-permissions`.

## 4. Windows PowerShell Notes

- Always prefer `scripts/dispatch.py --prompt-file <path>` over inline shell strings to avoid PowerShell backtick/quote/newline mangling and command-line length limits.
- If invoking raw CLIs directly in PowerShell, pipe UTF-8 prompt files cleanly and avoid putting secrets in CLI arguments.
