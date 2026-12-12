---
name: designing-application-interfaces
description: Designs and implements clean, modern, accessible application interfaces with Tailwind CSS and daisyUI. Use for pages, navigation, dashboards, forms, tables, cards, dialogs, settings, empty states, responsive layouts, or UI polish where hierarchy, spacing, sizing, color, icons, and interaction quality matter.
compatibility: Intended for projects using Tailwind CSS and daisyUI; verify the installed versions and existing conventions before editing.
---

# Designing Application Interfaces

Create interfaces that feel deliberate, calm, cohesive, and production-ready. Optimize for comprehension and task completion, not decoration. The user's requirements and the product's established design system take precedence over these defaults.

## Start with context

Before changing UI:

1. Inspect the existing layout, theme configuration, component patterns, breakpoints, and package versions.
2. Reuse established primitives and semantic tokens when they are sound.
3. Identify the page's primary user goal, primary action, information hierarchy, and important states.
4. Preserve framework behavior, accessibility, and business logic while improving presentation.

Do not invent a new visual language for one screen. If the existing system is inconsistent, establish a small coherent pattern and apply it within the requested scope.

## Visual hierarchy

- Give every screen one clear primary purpose and usually one visually dominant action.
- Use size, weight, spacing, and placement before adding color or decoration.
- Keep headings concise. Pair a strong page title with optional muted supporting text.
- Group related controls and separate unrelated regions with whitespace, not excessive boxes.
- Keep secondary actions quieter than primary actions. Use destructive styling only for destructive actions.
- Avoid a dashboard made of identical cards. Containers should express real grouping or interaction.

## Layout and whitespace

- Use a consistent spacing rhythm based on Tailwind's scale. Favor a small set of repeated gaps over arbitrary values.
- Start with comfortable defaults: compact gaps within a control group, medium gaps between related groups, and generous gaps between sections.
- Align edges deliberately. Repeated elements should share columns, baselines, padding, and heights.
- Constrain reading widths. Do not stretch prose, forms, or settings rows across a large monitor without purpose.
- Let dense data areas use available width while keeping surrounding chrome restrained.
- Prefer responsive grid and flex layouts. Avoid absolute positioning for ordinary application structure.
- Design mobile behavior explicitly: stack, reorder, collapse, scroll, or hide only when the hidden content is truly secondary.

## Sizing

- Use a compact, consistent control-height system. Similar controls in the same context should have equal heights.
- Keep touch targets at least about 44 by 44 CSS pixels where touch use is plausible, even when the visible icon is smaller.
- Size panels and dialogs for their content. Avoid large empty surfaces and tiny scrolling panes.
- Use minimum and maximum widths intentionally. Forms should not become harder to scan on wide screens.
- Prevent layout shift by reserving space for loading media, asynchronous content, and validation messages where practical.

## Typography

- Use the project's typeface and a restrained type scale.
- Prefer regular or medium body text; reserve bold weight for emphasis and hierarchy.
- Use comfortable line height and readable line length.
- Use muted text for supporting information, never as a substitute for disabled state or insufficient contrast.
- Use tabular numerals for comparable metrics, financial values, and time series when available.
- Avoid uppercase paragraphs, excessive letter spacing, and many competing text styles.

## Color and surfaces

- Use daisyUI semantic tokens such as `base-100`, `base-200`, `base-content`, `primary`, `secondary`, `accent`, `success`, `warning`, and `error` rather than hard-coded palette colors.
- Validate every relevant daisyUI theme, including light and dark themes. Do not assume a semantic token has the same luminance in every theme.
- Use the accent color sparingly for primary actions, current selection, focus, and key data.
- Use neutral surfaces, subtle borders, and restrained elevation. Avoid stacking border, shadow, tinted background, and glow on the same container.
- Do not communicate status through color alone. Pair color with text, shape, or an icon.
- Maintain WCAG-appropriate contrast, including focus indicators, placeholders, disabled controls, and chart labels.

## daisyUI and Tailwind implementation

