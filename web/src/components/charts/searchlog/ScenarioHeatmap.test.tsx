import { describe, it, expect, vi } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import type { components } from "../../../api/schema";
import { ScenarioHeatmap, scenarioHeatmapOption } from "./ScenarioHeatmap";
import { echarts } from "../../chart/echarts";
import { HEATMAP_MAX_MIX, HEATMAP_MIN_MIX } from "./builders";

let lastOption: any = null;
vi.mock("../../chart/EChart", () => ({
  EChart: (props: any) => {
    lastOption = props.option;
    return <div data-testid="mock-echart" aria-label={props.ariaLabel} />;
  },
}));

type ScenarioMatrixPage = components["schemas"]["ScenarioMatrixPage"];

const INDEX_CSS = readFileSync(join(process.cwd(), "src", "index.css"), "utf8");

function hexTokens(block: string): Record<string, string> {
  const tokens: Record<string, string> = {};
  for (const match of block.matchAll(/--(color-[a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)) {
    tokens[match[1]!] = match[2]!.toLowerCase();
  }
  return tokens;
}

function luminance(hex: string): number {
  const channels = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const linear = channels.map((c) =>
    c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  );
  return 0.2126 * linear[0]! + 0.7152 * linear[1]! + 0.0722 * linear[2]!;
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi! + 0.05) / (lo! + 0.05);
}

const light = hexTokens(INDEX_CSS.match(/@theme\s*\{([\s\S]*?)\n\}/)?.[1] ?? "");
const dark = hexTokens(
  INDEX_CSS.match(/@media \(prefers-color-scheme: dark\)\s*\{\s*:root\s*\{([\s\S]*?)\n  \}/)?.[1] ?? ""
);

const PAGE: ScenarioMatrixPage = {
  scenarios: ["billing-11", "billing-12", "billing-13", "billing-14"],
  items: [
    {
      config_id: "cfg-001",
      options: {},
      cells: {
        "billing-11": { runs: 2, successes: 2, violations: 0, errors: 0, success_rate: 1 },
        "billing-12": { runs: 1, successes: 0, violations: 0, errors: 1, success_rate: null },
        // billing-13 is not in the API's cells at all: no run, not an unknown rate.
        "billing-14": { runs: 4, successes: 2, violations: 0, errors: 2, success_rate: 0.5 },
      },
    },
  ],
  total: 1,
  offset: 0,
  limit: 25,
};

describe("ScenarioHeatmap legend and marks", () => {
  it("draws the legend's ramp from the scale's own end values", () => {
    render(
      <MemoryRouter>
        <ScenarioHeatmap page={PAGE} />
      </MemoryRouter>
    );

    const legend = document.querySelector('[data-chart-legend="scenario-heatmap"]');
    expect(legend).not.toBeNull();
    const ramp = legend!.querySelector<HTMLElement>("[aria-hidden='true']")!;
    expect(ramp.style.backgroundImage).toContain(`${HEATMAP_MIN_MIX}%`);
    expect(ramp.style.backgroundImage).toContain(`${HEATMAP_MAX_MIX}%`);

    expect(screen.getByText("0%")).toBeDefined();
    expect(screen.getByText("50%")).toBeDefined();
    expect(screen.getByText("100%")).toBeDefined();
    expect(screen.getByText("no success rate (unknown)")).toBeDefined();
    expect(screen.getByText("no run (not in the response)")).toBeDefined();
    expect(screen.getByText("runner errors")).toBeDefined();
  });

  it("distinguishes a cell the API does not return (no run) from a null rate (unknown)", () => {
    render(
      <MemoryRouter>
        <ScenarioHeatmap page={PAGE} />
      </MemoryRouter>
    );

    const unknown = document.querySelector<HTMLElement>('[data-cell="0-1"]')!;
    expect(unknown.textContent).toContain("unknown");
    expect(unknown.style.backgroundImage).toContain("--color-border-strong");

    // The API returned no cell for billing-13: that is "no run", not "unknown".
    const missing = document.querySelector<HTMLElement>('[data-cell="0-2"]')!;
    expect(missing.getAttribute("data-not-run")).toBe("true");
    expect(missing.textContent).toContain("no run");
    expect(missing.getAttribute("title")).toBe("no run with this scenario in the results file");
    expect(missing.style.backgroundImage).toBe("");
    expect(missing.className).toContain("border-dashed");
  });

  it("fills a cell from the ramp and hatches a null rate with the 3:1 mark colour", () => {
    render(
      <MemoryRouter>
        <ScenarioHeatmap page={PAGE} />
      </MemoryRouter>
    );

    const filled = document.querySelector<HTMLElement>('[data-cell="0-0"]')!;
    expect(filled.style.backgroundColor).toContain(`${HEATMAP_MAX_MIX}%`);
    // The cell's boundary is the mark that carries it: border-default is >= 3:1.
    expect(filled.className).toContain("border-border-default");

    const unknown = document.querySelector<HTMLElement>('[data-cell="0-1"]')!;
    expect(unknown.style.backgroundImage).toContain("--color-border-strong");
  });

  it("keeps every mark boundary at least 3:1 on the surface in both themes", () => {
    for (const [scheme, tokens] of [
      ["light", light],
      ["dark", dark],
    ] as const) {
      for (const role of ["color-border-default", "color-border-strong"]) {
        const ratio = contrast(tokens[role]!, tokens["color-surface"]!);
        expect(ratio, `${scheme} ${role} on surface (${ratio.toFixed(2)}:1)`).toBeGreaterThanOrEqual(
          3
        );
      }
    }
  });

  it("names the scenarios instead of printing browser-computed counts (rule h)", () => {
    render(
      <MemoryRouter>
        <ScenarioHeatmap page={PAGE} />
      </MemoryRouter>
    );

    const caption = document.querySelector("p.text-2xs")!;
    expect(caption.textContent).toContain("The table scrolls horizontally");
    expect(caption.textContent).not.toMatch(/\d+ scenarios shown/);

    const summary = document.querySelector("p.sr-only")!;
    expect(summary.textContent).not.toMatch(/\d+ of \d+ configurations, from \d+ to \d+/);
    expect(summary.textContent).toContain("Each cell is the success rate");
  });

  it("shows the whole scenario name in the column header (V4)", () => {
    render(
      <MemoryRouter>
        <ScenarioHeatmap page={PAGE} />
      </MemoryRouter>
    );

    const header = screen.getByText("billing-11", { selector: "th span" });
    expect(header.getAttribute("class") ?? "").not.toContain("max-w-[5.5rem]");
    expect(header.getAttribute("class") ?? "").not.toContain("truncate");
  });
});

describe("ScenarioHeatmap ECharts option", () => {
  it("draws an ECharts heatmap whose data are the API's cells, in API order", () => {
    const option = scenarioHeatmapOption(PAGE, "light");

    const heatmaps = option.series.filter((series: any) => series.type === "heatmap");
    expect(heatmaps).toHaveLength(1);
    expect(option.xAxis.data).toEqual(PAGE.scenarios);
    expect(option.yAxis.data).toEqual(PAGE.items.map((row) => row.config_id));

    const rates = option.series.find((series: any) => series.id === "rates");
    const noRate = option.series.find((series: any) => series.id === "no-rate");
    expect(rates.data.map((d: any) => d.value)).toEqual([
      [0, 0, 1],
      [3, 0, 0.5],
    ]);
    // The null-rate and not-run cells are a non-heatmap series, so no second
    // heatmap needs a visualMap and every cell still draws.
    expect(noRate.type).toBe("custom");
    expect(typeof noRate.renderItem).toBe("function");
    expect(noRate.data.map((d: any) => [d.value, d.notRun])).toEqual([
      [[1, 0, null], false],
      [[2, 0, null], true],
    ]);

    // One cell per configuration × scenario; none is dropped from the chart.
    expect(rates.data.length + noRate.data.length).toBe(
      PAGE.items.length * PAGE.scenarios.length
    );

    expect(option.visualMap.min).toBe(0);
    expect(option.visualMap.max).toBe(1);
    expect(option.visualMap.seriesIndex).toBe(0);
    expect(option.visualMap.inRange.color).toHaveLength(2);
    expect(option.visualMap.inRange.color[0]).not.toBe(
      option.visualMap.inRange.color[1]
    );
  });

  it("renders a numeric cell, an unknown cell, a no-run cell and the runner-error mark", () => {
    const chart = echarts.init(null, null, {
      renderer: "svg",
      ssr: true,
      width: 800,
      height: 400,
    });
    try {
      chart.setOption(scenarioHeatmapOption(PAGE, "light"));
      const svg = chart.renderToSVGString();

      // Every cell keeps its visible text; ECharts draws nothing for a null value.
      expect(svg).toContain("100.0%");
      expect(svg).toContain("50.0%");
      expect(svg).toContain("unknown");
      expect(svg).toContain("no run");
      expect(svg).toMatch(/50\.0%\s*!/);
      expect(svg).toMatch(/unknown\s*!/);
    } finally {
      chart.dispose();
    }
  });

  it("renders the heatmap above the accessible table of the same values", () => {
    lastOption = null;
    const { container } = render(
      <MemoryRouter>
        <ScenarioHeatmap page={PAGE} />
      </MemoryRouter>
    );

    const chart = container.querySelector('[data-chart="scenario-heatmap"]')!;
    const echart = chart.querySelector('[data-testid="mock-echart"]');
    const table = chart.querySelector("table");
    expect(echart).not.toBeNull();
    expect(table).not.toBeNull();
    expect(
      echart!.compareDocumentPosition(table!) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
    expect(lastOption.series.some((series: any) => series.type === "heatmap")).toBe(true);
    expect(table!.textContent).toContain("100.0%");
  });
});
