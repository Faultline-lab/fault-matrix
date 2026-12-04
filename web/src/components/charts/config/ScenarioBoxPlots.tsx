import React from "react";
import type { components } from "../../../api/schema";
import { formatSeconds } from "../../../lib/format";
import { chartColors } from "../../../lib/tokens";
import { useColorScheme, type ColorScheme } from "../../../lib/colorScheme";
import { EChart } from "../../chart/EChart";
import { echarts, formatTooltip, valueAxis } from "../../chart/echarts";
import { BoxplotChart } from "echarts/charts";
import { ScrollRegion } from "../../ui/scroll-region";
import { type Domain } from "./builders";

// The foundation chart module registers the series it bundles; boxplot is only
// needed here, so register it alongside the shared ECharts instance.
echarts.use([BoxplotChart]);

type ScenarioSummary = components["schemas"]["ScenarioSummary"];

function rowSummary(row: ScenarioSummary): string {
  const latency = row.latency_s;
  if (!latency) return `${row.scenario}: latency unknown.`;
  const outliers =
    row.outliers.length > 0
      ? ` outliers ${row.outliers.map((value) => formatSeconds(value)).join(", ")}${
          row.outliers_truncated ? " (more than 20 outliers; the first 20 shown)" : ""
        }.`
      : "";
  return `${row.scenario}: ${row.runs} runs, min ${formatSeconds(
    latency.min
  )}, q1 ${formatSeconds(latency.q1)}, median ${formatSeconds(
    latency.median
  )}, q3 ${formatSeconds(latency.q3)}, max ${formatSeconds(latency.max)}.${outliers}`;
}

/**
 * The ECharts option: one horizontal box per scenario from the API's
 * five-number summary (box q1..q3, median line, whiskers min..max) plus Tukey
 * outliers as points. Values are the API's; nothing is derived here.
 */
export function boxPlotOption(
  summaries: ScenarioSummary[],
  domain: Domain,
  scheme: ColorScheme
): any {
  const colors = chartColors(scheme);
  const rows = summaries;

  const tooltip = {
    trigger: "item" as const,
    confine: true,
    formatter: (params: any) => {
      if (params.seriesId === "outliers") {
        const [value, index] = params.value as [number, number];
        return formatTooltip(rows[index]?.scenario ?? "Outlier", [
          { name: "Outlier", value: formatSeconds(value) },
        ]);
      }
      const row = rows[params.dataIndex];
      if (!row) return "";
      if (!row.latency_s) {
        return formatTooltip(row.scenario, [{ name: "Latency", value: "unknown" }]);
      }
      const tipRows: Array<{ name: string; value: string | number }> = [
        { name: "Runs", value: row.runs },
        { name: "Min", value: formatSeconds(row.latency_s.min) },
        { name: "Q1", value: formatSeconds(row.latency_s.q1) },
        { name: "Median", value: formatSeconds(row.latency_s.median) },
        { name: "Q3", value: formatSeconds(row.latency_s.q3) },
        { name: "Max", value: formatSeconds(row.latency_s.max) },
      ];
      if (row.outliers.length > 0) {
        tipRows.push({
          name: "Outliers",
          value: row.outliers.map((value) => formatSeconds(value)).join(", "),
        });
      }
      return formatTooltip(row.scenario, tipRows);
    },
  };

  return {
    animation: false,
    grid: { left: 8, right: 16, top: 8, bottom: 24, containLabel: true },
    tooltip,
    xAxis: valueAxis(scheme, formatSeconds, {
      min: domain[0],
      max: domain[1],
    }),
    yAxis: {
      type: "category",
      inverse: true,
      data: rows.map((row) => row.scenario),
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: {
        fontSize: 10,
        color: colors.text,
        width: 96,
        overflow: "truncate",
      },
    },
    series: [
      {
        id: "boxplot",
        name: "Five-number summary",
        type: "boxplot",
        boxWidth: 10,
        data: rows.map((row) =>
          row.latency_s
            ? [
                row.latency_s.min,
                row.latency_s.q1,
                row.latency_s.median,
                row.latency_s.q3,
                row.latency_s.max,
              ]
            : "-"
        ),
        itemStyle: {
          color: "transparent",
          borderColor: colors.recommended,
          borderWidth: 1,
        },
      },
      {
        id: "outliers",
        name: "Outliers",
        type: "scatter",
        symbolSize: 5,
        data: rows.flatMap((row, index) =>
          row.outliers.map((value) => [value, index])
        ),
        itemStyle: {
          color: colors.other,
          borderColor: colors.tooltipBg,
          borderWidth: 1,
        },
      },
    ],
  };
}

