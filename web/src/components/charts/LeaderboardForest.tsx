import React, { useEffect, useMemo, useState } from "react";
import type { LeaderboardItem } from "../../api/leaderboardQueries";
import type { components } from "../../api/schema";
import { padDomain, intervalDomain, niceTicks } from "../../lib/leaderboardCharts";
import { RATE_DOMAIN } from "../../lib/charts";
import { formatInterval, formatMetric, formatMoney } from "../../lib/format";
import { metricLabel } from "../../lib/labels";
import { stackText } from "../Stack";
import { cn } from "../../lib/cn";
import { EChart } from "../chart/EChart";
import { formatTooltip, valueAxis } from "../chart/echarts";
import { chartColors, DESIGN_TOKENS } from "../../lib/tokens";
import { useColorScheme } from "../../lib/colorScheme";

type MetricInfo = components["schemas"]["MetricInfo"];

export const ROW_LIMIT = 20;
/** An interval thinner than this would read as a missing interval, or hide
 *  under the marker (V-M1). */
const MIN_INTERVAL_PX = 12;

type MarkerKind = "recommended" | "incumbent" | "leader" | "other";

export interface LeaderboardForestProps {
  items: LeaderboardItem[];
  metric: string;
  info?: MetricInfo | null;
  /** Factor key order for the readable stack labels (results.factors keys). */
  factors: string[];
  recommendedConfigId?: string | null;
  incumbentConfigId?: string | null;
  onSelect: (configId: string) => void;
  className?: string;
}

function markerWords(
  isRecommended: boolean,
  isIncumbent: boolean,
  isLeader: boolean
): string[] {
  const words: string[] = [];
  if (isRecommended) words.push("recommended");
  if (isIncumbent) words.push("incumbent");
  if (isLeader) words.push("rank 1");
  return words;
}

function markerKindFor(
  row: LeaderboardItem,
  recommendedConfigId?: string | null,
  incumbentConfigId?: string | null
): MarkerKind {
  if (row.config_id === recommendedConfigId) return "recommended";
  if (row.config_id === incumbentConfigId) return "incumbent";
  if (row.rank === 1) return "leader";
  return "other";
}

/**
 * CHARTS A3 (ECharts): the leaderboard's confidence-interval / point-estimate
 * forest plot. Renders the first 20 rows in API order using ECharts (`fm-light`
 * / `fm-dark` themes), non-overlapping axis & row labels, round ticks,
 * exact-interval tooltips, and an accessible clickable row strip below.
 */
