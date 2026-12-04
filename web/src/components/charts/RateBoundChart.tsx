import React, { useMemo } from "react";
import type { components } from "../../api/schema";
import { formatCount, formatCountBinding, formatNumber, formatRate } from "../../lib/format";
import { rateTrackMark, rateTicks } from "../../lib/charts";
import { SCOPE_LABELS } from "../../lib/wording";
import { useColorScheme } from "../../lib/colorScheme";
import { DESIGN_TOKENS } from "../../lib/tokens";
import { EChart } from "../chart/EChart";
import { formatTooltip, standardTooltip, valueAxis } from "../chart/echarts";
import { Badge } from "../ui/badge";
import { ScrollRegion } from "../ui/scroll-region";
import { cn } from "../../lib/cn";

type ScopeBound = components["schemas"]["ScopeBound"];

const TRACK_WIDTH = 480;
const ROW_HEIGHT = 26;
const ROW_GAP = 4;
const WHISKER_Y = [ROW_HEIGHT / 2, ROW_HEIGHT + ROW_GAP + ROW_HEIGHT / 2];

export interface RateBoundChartProps {
  /** The rate need's metric name (chart identity). */
  name: string;
  /** Display label of the need. */
  label: string;
  /** "bound" or "failure-rate bound". */
  boundLabel: string;
  limit?: number | null;
  scenarioSet: ScopeBound | null | undefined;
  population: ScopeBound | null | undefined;
  decidingScope: string | null | undefined;
}

function isDeciding(
  key: "scenario_set" | "population",
  scope: ScopeBound | null | undefined,
  decidingScope: string | null | undefined
): boolean {
  if (!decidingScope) return false;
  return (
    decidingScope === key ||
    decidingScope === scope?.label ||
    decidingScope === SCOPE_LABELS[key]
  );
}

interface ScopeEntry {
  key: "scenario_set" | "population";
  scope: ScopeBound | null | undefined;
  label: string;
  deciding: boolean;
}

function computeWeightsNote(scopes: [ScopeEntry, ScopeEntry]) {
  const present = scopes
    .map((entry) => entry.scope)
    .filter((scope): scope is ScopeBound => Boolean(scope));
  const widened = present.filter((scope) => scope.factor_up > 1.0);
  const firstWidened = widened[0];
  const sharedFactor =
    present.length === 2 &&
    firstWidened !== undefined &&
    present.every(
      (scope) => formatNumber(scope.factor_up) === formatNumber(firstWidened.factor_up)
    )
      ? firstWidened.factor_up
      : null;
  return sharedFactor;
}

function useReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * ECharts dual-scope bound chart (0%..100% shared axis by default, or zoomed
 * axis when zoomToBounds is true for Overview Safety bounds). Zero hand-drawn SVG.
 */
