# Skills

A collection of Agent Skills for AI coding assistants and agents.

- [Cross-Agent Orchestrator](./skills/agent-orchestrator/SKILL.md) runs Codex, Claude Code and Antigravity as headless workers for tasks, reviews, debates and multi-round collaborative planning.
- [Test Triage](./skills/test-triage/SKILL.md) watches test runs from the side, diagnoses failed, slow and flaky tests from masked digests and resource patterns, and decides whether to continue or stop, waking the agent only when needed.
- [Comprehensive Application Audit](./skills/comprehensive-application-audit/SKILL.md) reviews an application across 58 areas and produces an evidence-backed report and remediation roadmap.

## Skill Collections

- [**UI Design Skills**](./ui-design-skills/README.md): 15 subject-specific Agent Skills for building, polishing, and reviewing modern application interfaces and data visualizations.
- [**Documentation Skills**](./documentation-skills/README.md): 5 Agent Skills that build slide decks, Word/PDF documents, training, forms, e-learning and GitHub setup guides in the brand of the project they run in, each behind a lint gate.

## Synchronize skills

Use Git, Python 3.10+ and, on Windows, PowerShell 7. Run these commands from a clean checkout of `main`.

### Windows

```powershell
pwsh -File scripts/install-skills.ps1 -Schedule
pwsh -File scripts/sync-skills.ps1
python scripts/verify-skills.py --verify-links $env:USERPROFILE
```

The installer creates missing junctions. Each app points to `~/.agents/skills/<name>`, which points to this checkout for Git-managed skills. Keep the checkout in place. The optional `-Schedule` switch registers `Dvortsis-Skills-Sync` at login and every six hours while signed in. To pause updates, run `Disable-ScheduledTask -TaskName Dvortsis-Skills-Sync`.

The updater requires a clean main branch, saves the previous Git revision as a ZIP in `~/.skill-sync/`, and fast-forwards from origin. Check `~/.skill-sync/sync.log` for results. Use `-Offline` to repair missing links without fetching. If a folder conflicts, compare it with the intended target and move your copy aside before retrying.

Add a skill under a collection listed in [skills-manifest.json](skills-manifest.json) and commit its files. Its directory must match the front matter name. The `localOnly` list identifies separately installed skills to link when present. Their original installers handle content updates. Keep provider-specific skills in each app's own directory. Removing a skill from the catalog requires manual cleanup of obsolete links or exports.

### Cloud projects

For a one-time export, run `python scripts/verify-skills.py --project /path/to/project`. The destination must already exist. Commit the generated `.agents/skills` and `.claude/skills` directories to make the skills available in project checkouts. Review the changes before committing.

For a Linux cloud environment with access to this repository, use the following in both setup and maintenance. Set `PROJECT_ROOT` to the project checkout, or start in its root. Keep the Skills checkout outside the project.

```bash
set -eu
skills_dir="$HOME/.cache/dvortsis-skills"
if [ ! -d "$skills_dir/.git" ]; then
  git clone --branch main https://github.com/dvortsis/skills.git "$skills_dir"
fi
bash "$skills_dir/scripts/sync-skills.sh" "${PROJECT_ROOT:-$PWD}"
```

Exports include only tracked skill files. Each `.skill-sync.json` records SHA-256 hashes for conflict detection. Keep these files with the skills. Unmanaged folders, redirected destinations and edited copies stop the export. Backups go under `.skill-sync-backups` beside the project. Cloud setup writes files into the checkout. Use the pull request workflow below if you prefer to keep them committed.

### Automatic project pull requests

GitHub Actions validates pull requests and pushes to main. To enable distribution, set the Skills repository Actions variable `SKILL_TARGETS` to a JSON array such as `["owner/project"]`. Add a `SKILL_SYNC_TOKEN` Actions secret scoped to the selected repos with Contents and Pull requests read/write access. Leave the variable unset to disable distribution. Run **Validate and distribute skills** manually or push to main. Review and merge the generated pull requests in each target.

Run `python scripts/test-sync.py` to exercise installation, repeat exports, edit detection and backups in a temporary project.

