import type { MetricInfo } from "./format";
import {
  UNKNOWN,
  formatMetric,
  formatInterval,
  formatMoney,
  formatNumber,
  formatRate,
} from "./format";
import { metricLabel } from "./labels";
import type { TradeoffItem } from "../api/tradeoffQueries";
import { stackText } from "../components/Stack";

export type { ChartColors } from "./tokens";
export { CHART_COLORS } from "./tokens";
import { chartColors, type ChartColors } from "./tokens";

/**
 * Separate items into plotted (both x and y non-null) and not plotted.
 * This is a display filter on null, not a statistic.
 */
export function partitionPlottedItems(items: TradeoffItem[]): {
  plotted: TradeoffItem[];
  notPlotted: TradeoffItem[];
} {
  const plotted: TradeoffItem[] = [];
  const notPlotted: TradeoffItem[] = [];

  for (const item of items) {
    if (
      item.x?.value !== null &&
      item.x?.value !== undefined &&
      item.y?.value !== null &&
      item.y?.value !== undefined
    ) {
      plotted.push(item);
    } else {
      notPlotted.push(item);
    }
  }

  return { plotted, notPlotted };
}

/**
 * Distinct symbols for points.
 * Incumbent and recommended are marked with distinct shapes from other points and each other.
 * No point is called "best".
 */
export function getPointSymbol(item: TradeoffItem): "triangle" | "diamond" | "circle" | "pin" {
  if (item.is_recommended && item.is_incumbent) return "pin";
  if (item.is_recommended) return "triangle";
  if (item.is_incumbent) return "diamond";
  return "circle";
}

/** Marker fill from the token palette: recommended, incumbent, then every other point. */
export function getPointColor(item: TradeoffItem, colors: ChartColors): string {
  if (item.is_recommended) return colors.recommended;
  if (item.is_incumbent) return colors.incumbent;
  return colors.other;
}

/** The four toggleable legend series, by drawing role. */
export type TradeoffSeriesId = "other" | "pareto" | "incumbent" | "recommended";

export type TradeoffVisibility = Record<TradeoffSeriesId, boolean>;

export const ALL_TRADEOFF_SERIES_VISIBLE: TradeoffVisibility = {
  other: true,
  pareto: true,
  incumbent: true,
  recommended: true,
};

/** The display unit: a rate is shown in percent, matching its ticks and summary. */
export function metricUnit(info?: MetricInfo | null): string | undefined {
  if (!info?.unit) return undefined;
  if (info.kind === "rate" || info.unit === "fraction") return "%";
  return info.unit;
}

/** The axis title carries the display label and the unit once. */
export function axisTitle(name: string, info?: MetricInfo | null): string {
  const label = metricLabel(name);
  const unit = metricUnit(info);
  return unit ? `${label} (${unit})` : label;
}

/** Compact axis ticks: no repeated unit suffix (the axis title carries it). */
export function axisTickFormatter(
  info?: MetricInfo | null
): (value: number) => string {
  return (value) => {
    if (!info) return formatNumber(value);
    if (info.kind === "rate") return formatRate(value);
    if (info.kind === "money") return formatMoney(value);
    return formatNumber(value);
  };
}

/**
 * Builds tooltip DOM node for Tradeoffs.
 * Uses document.createElement and document.createTextNode exclusively.
 * Text is never parsed as markup.
 */
