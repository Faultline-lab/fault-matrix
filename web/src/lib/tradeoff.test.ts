import { describe, it, expect } from "vitest";
import { at } from "../test-utils";
import * as tradeoffModule from "./tradeoff";
import {
  ALL_TRADEOFF_SERIES_VISIBLE,
  axisTickFormatter,
  axisTitle,
  buildEffectFactors,
  buildIntervalOverlay,
  buildTradeoffChartOption,
  buildTradeoffSummaryParts,
  createTradeoffTooltipNode,
  effectDomain,
  effectPercent,
  effectTicks,
  getPointSymbol,
  highlightedPoints,
  metricUnit,
  partitionPlottedItems,
  tradeoffAxisDomain,
  CHART_COLORS,
} from "./tradeoff";
import type { TradeoffItem } from "../api/tradeoffQueries";
import type { MetricInfo } from "./format";

const luminance = (hex: string) => {
  const channels = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const linear = channels.map((c) =>
    c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  );
  return 0.2126 * linear[0]! + 0.7152 * linear[1]! + 0.0722 * linear[2]!;
};
const contrast = (a: string, b: string) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi! + 0.05) / (lo! + 0.05);
};
// What the browser paints for a translucent mark: opacity*colour + (1-opacity)*background, per sRGB channel.
const blend = (colour: string, background: string, opacity: number) => {
  const channels = [1, 3, 5].map((i) => {
    const f = parseInt(colour.slice(i, i + 2), 16);
    const b = parseInt(background.slice(i, i + 2), 16);
    return Math.round(opacity * f + (1 - opacity) * b);
  });
  return "#" + channels.map((c) => c.toString(16).padStart(2, "0")).join("");
};

const THEME_BACKGROUNDS = ["#ffffff", "#f8fafc", "#020617", "#0f172a"];

/** Real values from examples/toy results.json (factor_effects). */
const TOY3_FACTOR_EFFECTS = {
  harness: {
    by_option: {
      crew: 40070.6542,
      "graph-a": 44668.4058,
      "graph-b": 45532.465367,
      legacy: 36482.673167,
      own: 44377.149167,
    },
    range: 9049.7922,
  },
  model: {
    by_option: { "m-eu": 42161.054632, "m-local-a": 42531.782625, "m-local-b": 43139.421 },
    range: 978.366368,
  },
  prompt: {
    by_option: {
      p1: 42283.657425,
      p2: 45191.339216,
      p3: 40673.347537,
      p4: 41356.311754,
      p5: 43716.905634,
    },
    range: 4517.991679,
  },
  rules: {
    by_option: {
      v1: 41880.800214,
      v2: 42522.589679,
      v3: 43566.036909,
      v4: 41898.605857,
      v5: 43551.041321,
    },
    range: 1685.236695,
  },
};

