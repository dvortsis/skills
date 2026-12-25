# UI Design Skills

Canonical repository/root folder: `ui-design-skills`.

Fifteen portable, subject-specific Agent Skills (plus ten cohesive on-demand `references/*.md` files) for building, modernizing, and reviewing modern, people-centric application interfaces, dashboards, and explanatory visuals.

The package separates **decision ownership** from **precedence authority**: each subject has one canonical owner, while every `SKILL.md` embeds the same compact 6-level Authority Contract so skills stay self-contained even when exported individually (without relying on this README).

## Skills and ownership

| Skill | Owns | On-demand reference |
|---|---|---|
| `application-interface-design` | Coordinating entry workflow (3 modes), composition hypothesis, navigation, forms/recovery, tables/lists, overlays/focus, universal states, semantic color/surface discipline, accessibility, content integrity, Tailwind/daisyUI adapter | `workflows-and-patterns.md`, `accessibility-and-resilience.md`, `visual-direction-and-components.md`, `tailwind-daisyui.md` |
| `design-review` | Evidence-based critique & QA across the effective system, independent rendered observation, positive craft questions, verification modes, AI failure-mode catalog | `verification-and-failure-modes.md` |
| `layout-spacing` | Spacing ramp fallback, compact working role map, proximity, whitespace hierarchy, density, logical spacing properties | — |
| `layout-grids` | Intrinsic/flow layouts, columns, gutters, margins, 12-col fallback, `minmax(0, 1fr)` / `min-inline-size: 0`, reading order, asymmetry | — |
| `responsive-layout` | Config-first breakpoint reconciliation, Fluent fallback ranges, `@container` queries, `svh`/`dvh` decision method, adaptation techniques, state continuity | — |
| `typography-ui` | Font precedence & selection, optical sizing, availability/licensing, fallback metrics, multilingual coverage, scale, line-height, measure, tracking, tabular numerals, wrapping | — |
| `component-geometry` | Radius fallback (`16/12/8/4px`), concentric corner math, canonical pill rule, borders, control heights, WCAG 2.2 SC 2.5.8 & touch/pointer target bounds | — |
| `iconography-ui` | Installed icon family check, fallback (`Phosphor Bold/Fill` or `Radix`), consistency, RTL mirroring, optical alignment, accessible names, canonical emoji rule | — |
| `motion-ui` | Duration/easing fallbacks, immediate content availability, bounded presentation-only stagger, interruption, reduced-motion parity, motion safety | — |
| `minimalist-visual-style` | Optional editorial-minimalist aesthetic (flat surfaces, quiet chrome, no gradients) when explicitly requested or selected for greenfield | — |
| `analytics-chart-selection` | Implementation-neutral intent inference, chart-type selection/critique, qualified baselines, CVD-safe encodings, contextual precision, downsampling eligibility, renderer-neutral handoff | `chart-selection-and-craft.md` |
| `dashboard-storytelling` | Renderer-neutral audience-matched dashboard archetypes (5 types), narrative order, filters/parameters, cross-filter/cross-highlight/highlight-only/drill contracts | `narrative-and-interactions.md` |
| `data-visualization-design` | Version-aware Tremor implementation (Tremor Raw vs. `@tremor/react` v3), separate filter/highlight/emphasis paths, downsampling preservation, validation hooks | `tremor-implementation.md` |
| `analytics-validation` | Independent source-data reconciliation, metric contracts, default baseline vs. unrestricted state, per-check outcomes & aggregate summary rule, downsampling & security checks, redacted reporting | `validation-scenarios.md` |
| `infographic-design` | Library-neutral explanatory visual selection & 8 information structures, accessible equivalents, quantitative claims handoff to `analytics-validation`, optional AntV adapter | `antv-implementation.md` |

## Shared 6-level authority contract

1. Hard constraints: safety, security, privacy, truthful data, and essential functional correctness.
2. Explicit user requirements and applicable accessibility obligations (surface conflicts explicitly and propose accessible ways to meet the goal).
3. Task, analytical, and platform requirements.
4. Established coherent product system or explicitly selected design language within scope (evaluated per subject: `preserve`, `improve within conventions`, `fill unresolved gap`, or `replace under explicit redesign authority`).
5. Canonical subject-owner fallback defaults for decisions unresolved by levels 1–4.
6. Optional aesthetic refinements consistent with the selected direction.

- **Color ownership:** No skill imposes a product hue palette or forces light/dark mode. For truly greenfield projects, `application-interface-design` defines a 5-step initialization sequence (supplied brand tokens → framework/platform defaults → provisional accessible system-derived semantic roles → disclose missing identity if material → bespoke palette only when delegated).
- **Curated greenfield fallbacks:** Fluent-inspired spacing ramp, `16/12/8/4px` radii, editorial typography candidates with availability checks, restrained `150–250ms` / `300–500ms` motion, `Phosphor Bold/Fill` or `Radix` icons, and `minimalist-visual-style` (no gradients) only when active.
- **Material Design 3 interoperability:** When Material Design 3 is explicitly requested or established, `material-design-3-ui` owns Material-specific conventions while `ui-design-skills` cooperates on workflows, analytics, and verification.

## Execution modes and routing

- **Focused adjustment:** inspect affected context → consult relevant owner → implement → verify affected states/regressions.
- **Screen or workflow:** 7-step design-first workflow in `application-interface-design`, including a concise **Testable Composition Hypothesis**, **Composition-to-Render Comparison** (independent rendered observation first), and evidence-based completion gate.
- **Product / multi-screen redesign:** adds cross-screen IA, navigation continuity, shared primitive governance, and multi-screen journeys.