export function createTradeoffTooltipNode(
  item: TradeoffItem,
  xMetricInfo?: MetricInfo | null,
  yMetricInfo?: MetricInfo | null,
  factors?: Record<string, string[]> | null
): HTMLElement {
  const container = document.createElement("div");
  container.className = "tradeoff-tooltip p-2 text-xs text-text-primary max-w-xs space-y-1";

  // 1. Stack as text
  const stackDiv = document.createElement("div");
  stackDiv.className = "font-medium border-b pb-1 mb-1 border-border-hairline";
  const stack = stackText(item.options, factors ? Object.keys(factors) : Object.keys(item.options ?? {}));
  stackDiv.appendChild(document.createTextNode(stack));
  container.appendChild(stackDiv);

  // 2. x value with interval in metric's format + scope label
  const xDiv = document.createElement("div");
  const xLabel = xMetricInfo?.name ? `${metricLabel(xMetricInfo.name)}: ` : "x: ";
  const xFmt = (v: number | null | undefined) => formatMetric(v, xMetricInfo);
  const xText = formatInterval(item.x?.value, item.x?.interval, xFmt);
  const xScope = item.x?.scope_label ? ` (${item.x.scope_label})` : "";
  xDiv.appendChild(document.createTextNode(`${xLabel}${xText}${xScope}`));
  container.appendChild(xDiv);

  // 3. y value with interval in metric's format + scope label
  const yDiv = document.createElement("div");
  const yLabel = yMetricInfo?.name ? `${metricLabel(yMetricInfo.name)}: ` : "y: ";
  const yFmt = (v: number | null | undefined) => formatMetric(v, yMetricInfo);
  const yText = formatInterval(item.y?.value, item.y?.interval, yFmt);
  const yScope = item.y?.scope_label ? ` (${item.y.scope_label})` : "";
  yDiv.appendChild(document.createTextNode(`${yLabel}${yText}${yScope}`));
  container.appendChild(yDiv);

  // 4. "incumbent" / "recommended" / "on the Pareto front" as words
  const tags: string[] = [];
  if (item.is_incumbent) tags.push("incumbent");
  if (item.is_recommended) tags.push("recommended");
  if (item.pareto) tags.push("on the Pareto front");

  if (tags.length > 0) {
    const tagsDiv = document.createElement("div");
    tagsDiv.className = "text-text-muted pt-1 font-semibold";
    tagsDiv.appendChild(document.createTextNode(tags.join(", ")));
    container.appendChild(tagsDiv);
  }

  return container;
}

export interface TradeoffSummaryPart {
  role: "Recommended and incumbent" | "Recommended" | "Incumbent";
  label: string;
  configId: string;
  hasStack: boolean;
  metrics: string;
}

function resolveTradeoffLabel(
  item: TradeoffItem,
  factors?: string[]
): { label: string; hasStack: boolean } {
  const factorList = factors ?? [];
  let stack =
    factorList.length > 0 ? stackText(item.options, factorList) : UNKNOWN;
  if (stack === UNKNOWN && item.options) {
    stack = stackText(item.options, Object.keys(item.options));
  }
  return stack === UNKNOWN
    ? { label: item.config_id, hasStack: false }
    : { label: stack, hasStack: true };
}

/** Structured summary parts so views can expose raw config IDs in title and sr-only text. */
export function buildTradeoffSummaryParts(
  items: TradeoffItem[],
  xMetricInfo?: MetricInfo | null,
  yMetricInfo?: MetricInfo | null,
  factors?: string[]
): TradeoffSummaryPart[] {
  const xName = xMetricInfo?.name ?? "x";
  const yName = yMetricInfo?.name ?? "y";
  const xFmt = (v: number | null | undefined) => formatMetric(v, xMetricInfo);
  const yFmt = (v: number | null | undefined) => formatMetric(v, yMetricInfo);
  const formatPair = (item: TradeoffItem) =>
    `${metricLabel(xName)} ${xFmt(item.x?.value)}, ${metricLabel(yName)} ${yFmt(
      item.y?.value
    )}.`;

  const recommended = items.find((item) => item.is_recommended);
  const incumbent = items.find((item) => item.is_incumbent);

  const entries: Array<{
    role: TradeoffSummaryPart["role"];
    item: TradeoffItem;
  }> = [];

  if (
    recommended &&
    incumbent &&
    recommended.config_id === incumbent.config_id
  ) {
    entries.push({ role: "Recommended and incumbent", item: recommended });
  } else {
    if (recommended) entries.push({ role: "Recommended", item: recommended });
    if (incumbent) entries.push({ role: "Incumbent", item: incumbent });
  }

  return entries.map(({ role, item }) => {
    const { label, hasStack } = resolveTradeoffLabel(item, factors);
    return {
      role,
      label,
      configId: item.config_id,
      hasStack,
      metrics: formatPair(item),
    };
  });
}

