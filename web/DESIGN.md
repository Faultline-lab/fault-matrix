# Fault-Matrix UI v3 Design System

Source of truth for design tokens, visual rules, UI primitives, and chart specifications across the Fault-Matrix dashboard, conforming to the CEO-approved design specification (`DESIGN-SPEC.md`).

## 1. System Overview

Fault-Matrix is an evaluation dashboard for AI engineering decisions. The interface prioritizes honesty, legibility, and high information density without visual clutter:
- **Zero Hallucinated Numbers**: Only verified API values are rendered. Unmeasured values explicitly display `unknown`.
- **Honest Release State**: Unresolved evidence carries unambiguous `search estimate (optimistic)` qualifiers and amber warning treatments.
- **Local & Offline Fidelity**: Built entirely on installed system font stacks and local ECharts rendering without third-party CDN requests.
- **Full Theme Parity**: Identical semantic tokens and AA contrast guarantees across Light and Dark appearances.

---

## 2. Color Palette & Token Matrix

| Role | Token Variable | Light Hex | Dark Hex | Application |
| --- | --- | --- | --- | --- |
| **Page Canvas** | `--color-canvas` / `--page` | `#FCFDFD` | `#101518` | Content background |
| **Surface** | `--color-surface` / `--surface` | `#FFFFFF` | `#151C1F` | Cards, panels, dialogs, toolbars |
| **Surface Raised** | `--color-surface-raised` / `--soft` | `#F5F7F7` | `#1C2528` | Sidebar, segmented controls, table headers |
| **Surface Overlay** | `--color-surface-overlay` | `#FFFFFF` | `#151C1F` | Floating popovers and chart tooltips |
| **Hover State** | `--hover` | `#EDF2F1` | `#223031` | Interactive table rows and button hovers |
| **Text Primary** | `--color-text-primary` / `--ink` | `#192625` | `#E8EFED` | Main titles, table headers, prominent figures |
| **Text Secondary** | `--color-text-secondary` / `--muted` | `#526461` | `#AFBFBA` | Explanations, axis titles, secondary labels |
| **Text Muted** | `--color-text-muted` / `--faint` | `#5F706D` | `#A1B0AB` | Timestamps, uppercase metadata, axis labels |
| **Hairline Divider** | `--color-border-hairline` / `--line`| `#DCE3E1` | `#303D40` | Structural borders, card boundaries |
| **Plot Grid** | `--grid` | `#E6EBEA` | `#283437` | Subtle dashed chart gridlines |
| **Good / Accent Ink** | `--color-accent` / `--good` | `#007657` | `#76DDBA` | Selected candidate, met checks, active nav |
| **Good Data / Line** | `--color-chart-recommended` / `--good-line` | `#119575` | `#42CA9D` | Leader chart series, correctness meters |
| **Good Soft Tint** | `--color-accent-subtle` / `--good-soft` | `#E2F2EC` | `#17392E` | Met badge background, subtle area fills |
| **Blue Ink** | `--color-status-info-text` / `--blue` | `#4669B4` | `#8DAEF3` | Baseline/incumbent indicators, inputs |
| **Blue Soft Tint** | `--color-status-info-bg` / `--blue-soft` | `#EAF0FB` | `#222E45` | Incumbent series tint and badges |
| **Risk / Amber Ink** | `--color-status-warning-text` / `--risk` | `#986000` | `#F1C16C` | Undecided decisions, unknown checks |
| **Risk Data Line** | `--risk-line` | `#CF902E` | `#D6A34E` | Safety limit lines, warning markers |
| **Risk Soft Tint** | `--color-status-warning-bg` / `--risk-soft` | `#FCF3DE` | `#2C281E` | Decision banner fill, warning pill bg |
| **Risk Border** | `--risk-border` | `#E8D6AB` | `#544731` | Decision banner border |
| **Loss / Rose Ink** | `--color-status-failed-text` / `--loss` | `#B43E62` | `#F396B0` | Fails status, error costs, exclusions |
| **Loss Soft Tint** | `--color-status-failed-bg` / `--loss-soft` | `#FAEAF0` | `#3E2530` | Failed check badge background |
| **Focus Ring** | `--color-focus-ring` / `--focus` | `#3378B9` | `#8FBBFF` | 2 px keyboard focus indicator |

All color combinations exceed WCAG 2.2 Level AA requirements:
- Body & secondary text: $\ge 4.5:1$ against surface & canvas.
- UI components, borders, and graphical marks: $\ge 3.0:1$ against backgrounds.

---

## 3. Typography & Scale

System typography relies exclusively on clean local platform fonts without layout shifts or external requests:
- **Body & Headings**: `"Inter", "Segoe UI", Arial, sans-serif`
- **Monospace & Numerals**: `"Cascadia Mono", "SFMono-Regular", Consolas, monospace`
- **Tabular Figures**: Every numeric quantity uses `font-variant-numeric: tabular-nums` to maintain aligned columns and readable charts.

### Type Scale Hierarchy
- `--h1` (`38px`, line height `1.12`, tracking `-1.75px`): Page view headings.
- `--stat` (`27px`, line height `1.32`, tracking `-1.25px`): Primary KPI figures.
- `--h2` (`20px`, line height `1.25`, tracking `-0.75px`): Section titles.
- `--md` (`14px`, line height `1.50`): Prominent controls, table headers.
- `--body` (`13px`, line height `1.45`): Default body text.
- `--sm` (`12px`, line height `1.40`): Secondary descriptions, compact inputs.
- `--xs` / `--2xs` (`11px` / `10px`, uppercase, tracking `+0.085em`): Eyebrows, kicker lines, badges.