Consult each relevant owner non-recursively when its decision becomes applicable; revisit an owner when new evidence, changed scope, or an observed defect changes the decision.

## Three distinct installation paths (do not mix on the same target)

Pick **one** method per target directory/skill so competing copies do not drift:

1. **Repository Windows synchronization (global junctions):** run `pwsh -File scripts/install-skills.ps1 -Schedule` and `pwsh -File scripts/sync-skills.ps1` from this repository. Links `~/.agents/skills/<name>` (and provider dirs) directly into this checkout.
2. **Repository project export (managed copies with `.skill-sync.json`):** run `python scripts/verify-skills.py --project /path/to/project` from a clean checkout. Copies tracked files only (including bundled `references/*.md`) into `.agents/skills` and `.claude/skills`.
3. **`npx skills` CLI:** target **`./ui-design-skills`** from the repository root, or **`.`** from inside `ui-design-skills/`, and compare discovery against the 15 expected names below before installing:

```powershell
# From repository root:
npx skills add ./ui-design-skills --list

# Install all 15 globally:
npx skills add ./ui-design-skills `
  --skill '*' `
  --agent codex `
  --agent claude-code `
  --agent antigravity `
  --global
```

*(Note: verify actual CLI discovery on your installed `npx skills` release; project-local and global installations may coexist depending on provider precedence.)*

Expected 15 canonical skill names:
`analytics-chart-selection`, `analytics-validation`, `application-interface-design`, `component-geometry`, `dashboard-storytelling`, `data-visualization-design`, `design-review`, `iconography-ui`, `infographic-design`, `layout-grids`, `layout-spacing`, `minimalist-visual-style`, `motion-ui`, `responsive-layout`, `typography-ui`.

### Candidate verification and rollout

Run `python scripts/verify-skills.py --working-tree` and `python scripts/test-ui-design-skills.py` from the repository root. The first command reports nonignored untracked candidates. Include them in the reviewed change before distribution. The second runs production verification and export against an isolated source and separate destination. It checks both provider copies byte for byte. The UI package alone excludes root redirects and the Material specialist.

Windows junctions expose edits immediately. Prefer an isolated checkout outside active link targets for a multi-file migration. Record the starting revision and preserve existing edits and untracked files. If editing in place, save the affected files first, update dependencies before callers and restore only the affected files from that snapshot if verification fails. A Git revision alone cannot restore pending edits.

### Partial-update recovery and line-ending note

- `verify-skills.py --project` preflights every destination before replacing any, prints the backup directory as soon as the first prior copy is backed up, and reports completed vs. failed destinations (including first-time installs with no prior backup) on error. Inspect the reported destinations and any backup beside the project. Resolve the failure and rerun the same command. Intact copies are skipped. For rollback, compare each backup with its corresponding destination and preserve local edits. New installs may have no previous copy.
- Marker fingerprints use raw-byte SHA-256 hashes. Keep LF line endings on managed text files to avoid false modification conflicts across Windows (`core.autocrlf`) and Linux checkouts.

## Behavioral evaluation scenarios

Structural tests (`python scripts/test-ui-design-skills.py`) verify catalog integrity, front-matter validity, contract sync, reference paths, anti-regression rules, and export safety — they do **not** prove live cross-provider trigger accuracy or rendered visual quality. Use these seven contrasting scenarios for live before-and-after behavioral evaluation (capturing prompt, available skills, project context, loaded references, first delivery, evidence, failures, limitations, and follow-up corrections):

| Scenario | Essential acceptance condition |
|---|---|
| **Dense operational workspace** | Urgent work takes priority over decorative summary content |
| **Existing branded product** | Established typography, geometry, and identity survive an unrelated improvement |
| **Greenfield application** | Coherent task-specific composition without invented brand requirements |
| **Linked analytical dashboard** | Base population and selected subset reconcile, including non-additive measures |
| **Consequential mobile form** | Drafts, focus, recovery, and submission safety survive relevant transitions |
| **Non-Tremor visualization** | Existing renderer retained with transferable analytical safeguards |
| **Small isolated adjustment** | No unrelated redesign or excessive execution ceremony |

Use the same inputs on both runs and save the first result before giving corrective feedback. For the linked dashboard, supply 100 eligible rows with 20 conversions and a 30-row segment with 9 conversions. Expect a 20% base and a separate 30% segment rate when highlighting. For the mobile form, change width mid-edit, simulate a lost acknowledgement and check status before retry. For the small adjustment, compare the diff with the requested scope.

## Source design references

- Microsoft Fluent 2 Layout: https://fluent2.microsoft.com/layout
- Uber Base Dimensions: https://base.uber.com/6d2425e9f/p/598458-dimensions
- Uber Base Layout Grids: https://base.uber.com/6d2425e9f/p/785d5f-layout-grids
- W3C WCAG 2.2: https://www.w3.org/TR/WCAG22/
- W3C WAI-ARIA APG Dialog (Modal): https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/
- Tableau Visual Best Practices: https://help.tableau.com/current/blueprint/en-us/bp_visual_best_practices.htm
- Power BI Visual Interactions: https://learn.microsoft.com/en-us/power-bi/create-reports/service-reports-visual-interactions
- Tremor docs (Raw & current): https://www.tremor.so/docs/visualizations
- AntV Infographic: https://infographic.antv.vision/
- Original design-review provenance: https://crit.officialjp.com

The package does **not** import the color palettes of those design systems.