/** Interval segments per category: x error bar then y error bar, broken by null. */
function intervalSegments(items: TradeoffItem[]): Array<[number, number] | null> {
  const data: Array<[number, number] | null> = [];
  for (const item of items) {
    const xv = item.x?.value;
    const yv = item.y?.value;
    if (typeof xv !== "number" || typeof yv !== "number") continue;

    const xInterval = item.x?.interval;
    if (xInterval && xInterval.length >= 2) {
      const [lo, hi] = xInterval;
      if (typeof lo === "number" && typeof hi === "number") {
        data.push([lo, yv], [hi, yv], null);
      }
    }

    const yInterval = item.y?.interval;
    if (yInterval && yInterval.length >= 2) {
      const [lo, hi] = yInterval;
      if (typeof lo === "number" && typeof hi === "number") {
        data.push([xv, lo], [xv, hi], null);
      }
    }
  }
  return data;
}

export interface IntervalOverlayBounds {
  xDomain?: [number, number] | null;
  yDomain?: [number, number] | null;
  xMetricInfo?: MetricInfo | null;
  yMetricInfo?: MetricInfo | null;
}

type TruncationSide = "left" | "right" | "bottom" | "top";

const TRUNCATION_SPECS: Record<
  TruncationSide,
  {
    symbol: string;
    symbolSize: [number, number];
    symbolOffset: [number, number];
    position: "right" | "left" | "top" | "bottom";
  }
> = {
  left: {
    symbol: "path://M8 0 L0 5 L8 10 L5.8 5 Z",
    symbolSize: [8, 10],
    symbolOffset: [4, 0],
    position: "right",
  },
  right: {
    symbol: "path://M0 0 L8 5 L0 10 L2.2 5 Z",
    symbolSize: [8, 10],
    symbolOffset: [-4, 0],
    position: "left",
  },
  bottom: {
    symbol: "path://M0 0 L5 8 L10 0 L5 2.2 Z",
    symbolSize: [10, 8],
    symbolOffset: [0, -4],
    position: "top",
  },
  top: {
    symbol: "path://M0 8 L5 0 L10 8 L5 5.8 Z",
    symbolSize: [10, 8],
    symbolOffset: [0, 4],
    position: "bottom",
  },
};

function clampToDomain(value: number, domain?: [number, number] | null): number {
  if (!domain) return value;
  return Math.min(Math.max(value, domain[0]), domain[1]);
}

function domainFraction(value: number, domain?: [number, number] | null): number {
  if (!domain) return 0.5;
  const span = domain[1] - domain[0];
  return span > 0 ? (value - domain[0]) / span : 0.5;
}

function buildTruncationMarker(
  side: TruncationSide,
  coord: [number, number],
  bound: number,
  metricInfo: MetricInfo | null | undefined,
  xFrac: number,
  yFrac: number,
  palette: ChartColors
) {
  const spec = TRUNCATION_SPECS[side];
  const isHorizontal = side === "left" || side === "right";
  const verticalNudge = isHorizontal ? (yFrac < 0.12 ? -8 : yFrac > 0.88 ? 8 : 0) : 0;
  const horizontalAlign = isHorizontal
    ? undefined
    : xFrac < 0.15
      ? "left"
      : xFrac > 0.85
        ? "right"
        : "center";

  return {
    name: `${side}-truncated`,
    coord,
    value: bound,
    symbol: spec.symbol,
    symbolSize: spec.symbolSize,
    symbolOffset: spec.symbolOffset,
    itemStyle: { color: palette.tooltipText },
    label: {
      show: true,
      formatter: formatMetric(bound, metricInfo),
      position: spec.position,
      distance: 4,
      ...(verticalNudge !== 0 ? { offset: [0, verticalNudge] } : {}),
      ...(horizontalAlign ? { align: horizontalAlign } : {}),
      color: palette.tooltipText,
      backgroundColor: palette.tooltipBg,
      borderColor: palette.line,
      borderWidth: 1,
      borderRadius: 3,
      padding: [2, 5],
      fontSize: 10,
      fontWeight: 600,
      fontFamily: '"Cascadia Mono", "SFMono-Regular", Consolas, monospace',
    },
  };
}

/**
 * The intervals of the one hovered or focused point, merged into the chart as
 * its own series so hovering never replaces the whole option. Intervals that
 * extend past the active axis domain clamp to the edge and emit directional
 * truncation markers carrying the true API bound.
 */
