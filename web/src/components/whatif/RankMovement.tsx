import React, { useMemo, useState } from "react";
import type { RankResponse } from "../../api/whatIfQueries";
import { formatCount } from "../../lib/format";
import { chartColors, type ChartColors } from "../../lib/tokens";
import { useColorScheme, type ColorScheme } from "../../lib/colorScheme";
import { EChart } from "../chart/EChart";
import {
  formatTooltip,
  standardTooltip,
  valueAxis,
} from "../chart/echarts";

type RankRow = RankResponse["leaderboard"][number];

export type RankMoveSeriesId = "moved" | "unchanged" | "reference";
export type Visibility = Record<RankMoveSeriesId, boolean>;

export const ALL_RANK_MOVE_SERIES_VISIBLE: Visibility = {
  moved: true,
  unchanged: true,
  reference: true,
};

const LEGEND: Array<{ id: RankMoveSeriesId; label: string }> = [
  { id: "moved", label: "Rank changed" },
  { id: "unchanged", label: "Rank unchanged" },
  { id: "reference", label: "No change line" },
];

export interface BuildRankMovementParams {
  rows: RankRow[];
  storedRanks: ReadonlyMap<string, number> | null;
  scheme: ColorScheme;
  colors: ChartColors;
  visible: Visibility;
}

/**
 * New rank against stored rank, both straight from the API. Only a row that the
 * stored leaderboard also ranks can be placed; nothing is interpolated.
 */
export function buildRankMovementOption({
  rows,
  storedRanks,
  scheme,
  colors,
  visible,
}: BuildRankMovementParams) {
  const points = rows.flatMap((row) => {
    const stored = storedRanks?.get(row.config_id);
    if (stored === undefined) return [];
    return [
      {
        value: [stored, row.rank],
        item: { config_id: row.config_id, stored, rank: row.rank },
        same: stored === row.rank,
      },
    ];
  });

  let maxRank = 1;
  for (const point of points) {
    maxRank = Math.max(maxRank, point.value[0]!, point.value[1]!);
  }

  const plotted = (same: boolean) =>
    points.filter((point) => point.same === same).map(({ value, item }) => ({
      value,
      item,
    }));

  const ticks = (value: number) => formatCount(value);

  return {
    animation: false,
    textStyle: { color: colors.text },
    grid: { top: 14, right: 18, bottom: 44, left: 4, containLabel: true },
    tooltip: standardTooltip(scheme, {
      formatter: (params: any) => {
        // An axis trigger hands the points at that axis value as an array.
        const items = (Array.isArray(params) ? params : [params])
          .map((param) => param?.data?.item)
          .filter(Boolean);
        if (items.length === 0) return "";
        return items.map((item: any) =>
          formatTooltip(item.config_id, [
            {
              name: "Stored rank",
              value: formatCount(item.stored),
              color: colors.incumbent,
            },
            {
              name: "New rank",
              value: formatCount(item.rank),
              color: colors.recommended,
            },
          ])
        );
      },
    }),
    xAxis: {
      ...valueAxis(scheme, ticks),
      name: "Stored rank",
      nameLocation: "middle",
      nameGap: 26,
      min: 1,
      max: maxRank,
      splitNumber: Math.min(5, maxRank - 1 || 1),
    },
    yAxis: {
      ...valueAxis(scheme, ticks),
      name: "New rank",
      nameLocation: "end",
      nameGap: 8,
      nameTextStyle: { align: "left", verticalAlign: "bottom" },
      min: 1,
      max: maxRank,
      splitNumber: Math.min(5, maxRank - 1 || 1),
      inverse: true,
    },
    series: [
      {
        id: "reference",
        name: "No change line",
        type: "line",
        silent: true,
        showSymbol: false,
        data: visible.reference
          ? [
              [1, 1],
              [maxRank, maxRank],
            ]
          : [],
        lineStyle: { width: 1.4, type: "dashed", color: colors.line },
        z: 1,
      },
      {
        id: "moved",
        name: "Rank changed",
        type: "scatter",
        data: visible.moved ? plotted(false) : [],
        symbolSize: 9,
        itemStyle: { color: colors.recommended },
        z: 4,
      },
      {
        id: "unchanged",
        name: "Rank unchanged",
        type: "scatter",
        data: visible.unchanged ? plotted(true) : [],
        symbolSize: 7,
        itemStyle: { color: colors.incumbent, opacity: 0.85 },
        z: 3,
      },
    ],
  };
}

export interface RankMovementChartProps {
  rows: RankRow[];
  storedRanks: ReadonlyMap<string, number> | null;
}

function RankMovementChart({ rows, storedRanks }: RankMovementChartProps) {
  const scheme = useColorScheme();
  const colors = useMemo(() => chartColors(scheme), [scheme]);
  const [visible, setVisible] = useState<Visibility>(ALL_RANK_MOVE_SERIES_VISIBLE);

  const placed = rows.filter(
    (row) => storedRanks?.get(row.config_id) !== undefined
  ).length;

  const option = useMemo(
    () => buildRankMovementOption({ rows, storedRanks, scheme, colors, visible }),
    [rows, storedRanks, scheme, colors, visible]
  );

  if (storedRanks === null) {
    return (
      <p className="text-xs text-text-muted">
        The stored leaderboard did not load, so no stored rank is available to
        compare.
      </p>
    );
  }

  if (placed === 0) {
    return (
      <p className="text-xs text-text-muted">
        No re-ranked configuration appears in the stored leaderboard.
      </p>
    );
  }

  return (
    <div>
      <div
        role="group"
        aria-label="Rank movement legend"
        className="mb-2 flex flex-wrap items-center gap-1"
      >
        {LEGEND.map((item) => (
          <button
            key={item.id}
            type="button"
            aria-pressed={visible[item.id]}
            onClick={() =>
              setVisible((current) => ({
                ...current,
                [item.id]: !current[item.id],
              }))
            }
            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-sm px-2 text-xs text-text-secondary transition-colors duration-150 hover:bg-surface-raised hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring md:min-h-7"
          >
            <span
              aria-hidden="true"
              className="inline-flex h-[11px] w-[11px] shrink-0 items-center justify-center rounded-[3px]"
              style={{
                backgroundColor:
                  item.id === "moved"
                    ? colors.recommended
                    : item.id === "unchanged"
                      ? colors.incumbent
                      : "transparent",
                borderColor: item.id === "reference" ? colors.line : undefined,
                borderStyle: item.id === "reference" ? "dashed" : undefined,
                borderWidth: item.id === "reference" ? 1 : undefined,
                opacity: visible[item.id] ? 1 : 0.4,
              }}
            />
            <span className={visible[item.id] ? undefined : "line-through"}>
              {item.label}
            </span>
          </button>
        ))}
      </div>
      <EChart
        option={option}
        ariaLabel={`New rank against stored rank for ${placed} configurations. Points above the dashed line moved up.`}
        height={300}
      />
      <p className="mt-2 text-2xs text-text-muted">
        {placed} of {rows.length} re-ranked rows also appear in the stored
        leaderboard. A point above the dashed line moved up.
      </p>
    </div>
  );
}

export function RankMovementSection({
  rows,
  storedRanks,
}: RankMovementChartProps) {
  return (
    <div>
      <p className="mb-2 text-xs text-text-muted">
        New rank against the stored rank; both numbers come from the API.
      </p>
      <RankMovementChart rows={rows} storedRanks={storedRanks} />
    </div>
  );
}
