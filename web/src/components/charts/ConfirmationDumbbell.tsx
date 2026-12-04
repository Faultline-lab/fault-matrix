import React, { useMemo } from "react";
import type { CompareDimension } from "../../lib/recommendation";
import { readCompare } from "../../lib/recommendation";
import { dumbbellGroups, type DumbbellGroup } from "../../lib/charts";
import {
  formatComparisonBudget,
  formatComparisonChange,
  formatComparisonInterval,
  formatComparisonTick,
  formatComparisonValue,
} from "../../lib/comparison";
import { useColorScheme } from "../../lib/colorScheme";
import { DESIGN_TOKENS } from "../../lib/tokens";
import { EChart } from "../chart/EChart";
import { formatTooltip, standardTooltip, valueAxis } from "../chart/echarts";
import { StatusBadge, type StatusKind } from "../ui/badge";
import { UnknownValue } from "../honesty/UnknownValue";
import { ScrollRegion } from "../ui/scroll-region";
import { Panel } from "../ui/panel";

const TRACK_WIDTH = 320;

const LABEL_KIND: Record<string, StatusKind> = {
  BETTER: "met",
  WORSE: "failed",
  INCONCLUSIVE: "provisional",
};

function changeText(row: CompareDimension): string {
  if (row.delta === null) return "change unknown";
  const interval = formatComparisonInterval(row.name, row.ci, row.note);
  return `change ${formatComparisonChange(row.name, row.delta, row.note)}${
    interval ? ` ${interval}` : ""
  }`;
}

function rowSummary(row: CompareDimension): string {
  const incumbent = formatComparisonValue(row.name, row.baseline, row.unit);
  const candidate = formatComparisonValue(row.name, row.candidate, row.unit);
  const budget =
    row.budget === null
      ? "budget unknown"
      : `budget ${formatComparisonBudget(row.name, row.budget)}`;
  const note = row.note ? ` ${row.note}.` : "";
  return `${row.name}: incumbent ${incumbent}, candidate ${candidate}, ${changeText(
    row
  )}, ${budget}, ${row.label ?? "result unknown"}.${note}`;
}

function useReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function GroupEChart({ group }: { group: DumbbellGroup }) {
  const scheme = useColorScheme();
  const tokens = DESIGN_TOKENS[scheme];
  const reducedMotion = useReducedMotion();

  const option = useMemo(() => {
    const [lo, hi] = group.domain;
    const rows = group.rows;
    const [firstTick, secondTick] = group.ticks;
    const interval =
      firstTick && secondTick
        ? Number((secondTick.value - firstTick.value).toPrecision(12))
        : undefined;

    const pointColor = (label: string | null) => {
      if (label === "BETTER") return tokens.goodLine;
      if (label === "WORSE") return tokens.loss;
      if (label === "INCONCLUSIVE") return tokens.riskLine;
      return tokens.muted;
    };

    return {
      animation: !reducedMotion,
      animationDuration: 280,
      animationDurationUpdate: 150,
      grid: { left: 110, right: 24, top: 24, bottom: 28, containLabel: false },
      xAxis: valueAxis(
        scheme,
        (value: number) => formatComparisonTick(group.unit, value),
        {
          min: lo,
          max: hi,
          interval,
        }
      ),
      yAxis: {
        type: "category",
        inverse: true,
        data: rows.map((r) => r.name),
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          color: tokens.ink,
          fontSize: 11,
          fontWeight: 500,
        },
      },
      tooltip: standardTooltip(scheme, {
        trigger: "axis",
        axisPointer: { type: "shadow" },
        formatter: (params: any) => {
          const item = Array.isArray(params) ? params[0] : params;
          const idx = item?.dataIndex ?? 0;
          const row = rows[idx];
          if (!row) return "";
          const interval = formatComparisonInterval(row.name, row.ci, row.note);
          const change =
            row.delta === null
              ? "unknown"
              : `${formatComparisonChange(row.name, row.delta, row.note)}${
                  interval ? ` ${interval}` : ""
                }`;
          return formatTooltip(row.name, [
            {
              name: "Incumbent",
              value: formatComparisonValue(row.name, row.baseline, row.unit),
            },
            {
              name: "Candidate",
              value: formatComparisonValue(row.name, row.candidate, row.unit),
            },
            {
              name: "Change",
              value: change,
              color:
                row.label === "BETTER"
                  ? tokens.goodLine
                  : row.label === "WORSE"
                    ? tokens.loss
                    : tokens.muted,
            },
            {
              name: "Budget",
              value:
                row.budget === null
                  ? "unknown"
                  : formatComparisonBudget(row.name, row.budget),
            },
            { name: "Result", value: row.label ?? "unknown" },
          ]);
        },
      }),
      series: [
        {
          name: group.title,
          type: "custom",
          renderItem: (_params: any, api: any) => {
            const idx = api.value(0);
            const row = rows[idx];
            if (!row) return null;
            const y = api.coord([0, idx])[1];
            const children: any[] = [];

            if (row.budget !== null) {
              const bx = api.coord([row.budget, idx])[0];
              children.push({
                type: "line",
                shape: { x1: bx, y1: y - 9, x2: bx, y2: y + 9 },
                style: { stroke: tokens.loss, lineWidth: 1.5, lineDash: [4, 3] },
              });
            }

            if (row.ci) {
              const x1 = api.coord([row.ci[0], idx])[0];
              const x2 = api.coord([row.ci[1], idx])[0];
              children.push(
                {
                  type: "line",
                  shape: { x1, y1: y, x2, y2: y },
                  style: { stroke: tokens.ink, lineWidth: 2.5 },
                },
                {
                  type: "line",
                  shape: { x1, y1: y - 4, x2: x1, y2: y + 4 },
                  style: { stroke: tokens.ink, lineWidth: 1.5 },
                },
                {
                  type: "line",
                  shape: { x1: x2, y1: y - 4, x2: x2, y2: y + 4 },
                  style: { stroke: tokens.ink, lineWidth: 1.5 },
                }
              );
            }

            if (row.delta !== null) {
              const dx = api.coord([row.delta, idx])[0];
              children.push({
                type: "circle",
                shape: { cx: dx, cy: y, r: 5 },
                style: {
                  fill: pointColor(row.label),
                  stroke: tokens.surface,
                  lineWidth: 1.5,
                },
              });
            }

            return { type: "group", children };
          },
          data: rows.map((row, idx) => [idx, row.delta ?? 0]),
          markLine: {
            silent: true,
            symbol: "none",
            lineStyle: { color: tokens.ink, width: 1.2, type: "solid" },
            label: {
              formatter: "No change",
              position: "start",
              distance: 4,
              color: tokens.muted,
              fontSize: 10,
            },
            data: [{ xAxis: 0 }],
          },
        },
      ],
    };
  }, [group, reducedMotion, scheme, tokens]);

  const chartHeight = Math.max(115, group.rows.length * 42 + 48);
  return (
    <EChart
      option={option}
      ariaLabel={`Confirmation comparison (${group.title})`}
      height={chartHeight}
    />
  );
}