export function buildIntervalOverlay(
  item?: TradeoffItem | null,
  colors?: ChartColors,
  bounds?: IntervalOverlayBounds
) {
  const palette = colors ?? chartColors("light");
  const data: Array<[number, number] | null> = [];
  const markers: Array<ReturnType<typeof buildTruncationMarker>> = [];

  const xv = item?.x?.value;
  const yv = item?.y?.value;
  if (typeof xv === "number" && typeof yv === "number") {
    const clampX = clampToDomain(xv, bounds?.xDomain);
    const clampY = clampToDomain(yv, bounds?.yDomain);
    const xFrac = domainFraction(clampX, bounds?.xDomain);
    const yFrac = domainFraction(clampY, bounds?.yDomain);

    const axes = [
      {
        interval: item?.x?.interval,
        domain: bounds?.xDomain,
        metricInfo: bounds?.xMetricInfo,
        lowSide: "left" as const,
        highSide: "right" as const,
        makePoint: (pos: number): [number, number] => [pos, clampY],
      },
      {
        interval: item?.y?.interval,
        domain: bounds?.yDomain,
        metricInfo: bounds?.yMetricInfo,
        lowSide: "bottom" as const,
        highSide: "top" as const,
        makePoint: (pos: number): [number, number] => [clampX, pos],
      },
    ];

    for (const { interval, domain, metricInfo, lowSide, highSide, makePoint } of axes) {
      if (!interval || interval.length < 2) continue;
      const [lo, hi] = interval;
      if (typeof lo !== "number" || typeof hi !== "number") continue;

      if (domain) {
        const [dMin, dMax] = domain;
        const drawLo = Math.max(lo, dMin);
        const drawHi = Math.min(hi, dMax);
        if (drawLo <= drawHi) {
          data.push(makePoint(drawLo), makePoint(drawHi), null);
        }
        if (lo < dMin) {
          markers.push(
            buildTruncationMarker(lowSide, makePoint(dMin), lo, metricInfo, xFrac, yFrac, palette)
          );
        }
        if (hi > dMax) {
          markers.push(
            buildTruncationMarker(highSide, makePoint(dMax), hi, metricInfo, xFrac, yFrac, palette)
          );
        }
      } else {
        data.push(makePoint(lo), makePoint(hi), null);
      }
    }
  }

  return {
    id: "intervals-highlight",
    name: "Highlighted point intervals",
    type: "line",
    showSymbol: false,
    symbol: "none",
    silent: true,
    tooltip: { show: false },
    lineStyle: { width: 1, color: palette.line, opacity: 0.9 },
    data,
    markPoint: {
      silent: true,
      tooltip: { show: false },
      data: markers,
    },
    z: 8,
  };
}

/**
 * The list of points the keyboard user can highlight: recommended, incumbent
 * and Pareto points, in the API's array order. A point needs both coordinates
 * to be highlightable on the chart.
 */
export function highlightedPoints(items: TradeoffItem[]): TradeoffItem[] {
  return items.filter(
    (item) =>
      item.x?.value !== null &&
      item.x?.value !== undefined &&
      item.y?.value !== null &&
      item.y?.value !== undefined &&
      (item.is_recommended || item.is_incumbent || item.pareto)
  );
}

export interface TradeoffDomainOptions {
  visible?: Partial<TradeoffVisibility>;
  showAllIntervals?: boolean;
  kind?: string | null;
}

/**
 * Axis bounds fitted only to what the chart draws: visible plotted points
 * (including visible Pareto frontier vertices) and, when `showAllIntervals` is
 * enabled, interval endpoints of visible series, with an 8% pad each side.
 */
export function tradeoffAxisDomain(
  items: TradeoffItem[],
  axis: "x" | "y",
  { visible, showAllIntervals = false, kind }: TradeoffDomainOptions = {}
): [number, number] | null {
  const shown = { ...ALL_TRADEOFF_SERIES_VISIBLE, ...visible };
  const { plotted } = partitionPlottedItems(items);
  const values: number[] = [];

  for (const item of plotted) {
    const roleVisible = item.is_recommended
      ? shown.recommended
      : item.is_incumbent
        ? shown.incumbent
        : shown.other;
    if (!roleVisible && !(item.pareto && shown.pareto)) continue;

    const metric = item[axis];
    if (typeof metric?.value === "number" && Number.isFinite(metric.value)) {
      values.push(metric.value);
    }
    if (showAllIntervals && Array.isArray(metric?.interval)) {
      for (const end of metric.interval) {
        if (typeof end === "number" && Number.isFinite(end)) {
          values.push(end);
        }
      }
    }
  }

  if (values.length === 0) return null;
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const span = hi - lo;
  const pad = span > 0 ? span * 0.08 : Math.max(Math.abs(hi) * 0.02, 1e-9);
  let min = lo - pad;
  let max = hi + pad;
  if (lo >= 0) min = Math.max(0, min);
  if (kind === "rate") max = Math.min(1, max);
  // A single value (or a rate pinned at 100%) still needs a non-zero span.
  if (max <= min) {
    min = Math.max(0, lo - pad);
    max = hi + pad;
  }
  return [min, max];
}

