import React, { useMemo, useState } from "react";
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
import { echarts } from "../chart/echarts";
import { exportChartImage } from "./exportUtils";
import { SectionHeader } from "../ui/SectionHeader";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../ui/tabs";
import { cn } from "../../lib/cn";

interface CostOfQualityGraphProps {
  setups: SetupOut[];
  sweetSpot: SetupOut | null;
  currency: "USD" | "INR";
  rankById: Map<string, number>;
}

type SeriesKey = "running" | "poor" | "total";

function createCostTooltipNode(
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
    ["Total", formatCurrencyValue(row.totalCost * rate, currency), palette.ink],
    ["Net value", formatCurrencyValue(row.netValue * rate, currency), palette.goodLine],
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

export function CostOfQualityGraph({
  setups,
  sweetSpot,
  currency,
  rankById,
}: CostOfQualityGraphProps) {
  const [viewMode, setViewMode] = useState<"chart" | "table">("chart");
  const [visible, setVisible] = useState<Record<SeriesKey, boolean>>({
    running: true,
    poor: true,
    total: true,
  });

  const scheme = useColorScheme();
  const palette = useMemo(() => sweetSpotPalette(scheme), [scheme]);
  const themeName = scheme === "dark" ? "fm-dark" : "fm-light";
  const rate = currency === "INR" ? INR_PER_USD : 1;
  const currencySymbol = currency === "INR" ? "₹" : "$";

  const sorted = useMemo(
    () =>
      [...setups].sort(
        (a, b) =>
          (a.correctness ?? 0) - (b.correctness ?? 0) ||
          a.runningCost - b.runningCost ||
          a.configId.localeCompare(b.configId)
      ),
    [setups]
  );

  const minCorrectness = useMemo(
    () => (sorted.length > 0 ? Math.min(...sorted.map((s) => s.correctness ?? 0)) : 0),
    [sorted]
  );
  const maxCorrectness = useMemo(
    () => (sorted.length > 0 ? Math.max(...sorted.map((s) => s.correctness ?? 0)) : 1),
    [sorted]
  );

  const legendItems: Array<{ key: SeriesKey; label: string; color: string }> = [
    { key: "running", label: "Running", color: palette.blue },
    { key: "poor", label: "Poor quality", color: palette.loss },
    { key: "total", label: "Total", color: palette.ink },
  ];

  const option = useMemo(() => {
    const xMin = Math.max(0, Math.floor(minCorrectness * 100) - 1);
    const reduced = prefersReducedMotion();
    const rgbTotal = echarts.color.parse(palette.ink)?.slice(0, 3).join(",") ?? "25,38,37";

    const seriesConfigs: Array<{
      key: SeriesKey;
      name: string;
      color: string;
      symbol: string;
      symbolSize: number;
      getVal: (s: SetupOut) => number;
      area: boolean;
    }> = [
      {
        key: "running",
        name: "Running",
        color: palette.blue,
        symbol: "rect",
        symbolSize: 5,
        getVal: (s) => s.runningCost * rate,
        area: false,
      },
      {
        key: "poor",
        name: "Poor quality",
        color: palette.loss,
        symbol: "diamond",
        symbolSize: 5,
        getVal: (s) => s.poorQualityCost * rate,
        area: false,
      },
      {
        key: "total",
        name: "Total",
        color: palette.ink,
        symbol: "circle",
        symbolSize: 7,
        getVal: (s) => s.totalCost * rate,
        area: true,
      },
    ];

    const series: any[] = seriesConfigs.map((cfg) => ({
      type: "line",
      name: cfg.name,
      data: visible[cfg.key]
        ? sorted.map((row) => ({
            value: [(row.correctness ?? 0) * 100, cfg.getVal(row)],
            row,
          }))
        : [],
      symbol: cfg.symbol,
      symbolSize: cfg.symbolSize,
      showSymbol: true,
      lineStyle: { width: 1.8, color: cfg.color },
      itemStyle: { color: cfg.color },
      areaStyle: cfg.area
        ? {
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: `rgba(${rgbTotal},0.15)` },
              { offset: 1, color: `rgba(${rgbTotal},0.015)` },
            ]),
          }
        : undefined,
      emphasis: { focus: "series" },
    }));

    if (sweetSpot && sweetSpot.correctness != null) {
      series.push({
        type: "scatter",
        name: "Selected correctness",
        data: [],
        silent: true,
        markLine: {
          symbol: "none",
          animation: false,
          lineStyle: { type: "dashed", color: palette.good, width: 1.4 },
          label: {
            formatter: `Sweet spot · ${formatPct(sweetSpot.correctness, 1)}`,
            position: sweetSpot.correctness > 0.97 ? "insideEndBottom" : "insideEndTop",
            rotate: 0,
            distance: 6,
            color: palette.good,
            backgroundColor: palette.goodSoft,
            padding: [3, 5],
            borderRadius: 3,
            fontSize: 10,
          },
          labelLayout: { hideOverlap: true },
          data: [{ xAxis: sweetSpot.correctness * 100 }],
        },
      });
    }

    return {
      animation: !reduced,
      animationDuration: 280,
      animationDurationUpdate: 150,
      grid: { left: 55, right: 20, top: 18, bottom: 42 },
      xAxis: {
        type: "value",
        min: xMin < 100 ? xMin : 99,
        max: 100,
        name: "Correctness",
        nameLocation: "middle",
        nameGap: 26,
        nameTextStyle: { fontSize: 10, color: palette.faint },
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          fontSize: 10,
          color: palette.faint,
          hideOverlap: true,
          formatter: (v: number) => `${v.toFixed(1).replace(/\.0$/, "")}%`,
        },
        splitNumber: 4,
        splitLine: { show: false },
        axisPointer: {
          label: { formatter: (p: { value: number }) => `${p.value.toFixed(1)}%` },
        },
      },
      yAxis: {
        type: "value",
        min: 0,
        splitNumber: 4,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          fontSize: 10,
          color: palette.faint,
          hideOverlap: true,
          formatter: (v: number) => formatCompactAxisMoney(v, currency),
        },
        splitLine: {
          show: true,
          lineStyle: { type: "dashed", color: palette.grid },
        },
        axisPointer: {
          label: {
            formatter: (p: { value: number }) => formatCompactAxisMoney(p.value, currency),
          },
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
          return createCostTooltipNode(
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
      series,
    };
  }, [sorted, sweetSpot, visible, currency, rate, palette, minCorrectness, rankById]);

  const narrowRange = sorted.length > 1 && maxCorrectness - minCorrectness < 0.1;
  const ariaLabel = `Monthly running, poor-quality and total cost against correctness for all ${sorted.length} ranked setups. ${
    sweetSpot
      ? `Sweet spot ${formatModelName(sweetSpot.options, sweetSpot.configId)}`
      : "No eligible setup"
  }`;

  return (
    <Tabs
      value={viewMode}
      onValueChange={(next) => setViewMode(next as "chart" | "table")}
      data-testid="cost-of-quality-container"
      className="min-w-0 overflow-hidden rounded-[10px] border border-border-hairline bg-surface px-5 pt-[18px] pb-3 shadow-xs"
    >
      <SectionHeader
        eyebrow="Monthly economics"
        title="Cost of quality"
        className="mb-0"
        actions={
          <div className="flex items-center gap-2.5">
            <span className="font-mono text-[10px] text-text-muted">
              {currency} / month
            </span>
            <TabsList
              variant="segmented"
              aria-label="Cost of quality view toggle"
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
              aria-label="Export Graph 1 as SVG"
              onClick={() =>
                exportChartImage(
                  option,
                  themeName,
                  "svg",
                  "sweet-spot-cost-of-quality.svg"
                )
              }
              className="inline-flex h-[26px] items-center rounded-[5px] border border-border-hairline bg-surface px-2 text-[10px] font-semibold text-text-secondary transition-colors duration-150 hover:bg-surface-raised hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring cursor-pointer"
            >
              SVG
            </button>
            <button
              type="button"
              aria-label="Export Graph 1 as PNG"
              onClick={() =>
                exportChartImage(
                  option,
                  themeName,
                  "png",
                  "sweet-spot-cost-of-quality.png"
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
          aria-label="Cost of quality legend"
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

        <div data-testid="cost-of-quality-graph" className="mt-1 min-w-0 overflow-hidden">
          <EChart option={option} ariaLabel={ariaLabel} height={210} />
        </div>

        <p className="border-t border-border-hairline pt-2 text-[11px] leading-normal text-text-muted">
          {narrowRange
            ? `All measured setups sit in a narrow correctness range (${formatPct(minCorrectness)}–${formatPct(maxCorrectness)}); the x-axis is zoomed to this range. One point per ranked setup; lines connect measured setups on a linear scale.`
            : "One point per ranked setup. Equal correctness can overlap. Lines connect measured setups on a linear scale."}
        </p>
      </TabsContent>

      <TabsContent value="table" className="mt-3">
        <div className="overflow-x-auto" tabIndex={0}>
          <table
            className="w-full text-left text-xs"
            aria-label="Cost of quality data table"
          >
            <thead className="border-b border-border-hairline bg-surface-raised font-mono text-[9px] font-semibold uppercase tracking-[0.075em] text-text-muted">
              <tr>
                <th scope="col" className="py-2 px-2.5">Config</th>
                <th scope="col" className="py-2 px-2.5 text-right">Correctness</th>
                <th scope="col" className="py-2 px-2.5 text-right">Running ({currencySymbol})</th>
                <th scope="col" className="py-2 px-2.5 text-right">Poor Quality ({currencySymbol})</th>
                <th scope="col" className="py-2 px-2.5 text-right">Total Cost ({currencySymbol})</th>
                <th scope="col" className="py-2 px-2.5 text-right">Net Value ({currencySymbol})</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-hairline font-mono text-[11px] tabular-nums text-text-secondary">
              {sorted.map((s) => (
                <tr
                  key={s.configId}
                  className={
                    s.configId === sweetSpot?.configId
                      ? "bg-status-met-bg/40 font-semibold text-text-primary"
                      : "hover:bg-surface-raised/60"
                  }
                >
                  <td className="py-2 px-2.5 font-sans font-medium text-text-primary">
                    {s.label || s.configId}
                    {s.configId === sweetSpot?.configId && (
                      <span className="ml-1.5 rounded-full bg-status-met-bg px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wide text-status-met-text">
                        Sweet spot
                      </span>
                    )}
                  </td>
                  <td className="py-2 px-2.5 text-right">{formatPct(s.correctness)}</td>
                  <td className="py-2 px-2.5 text-right">
                    {formatExactCurrency(s.runningCost * rate, currency)}
                  </td>
                  <td className="py-2 px-2.5 text-right">
                    {formatExactCurrency(s.poorQualityCost * rate, currency)}
                  </td>
                  <td className="py-2 px-2.5 text-right">
                    {formatExactCurrency(s.totalCost * rate, currency)}
                  </td>
                  <td className="py-2 px-2.5 text-right">
                    {formatExactCurrency(s.netValue * rate, currency)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </TabsContent>
    </Tabs>
  );
}