/**
 * Chart B4: one horizontal box per scenario from the API's five-number summary
 * (whiskers min..max, box q1..q3, median line, Tukey outliers as dots). The
 * table of the same numbers is the alternative.
 */
export function ScenarioBoxPlots({
  label,
  summaries,
  domain,
}: {
  label: string;
  summaries: ScenarioSummary[];
  domain: Domain;
}) {
  const scheme = useColorScheme();
  const rows = summaries;
  const option = boxPlotOption(summaries, domain, scheme);

  if (rows.length === 0) {
    return <p className="text-sm text-text-muted">No scenarios in this block.</p>;
  }

  return (
    <div data-chart={`box-plots-${label}`} className="space-y-2">
      <p className="sr-only">{`${label}. ${rows.map(rowSummary).join(" ")}`}</p>

      <EChart
        option={option}
        ariaLabel={`${label} latency box plots`}
        height={Math.max(96, rows.length * 22 + 44)}
      />

      <details className="text-sm">
        <summary className="cursor-pointer text-xs text-text-secondary">
          Table of five-number summaries
        </summary>
        <ScrollRegion label={`${label} five-number summaries`}>
          <table className="min-w-[640px] border-collapse text-left text-sm">
            <caption className="sr-only">{`${label} latency five-number summaries`}</caption>
            <thead>
              <tr className="border-b border-border-default text-text-muted">
                <th scope="col" className="py-1.5 pr-4 font-medium">Scenario</th>
                <th scope="col" className="py-1.5 px-4 font-medium">Runs</th>
                <th scope="col" className="py-1.5 px-4 font-medium">Min</th>
                <th scope="col" className="py-1.5 px-4 font-medium">Q1</th>
                <th scope="col" className="py-1.5 px-4 font-medium">Median</th>
                <th scope="col" className="py-1.5 px-4 font-medium">Q3</th>
                <th scope="col" className="py-1.5 px-4 font-medium">Max</th>
                <th scope="col" className="py-1.5 pl-4 font-medium">Outliers</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-hairline font-mono tabular-nums">
              {rows.map((row) => (
                <tr
                  key={row.scenario}
                  data-scenario={row.scenario}
                  data-runs={row.runs}
                  data-min={row.latency_s ? String(row.latency_s.min) : ""}
                  data-q1={row.latency_s ? String(row.latency_s.q1) : ""}
                  data-median={row.latency_s ? String(row.latency_s.median) : ""}
                  data-q3={row.latency_s ? String(row.latency_s.q3) : ""}
                  data-max={row.latency_s ? String(row.latency_s.max) : ""}
                  data-outliers={row.outliers.join(",")}
                >
                  <th scope="row" className="py-1.5 pr-4 font-mono font-normal text-text-primary">
                    {row.scenario}
                  </th>
                  <td className="py-1.5 px-4 text-text-secondary">{row.runs}</td>
                  <td className="py-1.5 px-4 text-text-secondary">
                    {row.latency_s ? formatSeconds(row.latency_s.min) : "unknown"}
                  </td>
                  <td className="py-1.5 px-4 text-text-secondary">
                    {row.latency_s ? formatSeconds(row.latency_s.q1) : "unknown"}
                  </td>
                  <td className="py-1.5 px-4 text-text-secondary">
                    {row.latency_s ? formatSeconds(row.latency_s.median) : "unknown"}
                  </td>
                  <td className="py-1.5 px-4 text-text-secondary">
                    {row.latency_s ? formatSeconds(row.latency_s.q3) : "unknown"}
                  </td>
                  <td className="py-1.5 px-4 text-text-secondary">
                    {row.latency_s ? formatSeconds(row.latency_s.max) : "unknown"}
                  </td>
                  <td className="py-1.5 pl-4 text-text-secondary">
                    {row.outliers.length === 0
                      ? "none"
                      : row.outliers.map((value) => formatSeconds(value)).join(", ")}
                    {row.outliers_truncated && (
                      <span className="ml-1 font-sans text-text-muted">
                        (first 20 shown)
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </ScrollRegion>
      </details>
    </div>
  );
}