export interface BuildTradeoffOptionParams {
  items: TradeoffItem[];
  xMetricInfo?: MetricInfo | null;
  yMetricInfo?: MetricInfo | null;
  factors?: Record<string, string[]> | null;
  colors?: ChartColors;
  visible?: Partial<TradeoffVisibility>;
  /** The "Show all intervals" switch; off omits static intervals so axes fit plotted points. */
  showAllIntervals?: boolean;
}

export function buildTradeoffChartOption({
  items,
  xMetricInfo,
  yMetricInfo,
  factors,
  colors,
  visible,
  showAllIntervals = false,
}: BuildTradeoffOptionParams) {
  // Chart colours come from the token variables through this one helper.
  const palette = colors ?? chartColors("light");
  const shown = { ...ALL_TRADEOFF_SERIES_VISIBLE, ...visible };
  const { plotted } = partitionPlottedItems(items);
  const xDomain = tradeoffAxisDomain(items, "x", {
    visible,
    showAllIntervals,
    kind: xMetricInfo?.kind,
  });
  const yDomain = tradeoffAxisDomain(items, "y", {
    visible,
    showAllIntervals,
    kind: yMetricInfo?.kind,
  });

  const ordinary = plotted.filter((item) => !item.is_recommended && !item.is_incumbent);
  const incumbents = plotted.filter((item) => item.is_incumbent && !item.is_recommended);
  const recommended = plotted.filter((item) => item.is_recommended);
  const paretoOnly = plotted.filter(
    (item) => item.pareto && !item.is_recommended && !item.is_incumbent
  );

  // Drawing the front needs x order: this is geometry only, never a ranking.
  const paretoData = plotted
    .filter((item) => item.pareto)
    .slice()
    .sort((a, b) => (a.x.value as number) - (b.x.value as number))
    .map((item) => ({ value: [item.x.value, item.y.value], item }));

  const marker = (item: TradeoffItem, large: boolean) => ({
    value: [item.x.value, item.y.value],
    symbol: getPointSymbol(item),
    symbolSize: large ? 18 : 6,
    itemStyle: large
      ? {
          color: getPointColor(item, palette),
          borderColor: palette.text,
          borderWidth: 2,
        }
      : {
          color: palette.points.color,
          opacity: palette.points.opacity,
        },
    item,
  });

  const scatter = (id: "other" | "incumbent" | "recommended", name: string, members: TradeoffItem[], large: boolean, z: number) => ({
    name,
    id,
    type: "scatter",
    data: shown[id] ? members.map((item) => marker(item, large)) : [],
    z,
  });

  const intervals = (
    seriesId: string,
    name: string,
    members: TradeoffItem[],
    enabled: boolean,
    z: number
  ) => ({
    name,
    id: seriesId,
    type: "line",
    showSymbol: false,
    symbol: "none",
    silent: true,
    tooltip: { show: false },
    lineStyle: { width: 1, color: palette.line, opacity: 0.35 },
    data: enabled ? intervalSegments(members) : [],
    z,
  });

  return {
    animation: false,
    textStyle: { color: palette.text },
    // The y title sits above the axis: a rotated title plus its margin used to
    // eat half the card on a phone. containLabel keeps the tick labels.
    grid: {
      top: 46,
      right: 16,
      bottom: 50,
      left: 4,
      containLabel: true,
    },
    tooltip: {
      trigger: "item",
      backgroundColor: palette.tooltipBg,
      borderColor: palette.tooltipBorder,
      textStyle: { color: palette.tooltipText },
      formatter: (params: any) => {
        const item = params?.data?.item ?? params?.data;
        if (!item) return document.createElement("div");
        return createTradeoffTooltipNode(item, xMetricInfo, yMetricInfo, factors);
      },
    },
    xAxis: {
      type: "value",
      scale: true,
      ...(xDomain ? { min: xDomain[0], max: xDomain[1] } : {}),
      name: axisTitle(xMetricInfo?.name ?? "x", xMetricInfo),
      nameLocation: "middle",
      nameGap: 30,
      nameTextStyle: { color: palette.text },
      axisLine: { lineStyle: { color: palette.line } },
      splitLine: { lineStyle: { color: palette.grid, opacity: 0.4 } },
      axisLabel: {
        color: palette.text,
        hideOverlap: true,
        formatter: axisTickFormatter(xMetricInfo),
      },
    },
    yAxis: {
      type: "value",
      scale: true,
      ...(yDomain ? { min: yDomain[0], max: yDomain[1] } : {}),
      name: axisTitle(yMetricInfo?.name ?? "y", yMetricInfo),
      nameLocation: "end",
      nameGap: 16,
      nameTextStyle: {
        color: palette.text,
        align: "left",
        verticalAlign: "bottom",
      },
      axisLine: { lineStyle: { color: palette.line } },
      splitLine: { lineStyle: { color: palette.grid, opacity: 0.4 } },
      axisLabel: {
        color: palette.text,
        hideOverlap: true,
        formatter: axisTickFormatter(yMetricInfo),
      },
    },
    series: [
      intervals(
        "intervals-other",
        "Other intervals",
        ordinary,
        shown.other && showAllIntervals,
        2
      ),
      scatter("other", "Other configurations", ordinary, false, 3),
      {
        name: "Pareto front",
        id: "pareto",
        type: "line",
        showSymbol: false,
        symbol: "none",
        // The polyline is decoration; its wide hit area used to swallow the
        // hover of every point that sits on the frontier.
        silent: true,
        lineStyle: {
          type: "dashed",
          width: 2,
          color: palette.recommended,
        },
        data: shown.pareto ? paretoData : [],
        z: 5,
      },
      intervals(
        "intervals-pareto",
        "Pareto intervals",
        paretoOnly,
        shown.pareto && showAllIntervals,
        2
      ),
      intervals(
        "intervals-incumbent",
        "Incumbent intervals",
        incumbents,
        shown.incumbent && showAllIntervals,
        2
      ),
      scatter("incumbent", "Incumbent", incumbents, true, 6),
      intervals(
        "intervals-recommended",
        "Recommended intervals",
        recommended,
        shown.recommended && showAllIntervals,
        2
      ),
      scatter("recommended", "Recommended", recommended, true, 7),
      // The hovered/focused point's intervals; the view merges its data in place.
      buildIntervalOverlay(null, palette),
    ],
  };
}

