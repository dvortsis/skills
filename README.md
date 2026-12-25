# Skills

A collection of Agent Skills for AI coding assistants and agents.

- [Cross-Agent Orchestrator](./skills/agent-orchestrator/SKILL.md) runs Codex, Claude Code and Antigravity as headless workers for tasks, reviews, debates and multi-round collaborative planning.
- [Comprehensive Application Audit](./skills/comprehensive-application-audit/SKILL.md) reviews an application across 58 areas and produces an evidence-backed report and remediation roadmap.
- [Semantic Versioning](./skills/semantic-versioning/SKILL.md) manages SemVer 2.0.0, Conventional Commits, automated releases, build provenance, SLSA/OIDC/Sigstore supply-chain security, OCI traceability, and safe commit-history audits.

## Skill Collections

- [**UI Design Skills**](./ui-design-skills/README.md): 15 canonical subject-specific Agent Skills (plus 10 on-demand `references/*.md` files) for building, polishing, and reviewing modern application interfaces, dashboards, and explanatory visuals. Start with `application-interface-design` for application UI work or `design-review` for QA. `material-design-3-ui` remains the specialist for Material Design 3 projects.
- [**Documentation Skills**](./documentation-skills/README.md): 5 Agent Skills that build slide decks, Word/PDF documents, training, forms, e-learning, and complexity-adaptive GitHub Markdown documentation in the brand of the project they run in, each behind a lint gate.

## Validate pending changes

From the repository root, run `python scripts/verify-skills.py --working-tree` for read-only candidate validation and `python scripts/test-ui-design-skills.py` for package contracts and disposable export checks. Candidate mode includes nonignored untracked skill files, respects deletions and cannot distribute. Review and track intended new files before production export. Live junctions expose checkout edits immediately. Prefer an isolated checkout for coordinated changes and preserve pending work before updating linked files.

The verifier supports a restricted front-matter subset. Use UTF-8 (optional BOM), LF or CRLF and exact `---` lines. Provide `name` and `description` as single-line strings. Optional `compatibility` describes requirements. Optional `version` or `metadata.version` uses major.minor.patch with optional prerelease/build suffixes. Under `metadata:` indent scalar fields by two spaces and use a valid YYYY-MM-DD for `updated`. Keys must be unique within each mapping. Quote ambiguous values and punctuation such as a colon followed by space. UI skill scalars use JSON-style double quotes. Other collections also support plain and single-quoted strings. Comments, lists, deeper mappings and multiline scalars are unsupported.

## Synchronize skills

Use **one** installation method per target directory so competing copies do not drift:

- **Windows global junctions:** `scripts/install-skills.ps1` / `scripts/sync-skills.ps1` (links `~/.agents/skills/<name>` into this checkout).
- **Project export copies:** `python scripts/verify-skills.py --project /path/to/project` (writes tracked files + `.skill-sync.json` markers into `.agents/skills` and `.claude/skills`).
- **`npx skills` CLI (package-level):** target `./ui-design-skills` from the repository root (or `.` inside `ui-design-skills`) when installing only the UI collection.

### Individual `.zip` archives

Each validated Git skill is packaged deterministically as `<skill-name>.zip` containing a single top-level `<skill-name>/` directory (`<skill-name>/SKILL.md`, ready for Claude.ai / Agent Skills upload):

- **Direct download (rolling release):** every push to `main` updates the rolling [`latest-skills`](https://github.com/dvortsis/skills/releases/latest) GitHub Release. Individual archives are always available at `https://github.com/dvortsis/skills/releases/latest/download/<skill-name>.zip`, alongside `SHA256SUMS.txt`.
- **Local build:** run `python scripts/verify-skills.py --zip` from a clean checkout of `main` to generate all archives and `SHA256SUMS.txt` under gitignored `dist/` (or pass `--zip /path/to/dir`). `scripts/sync-skills.ps1` refreshes `dist/` automatically on each sync.

On partial export failure, `verify-skills.py` reports completed destinations, the failed destination, and whether prior copies were backed up (printing the backup path immediately upon first backup); inspect partial copies and backups, fix the cause and rerun the same command to skip intact destinations. First-time installations may have no backup. Keep LF line endings on managed text files to avoid raw-byte SHA-256 marker conflicts across Windows (`core.autocrlf`) and Linux checkouts.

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

GitHub Actions validates pull requests and pushes to main. It can also propose skill updates in the projects you choose. One export serves three cloud environments:

| Project folder | Used by |
|---|---|
| `.agents/skills` | Codex Cloud and Antigravity Cloud |
| `.claude/skills` | Claude Code Cloud |

Configure distribution with an authenticated GitHub CLI:

```bash
python scripts/configure-cloud-sync.py --list
python scripts/configure-cloud-sync.py --set-targets owner/project owner/another-project
gh secret set SKILL_SYNC_TOKEN --repo dvortsis/skills
python scripts/configure-cloud-sync.py --trigger
```

- `--list` shows the targets, the auto-merge setting, whether the token exists and recent workflow runs. It never reads the token value.
- `--set-targets` checks each repository, then replaces the `SKILL_TARGETS` Actions variable. Delete the variable to disable distribution.
- `--auto-merge true` or `--auto-merge false` sets the `SKILL_AUTO_MERGE` Actions variable.
- `--trigger` runs **Validate and distribute skills**. Pushes to main also run it.
- `--repo OWNER/REPO` selects a different source repository.

`SKILL_SYNC_TOKEN` is a fine-grained personal access token scoped to the target repositories, with **Contents** and **Pull requests** set to read and write.

Each target has one rolling pull request from the `skills-sync/main` branch. Later syncs replace the branch contents and reuse the open pull request, or close it when the target is already up to date. Avoid adding your own commits to this branch.

By default, the workflow squash-merges each pull request or enables auto-merge. If neither is possible, the pull request stays open for review. To review every update yourself, set `SKILL_AUTO_MERGE=false` with `--auto-merge false`. A pull request that already has auto-merge enabled keeps it until you turn it off there.

The `cloudExclude` list in [skills-manifest.json](skills-manifest.json) names Git-managed skills to leave out of project exports, such as `agent-orchestrator`. Excluded skills remain in local links and `.zip` archives. If a project already has an intact exported copy, the next export backs it up and removes it. An edited or unmanaged copy stops the export.

Run `python scripts/test-sync.py` to exercise installation, repeat exports, edit detection and backups in a temporary project.

