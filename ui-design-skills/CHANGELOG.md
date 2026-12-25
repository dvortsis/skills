# Changelog

## Unreleased

- Removed the `designing-application-interfaces` and `designing-tremor-charts` redirects. `MIGRATION.md` lists their replacements.

## v2.0.0 — Strategy Reconciliation & Execution Hardening

*(Adopted package release version reconciling the 4-round validation audit; historical unversioned entries remain preserved below.)*

- Retained all 15 canonical skill identities and converted `application-interface-design` into the framework-neutral coordinating entry skill with 3 proportional execution modes (`Focused adjustment`, `Screen or workflow`, `Product / multi-screen redesign`), a 7-step design-first workflow, a 9-point **Testable Composition Hypothesis**, and **Composition-to-Render Comparison** (independent rendered observation first).
- Embedded one compact, mechanically synchronized 6-level **Authority and precedence** contract across all 15 canonical skills (zero duplicated numeric/visual defaults inside the authority block; clarifies ownership vs. authority, explicit style selection, and product color ownership).
- Added exactly **10 cohesive on-demand `references/*.md` files** across `application-interface-design` (4), `design-review` (1), and the 5 analytics/infographic skills (1 each), with decision-triggered `Trigger / Read / Required result / Fallback` routing and non-recursive consultation.
- Fixed precedence and technical defects:
  - `typography-ui`: restored coherent product typeface precedence; removed `SF Pro Display` generic cross-platform body default and categorical rejection of `Inter`/`Roboto`/`Open Sans`; added variable optical sizing, font availability/licensing, fallback metrics, multilingual coverage, `text-wrap: balance`/`pretty`, and overflow recovery.
  - `component-geometry`: aligned `16/12/8/4px` radius fallback with level 4 precedence; added border-inclusive concentric corner math; distinguished WCAG 2.2 SC 2.5.8 (`24×24` with exceptions) from ergonomic touch targets (web `44×44` CSS px, iOS `44×44pt`, Android `48×48dp`) and hybrid pointer reality; centralized canonical pill rule.
  - `responsive-layout`: added config-first framework breakpoint reconciliation, `@container` guidance, qualified `svh`/`dvh` decision method, breakpoint-boundary/short-height/keyboard checks, RTL, and single-source state continuity.
  - `layout-spacing` & `layout-grids`: added compact spacing role map, logical properties, intrinsic/flow layout alternatives, and `minmax(0, 1fr)` / `min-inline-size: 0` track overflow rules.
  - `iconography-ui`: added installed-library check, RTL directional mirroring, and canonical emoji rule.
  - `motion-ui`: replaced default delayed DOM mounting with immediate content availability, no invisible focusable controls, bounded presentation-only stagger, interruption handling, and separated motion safety from style-specific gradient rules.
  - `minimalist-visual-style`: narrowed description so generic "clean"/"modern" wording does not auto-trigger it; moved universal anti-slop copy and realistic-data rules to `application-interface-design`; preserved conditional no-gradient rule when active.
- Fixed analytics and infographic defects:
  - Removed all Tremor component/prop/URL leakage from `analytics-chart-selection` and `dashboard-storytelling`; moved live generation-labeled Tremor URLs (incl. `npm.tremor.so`) into `data-visualization-design/references/tremor-implementation.md`.
  - Restored all 7 analytical safeguards from legacy `designing-tremor-charts` (including qualified magnitude zero baseline, unequal periods, polarity awareness, CVD-safe sequential/diverging encodings, accessible summaries/equivalents, contextual errors, and stable series identity).
  - Added 5 audience-driven dashboard archetypes (including operational/exception-first).
  - Separated **cross-filter**, **cross-highlight** (base population preserved + non-additive denominators), and **highlight-only** across `dashboard-storytelling`, `data-visualization-design`, and `analytics-validation`.
  - Clarified default baseline vs. unrestricted comparison state, per-check 4 outcomes + aggregate summary rule, downsampling truth preservation, sensitive-context redaction, and conditional `analytics-validation` handoff in `infographic-design`.
- Upgraded `design-review` with 4 evidence statuses, 6 evidence methods, minimum credibility rules, 5 verification modes, independent rendered observation + 5 positive craft questions, AI failure-mode catalog, and substantiated strengths only (no mandatory 2–4 quota).
- Converted `skills/designing-application-interfaces` and `skills/designing-tremor-charts` into narrow-trigger compatibility redirects with zero competing defaults; added interoperability section to `skills/material-design-3-ui`.
- Upgraded `scripts/verify-skills.py` (restricted stdlib front-matter subset parser, `--working-tree` candidate mode, orphan/collision/symlink checks, early backup reporting + partial-failure diagnostics), added `scripts/test-ui-design-skills.py` (including disposable-source export integration test and negative fixtures), extended `scripts/test-sync.py`, updated `.github/workflows/sync-skills.yml`, and documented 3 distinct installation paths + 7 behavioral evaluation scenarios in `README.md`.

