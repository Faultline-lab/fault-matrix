import * as echarts from "echarts/core";
import {
  ScatterChart,
  LineChart,
  BarChart,
  CustomChart,
} from "echarts/charts";
import {
  GridComponent,
  TooltipComponent,
  LegendComponent,
  TitleComponent,
  MarkLineComponent,
  MarkPointComponent,
  DataZoomComponent,
  GraphicComponent,
} from "echarts/components";
import { CanvasRenderer, SVGRenderer } from "echarts/renderers";
import { CHART_COLORS, type ChartColors } from "../../lib/tokens";
import type { ColorScheme } from "../../lib/colorScheme";

echarts.use([
  ScatterChart,
  LineChart,
  BarChart,
  CustomChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  TitleComponent,
  MarkLineComponent,
  MarkPointComponent,
  DataZoomComponent,
  GraphicComponent,
  CanvasRenderer,
  SVGRenderer,
]);

/**
 * Generate theme definition dictionary from design tokens for light or dark mode.
 */
export function getChartTheme(scheme: ColorScheme): Record<string, unknown> {
  const isDark = scheme === "dark";
  const c = isDark ? CHART_COLORS.dark : CHART_COLORS.light;
  return {
    darkMode: isDark,
    backgroundColor: "transparent",
    color: [c.recommended, c.incumbent, isDark ? "#f396b0" : "#b43e62", isDark ? "#f1c16c" : "#986000", c.other],
    textStyle: {
      fontFamily: '"Inter", "Segoe UI", Arial, sans-serif',
      color: c.text,
      fontSize: 10,
    },
    categoryAxis: {
      axisLine: { lineStyle: { color: isDark ? "#303d40" : "#dce3e1" } },
      axisTick: { show: false },
      axisLabel: { color: c.text, fontSize: 10 },
      splitLine: { show: false },
    },
    valueAxis: {
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: c.text, fontSize: 10 },
      splitLine: {
        show: true,
        lineStyle: { color: isDark ? "#283437" : "#e6ebea", type: "dashed" },
      },
    },
  };
}

/**
 * Register light and dark ECharts themes using the design tokens.
 */
export function registerChartThemes(): void {
  if (typeof (echarts as any).registerTheme !== "function") {
    return;
  }

  (echarts as any).registerTheme("fm-light", getChartTheme("light"));
  (echarts as any).registerTheme("fm-dark", getChartTheme("dark"));
}

// Register themes immediately on import
registerChartThemes();

export interface TooltipRow {
  name: string;
  value: string | number;
  color?: string;
}

export const TRUSTED_PALETTE = new Set([
  "#119575",
  "#4669b4",
  "#b43e62",
  "#986000",
  "#526461",
  "#0d6b53",
  "#42ca9d",
  "#8daef3",
  "#f396b0",
  "#f1c16c",
  "#afbfba",
  "#76ddba",
  "#d6a34e",
]);

/**
 * Formatter for standard tabular tooltip with colour dot and right-aligned value.
 * Builds DOM text nodes to prevent HTML injection and restricts colours to trusted palette.
 */
export function formatTooltip(title: string, rows: TooltipRow[]): HTMLElement {
  const container = document.createElement("div");
  container.style.minWidth = "135px";
  container.style.fontSize = "11px";
  container.style.lineHeight = "1.6";

  const titleEl = document.createElement("strong");
  titleEl.style.display = "block";
  titleEl.style.marginBottom = "2px";
  titleEl.textContent = title;
  container.appendChild(titleEl);

  for (const r of rows) {
    const rowEl = document.createElement("div");
    rowEl.style.display = "flex";
    rowEl.style.alignItems = "center";
    rowEl.style.gap = "6px";
    rowEl.style.marginTop = "3px";

    const dot = document.createElement("span");
    dot.style.width = "6px";
    dot.style.height = "6px";
    dot.style.borderRadius = "50%";
    dot.style.display = "inline-block";
    dot.style.flexShrink = "0";

    const normalizedColor = r.color ? r.color.trim().toLowerCase() : "";
    if (TRUSTED_PALETTE.has(normalizedColor)) {
      dot.style.backgroundColor = normalizedColor;
    } else {
      dot.style.backgroundColor = "currentColor";
    }
    rowEl.appendChild(dot);

    const nameSpan = document.createElement("span");
    nameSpan.textContent = r.name;
    rowEl.appendChild(nameSpan);

    const valStrong = document.createElement("strong");
    valStrong.style.marginLeft = "auto";
    valStrong.style.paddingLeft = "12px";
    valStrong.style.fontVariantNumeric = "tabular-nums";
    valStrong.textContent = String(r.value);
    rowEl.appendChild(valStrong);

    container.appendChild(rowEl);
  }

  return container;
}

