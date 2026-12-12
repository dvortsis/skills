---
name: designing-tremor-charts
description: Designs and implements clear, modern, accessible analytics and data visualizations with Tremor, React, Tailwind CSS, and daisyUI. Use for KPI cards, dashboards, trend charts, comparisons, distributions, chart interactions, legends, tooltips, responsive behavior, and chart-specific visual polish.
compatibility: Intended for React projects using Tremor and Tailwind CSS, optionally with daisyUI; verify installed package APIs and versions before editing.
---

# Designing Tremor Charts

Build charts that answer a specific question quickly, remain trustworthy under real data, and fit naturally into the surrounding application. The user's analytical requirements, data semantics, and existing design system take precedence over these defaults.

## Begin with the question

Before choosing a chart:

1. Inspect the Tremor package and version, Tailwind and daisyUI setup, existing chart patterns, and the shape of the real data.
2. State the question the visualization must answer: trend, comparison, composition, distribution, relationship, progress, or current status.
3. Identify units, time zone, sampling interval, missing-value meaning, aggregation, and comparison baseline.
4. Determine the important states: loading, empty, partial, stale, error, and unusually large datasets.

Do not choose a chart because it looks impressive. Choose the simplest form that makes the intended comparison accurate.

## Choose the chart form

- Use a line chart for change over an ordered continuous axis and comparison of a small number of series.
- Use an area chart when the magnitude or cumulative visual weight matters; avoid overlapping opaque areas.
- Use a bar chart for categorical comparison. Start quantitative bars at zero unless a clearly explained analytical reason requires otherwise.
- Use a stacked bar or area chart for part-to-whole change only when users can still compare the important segments.
- Use a donut chart only for a small number of parts of one whole. Prefer a bar chart when exact comparison matters.
- Use a scatter plot for relationships and outliers when supported by the installed library; do not imply causation.
- Use KPI cards for a small set of decision-relevant headline values, paired with context such as period, delta, target, or sparkline.
- Use a table when precise lookup matters more than visual pattern recognition.

Avoid 3D effects, gauges without a meaningful threshold, dense multi-axis charts, and decorative visualizations that distort comparison.

## Composition and hierarchy

- Lead with a concise title that names the measure. Add a short subtitle for scope, period, filters, or interpretation.
- Put the primary value or conclusion before supporting detail.
- Keep filters near the charts they affect and make their scope obvious.
- Align chart cards, headers, plot areas, and metric baselines across a dashboard.
- Give important charts more space than secondary summaries. Do not force every panel into the same size.
- Use a consistent internal structure: heading, optional summary or controls, plot, then source or footnote when needed.
- Prefer a calm dashboard canvas with generous section spacing and restrained card chrome.

## Containers with daisyUI

Use daisyUI semantic surfaces so charts work across themes. A typical container may be:

```tsx
<section className="card rounded-2xl border border-base-300 bg-base-100 shadow-sm">
  <div className="card-body gap-5 p-5 sm:p-6">
    {/* heading, controls, and chart */}
  </div>
</section>
```

Adapt this to the project's established card pattern. Do not stack heavy borders and shadows, and do not wrap every small metric in a separate card when a grouped summary is clearer.

## Color

- Use one primary accent for the focal series and restrained comparison colors for secondary series.
- Use a stable, ordered palette across the dashboard; the same concept should not change color between charts.
- Use semantic success, warning, and error colors only when the data actually has that meaning.
- Never rely on color alone. Add direct labels, shapes, line styles, or concise legends where needed.
- Avoid rainbow palettes. For sequential magnitude, use a single-hue or perceptually ordered scale; for diverging values, use a balanced scale around a meaningful midpoint.
- Ensure series, grid lines, labels, tooltips, and hover states remain legible in every supported daisyUI theme.
- Centralize required series colors as design tokens rather than scattering hard-coded classes.

Tremor color props may require palette names rather than CSS variables. Verify the installed API. When direct semantic tokens cannot be passed, map a small documented chart palette to the application's theme and test contrast in light and dark modes.

## Axes, grids, and labels

- Always make units clear through axis labels, tick formatting, subtitles, or tooltips.
- Format values for the audience: localized dates and numbers, sensible decimal precision, compact notation only when it remains unambiguous.
- Use consistent domains for side-by-side charts intended for comparison.
- Reduce tick density before rotating or shrinking labels into illegibility.
- Keep grid lines subtle and sparse. Remove them when they do not help estimation.
- Avoid dual axes unless the relationship is essential and clearly labeled; prefer separate aligned charts.
- Distinguish zero, targets, thresholds, and reference periods visually when they matter.
- Never silently interpolate missing observations as real values. Represent gaps or explain the treatment.

