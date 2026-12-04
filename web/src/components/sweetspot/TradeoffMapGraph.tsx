import React, { useMemo, useState } from "react";
import { frontier } from "../../lib/sweetspot";
import type { SetupOut } from "./types";
import {
  formatCompactAxisMoney,
  formatCurrencyValue,
  formatExactCurrency,
  formatModelName,
  formatPct,
  formatSetupOptions,
  INR_PER_USD,
  prefersReducedMotion,
} from "./format";
import { sweetSpotPalette } from "./colors";
import { useColorScheme } from "../../lib/colorScheme";
import { EChart } from "../chart/EChart";
import { exportChartImage } from "./exportUtils";
import { SectionHeader } from "../ui/SectionHeader";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../ui/tabs";
import { cn } from "../../lib/cn";

interface TradeoffMapGraphProps {
  setups: SetupOut[];
  sweetSpot: SetupOut | null;
  currency: "USD" | "INR";
  rankById: Map<string, number>;
}

type TradeSeriesKey = "eligible" | "excluded" | "frontier" | "sweetSpot";

const EXCLUDED_CROSS_SYMBOL =
  "path://M-7,-5 L-5,-7 L0,-2 L5,-7 L7,-5 L2,0 L7,5 L5,7 L0,2 L-5,7 L-7,5 L-2,0 Z";

function createTradeTooltipNode(
  row: SetupOut,
  rank: number | undefined,
  currency: "USD" | "INR",
  rate: number,
  palette: ReturnType<typeof sweetSpotPalette>
): HTMLElement {
  const box = document.createElement("div");
  box.style.minWidth = "150px";
  box.style.fontSize = "11px";
  box.style.lineHeight = "1.6";

  const title = document.createElement("strong");
  title.style.display = "block";
  title.style.color = palette.ink;
  title.textContent = `${rank != null ? `#${rank} ` : ""}${formatModelName(row.options, row.configId)}`;
  box.appendChild(title);

  const sub = document.createElement("div");
  sub.style.fontSize = "10px";
  sub.style.color = palette.faint;
  sub.textContent = formatSetupOptions(row.options, row.configId);
  box.appendChild(sub);

  const lines: Array<[string, string, string]> = [
    ["Running", formatCurrencyValue(row.runningCost * rate, currency), palette.blue],
    ["Poor quality", formatCurrencyValue(row.poorQualityCost * rate, currency), palette.loss],
    ["Total", formatCurrencyValue(row.totalCost * rate, currency), palette.goodLine],
    ["Net value", formatCurrencyValue(row.netValue * rate, currency), palette.good],
    ["Correctness", formatPct(row.correctness, 2), palette.muted],
    ["p95 latency", row.latencyP95 != null ? `${row.latencyP95.toFixed(2)} s` : "unknown", palette.muted],
  ];

  for (const [label, value, color] of lines) {
    const r = document.createElement("div");
    r.style.display = "flex";
    r.style.alignItems = "center";
    r.style.gap = "6px";
    r.style.marginTop = "2px";

    const dot = document.createElement("span");
    dot.style.width = "6px";
    dot.style.height = "6px";
    dot.style.borderRadius = "50%";
    dot.style.backgroundColor = color;
    dot.style.flexShrink = "0";
    r.appendChild(dot);

    const k = document.createElement("span");
    k.textContent = label;
    r.appendChild(k);

    const v = document.createElement("strong");
    v.style.marginLeft = "auto";
    v.style.paddingLeft = "12px";
    v.style.fontVariantNumeric = "tabular-nums";
    v.textContent = value;
    r.appendChild(v);

    box.appendChild(r);
  }

  if (row.excludedBy.length > 0) {
    const excl = document.createElement("div");
    excl.style.fontSize = "10px";
    excl.style.color = palette.loss;
    excl.style.marginTop = "4px";
    excl.textContent = row.excludedBy.join(" · ");
    box.appendChild(excl);
  }

  return box;
}