### Verification and worked examples

- Added a baseline section map, linked-selection and distinct-count fixtures, chart decision examples and an accessible infographic model.
- Clarified modal and nonmodal focus, target spacing exceptions, responsive state transfer, contrast measurement and separate analytical sign-off.
- Hardened candidate file reads, metadata diagnostics, disposable export comparisons and recovery reporting.

## Historical entries before v2.0.0

The entries below describe earlier packages. Current skill counts, authority and motion behavior are specified above.

### Subject-specific refactor

- Replaced five broad skills with eleven subject-specific skills.
- Added one canonical owner for each foundational design subject.
- Preserved Fluent 2 spacing, whitespace, grid, alignment, and responsive principles while separating them into appropriate skills.
- Preserved the agreed global radius system: 16 / 12 / 8 / 4px.
- Preserved 150–250ms routine motion and 300–500ms larger/entrance motion.
- Preserved the rule that entrance animation never delays content access.
- Previously used staged mounting for reveals. Superseded in v2.0.0 by presentation-only staggering.
- Preserved intentional horizontal scrolling for dense charts/tables.
- Preserved restrained `shadow-sm` chart-container guidance.
- Preserved project/user ownership of color and theme mode.
- Preserved daisyUI semantic-token usage when daisyUI is used.
- Preserved existing product icon systems, with Phosphor Bold/Fill or Radix as fallback.
- Preserved the editorial/minimalist typography direction as its own canonical skill.
- Preserved the minimalist no-gradient rule.
- Added `MIGRATION.md` and updated `README.md` for `npx skills` installation.

### Packaging fix

- Canonical package root renamed to `ui-design-skills`.
- Quoted all YAML front-matter scalar values across every skill to prevent parse failures from punctuation such as colons.
- Validated all 11 `SKILL.md` front-matter blocks with a YAML parser before packaging.

### Analytics specialization

- Added `analytics-chart-selection`.
- Added `dashboard-storytelling`.
- Refactored `data-visualization-design` into the canonical Tremor implementation/API layer.
- Added an analytical question-first chart decision framework.
- Added guidance for KPI, trend, category comparison, composition, relationship, distribution, progress, funnel, tracker, combo, sparkline, and exact-lookup use cases.
- Added chart-craft guidance for axes, sorting, gridlines, labels, legends, tooltips, annotations, missing data, precision, and responsive behavior.
- Added dashboard narrative guidance from 50,000-foot status through trend, drivers, segmentation, exceptions, and detail.
- Added explicit guidance for global/local filters, parameters, cross-filtering, cross-highlighting, drill-down, drill-through, navigation, click/select actions, selection visibility, and reset behavior.
- Updated `design-review` to review chart-selection, dashboard-storytelling, and Tremor implementation as separate concerns.
- Package now contains 13 subject-specific skills.

### AntV Infographic integration

- Added `infographic-design`.
- Package now contains 14 subject-specific skills.
- Added explicit routing between analytical charts and explanatory infographics.
- Added information-structure guidance for lists, sequences, timelines, comparisons, hierarchies, relationships, cycles, and grouped/matrix structures.
- Added AntV Infographic implementation guidance for declarative syntax, custom templates, curated template registries, project-controlled themes, SVG resources, responsive layouts, and accessible fallbacks.
- Added restrictions preventing AntV's decorative defaults from overriding the product design system.
- `minimalist-visual-style` constraints continue to prohibit gradients and decorative effects when active.
- Updated `analytics-chart-selection`, `dashboard-storytelling`, and `design-review` to recognize `infographic-design` as the canonical infographic owner.

### Analytics validation

- Added `analytics-validation`.
- Package now contains 15 subject-specific skills.
- Added source-of-truth metric contracts and expected-value reconciliation.
- Added dashboard baseline validation and chart-to-source validation.
- Added chart-to-chart/KPI/table consistency checks.
- Added filter, multi-filter, click-action, cross-filter, cross-highlight, parameter, drill-down, drill-through, reset, and state-persistence validation.
- Added grain, timezone, null, distinct-count, stale-data, security-context, and asynchronous-state mismatch triage.
- Added validation-matrix and expected-versus-actual reporting guidance.
- Added test-layer guidance for unit, data/query, component, and end-to-end tests.
- Updated `analytics-chart-selection`, `dashboard-storytelling`, `data-visualization-design`, and `design-review` to hand off analytical correctness to `analytics-validation`.
