import type { ColorScheme } from "./colorScheme";

/**
 * Chart colours for the active theme. The helpers below read the design token
 * variables from index.css; the static map is the mirror used where no stylesheet
 * exists (unit tests, first paint) and is kept honest by tokens.test.ts.
 */
export interface ChartColors {
  /** Axis labels and axis names: at least 4.5:1 on the dashboard background. */
  text: string;
  /** Axis lines and other marks: at least 3:1 on the dashboard background. */
  line: string;
  /** Grid lines, stroked lighter than the axis. */
  grid: string;
  /** Ordinary scatter points: colour and opacity chosen so the painted mark stays >= 3:1. */
  points: { color: string; opacity: number };
  recommended: string;
  incumbent: string;
  other: string;
  bar: string;
  tooltipBg: string;
  tooltipBorder: string;
  tooltipText: string;
}

export const CHART_COLORS: Record<ColorScheme, ChartColors> = {
  light: {
    text: "#526461",
    line: "#5f706d",
    grid: "#5f706d",
    points: { color: "#526461", opacity: 0.7 },
    recommended: "#119575",
    incumbent: "#4669b4",
    other: "#526461",
    bar: "#119575",
    tooltipBg: "#ffffff",
    tooltipBorder: "#526461",
    tooltipText: "#192625",
  },
  dark: {
    text: "#afbfba",
    line: "#a1b0ab",
    grid: "#a1b0ab",
    points: { color: "#afbfba", opacity: 0.7 },
    recommended: "#42ca9d",
    incumbent: "#8daef3",
    other: "#afbfba",
    bar: "#42ca9d",
    tooltipBg: "#151c1f",
    tooltipBorder: "#afbfba",
    tooltipText: "#e8efed",
  },
};

/**
 * Design token variables for JS consumers.
 */
export const DESIGN_TOKENS = {
  light: {
    page: "#fcfdfd",
    surface: "#ffffff",
    rail: "#f4f6f6",
    soft: "#f5f7f7",
    hover: "#edf2f1",
    ink: "#192625",
    muted: "#526461",
    faint: "#5f706d",
    line: "#dce3e1",
    grid: "#e6ebea",
    good: "#007657",
    goodLine: "#119575",
    goodSoft: "#e2f2ec",
    blue: "#4669b4",
    blueSoft: "#eaf0fb",
    risk: "#986000",
    riskLine: "#cf902e",
    riskSoft: "#fcf3de",
    riskBorder: "#e8d6ab",
    loss: "#b43e62",
    lossSoft: "#faeaf0",
    focus: "#3378b9",
  },
  dark: {
    page: "#101518",
    surface: "#151c1f",
    rail: "#11191c",
    soft: "#1c2528",
    hover: "#223031",
    ink: "#e8efed",
    muted: "#afbfba",
    faint: "#a1b0ab",
    line: "#303d40",
    grid: "#283437",
    good: "#76ddba",
    goodLine: "#42ca9d",
    goodSoft: "#17392e",
    blue: "#8daef3",
    blueSoft: "#222e45",
    risk: "#f1c16c",
    riskLine: "#d6a34e",
    riskSoft: "#2c281e",
    riskBorder: "#544731",
    loss: "#f396b0",
    lossSoft: "#3e2530",
    focus: "#8fbbff",
  },
} as const;

/**
 * The one helper the chart option builders use to reach the token variables.
 * Falls back to the static mirror when custom properties are not resolvable
 * (jsdom, server-side render). Callers re-run it when the colour scheme changes.
 */
export function chartColors(
  scheme: ColorScheme,
  root?: HTMLElement | null
): ChartColors {
  const fallback = CHART_COLORS[scheme];
  if (
    typeof window === "undefined" ||
    typeof window.getComputedStyle !== "function"
  ) {
    return fallback;
  }
  const style = window.getComputedStyle(root ?? document.documentElement);
  const read = (name: string, fb: string) => style.getPropertyValue(name).trim() || fb;

  return {
    text: read("--color-chart-text", fallback.text),
    line: read("--color-chart-grid", fallback.line),
    grid: read("--color-chart-grid", fallback.grid),
    points: {
      color: read("--color-chart-other", fallback.points.color),
      opacity: fallback.points.opacity,
    },
    recommended: read("--color-chart-recommended", fallback.recommended),
    incumbent: read("--color-chart-incumbent", fallback.incumbent),
    other: read("--color-chart-other", fallback.other),
    bar: read("--color-chart-bar", fallback.bar),
    tooltipBg: read("--color-surface-overlay", fallback.tooltipBg),
    tooltipBorder: read("--color-border-default", fallback.tooltipBorder),
    tooltipText: read("--color-text-primary", fallback.tooltipText),
  };
}