export function RateBoundEChart({
  name,
  label,
  boundLabel,
  limit,
  scenarioSet,
  population,
  decidingScope,
  zoomToBounds = false,
  hideTable = false,
  showUnequalNote = true,
  observedRate,
  height = 168,
}: RateBoundChartProps & {
  zoomToBounds?: boolean;
  hideTable?: boolean;
  showUnequalNote?: boolean;
  observedRate?: number | null;
  height?: number;
}) {
  const scheme = useColorScheme();
  const tokens = DESIGN_TOKENS[scheme];
  const reducedMotion = useReducedMotion();

  const scopes: [ScopeEntry, ScopeEntry] = [
    {
      key: "scenario_set",
      scope: scenarioSet,
      label: scenarioSet?.label || SCOPE_LABELS.scenario_set,
      deciding: isDeciding("scenario_set", scenarioSet, decidingScope),
    },
    {
      key: "population",
      scope: population,
      label: population?.label || SCOPE_LABELS.population,
      deciding: isDeciding("population", population, decidingScope),
    },
  ];

  const sharedFactor = computeWeightsNote(scopes);

  const summary = `${label} ${boundLabel}${
    limit !== null && limit !== undefined ? `, limit ${formatRate(limit)}` : ""
  }. ${scopes
    .map(
      (entry) =>
        `${entry.label}: ${
          entry.scope
            ? `[${formatRate(entry.scope.lower)}, ${formatRate(entry.scope.upper)}] (n=${entry.scope.n}${
                entry.scope.k !== null ? `, k${formatCountBinding(entry.scope.k)}` : ""
              })`
            : "unknown"
        }${entry.deciding ? ", deciding scope" : ""}.`
    )
    .join(" ")}`;

  const option = useMemo(() => {
    const uppers = scopes
      .map((s) => (s.scope ? s.scope.upper * 100 : 0))
      .filter((v) => Number.isFinite(v));
    const limitPct = typeof limit === "number" && Number.isFinite(limit) ? limit * 100 : null;
    const rawMax = Math.max(...uppers, limitPct ?? 0, 5);
    const xMax = zoomToBounds
      ? Math.min(100, Math.ceil(rawMax / 5) * 5)
      : 100;

    // At narrow chart widths the 92px value-label gutter leaves a 26px plot,
    // where hideOverlap keeps one tick. The table below already carries the
    // values, so a full-scale chart drops the in-plot labels and keeps three
    // readable ticks instead.
    const narrowOption =
      xMax === 100
        ? {
            query: { maxWidth: 480 },
            option: {
              xAxis: { interval: 50 },
              ...(hideTable ? {} : { grid: { right: 16 } }),
            },
          }
        : null;

    const rowData = scopes.map((entry, idx) => {
      const lo = entry.scope ? entry.scope.lower * 100 : null;
      const hi = entry.scope ? entry.scope.upper * 100 : null;
      const color = entry.deciding ? tokens.riskLine : tokens.blue;
      const dotColor = entry.deciding
        ? scheme === "dark"
          ? tokens.riskLine
          : tokens.risk
        : tokens.blue;
      const displayName = entry.deciding ? `${entry.label} · deciding` : entry.label;
      return { idx, lo, hi, color, dotColor, displayName, entry };
    });

    const markLineData =
      limitPct !== null
        ? [
            {
              xAxis: limitPct,
              label: {
                formatter: `${formatRate(limit)} limit`,
                position: "start" as const,
                distance: 6,
                color: tokens.risk,
                fontSize: 10,
                fontWeight: 600,
              },
            },
          ]
        : [];

    return {
      animation: !reducedMotion,
      animationDuration: 280,
      animationDurationUpdate: 150,
      // Row names are HTML in the left gutter (below); the canvas holds only the
      // bars and the limit line, so the line can never cross a name.
      grid: { left: 8, right: 92, top: 20, bottom: 24, containLabel: false },
      media: narrowOption ? [narrowOption] : undefined,
      xAxis: valueAxis(scheme, (v: number) => `${v}%`, {
        min: 0,
        max: xMax,
        splitNumber: 5,
      }),
      yAxis: {
        type: "category",
        inverse: true,
        data: rowData.map((r) => r.displayName),
        axisLabel: { show: false },
        axisTick: { show: false },
        axisLine: { show: false },
      },
      tooltip: standardTooltip(scheme, {
        trigger: "axis",
        axisPointer: { type: "shadow" },
        formatter: (params: any) => {
          const item = Array.isArray(params) ? params[0] : params;
          const idx = item?.dataIndex ?? 0;
          const row = rowData[idx];
          if (!row) return "";
          const s = row.entry.scope;
          const rows = [
            ...(typeof observedRate === "number"
              ? [{ name: "Observed", value: formatRate(observedRate) }]
              : []),
            {
              name: boundLabel,
              value: s ? `[${formatRate(s.lower)}, ${formatRate(s.upper)}]` : "unknown",
              color: row.dotColor,
            },
            ...(limit != null ? [{ name: "Limit", value: formatRate(limit) }] : []),
          ];
          return formatTooltip(row.displayName, rows);
        },
      }),
      series: [
        {
          name: boundLabel,
          type: "custom",
          renderItem: (params: any, api: any) => {
            const idx = api.value(0);
            const lo = api.value(1);
            const hi = api.value(2);
            const row = rowData[idx];
            if (!row) return null;
            const coordSys = params.coordSys;
            const bandHeight = coordSys.height / 2;
            const centerY = coordSys.y + idx * bandHeight + bandHeight / 2;
            const barH = 7;
            const trackStart = api.coord([0, idx])[0];
            const trackEnd = api.coord([xMax, idx])[0];
            const children: any[] = [
              {
                type: "rect",
                shape: {
                  x: trackStart,
                  y: centerY - barH / 2,
                  width: Math.max(0, trackEnd - trackStart),
                  height: barH,
                  r: 3.5,
                },
                style: { fill: tokens.grid },
              },
            ];

            if (Number.isFinite(lo) && Number.isFinite(hi)) {
              const x1 = api.coord([lo, idx])[0];
              const x2 = api.coord([hi, idx])[0];
              const barW = Math.max(4, x2 - x1);
              children.push({
                type: "rect",
                shape: {
                  x: x1,
                  y: centerY - barH / 2,
                  width: barW,
                  height: barH,
                  r: 3.5,
                },
                style: { fill: row.color },
              });
              // Narrow charts keep the table's numbers and spend the gutter on
              // the axis instead (see narrowOption above).
              if (hideTable || api.getWidth() > 480) {
                const valLabel =
                  lo === 0
                    ? formatRate(hi / 100)
                    : `[${formatRate(lo / 100)}, ${formatRate(hi / 100)}]`;
                children.push({
                  type: "text",
                  style: {
                    x: Math.max(x1 + barW, trackEnd) + 8,
                    y: centerY,
                    text: valLabel,
                    fill: tokens.ink,
                    fontSize: 10,
                    fontWeight: 600,
                    fontFamily: '"Cascadia Mono", "SFMono-Regular", Consolas, monospace',
                    textVerticalAlign: "middle",
                  },
                });
              }
            }

            return { type: "group", children };
          },
          data: rowData.map((r) => [
            r.idx,
            r.lo ?? Number.NaN,
            r.hi ?? Number.NaN,
          ]),
          markLine:
            markLineData.length > 0
              ? {
                  silent: true,
                  symbol: "none",
                  lineStyle: { color: tokens.risk, width: 1.5, type: "dashed" },
                  data: markLineData,
                }
              : undefined,
        },
      ],
    };
  }, [
    boundLabel,
    hideTable,
    limit,
    observedRate,
    reducedMotion,
    scheme,
    scopes,
    tokens,
    zoomToBounds,
  ]);

  return (
    <div data-chart={`rate-need-${name}`} className="space-y-2.5">
      <p className="sr-only">{summary}</p>
      {!hideTable && (
        <div className="flex flex-wrap items-baseline gap-2 text-xs font-semibold uppercase tracking-wider text-text-secondary">
          <span>{boundLabel}</span>
          {limit !== null && limit !== undefined && (
            <span className="font-normal normal-case text-text-muted">
              limit {formatRate(limit)}
            </span>
          )}
        </div>
      )}

      {showUnequalNote && sharedFactor !== null && (
        <p data-weights-unequal className="text-xs text-status-provisional-text">
          weights unequal: bound widened by a factor of up to {formatNumber(sharedFactor)}
        </p>
      )}

      <div className="grid grid-cols-[minmax(0,7.75rem)_minmax(0,1fr)] gap-2 sm:grid-cols-[minmax(0,9rem)_minmax(0,1fr)]">
        {/* Same top/bottom padding as the chart grid. Each band centres a 26px
            name row, so a row stays one line high instead of stretching. */}
        <div className="flex flex-col gap-1.5 pt-4 pb-5">
          {scopes.map((entry) => (
            <div key={entry.key} className="flex flex-1 items-center">
              <div
                data-rate-row-label
                data-scope={entry.key}
                data-lower={entry.scope ? String(entry.scope.lower) : ""}
                data-upper={entry.scope ? String(entry.scope.upper) : ""}
                data-deciding={entry.deciding ? "true" : undefined}
                className="flex w-full min-w-0 flex-col justify-center gap-0.5 pr-1"
              >
                <span
                  title={entry.label}
                  className={cn(
                    "break-words text-[10px] leading-tight",
                    entry.deciding
                      ? "font-semibold text-text-primary"
                      : "font-medium text-text-secondary"
                  )}
                >
                  {entry.label}
                </span>
                <span className="flex flex-wrap items-center gap-1 leading-none">
                  {entry.scope && (
                    <span className="font-mono text-[9px] tabular-nums text-text-muted">
                      (n={entry.scope.n}
                      {entry.scope.k !== null ? `, k${formatCountBinding(entry.scope.k)}` : ""})
                    </span>
                  )}
                  {entry.deciding && (
                    <Badge
                      variant="info"
                      className="px-1 py-0 text-[9px] font-bold uppercase leading-none tracking-wider"
                    >
                      deciding
                    </Badge>
                  )}
                </span>
              </div>
            </div>
          ))}
        </div>
        <EChart option={option} ariaLabel={summary} height={height} />
      </div>

      {showUnequalNote &&
        sharedFactor === null &&
        scopes.map((entry) =>
          entry.scope && entry.scope.factor_up > 1.0 ? (
            <p key={entry.key} data-weights-unequal className="text-xs text-status-provisional-text">
              {entry.label}: weights unequal: bound widened by a factor of up to{" "}
              {formatNumber(entry.scope.factor_up)}
            </p>
          ) : null
        )}

      {!hideTable && (
        <>
          <ScrollRegion
            label={`${label} bounds table`}
            className="rounded-lg border border-border-hairline"
          >
            <table className="w-full min-w-[560px] border-collapse text-left text-xs">
              <caption className="sr-only">{`${label} ${boundLabel}`}</caption>
              <thead>
                <tr className="bg-surface-raised text-[9px] font-semibold uppercase tracking-[0.075em] text-text-muted">
                  <th scope="col" className="py-2 pl-4 pr-4">Scope</th>
                  <th scope="col" className="py-2 px-4">{boundLabel}</th>
                  <th scope="col" className="py-2 px-4">n</th>
                  <th scope="col" className="py-2 px-4">k</th>
                  <th scope="col" className="py-2 px-4">Limit</th>
                  <th scope="col" className="py-2 pl-4 pr-4">Deciding</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-hairline font-mono tabular-nums">
                {scopes.map((entry) => (
                  <tr key={entry.key} className="h-[40px] hover:bg-surface-raised">
                    <th
                      scope="row"
                      className="py-1.5 pl-4 pr-4 font-sans text-xs font-medium text-text-primary"
                    >
                      {entry.label}
                    </th>
                    <td className="py-1.5 px-4 text-text-secondary">
                      {entry.scope ? (
                        `[${formatRate(entry.scope.lower)}, ${formatRate(entry.scope.upper)}]`
                      ) : (
                        "unknown"
                      )}
                    </td>
                    <td className="py-1.5 px-4 text-text-secondary">
                      {entry.scope ? entry.scope.n : "unknown"}
                    </td>
                    <td className="py-1.5 px-4 text-text-secondary">
                      {entry.scope && entry.scope.k !== null ? formatCount(entry.scope.k) : "unknown"}
                    </td>
                    <td className="py-1.5 px-4 text-text-secondary">
                      {limit !== null && limit !== undefined ? formatRate(limit) : "unknown"}
                    </td>
                    <td className="py-1.5 pl-4 pr-4 font-sans text-text-secondary">
                      {entry.deciding ? "yes" : "no"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </ScrollRegion>
          <p className="mt-1 text-xs text-text-muted sm:hidden">
            Scroll sideways to see every column.
          </p>
        </>
      )}
    </div>
  );
}

/**
 * Legacy Chart A2 kept for unowned tests in charts.test.tsx.
 * Owned views (Overview, Release Assurance, Stress & Reliability) use RateBoundEChart.
 */
export function RateBoundChart({
  name,
  label,
  boundLabel,
  limit,
  scenarioSet,
  population,
  decidingScope,
}: RateBoundChartProps) {
  const scopeEntry = (
    key: "scenario_set" | "population",
    scope: ScopeBound | null | undefined
  ) => ({
    key,
    scope,
    label: scope?.label || SCOPE_LABELS[key],
    deciding: isDeciding(key, scope, decidingScope),
    mark:
      scope && typeof scope.lower === "number" && typeof scope.upper === "number"
        ? rateTrackMark(scope.lower, scope.upper, limit, TRACK_WIDTH)
        : null,
  });

  const scopes: [ReturnType<typeof scopeEntry>, ReturnType<typeof scopeEntry>] = [
    scopeEntry("scenario_set", scenarioSet),
    scopeEntry("population", population),
  ];
  const ticks = rateTicks(TRACK_WIDTH);
  const limitMark =
    limit === null || limit === undefined
      ? null
      : rateTrackMark(0, 1, limit, TRACK_WIDTH).limitX;

  const sharedFactor = computeWeightsNote(scopes);

  const summary = `${label} ${boundLabel}${
    limit !== null && limit !== undefined ? `, limit ${formatRate(limit)}` : ""
  }. ${scopes
    .map(
      (entry) =>
        `${entry.label}: ${
          entry.scope
            ? `[${formatRate(entry.scope.lower)}, ${formatRate(entry.scope.upper)}] (n=${entry.scope.n}${
                entry.scope.k !== null ? `, k${formatCountBinding(entry.scope.k)}` : ""
              })`
            : "unknown"
        }${entry.deciding ? ", deciding scope" : ""}.`
    )
    .join(" ")}`;

  return (
    <div data-chart={`rate-need-${name}`} className="space-y-3">
      <p className="sr-only">{summary}</p>
      <div className="flex flex-wrap items-baseline gap-2 text-xs font-semibold uppercase tracking-wider text-text-secondary">
        <span>{boundLabel}</span>
        {limit !== null && limit !== undefined && (
          <span className="font-normal normal-case text-text-muted">
            limit {formatRate(limit)}
          </span>
        )}
      </div>

      {sharedFactor !== null && (
        <p data-weights-unequal className="text-xs text-status-provisional-text">
          weights unequal: bound widened by a factor of up to {formatNumber(sharedFactor)}
        </p>
      )}

      <ScrollRegion label={`${label} bounds chart`}>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-[max-content_480px] sm:items-start sm:justify-center sm:gap-3">
          <div className="space-y-1">
            {scopes.map((entry) => (
              <div
                key={entry.key}
                data-scope={entry.key}
                data-lower={entry.scope ? String(entry.scope.lower) : ""}
                data-upper={entry.scope ? String(entry.scope.upper) : ""}
                data-deciding={entry.deciding ? "true" : undefined}
                className="flex min-h-[26px] flex-wrap items-center gap-1.5 text-xs sm:h-[26px] sm:flex-nowrap sm:whitespace-nowrap"
              >
                <span className="font-semibold text-text-secondary">{entry.label}</span>
                {entry.scope && (
                  <span className="font-mono text-2xs tabular-nums text-text-muted">
                    (n={entry.scope.n}
                    {entry.scope.k !== null ? `, k${formatCountBinding(entry.scope.k)}` : ""})
                  </span>
                )}
                {entry.deciding && (
                  <Badge variant="info" className="text-2xs font-bold uppercase tracking-wider">
                    deciding
                  </Badge>
                )}
              </div>
            ))}
            <div aria-hidden="true" className="hidden h-[22px] sm:block" />
          </div>

          <div className="min-w-0">
            <svg
              width={TRACK_WIDTH}
              height={78}
              viewBox={`0 0 ${TRACK_WIDTH} 78`}
              preserveAspectRatio="none"
              aria-hidden="true"
              className="block h-[78px] w-full"
            >
              <line x1={0} y1={65} x2={TRACK_WIDTH} y2={65} style={{ stroke: "var(--color-border-strong)" }} />
              {ticks.map((tick) => (
                <line
                  key={tick.value}
                  x1={tick.x}
                  y1={65}
                  x2={tick.x}
                  y2={70}
                  style={{ stroke: "var(--color-border-strong)" }}
                />
              ))}
              {limitMark !== null && (
                <line
                  x1={limitMark}
                  y1={2}
                  x2={limitMark}
                  y2={65}
                  strokeDasharray="4 3"
                  style={{ stroke: "var(--color-status-failed-text)" }}
                />
              )}
              {scopes.map((entry, index) => {
                const y = WHISKER_Y[index] ?? 13;
                return entry.mark === null ? null : (
                  <g key={entry.key} data-whisker={entry.key}>
                    <line
                      x1={entry.mark.lowerX}
                      y1={y}
                      x2={entry.mark.upperX}
                      y2={y}
                      strokeWidth={3}
                      style={{ stroke: "var(--color-border-strong)" }}
                    />
                    <line x1={entry.mark.lowerX} y1={y - 5} x2={entry.mark.lowerX} y2={y + 5} style={{ stroke: "var(--color-border-strong)" }} />
                    <line x1={entry.mark.upperX} y1={y - 5} x2={entry.mark.upperX} y2={y + 5} style={{ stroke: "var(--color-border-strong)" }} />
                  </g>
                );
              })}
            </svg>
            <div className="relative h-4">
              {ticks.map((tick, index) => (
                <span
                  key={tick.value}
                  className={`absolute font-mono text-2xs tabular-nums text-text-muted ${
                    index === 0 ? "" : index === ticks.length - 1 ? "-translate-x-full" : "-translate-x-1/2"
                  }`}
                  style={{ left: `${(tick.x / TRACK_WIDTH) * 100}%` }}
                >
                  {formatRate(tick.value)}
                </span>
              ))}
            </div>
          </div>
        </div>
      </ScrollRegion>

      {sharedFactor === null &&
        scopes.map((entry) =>
          entry.scope && entry.scope.factor_up > 1.0 ? (
            <p key={entry.key} data-weights-unequal className="text-xs text-status-provisional-text">
              {entry.label}: weights unequal: bound widened by a factor of up to{" "}
              {formatNumber(entry.scope.factor_up)}
            </p>
          ) : null
        )}

      <ScrollRegion label={`${label} bounds table`}>
        <table className="min-w-[560px] border-collapse text-left text-sm">
          <caption className="sr-only">{`${label} ${boundLabel}`}</caption>
          <thead>
            <tr className="border-b border-border-default text-text-muted">
              <th scope="col" className="py-1.5 pr-4 font-medium">Scope</th>
              <th scope="col" className="py-1.5 px-4 font-medium">{boundLabel}</th>
              <th scope="col" className="py-1.5 px-4 font-medium">n</th>
              <th scope="col" className="py-1.5 px-4 font-medium">k</th>
              <th scope="col" className="py-1.5 px-4 font-medium">Limit</th>
              <th scope="col" className="py-1.5 pl-4 font-medium">Deciding</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border-hairline font-mono tabular-nums">
            {scopes.map((entry) => (
              <tr key={entry.key}>
                <th scope="row" className="py-1.5 pr-4 font-sans font-medium text-text-primary">
                  {entry.label}
                </th>
                <td className="py-1.5 px-4 text-text-secondary">
                  {entry.scope ? `[${formatRate(entry.scope.lower)}, ${formatRate(entry.scope.upper)}]` : "unknown"}
                </td>
                <td className="py-1.5 px-4 text-text-secondary">{entry.scope ? entry.scope.n : "unknown"}</td>
                <td className="py-1.5 px-4 text-text-secondary">
                  {entry.scope && entry.scope.k !== null ? formatCount(entry.scope.k) : "unknown"}
                </td>
                <td className="py-1.5 px-4 text-text-secondary">
                  {limit !== null && limit !== undefined ? formatRate(limit) : "unknown"}
                </td>
                <td className="py-1.5 pl-4 font-sans text-text-secondary">
                  {entry.deciding ? "yes" : "no"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </ScrollRegion>
      <p className="mt-1 text-xs text-text-muted sm:hidden">
        Scroll sideways to see every column.
      </p>
    </div>
  );
}
