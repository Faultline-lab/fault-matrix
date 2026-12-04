import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, render, screen, waitFor, fireEvent, within } from "@testing-library/react";
import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router";
import { TradeoffsView } from "./TradeoffsView";
import type { ResultsResponse } from "../api/queries";
import type { TradeoffResponse } from "../api/tradeoffQueries";
import { TRADEOFF_DEFAULTS } from "../api/defaults";
import { at } from "../test-utils";
import { CHART_COLORS } from "../lib/tradeoff";

Element.prototype.hasPointerCapture ??= () => false;
Element.prototype.setPointerCapture ??= () => {};
Element.prototype.scrollIntoView ??= () => {};

// Mock EChart to inspect option and ariaLabel without canvas
let lastEChartOption: any = null;
let lastEChartProps: any = null;
vi.mock("../components/chart/EChart", () => ({
  EChart: (props: any) => {
    lastEChartOption = props.option;
    lastEChartProps = props;
    return (
      <div data-testid="mock-echart" aria-label={props.ariaLabel}>
        {props.ariaLabel}
      </div>
    );
  },
}));

describe("TradeoffsView", () => {
  let queryClient: QueryClient;
  let fetchCalls: string[] = [];
  let resultsResponse: Partial<ResultsResponse>;
  let tradeoffResponse: TradeoffResponse;

  const sampleResults: Partial<ResultsResponse> = {
    factors: {
      model: ["claude-3-5", "gpt-4", "gemini"],
    },
    recommendation: { config_id: "cfg-1" } as any,
    incumbent: { config_id: "cfg-2" } as any,
    metrics: [
      {
        name: "correctness",
        kind: "rate",
        unit: "fraction",
        direction: "higher",
        default_tie: 0.01,
        default_tie_relative: false,
      },
      {
        name: "latency_p95_s",
        kind: "mean",
        unit: "s",
        direction: "lower",
        default_tie: 0.1,
        default_tie_relative: false,
      },
      {
        name: "monthly_cost_usd",
        kind: "money",
        unit: "USD/month",
        direction: "lower",
        default_tie: 0.01,
        default_tie_relative: false,
      },
    ],
  };

  const sampleTradeoffData: TradeoffResponse = {
    total: 4,
    items: [
      {
        config_id: "cfg-1",
        options: { model: "claude-3-5" },
        x: { value: 0.9, interval: [0.85, 0.95], interval_kind: "estimate", scope: null, scope_label: null },
        y: { value: 1.2, interval: [1.0, 1.4], interval_kind: "estimate", scope: null, scope_label: null },
        is_incumbent: false,
        is_recommended: true,
        all_met: true,
        pareto: true,
      },
      {
        config_id: "cfg-2",
        options: { model: "gpt-4" },
        x: { value: 0.82, interval: [0.78, 0.86], interval_kind: "estimate", scope: null, scope_label: null },
        y: { value: 1.6, interval: [1.4, 1.8], interval_kind: "estimate", scope: null, scope_label: null },
        is_incumbent: true,
        is_recommended: false,
        all_met: true,
        pareto: false,
      },
      {
        config_id: "cfg-3-null",
        options: { model: "gemini" },
        x: { value: null, interval: null, interval_kind: null, scope: null, scope_label: null },
        y: { value: 2.0, interval: null, interval_kind: null, scope: null, scope_label: null },
        is_incumbent: false,
        is_recommended: false,
        all_met: false,
        pareto: false,
      },
      {
        config_id: "cfg-4-ordinary",
        options: { model: "mistral" },
        x: { value: 0.7, interval: [0.65, 0.75], interval_kind: "estimate", scope: null, scope_label: null },
        y: { value: 2.2, interval: [2.0, 2.4], interval_kind: "estimate", scope: null, scope_label: null },
        is_incumbent: false,
        is_recommended: false,
        all_met: true,
        pareto: false,
      },
    ],
  };

  beforeEach(() => {
    lastEChartOption = null;
    lastEChartProps = null;
    fetchCalls = [];
    resultsResponse = sampleResults;
    tradeoffResponse = sampleTradeoffData;
    queryClient = new QueryClient({
      defaultOptions: {
        queries: { retry: false },
      },
    });

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const urlStr = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
        fetchCalls.push(urlStr);

        if (urlStr.includes("/api/results")) {
          return new Response(JSON.stringify(resultsResponse), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }

        if (urlStr.includes("/api/tradeoff")) {
          return new Response(JSON.stringify(tradeoffResponse), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }

        return new Response("Not found", { status: 404 });
      })
    );
  });

  function renderView(initialEntry = "/tradeoffs") {
    const router = createMemoryRouter(
      [
        {
          path: "tradeoffs",
          element: <TradeoffsView />,
        },
        {
          path: "config/:configId",
          element: <div data-testid="config-route" />,
        },
      ],
      { initialEntries: [initialEntry] }
    );

    return {
      router,
      ...render(
        <QueryClientProvider client={queryClient}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      ),
    };
  }

  it("with no ?x / ?y the request URL has no x or y parameter; data-ready is present when loaded", async () => {
    const { container } = renderView("/tradeoffs");

    await waitFor(() => {
      expect(screen.getByTestId("mock-echart")).toBeDefined();
    });

    const rootSection = container.querySelector("section[data-ready]");
    expect(rootSection).not.toBeNull();

    const tradeoffCall = fetchCalls.find((call) => call.includes("/api/tradeoff"));
    expect(tradeoffCall).toBeDefined();
    expect(tradeoffCall).not.toContain("x=");
    expect(tradeoffCall).not.toContain("y=");

    // The summary is the API's own recommended and incumbent values, using readable stack labels
    // visibly while preserving raw config ids in title and sr-only.
    const visibleText = (el: Element) =>
      Array.from(el.childNodes)
        .filter((n) => n.nodeType === Node.TEXT_NODE)
        .map((n) => n.textContent)
        .join("");
    const recSummary = screen.getByText(/Recommended model=claude-3-5/);
    const incSummary = screen.getByText(/Incumbent model=gpt-4/);
    expect(visibleText(recSummary)).toBe(
      "Recommended model=claude-3-5: Correctness 90.0%, Monthly cost $1.20/month."
    );
    expect(visibleText(incSummary)).toBe(
      "Incumbent model=gpt-4: Correctness 82.0%, Monthly cost $1.60/month."
    );
    expect(recSummary.getAttribute("title")).toBe("cfg-1");
    expect(incSummary.getAttribute("title")).toBe("cfg-2");
    expect(recSummary.querySelector(".sr-only")?.textContent).toContain("cfg-1");
    expect(incSummary.querySelector(".sr-only")?.textContent).toContain("cfg-2");

    // Display labels plus units, with the raw name on the wrapper's title.
    const xAxisSelect = screen.getByRole("combobox", { name: "X axis" });
    const yAxisSelect = screen.getByRole("combobox", { name: "Y axis" });
    expect(xAxisSelect.textContent).toContain("Correctness (%)");
    expect(yAxisSelect.textContent).toContain("Monthly cost (USD/month)");
    expect(xAxisSelect.closest("[title]")?.getAttribute("title")).toBe(TRADEOFF_DEFAULTS.x);
    expect(yAxisSelect.closest("[title]")?.getAttribute("title")).toBe(TRADEOFF_DEFAULTS.y);
    expect(lastEChartOption.xAxis.name).toBe("Correctness (%)");
  });

  it("page header renders the shared PageHeader eyebrow 'Analysis & exploration'", async () => {
    const { container } = renderView("/tradeoffs");

    await waitFor(() => {
      expect(container.querySelector("section[data-ready]")).not.toBeNull();
    });
    const heading = screen.getByRole("heading", { level: 1, name: "Trade-offs" });
    const header = heading.closest("header")!;
    expect(header).not.toBeNull();
    expect(within(header).getByText("Analysis & exploration")).toBeDefined();
  });

  it("A6: the Pareto KPI is a tally of the API's flags and says so", async () => {
    renderView("/tradeoffs");

    const caption = await screen.findByText(
      "counted from the API's Pareto flags"
    );
    const tile = caption.parentElement!;
    expect(tile.textContent).toContain("Pareto front");
    // One of the fixture's four rows carries pareto=true; the browser only counts it.
    expect(tile.querySelector("strong")?.textContent).toBe("1");
  });

  it("Recommended and Incumbent KPI cards show the readable stack label, keeping the raw id in title and sr-only", async () => {
    renderView("/tradeoffs");

    const stripHeader = await screen.findByText("At a glance");
    const strip = stripHeader.closest("div")!.parentElement!;
    const recTile = within(strip).getByText("Recommended").parentElement!;
    const incTile = within(strip).getByText("Incumbent").parentElement!;

    // Visible caption text uses the readable stack label, not the raw config id.
    const recVisible = recTile.querySelector("span[title]")!;
    const incVisible = incTile.querySelector("span[title]")!;
    expect(recVisible).not.toBeNull();
    expect(incVisible).not.toBeNull();
    expect(recVisible.getAttribute("title")).toBe("cfg-1");
    expect(incVisible.getAttribute("title")).toBe("cfg-2");
    expect(recTile.getAttribute("title")).toBe("cfg-1");
    expect(incTile.getAttribute("title")).toBe("cfg-2");

    // Non-sr-only text shows stack label and excludes the raw config id.
    const visibleText = (el: Element) =>
      Array.from(el.childNodes)
        .filter((n) => n.nodeType === Node.TEXT_NODE)
        .map((n) => n.textContent)
        .join("");
    expect(visibleText(recVisible)).toBe("Correctness · model=claude-3-5");
    expect(visibleText(incVisible)).toBe("Correctness · model=gpt-4");

    // Screen-reader / accessible text still retains the raw id.
    expect(recVisible.querySelector(".sr-only")?.textContent).toContain("cfg-1");
    expect(incVisible.querySelector(".sr-only")?.textContent).toContain("cfg-2");
  });

  it("summary sentence renders Recommended and incumbent stack in factor order with title/sr-only and falls back to config_id when options are empty", async () => {
    const visibleText = (el: Element) =>
      Array.from(el.childNodes)
        .filter((n) => n.nodeType === Node.TEXT_NODE)
        .map((n) => n.textContent)
        .join("");

    resultsResponse = {
      ...sampleResults,
      factors: {
        harness: ["own", "legacy"],
        model: ["claude-3-5", "gpt-4"],
      },
    };
    tradeoffResponse = {
      total: 1,
      items: [
        {
          ...at(sampleTradeoffData.items, 0),
          options: { model: "claude-3-5", harness: "own" },
          is_incumbent: true,
          is_recommended: true,
        },
      ],
    };

    const { unmount } = renderView("/tradeoffs");
    const bothSummary = await screen.findByText(/Recommended and incumbent harness=own, model=claude-3-5/);
    expect(visibleText(bothSummary)).toBe(
      "Recommended and incumbent harness=own, model=claude-3-5: Correctness 90.0%, Monthly cost $1.20/month."
    );
    expect(bothSummary.getAttribute("title")).toBe("cfg-1");
    expect(bothSummary.querySelector(".sr-only")?.textContent).toContain("cfg-1");
    unmount();

    queryClient.clear();
    tradeoffResponse = {
      total: 1,
      items: [
        {
          ...at(sampleTradeoffData.items, 0),
          options: {},
          is_incumbent: false,
          is_recommended: true,
        },
      ],
    };

    renderView("/tradeoffs");
    const fallbackSummary = await screen.findByText(/Recommended cfg-1:/);
    expect(visibleText(fallbackSummary)).toBe(
      "Recommended cfg-1: Correctness 90.0%, Monthly cost $1.20/month."
    );
    expect(fallbackSummary.getAttribute("title")).toBe("cfg-1");
    expect(fallbackSummary.querySelector(".sr-only")).toBeNull();
  });

  it("choosing an axis puts it in the URL and refetches", async () => {
    const { router } = renderView("/tradeoffs");

    await waitFor(() => {
      expect(screen.getByTestId("mock-echart")).toBeDefined();
    });

    const xAxisSelect = screen.getByRole("combobox", { name: "X axis" });
    fireEvent.pointerDown(xAxisSelect, { button: 0, ctrlKey: false, pointerType: "mouse" });
    const option = await screen.findByRole("option", { name: "P95 latency (s)" });
    fireEvent.pointerUp(option, { pointerType: "mouse" });
    fireEvent.click(option);

    await waitFor(() => {
      expect(router.state.location.search).toContain("x=latency_p95_s");
      const refetchedCall = fetchCalls.find((call) => call.includes("/api/tradeoff") && call.includes("x=latency_p95_s"));
      expect(refetchedCall).toBeDefined();
    });
    expect(router.state.location.search).not.toContain("y=");
  });

  it("items with a null coordinate are not in the scatter data and are in the Not plotted list", async () => {
    renderView("/tradeoffs?x=correctness&y=latency_p95_s");

    await waitFor(() => {
      expect(screen.getByTestId("mock-echart")).toBeDefined();
    });

    expect(screen.getByText("Not plotted")).toBeDefined();
    expect(screen.getByText("cfg-3-null")).toBeDefined();
    expect(screen.getByText(/Correctness is unknown/)).toBeDefined();

    expect(lastEChartOption).not.toBeNull();
    const scatterSeries = lastEChartOption.series.filter((s: any) => s.type === "scatter");
    const data = scatterSeries.flatMap((s: any) => s.data);
    expect(data.length).toBe(3);
    const configIds = data.map((d: any) => d.item.config_id);
    expect(new Set(configIds)).toEqual(
      new Set(["cfg-1", "cfg-2", "cfg-4-ordinary"])
    );
    expect(configIds).not.toContain("cfg-3-null");
  });

  it("A4a: shows the search estimate under the summary and above the chart", async () => {
    renderView("/tradeoffs");

    await waitFor(() => {
      expect(screen.getByTestId("mock-echart")).toBeDefined();
    });

    const labels = screen.getAllByText("search estimate (optimistic)");
    expect(labels).toHaveLength(1);
    const chart = screen.getByTestId("mock-echart");
    expect(
      at(labels, 0).compareDocumentPosition(chart) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
  });

  it("A4b: uses the dark scheme's chart colours when the OS asks for dark", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query.includes("prefers-color-scheme: dark"),
      media: query,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      onchange: null,
      dispatchEvent: () => false,
    }));

    renderView("/tradeoffs");

    await waitFor(() => {
      expect(lastEChartOption).not.toBeNull();
    });

    expect(lastEChartOption.xAxis.axisLabel.color).toBe(CHART_COLORS.dark.text);
    expect(lastEChartOption.yAxis.axisLabel.color).toBe(CHART_COLORS.dark.text);
  });

  it("the legend explains the pin drawn when one configuration is both recommended and incumbent", async () => {
    renderView("/tradeoffs");

    await waitFor(() => {
      expect(lastEChartOption).not.toBeNull();
    });

    const group = screen.getByRole("group", { name: "Chart legend" });
    expect(within(group).getByText("Recommended and incumbent")).toBeDefined();
    expect(group.querySelector("[data-series-pin]")).not.toBeNull();
  });

  it("the legend is a keyboard-operable toggle that hides its series", async () => {
    renderView("/tradeoffs");

    await waitFor(() => {
      expect(lastEChartOption).not.toBeNull();
    });

    const recommended = screen.getByRole("button", { name: "Recommended" });
    expect(recommended.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(recommended);

    expect(recommended.getAttribute("aria-pressed")).toBe("false");
    // F8: the off state strikes the label only; the symbol is dimmed, not crossed.
    const symbol = recommended.querySelector("[data-series-symbol]");
    const label = recommended.querySelector("[data-series-label]");
    expect(symbol?.className).not.toContain("line-through");
    expect(symbol?.className).toContain("opacity-40");
    expect(label?.className).toContain("line-through");
    const recommendedSeries = lastEChartOption.series.find((s: any) => s.id === "recommended");
    const recommendedBars = lastEChartOption.series.find(
      (s: any) => s.id === "intervals-recommended"
    );
    expect(recommendedSeries.data).toEqual([]);
    expect(recommendedBars.data).toEqual([]);

    fireEvent.click(recommended);
    expect(recommended.getAttribute("aria-pressed")).toBe("true");
    expect(
      lastEChartOption.series.find((s: any) => s.id === "recommended").data.length
    ).toBe(1);
  });

  it("F2: the Show all intervals switch is off by default and stores its state in the URL", async () => {
    const { router } = renderView("/tradeoffs");

    await waitFor(() => {
      expect(lastEChartOption).not.toBeNull();
    });

    const toggle = screen.getByRole("switch", { name: "Show all intervals" });
    expect(toggle.getAttribute("aria-checked")).toBe("false");
    expect(
      lastEChartOption.series.find((s: any) => s.id === "intervals-other").data
    ).toEqual([]);
    expect(
      lastEChartOption.series.find((s: any) => s.id === "intervals-pareto").data
    ).toEqual([]);
    expect(
      lastEChartOption.series.find((s: any) => s.id === "intervals-recommended").data
    ).toEqual([]);
    expect(
      lastEChartOption.series.find((s: any) => s.id === "intervals-incumbent").data
    ).toEqual([]);

    fireEvent.click(toggle);

    await waitFor(() => {
      expect(router.state.location.search).toContain("intervals=all");
    });
    expect(
      screen
        .getByRole("switch", { name: "Show all intervals" })
        .getAttribute("aria-checked")
    ).toBe("true");
    expect(
      lastEChartOption.series.find((s: any) => s.id === "intervals-other").data
        .length
    ).toBeGreaterThan(0);
    expect(
      lastEChartOption.series.find((s: any) => s.id === "intervals-recommended").data
        .length
    ).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("switch", { name: "Show all intervals" }));
    await waitFor(() => {
      expect(router.state.location.search).not.toContain("intervals=all");
    });
    expect(
      lastEChartOption.series.find((s: any) => s.id === "intervals-other").data
    ).toEqual([]);
    expect(
      lastEChartOption.series.find((s: any) => s.id === "intervals-recommended").data
    ).toEqual([]);
  });

  it("F2: ?intervals=all starts switched on", async () => {
    renderView("/tradeoffs?intervals=all");

    await waitFor(() => {
      expect(lastEChartOption).not.toBeNull();
    });

    expect(
      screen
        .getByRole("switch", { name: "Show all intervals" })
        .getAttribute("aria-checked")
    ).toBe("true");
    expect(
      lastEChartOption.series.find((s: any) => s.id === "intervals-other").data
        .length
    ).toBeGreaterThan(0);
  });

  it("F3: the Highlighted points list is one tab stop in API order and moves the chart highlight", async () => {
    renderView("/tradeoffs");

    await waitFor(() => {
      expect(lastEChartProps).not.toBeNull();
    });

    const list = screen.getByRole("list", { name: "Highlighted points" });
    const buttons = within(list).getAllByRole("button");
    expect(buttons.map((b) => b.getAttribute("data-config-id"))).toEqual([
      "cfg-1",
      "cfg-2",
    ]);
    // cfg-3 is Pareto but has a null coordinate, so it cannot be highlighted.
    expect(buttons.filter((b) => b.tabIndex === 0)).toHaveLength(1);
    expect(lastEChartProps.focusConfigId).toBeNull();

    fireEvent.focus(buttons[1]!);
    expect(lastEChartProps.focusConfigId).toBe("cfg-2");
    expect(lastEChartProps.overlaySeries.data.length).toBeGreaterThan(0);
    expect(buttons[1]!.getAttribute("aria-current")).toBe("true");

    fireEvent.keyDown(buttons[1]!, { key: "ArrowUp" });
    expect(document.activeElement).toBe(buttons[0]);
    await waitFor(() => {
      expect(lastEChartProps.focusConfigId).toBe("cfg-1");
    });
  });

  it("F3: the highlighted chips name the configuration stack, with the raw id in title and aria", async () => {
    renderView("/tradeoffs");

    await waitFor(() => {
      expect(lastEChartProps).not.toBeNull();
    });

    const list = screen.getByRole("list", { name: "Highlighted points" });
    const first = within(list).getAllByRole("button")[0]!;
    // The page's readable configuration label is the visible text, not the raw id.
    expect(first.querySelector("span")?.textContent).toBe("model=claude-3-5");
    expect(first.getAttribute("title")).toBe("cfg-1");
    // The raw id stays in the accessible name and in the hover title.
    expect(first.textContent).toContain("cfg-1");
    expect(first.getAttribute("aria-label")).toBeNull();
  });

  it("F4: the table's identity column is sticky", async () => {
    renderView("/tradeoffs?view=table");

    await waitFor(() => {
      expect(screen.getByRole("table")).toBeDefined();
    });

    const header = screen.getByRole("columnheader", { name: "Configuration" });
    expect(header.className).toContain("sticky");
    expect(header.className).toContain("left-0");
    const firstCell = screen.getAllByRole("row")[1]!.querySelectorAll("td")[1];
    expect(firstCell?.className).toContain("sticky");
    expect(firstCell?.className).toContain("left-0");
  });

  it("N1: the chart comes before the Highlighted points list", async () => {
    renderView("/tradeoffs");

    await waitFor(() => {
      expect(screen.getByTestId("mock-echart")).toBeDefined();
    });

    const chart = screen.getByTestId("mock-echart");
    const list = screen.getByRole("list", { name: "Highlighted points" });
    expect(
      chart.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
  });

  it("N5: the Chart|Table switch is the only table affordance", async () => {
    const { router } = renderView("/tradeoffs");

    await waitFor(() => {
      expect(screen.getByTestId("mock-echart")).toBeDefined();
    });

    // The duplicate "Show as table" link under the chart is gone; the switch stays.
    expect(screen.queryByRole("button", { name: "Show as table" })).toBeNull();
    const tableTab = screen.getByRole("tab", { name: "Table" });
    fireEvent.mouseDown(tableTab, { button: 0 });
    await waitFor(() => {
      expect(router.state.location.search).toContain("view=table");
    });
  });

  it("table toggle lists the /api/tradeoff items in the API's order with their Pareto status", async () => {
    renderView("/tradeoffs?x=correctness&y=latency_p95_s");

    await waitFor(() => {
      expect(screen.getByTestId("mock-echart")).toBeDefined();
    });

    fireEvent.mouseDown(screen.getByRole("tab", { name: "Table" }), { button: 0 });

    await waitFor(() => {
      expect(screen.getByRole("table")).toBeDefined();
    });

    const rows = screen.getAllByRole("row");
    expect(at(rows, 1).textContent).toContain("cfg-1");
    expect(at(rows, 1).textContent).toContain("on the frontier");
    expect(at(rows, 2).textContent).toContain("cfg-2");
    expect(at(rows, 2).textContent).toContain("no");
    expect(at(rows, 3).textContent).toContain("cfg-3-null");
    expect(at(rows, 3).textContent).toContain("no");
    expect(screen.getByRole("tab", { name: "Chart" })).toBeDefined();
    expect(fetchCalls.some((call) => call.includes("/api/leaderboard"))).toBe(false);
  });

  it("no Not plotted section when every configuration is plotted", async () => {
    const plotted = sampleTradeoffData.items.filter(
      (item) => item.x.value !== null && item.y.value !== null
    );
    tradeoffResponse = { total: plotted.length, items: plotted };
    renderView("/tradeoffs");

    await waitFor(() => {
      expect(screen.getByTestId("mock-echart")).toBeDefined();
    });

    expect(screen.queryByRole("heading", { name: "Not plotted" })).toBeNull();
    expect(screen.queryByText("Every configuration is plotted.")).toBeNull();
  });

  it("encodes the API's config_id in every /config link", async () => {
    const weirdId = "cfg 5/#x?y";
    const base = at(sampleTradeoffData.items, 0);
    const item = { ...base, config_id: weirdId };
    const nullItem = { ...at(sampleTradeoffData.items, 2), config_id: `${weirdId}-null` };
    tradeoffResponse = { total: 2, items: [item, nullItem] };

    renderView("/tradeoffs");

    await waitFor(() => {
      expect(screen.getByTestId("mock-echart")).toBeDefined();
    });

    const notPlotted = screen.getByRole("heading", { name: "Not plotted" });
    const listLink = notPlotted.parentElement!.querySelector("a")!;
    expect(listLink.getAttribute("href")).toContain(
      `/config/${encodeURIComponent(`${weirdId}-null`)}`
    );

    fireEvent.mouseDown(screen.getByRole("tab", { name: "Table" }), { button: 0 });
    await waitFor(() => {
      expect(screen.getByRole("table")).toBeDefined();
    });
    const rows = screen.getAllByRole("row");
    expect(
      at(rows, 1).querySelector("a")!.getAttribute("href")
    ).toContain(`/config/${encodeURIComponent(weirdId)}`);
  });

  it("encodes config_id with /, # or ? when clicking a highlighted point chip", async () => {
    const weirdId = "cfg/1#x?y";
    const base = at(sampleTradeoffData.items, 0);
    tradeoffResponse = {
      total: 1,
      items: [{ ...base, config_id: weirdId }],
    };

    const { router } = renderView("/tradeoffs");

    await waitFor(() => {
      expect(screen.getByTestId("mock-echart")).toBeDefined();
    });

    const list = screen.getByRole("list", { name: "Highlighted points" });
    const chip = within(list).getByRole("button");
    fireEvent.click(chip);

    await waitFor(() => {
      expect(router.state.location.pathname).toBe(`/config/${encodeURIComponent(weirdId)}`);
    });
    expect(router.state.location.search).toBe("");
    expect(router.state.location.hash).toBe("");
  });

  it("the pager's total is the API's total, not the browser's item count", async () => {
    tradeoffResponse = { total: 40, items: sampleTradeoffData.items };
    renderView("/tradeoffs?view=table");

    await waitFor(() => {
      expect(screen.getByRole("table")).toBeDefined();
    });

    expect(screen.getByText("Rows 1 to 25 of 40")).toBeDefined();
  });

  it("table shows the slice at the URL's offset from the /api/tradeoff array", async () => {    renderView("/tradeoffs?view=table&offset=2");

    await waitFor(() => {
      expect(screen.getByRole("table")).toBeDefined();
    });

    const rows = screen.getAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(at(rows, 1).textContent).toContain("cfg-3-null");
    expect(at(rows, 2).textContent).toContain("cfg-4-ordinary");
    expect(fetchCalls.some((call) => call.includes("/api/leaderboard"))).toBe(false);
  });

  it("N2: table view has no dead intervals switch and no chart legend", async () => {
    renderView("/tradeoffs?view=table");

    await waitFor(() => {
      expect(screen.getByRole("table")).toBeDefined();
    });

    expect(screen.queryByRole("switch", { name: "Show all intervals" })).toBeNull();
    expect(screen.queryByRole("group", { name: "Chart legend" })).toBeNull();
    // The axis selects do change the table, so they must stay.
    expect(screen.getByRole("combobox", { name: "X axis" })).toBeDefined();
  });

  it("N3: nothing is selected until the user highlights a point, and hover keeps the tab stop", async () => {
    const { container } = renderView("/tradeoffs");

    await waitFor(() => {
      expect(lastEChartProps).not.toBeNull();
    });

    const list = screen.getByRole("list", { name: "Highlighted points" });
    const buttons = within(list).getAllByRole("button");
    expect(buttons.every((b) => b.getAttribute("aria-current") === null)).toBe(true);
    expect(buttons.filter((b) => b.tabIndex === 0)).toHaveLength(1);
    expect(container.querySelector('[aria-live="polite"]')?.textContent).toBe("");

    // Focus selects a chip and moves the one tab stop.
    fireEvent.focus(buttons[1]!);
    expect(buttons[1]!.getAttribute("aria-current")).toBe("true");
    expect(buttons[1]!.tabIndex).toBe(0);

    // The pointer leaving the chart (its tooltip hides) does not wipe that
    // keyboard selection.
    act(() => lastEChartProps.onPointHover(null));
    expect(buttons[1]!.getAttribute("aria-current")).toBe("true");

    // A hovered ordinary point is not in the list: no chip pretends to be selected.
    act(() => lastEChartProps.onPointHover("cfg-4-ordinary"));
    expect(buttons.every((b) => b.getAttribute("aria-current") === null)).toBe(true);
    expect(buttons[1]!.tabIndex).toBe(0);
    expect(container.querySelector('[aria-live="polite"]')?.textContent).toBe("");

    // Hovering a listed point marks that chip, but still does not move the tab stop.
    act(() => lastEChartProps.onPointHover("cfg-1"));
    expect(buttons[0]!.getAttribute("aria-current")).toBe("true");
    expect(buttons[1]!.getAttribute("aria-current")).toBeNull();
    expect(buttons[1]!.tabIndex).toBe(0);
  });

  it("N4: Escape and leaving the list dismiss the pinned tooltip and its intervals", async () => {
    renderView("/tradeoffs");

    await waitFor(() => {
      expect(lastEChartProps).not.toBeNull();
    });

    const list = screen.getByRole("list", { name: "Highlighted points" });
    const buttons = within(list).getAllByRole("button");

    fireEvent.focus(buttons[0]!);
    expect(lastEChartProps.focusConfigId).toBe("cfg-1");
    expect(lastEChartProps.overlaySeries.data.length).toBeGreaterThan(0);

    fireEvent.keyDown(buttons[0]!, { key: "Escape" });
    expect(lastEChartProps.focusConfigId).toBeNull();
    expect(lastEChartProps.overlaySeries.data).toEqual([]);

    fireEvent.focus(buttons[0]!);
    expect(lastEChartProps.focusConfigId).toBe("cfg-1");
    fireEvent.blur(list, { relatedTarget: document.body });
    expect(lastEChartProps.focusConfigId).toBeNull();
    expect(lastEChartProps.overlaySeries.data).toEqual([]);
  });

  it("1b: the table numbers its rows and names the Status and Pareto columns", async () => {
    renderView("/tradeoffs?view=table&offset=2");

    await waitFor(() => {
      expect(screen.getByRole("table")).toBeDefined();
    });

    expect(
      screen.getAllByRole("columnheader").map((header) => header.textContent)
    ).toEqual([
      "#",
      "Configuration",
      "Stack",
      "Status",
      "Correctness",
      "Monthly cost",
      "Pareto front",
    ]);

    const rows = screen.getAllByRole("row");
    // The page begins at the API array's third item.
    expect(
      at(rows, 1).querySelector('[data-column="row"]')?.textContent
    ).toBe("3");
    expect(
      at(rows, 1).querySelector('[data-column="pareto"]')?.textContent
    ).toBe("no");
  });

  it("Partly 4: the sticky identity cell has a boundary and the table names the scroll gesture", async () => {
    renderView("/tradeoffs?view=table");

    await waitFor(() => {
      expect(screen.getByRole("table")).toBeDefined();
    });

    const header = screen.getByRole("columnheader", { name: "Configuration" });
    expect(header.className).toContain("border-r");
    const firstCell = screen
      .getAllByRole("row")[1]!
      .querySelector('td[data-column="configuration"]');
    expect(firstCell?.className).toContain("border-r");
    expect(
      screen.getByText("Scroll sideways to see every column.")
    ).toBeDefined();
  });

  it("N1: below md the chart comes first and the list folds under a disclosure", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query.includes("max-width: 767px"),
      media: query,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      onchange: null,
      dispatchEvent: () => false,
    }));

    renderView("/tradeoffs");

    await waitFor(() => {
      expect(screen.getByTestId("mock-echart")).toBeDefined();
    });

    const chart = screen.getByTestId("mock-echart");
    const details = screen.getByText("Highlighted points").closest("details");
    expect(details).not.toBeNull();
    expect(details!.hasAttribute("open")).toBe(false);
    expect(
      chart.compareDocumentPosition(details!) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Highlighted points" })).toBeNull();
  });

  it("P1: toggle OFF fits x/y domains to plotted points (>= 60% width); toggle ON fits every drawn interval end", async () => {
    tradeoffResponse = {
      total: 3,
      items: [
        {
          config_id: "cfg-rec",
          options: { model: "claude-3-5" },
          x: { value: 0.949, interval: [0.591, 0.989], interval_kind: "rate_bound", scope: "scenario_set", scope_label: "on your scenario set" },
          y: { value: 29.84, interval: [27.34, 32.25], interval_kind: "estimate", scope: null, scope_label: null },
          is_incumbent: true,
          is_recommended: true,
          all_met: true,
          pareto: true,
        },
        {
          config_id: "cfg-pareto",
          options: { model: "gpt-4" },
          x: { value: 0.974, interval: [0.703, 0.998], interval_kind: "rate_bound", scope: "scenario_set", scope_label: "on your scenario set" },
          y: { value: 32.77, interval: [31.15, 34.75], interval_kind: "estimate", scope: null, scope_label: null },
          is_incumbent: false,
          is_recommended: false,
          all_met: true,
          pareto: true,
        },
        {
          config_id: "cfg-other",
          options: { model: "gemini" },
          x: { value: 1.0, interval: [0.837, 1.0], interval_kind: "rate_bound", scope: "scenario_set", scope_label: "on your scenario set" },
          y: { value: 94.92, interval: [89.03, 102.54], interval_kind: "estimate", scope: null, scope_label: null },
          is_incumbent: false,
          is_recommended: false,
          all_met: true,
          pareto: false,
        },
      ],
    };

    renderView("/tradeoffs");

    await waitFor(() => {
      expect(lastEChartOption).not.toBeNull();
    });

    const offXs = lastEChartOption.series
      .filter((series: any) => series.type === "scatter")
      .flatMap((series: any) => series.data.map((point: any) => point.value[0]))
      .filter((value: any) => typeof value === "number");
    const offIntervals = lastEChartOption.series
      .filter((series: any) => String(series.id).startsWith("intervals"))
      .flatMap((series: any) => series.data.filter(Boolean));
    expect(offIntervals).toEqual([]);
    const pLo = Math.min(...offXs);
    const pHi = Math.max(...offXs);
    expect(lastEChartOption.xAxis.min).toBeLessThanOrEqual(pLo);
    expect(lastEChartOption.xAxis.max).toBeGreaterThanOrEqual(pHi);
    expect((pHi - pLo) / (lastEChartOption.xAxis.max - lastEChartOption.xAxis.min)).toBeGreaterThanOrEqual(0.6);

    fireEvent.click(screen.getByRole("switch", { name: "Show all intervals" }));
    await waitFor(() => {
      expect(
        lastEChartOption.series.some(
          (series: any) => series.id?.startsWith("intervals") && series.data.length > 0
        )
      ).toBe(true);
    });

    const onIntervalX = lastEChartOption.series
      .filter((series: any) => String(series.id).startsWith("intervals"))
      .flatMap((series: any) => series.data.filter(Boolean).map((point: any) => point[0]))
      .filter((value: any) => typeof value === "number");
    const onIntervalY = lastEChartOption.series
      .filter((series: any) => String(series.id).startsWith("intervals"))
      .flatMap((series: any) => series.data.filter(Boolean).map((point: any) => point[1]))
      .filter((value: any) => typeof value === "number");
    expect(lastEChartOption.xAxis.min).toBeLessThanOrEqual(Math.min(...offXs, ...onIntervalX));
    expect(lastEChartOption.xAxis.max).toBeGreaterThanOrEqual(Math.max(...offXs, ...onIntervalX));
    expect(lastEChartOption.yAxis.min).toBeLessThanOrEqual(Math.min(...onIntervalY));
    expect(lastEChartOption.yAxis.max).toBeGreaterThanOrEqual(Math.max(...onIntervalY));
  });

  it("Round 2: focusing recommended with Show all intervals OFF keeps domain fixed and emits edge truncation marker carrying true bound", async () => {
    tradeoffResponse = {
      total: 3,
      items: [
        {
          config_id: "cfg-rec",
          options: { model: "claude-3-5" },
          x: { value: 0.949, interval: [0.591, 0.989], interval_kind: "rate_bound", scope: "scenario_set", scope_label: "on your scenario set" },
          y: { value: 29.84, interval: [27.34, 32.25], interval_kind: "estimate", scope: null, scope_label: null },
          is_incumbent: true,
          is_recommended: true,
          all_met: true,
          pareto: true,
        },
        {
          config_id: "cfg-pareto",
          options: { model: "gpt-4" },
          x: { value: 0.974, interval: [0.703, 0.998], interval_kind: "rate_bound", scope: "scenario_set", scope_label: "on your scenario set" },
          y: { value: 32.77, interval: [31.15, 34.75], interval_kind: "estimate", scope: null, scope_label: null },
          is_incumbent: false,
          is_recommended: false,
          all_met: true,
          pareto: true,
        },
        {
          config_id: "cfg-other",
          options: { model: "gemini" },
          x: { value: 1.0, interval: [0.837, 1.0], interval_kind: "rate_bound", scope: "scenario_set", scope_label: "on your scenario set" },
          y: { value: 94.92, interval: [89.03, 102.54], interval_kind: "estimate", scope: null, scope_label: null },
          is_incumbent: false,
          is_recommended: false,
          all_met: true,
          pareto: false,
        },
      ],
    };

    renderView("/tradeoffs");

    await waitFor(() => {
      expect(lastEChartOption).not.toBeNull();
    });

    const initialXMin = lastEChartOption.xAxis.min;
    const initialXMax = lastEChartOption.xAxis.max;
    const initialYMin = lastEChartOption.yAxis.min;
    const initialYMax = lastEChartOption.yAxis.max;
    expect(initialXMin).toBeGreaterThan(0.94);

    const recChip = screen
      .getByRole("list", { name: "Highlighted points" })
      .querySelector('button[data-config-id="cfg-rec"]') as HTMLButtonElement;
    expect(recChip).not.toBeNull();
    fireEvent.focus(recChip);

    // Focusing never rescales the axes.
    expect(lastEChartOption.xAxis.min).toBe(initialXMin);
    expect(lastEChartOption.xAxis.max).toBe(initialXMax);
    expect(lastEChartOption.yAxis.min).toBe(initialYMin);
    expect(lastEChartOption.yAxis.max).toBe(initialYMax);

    // Drawn whisker is clamped to initialXMin and edge marker carries true lower bound 59.1%.
    expect(lastEChartProps.overlaySeries.data[0]).toEqual([initialXMin, 29.84]);
    expect(lastEChartProps.overlaySeries.markPoint.data).toHaveLength(1);
    expect(lastEChartProps.overlaySeries.markPoint.data[0].coord).toEqual([initialXMin, 29.84]);
    expect(lastEChartProps.overlaySeries.markPoint.data[0].value).toBe(0.591);
    expect(lastEChartProps.overlaySeries.markPoint.data[0].label.formatter).toBe("59.1%");

    // Escape clears both interval lines and truncation markers.
    fireEvent.keyDown(recChip, { key: "Escape" });
    expect(lastEChartProps.overlaySeries.data).toEqual([]);
    expect(lastEChartProps.overlaySeries.markPoint.data).toEqual([]);

    // With Show all intervals ON, domain covers 59.1% so focusing emits zero truncation markers.
    fireEvent.click(screen.getByRole("switch", { name: "Show all intervals" }));
    await waitFor(() => {
      expect(lastEChartOption.xAxis.min).toBeLessThanOrEqual(0.591);
    });
    fireEvent.focus(recChip);
    expect(lastEChartProps.overlaySeries.markPoint.data).toEqual([]);
  });
});
