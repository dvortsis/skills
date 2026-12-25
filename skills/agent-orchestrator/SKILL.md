---
name: agent-orchestrator
description: Orchestrate Codex, Claude Code, and Antigravity (including self-orchestration) via headless terminal sessions with user-specified orchestration behavior and model selection. Use when asked to run a task, plan, code review, parallel council, or multi-round consensus debate across Codex, Claude Code, or Antigravity, or when delegating work to headless instances of those CLIs. Also use to brainstorm, plan, design, or pressure-test a strategy, feature, decision, or path forward with another agent over several rounds, e.g. "work with codex to devise the best plan", "go four rounds with claude", "hash this out with another agent", "don't agree for the sake of agreeing". Also rotates Codex Switch (VS Code) profiles and waits for resets when Codex usage runs out.
---

# Cross-Agent Orchestrator

Use this skill when **Codex**, **Claude Code**, or **Antigravity** acts as an orchestrator driving the other two—or additional headless instances of itself—over headless CLI sessions.

## Step 1: Parse User-Specified Behavior, Targets, and Models

Before launching workers, extract from the user's request:
1. **Target worker agent(s):** `codex`, `claude`, `agy` (including the orchestrator's own CLI for self-orchestration).
2. **Orchestration behavior:** exact workflow requested (e.g., collaborative planning over N rounds, multi-round debate until consensus, parallel independent council, builder + reviewer loop, sharded implementation, or custom rules).
3. **Model & effort per agent:** exact `--model` (and optional `--effort`: `low`, `medium`, `high`, `xhigh`, `max`) requested for each role.
   - Omit `--model` only when the user leaves it unspecified (uses that CLI's default). For Claude workers, `dispatch.py` still resolves a family set in Claude Code's settings (for example `opus[1m]`) to the newest model.
   - **Always use the newest model in the requested family.** When the user names a family ("Opus", "Sonnet", "Fable", "Haiku", "Astra", "Neon"), pass the bare family name, such as `--model opus`, not a versioned ID from memory. `dispatch.py` resolves it each turn to the newest model that CLI lists, so a new release (for example Opus 5.6) is used as soon as it ships. The result reports `model_requested` and the `model` sent to the CLI. Inspect `model_resolution` and `model_observed` separately. A missing catalog may leave an alias unresolved.
   - Pass a full versioned ID, or add `--exact-model`, only when the user asks for that exact version. Full IDs are never changed.
   - **Never silently substitute or downgrade a requested model.** If a CLI rejects a model ID, stop and report the sanitized failure. Run `--list-models <agent>` to see each family's newest model.
4. **Permission mode:** default to `readonly` for planning, reviews, and debates; use `write` (or `auto` if requested) only when the worker is explicitly asked to edit files or run mutating commands.

If target agent(s), orchestration behavior, or a requested model is missing or ambiguous, ask the user before spawning workers. Collaborative planning has its own defaults (see its guide), so ask there only when the objective is unclear.

## Step 2: Dispatch via Headless Terminal (`scripts/dispatch.py`)

Always invoke headless agents through `scripts/dispatch.py` located alongside this `SKILL.md` (auto-discovered at `~/.agents/skills/agent-orchestrator/scripts/dispatch.py` or `~/.claude/skills/agent-orchestrator/scripts/dispatch.py`). Passing prompts via `--prompt-file` avoids shell quoting corruption on Windows and POSIX shells.

### Probe Installed CLIs & Models
```powershell
python -B "$HOME/.agents/skills/agent-orchestrator/scripts/dispatch.py" --check
python -B "$HOME/.agents/skills/agent-orchestrator/scripts/dispatch.py" --list-models claude   # or codex, agy: models + newest per family
python -B "$HOME/.agents/skills/agent-orchestrator/scripts/dispatch.py" --codex-status   # Codex Switch profiles + usage
```

### Start a Headless Worker Turn
```powershell
python -B "$HOME/.agents/skills/agent-orchestrator/scripts/dispatch.py" `
  --agent codex `
  --mode readonly `
  --model "<family-or-exact-id-if-specified>" `
  --effort high `
  --cwd "<repo-or-workdir>" `
  --prompt-file "<path/to/prompt.txt>" `
  --out "<path/to/round1-reply.md>"
```

`dispatch.py` prints a single JSON object to stdout:
`{"ok": true, "agent": "codex", "session_id": "...", "output_file": "...", "reply": "...", ...}`

### Resume a Multi-Turn Session
Pass `--resume <session_id>` from the previous turn's JSON output so the worker keeps full context across rounds:
```powershell
python -B "$HOME/.agents/skills/agent-orchestrator/scripts/dispatch.py" `
  --agent codex `
  --mode readonly `
  --model "<same-model>" `
  --cwd "<repo-or-workdir>" `
  --resume "<session_id>" `
  --prompt-file "<path/to/followup.txt>" `
  --out "<path/to/round2-reply.md>"
```

### Parallel Fan-Out
Launch multiple `dispatch.py` commands concurrently (background shell commands or parallel tool calls) with separate `--prompt-file` and `--out` paths. If two workers use `--mode write`, assign strictly disjoint files or separate git worktrees (`--cwd <worktree>`).

### Separate worker permissions, artifacts and account changes

1. **Worker permissions.** `--mode readonly` asks the provider to restrict tools. Repeat the compact safety instructions every round, including resumes. Never pair readonly with `--allow-dangerous`.
2. **Dispatcher artifacts.** Authorize `--out` separately. The dispatcher publishes a validated reply atomically. For `output_publish_failed`, use the returned `reply` and do not rerun completed work. Ordinary Codex turns use private temporary output and persistent coordination files.
3. **Account management.** Without explicit authorization, omit rotation. `--codex-profile NAME` verifies the unique saved remoteFiles identity after admission and before execution without switching. It conflicts with `--auto-switch`. Use `--codex-status` for live active usage and cached estimates for other profiles. Unknown live usage cannot justify rotation or readiness.

For a turn without dispatcher output files or new coordination artifacts, use `--mode readonly --strict-readonly` and consume `reply` in memory. Omit `--out`, rotation and dangerous flags. Codex needs existing coordination files. Strict mode cannot suppress provider session logging, token refresh, hooks or external tool effects. If literal zero state changes are required, use an independently isolated environment or do not launch.

### Authorized Codex account management

- `--codex-switch best|next|NAME` changes credentials. **`--codex-wait` can also change credentials** while waiting. `--force-switch` is a compatibility flag with all safety checks intact. Never run login/logout, move tokens, change storage settings or redeem credits on someone else's behalf.
- Only opt into `--auto-switch` when authorized to rotate and resume. It may switch before attempt one. Terminal rotation requires the VS Code session, extension, supported local context and `remoteFiles` storage. These profiles contain plaintext secrets. SecretStorage can require a manual status-bar switch. Report `profile_with_usage` and preserve the handoff only where authorized. A window reload may interrupt the orchestrator.
- The dispatcher caps retries at nine worker attempts, eight rotation requests including preflight and no-ops, one confirmed session-unavailable fallback and six hours of cumulative quota waiting by default. `--max-wait 0` disables quota sleeping. A write or auto turn requires evidence of pre-execution failure for replay. Missing session evidence on quota, uncertain side effects, unconfirmed termination or uncertain replacement require investigation.
- Up to eight cooperating workers share a credential home. A switch waits for all slots. Independent writers can race the final credential check and replacement. Dispatcher crashes can release locks while descendants survive. Check the [CLI reference](references/cli-reference.md) before recovering.

## Step 3: Orchestration Patterns & Convergence

- **Collaborative Planning:** for working out the best strategy, plan, feature, design, or decision with a partner.
  - Read [references/collaborative-planning.md](references/collaborative-planning.md) first and follow it. In short: both sides draft independently, critique each other against the user's ranked criteria, stress-test the merged plan, and you deliver one complete plan.
  - Run the number of rounds the user asked for, even if both sides agree early.
- **Consensus / Debate Loop:** for getting sign-off on a specific artifact or settling a narrow question. It stops at agreement, so use Collaborative Planning when the goal is the best answer.
  - Instruct the worker to end each turn with `AGREEMENT: YES` or `AGREEMENT: NO` followed by numbered blocking objections.
  - Keep resuming the same `session_id` with counterproposals until all participants emit `AGREEMENT: YES`.
  - Enforce a round cap (default **6 rounds** unless the user sets another limit); if unreached, stop and present the remaining points of disagreement.
- **Parallel Council:**
  - Send the identical brief (`--mode readonly`) to 2–3 agents concurrently, then synthesize agreements, divergences, and optionally run one cross-critique round sharing the anonymized/attributed points.
- **Builder + Independent Reviewer:**
  - Run Builder with `--mode write` (and tests), then pass the diff/test scope to Reviewer with `--mode readonly`. Resume Builder with any blocking findings until Reviewer approves and checks pass.
- **Self-Orchestration:**
  - Any of `codex`, `claude`, or `agy` can invoke headless instances of itself (e.g., fresh-context review, different `--model`, or parallel shards).

## Step 4: Guardrails & Anti-Recursion

- **Anti-recursion clause:** Include in every worker prompt: *"You are a headless worker invoked by an orchestrator. Complete only your assigned turn; do not spawn nested orchestrator sessions unless explicitly instructed."*
- **Permission safety:** Keep `--mode readonly` by default. Never pass `--allow-dangerous` unless the user explicitly asks to bypass permission/sandbox prompts.
- **Prompt hygiene:** Write long prompts to a temp or scratch file (`--prompt-file`), never pass credentials or secrets via CLI flags, and inspect `--out` / `reply` before acting on worker claims.
- For raw CLI flags (`codex exec`, `claude -p`, `agy --output-format json`) and parsing details, see [references/cli-reference.md](references/cli-reference.md).
