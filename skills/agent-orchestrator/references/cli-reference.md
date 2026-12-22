# Headless CLI Reference

Verified against installed versions: `codex-cli 0.171.0`, `claude 2.1.354`, `agy 1.6.0`.

## 1. Codex (`codex`)

- **Start (readonly / write):**
  ```text
  codex exec -s <read-only|workspace-write> -C <dir> [-m <model>] [-c model_reasoning_effort=<level>] --json -o <reply.md> -
  ```
  - Read prompt from stdin (`-`).
  - `--json` emits JSONL events; extract `thread_id` from `{"type":"thread.started","thread_id":"..."}`.
  - `-o <reply.md>` writes the final assistant message cleanly to disk.
  - Outside a Git repo, Codex refuses to start without `--skip-git-repo-check`. `dispatch.py` adds that flag for `readonly` turns only (start and resume).
- **Resume:**
  ```text
  codex exec resume <thread_id> -c sandbox_mode="<read-only|workspace-write>" [-m <model>] [-c model_reasoning_effort=<level>] --json -o <reply.md> -
  ```
  - `codex exec resume` does not accept `-s` or `-C` (run subprocess with `cwd=<dir>`). It also does not keep the session's sandbox: without `sandbox_mode` it uses the config default, which can write in trusted projects. `dispatch.py` sets it on every resume.
- **Models:** `codex debug models` prints JSON. Entries with `"visibility": "list"` are selectable. Slugs read `gpt-<version>-<family>` (for example `gpt-6.3-astra`).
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
- **Model catalog:** Claude Code caches a server-fetched catalog in `~/.claude/cache/model-catalog/*-cc.json`. `catalog.config.provider_alias_targets.<family>.default` names the newest model for each alias, and `catalog.config.models[]` lists each model's `id` and `runtime.family`. The catalog updates before the CLI's built-in aliases. On 2.1.311 the `opus` alias still ran `claude-opus-5-5` after Opus 5.6 shipped, while `--model claude-opus-5-6` ran 5.6 (with an `unrecognized_model` warning on stderr). 2.1.354 maps `opus` to 5.6. Resolving from the catalog covers the gap until the CLI is updated.
- **Model selection:** `dispatch.py` resolves a family name (`opus`, `sonnet`, `haiku`, `fable`, with an optional `[1m]` suffix) to the full ID from the catalog, and passes full IDs through.
- **Haiku in plan mode:** `--permission-mode plan` with the alias `--model haiku` runs on Sonnet without saying so. The full ID is honored, as are the `sonnet` and `opus` aliases. Resolution turns `haiku` into its full ID. If the catalog is missing, or `--exact-model` is set, `dispatch.py` refuses the bare `haiku` alias for `readonly` turns.
- **Dangerous bypass (only when explicitly requested):** `--dangerously-skip-permissions`.

## 3. Antigravity (`agy`)

- **List available models:**
  ```text
  agy models
  ```
  IDs carry an effort tier (`gemini-4-neon-high`, `claude-opus-5-5-low`). Resolving a family keeps a requested tier (`neon-medium`). Without one, it picks the `--effort` tier, then `high`. Agy lists third-party models on its own schedule, so its newest Opus can trail Claude Code's.
- **Start:**
  ```text
  agy --output-format json --mode <plan|accept-edits|auto> [--sandbox] [--model <model>] [--effort <level>]
  ```
  - Run with `cwd=<dir>` and pass prompt via stdin. Leave out `-p`: it takes the prompt as its value, so a bare `-p` consumes the next flag and the run fails.
  - `--mode plan --sandbox` alone still lets the file tools write. For `readonly`, `dispatch.py` also passes `--settings` with a `write_file(*)` deny rule merged into the user's own permission rules, and refuses the turn if those rules cannot be read.
  - Use `--mode plan --sandbox` plus that rule for `readonly`, `--mode accept-edits` for `write`, and `--mode auto` for `auto`.
  - Extract session ID from `conversation_id` (or `session_id`/`thread_id`) and reply text from `result` / `response` / `text` / `message` (supports single JSON object or NDJSON stream).
- **Resume:**
  ```text
  agy --conversation <conversation_id> --output-format json --mode <plan|accept-edits|auto> [--sandbox] [--model <model>] [--effort <level>]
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