## Legends, tooltips, and annotations

- Prefer direct labels when the number of series and available space allow them.
- Keep legend order consistent with visual order and tooltip order.
- Use plain-language series names, not database keys.
- Tooltips should include the full date or category, value with unit, and comparison context when useful.
- Do not hide information exclusively behind hover; touch and keyboard users need access too.
- Annotate meaningful events, targets, or regime changes sparingly. Do not annotate every point.
- If a chart needs a paragraph of legend explanation, simplify the chart.

## Interaction

- Add interaction only when it supports a real task: filtering, isolating a series, inspecting a value, changing range, or drilling down.
- Preserve filter state when users move between related views when appropriate.
- Make selected, hovered, and keyboard-focused states distinct.
- Keep controls outside the plot when placing them inside would obscure data.
- Debounce expensive updates and avoid reanimating the entire dashboard after every small filter change.
- Provide a clear way to reset filters and communicate when filters produce no results.

## Responsiveness

- Give charts an explicit responsive height; avoid aspect ratios that become too short on phones or too tall on wide screens.
- On narrow screens, simplify ticks, move or collapse legends, stack summary content, and allow intentional horizontal scrolling for dense categorical charts.
- Do not shrink text below a readable size to preserve a desktop composition.
- Reconsider the chart form on mobile when necessary; a ranked list or compact table may communicate better.
- Test long series names, large values, localization, and several simultaneous series.

## KPI cards

- Show the metric name, current value, period or scope, and only the most relevant comparison.
- Clearly distinguish absolute change from percentage change and percentage-point change.
- Pair positive or negative color with direction and text; “up” is not inherently good.
- Use sparklines as context, not decoration, and keep their scale honest.
- Avoid false precision. Match decimals to the certainty and use of the metric.
- Keep card density high enough for scanning while preserving whitespace and alignment.

## Data integrity

- Sort categorical values intentionally and chronologies correctly.
- Use zero baselines for bars and areas when magnitude comparison depends on length or filled area.
- If a line-axis baseline is truncated, ensure the scale and context do not exaggerate routine variation.
- Label forecasts, estimates, incomplete periods, and provisional data explicitly.
- Do not compare periods of unequal duration without normalization or explanation.
- Make aggregation clear when a total, average, median, rate, or distinct count could be confused.
- Confirm that tooltips and labels use the same transformed values shown by the geometry.

## Accessibility

- Give the chart region an accessible name and a concise text summary of the key takeaway.
- Provide an accessible data table or equivalent structured representation when users need exact values.
- Ensure controls, legends, and interactive points are keyboard operable when the component supports interaction.
- Use sufficient contrast and non-color encodings for series and states.
- Respect reduced-motion preferences and avoid continuous or distracting animation.
- Do not put essential meaning in a canvas or SVG without an accessible alternative.

## Performance and implementation

- Verify Tremor component names and prop contracts against the installed version; APIs vary across Tremor releases.
- Transform data once with memoization when computation is meaningful. Keep display formatting separate from stored numeric values.
- Avoid rendering thousands of marks when aggregation, sampling, or virtualization better matches the analytical task.
- Keep stable keys and deterministic series ordering.
- Use real representative data during development, including zeros, nulls, negatives, spikes, long labels, and empty ranges.
- Preserve application themeability and reuse surrounding Tailwind/daisyUI layout primitives.

## States

- Loading: reserve the final chart dimensions and use a skeleton matching the layout.
- Empty: explain whether there is no data, no matching data, or no access, and offer a relevant next step.
- Error: keep the title and context visible, state what failed, and provide a retry when useful.
- Partial or stale: show the last updated time and clearly label incomplete coverage.
- No comparison: use neutral copy instead of displaying a misleading zero-percent change.

## Quality check

Before finishing, verify:

- the chart answers one clear question and uses the right visual form;
- title, period, units, aggregation, source, and comparison basis are understandable;
- colors and series meanings stay consistent across the dashboard;
- axes, baselines, sorting, missing values, and deltas are honest;
- light and dark themes, keyboard use, reduced motion, and narrow screens work;
- loading, empty, partial, stale, error, and no-results states are designed;
- tooltips, labels, and any accessible table match the plotted data;
- the result fits the application's UI system and does not look like a disconnected chart demo.