// --- Factor effects (small multiples) ---------------------------------------

export interface EffectOption {
  name: string;
  value: number;
}

export interface EffectFactor {
  factor: string;
  range: number;
  options: EffectOption[];
}

export type EffectFactors = Record<string, { by_option: Record<string, number>; range: number }>;

/** The API's factor order and option key order, unchanged. */
export function buildEffectFactors(factors: EffectFactors): EffectFactor[] {
  return Object.entries(factors).map(([factor, data]) => ({
    factor,
    range: data.range,
    options: Object.entries(data.by_option).map(([name, value]) => ({ name, value })),
  }));
}

/** One shared value domain for all panels; zero is always inside it. */
export function effectDomain(factors: EffectFactor[]): [number, number] {
  const values = factors.flatMap((factor) => factor.options.map((option) => option.value));
  const lo = Math.min(0, ...values);
  let hi = Math.max(0, ...values);
  if (hi === lo) hi = lo + 1;
  return [lo, hi];
}

/** The dot's percentage position in the shared domain. */
export function effectPercent(value: number, domain: [number, number]): number {
  const [lo, hi] = domain;
  if (hi === lo) return 50;
  return ((value - lo) / (hi - lo)) * 100;
}

/** Evenly spaced ticks over the shared domain. */
export function effectTicks(domain: [number, number], count = 2): number[] {
  const [lo, hi] = domain;
  const step = (hi - lo) / count;
  return Array.from({ length: count + 1 }, (_, index) => lo + step * index);
}
