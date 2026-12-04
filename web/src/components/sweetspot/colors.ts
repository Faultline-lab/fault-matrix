import { DESIGN_TOKENS } from "../../lib/tokens";
import type { ColorScheme } from "../../lib/colorScheme";

export interface SweetSpotPalette {
  surface: string;
  soft: string;
  ink: string;
  muted: string;
  faint: string;
  line: string;
  grid: string;
  good: string;
  goodLine: string;
  goodSoft: string;
  blue: string;
  blueSoft: string;
  risk: string;
  riskLine: string;
  loss: string;
}

/**
 * Prototype chart palette read from CSS custom properties with DESIGN_TOKENS
 * fallback for jsdom and first paint.
 */
export function sweetSpotPalette(
  scheme: ColorScheme,
  root?: HTMLElement | null
): SweetSpotPalette {
  const fb = DESIGN_TOKENS[scheme];
  const style =
    typeof window !== "undefined" && typeof window.getComputedStyle === "function"
      ? window.getComputedStyle(root ?? document.documentElement)
      : null;
  const read = (name: string, fallback: string) =>
    style?.getPropertyValue(name).trim() || fallback;

  return {
    surface: read("--surface", fb.surface),
    soft: read("--soft", fb.soft),
    ink: read("--ink", fb.ink),
    muted: read("--muted", fb.muted),
    faint: read("--faint", fb.faint),
    line: read("--line", fb.line),
    grid: read("--grid", fb.grid),
    good: read("--good", fb.good),
    goodLine: read("--good-line", fb.goodLine),
    goodSoft: read("--good-soft", fb.goodSoft),
    blue: read("--blue", fb.blue),
    blueSoft: read("--blue-soft", fb.blueSoft),
    risk: read("--risk", fb.risk),
    riskLine: read("--risk-line", fb.riskLine),
    loss: read("--loss", fb.loss),
  };
}
