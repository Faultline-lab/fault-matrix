import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent, within } from "@testing-library/react";
import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router";
import { EffectsView } from "./EffectsView";
import type { ResultsResponse } from "../api/queries";
import { at } from "../test-utils";

// Mock EChart to inspect the painted option without a canvas.
let lastEChartOption: any = null;
// Keyed by aria-label: a re-render overwrites in place and keeps panel order.
const panelOptions = new Map<string, any>();
vi.mock("../components/chart/EChart", () => ({
  EChart: (props: any) => {
    lastEChartOption = props.option;
    panelOptions.set(props.ariaLabel, props.option);
    return <div data-testid="mock-echart" aria-label={props.ariaLabel} />;
  },
}));

const panelList = () => Array.from(panelOptions.entries());
const panelFor = (factor: string) =>
  panelList().find(([label]) => label.startsWith(`${factor} main effect`))?.[1];

const seriesById = (option: any, id: string) =>
  option?.series?.find((series: any) => series.id === id);

describe("EffectsView", () => {
  let queryClient: QueryClient;

  beforeEach(() => {
    queryClient = new QueryClient({
      defaultOptions: {
        queries: { retry: false },
      },
    });
    lastEChartOption = null;
    panelOptions.clear();
  });

  function renderView(
    resultsData: Partial<ResultsResponse>,
    initialEntry = "/effects"
  ) {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const urlStr = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
        if (urlStr.includes("/api/results")) {
          return new Response(JSON.stringify(resultsData), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response("Not found", { status: 404 });
      })
    );

    const router = createMemoryRouter(
      [
        {
          path: "effects",
          element: <EffectsView />,
        },
      ],
      { initialEntries: [initialEntry] }
    );

    return render(
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    );
  }

  it("null factor_effects shows the sentence and still has data-ready", async () => {
    const { container } = renderView({ factor_effects: null });

    await waitFor(() => {
      expect(
        screen.getByText("Factor effects are not available for this result.")
      ).toBeDefined();
    });

    const rootSection = container.querySelector("section[data-ready]");
    expect(rootSection).not.toBeNull();
  });

  it("page header renders the shared PageHeader eyebrow 'Analysis & exploration'", async () => {
    const { container } = renderView({
      metrics: [
        {
          name: "correctness",
          kind: "rate",
          unit: "%",
          direction: "higher",
          default_tie: 0.01,
          default_tie_relative: false,
        },
      ],
      factor_effects: {
        left_out: [],
        left_out_note: null,
        metric: "correctness",
        note: "Indicative",
        factors: {
          model: { by_option: { "claude-3-5": 0.85 }, range: 0 },
        },
      },
    });

    await waitFor(() => {
      expect(container.querySelector("section[data-ready]")).not.toBeNull();
    });
    const heading = screen.getByRole("heading", { level: 1, name: "Factor effects" });
    const header = heading.closest("header")!;
    expect(header).not.toBeNull();
    expect(within(header).getByText("Analysis & exploration")).toBeDefined();
  });

  it("shows exact label 'search estimate (optimistic): from the first race round only' and note verbatim", async () => {
    const mockData: Partial<ResultsResponse> = {
      metrics: [
        {
          name: "correctness",
          kind: "rate",
          unit: "%",
          direction: "higher",
          default_tie: 0.01,
          default_tie_relative: false,
        },
      ],
      factor_effects: {
        left_out: [],
        left_out_note: null,
        metric: "correctness",
        note: "Indicative estimates from balanced first round data.",
        factors: {
          model: {
            by_option: { "claude-3-5": 0.85, "gpt-4": 0.8 },
            range: 0.05,
          },
        },
      },
    };

    renderView(mockData);

    await waitFor(() => {
      expect(
        screen.getByText("search estimate (optimistic): from the first race round only")
      ).toBeDefined();
    });
    expect(
      screen.getByText("Indicative estimates from balanced first round data.")
    ).toBeDefined();
  });

  it("the legend says the axis includes zero, not that it starts at zero", async () => {
    const mockData: Partial<ResultsResponse> = {
      metrics: [
        {
          name: "delta",
          kind: "mean",
          unit: "s",
          direction: "lower",
          default_tie: 0.01,
          default_tie_relative: false,
        },
      ],
      factor_effects: {
        left_out: [],
        left_out_note: null,
        metric: "delta",
        note: "Note text",
        factors: {
          model: { by_option: { "claude-3-5": -0.4, "gpt-4": -0.2 }, range: 0.2 },
        },
      },
    };

    const { container } = renderView(mockData);

    await waitFor(() => {
      expect(container.querySelector("[data-effect-factor]")).not.toBeNull();
    });

    // Every value is negative, so the drawn axis starts below zero.
    expect(screen.getByText("Shared value axis, includes zero")).toBeDefined();
    expect(screen.queryByText(/starts at zero/)).toBeNull();
  });

  it("the factor headings are h2, so the outline does not skip from the h1", async () => {
    const mockData: Partial<ResultsResponse> = {
      metrics: [
        {
          name: "correctness",
          kind: "rate",
          unit: "fraction",
          direction: "higher",
          default_tie: 0.01,
          default_tie_relative: false,
        },
      ],
      factor_effects: {
        left_out: [],
        left_out_note: null,
        metric: "correctness",
        note: "Note text",
        factors: {
          model: { by_option: { "claude-3-5": 0.85, "gpt-4": 0.8 }, range: 0.05 },
        },
      },
    };

    const { container } = renderView(mockData);

    await waitFor(() => {
      expect(
        screen.getByRole("heading", { level: 2, name: "model" })
      ).toBeDefined();
    });
    expect(
      screen.getByRole("heading", { level: 1, name: "Factor effects" })
    ).toBeDefined();
    expect(container.querySelectorAll("h3")).toHaveLength(0);

    fireEvent.mouseDown(screen.getByRole("tab", { name: "Table" }), { button: 0 });
    await waitFor(() => {
      expect(screen.getByRole("table")).toBeDefined();
    });
    expect(
      screen.getByRole("heading", { level: 2, name: "model" })
    ).toBeDefined();
  });

  it("the range row spans the API's own option extremes on the shared axis", async () => {
    const mockData: Partial<ResultsResponse> = {
      metrics: [
        {
          name: "correctness",
          kind: "rate",
          unit: "fraction",
          direction: "higher",
          default_tie: 0.01,
          default_tie_relative: false,
        },
      ],
      factor_effects: {
        left_out: [],
        left_out_note: null,
        metric: "correctness",
        note: "Note text",
        factors: {
          wide_factor: { by_option: { only: 0.9 }, range: 0 },
          // 1.1% of the shared 0..90% axis: a two-pixel span without decoration.
          model: { by_option: { wide: 0.6, narrow: 0.61 }, range: 0.01 },
        },
      },
    };

    renderView(mockData);

    await waitFor(() => {
      expect(panelOptions.size).toBe(2);
    });

    const model = panelFor("model");
    expect(model).toBeDefined();
    // The span starts at the lowest option mean and ends at the highest; the
    // range value itself is the API's.
    expect(seriesById(model, "range").data).toEqual([
      [0.6, 0],
      [0.61, 0],
    ]);
    // A single-valued factor draws one tick, not a zero-length line.
    const wideFactor = panelFor("wide_factor");
    expect(seriesById(wideFactor, "range").data).toEqual([[0.9, 0]]);
    expect(seriesById(wideFactor, "range").symbolSize).toEqual([2, 10]);
  });

  it("every panel shares one value axis including zero", async () => {
    const mockData: Partial<ResultsResponse> = {
      metrics: [
        {
          name: "correctness",
          kind: "rate",
          unit: "fraction",
          direction: "higher",
          default_tie: 0.01,
          default_tie_relative: false,
        },
      ],
      factor_effects: {
        left_out: [],
        left_out_note: null,
        metric: "correctness",
        note: "Note text",
        factors: {
          model: { by_option: { a: 0.6, b: 0.7, c: 0.8 }, range: 0.2 },
          rules: { by_option: { x: 0.5 }, range: 0 },
        },
      },
    };

    const { container } = renderView(mockData);

    await waitFor(() => {
      expect(panelOptions.size).toBe(2);
    });

    // Equal panel heights in every row, so the plots line up.
    expect(
      container.querySelector("[data-effect-factor]")!.closest(".grid")!.className
    ).toContain("md:auto-rows-fr");

    const [first, second] = panelList();
    expect(first![1].xAxis.min).toBe(0);
    expect(first![1].xAxis.max).toBe(0.8);
    expect(second![1].xAxis.min).toBe(first![1].xAxis.min);
    expect(second![1].xAxis.max).toBe(first![1].xAxis.max);
    expect(second![1].xAxis.splitNumber).toBe(first![1].xAxis.splitNumber);
  });

  it("renders one panel per factor and the options in API key order, on one shared axis", async () => {
    const mockData: Partial<ResultsResponse> = {
      metrics: [
        {
          name: "correctness",
          kind: "rate",
          unit: "%",
          direction: "higher",
          default_tie: 0.01,
          default_tie_relative: false,
        },
      ],
      factor_effects: {
        left_out: [],
        left_out_note: null,
        metric: "correctness",
        note: "Note text",
        factors: {
          zebra_factor: {
            by_option: { opt_z: 0.6, opt_a: 0.9, opt_m: 0.75 },
            range: 0.3,
          },
          alpha_factor: {
            by_option: { second_z: 0.5, first_a: 0.8 },
            range: 0.3,
          },
        },
      },
    };

    const { container } = renderView(mockData);

    await waitFor(() => {
      expect(container.querySelectorAll("[data-effect-factor]").length).toBe(2);
    });

    const panels = Array.from(container.querySelectorAll("[data-effect-factor]"));
    expect(panels.map((panel) => panel.getAttribute("data-effect-factor"))).toEqual([
      "zebra_factor",
      "alpha_factor",
    ]);

    // The API's option order and values are the drawn dot data, nothing else.
    const zebra = seriesById(panelFor("zebra_factor"), "mean");
    expect(zebra.data.map((point: any) => point.item.option)).toEqual([
      "opt_z",
      "opt_a",
      "opt_m",
    ]);
    expect(zebra.data.map((point: any) => point.value)).toEqual([
      [0.6, 1],
      [0.9, 2],
      [0.75, 3],
    ]);

    // Range comes from the API, shown on the panel.
    expect(
      within(at(panels, 0) as HTMLElement).getAllByText(/range 30\.0%/).length
    ).toBeGreaterThan(0);

    // One shared value domain for every panel: the same first and last tick.
    // The max is the clean step above the API's 0.9 (P1 tick-collision fix).
    const [firstPanel, secondPanel] = panelList();
    expect(firstPanel![1].xAxis.max).toBe(1);
    expect(secondPanel![1].xAxis.max).toBe(1);
    expect(firstPanel![1].xAxis.min).toBe(0);
    expect(secondPanel![1].xAxis.min).toBe(0);
  });

  it("the legend toggles a series in every panel with the keyboard", async () => {
    const mockData: Partial<ResultsResponse> = {
      metrics: [
        {
          name: "correctness",
          kind: "rate",
          unit: "fraction",
          direction: "higher",
          default_tie: 0.01,
          default_tie_relative: false,
        },
      ],
      factor_effects: {
        left_out: [],
        left_out_note: null,
        metric: "correctness",
        note: "Note text",
        factors: {
          model: { by_option: { a: 0.6, b: 0.7 }, range: 0.1 },
          rules: { by_option: { x: 0.5 }, range: 0 },
        },
      },
    };

    renderView(mockData);

    await waitFor(() => {
      expect(panelOptions.size).toBe(2);
    });

    const toggle = screen.getByRole("button", {
      name: "Option mean (API value)",
    });
    expect(toggle.getAttribute("aria-pressed")).toBe("true");
    expect(seriesById(panelFor("model"), "mean").data.length).toBe(2);

    fireEvent.click(toggle);

    expect(toggle.getAttribute("aria-pressed")).toBe("false");
    // Both panels obey the one legend.
    for (const [, option] of panelList()) {
      expect(seriesById(option, "mean").data).toEqual([]);
      expect(seriesById(option, "range").data.length).toBeGreaterThan(0);
    }

    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-pressed")).toBe("true");
    expect(seriesById(panelFor("model"), "mean").data.length).toBe(2);
  });

  it("FIX4: says must-dropped configurations are left out and names them from the API", async () => {
    const mockData: Partial<ResultsResponse> = {
      metrics: [
        {
          name: "net_value_per_month",
          kind: "mean",
          unit: "USD",
          direction: "higher",
          default_tie: 0,
          default_tie_relative: false,
        },
      ],
      factor_effects: {
        metric: "net_value_per_month",
        note: "indicative",
        factors: {
          prompt: { by_option: { "p1-terse": 71938.14, "p2-sop": 40932.87 }, range: 31005.27 },
        },
        left_out: [{ config_id: "c4", must: "latency_p95_s" }],
        left_out_note:
          "left out: 1 configuration dropped for failing a must (e.g. latency_p95_s)",
      },
    };

    renderView(mockData);

    await waitFor(() => {
      expect(
        screen.getByText(
          /one vote per configuration; configurations dropped for failing a must are left out/
        )
      ).toBeDefined();
    });
    expect(screen.getByText(/measured in the first race round/)).toBeDefined();
    expect(
      screen.getByText(
        "left out: 1 configuration dropped for failing a must (e.g. latency_p95_s)"
      )
    ).toBeDefined();
    expect(screen.queryByText(/dropped later still count/)).toBeNull();
  });

  it("F6: labels a rate metric's unit as % in the description", async () => {
    const mockData: Partial<ResultsResponse> = {
      metrics: [
        {
          name: "correctness",
          kind: "rate",
          unit: "fraction",
          direction: "higher",
          default_tie: 0.01,
          default_tie_relative: false,
        },
      ],
      factor_effects: {
        left_out: [],
        left_out_note: null,
        metric: "correctness",
        note: "Note text",
        factors: {
          model: {
            by_option: { "claude-3-5": 0.85 },
            range: 0,
          },
        },
      },
    };

    renderView(mockData);

    await waitFor(() => {
      expect(screen.getByText(/^Main effects on Correctness \(%\)\./)).toBeDefined();
    });
  });

  it("F7: a factor with no options draws no Infinity", async () => {
    const mockData: Partial<ResultsResponse> = {
      metrics: [
        {
          name: "correctness",
          kind: "rate",
          unit: "fraction",
          direction: "higher",
          default_tie: 0.01,
          default_tie_relative: false,
        },
      ],
      factor_effects: {
        left_out: [],
        left_out_note: null,
        metric: "correctness",
        note: "Note text",
        factors: {
          empty_factor: { by_option: {}, range: 0 },
        },
      },
    };

    const { container } = renderView(mockData);

    await waitFor(() => {
      expect(container.querySelector('[data-effect-factor="empty_factor"]')).not.toBeNull();
    });
    expect(container.innerHTML).not.toContain("Infinity");
    expect(container.innerHTML).not.toContain("-Infinity");
  });

  it("A7: the KPI strip has no browser-picked widest factor, only labelled tallies", async () => {
    const mockData: Partial<ResultsResponse> = {
      metrics: [
        {
          name: "correctness",
          kind: "rate",
          unit: "fraction",
          direction: "higher",
          default_tie: 0.01,
          default_tie_relative: false,
        },
      ],
      factor_effects: {
        left_out: [{ config_id: "c4", must: "latency_p95_s" }],
        left_out_note: null,
        metric: "correctness",
        note: "Note text",
        factors: {
          model: { by_option: { a: 0.6, b: 0.7 }, range: 0.1 },
          rules: { by_option: { x: 0.5 }, range: 0.1 },
        },
      },
    };

    renderView(mockData);

    await waitFor(() => {
      expect(panelOptions.size).toBe(2);
    });

    // No tile picks a "widest" factor in the browser.
    expect(screen.queryByText("Widest range")).toBeNull();

    // The counts that remain are tallies, and each caption says what it counts.
    const tileValue = (caption: string) =>
      screen.getByText(caption).parentElement!.querySelector("strong")!.textContent;
    expect(tileValue("counted from the API's factor list")).toBe("2");
    expect(tileValue("counted from the API's option means")).toBe("3");
    expect(tileValue("counted from the API's left-out list")).toBe("1");
  });

  it("table toggle shows one table per factor with the same rows in API order", async () => {
    const mockData: Partial<ResultsResponse> = {
      metrics: [
        {
          name: "correctness",
          kind: "rate",
          unit: "%",
          direction: "higher",
          default_tie: 0.01,
          default_tie_relative: false,
        },
      ],
      factor_effects: {
        left_out: [],
        left_out_note: null,
        metric: "correctness",
        note: "Note text",
        factors: {
          my_factor: {
            by_option: { opt_z: 0.6, opt_a: 0.9, opt_m: 0.75 },
            range: 0.3,
          },
        },
      },
    };

    renderView(mockData);

    await waitFor(() => {
      expect(screen.getByRole("tab", { name: "Table" })).toBeDefined();
    });

    fireEvent.mouseDown(screen.getByRole("tab", { name: "Table" }), { button: 0 });

    await waitFor(() => {
      expect(screen.getByRole("table")).toBeDefined();
    });

    const rows = screen.getAllByRole("row");
    expect(at(rows, 1).textContent).toContain("opt_z");
    expect(at(rows, 1).textContent).toContain("60.0%");
    expect(at(rows, 2).textContent).toContain("opt_a");
    expect(at(rows, 2).textContent).toContain("90.0%");
    expect(at(rows, 3).textContent).toContain("opt_m");
    expect(at(rows, 3).textContent).toContain("75.0%");
  });

  it("P1: money ticks are compact and the axis ends on a clean step, while point labels stay exact", async () => {
    const mockData: Partial<ResultsResponse> = {
      metrics: [
        {
          name: "monthly_cost_usd",
          kind: "money",
          unit: "USD/month",
          direction: "lower",
          default_tie: 0.01,
          default_tie_relative: false,
        },
      ],
      factor_effects: {
        left_out: [],
        left_out_note: null,
        metric: "monthly_cost_usd",
        note: "Indicative estimates from balanced first round data.",
        factors: {
          model: {
            by_option: { "claude-3-5": 71966.98, "gpt-4": 12000 },
            range: 59966.98,
          },
        },
      },
    };

    renderView(mockData);

    await waitFor(() => {
      expect(panelFor("model")).toBeDefined();
    });

    const option = panelFor("model");
    // The exact API mean no longer forces an unrounded max tick beside $60,000.
    expect(option.xAxis.max).toBe(80000);
    expect(option.xAxis.min).toBe(0);
    // Axis ticks are compact so they cannot collide at 390 px; the axis title
    // and the tooltip still carry the unit and the exact value.
    const axis = option.xAxis.axisLabel;
    expect(axis.hideOverlap).toBe(true);
    expect(axis.formatter(20000)).toBe("$20k");
    expect(axis.formatter(60000)).toBe("$60k");
    // Point labels and the table keep the API's exact value.
    const mean = option.series.find((series: any) => series.id === "mean");
    expect(mean.label.formatter({ value: [71966.98] })).toBe("$71,966.98");
  });
});