describe("Tradeoff Pure Option Builders", () => {
  const sampleItems: TradeoffItem[] = [
    {
      config_id: "cfg-1",
      options: { model: "claude-3-5" },
      x: { value: 0.85, interval: [0.8, 0.9], interval_kind: "estimate", scope: null, scope_label: null },
      y: { value: 1.2, interval: [1.0, 1.4], interval_kind: "estimate", scope: null, scope_label: null },
      is_incumbent: false,
      is_recommended: true,
      all_met: true,
      pareto: true,
    },
    {
      config_id: "cfg-2",
      options: { model: "gpt-4" },
      x: { value: 0.80, interval: [0.75, 0.85], interval_kind: "estimate", scope: null, scope_label: null },
      y: { value: 1.8, interval: [1.6, 2.0], interval_kind: "estimate", scope: null, scope_label: null },
      is_incumbent: true,
      is_recommended: false,
      all_met: true,
      pareto: false,
    },
    {
      config_id: "cfg-3",
      options: { model: "gemini" },
      x: { value: 0.70, interval: null, interval_kind: null, scope: null, scope_label: null },
      y: { value: 2.5, interval: null, interval_kind: null, scope: null, scope_label: null },
      is_incumbent: false,
      is_recommended: false,
      all_met: true,
      pareto: true,
    },
    {
      config_id: "cfg-4-null-x",
      options: { model: "mistral" },
      x: { value: null, interval: null, interval_kind: null, scope: null, scope_label: null },
      y: { value: 1.5, interval: null, interval_kind: null, scope: null, scope_label: null },
      is_incumbent: false,
      is_recommended: false,
      all_met: false,
      pareto: false,
    },
    {
      config_id: "cfg-5-null-y",
      options: { model: "llama" },
      x: { value: 0.65, interval: null, interval_kind: null, scope: null, scope_label: null },
      y: { value: null, interval: null, interval_kind: null, scope: null, scope_label: null },
      is_incumbent: false,
      is_recommended: false,
      all_met: false,
      pareto: false,
    },
  ];

  const correctnessMetric: MetricInfo = {
    name: "correctness",
    kind: "rate",
    unit: "%",
    direction: "higher",
    default_tie: 0.01,
    default_tie_relative: false,
  };

  const latencyMetric: MetricInfo = {
    name: "latency_p95_s",
    kind: "mean",
    unit: "s",
    direction: "lower",
    default_tie: 0.1,
    default_tie_relative: false,
  };

  const moneyMetric: MetricInfo = {
    name: "monthly_cost_usd",
    kind: "money",
    unit: "USD/month",
    direction: "lower",
    default_tie: 0.01,
    default_tie_relative: false,
  };

  it("every built option has animation false", () => {
    const option = buildTradeoffChartOption({
      items: sampleItems,
      xMetricInfo: correctnessMetric,
      yMetricInfo: latencyMetric,
    });
    expect(option.animation).toBe(false);
  });

  it("items with a null coordinate are not in a scatter series and are in the Not plotted list", () => {
    const { plotted, notPlotted } = partitionPlottedItems(sampleItems);
    expect(plotted.map((i) => i.config_id)).toEqual(["cfg-1", "cfg-2", "cfg-3"]);
    expect(notPlotted.map((i) => i.config_id)).toEqual(["cfg-4-null-x", "cfg-5-null-y"]);

    const option = buildTradeoffChartOption({
      items: sampleItems,
      xMetricInfo: correctnessMetric,
      yMetricInfo: latencyMetric,
    });
    const scatterSeries = option.series.filter((s) => s.type === "scatter");
    const ids = scatterSeries.flatMap((s) => s.data.map((d: any) => d.item.config_id));
    expect(new Set(ids)).toEqual(new Set(["cfg-1", "cfg-2", "cfg-3"]));
    expect(ids).not.toContain("cfg-4-null-x");
    expect(ids).not.toContain("cfg-5-null-y");
  });

  it("A4c: paints other points first, then the Pareto line, then incumbent, then recommended", () => {
    const option = buildTradeoffChartOption({
      items: sampleItems,
      xMetricInfo: correctnessMetric,
      yMetricInfo: latencyMetric,
    });
    const z = (id: string) => option.series.find((s) => s.id === id)?.z;

    expect(z("other")).toBeLessThan(z("pareto") ?? 0);
    expect(z("pareto")!).toBeLessThan(z("incumbent")!);
    expect(z("incumbent")!).toBeLessThan(z("recommended")!);

    const other = option.series.find((s) => s.id === "other");
    expect(other?.data.map((d: any) => d.item.config_id)).toEqual(["cfg-3"]);
    const incumbent = option.series.find((s) => s.id === "incumbent");
    expect(incumbent?.data.map((d: any) => d.item.config_id)).toEqual(["cfg-2"]);
    const recommended = option.series.find((s) => s.id === "recommended");
    expect(recommended?.data.map((d: any) => d.item.config_id)).toEqual(["cfg-1"]);
  });

  it("A4b: axis text and line colours come from the passed scheme", () => {
    const option = buildTradeoffChartOption({
      items: sampleItems,
      colors: CHART_COLORS.dark,
    });
    expect(option.xAxis.axisLabel.color).toBe(CHART_COLORS.dark.text);
    expect(option.yAxis.axisLabel.color).toBe(CHART_COLORS.dark.text);
    expect(option.xAxis.nameTextStyle.color).toBe(CHART_COLORS.dark.text);
    expect(option.xAxis.axisLine.lineStyle.color).toBe(CHART_COLORS.dark.line);
    expect(option.yAxis.axisLine.lineStyle.color).toBe(CHART_COLORS.dark.line);
  });

  it("A4b: scheme colours meet 4.5:1 for text and 3:1 for marks on the dashboard backgrounds", () => {
    for (const bg of ["#ffffff", "#f8fafc"]) {
      expect(contrast(CHART_COLORS.light.text, bg)).toBeGreaterThanOrEqual(4.5);
      expect(contrast(CHART_COLORS.light.line, bg)).toBeGreaterThanOrEqual(3);
    }
    for (const bg of ["#020617", "#0f172a"]) {
      expect(contrast(CHART_COLORS.dark.text, bg)).toBeGreaterThanOrEqual(4.5);
      expect(contrast(CHART_COLORS.dark.line, bg)).toBeGreaterThanOrEqual(3);
    }
  });

  it("ordinary points are small and translucent, and the highlighted markers are large with a border", () => {
    const option = buildTradeoffChartOption({
      items: sampleItems,
      xMetricInfo: correctnessMetric,
      yMetricInfo: latencyMetric,
    });

    const points = option.series.find((s) => s.id === "other")!;
    expect(points.data.length).toBe(1);
    for (const d of points.data as any[]) {
      expect(d.symbolSize).toBeLessThanOrEqual(8);
      expect(d.itemStyle.opacity).toBeLessThan(1);
    }

    const highlights = [
      ...option.series.find((s) => s.id === "incumbent")!.data,
      ...option.series.find((s) => s.id === "recommended")!.data,
    ] as any[];
    expect(highlights.map((d) => d.item.config_id)).toEqual(["cfg-2", "cfg-1"]);
    for (const d of highlights) {
      expect(d.symbolSize).toBeGreaterThanOrEqual(18);
      expect(d.itemStyle.borderWidth).toBeGreaterThanOrEqual(2);
      expect(d.itemStyle.borderColor).toBe(CHART_COLORS.light.text);
    }
  });

  it("ordinary points keep 3:1 contrast after blending onto the plot background in both themes", () => {
    const themes = [
      { scheme: "light" as const, backgrounds: ["#ffffff", "#f8fafc"] },
      { scheme: "dark" as const, backgrounds: ["#020617", "#0f172a"] },
    ];
    for (const { scheme, backgrounds } of themes) {
      const option = buildTradeoffChartOption({
        items: sampleItems,
        xMetricInfo: correctnessMetric,
        yMetricInfo: latencyMetric,
        colors: CHART_COLORS[scheme],
      });
      const points = option.series.find((s) => s.id === "other")!;
      for (const d of points.data as any[]) {
        expect(d.itemStyle.opacity).toBeLessThanOrEqual(0.8);
        expect(d.itemStyle.opacity).toBeLessThan(1);
        for (const bg of backgrounds) {
          const painted = blend(d.itemStyle.color, bg, d.itemStyle.opacity);
          expect(contrast(painted, bg), `${scheme}: ${painted} on ${bg}`).toBeGreaterThanOrEqual(3);
        }
      }
    }
  });

  it("the highlighted markers follow the dark scheme's text colour too", () => {
    const option = buildTradeoffChartOption({
      items: sampleItems,
      colors: CHART_COLORS.dark,
    });
    const highlights = [
      ...option.series.find((s) => s.id === "incumbent")!.data,
      ...option.series.find((s) => s.id === "recommended")!.data,
    ] as any[];
    for (const d of highlights) {
      expect(d.itemStyle.borderColor).toBe(CHART_COLORS.dark.text);
    }
  });

  it("draws the Pareto line as a dashed front in x order above the other points", () => {
    const option = buildTradeoffChartOption({
      items: sampleItems,
      xMetricInfo: correctnessMetric,
      yMetricInfo: latencyMetric,
    });
    const pareto = option.series.find((s) => s.id === "pareto")! as any;
    expect(pareto.lineStyle?.type).toBe("dashed");
    expect(pareto.lineStyle?.width).toBeGreaterThanOrEqual(2);
    // Decoration only: its hit area must not swallow the hover of points on it.
    expect(pareto.silent).toBe(true);
    const xs = pareto.data.map((d: any) => d.value[0]);
    expect(xs).toEqual([...xs].sort((a: number, b: number) => a - b));
  });

  it("draws no static error bars until showAllIntervals is enabled, then draws both axes from the API intervals", () => {
    const offOption = buildTradeoffChartOption({
      items: sampleItems,
      xMetricInfo: correctnessMetric,
      yMetricInfo: latencyMetric,
    });
    for (const id of ["intervals-other", "intervals-pareto", "intervals-incumbent", "intervals-recommended"]) {
      const bars = offOption.series.find((s) => s.id === id)! as any;
      expect(bars.type).toBe("line");
      expect(bars.silent).toBe(true);
      expect(bars.data).toEqual([]);
    }

    const onOption = buildTradeoffChartOption({
      items: sampleItems,
      xMetricInfo: correctnessMetric,
      yMetricInfo: latencyMetric,
      showAllIntervals: true,
    });
    const recommendedBars = onOption.series.find((s) => s.id === "intervals-recommended")!;
    // x: 0.8..0.9 at y=1.2, then y: 1.0..1.4 at x=0.85, broken by null.
    expect(recommendedBars.data).toEqual([
      [0.8, 1.2],
      [0.9, 1.2],
      null,
      [0.85, 1.0],
      [0.85, 1.4],
      null,
    ]);
  });

  it("F2: toggle OFF fits x/y domains to plotted points only; toggle ON draws all intervals and fits every drawn interval end", () => {
    const refundsLike: TradeoffItem[] = [
      {
        config_id: "cfg-rec",
        options: { model: "m-a" },
        x: { value: 0.949, interval: [0.591, 0.989], interval_kind: "rate_bound", scope: "scenario_set", scope_label: "on your scenario set" },
        y: { value: 29.84, interval: [27.34, 32.25], interval_kind: "estimate", scope: null, scope_label: null },
        is_incumbent: true,
        is_recommended: true,
        all_met: false,
        pareto: true,
      },
      {
        config_id: "cfg-pareto",
        options: { model: "m-b" },
        x: { value: 0.974, interval: [0.703, 0.998], interval_kind: "rate_bound", scope: "scenario_set", scope_label: "on your scenario set" },
        y: { value: 32.77, interval: [31.15, 34.75], interval_kind: "estimate", scope: null, scope_label: null },
        is_incumbent: false,
        is_recommended: false,
        all_met: false,
        pareto: true,
      },
      {
        config_id: "cfg-other",
        options: { model: "m-c" },
        x: { value: 1.0, interval: [0.837, 1.0], interval_kind: "rate_bound", scope: "scenario_set", scope_label: "on your scenario set" },
        y: { value: 94.92, interval: [89.03, 102.54], interval_kind: "estimate", scope: null, scope_label: null },
        is_incumbent: false,
        is_recommended: false,
        all_met: false,
        pareto: false,
      },
    ];

    const offX = tradeoffAxisDomain(refundsLike, "x", { showAllIntervals: false, kind: "rate" })!;
    const offY = tradeoffAxisDomain(refundsLike, "y", { showAllIntervals: false, kind: "money" })!;
    expect(offX[0]).toBeGreaterThan(0.94);
    expect(offX[1]).toBe(1);
    expect((1.0 - 0.949) / (offX[1] - offX[0])).toBeGreaterThanOrEqual(0.6);
    expect(offY[0]).toBeLessThanOrEqual(29.84);
    expect(offY[1]).toBeGreaterThanOrEqual(94.92);
    expect(offY[1]).toBeLessThan(102.54);

    const onX = tradeoffAxisDomain(refundsLike, "x", { showAllIntervals: true, kind: "rate" })!;
    const onY = tradeoffAxisDomain(refundsLike, "y", { showAllIntervals: true, kind: "money" })!;
    expect(onX[0]).toBeLessThanOrEqual(0.591);
    expect(onX[1]).toBe(1);
    expect(onY[0]).toBeLessThanOrEqual(27.34);
    expect(onY[1]).toBeGreaterThanOrEqual(102.54);

    const offOption = buildTradeoffChartOption({
      items: refundsLike,
      xMetricInfo: correctnessMetric,
      yMetricInfo: moneyMetric,
      showAllIntervals: false,
    });
    expect(offOption.xAxis.min).toBeCloseTo(offX[0], 10);
    expect(offOption.xAxis.max).toBeCloseTo(offX[1], 10);
    expect(offOption.yAxis.min).toBeCloseTo(offY[0], 10);
    expect(offOption.yAxis.max).toBeCloseTo(offY[1], 10);
  });

  it("F2: the Show all intervals switch adds every point's intervals and keeps every point", () => {
    const ordinary: TradeoffItem = {
      config_id: "cfg-ordinary",
      options: { model: "m" },
      x: { value: 0.5, interval: [0.4, 0.6], interval_kind: "estimate", scope: null, scope_label: null },
      y: { value: 3.0, interval: [2.8, 3.2], interval_kind: "estimate", scope: null, scope_label: null },
      is_incumbent: false,
      is_recommended: false,
      all_met: true,
      pareto: false,
    };
    const paretoOther: TradeoffItem = {
      ...ordinary,
      config_id: "cfg-pareto",
      x: { ...ordinary.x, value: 0.6, interval: [0.55, 0.65] },
      y: { ...ordinary.y, value: 2.8, interval: [2.6, 3.0] },
      pareto: true,
    };
    const items = [...sampleItems, ordinary, paretoOther];
    const option = buildTradeoffChartOption({
      items,
      xMetricInfo: correctnessMetric,
      yMetricInfo: latencyMetric,
      showAllIntervals: true,
    });
    const series = (id: string) => option.series.find((s) => s.id === id) as any;

    expect(series("intervals-other").data).toEqual([
      [0.4, 3.0],
      [0.6, 3.0],
      null,
      [0.5, 2.8],
      [0.5, 3.2],
      null,
      [0.55, 2.8],
      [0.65, 2.8],
      null,
      [0.6, 2.6],
      [0.6, 3.0],
      null,
    ]);
    expect(series("intervals-pareto").data).toEqual([
      [0.55, 2.8],
      [0.65, 2.8],
      null,
      [0.6, 2.6],
      [0.6, 3.0],
      null,
    ]);
    expect(series("intervals-recommended").data.length).toBeGreaterThan(0);
    expect(series("intervals-incumbent").data.length).toBeGreaterThan(0);

    const drawn = option.series
      .filter((s) => s.type === "scatter")
      .flatMap((s) => s.data.map((d: any) => d.item.config_id));
    expect(new Set(drawn)).toEqual(new Set(["cfg-1", "cfg-2", "cfg-3", "cfg-ordinary", "cfg-pareto"]));
  });

  it("F2: the hovered or focused point's intervals are drawn only for that point", () => {
    const item = at(sampleItems, 0);
    const overlay = buildIntervalOverlay(item) as any;
    expect(overlay.id).toBe("intervals-highlight");
    expect(overlay.data).toEqual([
      [0.8, 1.2],
      [0.9, 1.2],
      null,
      [0.85, 1.0],
      [0.85, 1.4],
      null,
    ]);
    expect(overlay.markPoint.data).toEqual([]);
    expect((buildIntervalOverlay(null) as any).data).toEqual([]);
    expect((buildIntervalOverlay(null) as any).markPoint.data).toEqual([]);
  });

  it("Round 2: out-of-domain intervals clamp to the plot edges and emit truncation markers with true API bounds", () => {
    const recItem: TradeoffItem = {
      config_id: "cfg-rec",
      options: { model: "deepseek" },
      x: { value: 0.948718, interval: [0.591043, 0.988518], interval_kind: "rate_bound", scope: "scenario_set", scope_label: "on your scenario set" },
      y: { value: 29.836154, interval: [27.341688, 32.247908], interval_kind: "estimate", scope: null, scope_label: null },
      is_incumbent: true,
      is_recommended: true,
      all_met: false,
      pareto: true,
    };
    const xDomain: [number, number] = [0.944615, 1.0];
    const yDomain: [number, number] = [24.629, 100.132];

    const overlay = buildIntervalOverlay(recItem, CHART_COLORS.light, {
      xDomain,
      yDomain,
      xMetricInfo: correctnessMetric,
      yMetricInfo: moneyMetric,
    }) as any;

    expect(overlay.data).toEqual([
      [0.944615, 29.836154],
      [0.988518, 29.836154],
      null,
      [0.948718, 27.341688],
      [0.948718, 32.247908],
      null,
    ]);
    expect(overlay.markPoint.data).toHaveLength(1);
    expect(overlay.markPoint.data[0].coord).toEqual([0.944615, 29.836154]);
    expect(overlay.markPoint.data[0].value).toBe(0.591043);
    expect(overlay.markPoint.data[0].symbol).toMatch(/^path:\/\//);
    expect(overlay.markPoint.data[0].label.formatter).toBe("59.1%");

    // Overflowing both sides of both axes emits 4 distinct edge markers.
    const bothAxesItem: TradeoffItem = {
      config_id: "cfg-wide",
      options: { model: "wide" },
      x: { value: 0.75, interval: [0.4, 0.95], interval_kind: "rate_bound", scope: null, scope_label: null },
      y: { value: 50, interval: [10, 120], interval_kind: "estimate", scope: null, scope_label: null },
      is_incumbent: false,
      is_recommended: false,
      all_met: true,
      pareto: false,
    };
    const wideOverlay = buildIntervalOverlay(bothAxesItem, CHART_COLORS.dark, {
      xDomain: [0.7, 0.85],
      yDomain: [30, 80],
      xMetricInfo: correctnessMetric,
      yMetricInfo: moneyMetric,
    }) as any;
    expect(wideOverlay.data).toEqual([
      [0.7, 50],
      [0.85, 50],
      null,
      [0.75, 30],
      [0.75, 80],
      null,
    ]);
    expect(wideOverlay.markPoint.data).toHaveLength(4);
    expect(wideOverlay.markPoint.data.map((m: any) => m.label.formatter)).toEqual([
      "40.0%",
      "95.0%",
      "$10.00/month",
      "$120.00/month",
    ]);
    expect(wideOverlay.markPoint.data.map((m: any) => m.coord)).toEqual([
      [0.7, 50],
      [0.85, 50],
      [0.75, 30],
      [0.75, 80],
    ]);

    // When domain encloses the interval, zero truncation markers are emitted.
    const inDomain = buildIntervalOverlay(recItem, CHART_COLORS.light, {
      xDomain: [0.55, 1.0],
      yDomain: [20, 110],
      xMetricInfo: correctnessMetric,
      yMetricInfo: moneyMetric,
    }) as any;
    expect(inDomain.markPoint.data).toEqual([]);
  });

  it("F3: the highlighted list keeps recommended, incumbent and Pareto points in API order", () => {
    const ids = highlightedPoints(sampleItems).map((item) => item.config_id);
    // cfg-4 and cfg-5 have a null coordinate, so the chart cannot highlight them.
    expect(ids).toEqual(["cfg-1", "cfg-2", "cfg-3"]);
  });

  it("a hidden legend series leaves the chart data empty", () => {
    const option = buildTradeoffChartOption({
      items: sampleItems,
      xMetricInfo: correctnessMetric,
      yMetricInfo: latencyMetric,
      visible: { ...ALL_TRADEOFF_SERIES_VISIBLE, recommended: false, pareto: false },
    });
    expect(option.series.find((s) => s.id === "recommended")!.data).toEqual([]);
    expect(option.series.find((s) => s.id === "intervals-recommended")!.data).toEqual([]);
    expect(option.series.find((s) => s.id === "pareto")!.data).toEqual([]);
    expect(option.series.find((s) => s.id === "incumbent")!.data.length).toBe(1);
  });

  it("both value axes let ECharts choose the tick bounds (scale: true)", () => {
    const option = buildTradeoffChartOption({
      items: sampleItems,
      xMetricInfo: correctnessMetric,
      yMetricInfo: latencyMetric,
    });
    expect((option.xAxis as { scale?: boolean }).scale).toBe(true);
    expect((option.yAxis as { scale?: boolean }).scale).toBe(true);
    expect(option.xAxis.axisLabel.hideOverlap).toBe(true);
    expect(option.yAxis.axisLabel.hideOverlap).toBe(true);
    expect(option.xAxis.axisLabel.formatter(0.85)).toBe("85.0%");
  });

  it("gives the y-axis title room above the top tick label", () => {
    const option = buildTradeoffChartOption({
      items: sampleItems,
      xMetricInfo: correctnessMetric,
      yMetricInfo: latencyMetric,
    });
    // The title sits nameGap above the axis end and the top tick label is
    // centred on it (half of the 12 px line height), so 8 px touched it.
    expect(option.yAxis.nameGap).toBeGreaterThanOrEqual(14);
  });

  it("uses display labels and units once in the axis titles, not on every tick", () => {
    expect(axisTitle("latency_p95_s", latencyMetric)).toBe("P95 latency (s)");
    expect(axisTitle("monthly_cost_usd", moneyMetric)).toBe("Monthly cost (USD/month)");
    expect(axisTitle("custom_metric", null)).toBe("custom_metric");
    expect(axisTickFormatter(moneyMetric)(62000)).toBe("$62,000.00");

    // F6: rate metrics are labelled in percent, matching the ticks and summary.
    const fractionMetric: MetricInfo = { ...correctnessMetric, unit: "fraction" };
    expect(metricUnit(fractionMetric)).toBe("%");
    expect(metricUnit(correctnessMetric)).toBe("%");
    expect(axisTitle("correctness", fractionMetric)).toBe("Correctness (%)");

    const option = buildTradeoffChartOption({
      items: sampleItems,
      xMetricInfo: correctnessMetric,
      yMetricInfo: moneyMetric,
    });
    expect(option.yAxis.name).toBe("Monthly cost (USD/month)");
  });

  it("highlighted marker fills and the Pareto line meet 3:1 on both theme backgrounds", () => {
    const option = buildTradeoffChartOption({
      items: sampleItems,
      xMetricInfo: correctnessMetric,
      yMetricInfo: latencyMetric,
    });
    const marks = [
      ...option.series.find((s) => s.id === "incumbent")!.data.map((d: any) => d.itemStyle.color),
      ...option.series.find((s) => s.id === "recommended")!.data.map((d: any) => d.itemStyle.color),
      (option.series.find((s) => s.id === "pareto")! as any).lineStyle?.color as string,    ];
    for (const mark of marks) {
      for (const bg of THEME_BACKGROUNDS) {
        expect(contrast(mark, bg), `${mark} on ${bg}`).toBeGreaterThanOrEqual(3);
      }
    }
  });

  it("pareto series contains exactly the items the API marked pareto", () => {
    const option = buildTradeoffChartOption({
      items: sampleItems,
      xMetricInfo: correctnessMetric,
      yMetricInfo: latencyMetric,
    });
    const paretoSeries = option.series.find((s) => s.id === "pareto");
    const ids = paretoSeries?.data.map((d: any) => d.item.config_id);
    expect(ids).toContain("cfg-1");
    expect(ids).toContain("cfg-3");
    expect(ids).not.toContain("cfg-2");
    expect(paretoSeries?.data.length).toBe(2);
    for (const d of paretoSeries?.data as any[]) {
      expect(d.item.pareto).toBe(true);
    }
  });

  it("incumbent and recommended use different symbols from other points and from each other", () => {
    const recommendedItem = at(sampleItems, 0);
    const incumbentItem = at(sampleItems, 1);
    const otherItem = at(sampleItems, 2);

    expect(getPointSymbol(recommendedItem)).toBe("triangle");
    expect(getPointSymbol(incumbentItem)).toBe("diamond");
    expect(getPointSymbol(otherItem)).toBe("circle");
  });

  it("the tradeoff tooltip formatter returns an HTMLElement whose textContent contains the values and which has NO child element created from data (XSS prevention)", () => {
    const xssPayload = '<img src=x onerror=window.__xss=1>';
    const itemWithXss: TradeoffItem = {
      config_id: "cfg-xss",
      options: { model: xssPayload },
      x: { value: 0.92, interval: [0.88, 0.95], interval_kind: "rate_bound", scope: "scenario_set", scope_label: "scenarios" },
      y: { value: 0.45, interval: [0.40, 0.50], interval_kind: "estimate", scope: null, scope_label: null },
      is_incumbent: true,
      is_recommended: true,
      all_met: true,
      pareto: true,
    };

    const node = createTradeoffTooltipNode(itemWithXss, correctnessMetric, latencyMetric);
    expect(node instanceof HTMLElement).toBe(true);
    expect(node.getElementsByTagName("img").length).toBe(0);
    expect(node.textContent).toContain(xssPayload);
    expect(node.textContent).toContain("92.0% [88.0%, 95.0%]");
    expect(node.textContent).toContain("0.45 s [0.40 s, 0.50 s]");
    expect(node.textContent).toContain("scenarios");
    expect(node.textContent).toContain("incumbent");
    expect(node.textContent).toContain("recommended");
    expect(node.textContent).toContain("on the Pareto front");
  });

  it("does not export the dead buildTradeoffSummary wrapper", () => {
    expect("buildTradeoffSummary" in tradeoffModule).toBe(false);
  });

  it("summarises the recommended and incumbent API values without adding a conclusion", () => {
    const parts = buildTradeoffSummaryParts(sampleItems, correctnessMetric, latencyMetric);
    expect(parts).toEqual([
      {
        role: "Recommended",
        label: "model=claude-3-5",
        configId: "cfg-1",
        hasStack: true,
        metrics: "Correctness 85.0%, P95 latency 1.20 s.",
      },
      {
        role: "Incumbent",
        label: "model=gpt-4",
        configId: "cfg-2",
        hasStack: true,
        metrics: "Correctness 80.0%, P95 latency 1.80 s.",
      },
    ]);
    for (const part of parts) {
      expect(`${part.role} ${part.label}: ${part.metrics}`).not.toMatch(
        /difference|better|worse|improve/i
      );
    }
  });

  it("names the configuration once when it is both recommended and incumbent", () => {
    const both = sampleItems.map((item) =>
      item.config_id === "cfg-1"
        ? { ...item, is_incumbent: true }
        : { ...item, is_recommended: false, is_incumbent: false }
    );
    expect(buildTradeoffSummaryParts(both, correctnessMetric, latencyMetric)).toEqual([
      {
        role: "Recommended and incumbent",
        label: "model=claude-3-5",
        configId: "cfg-1",
        hasStack: true,
        metrics: "Correctness 85.0%, P95 latency 1.20 s.",
      },
    ]);
  });

  it("formats multi-factor stack labels in factor order and handles single Recommended or Incumbent branches", () => {
    const multiItems: TradeoffItem[] = [
      {
        ...at(sampleItems, 0),
        options: { rules: "v4", model: "claude-3-5", harness: "own" },
      },
      {
        ...at(sampleItems, 1),
        options: { rules: "v1", model: "gpt-4", harness: "legacy" },
      },
    ];
    const factors = ["harness", "model", "rules"];

    expect(
      buildTradeoffSummaryParts([at(multiItems, 0)], correctnessMetric, latencyMetric, factors)
    ).toEqual([
      {
        role: "Recommended",
        label: "harness=own, model=claude-3-5, rules=v4",
        configId: "cfg-1",
        hasStack: true,
        metrics: "Correctness 85.0%, P95 latency 1.20 s.",
      },
    ]);
    expect(
      buildTradeoffSummaryParts([at(multiItems, 1)], correctnessMetric, latencyMetric, factors)
    ).toEqual([
      {
        role: "Incumbent",
        label: "harness=legacy, model=gpt-4, rules=v1",
        configId: "cfg-2",
        hasStack: true,
        metrics: "Correctness 80.0%, P95 latency 1.80 s.",
      },
    ]);
    expect(
      buildTradeoffSummaryParts(multiItems, correctnessMetric, latencyMetric, factors)
    ).toEqual([
      {
        role: "Recommended",
        label: "harness=own, model=claude-3-5, rules=v4",
        configId: "cfg-1",
        hasStack: true,
        metrics: "Correctness 85.0%, P95 latency 1.20 s.",
      },
      {
        role: "Incumbent",
        label: "harness=legacy, model=gpt-4, rules=v1",
        configId: "cfg-2",
        hasStack: true,
        metrics: "Correctness 80.0%, P95 latency 1.80 s.",
      },
    ]);
  });

  it("falls back to config_id in the summary only when an item has no options", () => {
    const noOptionsSeparate: TradeoffItem[] = [
      { ...at(sampleItems, 0), options: {} },
      { ...at(sampleItems, 1), options: null as unknown as Record<string, string> },
    ];
    expect(
      buildTradeoffSummaryParts(noOptionsSeparate, correctnessMetric, latencyMetric)
    ).toEqual([
      {
        role: "Recommended",
        label: "cfg-1",
        configId: "cfg-1",
        hasStack: false,
        metrics: "Correctness 85.0%, P95 latency 1.20 s.",
      },
      {
        role: "Incumbent",
        label: "cfg-2",
        configId: "cfg-2",
        hasStack: false,
        metrics: "Correctness 80.0%, P95 latency 1.80 s.",
      },
    ]);

    const noOptionsBoth: TradeoffItem[] = [
      { ...at(sampleItems, 0), options: {}, is_incumbent: true },
    ];
    expect(
      buildTradeoffSummaryParts(noOptionsBoth, correctnessMetric, latencyMetric, ["model"])
    ).toEqual([
      {
        role: "Recommended and incumbent",
        label: "cfg-1",
        configId: "cfg-1",
        hasStack: false,
        metrics: "Correctness 85.0%, P95 latency 1.20 s.",
      },
    ]);
  });
});

describe("Factor effect builders with the real toy3 values", () => {
  const factors = buildEffectFactors(TOY3_FACTOR_EFFECTS);

  it("keeps the API's factor order, option order and range", () => {
    expect(factors.map((f) => f.factor)).toEqual(["harness", "model", "prompt", "rules"]);
    expect(factors.map((f) => f.range)).toEqual([
      9049.7922,
      978.366368,
      4517.991679,
      1685.236695,
    ]);
    expect(factors[0]!.options.map((o) => o.name)).toEqual([
      "crew",
      "graph-a",
      "graph-b",
      "legacy",
      "own",
    ]);
    expect(factors[0]!.options.map((o) => o.value)).toEqual([
      40070.6542,
      44668.4058,
      45532.465367,
      36482.673167,
      44377.149167,
    ]);
  });

  it("uses one value domain for every panel and anchors it at zero", () => {
    const domain = effectDomain(factors);
    expect(domain[0]).toBe(0);
    expect(domain[1]).toBeCloseTo(45532.465367, 6);
    expect(effectPercent(domain[0], domain)).toBe(0);
    expect(effectPercent(domain[1], domain)).toBe(100);
    expect(effectPercent(36482.673167, domain)).toBeCloseTo(80.12, 1);
  });

  it("draws evenly spaced shared-axis ticks", () => {
    const domain = effectDomain(factors);
    const ticks = effectTicks(domain);
    expect(ticks).toHaveLength(3);
    expect(ticks[0]).toBe(0);
    expect(ticks[2]).toBe(domain[1]);
  });

  it("keeps an untrusted option name as literal text", () => {
    const xss = '<img src=x onerror=window.__xss=1>';
    const built = buildEffectFactors({
      model: { by_option: { [xss]: 1 }, range: 0 },
    });
    expect(built[0]!.options[0]!.name).toBe(xss);
  });
});