function GroupRows({ group }: { group: DumbbellGroup }) {
  return (
    <Panel
      data-group={group.unit}
      className="space-y-3 rounded-[10px] border border-border-hairline bg-surface p-4 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-[10px] font-semibold uppercase tracking-[0.085em] text-text-muted">
          {group.title}
        </p>
      </div>

      <GroupEChart group={group} />

      <div className="divide-y divide-border-hairline border-t border-border-hairline">
        {group.rows.map((row) => (
          <div
            key={row.name}
            data-dimension={row.name}
            data-unit={group.unit}
            data-delta={row.delta === null ? "" : String(row.delta)}
            data-ci-low={row.ci === null ? "" : String(row.ci[0])}
            data-ci-high={row.ci === null ? "" : String(row.ci[1])}
            data-budget={row.budget === null ? "" : String(row.budget)}
            className="grid grid-cols-1 gap-1.5 py-2 md:grid-cols-[8rem_12rem_1fr] md:items-center md:gap-3"
          >
            <div className="text-xs font-semibold text-text-primary">
              {row.name}
              {row.note && (
                <span className="block text-2xs font-normal text-text-muted">
                  {row.note}
                </span>
              )}
            </div>
            <span className="font-mono text-xs tabular-nums text-text-secondary">
              {formatComparisonValue(row.name, row.baseline, row.unit)} ·{" "}
              {formatComparisonValue(row.name, row.candidate, row.unit)}
            </span>
            <span data-change-block className="flex items-center gap-2 whitespace-nowrap">
              <span className="font-mono text-xs tabular-nums text-text-secondary">
                {row.delta === null ? (
                  <UnknownValue reason="the API gives no change for this dimension" />
                ) : (
                  <>
                    {formatComparisonChange(row.name, row.delta, row.note)}
                    {row.ci
                      ? ` ${formatComparisonInterval(row.name, row.ci, row.note)}`
                      : ""}
                  </>
                )}
              </span>
              {row.label && (
                <StatusBadge
                  kind={LABEL_KIND[row.label] ?? "unknown"}
                  label={row.label}
                />
              )}
            </span>
          </div>
        ))}
      </div>
    </Panel>
  );
}

/**
 * Chart A1: incumbent vs candidate per confirmation dimension using ECharts.
 * Dimensions are split by unit so no axis mixes units.
 */
export function ConfirmationDumbbell({ compare }: { compare: unknown }) {
  const data = readCompare(compare);

  if (data === null) {
    return (
      <Panel className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
        <p className="text-sm text-text-muted">
          Held-out confirmation was not executed for this run.
        </p>
      </Panel>
    );
  }

  const rows = data.dimensions;

  if (rows.length === 0) {
    return (
      <Panel className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
        <p className="text-sm text-text-muted">
          <UnknownValue reason="no dimensions in the compare dict" />
        </p>
      </Panel>
    );
  }

  const groups = dumbbellGroups(rows, TRACK_WIDTH);
  const summary = `Confirmation comparison. ${rows.map(rowSummary).join(" ")}`;

  return (
    <ScrollRegion label="Confirmation comparison chart">
      <div data-chart="confirmation-dumbbell" className="space-y-4">
        <p className="sr-only">{summary}</p>

        {groups.map((group) => (
          <GroupRows key={group.unit} group={group} />
        ))}

        <p className="text-2xs text-text-muted">
          change · interval · dashed budget · marked no change
        </p>
      </div>
    </ScrollRegion>
  );
}