export const formatTooltipHtml = formatTooltip;

/**
 * Standard crosshair tooltip with token-based colors and typography.
 */
export function standardTooltip(
  scheme: ColorScheme,
  options?: Record<string, unknown>
): Record<string, unknown> {
  const colors = CHART_COLORS[scheme];

  return {
    trigger: "axis",
    confine: true,
    backgroundColor: colors.tooltipBg,
    borderColor: scheme === "dark" ? "#303d40" : "#dce3e1",
    padding: [8, 10],
    textStyle: {
      color: colors.tooltipText,
      fontSize: 11,
      fontFamily: '"Inter", "Segoe UI", Arial, sans-serif',
    },
    axisPointer: {
      type: "cross",
      label: {
        backgroundColor: colors.text,
        color: colors.tooltipBg,
        fontSize: 10,
      },
      crossStyle: {
        color: scheme === "dark" ? "#a1b0ab" : "#5f706d",
        type: "dashed",
      },
      lineStyle: {
        color: scheme === "dark" ? "#a1b0ab" : "#5f706d",
        type: "dashed",
      },
    },
    ...options,
  };
}

/**
 * Standard value axis with subtle dashed grid lines and hideOverlap.
 */
export function valueAxis(
  scheme: ColorScheme,
  format?: (value: number) => string,
  options?: Record<string, unknown>
): Record<string, unknown> {
  const colors = CHART_COLORS[scheme];
  const gridColor = scheme === "dark" ? "#283437" : "#e6ebea";

  return {
    type: "value",
    axisLine: { show: false },
    axisTick: { show: false },
    axisLabel: {
      fontSize: 10,
      color: colors.text,
      formatter: format,
      hideOverlap: true,
    },
    splitNumber: 4,
    splitLine: {
      show: true,
      lineStyle: {
        type: "dashed",
        color: gridColor,
      },
    },
    axisPointer: format
      ? {
          label: {
            formatter: (params: any) => format(params.value),
          },
        }
      : undefined,
    ...options,
  };
}

/**
 * Standard category axis with hairline line and hideOverlap.
 */
export function categoryAxis(
  scheme: ColorScheme,
  data?: unknown[],
  options?: Record<string, unknown>
): Record<string, unknown> {
  const colors = CHART_COLORS[scheme];
  const lineColor = scheme === "dark" ? "#303d40" : "#dce3e1";

  return {
    type: "category",
    data,
    boundaryGap: false,
    axisTick: { show: false },
    axisLine: {
      lineStyle: { color: lineColor },
    },
    axisLabel: {
      fontSize: 10,
      color: colors.text,
      hideOverlap: true,
    },
    splitLine: { show: false },
    ...options,
  };
}

/**
 * Standard legend style from design tokens.
 */
export function legendStyle(
  scheme: ColorScheme,
  options?: Record<string, unknown>
): Record<string, unknown> {
  const colors = CHART_COLORS[scheme];

  return {
    show: true,
    itemWidth: 11,
    itemHeight: 11,
    itemGap: 12,
    borderRadius: 3,
    textStyle: {
      color: colors.text,
      fontSize: 11,
      fontFamily: '"Inter", "Segoe UI", Arial, sans-serif',
    },
    inactiveColor: scheme === "dark" ? "#526461" : "#a1b0ab",
    ...options,
  };
}

/**
 * Helper for series endLabel pill badge.
 */
export function endBadge(
  scheme: ColorScheme,
  formatter: (params: any) => string,
  options?: {
    color?: string;
    backgroundColor?: string;
    fontSize?: number;
    padding?: number[];
  }
): Record<string, unknown> {
  const colors = CHART_COLORS[scheme];
  const isDark = scheme === "dark";

  return {
    show: true,
    formatter,
    backgroundColor: options?.backgroundColor ?? (isDark ? "#17392e" : "#e2f2ec"),
    color: options?.color ?? (isDark ? colors.recommended : "#0d6b53"),
    fontSize: options?.fontSize ?? 9,
    padding: options?.padding ?? [2, 4],
    borderRadius: 3,
    valueAnimation: false,
  };
}

export { echarts };
