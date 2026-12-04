import React from "react";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { SweetSpotView } from "./SweetSpotView";
import type { ResultsResponse } from "../api/queries";
import type { LeaderboardPage } from "../api/whatIfQueries";

// Capture EChart options rendered by CostOfQualityGraph & TradeoffMapGraph without canvas.
const echartCalls: Array<{ ariaLabel: string; option: any }> = [];
vi.mock("../components/chart/EChart", () => ({
  EChart: (props: any) => {
    echartCalls.push({ ariaLabel: props.ariaLabel, option: props.option });
    return (
      <div
        data-testid={props["data-testid"] ?? "mock-echart"}
        data-echart-label={props.ariaLabel}
        role="img"
        aria-label={props.ariaLabel}
      />
    );
  },
}));

type ItemOverrides = {
  correctness?: number | null;
  violationRate?: number | null;
  costPerRun?: number | null;
  latencyP95?: number | null;
  consistency?: number | null;
  tieGroup?: number | null;
  allMet?: boolean;
  musts?: Array<{ must: string; status: string }>;
  options?: Record<string, string>;
  facts?: Record<string, unknown[]>;
};

function item(id: string, over: ItemOverrides = {}) {
  const value = (entry: number | null | undefined, fallback: number) =>
    entry === undefined ? fallback : entry;
  return {
    config_id: id,
    rank: 1,
    tie_group: over.tieGroup === undefined ? 1 : over.tieGroup,
    all_met: over.allMet ?? true,
    options: over.options ?? { model: id },
    facts: over.facts ?? { residency: ["eu"], licence: ["mit"] },
    metrics: {
      correctness: { value: value(over.correctness, 0.9) },
      violation_rate: { value: value(over.violationRate, 0.01) },
      cost_per_run_usd: { value: value(over.costPerRun, 0.01) },
      latency_p95_s: { value: value(over.latencyP95, 0.8) },
      consistency: { value: value(over.consistency, 0.98) },
    },
    musts: over.musts ?? [],
    distribution: {},
  };
}

function rankResponse(
  candidate: string | null,
  order: string[],
  met: Record<string, boolean> = {},
  outcome?: string,
  tieGroups: Record<string, number | null> = {},
  mustsById: Record<string, Array<{ must: string; status: string }>> = {}
) {
  return {
    outcome: outcome ?? (candidate ? "RECOMMEND" : "NONE"),
    candidate,
    provisional: false,
    search_provisional: false,
    provisional_reason: null,
    leaderboard: order.map((id, index) => ({
      config_id: id,
      rank: index + 1,
      tie_group: id in tieGroups ? tieGroups[id] : 1,
      all_met: met[id] ?? true,
      metrics: {},
      options: {},
      musts:
        mustsById[id] ??
        (met[id] === false ? [{ must: "residency", status: "failed" }] : []),
    })),
    runner_up: null,
    runs_needed: {},
    race_again: [],
    newly_allowed: [],
    warnings: [],
  };
}

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

const threeItems = [
  item("cfg-1", {
    correctness: 0.92,
    violationRate: 0.01,
    costPerRun: 0.02,
    latencyP95: 0.8,
    tieGroup: 1,
  }),
  item("cfg-2", {
    correctness: 0.95,
    violationRate: 0.005,
    costPerRun: 0.04,
    latencyP95: 1.2,
    tieGroup: 1,
    facts: { residency: ["us"], licence: ["mit"], upstream_residency: ["us"] },
  }),
  item("cfg-3", {
    correctness: 0.8,
    violationRate: 0.05,
    costPerRun: 0.01,
    latencyP95: 0.5,
    tieGroup: 2,
    facts: { residency: ["eu"], licence: ["proprietary"], upstream_residency: ["cn"] },
  }),
];

/** Money model with no quality costs: total monthly cost is the run cost. */
const priceOnlyDemand = {
  volume_per_month: 50000,
  money: {
    value_per_success_usd: 1,
    cost_per_failure_usd: 0,
    cost_per_violation_usd: 0,
  },
  must: [{ fact: "residency", in: ["eu", "us"] }],
  prefer: [],
};

const storedPage = (items: unknown[]): LeaderboardPage =>
  ({ items, total: items.length, offset: 0, limit: 1000 }) as LeaderboardPage;

function resultsWith(
  demand: Record<string, unknown> = {
    volume_per_month: 50000,
    money: {
      value_per_success_usd: 1,
      cost_per_failure_usd: 0.2,
      cost_per_violation_usd: 50,
    },
    must: [{ fact: "residency", in: ["eu", "us"] }],
    prefer: [],
  },
  outcome: string = "RECOMMEND"
): ResultsResponse {
  return {
    counts: {},
    factors: {},
    metrics: [],
    outcome,
    provisional_reason: null,
    recommendation: null,
    leading: null,
    runner_up: null,
    safety: null,
    racing_rounds: null,
    judge: null,
    selection_note: null,
    confirmation: null,
    diagnostics: null,
    factor_effects: null,
    headline: null,
    headline_note: null,
    holdout_needs: [],
    incumbent: null,
    inputs: {
      created_utc: "2026-11-16T00:00:00Z",
      demand,
      fault_matrix_version: "0.1.0",
      faultgate_version: "0.1.0",
      held_out: [],
      race: [],
      seed: 0,
      sha256: {},
      weights: {},
    },
    keep_incumbent: false,
    demand,
  } as unknown as ResultsResponse;
}

function lastChartOption(labelPrefix: string) {
  for (let i = echartCalls.length - 1; i >= 0; i--) {
    if (echartCalls[i]!.ariaLabel.startsWith(labelPrefix)) {
      return echartCalls[i]!.option;
    }
  }
  return null;
}