- Prefer daisyUI components and semantic modifiers when they meet the need; extend them with Tailwind utilities rather than recreating them unnecessarily.
- Verify component syntax against the installed daisyUI version. Do not mix examples from incompatible versions.
- Keep class strings understandable. Extract repeated compositions into components or utilities when repetition becomes meaningful.
- Avoid arbitrary values unless the design genuinely requires a value outside the scale.
- Preserve themeability. Hard-coded colors are acceptable only for required brand or data-series colors, and should be centralized as tokens.
- Use responsive modifiers intentionally, not mechanically on every property.

## Components and interaction

### Navigation

- Make the current location unmistakable without overpowering the content.
- Keep top-level navigation short and stable. Move infrequent actions into a clearly labeled overflow menu.
- On small screens, preserve access to essential destinations and actions.

### Buttons and actions

- Use one primary button per decision area when possible.
- Use labels that describe the outcome: `Save changes`, not `Submit`.
- Put an icon before text when it aids recognition; do not decorate every button with an icon.
- Keep icon-only buttons for universally understood actions and always provide an accessible name and tooltip.
- Show progress without changing button width. Prevent accidental duplicate submissions.

### Forms

- Keep labels visible; placeholders are examples or hints, not labels.
- Place help and validation messages close to the field they describe.
- Validate at a useful moment and preserve entered values after errors.
- Group related fields, reveal advanced fields progressively, and avoid multi-column forms when scan order becomes ambiguous.
- Use the correct input type, autocomplete attributes, keyboard behavior, and accessible error associations.

### Tables and lists

- Use tables for genuinely tabular comparison; use lists or cards for heterogeneous content.
- Align numeric data consistently and keep units explicit.
- Make row actions discoverable without turning every row into a toolbar.
- Provide sorting, filtering, pagination, sticky headers, or horizontal scrolling only when the data warrants them.
- Define loading, empty, error, and no-results states separately.

### Cards

- Use cards to group a coherent concept or action, not as the default wrapper for every section.
- Keep padding and header structure consistent across sibling cards.
- Avoid deeply nested cards. Use internal spacing, dividers, or subtle surface changes instead.

### Dialogs, drawers, and popovers

- Use a modal only when the user must complete or dismiss a focused interruption before continuing.
- Use a drawer for contextual workflows that benefit from retaining page context. Use a popover for brief, lightweight content anchored to a trigger.
- Do not put long, multi-step, or highly navigational workflows in a small modal.
- Give dialogs a clear title, concise purpose, predictable action order, initial focus, focus trapping, Escape behavior, and focus restoration.
- Confirm destructive or irreversible actions with specific consequences. Do not confirm routine reversible actions.

### Icons

- Use one icon family and consistent stroke weight, size, alignment, and optical balance.
- Prefer familiar symbols. Pair ambiguous icons with labels.
- Mark decorative icons as hidden from assistive technology; label functional icons.
- Do not use emoji as product-interface icons unless the product language explicitly calls for them.

### Feedback and states

- Show immediate feedback near the action that caused it.
- Use skeletons when the structure is known, spinners for short indeterminate actions, and progress indicators for measurable longer work.
- Use toasts for non-blocking confirmation, not critical information or errors that require action.
- Design empty states to explain the situation and offer one relevant next step.
- Make disabled states understandable; when possible, explain prerequisites rather than leaving an unexplained disabled control.

## Accessibility and robustness

- Use semantic HTML before ARIA.
- Ensure complete keyboard operation, visible focus, sensible focus order, and no keyboard traps.
- Associate labels, descriptions, errors, headings, landmarks, and table headers correctly.
- Respect reduced-motion preferences and avoid motion that blocks task completion.
- Test zoom, text expansion, long labels, localization, empty values, large datasets, and narrow screens.
- Do not remove browser affordances or focus outlines without providing an equal or better replacement.

## Motion

- Use motion to explain change, hierarchy, or continuity.
- Keep transitions short and subtle for routine interactions.
- Animate opacity and transforms when possible; avoid expensive layout animation.
- Never delay access to content for an entrance animation.

## Quality check

Before finishing, review the interface at representative mobile, tablet, and desktop widths and verify:

- the primary task and action are immediately clear;
- spacing, alignment, radii, control heights, and icon treatment are consistent;
- light and dark themes remain legible;
- keyboard and focus behavior work;
- loading, empty, error, success, disabled, and overflow states are handled;
- content survives long text and real data;
- the result looks native to the existing product rather than like an isolated template.

