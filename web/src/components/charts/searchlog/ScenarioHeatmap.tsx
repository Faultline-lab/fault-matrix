import React from "react";
import { Link } from "react-router";
import type { components } from "../../../api/schema";
import { formatRate } from "../../../lib/format";
import { cn } from "../../../lib/cn";
import { chartColors, DESIGN_TOKENS } from "../../../lib/tokens";
import { useColorScheme, type ColorScheme } from "../../../lib/colorScheme";
import { EChart } from "../../chart/EChart";
import { echarts, formatTooltip, standardTooltip } from "../../chart/echarts";
import { HeatmapChart } from "echarts/charts";
import { VisualMapComponent } from "echarts/components";
import { ScrollRegion } from "../../ui/scroll-region";
import {
  heatmapDetail,
  heatmapFill,
  heatmapMix,
  HEATMAP_MAX_MIX,
  HEATMAP_MIN_MIX,
  NO_RUN_TOOLTIP,
} from "./builders";

// The foundation chart module registers the series it bundles; the heatmap and
// its colour scale are only needed here, so register them alongside the shared
// ECharts instance.
echarts.use([HeatmapChart, VisualMapComponent]);

type ScenarioMatrixPage = components["schemas"]["ScenarioMatrixPage"];

/** The hatch marks an API cell with no success rate; border-strong is >= 3:1. */
const NO_CELL_HATCH = {
  backgroundImage:
    "repeating-linear-gradient(45deg, var(--color-border-strong) 0 2px, transparent 2px 6px)",
};

const RAMP = `linear-gradient(to right, color-mix(in srgb, var(--color-chart-recommended) ${HEATMAP_MIN_MIX}%, var(--color-surface)), color-mix(in srgb, var(--color-chart-recommended) ${HEATMAP_MAX_MIX}%, var(--color-surface)))`;

/** `pct` percent of `ink` mixed into `surface`, as the fill ramp's end stops. */
function mixHex(surface: string, ink: string, pct: number): string {
  const channels = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  const base = channels(surface);
  const top = channels(ink);
  return `#${base
    .map((value, index) =>
      Math.round(value + (top[index]! - value) * (pct / 100))
        .toString(16)
        .padStart(2, "0")
    )
    .join("")}`;
}

/**
 * The ECharts option: one cell per configuration × scenario, coloured by the
 * API's success rate. Values are the API's rates unchanged (0..100%); a cell
 * with a null rate and a cell the API does not return are separate series so
 * the chart keeps the same "unknown" / "no run" distinction as the table.
 */
export function scenarioHeatmapOption(
  page: ScenarioMatrixPage,
  scheme: ColorScheme
): any {
  const colors = chartColors(scheme);
  const tokens = DESIGN_TOKENS[scheme];

  const cells = page.items.flatMap((row, rowIndex) =>
    page.scenarios.map((scenario, colIndex) => {
      const cell = row.cells[scenario];
      const missing = cell === undefined;
      const rate = cell?.success_rate ?? null;
      const text = missing ? "no run" : rate === null ? "unknown" : formatRate(rate);
      return {
        value: [colIndex, rowIndex, rate],
        cell,
        notRun: missing,
        title: `${row.config_id} · ${scenario}`,
        detail: cell ? heatmapDetail(cell) : NO_RUN_TOOLTIP,
        labelText: cell && cell.errors > 0 ? `${text} !` : text,
      };
    })
  );

  const label = {
    show: true,
    fontSize: 9,
    fontFamily: '"Cascadia Mono", "SFMono-Regular", Consolas, monospace',
    color: colors.tooltipText,
    formatter: (params: any) => params?.data?.labelText ?? "",
  };

  // ECharts draws no heatmap cell or label for a null value, and a second
  // heatmap series would need its own visualMap. The cells without a numeric
  // rate are one custom series instead: a rect sized to the category band, with
  // the same label, a neutral fill, a solid border for "unknown" and a dashed
  // one for "no run".
  const blanks = cells.filter((cell) => cell.value[2] === null);
  const blankCell = (params: any, api: any) => {
    const item = blanks[params.dataIndex];
    const point = api.coord([api.value(0), api.value(1)]);
    const [width, height] = api.size([1, 1]);
    const missing = Boolean(item?.notRun);
    return {
      type: "group",
      children: [
        {
          type: "rect",
          shape: {
            x: point[0] - width / 2,
            y: point[1] - height / 2,
            width,
            height,
          },
          style: {
            fill: missing ? "transparent" : tokens.soft,
            stroke: colors.line,
            lineWidth: 1,
            lineDash: missing ? [4, 3] : undefined,
          },
        },
        {
          type: "text",
          style: {
            x: point[0],
            y: point[1],
            text: String(item?.labelText ?? ""),
            fill: colors.tooltipText,
            font: '9px "Cascadia Mono", "SFMono-Regular", Consolas, monospace',
            align: "center",
            verticalAlign: "middle",
          },
        },
      ],
    };
  };

  return {
    animation: false,
    grid: { left: 8, right: 16, top: 8, bottom: 8, containLabel: true },
    tooltip: standardTooltip(scheme, {
      trigger: "item",
      formatter: (params: any) => {
        const data = params?.data;
        if (!data) return "";
        return formatTooltip(data.title, [
          {
            name: "Outcome",
            value: data.detail,
            color: data.cell ? colors.recommended : colors.other,
          },
        ]);
      },
    }),
    xAxis: {
      type: "category",
      data: page.scenarios,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: {
        color: colors.text,
        fontSize: 9,
        interval: 0,
        rotate: 35,
      },
    },
    yAxis: {
      type: "category",
      inverse: true,
      data: page.items.map((row) => row.config_id),
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: {
        color: colors.text,
        fontSize: 9,
        width: 96,
        overflow: "truncate",
      },
    },
    visualMap: {
      show: false,
      seriesIndex: 0,
      dimension: 2,
      min: 0,
      max: 1,
      inRange: {
        color: [
          mixHex(tokens.surface, colors.recommended, HEATMAP_MIN_MIX),
          mixHex(tokens.surface, colors.recommended, HEATMAP_MAX_MIX),
        ],
      },
    },
    series: [
      {
        id: "rates",
        name: "Success rate",
        type: "heatmap",
        data: cells.filter((cell) => cell.value[2] !== null),
        label,
      },
      {
        id: "no-rate",
        name: "No success rate",
        type: "custom",
        coordinateSystem: "cartesian2d",
        encode: { x: 0, y: 1 },
        data: blanks,
        renderItem: blankCell,
      },
    ],
  };
}

