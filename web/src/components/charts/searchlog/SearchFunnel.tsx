import React, { useMemo } from "react";
import type { components } from "../../../api/schema";
import { formatCount } from "../../../lib/format";
import { UnknownValue } from "../../honesty/UnknownValue";
import { EChart } from "../../chart/EChart";
import { formatTooltip, standardTooltip, valueAxis } from "../../chart/echarts";
import { chartColors, DESIGN_TOKENS } from "../../../lib/tokens";
import { useColorScheme } from "../../../lib/colorScheme";
import { funnelStages, type FunnelStage } from "./builders";

type Counts = components["schemas"]["Counts"];

function stageValueText(value: number | null, removal: boolean): string {
  if (value === null) return "unknown";
  if (value === 0) return "0";
  return `${removal ? "-" : ""}${formatCount(value)}`;
}

/**
 * Chart A6 (ECharts): the search pipeline as horizontal bar charts. Every bar
 * is one integer the API returns (results.counts and racing_rounds) — no stage
 * is derived from another. Configurations and confirmation runs are counted in
 * different units, so each group has its own ECharts plot and scale.
 */
export function SearchFunnel({
  counts,
  racedConfigurationCount,
}: {
  counts: Counts;
  racedConfigurationCount: number | null;
}) {
  const scheme = useColorScheme();
  const colors = useMemo(() => chartColors(scheme), [scheme]);
  const tokens = DESIGN_TOKENS[scheme];
  const stages = useMemo(
    () => funnelStages(counts, racedConfigurationCount),
    [counts, racedConfigurationCount]
  );

  const summary = `Search pipeline. ${stages
    .map((stage) => {
      const value = stage.value === null ? "unknown" : formatCount(stage.value);
      const detail = stage.detail ? ` (${stage.detail})` : "";
      const unit = stage.unit === "runs" ? "runs" : "configurations";
      return stage.removal
        ? `${value} configurations removed by ${stage.label.toLowerCase()}${detail}.`
        : `${value} ${unit}: ${stage.label.toLowerCase()}${detail}.`;
    })
    .join(" ")}`;

  const groups = useMemo(
    () =>
      (
        [
          {
            unit: "configurations",
            title: "Configurations",
            stages: stages.filter((stage) => stage.unit === "configurations"),
          },
          {
            unit: "runs",
            title: "Confirmation runs",
            stages: stages.filter((stage) => stage.unit === "runs"),
          },
        ] as Array<{ unit: FunnelStage["unit"]; title: string; stages: FunnelStage[] }>
      ).filter((group) => group.stages.length > 0),
    [stages]
  );

  return (
    <div data-chart="search-funnel" className="space-y-4">
      <p className="sr-only">{summary}</p>
      {groups.map((group) => {
        const single = group.stages.length === 1;
        const unitWord = group.unit === "runs" ? "runs" : "configurations";
        const otherWord = group.unit === "runs" ? "configurations" : "runs";

        const option = {
          animation: false,
          grid: {
            left: 165,
            right: 170,
            top: 8,
            bottom: 24,
            containLabel: false,
          },
          tooltip: standardTooltip(scheme, {
            trigger: "axis",
            axisPointer: { type: "shadow" },
            formatter: (params: any) => {
              const p = Array.isArray(params) ? params[0] : params;
              const stage: FunnelStage | undefined = p?.data?.stage;
              if (!stage) return "";
              const tipRows = [
                {
                  name: unitWord,
                  value: stageValueText(stage.value, stage.removal),
                  color: stage.removal ? tokens.loss : colors.recommended,
                },
              ];
              if (stage.detail) {
                tipRows.push({
                  name: "Detail",
                  value: stage.detail,
                  color: colors.other,
                });
              }
              return formatTooltip(stage.label, tipRows);
            },
          }),
          xAxis: valueAxis(scheme, (v) => formatCount(v), {
            min: 0,
            minInterval: 1,
          }),
          yAxis: {
            type: "category",
            inverse: true,
            data: group.stages.map((s) => s.label),
            axisLine: { lineStyle: { color: tokens.line } },
            axisTick: { show: false },
            axisLabel: {
              color: colors.text,
              fontSize: 11,
              width: 155,
              overflow: "truncate",
            },
          },
          series: [
            {
              name: group.title,
              type: "bar",
              barMaxWidth: 16,
              data: group.stages.map((stage) => ({
                value: stage.value ?? 0,
                stage,
                itemStyle: {
                  color: stage.removal ? tokens.loss : colors.recommended,
                  borderRadius: [0, 3, 3, 0],
                },
              })),
              label: {
                show: true,
                position: "right",
                distance: 6,
                fontSize: 10,
                fontFamily: '"Cascadia Mono", "SFMono-Regular", Consolas, monospace',
                color: colors.tooltipText,
                formatter: (p: any) => {
                  const stage: FunnelStage | undefined = p?.data?.stage;
                  if (!stage) return "";
                  const valText = stageValueText(stage.value, stage.removal);
                  return stage.detail ? `${valText} · ${stage.detail}` : valText;
                },
              },
            },
          ],
        };

        const chartHeight = Math.max(82, group.stages.length * 32 + 34);

        return (
          <div
            key={group.unit}
            data-scale={group.unit}
            className="rounded-[10px] border border-border-hairline bg-surface p-4 shadow-xs space-y-2"
          >
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="text-[11px] font-semibold uppercase tracking-wider text-text-muted">
                {group.title}
              </h3>
              <p data-scale-caption={group.unit} className="text-2xs text-text-muted">
                {single
                  ? `Counted in ${unitWord}, not ${otherWord}; separate scale: a single stage is drawn as its number, not a bar.`
                  : `Counted in ${unitWord} on its own scale.`}
              </p>
            </div>
            {single ? (
              <p
                data-stage={group.stages[0]!.key}
                data-value={group.stages[0]!.value ?? ""}
                className="flex min-h-11 flex-wrap items-baseline gap-2 px-1 font-mono text-sm tabular-nums text-text-primary"
              >
                <span>
                  {stageValueText(group.stages[0]!.value, group.stages[0]!.removal)}
                </span>
                {group.stages[0]!.detail && (
                  <span className="font-sans text-2xs text-text-muted">
                    {group.stages[0]!.detail}
                  </span>
                )}
              </p>
            ) : (
              <EChart
                option={option}
                ariaLabel={`Search funnel: ${group.title}`}
                height={chartHeight}
              />
            )}

          </div>
        );
      })}

      <details className="rounded-[10px] border border-border-hairline bg-surface px-4 py-2.5 text-sm">
        <summary className="cursor-pointer text-xs font-medium text-text-secondary hover:text-text-primary">
          Table of search pipeline counts
        </summary>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full table-fixed border-collapse text-left text-sm">
            <caption className="sr-only">Search pipeline stage counts</caption>
            <thead>
              <tr className="border-b border-border-hairline bg-surface-raised text-[9px] font-semibold uppercase tracking-[0.075em] text-text-secondary">
                <th scope="col" className="w-[26%] px-3 py-2">Stage</th>
                <th scope="col" className="w-[16%] px-3 py-2">Count</th>
                <th scope="col" className="w-[18%] px-3 py-2">Unit</th>
                <th scope="col" className="w-[40%] px-3 py-2">Detail</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-hairline font-mono tabular-nums">
              {stages.map((stage) => (
                <tr key={stage.key} data-stage-row={stage.key}>
                  <th scope="row" className="px-3 py-2 font-sans font-normal text-text-primary">
                    {stage.label}
                  </th>
                  <td className="px-3 py-2 text-text-secondary">
                    {stage.value === null ? (
                      <UnknownValue />
                    ) : (
                      stageValueText(stage.value, stage.removal)
                    )}
                  </td>
                  <td className="px-3 py-2 font-sans text-text-muted">
                    {stage.unit === "runs" ? "runs" : "configurations"}
                  </td>
                  <td className="px-3 py-2 font-sans text-text-muted">
                    {stage.detail ?? ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
