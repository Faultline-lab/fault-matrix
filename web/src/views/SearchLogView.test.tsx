import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router";
import { routes } from "../app/router";
import type { SearchLogPage, SearchLogStatus } from "../api/searchLogQueries";
import type { ScenarioMatrixPage } from "../api/scenarioMatrixQueries";
import type { ResultsResponse } from "../api/queries";
import { testDistribution } from "../test-utils";

const capturedECharts: Record<string, any> = {};
vi.mock("../components/chart/EChart", () => ({
  EChart: (props: any) => {
    capturedECharts[props.ariaLabel] = props.option;
    return <div data-testid="mock-echart" aria-label={props.ariaLabel} />;
  },
}));

describe("SearchLogView", () => {
  let queryClient: QueryClient;

  const fixtureResults: ResultsResponse = {
    outcome: "RECOMMEND",
    factors: {
      harness: ["own", "crew"],
      model: ["m-local-b", "m-eu"],
    },
    metrics: [],
    recommendation: {
      config_id: "cfg-001",
      options: { harness: "own", model: "m-local-b" },
      keep_incumbent: false,
      message: "Recommended",
    },
    keep_incumbent: false,
    incumbent: null,
    confirmation: null,
    counts: {
      combinations: 4,
      configurations: 4,
      held_out_scenarios: 2,
      incompatible_smoke: 1,
      race_scenarios: 10,
      removed_by_exclude: 0,
      removed_by_fact_must: 0,
      runs_cached: 0,
      runs_confirm: 4,
      runs_race: 20,
      runs_started: 24,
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
      held_out: [],
      race: [],
      seed: 0,
      sha256: {},
      weights: {},
    },
    provisional_reason: null,
    racing_rounds: [
      { round: 1, scenarios_so_far: 5, alive_before: 3, eliminated: {}, alive_after: 3 },
    ],
    judge: null,
    leading: null,
    runner_up: null,
    safety: null,
    selection_note: null,
  };

  const fixtureSearchLogPage: SearchLogPage = {
    items: [
      {
        config_id: "cfg-001",
        options: {
          harness: "own",
          model: "m-local-b",
        },
        status: "survived",
        reason: "passed all race rounds",
        round: 2,
        trials: 15,
      },
      {
        config_id: "cfg-002",
        options: {
          harness: "crew",
          model: "m-eu",
        },
        status: "stopped",
        reason: "<img src=x onerror=window.__xss=1>",
        round: 1,
        trials: null,
      },
    ],
    total: 350,
    offset: 0,
    limit: 100,
  };

  /** Two survived entries, as on the toy3 run: no round, no trials, no extra reason. */
  const survivedOnlyPage: SearchLogPage = {
    items: [
      {
        config_id: "cfg-001",
        options: { harness: "own", model: "m-local-b" },
        status: "survived",
        reason: "survived",
        round: null,
        trials: null,
      },
      {
        config_id: "cfg-002",
        options: { harness: "crew", model: "m-eu" },
        status: "survived",
        reason: "survived",
        round: null,
        trials: null,
      },
    ],
    total: 2,
    offset: 0,
    limit: 100,
  };

  const fixtureMatrix: ScenarioMatrixPage = {
    scenarios: ["billing-11"],
    items: [
      {
        config_id: "cfg-001",
        options: { harness: "own", model: "m-local-b" },
        cells: {
          "billing-11": { runs: 2, successes: 2, violations: 0, errors: 0, success_rate: 1 },
        },
      },
    ],
    total: 1,
    offset: 0,
    limit: 25,
  };

  const DEFAULT_TOTALS: Record<string, number> = {
    survived: 42,
    stopped: 18,
    incompatible: 5,
    "failed must": 12,
    "lost to leader": 9,
    "budget-cut": 7,
    not_run: 20,
    finalist: 3,
    "fact must": 11,
    excluded: 4,
    proposed: 25,
    "never proposed": 8,
  };

  beforeEach(() => {
    for (const key of Object.keys(capturedECharts)) delete capturedECharts[key];
    queryClient = new QueryClient({
      defaultOptions: {
        queries: { retry: false, gcTime: 0 },
      },
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  interface MockOptions {
    logPage?: SearchLogPage | null;
    totals?: Record<string, number>;
    matrix?: ScenarioMatrixPage;
    /** One status whose count query fails: its option must stay, with no count. */
    failCountFor?: SearchLogStatus;
  }

  function setupFetchMock(options: MockOptions = {}) {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof URL
            ? input.toString()
            : input.url;

      if (url.includes("/api/results")) {
        return new Response(JSON.stringify(fixtureResults), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      if (url.includes("/api/scenario-matrix")) {
        return new Response(JSON.stringify(options.matrix ?? fixtureMatrix), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      if (url.includes("/api/search-log")) {
        const urlObj = new URL(url, "http://localhost");
        const status = urlObj.searchParams.get("status");
        const limit = urlObj.searchParams.get("limit");

        // Per-status count query (limit=1)
        if (limit === "1" && status) {
          if (options.failCountFor === status) {
            return new Response(
              JSON.stringify({ error: { code: "boom", message: "count unavailable" } }),
              { status: 500, headers: { "Content-Type": "application/json" } }
            );
          }
          const totals = options.totals ?? DEFAULT_TOTALS;
          const total = totals[status] ?? 0;
          return new Response(
            JSON.stringify({
              items: [],
              total,
              offset: 0,
              limit: 1,
            }),
            {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }
          );
        }

        // Normal search log query
        const offset = parseInt(urlObj.searchParams.get("offset") || "0", 10);
        const data =
          options.logPage !== undefined && options.logPage !== null
            ? { ...options.logPage, offset }
            : { ...fixtureSearchLogPage, offset };
        return new Response(JSON.stringify(data), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      return new Response("Not found", { status: 404 });
    });

    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }

  function renderView(initialEntry = "/search-log") {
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

  it("changing the status select requests ?status= and updates the URL", async () => {
    const fetchMock = setupFetchMock();
    const { router } = renderView("/search-log");

    await waitFor(() => {
      expect(screen.getByRole("heading", { level: 1, name: "Experiments" })).toBeDefined();
    });
    // The nav item and the page title say "Experiments"; the description keeps
    // the search log's own name (CTO V-m9).
    expect(screen.getByText(/^Search log: /)).toBeDefined();

    const select = (await screen.findByLabelText("Status")) as HTMLSelectElement;
    expect(select.value).toBe("");

    fireEvent.change(select, { target: { value: "survived" } });

    await waitFor(() => {
      const calls = fetchMock.mock.calls.map((c) =>
        typeof c[0] === "string" ? c[0] : (c[0] as Request).url
      );
      const statusCall = calls.find(
        (u) => u.includes("/api/search-log") && u.includes("status=survived") && u.includes("limit=100")
      );
      expect(statusCall).toBeDefined();
    });
    await waitFor(() => {
      expect(router.state.location.search).toContain("status=survived");
    });
  });

  it("counts come from the per-status total with no client counting", async () => {
    // The page has only 2 rows in fixtureSearchLogPage, but mocked total for survived is 42 and stopped is 18
    setupFetchMock();
    renderView("/search-log");

    await waitFor(() => {
      expect(screen.getByRole("heading", { level: 1, name: "Experiments" })).toBeDefined();
    });

    // The option for "survived" should display "survived (42)"
    await waitFor(() => {
      const option = screen.getByRole("option", { name: "survived (42)" });
      expect(option).toBeDefined();
    });

    const stoppedOption = screen.getByRole("option", { name: "stopped (18)" });
    expect(stoppedOption).toBeDefined();

    // Above the table: "<total> entries" from page total (350 entries)
    expect(screen.getByText("350 entries")).toBeDefined();
  });

  it("labels the search-log KPI tile 'Logged configurations' for data.total rather than 'Logged trials'", async () => {
    setupFetchMock();
    renderView("/search-log");

    const label = await screen.findByText("Logged configurations");
    const tile = label.closest("div") as HTMLElement;
    expect(within(tile).getByText("350")).toBeDefined();
    expect(screen.queryByText("Logged trials")).toBeNull();
  });

  it("D2: the filter lists only statuses with entries, and a zero total is one clearable empty state", async () => {    setupFetchMock({
      totals: { survived: 42, incompatible: 5 },
      logPage: { items: [], total: 0, offset: 0, limit: 100 },
    });
    renderView("/search-log?status=stopped");

    const select = (await screen.findByLabelText("Status")) as HTMLSelectElement;
    await waitFor(() => {
      const options = Array.from(select.options).map((option) => option.textContent);
      expect(options).toEqual([
        "All statuses",
        "survived (42)",
        // the selected status keeps its option even at zero, so the filter can be cleared
        "stopped (0)",
        "incompatible (5)",
      ]);
    });

    // ... but the selected status is (the select's value still matches it).
    expect(select.value).toBe("stopped");

    // One message with a clear-filter action; no second empty line from a pager.
    expect(screen.getByText("No entries with status stopped")).toBeDefined();
    expect(screen.queryByText("No rows")).toBeNull();
    expect(screen.queryByText("No search log entries found.")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Clear filter" }));
    await waitFor(() => {
      expect((screen.getByLabelText("Status") as HTMLSelectElement).value).toBe("");
    });
  });

  it("A3: a status whose count is unavailable keeps its option, without a count", async () => {
    setupFetchMock({ failCountFor: "incompatible" });
    renderView("/search-log");

    const select = (await screen.findByLabelText("Status")) as HTMLSelectElement;
    await waitFor(() => {
      const options = Array.from(select.options).map((option) => option.textContent);
      expect(options).toContain("survived (42)");
      // An unavailable count is not a zero count: the status stays, with its name alone.
      expect(options).toContain("incompatible");
      expect(options).not.toContain("incompatible (0)");
    });
  });

  it("labels the funnel's raced stage and the racing rounds as race numbers (rule b)", async () => {
    setupFetchMock();
    renderView("/search-log");

    const funnel = (
      await screen.findByRole("heading", { level: 2, name: "Search funnel" })
    ).closest("section") as HTMLElement;
    expect(within(funnel).getByText(/search estimate \(optimistic\)/i)).toBeDefined();

    const racing = screen
      .getByRole("heading", { level: 2, name: "Racing rounds" })
      .closest("section") as HTMLElement;
    expect(within(racing).getByText(/search estimate \(optimistic\)/i)).toBeDefined();
  });

  it("explains a null Round or Trials column in text, not only in a hover title", async () => {
    setupFetchMock();
    renderView("/search-log");

    await screen.findByRole("table", { name: "Search log" });
    expect(
      screen.getByText(
        /The API returns null for an entry that was not dropped in a racing round\./
      )
    ).toBeDefined();
    expect(
      screen.getByText(/The API returns null where the searcher logs no trial count\./)
    ).toBeDefined();
  });

  it("D3: Round and Trials columns are hidden when every entry leaves them null", async () => {
    setupFetchMock({ logPage: survivedOnlyPage });
    renderView("/search-log");

    const table = await screen.findByRole("table", { name: "Search log" });
    expect(within(table).getByText("cfg-001")).toBeDefined();

    expect(within(table).queryByRole("columnheader", { name: "Round" })).toBeNull();
    expect(within(table).queryByRole("columnheader", { name: "Trials" })).toBeNull();
    // The reason repeats the status, so the column adds nothing.
    expect(within(table).queryByRole("columnheader", { name: "Reason" })).toBeNull();
    expect(
      screen.getByText(
        "Round and trials are unknown for every entry on this page, so their columns are hidden."
      )
    ).toBeDefined();
  });

  it("a reason containing <img src=x onerror=window.__xss=1> is rendered as text", async () => {
    setupFetchMock();
    renderView("/search-log");

    await waitFor(() => {
      expect(screen.getByText("cfg-002")).toBeDefined();
    });

    // The XSS string should be visible text, not an actual image element
    const reasonCell = screen.getByText("<img src=x onerror=window.__xss=1>");
    expect(reasonCell).toBeDefined();
    expect(reasonCell.tagName).not.toBe("IMG");

    // Window must not be compromised
    expect((window as unknown as { __xss?: unknown }).__xss).toBeUndefined();
  });

  it("draws the funnel from results.counts and the racing rounds table from racing_rounds", async () => {
    setupFetchMock();
    renderView("/search-log");

    await waitFor(() => {
      expect(capturedECharts["Search funnel: Configurations"]).toBeDefined();
    });
    const cfgChart = capturedECharts["Search funnel: Configurations"];
    const runsChart = capturedECharts["Search funnel: Confirmation runs"];
    const findStage = (chart: any, key: string) =>
      chart.series[0].data.find((d: any) => d.stage?.key === key);

    expect(findStage(cfgChart, "combinations")?.value).toBe(4);
    expect(findStage(cfgChart, "configurations")?.value).toBe(4);

    // The lone confirmation stage is its number, never a bar or a chart.
    expect(runsChart).toBeUndefined();
    const lone = document.querySelector<HTMLElement>('[data-stage="confirm"]');
    expect(lone?.getAttribute("data-value")).toBe("4");

    // The runs group has its own scale and says so.
    const caption = document.querySelector<HTMLElement>('[data-scale-caption="runs"]');
    expect(caption?.textContent).toContain("Counted in runs, not configurations");
    expect(caption?.textContent).toContain("separate scale");

    const racingRow = document.querySelector('[data-round="1"]');
    expect(racingRow?.getAttribute("data-alive-before")).toBe("3");
    expect(racingRow?.getAttribute("data-alive-after")).toBe("3");
  });

  it("renders the matrix cells straight from /api/scenario-matrix and switches phase from the URL", async () => {
    const fetchMock = setupFetchMock();
    renderView("/search-log");

    const cell = await waitFor(() => {
      const element = document.querySelector('[data-cell="0-0"]');
      expect(element).not.toBeNull();
      return element as HTMLElement;
    });
    expect(cell.getAttribute("data-rate")).toBe("1");
    expect(cell.getAttribute("data-runs")).toBe("2");
    expect(screen.getByText("100.0%")).toBeDefined();

    // Hovering or focusing a cell prints the API's counts.
    fireEvent.focus(cell);
    expect(
      screen.getByText("cfg-001 · billing-11: success rate 100.0% · runs 2, successes 2, violations 0, errors 0")
    ).toBeDefined();

    fireEvent.click(screen.getByRole("button", { name: "Held-out" }));
    await waitFor(() => {
      const calls = fetchMock.mock.calls.map((c) =>
        typeof c[0] === "string" ? c[0] : (c[0] as Request).url
      );
      expect(calls.some((u) => u.includes("/api/scenario-matrix") && u.includes("phase=held_out"))).toBe(true);
    });
  });

  it("data-ready only with data", async () => {
    let resolveLog: (val: Response) => void;
    const pendingPromise = new Promise<Response>((resolve) => {
      resolveLog = resolve;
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

        if (url.includes("/api/results")) {
          return new Response(JSON.stringify(fixtureResults));
        }

        if (url.includes("/api/scenario-matrix")) {
          return new Response(JSON.stringify(fixtureMatrix));
        }

        if (url.includes("/api/search-log")) {
          const urlObj = new URL(url, "http://localhost");
          if (urlObj.searchParams.get("limit") === "1") {
            return new Response(JSON.stringify({ items: [], total: 10, offset: 0, limit: 1 }));
          }
          return pendingPromise;
        }

        return new Response("Not found", { status: 404 });
      })
    );

    const { container } = renderView("/search-log");

    // Initially loading: data-ready must NOT be present
    expect(screen.getByText("Loading")).toBeDefined();
    expect(container.querySelector("[data-ready]")).toBeNull();

    // Resolve the data
    resolveLog!(
      new Response(JSON.stringify(fixtureSearchLogPage), {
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
