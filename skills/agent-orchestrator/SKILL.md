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
   - **Always use the newest model in the requested family.** When the user names a family ("Opus", "Sonnet", "Fable", "Haiku", "Astra", "Neon"), pass the bare family name, such as `--model opus`, not a versioned ID from memory. `dispatch.py` resolves it each turn to the newest model that CLI lists, so a new release (for example Opus 5.6) is used as soon as it ships. The result reports `model_requested` and the `model` that ran.
   - Pass a full versioned ID, or add `--exact-model`, only when the user asks for that exact version. Full IDs are never changed.
   - **Never silently substitute or downgrade a requested model.** If a CLI rejects a model ID, stop and report the exact error. Run `--list-models <agent>` to see each family's newest model.
4. **Permission mode:** default to `readonly` for planning, reviews, and debates; use `write` (or `auto` if requested) only when the worker is explicitly asked to edit files or run mutating commands.

If target agent(s), orchestration behavior, or a requested model is missing or ambiguous, ask the user before spawning workers. Collaborative planning has its own defaults (see its guide), so ask there only when the objective is unclear.

## Step 2: Dispatch via Headless Terminal (`scripts/dispatch.py`)

Always invoke headless agents through `scripts/dispatch.py` located alongside this `SKILL.md` (auto-discovered at `~/.agents/skills/agent-orchestrator/scripts/dispatch.py` or `~/.claude/skills/agent-orchestrator/scripts/dispatch.py`). Passing prompts via `--prompt-file` avoids shell quoting corruption on Windows and POSIX shells.

### Probe Installed CLIs & Models
```powershell
python ~/.agents/skills/agent-orchestrator/scripts/dispatch.py --check
python ~/.agents/skills/agent-orchestrator/scripts/dispatch.py --list-models claude   # or codex, agy: models + newest per family
python ~/.agents/skills/agent-orchestrator/scripts/dispatch.py --codex-status   # Codex Switch profiles + usage
```

### Start a Headless Worker Turn
```powershell
python ~/.agents/skills/agent-orchestrator/scripts/dispatch.py `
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
python ~/.agents/skills/agent-orchestrator/scripts/dispatch.py `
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

### Codex Usage Limits: Rotate Codex Switch Profiles (VS Code only)

Applies only when the session runs inside VS Code **and** the Codex Switch extension (`woozy-masta.codex-switch`) is installed. Run `dispatch.py --codex-status` once at the start: if `codex_switch_available` is `false`, skip this section.

Goal: keep Codex workers building until **every** saved profile is out of usage, then wait for the earliest reset and keep going.

1. **Check usage** with `--codex-status`. The active profile is read live; the others come from the extension's cache (see `age_sec`). A profile is `exhausted` when its 5-hour or weekly window is at 100%.
2. **Run Codex turns with `--auto-switch`.** On a usage-limit failure, the dispatcher:
   - switches to the saved profile with the most usage left,
   - resumes the same thread with a "check `git status`, then continue" prompt (if the resume fails, it starts a fresh session with a handoff prompt), and
   - when no profile has usage, waits until the earliest reset plus 60 s (capped by `--max-wait`, default 6 h), then continues.
   The JSON result has a `codex_switch` event log. Long waits block, so run auto-switch dispatches as background commands.
3. **Manual steps when needed:**
   - `--codex-switch best|next|<profile name>` switches profiles.
   - `--codex-wait` blocks until a profile has usage, switching to it when possible.
4. **Terminal switching needs `codexSwitch.storageMode = remoteFiles`.**
   - With the default (`auto`/`secretStorage` locally), tokens live in VS Code SecretStorage. The dispatcher can read usage and wait, but it cannot switch accounts.
   - In that case, auto-switch and `--codex-wait` return `error_kind: "usage_limit_manual_switch"` (with `profile_with_usage`) as soon as another profile has usage. Ask the user to click the Codex Switch status-bar item, then re-run the turn with `--resume <session_id>`.
   - Before asking for that click, write the orchestration state to a file in the workspace: task, round, worker session IDs, and files touched. If `codexSwitch.reloadWindowAfterProfileSwitch` is on, a status-bar switch restarts the VS Code extension host, which can end an extension-hosted agent session, so the next session must be able to pick up from that file. Switching from the terminal (in remoteFiles mode) does not trigger that restart.
   - To enable terminal switching, the user does this once: *Codex Switch: Export Settings* → set `codexSwitch.storageMode` to `remoteFiles` (this restarts the extension host) → *Codex Switch: Import Settings*. Tokens are then stored as plaintext files under `~/.codex-switch/`. Never change that setting or move tokens on the user's behalf.

Rules:
- Switch only between turns, and only from the orchestrator. Parallel Codex workers share one account, so one switch moves all of them. Concurrent `--auto-switch` dispatches serialize through a lock and do not flip-flop.
- Never run `codex logout` or `codex login` to change accounts. Never redeem `reset_credits_available` (free limit resets) unless the user asks.
- Never print or copy `auth.json` or the profile token files. Report profiles by display name only.
- This rotation applies to Codex **workers**. A Codex orchestrator session that is itself out of usage cannot rotate itself mid-turn.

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
- For raw CLI flags (`codex exec`, `claude -p`, `agy -p`) and parsing details, see [references/cli-reference.md](references/cli-reference.md).