export function LeaderboardForest({
  items,
  metric,
  info,
  factors,
  recommendedConfigId,
  incumbentConfigId,
  onSelect,
  className,
}: LeaderboardForestProps) {
  const scheme = useColorScheme();
  const colors = useMemo(() => chartColors(scheme), [scheme]);
  const tokens = DESIGN_TOKENS[scheme];
  const [isCompact, setIsCompact] = useState<boolean>(() =>
    typeof window !== "undefined" ? window.innerWidth < 768 : false
  );

  useEffect(() => {
    if (typeof window === "undefined") return;
    const onResize = () => setIsCompact(window.innerWidth < 768);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  const rows = useMemo(
    () =>
      items.slice(0, ROW_LIMIT).filter((item) => {
        const cell = item.metrics?.[metric];
        return cell && cell.value !== null && cell.value !== undefined;
      }),
    [items, metric]
  );

  const fmt = useMemo(
    () => (x: number | null | undefined) => formatMetric(x, info),
    [info]
  );

  const tickFmt = useMemo(
    () =>
      info?.kind === "money"
        ? (x: number | null | undefined) => formatMoney(x)
        : fmt,
    [info?.kind, fmt]
  );

  const cells = useMemo(
    () => rows.map((row) => row.metrics?.[metric] ?? null),
    [rows, metric]
  );

  const domain = useMemo(
    () =>
      info?.kind === "rate"
        ? RATE_DOMAIN
        : padDomain(intervalDomain(cells), 0.04),
    [info?.kind, cells]
  );

  const ticks = useMemo(
    () => niceTicks(domain, 360, info?.kind === "money" ? 3 : 4),
    [domain, info?.kind]
  );

  const hasRecommended = rows.some(
    (row) =>
      row.config_id === recommendedConfigId &&
      row.config_id !== incumbentConfigId
  );
  const hasBoth = rows.some(
    (row) =>
      row.config_id === recommendedConfigId &&
      row.config_id === incumbentConfigId
  );
  const hasIncumbent = rows.some(
    (row) =>
      row.config_id === incumbentConfigId &&
      row.config_id !== recommendedConfigId
  );
  const hasLeader = rows.some(
    (row) =>
      row.rank === 1 &&
      row.config_id !== recommendedConfigId &&
      row.config_id !== incumbentConfigId
  );
  const hasAnyInterval = rows.some((row) => {
    const interval = row.metrics[metric]?.interval;
    return (
      typeof interval?.[0] === "number" && typeof interval?.[1] === "number"
    );
  });

  const summary = useMemo(
    () =>
      `${metricLabel(metric)} point estimates and intervals for the leaderboard configurations with a measured value among the first ${Math.min(
        items.length,
        ROW_LIMIT
      )} rows in API order. ${rows
        .map((row) => {
          const cell = row.metrics[metric]!;
          const isRecommended = row.config_id === recommendedConfigId;
          const isIncumbent = row.config_id === incumbentConfigId;
          const who =
            isRecommended && isIncumbent
              ? " recommended and incumbent."
              : isRecommended
                ? " recommended."
                : isIncumbent
                  ? " incumbent."
                  : row.rank === 1
                    ? " rank 1."
                    : "";
          return `Rank ${row.rank}, ${row.config_id}: ${formatInterval(
            cell.value,
            cell.interval,
            fmt
          )}.${who}`;
        })
        .join(" ")}`,
    [items.length, metric, rows, recommendedConfigId, incumbentConfigId, fmt]
  );

  const chartOption = useMemo(() => {
    if (rows.length === 0) return null;

    const step =
      ticks.length >= 2
        ? Math.abs(ticks[1]!.value - ticks[0]!.value)
        : undefined;
    const axisMin =
      info?.kind === "rate"
        ? 0
        : step && step > 0
          ? Math.floor(domain[0] / step) * step
          : domain[0];
    const axisMax =
      info?.kind === "rate"
        ? 1
        : step && step > 0
          ? Math.ceil(domain[1] / step) * step
          : domain[1];

    const leftLabels = rows.map((row) => {
      const lead = factors[0] ? row.options?.[factors[0]] : row.config_id;
      const rest = factors
        .slice(1)
        .map((f) => row.options?.[f])
        .filter(Boolean)
        .join(" / ");
      const words = markerWords(
        row.config_id === recommendedConfigId,
        row.config_id === incumbentConfigId,
        row.rank === 1
      );
      const suffix = words.length > 0 ? ` · ${words.join(", ")}` : "";
      const base = rest ? `${lead} (${rest})` : String(lead ?? row.config_id);
      return `${String(row.rank).padStart(2, "0")}  ${base}${suffix}`;
    });

    const rightLabels = rows.map((row) => {
      const cell = row.metrics[metric]!;
      return formatInterval(cell.value, cell.interval, fmt);
    });

    const intervalData = rows.map((row, yIdx) => {
      const cell = row.metrics[metric]!;
      const val = cell.value as number;
      const lo = cell.interval?.[0];
      const hi = cell.interval?.[1];
      const hasInt = typeof lo === "number" && typeof hi === "number";
      return [yIdx, val, hasInt ? lo : val, hasInt ? hi : val, hasInt ? 1 : 0];
    });

    const scatterByKind: Record<
      MarkerKind,
      Array<{ value: [number, number]; row: LeaderboardItem; item: { config_id: string } }>
    > = {
      recommended: [],
      incumbent: [],
      leader: [],
      other: [],
    };

    rows.forEach((row, yIdx) => {
      const val = row.metrics[metric]!.value as number;
      const kind = markerKindFor(row, recommendedConfigId, incumbentConfigId);
      scatterByKind[kind].push({
        value: [val, yIdx],
        row,
        item: { config_id: row.config_id },
      });
    });

    const tooltipFormatter = (params: any) => {
      const p = Array.isArray(params) ? params[0] : params;
      const row: LeaderboardItem | undefined = p?.data?.row;
      if (!row) return "";
      const cell = row.metrics[metric]!;
      const stack = stackText(row.options, factors);
      const words = markerWords(
        row.config_id === recommendedConfigId,
        row.config_id === incumbentConfigId,
        row.rank === 1
      );
      const kind = markerKindFor(row, recommendedConfigId, incumbentConfigId);
      const color =
        kind === "incumbent"
          ? colors.incumbent
          : kind === "recommended" || kind === "leader"
            ? colors.recommended
            : colors.other;

      const tipRows = [
        {
          name: metricLabel(metric),
          value: formatInterval(cell.value, cell.interval, fmt),
          color,
        },
        {
          name: "Tie group",
          value: `tie ${row.tie_group}`,
        },
      ];
      if (words.length > 0) {
        tipRows.push({
          name: "Marker",
          value: words.join(", "),
          color,
        });
      }
      return formatTooltip(`Rank ${row.rank} · ${stack}`, tipRows);
    };

    const scatterSpecs: Array<{
      kind: MarkerKind;
      name: string;
      symbol: string;
      size: number;
      color: string;
    }> = [
      {
        kind: "other",
        name: "other",
        symbol: "circle",
        size: 8,
        color: colors.other,
      },
      {
        kind: "leader",
        name: "rank 1",
        symbol: "rect",
        size: 9,
        color: colors.recommended,
      },
      {
        kind: "incumbent",
        name: "incumbent",
        symbol: "diamond",
        size: 11,
        color: colors.incumbent,
      },
      {
        kind: "recommended",
        name: hasBoth ? "recommended, incumbent" : "recommended",
        symbol: "triangle",
        size: 11,
        color: colors.recommended,
      },
    ];

    const series: any[] = [
      {
        id: "intervals",
        type: "custom",
        silent: true,
        tooltip: { show: false },
        z: 2,
        renderItem: (params: any, api: any) => {
          const yIdx = api.value(0);
          const pointVal = api.value(1);
          const loVal = api.value(2);
          const hiVal = api.value(3);
          const hasInt = api.value(4) === 1;
          if (!hasInt) return null;

          const pPoint = api.coord([pointVal, yIdx]);
          const pLo = api.coord([loVal, yIdx]);
          const pHi = api.coord([hiVal, yIdx]);
          const sys = params.coordSys;
          const y = pPoint[1];
          let x1 = Math.min(pLo[0], pHi[0]);
          let x2 = Math.max(pLo[0], pHi[0]);

          if (x2 - x1 < MIN_INTERVAL_PX) {
            const center = pPoint[0];
            x1 = Math.max(sys.x, Math.min(center - MIN_INTERVAL_PX / 2, sys.x + sys.width - MIN_INTERVAL_PX));
            x2 = x1 + MIN_INTERVAL_PX;
          }

          const stroke = tokens.ink;
          return {
            type: "group",
            children: [
              {
                type: "line",
                shape: { x1, y1: y, x2, y2: y },
                style: { stroke, lineWidth: 2 },
              },
              {
                type: "line",
                shape: { x1, y1: y - 4, x2: x1, y2: y + 4 },
                style: { stroke, lineWidth: 1.5 },
              },
              {
                type: "line",
                shape: { x1: x2, y1: y - 4, x2: x2, y2: y + 4 },
                style: { stroke, lineWidth: 1.5 },
              },
            ],
          };
        },
        data: intervalData,
        ...(axisMin < 0 && axisMax > 0
          ? {
              markLine: {
                symbol: "none",
                silent: true,
                lineStyle: { color: tokens.line, type: "solid", width: 1 },
                label: { show: false },
                data: [{ xAxis: 0 }],
              },
            }
          : {}),
      },
    ];

    for (const spec of scatterSpecs) {
      const data = scatterByKind[spec.kind];
      if (data.length === 0) continue;
      series.push({
        id: spec.kind,
        name: spec.name,
        type: "scatter",
        symbol: spec.symbol,
        symbolSize: spec.size,
        z: 4,
        itemStyle: { color: spec.color },
        data,
      });
    }

    return {
      animation: false,
      grid: {
        left: isCompact ? 132 : 248,
        right: isCompact ? 16 : 244,
        top: 10,
        bottom: 28,
        containLabel: false,
      },
      tooltip: {
        trigger: "item",
        confine: true,
        backgroundColor: colors.tooltipBg,
        borderColor: tokens.line,
        padding: [8, 10],
        textStyle: {
          color: colors.tooltipText,
          fontSize: 11,
          fontFamily: '"Inter", "Segoe UI", Arial, sans-serif',
        },
        formatter: tooltipFormatter,
      },
      xAxis: valueAxis(scheme, (v) => tickFmt(v), {
        min: axisMin,
        max: axisMax,
        interval: step && step > 0 ? step : undefined,
        axisLabel: {
          fontSize: 10,
          color: colors.text,
          formatter: (v: number) => tickFmt(v),
          hideOverlap: true,
        },
      }),
      yAxis: [
        {
          type: "category",
          inverse: true,
          data: leftLabels,
          axisLine: { show: false },
          axisTick: { show: false },
          splitLine: {
            show: true,
            lineStyle: { color: tokens.grid, type: "solid" },
          },
          axisLabel: {
            color: colors.text,
            fontSize: 11,
            width: isCompact ? 122 : 236,
            overflow: "truncate",
            align: "right",
          },
        },
        {
          type: "category",
          inverse: true,
          position: "right",
          show: !isCompact,
          data: rightLabels,
          axisLine: { show: false },
          axisTick: { show: false },
          splitLine: { show: false },
          axisLabel: {
            color: colors.text,
            fontSize: 10,
            fontFamily: '"Cascadia Mono", "SFMono-Regular", Consolas, monospace',
            width: 232,
            overflow: "truncate",
            align: "left",
          },
        },
      ],
      series,
    };
  }, [
    rows,
    ticks,
    info?.kind,
    domain,
    factors,
    recommendedConfigId,
    incumbentConfigId,
    metric,
    fmt,
    colors,
    tokens,
    isCompact,
    hasBoth,
    scheme,
    tickFmt,
  ]);

  if (rows.length === 0) {
    return (
      <p className={cn("text-sm text-text-muted", className)}>
        No measured values for {metricLabel(metric)} in the current page.
      </p>
    );
  }

  const chartHeight = Math.max(180, rows.length * 34 + 44);

  return (
    <div
      data-chart="leaderboard-forest"
      className={cn(
        "rounded-[10px] border border-border-hairline bg-surface p-4 shadow-xs space-y-3",
        className
      )}
    >
      <p className="sr-only">{summary}</p>

      <div
        data-forest-legend
        className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-border-hairline pb-2 text-2xs text-text-muted"
      >
        <span title={`API metric name: ${metric}`}>
          <span className="font-semibold text-text-secondary">
            {metricLabel(metric)}
          </span>{" "}
          · point and interval
        </span>
        {hasBoth ? (
          <span className="inline-flex items-center gap-1">
            <svg width="12" height="12" aria-hidden="true">
              <polygon points="6,1 12,11 0,11" style={{ fill: "var(--color-chart-recommended)" }} />
            </svg>
            recommended, incumbent
          </span>
        ) : null}
        {hasRecommended && (
          <span className="inline-flex items-center gap-1">
            <svg width="12" height="12" aria-hidden="true">
              <polygon points="6,1 12,11 0,11" style={{ fill: "var(--color-chart-recommended)" }} />
            </svg>
            recommended
          </span>
        )}
        {hasIncumbent && (
          <span className="inline-flex items-center gap-1">
            <svg width="12" height="12" aria-hidden="true">
              <polygon points="6,1 11,6 6,11 1,6" style={{ fill: "var(--color-chart-incumbent)" }} />
            </svg>
            incumbent
          </span>
        )}
        {hasLeader && (
          <span className="inline-flex items-center gap-1">
            <svg width="12" height="12" aria-hidden="true">
              <rect x="2" y="2" width="8" height="8" style={{ fill: "var(--color-chart-recommended)" }} />
            </svg>
            rank 1
          </span>
        )}
        <span className="inline-flex items-center gap-1">
          <svg width="12" height="12" aria-hidden="true">
            <circle cx="6" cy="6" r="4" style={{ fill: "var(--color-chart-other)" }} />
          </svg>
          other
        </span>
      </div>

      {chartOption && (
        <EChart
          option={chartOption}
          ariaLabel={`${metricLabel(metric)} forest plot`}
          height={chartHeight}
        />
      )}

      {hasAnyInterval && (
        <p className="text-2xs text-text-muted">
          Intervals narrower than {MIN_INTERVAL_PX} px are drawn at{" "}
          {MIN_INTERVAL_PX} px; the exact bounds are in each tooltip and in the
          configuration detail view.
        </p>
      )}

      {/* Accessible keyboard row buttons matching the plotted order */}
      <div className="flex flex-wrap items-center gap-1.5 border-t border-border-hairline pt-2.5">
        {rows.map((row) => {
          const stack = stackText(row.options, factors);
          const words = markerWords(
            row.config_id === recommendedConfigId,
            row.config_id === incumbentConfigId,
            row.rank === 1
          );
          return (
            <button
              key={row.config_id}
              type="button"
              onClick={() => onSelect(row.config_id)}
              title={`${row.config_id} — ${stack}`}
              className="inline-flex max-w-full items-center gap-1.5 rounded-md border border-border-hairline bg-surface-raised px-2 py-1 text-2xs text-text-secondary hover:bg-hover hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring cursor-pointer"
            >
              <span
                data-forest-label
                className="inline-flex min-w-0 items-center gap-1"
              >
                <span className="min-w-0 truncate">
                  <span className="font-mono font-semibold tabular-nums text-text-primary">
                    {row.rank}
                  </span>{" "}
                  <span>{stack}</span>
                </span>
                {words.length > 0 && (
                  <span
                    data-marker-words
                    className="shrink-0 whitespace-nowrap font-semibold text-accent"
                  >
                    {words.join(", ")}
                  </span>
                )}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