---

## 4. Spacing, Corner Radii & Elevation

### Spacing Scale
- `--s1` = `4px`
- `--s2` = `8px`
- `--s3` = `12px`
- `--s4` = `16px`
- `--s5` = `20px`
- `--s6` = `24px`
- `--s7` = `32px`
- `--s8` = `40px`

### Radii Hierarchy
- Compact controls & tags: `4px` (`--r1`)
- Buttons & search inputs: `7px` (`--r2`)
- Analytical cards & panels: `10px` (`--r3`)
- Status pills: Full pill `100px` (`--pill`)

### Shadows
- Cards & standard buttons: `var(--shadow)` (`0 1px 2px rgba(16, 44, 30, 0.05)`)
- Dialogs & popovers: `var(--popup)` (`0 16px 48px rgba(21, 57, 42, 0.14)`)

---

## 5. Application Shell

The shell provides a cohesive operational cockpit:
1. **Full-Height Sticky Sidebar**:
   - Adaptive rail width: `177px` at 1024px (`lg`), expanding to `208px` (`--rail-w`) at $\ge 1280px$ (`xl`), sticky across viewport height (`h-screen`). Icon rail below 1024px (`md`).
   - Three-stroke brand mark (`#173d32` with `#b7f3ca` icon) alongside "Fault-Matrix".
   - Fast search trigger button with `⌘ K` keyboard shortcut hint opening the `CommandSearchDialog`.
   - Grouped navigation (`Decision & Assurance`, `Analysis & Exploration`, `Reliability & Trace`) with active state highlighted in solid green (`--good`) with white text. Section headers feature accessible collapsible buttons remembered in `localStorage` (`fm-nav-collapsed`).
   - Sidebar footer displaying the loaded evaluation name, status indicator, and engine version.
2. **Top Navigation Bar**:
   - Standard height of `54px`, hairline bottom border, sticky header.
   - Interactive breadcrumb hierarchy (`Evaluations / <Dataset>`).
   - Run context summary with visible `#top-searcher` and runs started/race counts, plus formatted UTC timestamp.
   - Segmented Light / Dark appearance switcher syncing with `document.documentElement.dataset.theme` and `localStorage`, restoring before first paint.
3. **Accessibility & Workspace Search**:
   - First tab stop is the `#content` skip-to-content link.
   - `CommandSearchDialog` (`⌘K` / `Ctrl+K`) built with Radix Dialog, indexing pages and configuration setup options from the leaderboard, managing focus restoration and keyboard navigation.
   - Responsive icon rail at tablet resolutions and accessible mobile slide-over dialog on small viewports.

---

## 6. Shared UI Primitives (`web/src/components/ui/`)

- **`KpiStrip` & `KpiTile`**:
  Divided operational metrics bar. Each tile features an uppercase label, large numeric stat figure, mini visual/meter slot, and contextual description.
- **`SectionHeader`**:
  Standardized section heading featuring an analytical eyebrow, `h2` title, count badge, and right-aligned actions.
- **`StatusPill`**:
  Uppercase state capsule with a leading solid dot indicator. Categorized as `met` (green), `unknown` / `warning` (amber), or `fails` (rose), mapping accurately from API outcomes (`RECOMMEND`, `UNDECIDED`, `NONE`, `PROVISIONAL`, `SHIP`, `REVIEW`, `BLOCK`).
- **`ScoreBar`**:
  Inline 10-segment correctness meter with proportional filling, filled with `--good-line` and empty segments with hairline border. Exposes full ARIA meter semantics.
- **`DecisionBanner`**:
  Top-level release recommendation banner pairing an icon badge, uppercase outcome pill, bold release action heading, and explanatory context across all real API outcomes and confirmation verdicts.
- **`SegmentedControl`**:
  Tightly spaced mutually exclusive view selector with active card elevation and `aria-pressed` states.
- **`Button` & `Card` & `Panel`**:
  Styled with exact spec radii (`7px` buttons, `10px` panels), subtle hairline borders, and hover states.

---

## 7. Apache ECharts 6 Integration (`web/src/components/chart/`)

- **Dual-Theme Engine**:
  `fm-light` and `fm-dark` registered directly from token variables. Palette automatically adjusts colors for lines, bars, scatter points, and typography, reinitializing on theme toggle.
- **Crosshair Tooltip (`standardTooltip`)**:
  Interactive crosshair pointer with dashed lines, surface background, subtle border, and safe DOM text node construction (`formatTooltipHtml`) protecting against XSS and restricting colors to the trusted token palette.
- **Axis Helpers (`valueAxis`, `categoryAxis`)**:
  Dashed split lines (`--grid`), hidden axis ticks, clean hide-overlap labels, and subtle hairline category lines.
- **End-Badge Helper (`endBadge`)**:
  Provides series `endLabel` pill badges with token background, rounded corners, anti-collision layout, and guaranteed WCAG AA $\ge 4.5:1$ text contrast (`#0d6b53` on light `#e2f2ec`, `#42ca9d` on dark `#17392e`).
- **Accessibility & Motion**:
  Chart animation duration respects `prefers-reduced-motion: reduce`. Canvas/SVG charts carry accessible `role="img"` and descriptive labels.
