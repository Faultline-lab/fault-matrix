import React from "react";
import type { MetricInfo } from "../../../lib/format";
import { formatMetric } from "../../../lib/format";
import { metricLabel } from "../../../lib/labels";
import type { ChartColors } from "../../../lib/tokens";
import type { ColorScheme } from "../../../lib/colorScheme";
import {
  axisTickFormatter,
  type EffectFactor,
} from "../../../lib/tradeoff";
import { EChart } from "../../chart/EChart";
import { formatTooltip, standardTooltip, valueAxis } from "../../chart/echarts";

export type EffectSeriesId = "mean" | "range";
export type EffectVisibility = Record<EffectSeriesId, boolean>;

export const ALL_EFFECT_SERIES_VISIBLE: EffectVisibility = {
  mean: true,
  range: true,
};

export const EFFECT_LEGEND_ITEMS: Array<{
  id: EffectSeriesId;
  label: string;
}> = [
  { id: "mean", label: "Option mean (API value)" },
  { id: "range", label: "Range across options (API)" },
];

/**
 * The axis upper bound rounded up to a clean tick step, so ECharts never draws
 * the exact unrounded API max beside its own rounded tick (the audit's
 * $60,000 / $71,966.98 collision).
 */
export function niceEffectMax(hi: number, splits = 4): number {
  if (!(hi > 0)) return hi;
  const raw = hi / splits;
  const magnitude = Math.pow(10, Math.floor(Math.log10(raw)));
  const step =
    [1, 2, 2.5, 5, 10]
      .map((multiple) => multiple * magnitude)
      .find((candidate) => candidate >= raw) ?? 10 * magnitude;
  return Math.ceil(hi / step) * step;
}

/** Compact axis ticks for money; the axis unit and tooltip keep the full value. */
function effectAxisTick(metricInfo?: MetricInfo | null) {
  const full = axisTickFormatter(metricInfo);
  if (metricInfo?.kind !== "money") return full;
  return (value: number) => {
    if (Math.abs(value) < 1000) return full(value);
    const thousands = value / 1000;
    return `$${Number.isInteger(thousands) ? thousands : thousands.toFixed(1)}k`;
  };
}

export interface EffectOptionParams {
  factor: EffectFactor;
  /** The shared value domain of every panel; zero is always inside it. */
  domain: [number, number];
  metricInfo?: MetricInfo | null;
  scheme: ColorScheme;
  colors: ChartColors;
  visible?: Partial<EffectVisibility>;
}

/**
 * One factor on the shared value axis: a row per option in API order, the dot
 * on the API's option mean, and the API's range drawn above the rows. Values sit
 * inside the grid's right gutter, so no label can land on an axis tick.
 */
