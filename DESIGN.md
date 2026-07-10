# peakzig DESIGN.md

This file is the reusable design contract for AI agents and humans working on
the peakzig Web UI. Read it before changing `web/`.

## 1. Product Intent

peakzig is a local investment research cockpit focused on A-share screening
and ask-stock analysis.

The interface should feel like a calm trading desk: information-dense,
decisive, local-first, and repeatable. It is an operating tool, not a marketing
site. Prioritize scan speed, hierarchy, table ergonomics, and low-friction
decision workflows.

## 2. Visual Language

- Use a white or near-white dashboard shell in light mode, with a pale gray
  working canvas and crisp white panels.
- Use dark surfaces only in dark mode or chart/terminal-specific fragments.
- Keep the brand signal subtle: `peakzig` as a precise research cockpit, not a
  loud fintech landing page.
- Prefer flat, restrained panels with soft shadows and transparent borders.
- Use accent color to guide action and state, not to decorate every surface.
- Financial pages may be dense, but density must be organized by clear bands,
  table headers, sticky context, and consistent row rhythm.

## 3. Color System

Source of truth lives in `web/src/index.css`.

Core tokens:

- Primary accent: `--theme-primary: 333 74% 54%` (default `#e03481`).
- Background: `--background: 216 33% 97%`.
- Foreground: `--foreground: 228 35% 12%`.
- Card: `--card: 0 0% 100%`.
- Border: `--border: 217 28% 84%`.
- Positive/negative market colors:
  - price up: `--home-price-up`
  - price down: `--home-price-down`
  - keep current China-market semantics where the app already uses red/green
    rise/fall conventions.

Guidelines:

- Use `hsl(var(--primary))` and existing semantic tokens instead of hard-coded
  color literals.
- Keep dominant palettes multi-note: neutral shell + primary accent + status
  colors. Avoid making a whole screen read as one purple, blue, beige, or brown
  theme.
- Use warning/danger colors only for risk, failure, drawdown, stop-loss, and
  destructive actions.

## 4. Typography

- Font stack: Inter, SF Pro Display, Segoe UI, system UI.
- Use tight but readable dashboard typography.
- Reserve large display type for page headers only; compact panels should use
  smaller headings.
- Do not scale font size with viewport width.
- Avoid negative letter spacing.
- Use monospaced text only for stock codes, prices, technical values, route
  names, IDs, and logs.

## 5. Layout

Global shell:

- Desktop: top bar plus left navigation, content starts below the top bar and
  beside the sidebar.
- Mobile/tablet: preserve first-screen task access; avoid burying primary
  controls below decorative content.
- Pages use full-width dashboard bands or constrained work areas. Do not place
  page sections inside decorative nested cards.

Panels:

- Use the migrated `plutus-panel` CSS contract for framed working surfaces;
  class names remain unchanged to guarantee visual parity during extraction.
- Panel radius should stay restrained and consistent with existing tokens.
- Avoid cards inside cards. Use dividers, subheaders, table sections, or
  unframed groups when hierarchy is needed inside a panel.
- Keep controls aligned to a grid. Long labels should wrap without resizing
  buttons or shifting adjacent controls.

Tables and lists:

- Tables are first-class surfaces for screening and history.
- Keep stable row height, sticky scanable columns where useful, and visible
  hover/focus states.
- Entire result rows may be clickable when the primary action is obvious.
- Do not duplicate the same detail content both inline and in a modal unless the
  workflow needs side-by-side comparison.

## 6. Components

Buttons:

- Use icon buttons for compact actions when a familiar icon exists.
- Use text buttons for clear commands like start screening, save, notify,
  review, or run backtest.
- Buttons must have stable dimensions; loading labels must not resize layout.

Inputs:

- Use selects for fixed option sets, checkboxes/toggles for binary choices,
  steppers or numeric inputs for counts and thresholds, and sliders only when
  approximate values are acceptable.
- Inputs should use existing `plutus-control-*` classes or shared common
  components where available.

Stock detail:

- Stock detail opens as an in-page centered dialog/window, not a browser tab.
- Default width should feel focused, roughly half the viewport on desktop, with
  responsive expansion on small screens.
- Lead with identity, price, score, action, position, stop-loss/take-profit, and
  research conclusion; supporting evidence follows in sections.

Charts and gauges:

- Use charts to compare, not decorate.
- Always provide labels, units, and fallback empty states.
- Do not let chart legends or labels overlap adjacent controls.

## 7. Motion and Interaction

- Motion should be quiet and functional: fade, small translate, soft hover.
- Avoid decorative orbs, bokeh backgrounds, bouncing UI, or theatrical motion.
- Loading states should explain what is running in one concise line.
- Preserve keyboard and screen-reader affordances for menus, dialogs, and
  clickable rows.

## 8. Voice and Copy

- Tone: professional, direct, research-oriented.
- Prefer concrete trading/research language over promotional copy.
- Avoid visible text explaining obvious UI mechanics.
- Distinguish facts, model judgment, missing data, and action suggestions.
- For risk controls, use explicit labels: stop-loss, take-profit, position,
  drawdown, confidence, data freshness.

## 9. Anti-Patterns

Do not introduce:

- Marketing-style landing pages for core tools.
- Oversized hero sections on operational pages.
- Decorative gradient blobs, orbs, or purely atmospheric art.
- One-off UI palettes detached from CSS tokens.
- Page sections styled as floating nested cards.
- Text that overflows buttons, badges, table cells, or modal headers.
- Duplicated stock detail blocks competing with the primary dialog.
- Silent color semantics changes for A-share red/green rise/fall conventions.

## 10. AI Agent Workflow

When using Codex, Open Design, or another design-capable agent:

1. Read this `DESIGN.md`.
2. Inspect the existing page and shared components before editing.
3. Reuse `plutus-panel`, shell, theme tokens, and shared controls.
4. Build the real workflow first, not a showcase page.
5. Verify desktop and mobile screenshots for alignment, overflow, and clickable
   states.
6. Record meaningful user-visible UI changes in `docs/CHANGELOG.md`.