describe("SweetSpotView", () => {
  let queryClient: QueryClient;
  let bodies: Record<string, unknown>[];

  beforeEach(() => {
    echartCalls.length = 0;
    queryClient = new QueryClient({
      defaultOptions: {
        queries: { retry: false, staleTime: Infinity },
        mutations: { retry: false },
      },
    });
    bodies = [];
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  function stubRank(
    respond: (body: Record<string, unknown>) => unknown,
    delay = 0
  ) {
    const fetchStub = vi.fn().mockImplementation(async (request: Request) => {
      if (request.url.includes("/api/rank")) {
        const body = (await request.clone().json()) as Record<string, unknown>;
        bodies.push(body);
        if (delay > 0) {
          await new Promise((resolve) => setTimeout(resolve, delay));
        }
        return jsonResponse(respond(body));
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchStub);
  }

  function renderView(
    results: ResultsResponse = resultsWith(),
    items: unknown[] = threeItems
  ) {
    queryClient.setQueryData(["results"], results);
    queryClient.setQueryData(["stored-leaderboard"], storedPage(items));
    return render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <SweetSpotView />
        </MemoryRouter>
      </QueryClientProvider>
    );
  }

  it("renders number inputs only (zero range sliders), both ECharts graphs, modeled banner, and top eligible setups", async () => {
    stubRank(() => rankResponse("cfg-2", ["cfg-2", "cfg-1", "cfg-3"]));
    const { container } = renderView();

    expect(container.querySelector("[data-ready]")).not.toBeNull();
    expect(container.querySelectorAll('input[type="range"]')).toHaveLength(0);

    const volumeInput = screen.getByLabelText("Tasks per month") as HTMLInputElement;
    expect(volumeInput.type).toBe("number");
    expect(volumeInput.value).toBe("50000");

    expect(screen.getByRole("heading", { name: "Cost of quality" })).toBeDefined();
    expect(screen.getByRole("heading", { name: "Trade-off map" })).toBeDefined();
    expect(screen.getByRole("heading", { name: "Top eligible setups" })).toBeDefined();
    expect(screen.getByTestId("cost-of-quality-graph")).toBeDefined();
    expect(screen.getByTestId("tradeoff-map-graph")).toBeDefined();
    expect(screen.getByTestId("top3-item-1")).toBeDefined();

    await waitFor(() =>
      expect(screen.getByTestId("server-agrees-badge").textContent).toContain("Server agrees")
    );
    expect(
      screen.getByTestId("sweet-spot-marker").getAttribute("data-config-id")
    ).toBe("cfg-2");
    expect(
      screen.getByTestId("top3-item-1").getAttribute("data-config-id")
    ).toBe("cfg-2");

    const qualityOpt = lastChartOption("Monthly running, poor-quality and total cost");
    expect(qualityOpt).not.toBeNull();
    expect(qualityOpt.series.some((s: any) => s.markLine?.data?.[0]?.xAxis === 95)).toBe(true);

    const tradeOpt = lastChartOption("Monthly running cost versus observed correctness");
    expect(tradeOpt).not.toBeNull();
    const sweetSeries = tradeOpt.series.find((s: any) => s.name === "Sweet spot");
    expect(sweetSeries.data[0].row.configId).toBe("cfg-2");
  });

  it("Chart/Table tabs follow the WAI-ARIA tabs pattern", async () => {
    stubRank(() => rankResponse("cfg-2", ["cfg-2", "cfg-1", "cfg-3"]));
    renderView();
    const tablist = screen.getByRole("tablist", { name: "Cost of quality view toggle" });
    const chart = within(tablist).getByRole("tab", { name: "Chart" });
    const table = within(tablist).getByRole("tab", { name: "Table" });

    expect(chart.getAttribute("aria-selected")).toBe("true");
    expect(table.getAttribute("aria-selected")).toBe("false");
    const chartPanelId = chart.getAttribute("aria-controls");
    expect(document.getElementById(chartPanelId!)?.getAttribute("role")).toBe("tabpanel");

    chart.focus();
    await waitFor(() => expect(chart.getAttribute("tabindex")).toBe("0"));
    fireEvent.keyDown(chart, { key: "ArrowRight" });
    await waitFor(() => expect(table.getAttribute("aria-selected")).toBe("true"));
    fireEvent.keyDown(table, { key: "Home" });
    await waitFor(() => expect(chart.getAttribute("aria-selected")).toBe("true"));
  });

  it("applies valid number edits on Enter or blur, and shows inline error without applying on empty/negative", async () => {
    stubRank(() => rankResponse("cfg-2", ["cfg-2", "cfg-1", "cfg-3"]));
    renderView();
    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });
    const initialPosts = bodies.length;

    const volumeInput = screen.getByLabelText("Tasks per month") as HTMLInputElement;
    // Typing without Enter or blur does not commit yet; pressing Enter commits.
    fireEvent.change(volumeInput, { target: { value: "-5" } });
    fireEvent.keyDown(volumeInput, { key: "Enter" });
    expect(volumeInput.getAttribute("aria-invalid")).toBe("true");
    expect(screen.getByTestId("error-volume").textContent).toBeTruthy();
    await new Promise((r) => setTimeout(r, 400));
    expect(bodies).toHaveLength(initialPosts);

    // Valid edit committed via Enter
    fireEvent.change(volumeInput, { target: { value: "100000" } });
    fireEvent.keyDown(volumeInput, { key: "Enter" });
    expect(volumeInput.getAttribute("aria-invalid")).not.toBe("true");
    await waitFor(() => expect(bodies.length).toBeGreaterThan(initialPosts), { timeout: 2000 });
    expect(bodies[bodies.length - 1]!.volume_per_month).toBe(100000);

    // Empty onblur shows inline error and keeps last applied value (100000)
    fireEvent.change(volumeInput, { target: { value: "" } });
    fireEvent.blur(volumeInput);
    expect(volumeInput.getAttribute("aria-invalid")).toBe("true");
    expect(screen.getByTestId("error-volume").textContent).toBeTruthy();
  });

  it("legend buttons toggle only the named series visibility (hide and show) with aria-pressed", async () => {
    stubRank(() => rankResponse("cfg-2", ["cfg-2", "cfg-1", "cfg-3"]));
    renderView();

    const qualityGroup = screen.getByRole("group", { name: "Cost of quality legend" });
    const runningBtn = within(qualityGroup).getByRole("button", { name: "Running" });
    const poorBtn = within(qualityGroup).getByRole("button", { name: "Poor quality" });
    expect(runningBtn.getAttribute("aria-pressed")).toBe("true");
    expect(poorBtn.getAttribute("aria-pressed")).toBe("true");

    // Hide Running, keep Poor quality visible
    fireEvent.click(runningBtn);
    expect(runningBtn.getAttribute("aria-pressed")).toBe("false");
    expect(poorBtn.getAttribute("aria-pressed")).toBe("true");

    let qualityOpt = lastChartOption("Monthly running, poor-quality and total cost");
    expect(qualityOpt.series.find((s: any) => s.name === "Running").data).toHaveLength(0);
    expect(qualityOpt.series.find((s: any) => s.name === "Poor quality").data.length).toBeGreaterThan(0);

    // Show Running again
    fireEvent.click(runningBtn);
    expect(runningBtn.getAttribute("aria-pressed")).toBe("true");
    qualityOpt = lastChartOption("Monthly running, poor-quality and total cost");
    expect(qualityOpt.series.find((s: any) => s.name === "Running").data.length).toBeGreaterThan(0);

    // Trade-off map legend toggles hide and show Frontier and Eligible
    const tradeGroup = screen.getByRole("group", { name: "Trade-off map legend" });
    const frontierBtn = within(tradeGroup).getByRole("button", { name: "Frontier" });
    const eligibleBtn = within(tradeGroup).getByRole("button", { name: "Eligible" });
    expect(frontierBtn.getAttribute("aria-pressed")).toBe("true");
    expect(eligibleBtn.getAttribute("aria-pressed")).toBe("true");

    fireEvent.click(frontierBtn);
    expect(frontierBtn.getAttribute("aria-pressed")).toBe("false");
    let tradeOpt = lastChartOption("Monthly running cost versus observed correctness");
    expect(tradeOpt.series.find((s: any) => s.name === "Frontier").data).toHaveLength(0);
    expect(tradeOpt.series.find((s: any) => s.name === "Eligible").data.length).toBeGreaterThan(0);

    fireEvent.click(frontierBtn);
    expect(frontierBtn.getAttribute("aria-pressed")).toBe("true");
    tradeOpt = lastChartOption("Monthly running cost versus observed correctness");
    expect(tradeOpt.series.find((s: any) => s.name === "Frontier").data.length).toBeGreaterThan(0);
  });

  it("configures crosshair tooltips, dashed sweet-spot markLine, frontier, latency bubble sizing, and labelLayout hideOverlap", async () => {
    stubRank(() => rankResponse("cfg-2", ["cfg-2", "cfg-1", "cfg-3"]));
    renderView();
    await waitFor(() =>
      expect(screen.getByTestId("server-agrees-badge").textContent).toContain("Server agrees")
    );

    const qualityOpt = lastChartOption("Monthly running, poor-quality and total cost");
    expect(qualityOpt.axisPointer).toMatchObject({ show: true, type: "cross" });
    expect(qualityOpt.tooltip).toMatchObject({ trigger: "item", confine: true });
    const qTipNode = qualityOpt.tooltip.formatter({
      data: { row: qualityOpt.series[0].data[0].row },
    });
    expect(qTipNode).toBeInstanceOf(HTMLElement);
    expect(qTipNode.textContent).toContain("Running");
    expect(qTipNode.textContent).toContain("p95 latency");

    const markLineSeries = qualityOpt.series.find((s: any) => s.markLine);
    expect(markLineSeries.markLine.lineStyle.type).toBe("dashed");
    expect(markLineSeries.markLine.data[0].xAxis).toBe(95);
    expect(markLineSeries.markLine.labelLayout).toEqual({ hideOverlap: true });
    expect(qualityOpt.xAxis.axisLabel.hideOverlap).toBe(true);
    expect(qualityOpt.yAxis.axisLabel.hideOverlap).toBe(true);

    const tradeOpt = lastChartOption("Monthly running cost versus observed correctness");
    expect(tradeOpt.axisPointer).toMatchObject({ show: true, type: "cross" });
    expect(tradeOpt.tooltip).toMatchObject({ trigger: "item", confine: true });
    const tTipNode = tradeOpt.tooltip.formatter({
      data: { row: tradeOpt.series.find((s: any) => s.name === "Sweet spot").data[0].row },
    });
    expect(tTipNode).toBeInstanceOf(HTMLElement);
    expect(tTipNode.textContent).toContain("Net value");

    const frontierSeries = tradeOpt.series.find((s: any) => s.name === "Frontier");
    expect(frontierSeries.type).toBe("line");
    expect(frontierSeries.lineStyle.type).toBe("dashed");
    expect(frontierSeries.data.map((d: any) => d.row.configId)).toEqual(["cfg-3", "cfg-1", "cfg-2"]);

    for (const name of ["Eligible", "Excluded", "Sweet spot"]) {
      const s = tradeOpt.series.find((x: any) => x.name === name);
      expect(typeof s.symbolSize).toBe("function");
      expect(s.symbolSize([1000, 95, 10])).toBeGreaterThan(s.symbolSize([1000, 95, 6]));
      expect(s.symbolSize([1000, 95, 25])).toBeGreaterThan(s.symbolSize([1000, 95, 10]));
    }

    const sweetSeries = tradeOpt.series.find((s: any) => s.name === "Sweet spot");
    expect(sweetSeries.labelLayout).toEqual({ hideOverlap: true });
    expect(sweetSeries.label.position).not.toBe("bottom");
    expect(sweetSeries.label.distance).toBeGreaterThanOrEqual(8);
    expect(sweetSeries.label.backgroundColor).toBeTruthy();
    expect(tradeOpt.grid.top).toBeGreaterThanOrEqual(24);
    expect(tradeOpt.xAxis.axisLabel.hideOverlap).toBe(true);
    expect(tradeOpt.yAxis.axisLabel.hideOverlap).toBe(true);
  });

  it("always shows a server disagreement, even inside a tie group", async () => {
    stubRank(() => rankResponse("cfg-1", ["cfg-1", "cfg-2", "cfg-3"]));
    renderView();

    await waitFor(() =>
      expect(screen.getByTestId("server-disagree-warning")).toBeDefined()
    );
    expect(
      screen.getByText(/Server picks cfg-1; it is statistically tied with your pick cfg-2\./)
    ).toBeDefined();
    expect(
      screen.getByTestId("sweet-spot-marker").getAttribute("data-config-id")
    ).toBe("cfg-1");
    expect(
      screen.getByTestId("top3-item-1").getAttribute("data-config-id")
    ).toBe("cfg-1");
  });

  it("shows a real disagreement outside the tie group and moves every winner", async () => {
    stubRank(() =>
      rankResponse("cfg-3", ["cfg-3", "cfg-1", "cfg-2"], {}, "RECOMMEND", {
        "cfg-3": 2,
        "cfg-1": 1,
        "cfg-2": 1,
      })
    );
    renderView();

    await waitFor(() =>
      expect(screen.getByTestId("server-disagree-warning")).toBeDefined()
    );
    expect(
      screen.getByText(/Server picks cfg-3; the browser's estimate is cfg-2\./)
    ).toBeDefined();
    expect(
      screen.getByTestId("sweet-spot-marker").getAttribute("data-config-id")
    ).toBe("cfg-3");
    expect(
      screen.getByTestId("top3-item-1").getAttribute("data-config-id")
    ).toBe("cfg-3");
  });

  it("candidate null or NONE leaves no winner marker and says no setup meets the musts", async () => {
    stubRank(() => rankResponse(null, ["cfg-1", "cfg-2", "cfg-3"], {}, "NONE"));
    renderView();

    await waitFor(() => expect(screen.getByTestId("no-winner")).toBeDefined());
    expect(screen.getByText("No setup meets every must for these inputs.")).toBeDefined();
    expect(screen.queryByTestId("sweet-spot-marker")).toBeNull();
    expect(screen.queryByTestId("top3-item-1")).toBeNull();
  });

  it("UNDECIDED server outcome with unknown musts keeps point-estimate winner when Require proven musts is OFF, and excludes all when ON", async () => {
    stubRank(() =>
      rankResponse(
        null,
        ["cfg-2", "cfg-1"],
        { "cfg-2": false, "cfg-1": false },
        "UNDECIDED",
        { "cfg-2": 1, "cfg-1": 1 },
        {
          "cfg-2": [{ must: "violation_rate", status: "unknown" }],
          "cfg-1": [{ must: "violation_rate", status: "unknown" }],
        }
      )
    );
    renderView(resultsWith(undefined, "UNDECIDED"), [threeItems[0]!, threeItems[1]!]);

    await waitFor(() =>
      expect(screen.getByTestId("sweet-spot-marker").getAttribute("data-config-id")).toBe("cfg-2")
    );
    expect(screen.getByTestId("top3-item-1").getAttribute("data-config-id")).toBe("cfg-2");
    expect(screen.getByText(/release decision is undecided/i)).toBeDefined();

    // Toggle Require proven musts ON -> excludes setups with unproven musts -> no winner diamond
    const provenSwitch = screen.getByRole("switch", { name: "Require proven musts" });
    fireEvent.click(provenSwitch);
    await waitFor(() => expect(screen.queryByTestId("sweet-spot-marker")).toBeNull());
    expect(screen.queryByTestId("top3-item-1")).toBeNull();
    expect(screen.getByText(/Musts unproven/i)).toBeDefined();
  });

  it("US upstream region only and Open licence only switches filter setups and post typed fact musts", async () => {
    stubRank(() => rankResponse("cfg-2", ["cfg-2", "cfg-3"]));
    renderView(
      resultsWith({
        volume_per_month: 50000,
        money: { value_per_success_usd: 1, cost_per_failure_usd: 0.2, cost_per_violation_usd: 50 },
        must: [],
        prefer: [],
      }),
      [threeItems[1]!, threeItems[2]!]
    );
    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });

    const usSwitch = screen.getByRole("switch", { name: "US upstream region only" });
    fireEvent.click(usSwitch);
    await waitFor(() => expect(bodies.length).toBeGreaterThan(1), { timeout: 2000 });
    expect(bodies[bodies.length - 1]!.must).toEqual(
      expect.arrayContaining([{ fact: "upstream_residency", in: ["us"] }])
    );

    const openSwitch = screen.getByRole("switch", { name: "Open licence only" });
    fireEvent.click(openSwitch);
    await waitFor(() => expect(bodies.length).toBeGreaterThan(2), { timeout: 2000 });
    expect(bodies[bodies.length - 1]!.must).toEqual(
      expect.arrayContaining([
        { fact: "upstream_residency", in: ["us"] },
        { fact: "licence", in: ["mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause"] },
      ])
    );
  });

  it("switching a policy filter OFF after editing a number posts no policy fact", async () => {
    stubRank(() => rankResponse("cfg-2", ["cfg-2", "cfg-3"]));
    renderView(
      resultsWith({
        volume_per_month: 50000,
        money: { value_per_success_usd: 1, cost_per_failure_usd: 0.2, cost_per_violation_usd: 50 },
        must: [],
        prefer: [],
      }),
      [threeItems[1]!, threeItems[2]!]
    );
    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });

    const usSwitch = screen.getByRole("switch", { name: "US upstream region only" });
    fireEvent.click(usSwitch);
    await waitFor(() => expect(bodies.length).toBeGreaterThan(1), { timeout: 2000 });
    expect(bodies[bodies.length - 1]!.must).toEqual(
      expect.arrayContaining([{ fact: "upstream_residency", in: ["us"] }])
    );

    const volume = screen.getByLabelText("Tasks per month");
    fireEvent.change(volume, { target: { value: "60000" } });
    fireEvent.keyDown(volume, { key: "Enter" });
    await waitFor(() => expect(bodies.length).toBeGreaterThan(2), { timeout: 2000 });
    expect(bodies[bodies.length - 1]!.volume_per_month).toBe(60000);

    fireEvent.click(usSwitch);
    await waitFor(() => expect(bodies.length).toBeGreaterThan(3), { timeout: 2000 });
    expect(
      (bodies[bodies.length - 1]!.must as Array<Record<string, unknown>>).some(
        (must) => must.fact === "upstream_residency"
      )
    ).toBe(false);
  });

  it("ignores an old rank response that arrives after newer inputs", async () => {
    const pending: Array<(value: Response) => void> = [];
    const fetchStub = vi.fn().mockImplementation(async (request: Request) => {
      if (request.url.includes("/api/rank")) {
        const body = (await request.clone().json()) as Record<string, unknown>;
        bodies.push(body);
        return await new Promise<Response>((resolve) => pending.push(resolve));
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchStub);
    renderView();

    await waitFor(() => expect(pending).toHaveLength(1), { timeout: 2000 });
    const volumeInput = screen.getByLabelText("Tasks per month");
    fireEvent.change(volumeInput, { target: { value: "100000" } });
    fireEvent.blur(volumeInput);
    await waitFor(() => expect(pending).toHaveLength(2), { timeout: 2000 });

    pending[1]!(jsonResponse(rankResponse("cfg-1", ["cfg-1", "cfg-2", "cfg-3"])));
    await waitFor(() =>
      expect(
        screen.getByTestId("sweet-spot-marker").getAttribute("data-config-id")
      ).toBe("cfg-1")
    );
    pending[0]!(jsonResponse(rankResponse("cfg-3", ["cfg-3", "cfg-1", "cfg-2"])));
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(
      screen.getByTestId("sweet-spot-marker").getAttribute("data-config-id")
    ).toBe("cfg-1");
    expect(screen.queryByText(/Server picks cfg-3/)).toBeNull();
  });

  it("shows 'checking with the server' and never an old answer while pending", async () => {
    stubRank(() => rankResponse("cfg-1", ["cfg-1", "cfg-2", "cfg-3"]));
    renderView();
    await waitFor(() =>
      expect(
        screen.getByTestId("sweet-spot-marker").getAttribute("data-config-id")
      ).toBe("cfg-1")
    );

    const fetchStub = vi.fn().mockImplementation(async () => {
      return await new Promise<Response>(() => {});
    });
    vi.stubGlobal("fetch", fetchStub);
    const volumeInput = screen.getByLabelText("Tasks per month");
    fireEvent.change(volumeInput, { target: { value: "120000" } });
    fireEvent.blur(volumeInput);
    await waitFor(() => expect(screen.getByTestId("server-checking")).toBeDefined());
    expect(screen.queryByTestId("server-disagree-warning")).toBeNull();
  });

  it("posts the FULL current demand, including the spend cap and stored musts", async () => {
    stubRank(() => rankResponse("cfg-2", ["cfg-2", "cfg-1", "cfg-3"]));
    renderView(
      resultsWith({
        volume_per_month: 50000,
        money: {
          value_per_success_usd: 1,
          cost_per_failure_usd: 0.2,
          cost_per_violation_usd: 50,
        },
        must: [
          { fact: "residency", in: ["eu", "us"] },
          { metric: "correctness", min: 0.85, scope: "scenario_set" },
        ],
        prefer: [{ metric: "net_value_per_month", tie: 0 }],
      })
    );

    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });
    const budget = screen.getByLabelText(/Spend cap/i) as HTMLInputElement;
    fireEvent.change(budget, { target: { value: "62" } });
    fireEvent.keyDown(budget, { key: "Enter" });

    await waitFor(() => expect(bodies.length).toBeGreaterThan(1), { timeout: 2000 });
    const latest = bodies[bodies.length - 1]!;
    expect(latest).toMatchObject({
      volume_per_month: 50000,
      money: {
        value_per_success_usd: 1,
        cost_per_failure_usd: 0.2,
        cost_per_violation_usd: 50,
      },
    });
    expect(latest.must).toEqual(
      expect.arrayContaining([
        { fact: "residency", in: ["eu", "us"] },
        { metric: "correctness", min: 0.85, scope: "scenario_set" },
        { metric: "monthly_cost_usd", max: 62, scope: "scenario_set" },
      ])
    );
    expect(latest.prefer).toEqual([{ metric: "net_value_per_month", tie: 0 }]);
  });

  it("clearing Spend cap shows inline error without POSTing, and Remove cap clears monthly_cost_usd must", async () => {
    stubRank(() => rankResponse("cfg-2", ["cfg-2", "cfg-1", "cfg-3"]));
    renderView(
      resultsWith({
        volume_per_month: 50000,
        money: {
          value_per_success_usd: 1,
          cost_per_failure_usd: 0.2,
          cost_per_violation_usd: 50,
        },
        must: [{ metric: "monthly_cost_usd", max: 500, scope: "scenario_set" }],
        prefer: [],
      })
    );
    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });
    const initialPosts = bodies.length;

    const budget = screen.getByLabelText(/Spend cap/i) as HTMLInputElement;
    expect(budget.value).toBe("500");
    fireEvent.change(budget, { target: { value: "" } });
    fireEvent.blur(budget);
    expect(budget.getAttribute("aria-invalid")).toBe("true");
    await new Promise((r) => setTimeout(r, 400));
    expect(bodies).toHaveLength(initialPosts);

    fireEvent.click(screen.getByRole("button", { name: "Remove cap" }));
    await waitFor(() => expect(bodies.length).toBeGreaterThan(initialPosts), { timeout: 2000 });
    expect(bodies[bodies.length - 1]!.must).toEqual([]);
    expect(budget.placeholder).toBe("No cap");
  });

  it("the $62 budget never selects the $62.30 setup the server marks as not meeting it", async () => {
    const cheap = item("cfg-cheap", {
      correctness: 0.9,
      violationRate: 0,
      costPerRun: 0.001233,
      latencyP95: 0.5,
      facts: { residency: ["eu"] },
    });
    const pricey = item("cfg-pricey", {
      correctness: 0.99,
      violationRate: 0,
      costPerRun: 0.001246,
      latencyP95: 0.4,
      facts: { residency: ["eu"] },
    });
    stubRank((body) => {
      const hasBudget = (body.must as Record<string, unknown>[]).some(
        (must) => must.metric === "monthly_cost_usd"
      );
      return rankResponse(
        hasBudget ? "cfg-cheap" : "cfg-pricey",
        ["cfg-pricey", "cfg-cheap"],
        hasBudget ? { "cfg-pricey": false } : {}
      );
    });
    renderView(resultsWith(priceOnlyDemand as Record<string, unknown>), [cheap, pricey]);

    const budget = screen.getByLabelText(/Spend cap/i);
    fireEvent.change(budget, { target: { value: "62" } });
    fireEvent.keyDown(budget, { key: "Enter" });

    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });
    const latest = bodies[bodies.length - 1]!;
    expect(latest.must).toEqual(
      expect.arrayContaining([{ metric: "monthly_cost_usd", max: 62, scope: "scenario_set" }])
    );
    await waitFor(() =>
      expect(
        screen.getByTestId("sweet-spot-marker").getAttribute("data-config-id")
      ).toBe("cfg-cheap")
    );
    const tradeOpt = lastChartOption("Monthly running cost versus observed correctness");
    const excludedSeries = tradeOpt.series.find((s: any) => s.name === "Excluded");
    expect(excludedSeries.data.map((d: any) => d.row.configId)).toContain("cfg-pricey");
  });

  it("keeps a stored not_in rule even when every observed value is forbidden", async () => {
    stubRank(() => rankResponse(null, ["cfg-1", "cfg-2"], {}, "NONE"));
    renderView(
      resultsWith({
        volume_per_month: 50000,
        money: {
          value_per_success_usd: 1,
          cost_per_failure_usd: 0.2,
          cost_per_violation_usd: 50,
        },
        must: [{ fact: "licence", not_in: ["mit", "proprietary"] }],
        prefer: [],
      }),
      [
        item("cfg-1", { facts: { licence: ["mit"] } }),
        item("cfg-2", { facts: { licence: ["proprietary"] } }),
      ]
    );

    expect(screen.getByTestId("empty-all-excluded")).toBeDefined();
    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });
    expect(bodies[0]!.must).toEqual([
      { fact: "licence", not_in: ["mit", "proprietary"] },
    ]);
  });

  it("blocks the POST and asks for money when the run has no money model", async () => {
    stubRank(() => rankResponse("cfg-1", ["cfg-1"]));
    renderView(
      resultsWith({
        volume_per_month: 50000,
        must: [{ fact: "residency", in: ["eu", "us"] }],
        prefer: [],
      })
    );

    expect(screen.getByTestId("no-money-model")).toBeDefined();
    const money = screen.getByLabelText("Correct task value") as HTMLInputElement;
    expect(money.value).toBe("");
    await new Promise((resolve) => setTimeout(resolve, 500));
    expect(bodies).toHaveLength(0);

    fireEvent.change(money, { target: { value: "2" } });
    fireEvent.blur(money);
    const failureInput = screen.getByLabelText("Failed task cost");
    fireEvent.change(failureInput, { target: { value: "1" } });
    fireEvent.blur(failureInput);
    const violationInput = screen.getByLabelText("Rule-break cost");
    fireEvent.change(violationInput, { target: { value: "5" } });
    fireEvent.blur(violationInput);

    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });
    expect(bodies[0]!.money).toEqual({
      value_per_success_usd: 2,
      cost_per_failure_usd: 1,
      cost_per_violation_usd: 5,
    });
  });

  it("shows every money input and sentence in rupees at ₹88/$1, posting USD", async () => {
    stubRank(() => rankResponse("cfg-2", ["cfg-2", "cfg-1", "cfg-3"]));
    renderView();

    const usd = screen.getByRole("button", { name: /USD/i });
    const inr = screen.getByRole("button", { name: /INR/i });
    expect(usd.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(inr);
    expect(inr.getAttribute("aria-pressed")).toBe("true");
    expect(usd.getAttribute("aria-pressed")).toBe("false");

    expect((screen.getByLabelText("Correct task value") as HTMLInputElement).value).toBe("88");
    await waitFor(() =>
      expect(screen.getByTestId("top3-item-1").textContent).toContain("₹")
    );
    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });
    expect(bodies[bodies.length - 1]!.money).toMatchObject({ value_per_success_usd: 1 });
  });

  it("shows the one-setup's own numbers", async () => {
    stubRank(() => rankResponse("cfg-1", ["cfg-1"]));
    renderView(resultsWith(), [item("cfg-1", { correctness: 0.92, costPerRun: 0.02 })]);
    expect(screen.getByTestId("one-setup-note")).toBeDefined();
    await waitFor(() =>
      expect(
        screen.getByTestId("sweet-spot-marker").getAttribute("data-config-id")
      ).toBe("cfg-1")
    );
    expect(screen.getByTestId("top3-item-1").textContent).toContain("92.0%");
  });

  it("lists a not-fully-measured setup", () => {
    stubRank(() => rankResponse("cfg-1", ["cfg-1"]));
    renderView(resultsWith(), [
      item("cfg-1"),
      item("cfg-no-latency", { latencyP95: null }),
    ]);
    expect(screen.getByTestId("not-measured-cfg-no-latency")).toBeDefined();
  });

  it("marks excluded setups from the server's per-row all_met and shows the subject", async () => {
    stubRank(() =>
      rankResponse("cfg-2", ["cfg-2", "cfg-1", "cfg-3"], { "cfg-3": false })
    );
    renderView();
    await waitFor(() => {
      const tradeOpt = lastChartOption("Monthly running cost versus observed correctness");
      const excludedSeries = tradeOpt?.series?.find((s: any) => s.name === "Excluded");
      expect(excludedSeries?.data?.some((d: any) => d.row.configId === "cfg-3")).toBe(true);
    });
    fireEvent.click(screen.getByRole("button", { name: /Excluded setups/i }));
    expect(screen.getByTestId("excluded-setup-cfg-3").textContent).toContain("residency");
  });

  it("exposes accessible currency pressed state and labelled fact checkboxes", () => {
    stubRank(() => rankResponse("cfg-2", ["cfg-2", "cfg-1", "cfg-3"]));
    renderView();

    expect(screen.getByRole("button", { name: /USD/i }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByLabelText("residency: eu")).toBeDefined();
    expect(screen.getByLabelText("residency: us")).toBeDefined();
    fireEvent.click(screen.getByLabelText("residency: eu"));
    fireEvent.click(screen.getByRole("button", { name: /INR/i }));
    expect(screen.getByLabelText("residency: eu")).toBeDefined();
  });

  it("does not claim a distinct advantage when the tie group is unknown", async () => {
    stubRank(() => rankResponse("cfg-1", ["cfg-1"], {}, "RECOMMEND", { "cfg-1": null }));
    renderView(resultsWith(), [item("cfg-1", { tieGroup: null })]);
    await waitFor(() => expect(screen.getByTestId("tie-unknown")).toBeDefined());
    expect(screen.queryByText(/distinct statistical advantage/)).toBeNull();
  });

  it("tie note lists tied ranks in ascending rank order when ranks 1-4 share a tie group", async () => {
    const r4 = item("cfg-r4", { correctness: 0.88, costPerRun: 0.005, tieGroup: 1 });
    const r3 = item("cfg-r3", { correctness: 0.91, costPerRun: 0.01, tieGroup: 1 });
    const r2 = item("cfg-r2", { correctness: 0.95, costPerRun: 0.015, tieGroup: 1 });
    const r1 = item("cfg-r1", { correctness: 0.99, costPerRun: 0.02, tieGroup: 1 });
    const r5 = item("cfg-r5", { correctness: 0.85, costPerRun: 0.03, tieGroup: 2 });
    // Stored ranks differ from POST /api/rank order so stale stored ranks would mislabel them
    r1.rank = 2;
    r2.rank = 1;
    r3.rank = 4;
    r4.rank = 3;
    r5.rank = 5;

    stubRank(() =>
      rankResponse(
        "cfg-r1",
        ["cfg-r1", "cfg-r2", "cfg-r3", "cfg-r4", "cfg-r5"],
        {},
        "RECOMMEND",
        { "cfg-r1": 1, "cfg-r2": 1, "cfg-r3": 1, "cfg-r4": 1, "cfg-r5": 2 }
      )
    );
    renderView(resultsWith(), [r4, r3, r2, r1, r5]);

    await waitFor(() => expect(screen.queryByTestId("server-checking")).toBeNull());
    const warning = screen.getByTestId("tied-warning");
    expect(warning.textContent).toContain("Ranks #1, #2, #3, #4 share tie group 1.");
  });

  it("tie note reports Rank #1 when POST /api/rank makes the leader alone in tie group 1 despite stale stored rank #2", async () => {
    const prevLeader = item("cfg-prev-1", { correctness: 0.99, costPerRun: 0.02, tieGroup: 1 });
    const newLeader = item("cfg-leader", { correctness: 0.995, costPerRun: 0.019, tieGroup: 1 });
    const third = item("cfg-3", { correctness: 0.97, costPerRun: 0.025, tieGroup: 1 });
    prevLeader.rank = 1;
    newLeader.rank = 2;
    third.rank = 3;

    stubRank(() =>
      rankResponse(
        null,
        ["cfg-leader", "cfg-prev-1", "cfg-3"],
        { "cfg-leader": false, "cfg-prev-1": false, "cfg-3": false },
        "UNDECIDED",
        { "cfg-leader": 1, "cfg-prev-1": 2, "cfg-3": 3 },
        {
          "cfg-leader": [{ must: "violation_rate", status: "unknown" }],
          "cfg-prev-1": [{ must: "violation_rate", status: "unknown" }],
          "cfg-3": [{ must: "violation_rate", status: "unknown" }],
        }
      )
    );
    renderView(resultsWith(undefined, "UNDECIDED"), [prevLeader, newLeader, third]);

    await waitFor(() => expect(screen.queryByTestId("server-checking")).toBeNull());
    expect(screen.getByTestId("top3-item-1").getAttribute("data-config-id")).toBe("cfg-leader");
    const tieNone = screen.getByTestId("tie-none");
    expect(tieNone.textContent).toContain("Rank #1 is the only setup in tie group 1.");
  });

  it("exports SVG, PNG and JSON separately, including from the Table tab", async () => {
    stubRank(() => rankResponse("cfg-2", ["cfg-2", "cfg-1", "cfg-3"]));
    const blobs: Blob[] = [];
    vi.spyOn(URL, "createObjectURL").mockImplementation((blob: Blob | MediaSource) => {
      blobs.push(blob as Blob);
      return `blob:mock-${blobs.length}`;
    });
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
    class MockImage {
      onload: (() => void) | null = null;
      onerror: (() => void) | null = null;
      set src(_value: string) {
        this.onload?.();
      }
    }
    vi.stubGlobal("Image", MockImage);
    const canvasProto = HTMLCanvasElement.prototype as unknown as Record<string, unknown>;
    const oldContext = canvasProto.getContext;
    const oldToBlob = canvasProto.toBlob;
    canvasProto.getContext = () => ({
      scale() {},
      drawImage() {},
      measureText: (text: string) => ({ width: String(text).length * 6 }),
      font: "",
    });
    canvasProto.toBlob = (callback: (blob: Blob) => void) =>
      callback(new Blob(["png"], { type: "image/png" }));

    try {
      renderView();
      await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });
      const tablist = screen.getByRole("tablist", { name: "Cost of quality view toggle" });
      fireEvent.click(within(tablist).getByRole("tab", { name: "Table" }));

      fireEvent.click(screen.getByRole("button", { name: "Export Graph 1 as SVG" }));
      expect(blobs).toHaveLength(1);
      expect(blobs[0]!.type).toBe("image/svg+xml;charset=utf-8");

      fireEvent.click(screen.getByRole("button", { name: "Export Graph 1 as PNG" }));
      await waitFor(() => expect(blobs).toHaveLength(3));
      expect(blobs[2]!.type).toBe("image/png");

      fireEvent.click(screen.getByRole("button", { name: "Export Graph 2 as SVG" }));
      expect(blobs).toHaveLength(4);
      expect(blobs[3]!.type).toBe("image/svg+xml;charset=utf-8");

      fireEvent.click(screen.getByRole("button", { name: "Export Graph 2 as PNG" }));
      await waitFor(() => expect(blobs).toHaveLength(6));
      expect(blobs[5]!.type).toBe("image/png");

      fireEvent.click(screen.getByRole("button", { name: "Export JSON" }));
      expect(blobs).toHaveLength(7);
      expect(blobs[6]!.type).toBe("application/json");
    } finally {
      canvasProto.getContext = oldContext;
      canvasProto.toBlob = oldToBlob;
    }
  });

  it("exports JSON and opens View all estimates dialog", async () => {
    stubRank(() => rankResponse("cfg-2", ["cfg-2", "cfg-1", "cfg-3"]));
    const blobs: Blob[] = [];
    vi.spyOn(URL, "createObjectURL").mockImplementation((blob: Blob | MediaSource) => {
      blobs.push(blob as Blob);
      return `blob:mock-${blobs.length}`;
    });
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});

    renderView();
    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });

    fireEvent.click(screen.getByRole("button", { name: "Export JSON" }));
    expect(blobs).toHaveLength(1);
    expect(blobs[0]!.type).toBe("application/json");

    fireEvent.click(screen.getByRole("button", { name: /View all estimates/i }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/All modeled setups/i)).toBeDefined();
    expect(within(dialog).getByRole("heading", { name: /cfg-2/ })).toBeDefined();
  });

  // CEO test 1
  it("CEO test 1: the final marker is POST /api/rank's top", async () => {
    stubRank(() => rankResponse("cfg-1", ["cfg-1", "cfg-2", "cfg-3"]));
    renderView();
    await waitFor(() =>
      expect(
        screen.getByTestId("sweet-spot-marker").getAttribute("data-config-id")
      ).toBe("cfg-1")
    );
    expect(
      screen.getByTestId("top3-item-1").getAttribute("data-config-id")
    ).toBe("cfg-1");
    expect(bodies[0]!.must).toEqual([{ fact: "residency", in: ["eu", "us"] }]);
  });

  // CEO test 4
  it("CEO test 4: the $62 budget case never marks the crossed-out setup", async () => {
    const cheap = item("cfg-cheap", {
      correctness: 0.9,
      violationRate: 0,
      costPerRun: 0.001233,
      facts: { residency: ["eu"] },
    });
    const pricey = item("cfg-pricey", {
      correctness: 0.99,
      violationRate: 0,
      costPerRun: 0.001246,
      facts: { residency: ["eu"] },
    });
    stubRank((body) => {
      const hasBudget = (body.must as Record<string, unknown>[]).some(
        (must) => must.metric === "monthly_cost_usd"
      );
      return rankResponse(
        hasBudget ? "cfg-cheap" : "cfg-pricey",
        ["cfg-pricey", "cfg-cheap"],
        hasBudget ? { "cfg-pricey": false } : {}
      );
    });
    renderView(resultsWith(priceOnlyDemand as Record<string, unknown>), [cheap, pricey]);
    const budget = screen.getByLabelText(/Spend cap/i);
    fireEvent.change(budget, { target: { value: "62" } });
    fireEvent.keyDown(budget, { key: "Enter" });
    await waitFor(() =>
      expect(
        screen.getByTestId("sweet-spot-marker").getAttribute("data-config-id")
      ).toBe("cfg-cheap")
    );
    const tradeOpt = lastChartOption("Monthly running cost versus observed correctness");
    const sweetSeries = tradeOpt.series.find((s: any) => s.name === "Sweet spot");
    expect(sweetSeries.data.map((d: any) => d.row.configId)).not.toContain("cfg-pricey");
  });

  // CEO test 5
  it("CEO test 5: the table shows every golden fixture row to the cent via the production mapper", async () => {
    const fixtureDir = join(process.cwd(), "..", "tests", "fixtures", "sweetspot");
    const doc = JSON.parse(readFileSync(join(fixtureDir, "results.json"), "utf8")) as {
      inputs: { demand: Record<string, unknown> };
      configurations: Array<{
        config_id: string;
        options: Record<string, string>;
        facts: Record<string, Record<string, unknown>>;
      }>;
      leaderboard: Array<{
        config_id: string;
        rank: number;
        tie_group: number | null;
        all_met: boolean;
        options: Record<string, string>;
        metrics: Record<string, number | null>;
        musts: unknown[];
      }>;
    };
    const golden = JSON.parse(readFileSync(join(fixtureDir, "golden.json"), "utf8")) as {
      setups: Record<
        string,
        { runningCost: number; poorQualityCost: number; totalCost: number; netValue: number }
      >;
      sweetSpot: string;
    };
    const factsByConfig = new Map<string, Record<string, string[]>>();
    for (const cfg of doc.configurations) {
      const flat: Record<string, string[]> = {};
      for (const perFactor of Object.values(cfg.facts)) {
        for (const [k, v] of Object.entries(perFactor)) {
          (flat[k] ??= []).push(typeof v === "boolean" ? String(v).toLowerCase() : String(v));
        }
      }
      factsByConfig.set(cfg.config_id, flat);
    }
    const items = doc.leaderboard.map((row) => ({
      config_id: row.config_id,
      rank: row.rank,
      tie_group: row.tie_group ?? 1,
      all_met: row.all_met,
      options: row.options,
      facts: factsByConfig.get(row.config_id) ?? {},
      metrics: Object.fromEntries(
        Object.entries(row.metrics).map(([k, v]) => [k, { value: v }])
      ),
      musts: row.musts,
      distribution: {},
    }));
    const tieGroups = Object.fromEntries(
      doc.leaderboard.map((r) => [r.config_id, r.tie_group])
    );
    stubRank(() =>
      rankResponse(
        golden.sweetSpot,
        doc.leaderboard.filter((r) => r.all_met).map((r) => r.config_id),
        {},
        "RECOMMEND",
        tieGroups
      )
    );
    renderView(resultsWith(doc.inputs.demand), items);
    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });

    const tablist = screen.getByRole("tablist", { name: "Cost of quality view toggle" });
    const chartTab = within(tablist).getByRole("tab", { name: "Chart" });
    const tableTab = within(tablist).getByRole("tab", { name: "Table" });
    chartTab.focus();
    fireEvent.keyDown(chartTab, { key: "ArrowRight" });
    await waitFor(() => expect(tableTab.getAttribute("aria-selected")).toBe("true"));
    const table = screen.getByRole("table", { name: "Cost of quality data table" });
    const fmt = (usd: number) =>
      `${usd < 0 ? "-" : ""}$${Math.abs(usd).toLocaleString("en-US", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })}`;
    for (const [configId, expected] of Object.entries(golden.setups)) {
      const row = within(table).getByText(`harness=own, model=${configId}`).closest("tr")!;
      expect(row.textContent, configId).toContain(fmt(expected.runningCost));
      expect(row.textContent, configId).toContain(fmt(expected.poorQualityCost));
      expect(row.textContent, configId).toContain(fmt(expected.totalCost));
      expect(row.textContent, configId).toContain(fmt(expected.netValue));
    }
    expect(screen.getByTestId("not-measured-cfg-no-cost")).toBeDefined();
  });

  // FIX-R2 tests
  it("Finding 1 (D4): excluded = local OR server not all_met", async () => {
    stubRank(() => rankResponse("cfg-2", ["cfg-2", "cfg-1", "cfg-3"]));
    renderView(
      resultsWith({
        volume_per_month: 50000,
        money: {
          value_per_success_usd: 1,
          cost_per_failure_usd: 0.2,
          cost_per_violation_usd: 50,
        },
        must: [{ fact: "residency", in: ["eu"] }],
        prefer: [{ metric: "net_value_per_month", tie: 0 }],
      })
    );
    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });
    const tradeOpt = lastChartOption("Monthly running cost versus observed correctness");
    const excludedSeries = tradeOpt.series.find((s: any) => s.name === "Excluded");
    expect(excludedSeries.data.map((d: any) => d.row.configId)).toContain("cfg-2");
    expect(screen.queryByTestId("sweet-spot-marker")).toBeNull();
    expect(screen.getByTestId("top3-item-1").getAttribute("data-config-id")).toBe("cfg-1");
  });

  it("Finding 2 (D1) & CEO 4: $950-running vs $1,000-cap setup qualifies even when total cost is $1,050", async () => {
    const s90 = item("cfg-90", {
      correctness: 0.9,
      violationRate: 0,
      costPerRun: 0.95,
      latencyP95: 0.8,
      tieGroup: 1,
      facts: { residency: ["eu"] },
    });
    const s80 = item("cfg-80", {
      correctness: 0.8,
      violationRate: 0,
      costPerRun: 0.7,
      latencyP95: 0.6,
      tieGroup: 2,
      facts: { residency: ["eu"] },
    });
    stubRank(() => rankResponse("cfg-90", ["cfg-90", "cfg-80"], {}, "RECOMMEND", { "cfg-90": 1, "cfg-80": 2 }));
    renderView(
      resultsWith({
        volume_per_month: 1000,
        money: {
          value_per_success_usd: 10,
          cost_per_failure_usd: 1,
          cost_per_violation_usd: 0,
        },
        must: [{ metric: "monthly_cost_usd", max: 1000, scope: "scenario_set" }],
        prefer: [{ metric: "net_value_per_month", tie: 0 }],
      }),
      [s90, s80]
    );
    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });
    expect(screen.getByTestId("sweet-spot-marker").getAttribute("data-config-id")).toBe("cfg-90");
    expect(screen.getByTestId("top3-item-1").getAttribute("data-config-id")).toBe("cfg-90");
  });

  it("D1 & CEO 4 (no rank mock): $950-running vs $1,000-cap setup qualifies locally via the real calculator", async () => {
    const s90 = item("cfg-90", {
      correctness: 0.9,
      violationRate: 0,
      costPerRun: 0.95,
      latencyP95: 0.8,
      tieGroup: 1,
      facts: { residency: ["eu"] },
    });
    const s80 = item("cfg-80", {
      correctness: 0.8,
      violationRate: 0,
      costPerRun: 0.7,
      latencyP95: 0.6,
      tieGroup: 2,
      facts: { residency: ["eu"] },
    });
    const fetchFail = vi.fn().mockRejectedValue(new Error("rank unavailable"));
    vi.stubGlobal("fetch", fetchFail);
    renderView(
      resultsWith({
        volume_per_month: 1000,
        money: {
          value_per_success_usd: 10,
          cost_per_failure_usd: 1,
          cost_per_violation_usd: 0,
        },
        must: [{ metric: "monthly_cost_usd", max: 1000, scope: "scenario_set" }],
        prefer: [{ metric: "net_value_per_month", tie: 0 }],
      }),
      [s90, s80]
    );

    expect(screen.getByTestId("server-checking")).toBeDefined();
    expect(screen.getByTestId("sweet-spot-marker").getAttribute("data-config-id")).toBe("cfg-90");
    expect(screen.getByTestId("top3-item-1").getAttribute("data-config-id")).toBe("cfg-90");

    await waitFor(() => expect(screen.getByTestId("server-check-failed")).toBeDefined(), {
      timeout: 2000,
    });
    expect(screen.getByTestId("sweet-spot-marker").getAttribute("data-config-id")).toBe("cfg-90");
    expect(screen.getByTestId("top3-item-1").getAttribute("data-config-id")).toBe("cfg-90");
  });

  it("Finding 3 (D5): opens and resets with full stored demand (retaining chosen currency) and POSTs every stored must unchanged", async () => {
    const storedDemand = {
      volume_per_month: 50000,
      money: {
        value_per_success_usd: 1,
        cost_per_failure_usd: 0.2,
        cost_per_violation_usd: 50,
      },
      must: [
        { fact: "residency", in: ["eu", "us"] },
        { metric: "monthly_cost_usd", max: 500, scope: "scenario_set" },
        { metric: "correctness", min: 0.9, scope: "population", confidence: 0.99 },
        { metric: "latency_p95_s", min: 0.2, max: 2.0, scope: "scenario_set" },
        { metric: "violation_rate", max: 0.05, scope: "population", confidence: 0.95 },
      ],
      prefer: [{ metric: "net_value_per_month", tie: 0 }],
    };
    stubRank(() => rankResponse("cfg-1", ["cfg-1", "cfg-2"]));
    renderView(resultsWith(storedDemand), [
      item("cfg-1", {
        correctness: 0.92,
        violationRate: 0,
        costPerRun: 0.008,
        latencyP95: 0.8,
        tieGroup: 1,
      }),
      threeItems[1]!,
      item("cfg-fast-fail", { correctness: 0.95, latencyP95: 0.1, costPerRun: 0.005 }),
    ]);

    expect((screen.getByLabelText(/Spend cap/i) as HTMLInputElement).value).toBe("500");
    expect((screen.getByLabelText("Min correctness") as HTMLInputElement).value).toBe("90");
    expect((screen.getByLabelText("Max p95 latency") as HTMLInputElement).value).toBe("2");

    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });
    expect(bodies[0]!.must).toEqual(storedDemand.must);

    // Switch to INR, edit budget, then reset -> keeps INR and restores stored demand
    fireEvent.click(screen.getByTestId("currency-inr"));
    const budget = screen.getByLabelText(/Spend cap/i) as HTMLInputElement;
    fireEvent.change(budget, { target: { value: "88000" } });
    fireEvent.keyDown(budget, { key: "Enter" });
    await waitFor(() => expect(bodies.length).toBeGreaterThan(1), { timeout: 2000 });

    fireEvent.click(screen.getByRole("button", { name: /Reset/i }));
    expect(screen.getByRole("button", { name: /INR/i }).getAttribute("aria-pressed")).toBe("true");
    expect((screen.getByLabelText(/Spend cap/i) as HTMLInputElement).value).toBe("44000");
    await waitFor(() => expect(bodies.length).toBeGreaterThan(2), { timeout: 2000 });
    expect(bodies[bodies.length - 1]!.must).toEqual(storedDemand.must);
  });

  it("D2: POSTs net_value_per_month first in prefer, followed by stored prefs", async () => {
    stubRank(() => rankResponse("cfg-2", ["cfg-2", "cfg-1"]));
    renderView(
      resultsWith({
        volume_per_month: 50000,
        money: {
          value_per_success_usd: 1,
          cost_per_failure_usd: 0.2,
          cost_per_violation_usd: 50,
        },
        must: [{ fact: "residency", in: ["eu", "us"] }],
        prefer: [{ metric: "correctness", tie: 0.02 }],
      })
    );
    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });
    expect(bodies[0]!.prefer).toEqual([
      { metric: "net_value_per_month", tie: 0 },
      { metric: "correctness", tie: 0.02 },
    ]);
  });

  it("Finding 5 (D7): reverse disagreement and server rejecting all", async () => {
    stubRank(() => rankResponse("cfg-1", ["cfg-1", "cfg-2"]));
    const { unmount } = renderView(
      resultsWith({
        volume_per_month: 50000,
        money: {
          value_per_success_usd: 1,
          cost_per_failure_usd: 0.2,
          cost_per_violation_usd: 50,
        },
        must: [{ metric: "correctness", min: 0.99, scope: "scenario_set" }],
        prefer: [],
      })
    );
    await waitFor(() => expect(screen.getByTestId("server-disagree-warning")).toBeDefined(), {
      timeout: 2000,
    });
    expect(screen.getByTestId("server-disagree-warning").textContent).toContain("cfg-1");
    unmount();

    bodies = [];
    stubRank(() =>
      rankResponse(null, ["cfg-1", "cfg-2", "cfg-3"], {
        "cfg-1": false,
        "cfg-2": false,
        "cfg-3": false,
      })
    );
    renderView();
    await waitFor(() => expect(screen.getByTestId("empty-all-excluded")).toBeDefined(), {
      timeout: 2000,
    });
  });

  it("Finding 6 (D7): uses server tie_group in tie note & export and filters top 3 before slicing", async () => {
    const blobs: Blob[] = [];
    vi.spyOn(URL, "createObjectURL").mockImplementation((blob: Blob | MediaSource) => {
      blobs.push(blob as Blob);
      return `blob:mock-${blobs.length}`;
    });
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
    stubRank(() =>
      rankResponse(
        "cfg-1",
        ["cfg-missing", "cfg-1", "cfg-2", "cfg-3"],
        {},
        "RECOMMEND",
        { "cfg-missing": 5, "cfg-1": 5, "cfg-3": 5, "cfg-2": 6 }
      )
    );
    renderView();
    await waitFor(
      () => {
        expect(bodies.length).toBeGreaterThan(0);
        expect(screen.queryByTestId("server-checking")).toBeNull();
      },
      { timeout: 2000 }
    );
    const warningText = screen.getByTestId("tied-warning").textContent ?? "";
    expect(warningText).toContain("5");
    expect(screen.getByTestId("top3-item-1").getAttribute("data-config-id")).toBe("cfg-1");
    expect(screen.getByTestId("top3-item-2").getAttribute("data-config-id")).toBe("cfg-2");
    expect(screen.getByTestId("top3-item-3").getAttribute("data-config-id")).toBe("cfg-3");

    fireEvent.click(screen.getByRole("button", { name: "Export JSON" }));
    expect(blobs).toHaveLength(1);
    const exported = JSON.parse(await blobs[0]!.text()) as {
      result: { tiedWithSweetSpot: string[] };
    };
    expect(exported.result.tiedWithSweetSpot).toEqual(["cfg-3"]);
  });

  it("D4: stored not_in uses FactMust.forbidden so missing facts pass, and toggling switches to in", async () => {
    const ok = item("cfg-ok", { correctness: 0.9, facts: { licence: ["mit"] } });
    const bad = item("cfg-bad", { correctness: 0.99, facts: { licence: ["proprietary"] } });
    const silent = item("cfg-silent", { correctness: 0.95, facts: {} });

    stubRank(() => rankResponse("cfg-silent", ["cfg-silent", "cfg-ok", "cfg-bad"], { "cfg-bad": false }));
    renderView(
      resultsWith({
        volume_per_month: 50000,
        money: { value_per_success_usd: 1, cost_per_failure_usd: 0.2, cost_per_violation_usd: 50 },
        must: [{ fact: "licence", not_in: ["proprietary"] }],
        prefer: [],
      }),
      [ok, bad, silent]
    );

    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });
    expect(bodies[0]!.must).toEqual([{ fact: "licence", not_in: ["proprietary"] }]);

    fireEvent.click(screen.getByLabelText("licence: proprietary"));
    await waitFor(() => expect(bodies.length).toBeGreaterThan(1), { timeout: 2000 });
    expect(bodies[1]!.must).toEqual([{ fact: "licence", in: ["mit", "proprietary"] }]);
  });

  it("D4: POSTs typed fact values (true stays true, 4 stays 4) from the typed facts map", async () => {
    const typedA = {
      ...item("cfg-a", { correctness: 0.95 }),
      facts: { local: [true], gpu: [4] },
    };
    const typedB = {
      ...item("cfg-b", { correctness: 0.9 }),
      facts: { local: [false], gpu: [2] },
    };

    stubRank(() => rankResponse("cfg-a", ["cfg-a", "cfg-b"], { "cfg-b": false }));
    renderView(
      resultsWith({
        volume_per_month: 50000,
        money: { value_per_success_usd: 1, cost_per_failure_usd: 0.2, cost_per_violation_usd: 50 },
        must: [{ fact: "local", not_in: [false] }],
        prefer: [],
      }),
      [typedA, typedB]
    );

    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });
    expect(bodies[0]!.must).toEqual([{ fact: "local", not_in: [false] }]);
    expect((screen.getByLabelText("local: true") as HTMLInputElement).checked).toBe(true);

    fireEvent.click(screen.getByLabelText("gpu: 4"));
    fireEvent.click(screen.getByLabelText("local: false"));
    await waitFor(() => expect(bodies.length).toBeGreaterThan(1), { timeout: 2000 });
    const latest = bodies[bodies.length - 1]!;
    expect(latest.must).toEqual([
      { fact: "local", in: [true, false] },
      { fact: "gpu", in: [4] },
    ]);
  });

  it("D4: a null fact value posts null when toggled off and on, never the string", async () => {
    const nullFact = {
      ...item("cfg-null", { correctness: 0.95 }),
      facts: { policy: [null] },
    };

    stubRank(() => rankResponse("cfg-null", ["cfg-null"]));
    renderView(
      resultsWith({
        volume_per_month: 50000,
        money: { value_per_success_usd: 1, cost_per_failure_usd: 0.2, cost_per_violation_usd: 50 },
        must: [],
        prefer: [],
      }),
      [nullFact]
    );

    const checkbox = (await screen.findByLabelText("policy: null")) as HTMLInputElement;
    expect(checkbox.checked).toBe(false);
    const postAndRead = async () => {
      const before = bodies.length;
      fireEvent.click(checkbox);
      await waitFor(() => expect(bodies.length).toBeGreaterThan(before), { timeout: 2000 });
      return bodies[bodies.length - 1]!.must;
    };

    expect(await postAndRead()).toEqual([{ fact: "policy", in: [null] }]);
    expect(checkbox.checked).toBe(true);
    expect(await postAndRead()).toEqual([]);
    expect(checkbox.checked).toBe(false);
    expect(await postAndRead()).toEqual([{ fact: "policy", in: [null] }]);
    expect(checkbox.checked).toBe(true);
  });

  it("D4: nested map fact value renders JSON label, keeps checked state via sameFact, and posts the typed map", async () => {
    const price = { input_per_m: 2, output_per_m: 8 };
    const priceDiffOrder = { output_per_m: 8, input_per_m: 2 };
    const setupWithPrice = {
      ...item("cfg-price", { correctness: 0.95 }),
      facts: { price: [price] },
    };

    stubRank(() => rankResponse("cfg-price", ["cfg-price"]));
    renderView(
      resultsWith({
        volume_per_month: 50000,
        money: { value_per_success_usd: 1, cost_per_failure_usd: 0.2, cost_per_violation_usd: 50 },
        must: [{ fact: "price", in: [priceDiffOrder] }],
        prefer: [],
      }),
      [setupWithPrice]
    );

    const checkbox = (await screen.findByLabelText(
      'price: {"input_per_m":2,"output_per_m":8}'
    )) as HTMLInputElement;
    expect(checkbox.checked).toBe(true);
    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });
    expect(bodies[0]!.must).toEqual([{ fact: "price", in: [priceDiffOrder] }]);

    // Uncheck then re-check -> posts the typed map object, never a string
    fireEvent.click(checkbox);
    await waitFor(() => expect(bodies.length).toBeGreaterThan(1), { timeout: 2000 });
    expect(bodies[bodies.length - 1]!.must).toEqual([]);
    expect(checkbox.checked).toBe(false);

    fireEvent.click(checkbox);
    await waitFor(() => expect(bodies.length).toBeGreaterThan(2), { timeout: 2000 });
    expect(bodies[bodies.length - 1]!.must).toEqual([{ fact: "price", in: [price] }]);
    expect(checkbox.checked).toBe(true);
  });

  it("D4: reconcile keeps a text fact eligible when the must forbids boolean true", async () => {
    const text = {
      ...item("cfg-text", { correctness: 0.95 }),
      facts: { flag: ["true"] },
    };
    const bool = {
      ...item("cfg-bool", { correctness: 0.9 }),
      facts: { flag: [true] },
    };

    stubRank(() => rankResponse("cfg-text", ["cfg-text", "cfg-bool"]));
    renderView(
      resultsWith({
        volume_per_month: 50000,
        money: { value_per_success_usd: 1, cost_per_failure_usd: 0.2, cost_per_violation_usd: 50 },
        must: [{ fact: "flag", not_in: [true] }],
        prefer: [],
      }),
      [text, bool]
    );

    // The text "true" is not the boolean true (server and Python agree): the
    // local exclusion is gone, and the server's all_met row keeps the marker.
    const initialTradeOpt = lastChartOption("Monthly running cost versus observed correctness");
    const initialExcludedIds = initialTradeOpt.series
      .find((s: any) => s.name === "Excluded")
      .data.map((d: any) => d.row.configId);
    expect(initialExcludedIds).not.toContain("cfg-text");
    expect(initialExcludedIds).toContain("cfg-bool");
    await waitFor(
      () =>
        expect(
          screen.getByTestId("sweet-spot-marker").getAttribute("data-config-id")
        ).toBe("cfg-text"),
      { timeout: 2000 }
    );
    const finalTradeOpt = lastChartOption("Monthly running cost versus observed correctness");
    const finalExcludedIds = finalTradeOpt.series
      .find((s: any) => s.name === "Excluded")
      .data.map((d: any) => d.row.configId);
    expect(finalExcludedIds).not.toContain("cfg-text");
    expect(finalExcludedIds).toContain("cfg-bool");
    fireEvent.click(screen.getByRole("button", { name: /Excluded setups/i }));
    expect(screen.getByTestId("excluded-setup-cfg-bool").textContent).toContain("flag");
    expect(screen.queryByTestId("excluded-setup-cfg-text")).toBeNull();
  });

  it("Finding 7 (D7): recomputes frontier from reconciled eligible rows when server disqualifies local leader", async () => {
    const dom = item("cfg-dom", { correctness: 0.99, violationRate: 0, costPerRun: 0.002 });
    const mid = item("cfg-mid", { correctness: 0.9, violationRate: 0, costPerRun: 0.005 });
    const high = item("cfg-high", { correctness: 0.95, violationRate: 0, costPerRun: 0.008 });
    stubRank(() =>
      rankResponse("cfg-high", ["cfg-dom", "cfg-high", "cfg-mid"], { "cfg-dom": false })
    );
    renderView(resultsWith(priceOnlyDemand), [dom, mid, high]);

    await waitFor(() => {
      const tradeOpt = lastChartOption("Monthly running cost versus observed correctness");
      const excludedSeries = tradeOpt?.series?.find((s: any) => s.name === "Excluded");
      expect(excludedSeries?.data?.some((d: any) => d.row.configId === "cfg-dom")).toBe(true);
    });
    const tradeOpt = lastChartOption("Monthly running cost versus observed correctness");
    const frontierSeries = tradeOpt.series.find((s: any) => s.name === "Frontier");
    expect(frontierSeries.data.map((d: any) => d.row.configId)).not.toContain("cfg-dom");
  });

  it("Finding 9 (D6): disables Export JSON with a reason when money is missing, and rejects negative/empty money inline without POST", async () => {
    const blobs: Blob[] = [];
    vi.spyOn(URL, "createObjectURL").mockImplementation((blob: Blob | MediaSource) => {
      blobs.push(blob as Blob);
      return `blob:mock-${blobs.length}`;
    });
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
    stubRank(() => rankResponse("cfg-1", ["cfg-1"]));
    const { unmount } = renderView(
      resultsWith({
        volume_per_month: 50000,
        must: [],
        prefer: [],
      })
    );

    const exportBtn = screen.getByRole("button", { name: "Export JSON" }) as HTMLButtonElement;
    expect(exportBtn.disabled).toBe(true);
    expect(screen.getByTestId("export-json-disabled-reason")).toBeDefined();
    fireEvent.click(exportBtn);
    expect(blobs).toHaveLength(0);
    unmount();

    bodies = [];
    renderView();
    await waitFor(() => expect(bodies.length).toBeGreaterThan(0), { timeout: 2000 });
    const initialPosts = bodies.length;

    const valInput = screen.getByLabelText("Correct task value") as HTMLInputElement;
    fireEvent.change(valInput, { target: { value: "-2" } });
    fireEvent.blur(valInput);
    expect(valInput.getAttribute("aria-invalid")).toBe("true");
    expect(screen.getByTestId("error-valuePerSuccess")).toBeDefined();
    expect((screen.getByRole("button", { name: "Export JSON" }) as HTMLButtonElement).disabled).toBe(
      true
    );
    await new Promise((resolve) => setTimeout(resolve, 450));
    expect(bodies).toHaveLength(initialPosts);

    fireEvent.change(valInput, { target: { value: "" } });
    fireEvent.blur(valInput);
    expect(valInput.getAttribute("aria-invalid")).toBe("true");
    expect(screen.getByTestId("error-valuePerSuccess")).toBeDefined();
    await new Promise((resolve) => setTimeout(resolve, 450));
    expect(bodies).toHaveLength(initialPosts);
  });

  it("Finding 10 (D8): shows not-measured list in every state including all-incomplete and all-excluded", async () => {
    stubRank(() => rankResponse(null, [], {}, "NONE"));
    const { unmount } = renderView(resultsWith(), [item("cfg-inc", { latencyP95: null })]);
    expect(screen.getByTestId("empty-none-measured")).toBeDefined();
    expect(screen.getByTestId("not-measured-cfg-inc")).toBeDefined();
    unmount();

    renderView(
      resultsWith({
        volume_per_month: 50000,
        money: { value_per_success_usd: 1, cost_per_failure_usd: 0.2, cost_per_violation_usd: 50 },
        must: [{ metric: "correctness", min: 0.999, scope: "scenario_set" }],
        prefer: [],
      }),
      [item("cfg-1", { correctness: 0.9 }), item("cfg-inc-2", { latencyP95: null })]
    );
    expect(screen.getByTestId("empty-all-excluded")).toBeDefined();
    expect(screen.getByTestId("not-measured-cfg-inc-2")).toBeDefined();
  });

  it("Finding 11 (D8): switching to Table hides Chart panel and makes it non-focusable", async () => {
    stubRank(() => rankResponse("cfg-2", ["cfg-2", "cfg-1", "cfg-3"]));
    renderView();

    const tablist = screen.getByRole("tablist", { name: "Cost of quality view toggle" });
    const chartTab = within(tablist).getByRole("tab", { name: "Chart" });
    const tableTab = within(tablist).getByRole("tab", { name: "Table" });
    const chartPanelId = chartTab.getAttribute("aria-controls")!;

    chartTab.focus();
    fireEvent.keyDown(chartTab, { key: "ArrowRight" });
    await waitFor(() => expect(tableTab.getAttribute("aria-selected")).toBe("true"));

    const chartPanel = document.getElementById(chartPanelId)!;
    expect(chartPanel.getAttribute("data-state")).toBe("inactive");
    expect(chartPanel.hidden).toBe(true);
    expect(chartPanel.tabIndex).toBe(-1);

    const g2Tablist = screen.getByRole("tablist", { name: "Trade-off map view toggle" });
    const g2ChartTab = within(g2Tablist).getByRole("tab", { name: "Chart" });
    const g2TableTab = within(g2Tablist).getByRole("tab", { name: "Table" });
    const g2ChartPanelId = g2ChartTab.getAttribute("aria-controls")!;
    g2ChartTab.focus();
    fireEvent.keyDown(g2ChartTab, { key: "ArrowRight" });
    await waitFor(() => expect(g2TableTab.getAttribute("aria-selected")).toBe("true"));
    const g2ChartPanel = document.getElementById(g2ChartPanelId)!;
    expect(g2ChartPanel.hidden).toBe(true);
    expect(g2ChartPanel.tabIndex).toBe(-1);
  });
});
