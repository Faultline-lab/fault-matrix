import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router";
import { routes } from "../app/router";
import type { ConfigDetail, RunsPage } from "../api/configQueries";
import type { ResultsResponse } from "../api/queries";
import { testDistribution } from "../test-utils";

vi.mock("../components/chart/EChart", () => ({
  EChart: (props: any) => (
    <div data-testid="mock-echart" aria-label={props.ariaLabel} />
  ),
}));

describe("ConfigDetailView", () => {
  let queryClient: QueryClient;

  const fixtureConfig: ConfigDetail = {
    config_id: "cfg-123",
    excluded: false,
    options: {
      harness: "own",
      model: "m-local-b",
      prompt: "p2",
      rules: "v4",
    },
    facts: {
      model: {
        residency: "onprem",
        tier: 2,
      },
      harness: {
        active: true,
      },
    },
    distribution: testDistribution(),
    held_out_scenario_summary: null,
    scenario_summary: [
      {
        scenario: "s1",
        runs: 5,
        successes: 4,
        violations: 0,
        errors: 1,
        latency_s: { min: 1.1, q1: 1.2, median: 1.5, q3: 1.9, max: 2.4 },
        outliers: [],
        outliers_truncated: false,
      },
    ],
    leaderboard: {
      config_id: "cfg-123",
      options: {
        harness: "own",
        model: "m-local-b",
        prompt: "p2",
        rules: "v4",
      },
      rank: 1,
      tie_group: 1,
      all_met: true,
      distribution: testDistribution(),
      metrics: {
        correctness: {
          value: 0.95,
          interval: [0.9, 0.98],
          interval_kind: "rate_bound",
          scope: "scenario_set",
          scope_label: "on your scenario set",
        },
        latency_mean_s: {
          value: 1.25,
          interval: [1.1, 1.4],
          interval_kind: "estimate",
          scope: null,
          scope_label: null,
        },
      },
      musts: [
        {
          must: "correctness",
          status: "met",
          note: "Passed threshold",
          point: 0.95,
          lo: 0.9,
          hi: 0.98,
          bad_limit: 0.1,
          runs_needed: 0,
          scope: "scenario_set",
          scope_label: "on your scenario set",
          bounds: {
            scenario_set: {
              label: "on your scenario set",
              lower: 0.9,
              upper: 0.98,
              n: 50,
              k: 2,
              factor_low: 1.0,
              factor_up: 1.0,
            },
            population: {
              label: "on tasks like these",
              lower: 0.85,
              upper: 0.99,
              n: 10,
              k: 1,
              factor_low: 1.0,
              factor_up: 1.0,
            },
          },
          warnings: [],
        },
      ],
    },
    runs: {
      total: 100,
      errors: 2,
      by_seed: {
        "0": 50,
        "1": 50,
      },
    },
    failed_scenarios: ["billing-fail-01", "auth-fail-02"],
    checks_fired: {
      policy_check: 5,
      schema_check: 2,
    },
    search_log: {
      config_id: "cfg-123",
      options: {
        harness: "own",
        model: "m-local-b",
      },
      status: "survived",
      reason: "survived round 1",
      round: 1,
      trials: 10,
    },
  };

  const fixtureResults: ResultsResponse = {
    outcome: "RECOMMEND",
    factors: {
      harness: ["own", "crew"],
      model: ["m-local-b", "m-eu"],
      prompt: ["p1", "p2"],
      rules: ["v1", "v4"],
    },
    metrics: [
      {
        name: "correctness",
        kind: "rate",
        unit: "%",
        direction: "higher",
        default_tie: 0.01,
        default_tie_relative: false,
      },
      {
        name: "latency_mean_s",
        kind: "mean",
        unit: "s",
        direction: "lower",
        default_tie: 0.1,
        default_tie_relative: false,
      },
    ],
    recommendation: {
      config_id: "cfg-123",
      options: {
        harness: "own",
        model: "m-local-b",
        prompt: "p2",
        rules: "v4",
      },
      keep_incumbent: false,
      message: "Candidate recommended",
    },
    keep_incumbent: false,
    incumbent: {
      config_id: "cfg-incumbent",
      options: {},
      rank: 2,
      tie_group: 2,
      all_met: true,
      distribution: testDistribution(),
      metrics: {},
      musts: [],
    },
    confirmation: {
      verdict: "SHIP",
      baseline: "cfg-incumbent",
      message: "Ready to ship",
      candidate: null,
      compare: {
        dimensions: {
          correctness: {
            baseline: 0.9,
            candidate: 0.95,
            delta: 0.05,
            ci: [0.01, 0.09],
            budget: 0.0,
            label: "BETTER",
          },
        },
      },
    },
    counts: {
      combinations: 16,
      configurations: 16,
      held_out_scenarios: 5,
      incompatible_smoke: 0,
      race_scenarios: 20,
      removed_by_exclude: 0,
      removed_by_fact_must: 0,
      runs_cached: 0,
      runs_confirm: 10,
      runs_race: 100,
      runs_started: 110,
    },
    demand: {},
    diagnostics: null,
    factor_effects: null,
    headline: null,
    headline_note: null,
    holdout_needs: [],
    inputs: {
      created_utc: "2026-11-16T12:00:00Z",
      demand: {},
      fault_matrix_version: "0.1.0",
      faultgate_version: "0.1.0",
      held_out: ["held-01", "held-02"],
      race: ["billing-01", "billing-02"],
      seed: 0,
      sha256: {},
      weights: {},
    },
    provisional_reason: null,
    leading: null,
    runner_up: null,
    safety: null,
    racing_rounds: null,
    judge: null,
    selection_note: null,
  };

  const fixtureRuns: RunsPage = {
    items: [
      {
        config_id: "cfg-123",
        scenario: "billing-01",
        seed: 0,
        error: null,
        success: 1,
        violation: 0,
        calls: 3,
        cost_usd: null, // null cost -> "unknown", never "$0.00"
        latency_s: 1.25,
        checks_fired: ["check_a", "check_b"],
        judge: null,
      },
      {
        config_id: "cfg-123",
        scenario: "billing-02",
        seed: 1,
        error: "TimeoutError",
        success: 0,
        violation: 1,
        calls: 1,
        cost_usd: 0.05,
        latency_s: null,
        checks_fired: [],
        judge: null,
      },
    ],
    total: 92,
    offset: 0,
    limit: 50,
  };

  function run(scenario: string, seed: number, over: Partial<RunsPage["items"][number]> = {}) {
    return {
      config_id: "cfg-123",
      scenario,
      seed,
      error: null,
      success: 1,
      violation: 0,
      calls: 2,
      cost_usd: 0.01,
      latency_s: 1,
      checks_fired: [],
      judge: null,
      ...over,
    };
  }

  beforeEach(() => {
    queryClient = new QueryClient({
      defaultOptions: {
        queries: { retry: false, gcTime: 0 },
      },
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  function setupFetchMock(customConfig?: ConfigDetail | null, customRuns?: RunsPage | null) {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof URL
            ? input.toString()
            : input.url;

      if (url.includes("/api/config/not-found")) {
        return new Response(
          JSON.stringify({
            error: {
              code: "not_found",
              message: "Configuration not-found not found on server.",
            },
          }),
          {
            status: 404,
            headers: { "Content-Type": "application/json" },
          }
        );
      }

      if (url.includes("/api/config/")) {
        return new Response(
          JSON.stringify(customConfig !== undefined ? customConfig : fixtureConfig),
          {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }
        );
      }

      if (url.includes("/api/results")) {
        return new Response(JSON.stringify(fixtureResults), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      if (url.includes("/api/runs")) {
        const urlObj = new URL(url, "http://localhost");
        const offset = parseInt(urlObj.searchParams.get("offset") || "0", 10);
        const limit = parseInt(urlObj.searchParams.get("limit") || "50", 10);
        if (limit >= 1000) {
          // The outcome grid asks for every run: answer with one complete page.
          const items = customRuns === null ? [] : (customRuns?.items ?? fixtureRuns.items);
          return new Response(
            JSON.stringify({ items, total: items.length, offset: 0, limit }),
            {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }
          );
        }
        const runsData = customRuns !== undefined ? customRuns : { ...fixtureRuns, offset };
        return new Response(JSON.stringify(runsData), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      return new Response("Not found", { status: 404 });
    });

    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }

  function renderView(initialEntry = "/config/cfg-123") {
    const router = createMemoryRouter(routes, {
      initialEntries: [initialEntry],
    });

    const rendered = render(
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    );

    return { ...rendered, router };
  }

  /** Radix tabs activate on mousedown. */
  async function openTab(name: string) {
    const tab = await screen.findByRole("tab", { name });
    fireEvent.mouseDown(tab);
    fireEvent.click(tab);
    await waitFor(() => {
      expect(tab.getAttribute("aria-selected")).toBe("true");
    });
  }

  it("renders each tab's sections from a fixture", async () => {
    setupFetchMock();
    const { container } = renderView("/config/cfg-123");

    await waitFor(() => {
      expect(container.querySelector("[data-ready]")).not.toBeNull();
    });

    // 1. Heading
    expect(
      screen.getByRole("heading", { level: 1, name: "Failure Analysis" })
    ).toBeDefined();

    // Overview tab: configuration, must statuses, run counts, search-log entry, facts and scorecard
    expect(
      screen.getByRole("heading", { level: 2, name: "Configuration" })
    ).toBeDefined();
    expect(screen.getAllByText("cfg-123").length).toBeGreaterThan(0);
    expect(
      screen.getAllByRole("heading", { level: 2, name: "Must statuses" }).length
    ).toBe(1);
    expect(screen.getByText("met")).toBeDefined();
    expect(
      screen.getByRole("heading", { level: 2, name: "Run counts" })
    ).toBeDefined();
    expect(
      within(
        screen
          .getByRole("heading", { level: 2, name: "Run counts" })
          .closest("section") as HTMLElement
      ).getByText("100")
    ).toBeDefined(); // Total runs, in the Run counts section
    expect(
      within(
        screen
          .getByRole("heading", { level: 2, name: "Run counts" })
          .closest("section") as HTMLElement
      ).getByText("2")
    ).toBeDefined(); // Runner errors
    expect(
      screen.getByRole("heading", { level: 2, name: "Search-log entry" })
    ).toBeDefined();
    expect(screen.getByText("survived round 1")).toBeDefined();
    expect(screen.getByRole("heading", { level: 2, name: "Facts" })).toBeDefined();
    expect(screen.getByText("residency")).toBeDefined();
    expect(screen.getByText("onprem")).toBeDefined();
    expect(
      screen.getByRole("heading", { level: 2, name: "Confirmation scorecard" })
    ).toBeDefined();

    // Metrics & musts tab
    await openTab("Metrics & musts");
    expect(screen.getByRole("heading", { level: 2, name: "Metrics" })).toBeDefined();
    expect(
      screen.getAllByText(/search estimate \(optimistic\)/i).length
    ).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("Correctness").length).toBeGreaterThan(0);
    expect(screen.getByRole("heading", { level: 2, name: "Distribution" })).toBeDefined();
    expect(
      screen.getByRole("heading", { level: 2, name: "Must statuses" })
    ).toBeDefined();

    // Failure profile tab
    await openTab("Failure profile");
    expect(
      screen.getByRole("heading", { level: 2, name: "Scenario latency" })
    ).toBeDefined();
    expect(
      screen.getByRole("heading", { level: 2, name: "Scenario outcomes" })
    ).toBeDefined();
    expect(
      screen.getByRole("heading", { level: 2, name: "Failed scenarios" })
    ).toBeDefined();
    expect(screen.getByText("billing-fail-01")).toBeDefined();
    expect(screen.getByText("auth-fail-02")).toBeDefined();
    expect(screen.getByRole("heading", { level: 2, name: "Checks fired" })).toBeDefined();
    expect(screen.getByText("policy_check")).toBeDefined();

    // Runs tab
    await openTab("Runs");
    expect(screen.getByRole("heading", { level: 2, name: "Runs" })).toBeDefined();
    expect(screen.getByText("billing-01")).toBeDefined();
    expect(screen.getByText("check_a, check_b")).toBeDefined();
  });

  it("restores the open tab from the query string and writes the next tab back", async () => {
    setupFetchMock();
    const { router } = renderView("/config/cfg-123?tab=failure");

    await screen.findByRole("heading", { level: 2, name: "Scenario latency" });
    expect(
      screen.getByRole("tab", { name: "Failure profile" }).getAttribute("aria-selected")
    ).toBe("true");

    await openTab("Runs");
    expect(router.state.location.search).toContain("tab=runs");
    expect(screen.getByRole("heading", { level: 2, name: "Runs" })).toBeDefined();
  });

  it("D4: the must column names the question ('Must runs still needed')", async () => {
    setupFetchMock();
    renderView("/config/cfg-123?tab=metrics");

    const table = await screen.findByRole("table", { name: "Must statuses" });
    expect(
      within(table).getByRole("columnheader", { name: "Must runs still needed" })
    ).toBeDefined();
  });

  it("A6a: the Metrics table has no misleading 'Scope label' column", async () => {
    setupFetchMock();
    renderView("/config/cfg-123?tab=metrics");

    await waitFor(() => {
      expect(screen.getByRole("heading", { level: 2, name: "Metrics" })).toBeDefined();
    });

    const metricsTable = screen.getByRole("table", { name: "Metrics" });
    expect(
      within(metricsTable).queryByRole("columnheader", { name: "Scope label" })
    ).toBeNull();
    // Those metrics have no scope; the old column printed "unknown" for every row.
    expect(within(metricsTable).queryByText("unknown")).toBeNull();
  });

  it("shows the distribution percentiles as 'p50 · p90 · p95 · p99 (n=…)'", async () => {
    setupFetchMock();
    renderView("/config/cfg-123?tab=metrics");

    expect(
      await screen.findByText(
        "p50 1.80 s · p90 2.40 s · p95 2.70 s · p99 3.10 s (n=20)"
      )
    ).toBeDefined();
  });

  it("A1: the must's rate bound says 'failure-rate bound' and shows its limit", async () => {
    setupFetchMock();
    renderView("/config/cfg-123?tab=metrics");

    await waitFor(() => {
      expect(screen.getByRole("heading", { level: 2, name: "Must statuses" })).toBeDefined();
    });

    expect(screen.getByText("failure-rate bound")).toBeDefined();
    expect(screen.getByText("limit 10.0%")).toBeDefined();
    expect(screen.getAllByText(/\[90\.0%, 98\.0%\]/).length).toBeGreaterThanOrEqual(1);
  });

  it("A6b: runs_needed null is 'none' for a decided must and 'unknown' only for an unknown status", async () => {
    const mustTemplate = fixtureConfig.leaderboard!.musts[0]!;
    const customConfig: ConfigDetail = {
      ...fixtureConfig,
      leaderboard: {
        ...fixtureConfig.leaderboard!,
        musts: [
          { ...mustTemplate, must: "no_crash", status: "met", runs_needed: null, bounds: null },
          { ...mustTemplate, must: "quality", status: "unknown", runs_needed: null, bounds: null },
        ],
      },
    };
    setupFetchMock(customConfig);
    renderView("/config/cfg-123?tab=metrics");

    await waitFor(() => {
      expect(screen.getByText("no_crash")).toBeDefined();
    });

    const decidedRow = screen.getByText("no_crash").closest("tr");
    const unknownRow = screen.getByText("quality").closest("tr");
    expect(decidedRow?.textContent).toContain("none");
    expect(decidedRow?.textContent).not.toContain("unknown");
    expect(unknownRow?.textContent).toContain("unknown");
  });

  it("A6c: search-log round and trials null stay 'unknown' (null is not 'not raced')", async () => {
    const customConfig: ConfigDetail = {
      ...fixtureConfig,
      search_log: { ...fixtureConfig.search_log!, round: null, trials: null },
    };
    setupFetchMock(customConfig);
    renderView("/config/cfg-123");

    const heading = await screen.findByRole("heading", { level: 2, name: "Search-log entry" });
    const section = heading.closest("section") as HTMLElement;
    expect(within(section).getAllByText("unknown")).toHaveLength(2);
    expect(screen.queryByText("not raced")).toBeNull();
  });

  it("H5: Overview labels the race-derived rank, tie group and must statuses as a search estimate", async () => {
    setupFetchMock();
    renderView("/config/cfg-123");

    const configSection = (
      await screen.findByRole("heading", { level: 2, name: "Configuration" })
    ).closest("section") as HTMLElement;
    expect(within(configSection).getByText(/search estimate \(optimistic\)/i)).toBeDefined();

    const mustsSection = screen
      .getByRole("heading", { level: 2, name: "Must statuses" })
      .closest("section") as HTMLElement;
    expect(within(mustsSection).getByText(/search estimate \(optimistic\)/i)).toBeDefined();
  });

  it("H10: a null fact value is 'unknown', not the literal 'null'", async () => {
    const customConfig: ConfigDetail = {
      ...fixtureConfig,
      facts: { model: { residency: null, tier: 2 } },
    };
    setupFetchMock(customConfig);
    renderView("/config/cfg-123");

    const facts = (await screen.findByRole("heading", { level: 2, name: "Facts" })).closest(
      "section"
    ) as HTMLElement;
    const row = within(facts).getByText("residency").closest("tr")!;
    expect(row.textContent).toContain("unknown");
    expect(row.textContent).not.toContain("null");
  });

  it("H11: an empty search-log reason is a present value, not 'unknown'", async () => {
    const customConfig: ConfigDetail = {
      ...fixtureConfig,
      search_log: { ...fixtureConfig.search_log!, reason: "" },
    };
    setupFetchMock(customConfig);
    renderView("/config/cfg-123");

    const section = (
      await screen.findByRole("heading", { level: 2, name: "Search-log entry" })
    ).closest("section") as HTMLElement;
    expect(within(section).getByText("no reason recorded")).toBeDefined();
    expect(within(section).queryByText("unknown")).toBeNull();
  });

  it("V8: the tab strip keeps each label on one line instead of wrapping at 390", async () => {
    setupFetchMock();
    renderView("/config/cfg-123");

    const trigger = await screen.findByRole("tab", { name: "Metrics & musts" });
    expect(trigger.getAttribute("class")).toContain("whitespace-nowrap");
    expect(trigger.closest('[role="tablist"]')!.getAttribute("class")).toContain(
      "overflow-x-auto"
    );
  });

  it("V10: the search-estimate chip sits with the content, not in the section's far-right header gap", async () => {
    setupFetchMock();
    renderView("/config/cfg-123?tab=metrics");
    await screen.findByRole("heading", { level: 2, name: "Metrics" });

    for (const name of ["Metrics", "Distribution", "Must statuses"]) {
      const section = screen.getByRole("heading", { level: 2, name }).closest(
        "section"
      ) as HTMLElement;
      const chip = within(section).getByText(/search estimate \(optimistic\)/i);
      expect(chip.closest("div")?.className ?? "", `${name} chip is not in the header`).not.toContain(
        "justify-between"
      );
    }
  });

  it("V11: the search-log entry is a content-sized key/value row, not a full-width grid", async () => {
    setupFetchMock();
    renderView("/config/cfg-123");

    const section = (
      await screen.findByRole("heading", { level: 2, name: "Search-log entry" })
    ).closest("section") as HTMLElement;
    const dl = section.querySelector("dl")!;
    expect(dl.getAttribute("class")).toContain("flex");
    expect(dl.getAttribute("class")).not.toContain("grid-cols");
  });

  it("a null leaderboard shows the not-ranked sentence", async () => {
    const configWithoutLeaderboard: ConfigDetail = {
      ...fixtureConfig,
      leaderboard: null,
    };
    setupFetchMock(configWithoutLeaderboard);

    renderView("/config/cfg-123");

    await waitFor(() => {
      expect(
        screen.getAllByText("Not ranked: this configuration was not fully measured.").length
      ).toBeGreaterThan(0);
    });
  });

  it("draws each scenario's five numbers from scenario_summary (chart B4)", async () => {
    const customConfig: ConfigDetail = {
      ...fixtureConfig,
      held_out_scenario_summary: [
        {
          scenario: "held-1",
          runs: 3,
          successes: 3,
          violations: 0,
          errors: 0,
          latency_s: { min: 0.484, q1: 0.536, median: 0.588, q3: 0.611, max: 0.634 },
          outliers: [],
          outliers_truncated: false,
        },
      ],
    };
    setupFetchMock(customConfig);
    renderView("/config/cfg-123?tab=failure");

    const raceRow = async (scenario: string) => {
      const matches = await screen.findAllByText(scenario);
      const row = matches.map((el) => el.closest("[data-scenario]")).find(Boolean);
      expect(row, `no box plot row for ${scenario}`).toBeTruthy();
      return row as HTMLElement;
    };

    const row = await raceRow("s1");
    expect(row.getAttribute("data-min")).toBe("1.1");
    expect(row.getAttribute("data-q1")).toBe("1.2");
    expect(row.getAttribute("data-median")).toBe("1.5");
    expect(row.getAttribute("data-q3")).toBe("1.9");
    expect(row.getAttribute("data-max")).toBe("2.4");

    // The held-out summary is shown beside the race one, labelled held-out.
    const latencySection = screen
      .getByRole("heading", { level: 2, name: "Scenario latency" })
      .closest("section") as HTMLElement;
    expect(within(latencySection).getByText("held-out")).toBeDefined();
    const held = await raceRow("held-1");
    expect(held.getAttribute("data-median")).toBe("0.588");
  });

  it("splits the scenario × seed grid by phase and says 'not run' for a missing cell (chart A8a)", async () => {
    const allRuns: RunsPage = {
      items: [
        // Deliberately out of the inputs' order and without billing-02 seed 1.
        run("billing-02", 0, { success: 0 }),
        run("held-01", 2),
        run("billing-01", 1),
        run("held-01", 0),
        run("billing-01", 0),
        run("held-01", 1),
      ],
      total: 6,
      offset: 0,
      limit: 1000,
    };
    const fetchMock = setupFetchMock(fixtureConfig, allRuns);
    renderView("/config/cfg-123?tab=failure");

    const race = await screen.findByRole("table", {
      name: /Scenario and seed outcomes, race scenarios/,
    });
    // Confirmation ran seed 2; the race protocol never did, so there is no such column.
    expect(within(race).getByRole("columnheader", { name: "Seed 0" })).toBeDefined();
    expect(within(race).getByRole("columnheader", { name: "Seed 1" })).toBeDefined();
    expect(within(race).queryByRole("columnheader", { name: "Seed 2" })).toBeNull();

    // Rows are the inputs' scenario order, not the record order.
    const rowHeaders = within(race)
      .getAllByRole("rowheader")
      .map((header) => header.textContent);
    expect(rowHeaders).toEqual(["billing-01", "billing-02"]);

    const passCell = within(race).getByText("billing-01").closest("tr")!.querySelectorAll("td")[0];
    expect(passCell?.getAttribute("data-kind")).toBe("success");

    // billing-02 has no seed-1 run in the complete list: it is "not run", not "unknown".
    const notRun = within(race).getByText("billing-02").closest("tr")!.querySelectorAll("td")[1];
    expect(notRun?.getAttribute("data-not-run")).toBe("true");
    expect(notRun?.textContent).toBe("not run");
    expect(notRun?.getAttribute("title")).toBe(
      "no run with this scenario and seed in the results file"
    );
    expect(within(race).queryByText("unknown")).toBeNull();

    // The confirmation runs form their own table with the seed they were run on.
    const heldOut = screen.getByRole("table", {
      name: /Scenario and seed outcomes, held-out scenarios/,
    });
    expect(within(heldOut).getByRole("columnheader", { name: "Seed 2" })).toBeDefined();
    expect(within(heldOut).getByText("held-01")).toBeDefined();

    // Each table's caption names its own phase and counts only its own records.
    expect(race.querySelector("caption")?.textContent).toBe(
      "Scenario and seed outcomes, race scenarios, from this configuration's run records"
    );
    expect(heldOut.querySelector("caption")?.textContent).toBe(
      "Scenario and seed outcomes, held-out scenarios, from this configuration's run records"
    );

    // Each table carries its phase's honesty label.
    const section = screen.getByRole("heading", { level: 2, name: "Scenario outcomes" })
      .closest("section") as HTMLElement;
    expect(within(section).getAllByText(/search estimate \(optimistic\)/i).length).toBe(1);
    expect(within(section).getByText("held-out")).toBeDefined();

    // Every page of the run list was asked for, not one slice of it.
    const calls = fetchMock.mock.calls.map((c) =>
      typeof c[0] === "string" ? c[0] : (c[0] as Request).url
    );
    expect(calls.some((u) => u.includes("/api/runs") && u.includes("limit=1000"))).toBe(true);
  });

  it("shows a phase the inputs list but no run exists for, labelled 'not run'", async () => {
    // Race ran; confirmation never did. The held-out scenarios are still listed.
    setupFetchMock(undefined, {
      items: [run("billing-01", 0), run("billing-02", 0)],
      total: 2,
      offset: 0,
      limit: 1000,
    });
    renderView("/config/cfg-123?tab=failure");

    const section = (
      await screen.findByRole("heading", { level: 2, name: "Scenario outcomes" })
    ).closest("section") as HTMLElement;

    // The phase is not dropped: its heading and its own "not run" state are shown.
    expect(
      within(section).getByRole("heading", { level: 3, name: "Held-out scenarios, by seed" })
    ).toBeDefined();
    expect(
      within(section).getByText("not run: no held-out run records in the results file.")
    ).toBeDefined();
    expect(screen.getByRole("table", { name: /race scenarios/ })).toBeDefined();
    expect(screen.queryByRole("table", { name: /held-out scenarios/ })).toBeNull();
  });

  it("states the box-plot rule verbatim (chart B4)", async () => {
    setupFetchMock();
    renderView("/config/cfg-123?tab=failure");

    expect(
      await screen.findByText(
        "Box: q1 to q3 with the median. Whiskers: min to max. Dots: values beyond 1.5 x IQR (Tukey)."
      )
    ).toBeDefined();
  });

  it("puts every detail table in a keyboard-focusable scroll region", async () => {
    setupFetchMock();
    renderView("/config/cfg-123");

    for (const tab of ["Overview", "Metrics & musts", "Failure profile", "Runs"]) {
      await openTab(tab);
      const tables = Array.from(document.querySelectorAll("table"));
      expect(tables.length, `${tab} has tables`).toBeGreaterThan(0);
      for (const table of tables) {
        const caption = table.querySelector("caption")?.textContent ?? table.textContent;
        const region = table.closest<HTMLElement>('[role="region"]');
        expect(region, `${tab}: "${caption}" sits in a scroll region`).not.toBeNull();
        expect(region?.getAttribute("tabindex"), `${tab}: "${caption}" is focusable`).toBe("0");
        expect(
          region?.parentElement?.closest('[role="region"]'),
          `${tab}: "${caption}" has exactly one scroll region`
        ).toBeNull();
      }
    }
  });

  it("a null cost in runs shows 'unknown' and the row never shows '$0.00'", async () => {
    setupFetchMock();
    renderView("/config/cfg-123?tab=runs");

    await waitFor(() => {
      expect(screen.getByText("billing-01")).toBeDefined();
    });

    // The first row has cost_usd: null
    const row = screen.getByText("billing-01").closest("tr");
    expect(row).not.toBeNull();
    expect(row?.textContent).toContain("unknown");
    expect(row?.textContent).not.toContain("$0.00");
  });

  it("a null run error prints 'no error', never 'none'", async () => {
    setupFetchMock();
    renderView("/config/cfg-123?tab=runs");

    await waitFor(() => {
      expect(screen.getByText("billing-01")).toBeDefined();
    });

    const row = screen.getByText("billing-01").closest("tr");
    expect(row?.textContent).toContain("no error");
    expect(row?.textContent).not.toContain("none");
  });

  it("runs paging requests the next offset from the server and the URL carries runs_offset", async () => {
    const fetchMock = setupFetchMock();
    const { router } = renderView("/config/cfg-123?tab=runs");

    await waitFor(() => {
      expect(screen.getByText("Rows 1 to 50 of 92")).toBeDefined();
    });

    const nextBtn = screen.getByRole("button", { name: "Next" });
    expect(nextBtn.hasAttribute("disabled")).toBe(false);

    fireEvent.click(nextBtn);

    await waitFor(() => {
      const calls = fetchMock.mock.calls.map((c) =>
        typeof c[0] === "string" ? c[0] : (c[0] as Request).url
      );
      const runsCall = calls.find((u) => u.includes("/api/runs") && u.includes("offset=50"));
      expect(runsCall).toBeDefined();
    });
    await waitFor(() => {
      expect(router.state.location.search).toContain("runs_offset=50");
    });
  });

  it("an empty runs page shows one empty state without a pager (A12)", async () => {
    setupFetchMock(fixtureConfig, { items: [], total: 0, offset: 0, limit: 50 });
    renderView("/config/cfg-123?tab=runs&scenario=no-such-scenario");

    const empty = await screen.findByText("No runs for scenario no-such-scenario");
    expect(empty).toBeDefined();
    expect(screen.queryByText("No rows")).toBeNull();
    expect(screen.queryByRole("button", { name: "Next" })).toBeNull();
  });

  it("the scorecard section appears only for the recommended or the incumbent id", async () => {
    // 1. cfg-123 is the recommendation: Scorecard should appear
    setupFetchMock(fixtureConfig);
    const { unmount } = renderView("/config/cfg-123");

    await waitFor(() => {
      expect(
        screen.getByRole("heading", { level: 2, name: "Confirmation scorecard" })
      ).toBeDefined();
    });

    unmount();

    // 2. cfg-other is neither recommendation nor incumbent: Scorecard should NOT appear
    const otherConfig: ConfigDetail = {
      ...fixtureConfig,
      config_id: "cfg-other",
    };
    setupFetchMock(otherConfig);
    renderView("/config/cfg-other");

    await waitFor(() => {
      expect(
        screen.getByRole("heading", { level: 1, name: "Failure Analysis" })
      ).toBeDefined();
    });

    expect(
      screen.queryByRole("heading", { level: 2, name: "Confirmation scorecard" })
    ).toBeNull();
  });

  it("a 404 shows the server message and link back to Leaderboard", async () => {
    setupFetchMock();

    renderView("/config/not-found");

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeDefined();
    });

    expect(screen.getByText("Configuration not-found not found on server.")).toBeDefined();
    const backLink = screen.getByRole("link", { name: "Back to Leaderboard" });
    expect(backLink.getAttribute("href")).toBe("/leaderboard");
  });

  it("data-ready only with data", async () => {
    let resolveConfig: (val: Response) => void;
    const pendingPromise = new Promise<Response>((resolve) => {
      resolveConfig = resolve;
    });

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url =
          typeof input === "string"
            ? input
            : input instanceof URL
              ? input.toString()
              : input.url;

        if (url.includes("/api/config/")) {
          return pendingPromise;
        }
        if (url.includes("/api/runs")) {
          return new Response(
            JSON.stringify({ ...fixtureRuns, total: fixtureRuns.items.length }),
            {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }
          );
        }
        return new Response(JSON.stringify(fixtureResults));
      })
    );

    const { container } = renderView("/config/cfg-123");

    // Initially loading: data-ready must NOT be present
    expect(screen.getByText("Loading")).toBeDefined();
    expect(container.querySelector("[data-ready]")).toBeNull();

    // Resolve the data
    resolveConfig!(
      new Response(JSON.stringify(fixtureConfig), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );

    await waitFor(() => {
      expect(container.querySelector("[data-ready]")).not.toBeNull();
    });

    // Exactly one element carries data-ready
    expect(container.querySelectorAll("[data-ready]").length).toBe(1);
  });
});
