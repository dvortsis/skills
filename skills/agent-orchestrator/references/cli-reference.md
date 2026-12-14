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

## 4. Codex Switch (VS Code extension) Internals

Verified against `woozy-masta.codex-switch 1.4.4`. `scripts/codex_switch.py` relies on these:

- **Detection:** the extension folder `~/.vscode*/extensions/woozy-masta.codex-switch-*`, plus a VS Code session (`TERM_PROGRAM=vscode` or `VSCODE_PID`/`VSCODE_IPC_HOOK*`).
- **Auth file:** `$CODEX_HOME/auth.json` (falls back to `~/.codex/auth.json`). If `chatgpt.runCodexInWindowsSubsystemForLinux` is on, the auth file is on the WSL side, so terminal switching is disabled.
- **Profile metadata (`profiles.json`):**
  - `remoteFiles` mode: `~/.codex-switch/profiles.json`
  - `secretStorage` mode: `<VS Code user dir>/globalStorage/woozy-masta.codex-switch/profiles.json`
- **Profile tokens:**
  - `remoteFiles` mode: `~/.codex-switch/profiles/<profile-id>.json`, with the `auth.json` payload under `authJson`. The extension writes rotated tokens back here, so it is always current.
  - `secretStorage` mode: VS Code SecretStorage, which a terminal cannot read.
- **Cached usage:** `~/.codex-switch/maintenance/v1/<scope>/profiles/<sha256(profile-id)>.json`, with `rateLimits.primary/secondary.usedPercent` and `resetsAt` (epoch seconds). The background refresh runs every `codexSwitch.rateLimitAutoRefreshIntervalSeconds` (default 900).
- **Live usage:** start `codex app-server` (stdio JSON-RPC, one message per line) with `CODEX_HOME` set, then send:
  1. `{"id":1,"method":"initialize","params":{"clientInfo":{...},"capabilities":{...}}}`
  2. `{"id":2,"method":"account/rateLimits/read"}`

  The result has `rateLimits.{primary,secondary,rateLimitReachedType}`, `ordinaryUsageAllowed` and `rateLimitResetCredits`.
- **Switching:** write the target profile's `authJson` atomically to `auth.json` (temp file in the same folder, then replace). The extension's `auth.json` watcher matches it to the saved profile and marks that profile active. Don't write the active-profile marker yourself.
- **Usage-limit failure markers:** in `codex exec --json`, an `error` or `turn.failed` event (or stderr) that contains `usage_limit_exceeded` or "You've hit your usage limit".
- **Known gap:** VS Code's own Codex chat panel may still be holding the old account. `--codex-switch` re-reads `auth.json` after the write and reports `ok: false` if the file was overwritten.

## 5. Windows PowerShell Notes

- Always prefer `scripts/dispatch.py --prompt-file <path>` over inline shell strings to avoid PowerShell backtick/quote/newline mangling and command-line length limits.
- If invoking raw CLIs directly in PowerShell, pipe UTF-8 prompt files cleanly and avoid putting secrets in CLI arguments.
