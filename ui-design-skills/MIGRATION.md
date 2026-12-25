# Migration History & Compatibility Redirects

## v2.0.0 — Strategy Reconciliation & Execution Hardening

This release reconciles precedence, narrows legacy trigger descriptions, consolidates deep domain guidance into 10 on-demand `references/*.md` files, and adds stdlib validation and contract tests while retaining all **15 canonical skill identities**.

### Root-level legacy compatibility redirects

The two superseded broad skills under root `skills/` remain temporarily as **narrow-trigger compatibility redirects** (explicit legacy name only, zero competing defaults, graceful fallback if replacements are uninstalled) to avoid breaking existing links or invocations:

| Legacy skill | Status | Canonical replacements |
|---|---|---|
| `skills/designing-application-interfaces` | Compatibility redirect | `application-interface-design`, plus the 7 foundation skills (`layout-spacing`, `layout-grids`, `responsive-layout`, `typography-ui`, `component-geometry`, `iconography-ui`, `motion-ui`), optional `minimalist-visual-style`, and `design-review` |
| `skills/designing-tremor-charts` | Compatibility redirect | `analytics-chart-selection` (chart choice & craft), `dashboard-storytelling` (narrative & interactions), `data-visualization-design` (Tremor implementation), and `analytics-validation` (reconciliation & testing) |
| `skills/material-design-3-ui` | Active specialist | Retained for Material Design 3 projects with an explicit interoperability contract |

All 7 analytical safeguards from `designing-tremor-charts` (qualified magnitude zero baseline, unequal reporting periods, polarity awareness, sequential/categorical/diverging CVD-safe scales, accessible summaries & exact-value equivalents, contextual error recovery, and stable series identity) were migrated into `analytics-chart-selection` and its reference before conversion to a redirect.

To retire a redirect later, remove it from `skills/` and manually clean up obsolete links/exports across connected apps (see root `README.md`).

### Key behavior & contract changes in v2.0.0

- **Unified 6-level Authority Contract:** embedded verbatim in all 15 canonical skills (no duplicated numeric spacing/radius/font/motion defaults inside the authority block). Installed skills no longer depend on `ui-design-skills/README.md` for precedence rules.
- **Typography precedence:** `typography-ui` no longer silently overrides coherent established product typefaces; editorial defaults apply to unresolved/greenfield scopes or authorized redesigns. `SF Pro Display` is no longer prescribed as a generic cross-platform body font.
- **Motion safety:** `motion-ui` replaces default delayed DOM mounting with immediate content availability, no invisible focusable controls, and optional bounded presentation-only staggering.
- **Cross-highlighting separation:** `data-visualization-design` separates cross-filter, cross-highlight (preserving full base population and non-additive denominators), and highlight-only.
- **Modal vs. nonmodal focus:** `application-interface-design` separates modal dialogs/drawers from persistent panes, anchored popovers, menus, and tooltips.
- **Framework decoupling:** `application-interface-design` is framework-neutral (Tailwind/daisyUI moved to `references/tailwind-daisyui.md`). `analytics-chart-selection` and `dashboard-storytelling` are 100% implementation-neutral (Tremor APIs and generation-labeled URLs live in `data-visualization-design/references/tremor-implementation.md`). `infographic-design` works without `@antv/infographic` (`references/antv-implementation.md` is conditional) and requires `analytics-validation` whenever real quantitative claims appear.
- **Evidence-based QA:** `design-review` evaluates the effective system (no duplicated numeric authority), requires independent rendered observation before intent comparison, pairs 4 evidence statuses with minimum credible evidence methods, separates review-only from authorized fixes, and removes the mandatory 2–4 strengths quota.

### Progressive disclosure (`references/*.md`)

Ten cohesive reference files live inside their owning skill directories:
- `application-interface-design/references/`: `workflows-and-patterns.md`, `accessibility-and-resilience.md`, `visual-direction-and-components.md`, `tailwind-daisyui.md`
- `design-review/references/`: `verification-and-failure-modes.md`
- `analytics-chart-selection/references/`: `chart-selection-and-craft.md`
- `dashboard-storytelling/references/`: `narrative-and-interactions.md`
- `data-visualization-design/references/`: `tremor-implementation.md`
- `analytics-validation/references/`: `validation-scenarios.md`
- `infographic-design/references/`: `antv-implementation.md`

---

## Earlier split: from the previous five-skill package

| Previous skill | Replaced / distributed into |
|---|---|
| `designing-layout-systems` | `layout-spacing`, `layout-grids`, `responsive-layout` |
| `designing-application-interfaces` | `application-interface-design` plus the shared foundation skills |
| `designing-tremor-charts` | `analytics-chart-selection`, `dashboard-storytelling`, `data-visualization-design`, `analytics-validation`, plus the shared foundation skills |
| `minimalist-ui` | `typography-ui`, `component-geometry`, `iconography-ui`, `motion-ui`, `minimalist-visual-style` |
| `superfuture-design-review` | `design-review` |

Tests compare the full shared authority section and check selected routing and redirect rules. Provider selection and the quality of a first delivery require live trials.

## Where the original analytical sections went

These ranges number the original level-two headings in source order at `9d75dea`. “Entry” means the skill's own `SKILL.md`. “Reference” means its single bundled guide listed above. The five inventories account for 127 headings. Repeated precedence ladders move to the shared authority section.

| Skill | Original sections and disposition |
|---|---|
| `analytics-chart-selection` (21) | 1 shared authority. 2–5 intent, form and matrix in entry and reference. 6–17 composition through critique in reference. 18–20 implementation, validation and QA in entry. 21 general links in reference, generation-specific links in the Tremor adapter. |
| `analytics-validation` (32) | 1 principle in entry. 2–8 hierarchy, contracts, matrix and independent calculations in reference. 9 splits launch defaults from unrestricted comparison. 10–20 source, peer, interaction and hidden-state checks in reference. 21–28 edge cases, freshness, roles, automation and triage in reference. 29–31 reporting, severity and sign-off use per-check outcomes. 32 sources in reference. |
| `dashboard-storytelling` (28) | 1 shared authority. 2–5 audience and question order in reference, with overview-first limited to suitable audiences. 6–10 inventory, handoffs, hierarchy and context in entry and reference. 11–14 filters through interaction map in reference. 15 callbacks moved to the Tremor adapter. 16–25 feedback through review in reference. 26–27 validation and QA in entry. 28 strategy links in reference, library links in adapter. |
| `data-visualization-design` (21) | 1 shared authority. 2–9 version, component mapping, data and presentation in reference. 10–11 events split into filter, highlight and emphasis paths to preserve denominators. 12–19 containers, adaptation, states, accessibility, performance, motion, color and validation hooks in reference. 20 QA in entry. 21 generation-labeled sources in reference. |
| `infographic-design` (25) | 1 shared authority. 2–4 form and structure in entry. 5–10 optional AntV architecture, templates and themes in reference. 11–14 typography through geometry in entry with foundation owners. 15–17 modeling, syntax and generation in reference. 18–19 responsive and semantic equivalents in entry. 20–21 editing and security in reference. 22–24 recommendation, critique and QA in entry. 25 sources in reference. |

The migration drops universal overview-first ordering, a mandatory registry for one-off graphics and assumptions about available renderer APIs. It retains the decision criteria and routes implementation to the installed stack.
