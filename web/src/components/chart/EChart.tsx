import React, { useEffect, useRef } from "react";
import { echarts } from "./echarts";
import { useColorScheme } from "../../lib/colorScheme";

export interface EChartProps {
  option: unknown;
  ariaLabel: string;
  height?: number | string;
  className?: string;
  /** A series merged in place without replacing the option (a hovered point's intervals). */
  overlaySeries?: unknown;
  /** Show the tooltip at this item's marker; null hides it. */
  focusConfigId?: string | null;
  /** The point under the pointer, by config id; null when it leaves the chart. */
  onPointHover?: (configId: string | null) => void;
}

export function EChart({
  option,
  ariaLabel,
  height = 400,
  className,
  overlaySeries,
  focusConfigId,
  onPointHover,
}: EChartProps) {
  const colorScheme = useColorScheme();
  const themeName = colorScheme === "dark" ? "fm-dark" : "fm-light";
  const containerRef = useRef<HTMLDivElement>(null);
  const chartInstanceRef = useRef<echarts.ECharts | null>(null);
  const hoverRef = useRef(onPointHover);
  hoverRef.current = onPointHover;
  const overlayRef = useRef(overlaySeries);
  overlayRef.current = overlaySeries;

  useEffect(() => {
    if (!containerRef.current) return;

    const chart = echarts.init(containerRef.current, themeName);
    chartInstanceRef.current = chart;
    // e2e converts API points to the pixels their marks are drawn at.
    (containerRef.current as unknown as { __fmChart?: echarts.ECharts }).__fmChart = chart;

    chart.on("mouseover", (params: any) => {
      const configId = params?.data?.item?.config_id;
      if (typeof configId === "string") hoverRef.current?.(configId);
    });
    chart.on("globalout", () => hoverRef.current?.(null));

    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined") {
      ro = new ResizeObserver(() => {
        chart.resize();
      });
      ro.observe(containerRef.current);
    }

    return () => {
      ro?.disconnect();
      chart.dispose();
      chartInstanceRef.current = null;
      if (containerRef.current) {
        delete (containerRef.current as unknown as { __fmChart?: echarts.ECharts })
          .__fmChart;
      }
    };
  }, [themeName]);

  useEffect(() => {
    const chart = chartInstanceRef.current;
    if (!chart || !option) return;
    chart.setOption(option as any, true);
    // A replaced option drops the overlay; put the current one back.
    if (overlayRef.current) {
      chart.setOption({ series: [overlayRef.current] } as any);
    }
  }, [option, themeName]);

  useEffect(() => {
    const chart = chartInstanceRef.current;
    if (!chart || !overlaySeries) return;
    chart.setOption({ series: [overlaySeries] } as any);
  }, [overlaySeries]);

  useEffect(() => {
    const chart = chartInstanceRef.current;
    if (!chart) return;
    if (!focusConfigId) {
      chart.dispatchAction({ type: "hideTip" });
      return;
    }
    const series = ((option as any)?.series ?? []) as any[];
    for (let seriesIndex = 0; seriesIndex < series.length; seriesIndex++) {
      const candidate = series[seriesIndex];
      if (candidate?.type !== "scatter" || !Array.isArray(candidate.data)) continue;
      const dataIndex = candidate.data.findIndex(
        (point: any) => point?.item?.config_id === focusConfigId
      );
      if (dataIndex >= 0) {
        chart.dispatchAction({ type: "showTip", seriesIndex, dataIndex });
        return;
      }
    }
    chart.dispatchAction({ type: "hideTip" });
  }, [option, focusConfigId]);

  const styleHeight = typeof height === "number" ? `${height}px` : height;

  return (
    <div
      ref={containerRef}
      role="img"
      aria-label={ariaLabel}
      className={className}
      style={{ width: "100%", height: styleHeight }}
    />
  );
}

export default EChart;