export function buildEffectChartOption({
  factor,
  domain,
  metricInfo,
  scheme,
  colors,
  visible,
}: EffectOptionParams) {
  const shown = { ...ALL_EFFECT_SERIES_VISIBLE, ...visible };
  const tick = axisTickFormatter(metricInfo);
  const values = factor.options.map((option) => option.value);
  const lo = values.length > 0 ? Math.min(...values) : domain[0];
  const hi = values.length > 0 ? Math.max(...values) : domain[1];
  const rangeText = formatMetric(factor.range, metricInfo);
  const axis = valueAxis(scheme, tick, {
    min: domain[0],
    max: niceEffectMax(domain[1]),
    splitNumber: 4,
  });

  return {
    animation: false,
    textStyle: { color: colors.text },
    // The right gutter holds the value labels; the top row holds the range.
    grid: { top: 14, right: 78, bottom: 24, left: 4, containLabel: true },
    tooltip: standardTooltip(scheme, {
      trigger: "axis",
      formatter: (params: any) => {
        const points = Array.isArray(params) ? params : [params];
        const rows = points
          .filter((point: any) => point.seriesId === "mean")
          .map((point: any) => ({
            name: point.data?.item?.option ?? "",
            value: tick(point.value?.[0]),
            color: colors.recommended,
          }));
        if (rows.length === 0) {
          rows.push({
            name: "Range across options",
            value: rangeText,
            color: colors.line,
          });
        }
        return formatTooltip(factor.factor, rows);
      },
    }),
    xAxis: {
      ...axis,
      axisLabel: {
        ...(axis.axisLabel as Record<string, unknown>),
        formatter: effectAxisTick(metricInfo),
        hideOverlap: true,
      },
    },
    yAxis: {
      type: "category",
      // Row 0 is the range row; its name is printed beside the span below.
      data: ["", ...factor.options.map((option) => option.name)],
      inverse: true,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: {
        color: colors.text,
        fontSize: 10,
        width: 96,
        overflow: "truncate",
      },
      splitLine: { show: false },
    },
    series: [
      {
        id: "range",
        name: "Range across options (API)",
        type: "line",
        silent: true,
        data: !shown.range
          ? []
          : lo === hi
            ? [[lo, 0]]
            : [
                [lo, 0],
                [hi, 0],
              ],
        symbol: "rect",
        symbolSize: [2, 10],
        lineStyle: { width: 2, color: colors.line, opacity: 0.55 },
        itemStyle: { color: colors.line, opacity: 0.55 },
        // The span starts on the axis edge; clipping would cut its end tick.
        clip: false,
        z: 3,
      },
      {
        id: "mean",
        name: "Option mean (API value)",
        type: "scatter",
        // A dot on the domain's last pixel keeps its symbol and its value label.
        clip: false,
        data: shown.mean
          ? factor.options.map((option, index) => ({
              value: [option.value, index + 1],
              item: { option: option.name, value: option.value },
            }))
          : [],
        symbolSize: 9,
        itemStyle: {
          color: colors.recommended,
          borderColor: colors.tooltipBg,
          borderWidth: 1,
        },
        label: {
          show: true,
          position: "right",
          distance: 6,
          fontSize: 10,
          color: colors.text,
          formatter: (params: any) => tick(params.value?.[0]),
        },
        labelLayout: { moveOverlap: "shiftY" },
        emphasis: { scale: 1.5 },
        z: 5,
      },
    ],
  };
}

function effectSummary(factor: EffectFactor, metricInfo?: MetricInfo | null) {
  const rangeText = formatMetric(factor.range, metricInfo);
  return `${factor.factor}: ${factor.options
    .map((option) => `${option.name} ${formatMetric(option.value, metricInfo)}`)
    .join(", ")}. Range ${rangeText}.`;
}

export interface EffectPanelsProps {
  factors: EffectFactor[];
  domain: [number, number];
  metricInfo?: MetricInfo | null;
  scheme: ColorScheme;
  colors: ChartColors;
  visible: EffectVisibility;
}

/** One compact ECharts panel per factor, two per row on desktop. */
export function EffectPanels({
  factors,
  domain,
  metricInfo,
  scheme,
  colors,
  visible,
}: EffectPanelsProps) {
  // One height for every panel: the same number of rows on the shared axis, so
  // same-row panels line up and no panel is stretched around a short chart.
  const maxRows = factors.reduce(
    (most, factor) => Math.max(most, factor.options.length + 1),
    3
  );
  const panelHeight = Math.max(112, 34 + maxRows * 26);

  return (
    <div className="grid grid-cols-1 gap-4 md:auto-rows-fr md:grid-cols-2">
      {factors.map((factor) => {
        const summary = effectSummary(factor, metricInfo);
        return (
          <div
            key={factor.factor}
            data-effect-factor={factor.factor}
            data-effect-range={factor.range}
            role="group"
            aria-label={`${factor.factor} main effect`}
            className="flex flex-col rounded-[10px] border border-border-hairline bg-surface px-3 pb-2 pt-3 shadow-xs"
          >
            <div className="mb-2 flex items-baseline justify-between gap-2">
              <h2 className="text-sm font-semibold tracking-tight text-text-primary">
                {factor.factor}
              </h2>
              <span className="whitespace-nowrap font-mono text-2xs tabular-nums text-text-muted">
                range {formatMetric(factor.range, metricInfo)}
              </span>
            </div>
            {factor.options.length === 0 ? (
              <p className="py-6 text-xs text-text-muted">
                No measured option for this factor.
              </p>
            ) : (
              <EChart
                option={buildEffectChartOption({
                  factor,
                  domain,
                  metricInfo,
                  scheme,
                  colors,
                  visible,
                })}
                ariaLabel={`${factor.factor} main effect. ${summary}`}
                height={panelHeight}
              />
            )}
            <p className="sr-only">{summary}</p>
          </div>
        );
      })}
    </div>
  );
}