/**
 * Chart A8b/8a: configurations × scenarios outcome grid as an ECharts heatmap
 * (fm-light/fm-dark). The table below is the accessible alternative: it keeps
 * the same values, the roving arrow-key navigation and the exact per-cell
 * "unknown" / "no run" / runner-error marks.
 */
export function ScenarioHeatmap({ page }: { page: ScenarioMatrixPage }) {
  const scheme = useColorScheme();
  const [detail, setDetail] = React.useState<string | null>(null);
  const tableRef = React.useRef<HTMLTableElement>(null);
  const { scenarios, items } = page;
  const option = React.useMemo(
    () => scenarioHeatmapOption(page, scheme),
    [page, scheme]
  );

  if (items.length === 0) {
    return <p className="text-sm text-text-muted">No configurations in this phase.</p>;
  }
  if (scenarios.length === 0) {
    return <p className="text-sm text-text-muted">No scenarios in this phase.</p>;
  }

  const summary = `Scenario outcomes: the configurations on this page in the API's order, across every scenario the API returns. Each cell is the success rate; focus or hover a cell for its run counts.`;

  const focusCell = (row: number, col: number) => {
    tableRef.current
      ?.querySelector<HTMLElement>(`[data-cell="${row}-${col}"]`)
      ?.focus();
  };

  const onCellKeyDown = (
    event: React.KeyboardEvent<HTMLTableCellElement>,
    row: number,
    col: number
  ) => {
    const deltas: Record<string, [number, number]> = {
      ArrowLeft: [0, -1],
      ArrowRight: [0, 1],
      ArrowUp: [-1, 0],
      ArrowDown: [1, 0],
    };
    const delta = deltas[event.key];
    if (!delta) return;
    event.preventDefault();
    focusCell(
      Math.min(items.length - 1, Math.max(0, row + delta[0])),
      Math.min(scenarios.length - 1, Math.max(0, col + delta[1]))
    );
  };

  return (
    <div data-chart="scenario-heatmap" className="space-y-3">
      <p className="sr-only">{summary}</p>
      <p className="text-2xs text-text-muted">
        The table scrolls horizontally to show every scenario the API returns.
      </p>

      <EChart
        option={option}
        ariaLabel="Scenario outcome heatmap: success rate per configuration and scenario"
        height={Math.max(120, items.length * 24 + 80)}
      />

      <details className="rounded-[10px] border border-border-hairline bg-surface px-4 py-2.5 text-sm">
        <summary className="cursor-pointer text-xs font-medium text-text-secondary hover:text-text-primary">
          Table of scenario outcomes
        </summary>
        <div className="mt-2 overflow-hidden rounded-[10px] border border-border-hairline bg-surface shadow-xs">
          <ScrollRegion label="Scenario outcome heatmap">
            <table
              ref={tableRef}
              className="w-full border-collapse text-center text-2xs"
            >
              <caption className="sr-only">
                Scenario outcome heatmap: success rate per configuration and scenario
              </caption>
              <thead>
                <tr>
                  <th
                    scope="col"
                    className="sticky left-0 z-[1] border-b border-border-hairline bg-surface-raised px-3 py-2 text-left text-[9px] font-semibold uppercase tracking-[0.075em] text-text-secondary"
                  >
                    Configuration
                  </th>
                  {scenarios.map((scenario) => (
                    <th
                      key={scenario}
                      scope="col"
                      className="border-b border-l border-border-hairline bg-surface-raised px-1.5 py-2 font-mono text-[10px] font-normal text-text-muted"
                    >
                      <span className="block whitespace-nowrap" title={scenario}>
                        {scenario}
                      </span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {items.map((row, rowIndex) => (
                  <tr key={row.config_id}>
                    <th
                      scope="row"
                      className="sticky left-0 z-[1] border-b border-border-hairline bg-surface px-3 py-1.5 text-left font-mono font-normal"
                    >
                      <Link
                        to={`/config/${encodeURIComponent(row.config_id)}`}
                        className="text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring rounded-xs"
                      >
                        {row.config_id}
                      </Link>
                    </th>
                    {scenarios.map((scenario, colIndex) => {
                      const cell = row.cells[scenario];
                      const missing = cell === undefined;
                      const cellDetail = cell ? heatmapDetail(cell) : NO_RUN_TOOLTIP;
                      const mix = missing
                        ? null
                        : heatmapMix(heatmapFill(cell.success_rate));
                      return (
                        <td
                          key={scenario}
                          data-cell={`${rowIndex}-${colIndex}`}
                          data-not-run={missing ? "true" : undefined}
                          data-rate={
                            cell && cell.success_rate !== null
                              ? String(cell.success_rate)
                              : ""
                          }
                          data-runs={cell ? String(cell.runs) : ""}
                          data-errors={cell ? String(cell.errors) : ""}
                          tabIndex={rowIndex === 0 && colIndex === 0 ? 0 : -1}
                          title={cellDetail}
                          aria-label={`${row.config_id}, ${scenario}: ${cellDetail}`}
                          onFocus={() =>
                            setDetail(`${row.config_id} · ${scenario}: ${cellDetail}`)
                          }
                          onMouseEnter={() =>
                            setDetail(`${row.config_id} · ${scenario}: ${cellDetail}`)
                          }
                          onKeyDown={(event) =>
                            onCellKeyDown(event, rowIndex, colIndex)
                          }
                          className={cn(
                            "border-b border-l border-border-default px-1.5 py-1.5 font-mono tabular-nums text-text-primary",
                            missing && "border-dashed",
                            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-focus-ring"
                          )}
                          style={
                            missing
                              ? undefined
                              : mix === null
                                ? NO_CELL_HATCH
                                : {
                                    backgroundColor: `color-mix(in srgb, var(--color-chart-recommended) ${mix}%, var(--color-surface))`,
                                  }
                          }
                        >
                          {missing ? (
                            <span className="italic text-text-muted">no run</span>
                          ) : cell.success_rate !== null ? (
                            formatRate(cell.success_rate)
                          ) : (
                            <span className="italic text-text-muted">unknown</span>
                          )}
                          {cell && cell.errors > 0 && (
                            <span
                              aria-hidden="true"
                              title="runner errors on this scenario"
                              className="ml-0.5 font-bold text-status-provisional-text"
                            >
                              !
                            </span>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </ScrollRegion>
        </div>
      </details>

      <p aria-live="polite" className="min-h-4 font-mono text-2xs text-text-muted">
        {detail ?? "Focus or hover a cell for its run counts."}
      </p>

      <div
        data-chart-legend="scenario-heatmap"
        className="flex flex-wrap items-start gap-x-5 gap-y-2 text-2xs text-text-muted"
      >
        <div>
          <div
            aria-hidden="true"
            className="h-2.5 w-32 rounded-xs border border-border-default"
            style={{ backgroundImage: RAMP }}
          />
          <div className="mt-1 flex w-32 justify-between font-mono tabular-nums">
            <span>0%</span>
            <span>50%</span>
            <span>100%</span>
          </div>
        </div>
        <span className="flex items-center gap-1.5">
          <span
            aria-hidden="true"
            className="inline-block h-3 w-4 rounded-xs border border-border-default"
            style={NO_CELL_HATCH}
          />
          no success rate (unknown)
        </span>
        <span className="flex items-center gap-1.5">
          <span
            aria-hidden="true"
            className="inline-block h-3 w-4 rounded-xs border border-dashed border-border-default"
          />
          no run (not in the response)
        </span>
        <span className="flex items-center gap-1.5">
          <span aria-hidden="true" className="font-bold text-status-provisional-text">!</span>
          runner errors
        </span>
        <span className="max-w-md">
          Fill is the success rate from 0% to 100%; focus or hover a cell for its run counts.
        </span>
      </div>
    </div>
  );
}
