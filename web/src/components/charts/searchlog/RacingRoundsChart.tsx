import React, { useMemo } from "react";
import type { components } from "../../../api/schema";
import { formatCount } from "../../../lib/format";
import { EChart } from "../../chart/EChart";
import {
  categoryAxis,
  formatTooltip,
  standardTooltip,
  valueAxis,
} from "../../chart/echarts";
import { chartColors, DESIGN_TOKENS } from "../../../lib/tokens";
import { useColorScheme } from "../../../lib/colorScheme";
import { racingRows, racingSummary } from "./builders";

type RacingRound = components["schemas"]["RacingRound"];

/**
 * Chart B5 (ECharts): survivors per racing round as a step line, with each
 * round's eliminations marked above the surviving count, paired with the
 * accessible table below.
 */
export function RacingRoundsChart({ rounds }: { rounds: RacingRound[] | null }) {
  const scheme = useColorScheme();
  const colors = useMemo(() => chartColors(scheme), [scheme]);
  const tokens = DESIGN_TOKENS[scheme];
  const data = useMemo(() => racingRows(rounds), [rounds]);
  const summary = useMemo(() => racingSummary(data), [data]);

  const reasonPalette = useMemo(
    () => [tokens.loss, tokens.riskLine, colors.incumbent, colors.other],
    [tokens.loss, tokens.riskLine, colors.incumbent, colors.other]
  );

  const reasons = useMemo(() => {
    const list: string[] = [];
    for (const row of data.rows) {
      for (const item of row.eliminated) {
        if (!list.includes(item.reason)) list.push(item.reason);
      }
    }
    return list;
  }, [data.rows]);

  const chartOption = useMemo(() => {
    if (data.rows.length === 0) return null;

    const maxCount = Math.max(
      ...data.rows.map((r) => Math.max(r.aliveBefore, r.aliveAfter)),
      1
    );

    const series: any[] = [];

    if (reasons.length > 0) {
      series.push({
        id: "eliminated-base",
        type: "bar",
        stack: "eliminated",
        silent: true,
        tooltip: { show: false },
        barMaxWidth: 26,
        itemStyle: { color: "transparent" },
        data: data.rows.map((r) => (r.eliminated.length > 0 ? r.aliveAfter : 0)),
      });

      reasons.forEach((reason, idx) => {
        const color = reasonPalette[idx % reasonPalette.length]!;
        series.push({
          id: `elim-${reason}`,
          name: reason,
          type: "bar",
          stack: "eliminated",
          barMaxWidth: 26,
          itemStyle: {
            color,
            borderRadius: idx === reasons.length - 1 ? [3, 3, 0, 0] : 0,
          },
          label: {
            show: true,
            position: "top",
            fontSize: 10,
            color,
            formatter: (p: any) =>
              p.value > 0 ? `-${formatCount(p.value)}` : "",
          },
          data: data.rows.map((r) => {
            const match = r.eliminated.find((e) => e.reason === reason);
            return match ? match.count : 0;
          }),
        });
      });
    }

    series.push({
      id: "alive-after",
      name: "Alive after round",
      type: "line",
      step: "end",
      symbol: "circle",
      symbolSize: 7,
      z: 5,
      lineStyle: { width: 2, color: colors.recommended },
      itemStyle: { color: colors.recommended },
      data: data.rows.map((r) => r.aliveAfter),
      label: {
        show: true,
        position: "bottom",
        distance: 6,
        fontSize: 10,
        fontFamily: '"Cascadia Mono", "SFMono-Regular", Consolas, monospace',
        color: colors.recommended,
        formatter: (p: any) => formatCount(p.value),
      },
    });

    return {
      animation: false,
      grid: { left: 44, right: 20, top: 26, bottom: 28 },
      tooltip: standardTooltip(scheme, {
        trigger: "axis",
        formatter: (params: any) => {
          const list = Array.isArray(params) ? params : [params];
          const idx = list[0]?.dataIndex ?? 0;
          const row = data.rows[idx];
          if (!row) return "";
          const tipRows = [
            {
              name: "Scenarios so far",
              value: formatCount(row.scenariosSoFar),
            },
            {
              name: "Alive before",
              value: formatCount(row.aliveBefore),
            },
            {
              name: "Alive after",
              value: formatCount(row.aliveAfter),
              color: colors.recommended,
            },
          ];
          if (row.eliminated.length > 0) {
            for (const item of row.eliminated) {
              const rIdx = reasons.indexOf(item.reason);
              tipRows.push({
                name: item.reason,
                value: `-${formatCount(item.count)}`,
                color: reasonPalette[rIdx % reasonPalette.length],
              });
            }
          } else {
            tipRows.push({
              name: "Eliminated",
              value: "none",
            });
          }
          return formatTooltip(`Round ${row.round}`, tipRows);
        },
      }),
      xAxis: categoryAxis(
        scheme,
        data.rows.map((r) => `R${r.round} (${formatCount(r.scenariosSoFar)} sc.)`),
        { boundaryGap: true }
      ),
      yAxis: valueAxis(scheme, (v) => formatCount(v), {
        min: 0,
        max: Math.ceil(maxCount * 1.2),
        minInterval: 1,
      }),
      series,
    };
  }, [data.rows, reasons, reasonPalette, colors, scheme]);

  if (data.rows.length === 0) {
    return <p className="text-sm text-text-muted">{summary}</p>;
  }

  return (
    <div data-chart="racing-rounds" className="space-y-3">
      <p className="sr-only">{summary}</p>

      <div className="rounded-[10px] border border-border-hairline bg-surface p-4 shadow-xs space-y-2">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-2xs text-text-muted">
          <span className="inline-flex items-center gap-1.5">
            <span
              aria-hidden="true"
              className="inline-block h-2 w-2 rounded-full"
              style={{ backgroundColor: colors.recommended }}
            />
            Alive after round
          </span>
          {reasons.map((reason, index) => (
            <span key={reason} className="inline-flex items-center gap-1.5">
              <span
                aria-hidden="true"
                className="inline-block h-2 w-2 rounded-xs"
                style={{
                  backgroundColor: reasonPalette[index % reasonPalette.length],
                }}
              />
              {reason}
            </span>
          ))}
        </div>

        {chartOption && (
          <EChart
            option={chartOption}
            ariaLabel="Racing rounds alive configurations and eliminations"
            height={190}
          />
        )}
      </div>

      <div className="overflow-hidden rounded-[10px] border border-border-hairline bg-surface shadow-xs">
        <table className="w-full border-collapse text-left text-sm">
          <caption className="sr-only">Racing survivors per round</caption>
          <thead>
            <tr className="border-b border-border-hairline bg-surface-raised text-[9px] font-semibold uppercase tracking-[0.075em] text-text-secondary">
              <th scope="col" className="px-4 py-2">Round</th>
              <th scope="col" className="px-4 py-2">Scenarios so far</th>
              <th scope="col" className="px-4 py-2">Alive before</th>
              <th scope="col" className="px-4 py-2">Eliminated</th>
              <th scope="col" className="px-4 py-2">Alive after</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border-hairline font-mono tabular-nums text-xs">
            {data.rows.map((row) => (
              <tr
                key={row.round}
                data-round={row.round}
                data-alive-before={row.aliveBefore}
                data-alive-after={row.aliveAfter}
                className="h-[44px] hover:bg-surface-raised"
              >
                <th scope="row" className="px-4 py-2 font-mono font-semibold text-text-primary">
                  {row.round}
                </th>
                <td className="px-4 py-2 text-text-secondary">{formatCount(row.scenariosSoFar)}</td>
                <td className="px-4 py-2 text-text-secondary">{formatCount(row.aliveBefore)}</td>
                <td className="px-4 py-2 text-text-secondary">
                  {row.eliminated.length > 0
                    ? row.eliminated
                        .map((item) => `${item.reason} ${formatCount(item.count)}`)
                        .join(", ")
                    : "none"}
                </td>
                <td className="px-4 py-2 font-semibold text-text-primary">{formatCount(row.aliveAfter)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