export interface EffectLegendProps {
  visible: EffectVisibility;
  onToggle: (id: EffectSeriesId) => void;
}

/** The page legend: native buttons, so Tab then Enter toggles every panel. */
export function EffectLegend({ visible, onToggle }: EffectLegendProps) {
  return (
    <div
      role="group"
      aria-label="Chart legend"
      className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-text-secondary"
    >
      {EFFECT_LEGEND_ITEMS.map((item) => (
        <button
          key={item.id}
          type="button"
          aria-pressed={visible[item.id]}
          onClick={() => onToggle(item.id)}
          className="inline-flex min-h-9 items-center gap-1.5 rounded-sm px-2 py-1.5 text-xs text-text-secondary transition-colors duration-150 hover:bg-surface-raised hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring md:min-h-7 md:py-0"
        >
          <span
            aria-hidden="true"
            data-series-symbol
            className="font-mono"
            style={{
              color:
                item.id === "mean"
                  ? "var(--color-chart-recommended)"
                  : "var(--color-chart-grid)",
              opacity: visible[item.id] ? 1 : 0.4,
            }}
          >
            {item.id === "mean" ? "●" : "⊢⊣"}
          </span>
          <span
            data-series-label
            className={visible[item.id] ? undefined : "line-through"}
          >
            {item.label}
          </span>
        </button>
      ))}
      <span className="inline-flex min-h-9 items-center px-2 py-1.5 text-text-muted md:min-h-7 md:py-0">
        Shared value axis, includes zero
      </span>
    </div>
  );
}

export function EffectTables({
  factors,
  metricInfo,
}: Omit<EffectPanelsProps, "domain" | "scheme" | "colors" | "visible">) {
  const metricName = metricInfo?.name;
  const valueHeader = metricName ? `Mean ${metricLabel(metricName)}` : "Mean";
  return (
    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
      {factors.map((factor) => (
        <div
          key={factor.factor}
          data-effect-factor={factor.factor}
          data-effect-range={factor.range}
          className="rounded-[10px] border border-border-hairline bg-surface pb-2 shadow-xs"
        >
          <div className="flex items-baseline justify-between gap-2 border-b border-border-hairline px-3 py-2">
            <h2 className="text-sm font-semibold tracking-tight text-text-primary">
              {factor.factor}
            </h2>
            <span className="font-mono text-2xs tabular-nums text-text-muted">
              range {formatMetric(factor.range, metricInfo)}
            </span>
          </div>
          <table className="w-full border-collapse text-left text-xs">
            <caption className="sr-only">
              {factor.factor} option means for {metricName ?? "the factor effect"}
            </caption>
            <thead className="bg-surface-raised text-text-muted">
              <tr>
                <th
                  scope="col"
                  className="px-3 py-1.5 text-2xs font-semibold uppercase tracking-wider"
                >
                  Option
                </th>
                <th
                  scope="col"
                  className="px-3 py-1.5 text-right text-2xs font-semibold uppercase tracking-wider"
                >
                  {valueHeader}
                </th>
              </tr>
            </thead>
            <tbody>
              {factor.options.map((option) => (
                <tr
                  key={option.name}
                  data-effect-option={option.name}
                  data-effect-value={option.value}
                  className="border-t border-border-hairline hover:bg-surface-raised"
                >
                  <th
                    scope="row"
                    className="h-9 px-3 font-mono font-normal text-text-primary"
                  >
                    {option.name}
                  </th>
                  <td className="h-9 px-3 text-right font-mono tabular-nums text-text-secondary">
                    {formatMetric(option.value, metricInfo)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  );
}