export function TradeoffMapGraph({
  setups,
  sweetSpot,
  currency,
  rankById,
}: TradeoffMapGraphProps) {
  const [viewMode, setViewMode] = useState<"chart" | "table">("chart");
  const [visible, setVisible] = useState<Record<TradeSeriesKey, boolean>>({
    eligible: true,
    excluded: true,
    frontier: true,
    sweetSpot: true,
  });

  const scheme = useColorScheme();
  const palette = useMemo(() => sweetSpotPalette(scheme), [scheme]);
  const themeName = scheme === "dark" ? "fm-dark" : "fm-light";
  const rate = currency === "INR" ? INR_PER_USD : 1;
  const currencySymbol = currency === "INR" ? "₹" : "$";

  const eligible = useMemo(() => setups.filter((s) => !s.excluded), [setups]);
  const excluded = useMemo(() => setups.filter((s) => s.excluded), [setups]);

  // Prototype frontier: nondominated eligible points in (runningCost, correctness)
  const runningFrontierSet = useMemo(() => {
    const ids = frontier(
      eligible.map((s) => ({
        id: s.configId,
        cost: s.runningCost,
        quality: s.correctness ?? 0,
      }))
    );
    return new Set(ids);
  }, [eligible]);

  const frontierRows = useMemo(
    () =>
      eligible
        .filter((s) => runningFrontierSet.has(s.configId))
        .sort(
          (a, b) =>
            a.runningCost - b.runningCost ||
            (a.correctness ?? 0) - (b.correctness ?? 0)
        ),
    [eligible, runningFrontierSet]
  );

  const legendItems: Array<{ key: TradeSeriesKey; label: string; color: string }> = [
    { key: "eligible", label: "Eligible", color: palette.blue },
    { key: "excluded", label: "Excluded", color: palette.loss },
    { key: "frontier", label: "Frontier", color: palette.goodLine },
    { key: "sweetSpot", label: "Sweet spot", color: palette.good },
  ];

  const option = useMemo(() => {
    const reduced = prefersReducedMotion();
    const minCorr = setups.length > 0 ? Math.min(...setups.map((s) => s.correctness ?? 0)) : 0;
    const yMin = Math.max(0, Math.floor(minCorr * 100) - 1);

    const toPoint = (row: SetupOut) => ({
      value: [row.runningCost * rate, (row.correctness ?? 0) * 100, row.latencyP95 ?? 1],
      row,
    });

    const bubbleSize = (val: number[]) =>
      Math.max(7, Math.sqrt(Math.max(0, val[2] ?? 1)) * 3.1);

    const eligibleOthers = eligible.filter((s) => s.configId !== sweetSpot?.configId);
    const maxRunningCost = setups.reduce((m, s) => Math.max(m, s.runningCost), 0);
    const isNearLeftEdge =
      sweetSpot != null && maxRunningCost > 0 && sweetSpot.runningCost <= maxRunningCost * 0.12;
    const labelOffset: [number, number] = isNearLeftEdge ? [10, 0] : [-6, 0];

    return {
      animation: !reduced,
      animationDuration: 280,
      animationDurationUpdate: 150,
      grid: { left: 48, right: 20, top: 28, bottom: 42 },
      xAxis: {
        type: "value",
        min: 0,
        name: `Monthly running cost (${currency})`,
        nameLocation: "middle",
        nameGap: 26,
        nameTextStyle: { fontSize: 10, color: palette.faint },
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          fontSize: 10,
          color: palette.faint,
          hideOverlap: true,
          formatter: (v: number) => formatCompactAxisMoney(v, currency),
        },
        splitNumber: 4,
        splitLine: { show: false },
        axisPointer: {
          label: {
            formatter: (p: { value: number }) => formatCompactAxisMoney(p.value, currency),
          },
        },
      },
      yAxis: {
        type: "value",
        min: yMin < 100 ? yMin : 99,
        max: 100,
        splitNumber: 4,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          fontSize: 10,
          color: palette.faint,
          hideOverlap: true,
          formatter: (v: number) => `${v.toFixed(1).replace(/\.0$/, "")}%`,
        },
        splitLine: {
          show: true,
          lineStyle: { type: "dashed", color: palette.grid },
        },
        axisPointer: {
          label: { formatter: (p: { value: number }) => `${p.value.toFixed(1)}%` },
        },
      },
      tooltip: {
        trigger: "item",
        confine: true,
        transitionDuration: reduced ? 0 : 0.15,
        backgroundColor: palette.surface,
        borderColor: palette.line,
        padding: [8, 10],
        textStyle: { color: palette.ink, fontSize: 11 },
        formatter: (params: { data?: { row?: SetupOut } }) => {
          const row = params?.data?.row;
          if (!row) return document.createElement("div");
          return createTradeTooltipNode(
            row,
            rankById.get(row.configId),
            currency,
            rate,
            palette
          );
        },
      },
      axisPointer: {
        show: true,
        type: "cross",
        label: { backgroundColor: palette.muted, color: palette.surface, fontSize: 10 },
        crossStyle: { color: palette.faint, type: "dashed" },
        lineStyle: { color: palette.faint, type: "dashed" },
      },
      series: [
        {
          type: "scatter",
          name: "Eligible",
          data: visible.eligible ? eligibleOthers.map(toPoint) : [],
          symbol: "circle",
          symbolSize: bubbleSize,
          itemStyle: {
            color: palette.blue,
            borderColor: palette.surface,
            borderWidth: 1,
            opacity: 0.9,
          },
        },
        {
          type: "scatter",
          name: "Excluded",
          data: visible.excluded ? excluded.map(toPoint) : [],
          symbol: EXCLUDED_CROSS_SYMBOL,
          symbolSize: bubbleSize,
          itemStyle: {
            color: palette.loss,
            borderColor: palette.surface,
            borderWidth: 1,
            opacity: 0.9,
          },
        },
        {
          type: "line",
          name: "Frontier",
          data: visible.frontier ? frontierRows.map(toPoint) : [],
          symbol: "none",
          silent: true,
          lineStyle: { type: "dashed", color: palette.goodLine, width: 2 },
          z: 1,
        },
        {
          type: "scatter",
          name: "Sweet spot",
          data: visible.sweetSpot && sweetSpot ? [toPoint(sweetSpot)] : [],
          symbol: "diamond",
          symbolSize: bubbleSize,
          itemStyle: {
            color: palette.good,
            borderColor: palette.surface,
            borderWidth: 1.5,
            opacity: 0.95,
          },
          z: 5,
          label: {
            show: true,
            position: "top",
            distance: 10,
            offset: labelOffset,
            formatter: "Sweet spot",
            fontSize: 10,
            color: palette.good,
            backgroundColor: palette.goodSoft,
            padding: [2, 5],
            borderRadius: 3,
          },
          labelLayout: { hideOverlap: true },
        },
      ],
    };
  }, [setups, eligible, excluded, frontierRows, sweetSpot, visible, currency, rate, palette, rankById]);

  const ariaLabel = `Monthly running cost versus observed correctness. Bubble area represents p95 latency. ${eligible.length} eligible, ${excluded.length} excluded.`;

  return (
    <Tabs
      value={viewMode}
      onValueChange={(next) => setViewMode(next as "chart" | "table")}
      data-testid="tradeoff-map-container"
      className="min-w-0 overflow-hidden rounded-[10px] border border-border-hairline bg-surface px-5 pt-[18px] pb-3 shadow-xs"
    >
      <SectionHeader
        eyebrow="Operating envelope"
        title="Trade-off map"
        className="mb-0"
        actions={
          <div className="flex items-center gap-2.5">
            <span className="font-mono text-[10px] text-text-muted">
              Size ∝ p95 latency
            </span>
            <TabsList
              variant="segmented"
              aria-label="Trade-off map view toggle"
            >
              <TabsTrigger variant="segmented" value="chart">
                Chart
              </TabsTrigger>
              <TabsTrigger variant="segmented" value="table">
                Table
              </TabsTrigger>
            </TabsList>
            <button
              type="button"
              aria-label="Export Graph 2 as SVG"
              onClick={() =>
                exportChartImage(
                  option,
                  themeName,
                  "svg",
                  "sweet-spot-tradeoff-map.svg"
                )
              }
              className="inline-flex h-[26px] items-center rounded-[5px] border border-border-hairline bg-surface px-2 text-[10px] font-semibold text-text-secondary transition-colors duration-150 hover:bg-surface-raised hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring cursor-pointer"
            >
              SVG
            </button>
            <button
              type="button"
              aria-label="Export Graph 2 as PNG"
              onClick={() =>
                exportChartImage(
                  option,
                  themeName,
                  "png",
                  "sweet-spot-tradeoff-map.png"
                )
              }
              className="inline-flex h-[26px] items-center rounded-[5px] border border-border-hairline bg-surface px-2 text-[10px] font-semibold text-text-secondary transition-colors duration-150 hover:bg-surface-raised hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring cursor-pointer"
            >
              PNG
            </button>
          </div>
        }
      />

      <TabsContent
        value="chart"
        forceMount
        hidden={viewMode !== "chart"}
        tabIndex={viewMode === "chart" ? 0 : -1}
        className={viewMode !== "chart" ? "hidden" : undefined}
      >
        <div
          role="group"
          aria-label="Trade-off map legend"
          className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1.5"
        >
          {legendItems.map((item) => {
            const active = visible[item.key];
            return (
              <button
                key={item.key}
                type="button"
                aria-pressed={active}
                onClick={() =>
                  setVisible((prev) => ({ ...prev, [item.key]: !prev[item.key] }))
                }
                className={cn(
                  "inline-flex items-center gap-1.5 py-0.5 text-[11px] text-text-secondary cursor-pointer",
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring rounded-xs",
                  !active && "opacity-70 line-through"
                )}
              >
                <span
                  aria-hidden="true"
                  className={cn(
                    "grid h-[11px] w-[11px] place-items-center rounded-[3px] text-[9px] font-extrabold leading-none",
                    active ? "text-surface" : "border border-text-muted bg-transparent text-transparent"
                  )}
                  style={active ? { backgroundColor: item.color } : undefined}
                >
                  ✓
                </span>
                <span>{item.label}</span>
              </button>
            );
          })}
        </div>

        <div data-testid="tradeoff-map-graph" className="mt-1 min-w-0 overflow-hidden">
          <EChart option={option} ariaLabel={ariaLabel} height={210} />
        </div>

        <p className="border-t border-border-hairline pt-2 text-[11px] leading-normal text-text-muted">
          Frontier setups improve correctness at the lowest available running cost. Crosses exceed a selected limit.
        </p>
      </TabsContent>

      <TabsContent value="table" className="mt-3">
        <div className="overflow-x-auto" tabIndex={0}>
          <table
            className="w-full text-left text-xs"
            aria-label="Trade-off map data table"
          >
            <thead className="border-b border-border-hairline bg-surface-raised font-mono text-[9px] font-semibold uppercase tracking-[0.075em] text-text-muted">
              <tr>
                <th scope="col" className="py-2 px-2.5">Config</th>
                <th scope="col" className="py-2 px-2.5 text-right">Running ({currencySymbol})</th>
                <th scope="col" className="py-2 px-2.5 text-right">Correctness</th>
                <th scope="col" className="py-2 px-2.5 text-right">p95 Latency</th>
                <th scope="col" className="py-2 px-2.5 text-center">Status</th>
                <th scope="col" className="py-2 px-2.5 text-right">Net Value ({currencySymbol})</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-hairline font-mono text-[11px] tabular-nums text-text-secondary">
              {setups.map((s) => {
                const onRunFrontier = !s.excluded && runningFrontierSet.has(s.configId);
                return (
                  <tr
                    key={s.configId}
                    className={
                      s.configId === sweetSpot?.configId
                        ? "bg-status-met-bg/40 font-semibold text-text-primary"
                        : s.excluded
                        ? "opacity-65"
                        : "hover:bg-surface-raised/60"
                    }
                  >
                    <td className="py-2 px-2.5 font-sans font-medium text-text-primary">
                      {s.label || s.configId}
                    </td>
                    <td className="py-2 px-2.5 text-right">
                      {formatExactCurrency(s.runningCost * rate, currency)}
                    </td>
                    <td className="py-2 px-2.5 text-right">{formatPct(s.correctness)}</td>
                    <td className="py-2 px-2.5 text-right">
                      {s.latencyP95 != null ? `${s.latencyP95.toFixed(2)} s` : "unknown"}
                    </td>
                    <td className="py-2 px-2.5 text-center">
                      {s.configId === sweetSpot?.configId ? (
                        <span className="rounded-full bg-status-met-bg px-1.5 py-0.5 text-[9px] font-bold uppercase text-status-met-text">
                          Sweet spot
                        </span>
                      ) : s.excluded ? (
                        <span className="rounded-full bg-status-failed-bg px-1.5 py-0.5 text-[9px] font-bold uppercase text-status-failed-text">
                          Excluded: {s.excludedBy.join(", ")}
                        </span>
                      ) : onRunFrontier ? (
                        <span className="rounded-full bg-status-info-bg px-1.5 py-0.5 text-[9px] font-bold uppercase text-status-info-text">
                          Frontier
                        </span>
                      ) : (
                        <span className="text-[10px] text-text-muted">Eligible</span>
                      )}
                    </td>
                    <td className="py-2 px-2.5 text-right">
                      {formatExactCurrency(s.netValue * rate, currency)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </TabsContent>
    </Tabs>
  );
}
