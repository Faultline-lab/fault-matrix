import { describe, it, expect, vi } from "vitest";
import {
  echarts,
  formatTooltipHtml,
  standardTooltip,
  valueAxis,
  categoryAxis,
  legendStyle,
  endBadge,
  getChartTheme,
  registerChartThemes,
} from "./echarts";

describe("echarts module and helpers", () => {
  it("registers light and dark themes", () => {
    expect(echarts).toBeDefined();
    expect(typeof echarts.init).toBe("function");
    expect(() => registerChartThemes()).not.toThrow();
  });

  it("getChartTheme returns token-derived themes for light and dark", () => {
    const light = getChartTheme("light") as any;
    expect(light.darkMode).toBe(false);
    expect(light.backgroundColor).toBe("transparent");
    expect(light.color).toEqual(["#119575", "#4669b4", "#b43e62", "#986000", "#526461"]);
    expect(light.textStyle.color).toBe("#526461");
    expect(light.categoryAxis.axisLine.lineStyle.color).toBe("#dce3e1");
    expect(light.valueAxis.splitLine.lineStyle.color).toBe("#e6ebea");
    expect(light.valueAxis.splitLine.lineStyle.type).toBe("dashed");

    const dark = getChartTheme("dark") as any;
    expect(dark.darkMode).toBe(true);
    expect(dark.backgroundColor).toBe("transparent");
    expect(dark.color).toEqual(["#42ca9d", "#8daef3", "#f396b0", "#f1c16c", "#afbfba"]);
    expect(dark.textStyle.color).toBe("#afbfba");
    expect(dark.categoryAxis.axisLine.lineStyle.color).toBe("#303d40");
    expect(dark.valueAxis.splitLine.lineStyle.color).toBe("#283437");
    expect(dark.valueAxis.splitLine.lineStyle.type).toBe("dashed");
  });

  it("formatTooltipHtml builds DOM element with title, color dot and right-aligned value", () => {
    const el = formatTooltipHtml("Run 1", [
      { name: "Cost", value: "$0.003", color: "#119575" },
      { name: "Correctness", value: "100%" },
    ]);

    expect(el).toBeInstanceOf(HTMLElement);
    expect(el.textContent).toContain("Run 1");
    expect(el.textContent).toContain("Cost");
    expect(el.textContent).toContain("$0.003");
    expect(el.textContent).toContain("Correctness");
    expect(el.textContent).toContain("100%");
    expect(el.outerHTML).toContain("font-variant-numeric: tabular-nums");
  });

  it("formatTooltipHtml builds DOM text nodes and safely escapes markup in labels and titles", () => {
    const el = formatTooltipHtml("<script>alert('xss')</script>", [
      { name: "<img src=x onerror=alert(1)>", value: "<b>100%</b>", color: "blue; background: red" },
    ]);

    expect(el).toBeInstanceOf(HTMLElement);
    expect((el as HTMLElement).querySelector("script")).toBeNull();
    expect((el as HTMLElement).querySelector("img")).toBeNull();
    expect((el as HTMLElement).querySelector("b")).toBeNull();
    expect((el as HTMLElement).textContent).toContain("<script>alert('xss')</script>");
    expect((el as HTMLElement).textContent).toContain("<img src=x onerror=alert(1)>");
    expect((el as HTMLElement).textContent).toContain("<b>100%</b>");

    // Unsafe color should be rejected and fall back to trusted/currentColor
    const dot = (el as HTMLElement).querySelector<HTMLElement>("span[style*='border-radius']");
    expect(dot?.style.backgroundColor).not.toContain("background: red");
  });

  it("standardTooltip creates crosshair tooltip with token colors", () => {
    const light = standardTooltip("light");
    expect(light.trigger).toBe("axis");
    expect(light.confine).toBe(true);
    expect(light.backgroundColor).toBe("#ffffff");
    expect((light.axisPointer as any)?.type).toBe("cross");

    const dark = standardTooltip("dark");
    expect(dark.backgroundColor).toBe("#151c1f");
  });

  it("valueAxis creates axis with subtle dashed grid", () => {
    const format = (v: number) => `$${v}`;
    const axis = valueAxis("light", format);
    expect(axis.type).toBe("value");
    expect((axis.splitLine as any)?.show).toBe(true);
    expect((axis.splitLine as any)?.lineStyle?.type).toBe("dashed");
    expect(axis.axisPointer).toBeDefined();
  });

  it("categoryAxis creates axis with hairline border", () => {
    const axis = categoryAxis("light", ["1", "2", "3"]);
    expect(axis.type).toBe("category");
    expect(axis.data).toEqual(["1", "2", "3"]);
    expect((axis.axisLine as any)?.lineStyle?.color).toBe("#dce3e1");
  });

  it("legendStyle creates token-styled legend options", () => {
    const legend = legendStyle("light");
    expect(legend.show).toBe(true);
    expect(legend.itemWidth).toBe(11);
    expect(legend.itemHeight).toBe(11);
  });

  it("end-badge text meets 4.5:1 contrast in both light and dark themes", () => {
    function relativeLuminance(hex: string): number {
      const clean = hex.replace("#", "");
      const r = parseInt(clean.substring(0, 2), 16) / 255;
      const g = parseInt(clean.substring(2, 4), 16) / 255;
      const b = parseInt(clean.substring(4, 6), 16) / 255;
      const toLinear = (c: number) =>
        c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
      return 0.2126 * toLinear(r) + 0.7152 * toLinear(g) + 0.0722 * toLinear(b);
    }

    function contrastRatio(hex1: string, hex2: string): number {
      const l1 = relativeLuminance(hex1);
      const l2 = relativeLuminance(hex2);
      const lighter = Math.max(l1, l2);
      const darker = Math.min(l1, l2);
      return (lighter + 0.05) / (darker + 0.05);
    }

    const lightBadge = endBadge("light", (p: any) => `${p.value}%`);
    const lightBg = lightBadge.backgroundColor as string;
    const lightFg = lightBadge.color as string;
    const lightContrast = contrastRatio(lightFg, lightBg);
    expect(
      lightContrast,
      `Light end-badge contrast (${lightFg} on ${lightBg}) was ${lightContrast.toFixed(2)}, must be >= 4.5:1`
    ).toBeGreaterThanOrEqual(4.5);

    const darkBadge = endBadge("dark", (p: any) => `${p.value}%`);
    const darkBg = darkBadge.backgroundColor as string;
    const darkFg = darkBadge.color as string;
    const darkContrast = contrastRatio(darkFg, darkBg);
    expect(
      darkContrast,
      `Dark end-badge contrast (${darkFg} on ${darkBg}) was ${darkContrast.toFixed(2)}, must be >= 4.5:1`
    ).toBeGreaterThanOrEqual(4.5);
  });

  it("endBadge creates endLabel option with badge styles", () => {
    const formatter = (p: any) => `${p.value}%`;
    const badge = endBadge("light", formatter);
    expect(badge.show).toBe(true);
    expect(badge.formatter).toBe(formatter);
    expect(badge.borderRadius).toBe(3);
    expect(badge.backgroundColor).toBe("#e2f2ec");
    expect(badge.color).toBe("#0d6b53");

    const darkBadge = endBadge("dark", formatter);
    expect(darkBadge.backgroundColor).toBe("#17392e");
    expect(darkBadge.color).toBe("#42ca9d");
  });
});
