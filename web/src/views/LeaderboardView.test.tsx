import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router";
import { routes } from "../app/router";
import type { ResultsResponse, StatusResponse } from "../api/queries";
import type { LeaderboardItem } from "../api/leaderboardQueries";
import { at, testDistribution } from "../test-utils";

vi.mock("../components/chart/EChart", () => ({
  EChart: (props: any) => (
    <div data-testid="mock-echart" aria-label={props.ariaLabel} />
  ),
}));

function makeMockResults(overrides?: Partial<ResultsResponse>): ResultsResponse {
  return {
    factors: {
      model: ["m1", "m2"],
      temperature: ["0.0", "0.7"],
    },
    metrics: [
      {
        name: "correctness",
        unit: "%",
        kind: "rate",
        direction: "higher",
        default_tie: 0.01,
        default_tie_relative: false,
      },
      {
        name: "cost_usd",
        unit: "USD",
        kind: "money",
        direction: "lower",
        default_tie: 0.001,
        default_tie_relative: false,
      },
      {
        name: "latency_mean_s",
        unit: "s",
        kind: "mean",
        direction: "lower",
        default_tie: 0.05,
        default_tie_relative: false,
      },
    ],
    demand: {
      volume_per_month: 10000,
      prefer: [{ metric: "correctness" }],
    },
    factor_effects: null,
    recommendation: {
      config_id: "cfg-rec",
      message: "Best recommendation",
      keep_incumbent: false,
      options: { model: "m1", temperature: "0.0" },
    },
    incumbent: {
      config_id: "cfg-inc",
      rank: 2,
      tie_group: 2,
      all_met: true,
      distribution: testDistribution(),
      options: { model: "m2", temperature: "0.7" },
      metrics: {},
      musts: [],
    },
    counts: {
      combinations: 4,
      configurations: 4,
      held_out_scenarios: 2,
      race_scenarios: 8,
      runs_race: 32,
      runs_confirm: 8,
      runs_cached: 0,
      runs_started: 40,
      removed_by_exclude: 0,
      removed_by_fact_must: 0,
      incompatible_smoke: 0,
    },
    outcome: "RECOMMEND",
    keep_incumbent: false,
    inputs: {
      created_utc: "2026-11-16T10:00:00Z",
      fault_matrix_version: "0.1.0",
      faultgate_version: "0.1.0",
      held_out: ["h1"],
      race: ["r1"],
      seed: 42,
      sha256: {},
      weights: {},
      demand: {},
    },
    confirmation: null,
    diagnostics: null,
    headline: null,
    headline_note: null,
    holdout_needs: [],
    provisional_reason: null,
    leading: null,
    runner_up: null,
    safety: null,
    racing_rounds: null,
    judge: null,
    selection_note: null,
    ...overrides,
  };
}

function makeMockItem(
  rank: number,
  config_id: string,
  overrides?: Partial<LeaderboardItem>
): LeaderboardItem {
  return {
    rank,
    config_id,
    tie_group: rank,
    all_met: true,
    options: { model: "m1", temperature: "0.0" },
    metrics: {
      correctness: {
        value: 0.95,
        interval: [0.92, 0.98],
        interval_kind: "estimate",
        scope: "scenario_set",
        scope_label: "scenarios",
      },
      cost_usd: {
        value: 12.5,
        interval: [10.0, 15.0],
        interval_kind: "estimate",
        scope: "scenario_set",
        scope_label: "scenarios",
      },
      latency_mean_s: {
        value: 1.25,
        interval: [1.1, 1.4],
        interval_kind: "estimate",
        scope: "scenario_set",
        scope_label: "scenarios",
      },
    },
    musts: [
      {
        must: "correctness",
        status: "met",
        note: "Policy passed",
        bad_limit: null,
        bounds: null,
        hi: null,
        lo: null,
        point: null,
        runs_needed: null,
        scope: null,
        scope_label: null,
        warnings: [],
      },
    ],
    ...overrides,
    distribution: overrides?.distribution ?? { latency_s: null, cost_usd: null },
  };
}

describe("LeaderboardView", () => {
  let queryClient: QueryClient;

  beforeEach(() => {
    queryClient = new QueryClient({
      defaultOptions: {
        queries: {
          retry: false,
          staleTime: 0,
        },
      },
    });

    Object.defineProperty(HTMLElement.prototype, "clientHeight", {
      configurable: true,
      value: 600,
    });
    Object.defineProperty(HTMLElement.prototype, "clientWidth", {
      configurable: true,
      value: 1000,
    });

    const status: StatusResponse = {
      fault_matrix_version: "0.1.0",
      schema_version: 3,
      sha256: "sha-test",
      modified_utc: "2026-11-16T10:00:00Z",
      provisional: false,
      provisional_reason: null,
      warnings: [],
      reload_warning: null,
      searcher: {
        name: "racing",
        version: null,
        seed: 0,
        reason: null,
        stop_reason: null,
        seconds_per_trial: null,
      },
    };
    queryClient.setQueryData(["status"], status);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  function setupFetchMock(
    pages: Array<{ items: LeaderboardItem[]; total: number; offset: number; limit: number }>,
    results: ResultsResponse = makeMockResults()
  ) {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((req: Request | string) => {
        const urlStr = typeof req === "string" ? req : req.url;
        const url = new URL(urlStr, "http://localhost");

        if (url.pathname === "/api/results") {
          return Promise.resolve(
            new Response(JSON.stringify(results), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            })
          );
        }

        if (url.pathname === "/api/leaderboard") {
          const offset = Number(url.searchParams.get("offset") ?? "0");
          const page = pages.find((p) => p.offset === offset) ?? pages[0];
          return Promise.resolve(
            new Response(JSON.stringify(page), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            })
          );
        }

        return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
      })
    );
  }

  function renderView(initialEntry = "/leaderboard") {
    const router = createMemoryRouter(routes, {
      initialEntries: [initialEntry],
    });

    const view = render(
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    );

    return { ...view, router };
  }

  it("all pages fetched and concatenated in order (mock 2 pages)", async () => {
    const itemsPage1 = [makeMockItem(1, "cfg-1"), makeMockItem(2, "cfg-2")];
    const itemsPage2 = [makeMockItem(3, "cfg-3")];

    setupFetchMock([
      { items: itemsPage1, total: 3, offset: 0, limit: 1000 },
      { items: itemsPage2, total: 3, offset: 1000, limit: 1000 },
    ]);

    renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("3 configurations")).toBeDefined();
    });

    // The table has no config-id column: verify concatenation by the API ranks in order.
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows.map((r) => r.querySelector('[data-column="rank"]')?.textContent?.trim())).toEqual([
      "01",
      "02",
      "03",
    ]);
  });

  it("rendered row order equals the API order and the rank cells equal the API's rank (rule h)", async () => {
    // API returns items out of normal rank order: rank 5, rank 1, rank 3
    const unorderedItems = [
      makeMockItem(5, "cfg-5"),
      makeMockItem(1, "cfg-1"),
      makeMockItem(3, "cfg-3"),
    ];

    setupFetchMock([
      { items: unorderedItems, total: 3, offset: 0, limit: 1000 },
    ]);

    renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("3 configurations")).toBeDefined();
    });

    const rows = screen.getAllByRole("row").slice(1); // skip header row
    expect(rows).toHaveLength(3);

    // Order must strictly follow API order and the rank cell equals the API's rank.
    const rankCells = rows.map((r) => r.querySelector('[data-column="rank"]')?.textContent?.trim());
    expect(rankCells).toEqual(["05", "01", "03"]);
  });

  it("clicking a metric header changes the URL search params and triggers a refetch with sort and order, and does NOT reorder the existing rows locally", async () => {
    const items = [makeMockItem(1, "cfg-1"), makeMockItem(2, "cfg-2")];
    setupFetchMock([
      { items, total: 2, offset: 0, limit: 1000 },
    ]);

    const { router } = renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("2 configurations")).toBeDefined();
    });

    // cost_usd is kind: "money", direction: "lower" -> defaultDir is "asc"
    const costHeader = screen.getByRole("columnheader", { name: /cost_usd/i });
    fireEvent.click(within(costHeader).getByRole("button"));

    await waitFor(() => {
      expect(router.state.location.search).toContain("sort=cost_usd");
      expect(router.state.location.search).toContain("order=asc");
    });

    // Verify sort note is visible: display label, the API's sort param and direction.
    expect(
      await screen.findByText(/Sorted by cost_usd/)
    ).not.toBeNull();

    // Rows must remain in existing order locally (rank cells in API order)
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows.map((r) => r.querySelector('[data-column="rank"]')?.textContent?.trim())).toEqual([
      "01",
      "02",
    ]);

    // Second click: switches to other direction "desc"
    fireEvent.click(
      within(screen.getByRole("columnheader", { name: /cost_usd/i })).getByRole("button")
    );
    await waitFor(() => {
      expect(router.state.location.search).toContain("sort=cost_usd");
      expect(router.state.location.search).toContain("order=desc");
    });

    // Third click: cycles to no sort (clears sort params)
    fireEvent.click(
      within(screen.getByRole("columnheader", { name: /cost_usd/i })).getByRole("button")
    );
    await waitFor(() => {
      expect(router.state.location.search).not.toContain("sort=cost_usd");
    });
  });

  it("A3a: shows one Musts summary column (non-sortable) and exposes per-must detail in the inspect dialog", async () => {
    const items = [
      makeMockItem(1, "cfg-1", {
        musts: [
          {
            must: "correctness",
            status: "met",
            note: null,
            bad_limit: null,
            bounds: null,
            hi: null,
            lo: null,
            point: null,
            runs_needed: null,
            scope: null,
            scope_label: null,
            warnings: [],
          },
        ],
      }),
    ];
    setupFetchMock([{ items, total: 1, offset: 0, limit: 1000 }]);

    renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("1 configurations")).toBeDefined();
    });

    const headers = screen.getAllByRole("columnheader").map((h) => h.textContent?.trim());
    expect(headers).toContain("Musts");
    expect(headers.filter((h) => h === "Correctness")).toHaveLength(1);

    const mustHeader = screen
      .getAllByRole("columnheader")
      .find((h) => h.textContent?.trim() === "Musts");
    expect(mustHeader).toBeDefined();
    expect(within(mustHeader!).queryByRole("button")).toBeNull();

    // Opening the "..." inspect dialog exposes per-must status and full intervals
    fireEvent.click(screen.getByRole("button", { name: "Inspect rank 1 details" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Must statuses")).toBeDefined();
    expect(within(dialog).getAllByText("Correctness").length).toBeGreaterThanOrEqual(1);
    expect(within(dialog).getByText("met")).toBeDefined();
    expect(within(dialog).getByText("95.0% [92.0%, 98.0%]")).toBeDefined();
  });

  it("A3b: does not measure rows without a data-index (no react-virtual warning)", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const items = [makeMockItem(1, "cfg-1")];
    setupFetchMock([{ items, total: 1, offset: 0, limit: 1000 }]);

    renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("1 configurations")).toBeDefined();
    });

    const warned = warn.mock.calls.map((call) => call.join(" ")).join("\n");
    expect(warned).not.toContain("Missing attribute");
  });

  it("A3c: shows the search estimate once above the table", async () => {
    const items = [makeMockItem(1, "cfg-1")];
    setupFetchMock([{ items, total: 1, offset: 0, limit: 1000 }]);

    renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("1 configurations")).toBeDefined();
    });

    const labels = screen.getAllByText("search estimate (optimistic)");
    expect(labels).toHaveLength(1);
    const table = screen.getByRole("table");
    expect(
      at(labels, 0).compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
  });

  it("rank, configuration and must headers are not buttons", async () => {
    const items = [
      makeMockItem(1, "cfg-1", {
        musts: [
          {
            must: "no_crash",
            status: "met",
            note: null,
            bad_limit: null,
            bounds: null,
            hi: null,
            lo: null,
            point: null,
            runs_needed: null,
            scope: null,
            scope_label: null,
            warnings: [],
          },
        ],
      }),
    ];
    setupFetchMock([
      { items, total: 1, offset: 0, limit: 1000 },
    ]);

    renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("1 configurations")).toBeDefined();
    });

    const colHeaders = screen.getAllByRole("columnheader");

    const rankHeader = colHeaders.find((h) => h.textContent?.includes("Rank"));
    expect(rankHeader).toBeDefined();
    expect(within(rankHeader!).queryByRole("button")).toBeNull();

    // Factors are folded into one Configuration column (the options live in the
    // cell's second line), so there is no per-factor sortable header.
    const configHeader = colHeaders.find((h) =>
      h.textContent?.includes("Configuration")
    );
    expect(configHeader).toBeDefined();
    expect(within(configHeader!).queryByRole("button")).toBeNull();

    const mustHeader = colHeaders.find((h) => h.textContent?.includes("Musts"));
    expect(mustHeader).toBeDefined();
    expect(within(mustHeader!).queryByRole("button")).toBeNull();
  });

  it("shows the API's tie-group value per row and separates differing groups (A4)", async () => {
    // Row 1 and 2 share tie_group: 1; Row 3 has tie_group: 2.
    const items = [
      makeMockItem(1, "cfg-1", { tie_group: 1 }),
      makeMockItem(2, "cfg-2", { tie_group: 1 }),
      makeMockItem(3, "cfg-3", { tie_group: 2 }),
    ];
    setupFetchMock([
      { items, total: 3, offset: 0, limit: 1000 },
    ]);

    renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("3 configurations")).toBeDefined();
    });

    const rows = screen.getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);

    // Every row carries the API's group value as its own chip; the static
    // word "tied" is never printed.
    expect(within(at(rows, 0)).getByText("tie 1")).toBeDefined();
    expect(within(at(rows, 1)).getByText("tie 1")).toBeDefined();
    expect(within(at(rows, 2)).getByText("tie 2")).toBeDefined();
    expect(within(at(rows, 2)).queryByText("tied")).toBeNull();

    // A thin rule marks where the group value changes, not between 1 and 1.
    expect(at(rows, 0).className).not.toContain("border-t-2");
    expect(at(rows, 1).className).not.toContain("border-t-2");
    expect(at(rows, 2).className).toContain("border-t-2");
  });

  it("renders one combined badge when a configuration is both recommended and incumbent (BUGS A7)", async () => {
    const items = [
      makeMockItem(1, "cfg-both"),
      makeMockItem(2, "cfg-other"),
    ];
    setupFetchMock([{ items, total: 2, offset: 0, limit: 1000 }], makeMockResults({
      recommendation: {
        config_id: "cfg-both",
        options: { model: "m1", temperature: "0.0" },
        message: "SHIP",
        keep_incumbent: false,
      },
      incumbent: {
        config_id: "cfg-both",
        options: { model: "m1", temperature: "0.0" },
        rank: 1,
        tie_group: 1,
        all_met: true,
        distribution: testDistribution(),
        metrics: {},
        musts: [],
      },
    }));

    renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("2 configurations")).toBeDefined();
    });

    const firstRow = at(screen.getAllByRole("row").slice(1), 0);
    expect(within(firstRow).getAllByText("recommended · incumbent")).toHaveLength(1);
    expect(within(firstRow).queryByText("recommended")).toBeNull();
    expect(within(firstRow).queryByText("incumbent")).toBeNull();
  });

  it("recommended and incumbent badges by config_id", async () => {
    // cfg-rec is recommendation.config_id, cfg-inc is incumbent.config_id
    const items = [
      makeMockItem(1, "cfg-rec"),
      makeMockItem(2, "cfg-inc"),
      makeMockItem(3, "cfg-other"),
    ];
    setupFetchMock([
      { items, total: 3, offset: 0, limit: 1000 },
    ]);

    renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("3 configurations")).toBeDefined();
    });

    const rows = screen.getAllByRole("row").slice(1);

    expect(within(at(rows, 0)).getByText("recommended")).toBeDefined();
    expect(within(at(rows, 0)).queryByText("incumbent")).toBeNull();

    expect(within(at(rows, 1)).getByText("incumbent")).toBeDefined();
    expect(within(at(rows, 1)).queryByText("recommended")).toBeNull();

    expect(within(at(rows, 2)).queryByText("recommended")).toBeNull();
    expect(within(at(rows, 2)).queryByText("incumbent")).toBeNull();
  });

  it("a null metric value shows 'unknown' and never '$0'", async () => {
    const itemWithNullMetric = makeMockItem(1, "cfg-null", {
      metrics: {
        cost_usd: {
          value: null,
          interval: null,
          interval_kind: null,
          scope: null,
          scope_label: null,
        },
      },
    });

    setupFetchMock([
      { items: [itemWithNullMetric], total: 1, offset: 0, limit: 1000 },
    ]);

    renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("1 configurations")).toBeDefined();
    });

    const rows = screen.getAllByRole("row").slice(1);
    const rowContent = at(rows, 0).textContent ?? "";

    expect(rowContent).toContain("unknown");
    expect(rowContent).not.toContain("$0");
    expect(rowContent).not.toContain("$0.00");
  });

  it("must cells contain text", async () => {
    const items = [
      makeMockItem(1, "cfg-1", {
        musts: [
          {
            must: "correctness",
            status: "met",
            note: "Met target",
            bad_limit: null,
            bounds: null,
            hi: null,
            lo: null,
            point: null,
            runs_needed: null,
            scope: null,
            scope_label: null,
            warnings: [],
          },
        ],
      }),
      makeMockItem(2, "cfg-2", {
        musts: [
          {
            must: "correctness",
            status: "failed",
            note: "Failed target",
            bad_limit: null,
            bounds: null,
            hi: null,
            lo: null,
            point: null,
            runs_needed: null,
            scope: null,
            scope_label: null,
            warnings: [],
          },
        ],
      }),
    ];

    setupFetchMock([
      { items, total: 2, offset: 0, limit: 1000 },
    ]);

    renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("2 configurations")).toBeDefined();
    });

    const rows = screen.getAllByRole("row").slice(1);
    expect(within(at(rows, 0)).getByText("met")).toBeDefined();
    expect(within(at(rows, 1)).getByText("failed")).toBeDefined();
  });

  it("hiding a column updates ?hide= and removes it", async () => {
    const items = [makeMockItem(1, "cfg-1")];
    setupFetchMock([
      { items, total: 1, offset: 0, limit: 1000 },
    ]);

    const { router } = renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("1 configurations")).toBeDefined();
    });

    // Verify the 'cost_usd' metric column is initially visible
    expect(
      screen
        .getAllByRole("columnheader")
        .some((h) => h.textContent?.includes("cost_usd"))
    ).toBe(true);

    // Open Columns menu
    const colMenuBtn = screen.getByRole("button", {
      name: /Toggle column visibility/i,
    });
    fireEvent.pointerDown(colMenuBtn, { button: 0 });
    fireEvent.click(colMenuBtn);

    // Click checkbox item for "Cost"
    const costItem = await screen.findByRole("menuitemcheckbox", {
      name: /cost_usd/i,
    });
    fireEvent.click(costItem);

    // URL should contain ?hide=cost_usd
    await waitFor(() => {
      expect(router.state.location.search).toContain("hide=cost_usd");
    });

    // The cost column is removed from the table header, and its config id stays
    // available as the pinned configuration column.
    const visibleHeaders = screen
      .getAllByRole("columnheader")
      .map((h) => h.textContent?.trim());
    expect(visibleHeaders.some((h) => h?.includes("cost_usd"))).toBe(false);
    expect(visibleHeaders.some((h) => h?.includes("Configuration"))).toBe(true);
  });

  it("ArrowDown then Enter navigates to /config/<id>", async () => {
    const items = [
      makeMockItem(1, "cfg-first"),
      makeMockItem(2, "cfg-target"),
    ];
    setupFetchMock([
      { items, total: 2, offset: 0, limit: 1000 },
    ]);

    const { router } = renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("2 configurations")).toBeDefined();
    });

    const rows = screen.getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);

    // Row 0 has tabIndex=0 initially (roving tabindex)
    expect(at(rows, 0).getAttribute("tabindex")).toBe("0");
    expect(at(rows, 1).getAttribute("tabindex")).toBe("-1");

    // Press ArrowDown on focused row
    fireEvent.keyDown(at(rows, 0), { key: "ArrowDown" });

    // Focus moved to row 1
    await waitFor(() => {
      expect(at(rows, 1).getAttribute("tabindex")).toBe("0");
      expect(at(rows, 0).getAttribute("tabindex")).toBe("-1");
    });

    // Press Enter on row 1
    fireEvent.keyDown(at(rows, 1), { key: "Enter" });

    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/config/cfg-target");
    });
  });

  it("clicking a row navigates to /config/<id>", async () => {
    const items = [makeMockItem(1, "cfg-click-target")];
    setupFetchMock([
      { items, total: 1, offset: 0, limit: 1000 },
    ]);

    const { router } = renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("1 configurations")).toBeDefined();
    });

    const row = at(screen.getAllByRole("row"), 1);
    fireEvent.click(row);

    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/config/cfg-click-target");
    });
  });

  it("encodes config_id with /, # or ? in every navigate() path (row Enter, row click, forest plot, inspect dialog)", async () => {
    const idEnter = "cfg/enter#1?a=1";
    const idClick = "cfg/click#2?b=2";
    const idForest = "cfg/forest#3?c=3";
    const idInspect = "cfg/inspect#4?d=4";
    const items = [
      makeMockItem(1, idEnter),
      makeMockItem(2, idClick),
      makeMockItem(3, idForest),
      makeMockItem(4, idInspect),
    ];

    for (const [scenario, trigger] of [
      [
        idEnter,
        () => {
          const rows = screen.getAllByRole("row").slice(1);
          fireEvent.keyDown(at(rows, 0), { key: "Enter" });
        },
      ],
      [
        idClick,
        () => {
          const rows = screen.getAllByRole("row").slice(1);
          fireEvent.click(at(rows, 1));
        },
      ],
      [
        idForest,
        () => {
          const forest = document.querySelector('[data-chart="leaderboard-forest"]')!;
          const buttons = forest.querySelectorAll("button");
          fireEvent.click(at(Array.from(buttons), 2));
        },
      ],
      [
        idInspect,
        () => {
          fireEvent.click(screen.getByRole("button", { name: "Inspect rank 4 details" }));
          fireEvent.click(screen.getByRole("button", { name: "Open full configuration" }));
        },
      ],
    ] as const) {
      queryClient.clear();
      setupFetchMock([{ items, total: items.length, offset: 0, limit: 1000 }]);
      const { router, unmount } = renderView("/leaderboard");

      await waitFor(() => {
        expect(screen.getByText("4 configurations")).toBeDefined();
      });

      trigger();

      await waitFor(() => {
        expect(router.state.location.pathname).toBe(`/config/${encodeURIComponent(scenario)}`);
      });
      expect(router.state.location.search).toBe("");
      expect(router.state.location.hash).toBe("");
      unmount();
    }
  });

  it("data-ready only with data", async () => {
    // 1. Loading state: fetch never resolves
    vi.stubGlobal("fetch", vi.fn().mockReturnValue(new Promise(() => {})));

    const { container } = renderView("/leaderboard");

    expect(screen.getByText("Loading")).toBeDefined();
    expect(container.querySelector("[data-ready]")).toBeNull();

    // 2. Data resolves: data-ready is present on exactly one element
    const items = [makeMockItem(1, "cfg-1")];
    setupFetchMock([{ items, total: 1, offset: 0, limit: 1000 }]);

    queryClient.clear();
    renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("1 configurations")).toBeDefined();
    });

    const readyElements = document.querySelectorAll("[data-ready]");
    expect(readyElements).toHaveLength(1);
    expect(at(Array.from(readyElements), 0).tagName.toLowerCase()).toBe("section");
  });

  it("an option value containing <script>window.__xss=1</script> is rendered as text", async () => {
    const xssPayload = "<script>window.__xss=1</script>";
    const items = [
      makeMockItem(1, "cfg-xss", {
        options: {
          model: xssPayload,
          temperature: "0.0",
        },
      }),
    ];

    setupFetchMock([{ items, total: 1, offset: 0, limit: 1000 }]);

    const { container } = renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("1 configurations")).toBeDefined();
    });

    // Content is rendered as text (visible factor cell and the screen-reader stack)
    expect(screen.getAllByText(xssPayload).length).toBeGreaterThan(0);

    // XSS injection check: script element must NOT exist in the DOM
    expect(container.querySelector("script")).toBeNull();
    expect((window as any).__xss).toBeUndefined();
  });

  it("a metric cell shows the point estimate and the complete interval, never truncated", async () => {
    const items = [makeMockItem(1, "cfg-1")];
    setupFetchMock([{ items, total: 1, offset: 0, limit: 1000 }]);

    renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("1 configurations")).toBeDefined();
    });

    const valueCell = screen
      .getAllByRole("cell")
      .find(
        (cell) =>
          (cell.textContent ?? "").includes("95.0%") &&
          (cell.textContent ?? "").includes("[92.0%, 98.0%]")
      );
    expect(
      valueCell,
      "the correctness cell renders the point estimate and the whole interval"
    ).toBeDefined();

    expect(valueCell!.textContent).toContain("95.0%");
    expect(valueCell!.textContent).toContain("[92.0%, 98.0%]");
    expect(valueCell!.className).not.toMatch(
      /truncate|overflow-hidden|text-ellipsis/
    );
  });

  it("handles first preference metric fallback to factor_effects.metric and absence", async () => {
    // 1. Fallback to factor_effects.metric when demand.prefer is absent
    const resultsWithFactorEffects = makeMockResults({
      demand: { volume_per_month: 1000 },
      factor_effects: {
        left_out: [],
        left_out_note: null,
        factors: {},
        metric: "cost_usd",
        note: "indicative",
      },
    });

    const items = [makeMockItem(1, "cfg-1")];
    setupFetchMock([{ items, total: 1, offset: 0, limit: 1000 }], resultsWithFactorEffects);

    renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("1 configurations")).toBeDefined();
    });

    // cost_usd is rendered
    expect(screen.getAllByText("cost_usd").length).toBeGreaterThan(0);

    // 2. Both absent -> no first preference column, only remaining metrics
    queryClient.clear();
    const resultsWithoutFirstPref = makeMockResults({
      demand: { volume_per_month: 1000 },
      factor_effects: null,
      metrics: [
        {
          name: "latency_mean_s",
          unit: "s",
          kind: "mean",
          direction: "lower",
          default_tie: 0.05,
          default_tie_relative: false,
        },
      ],
    });

    setupFetchMock([{ items, total: 1, offset: 0, limit: 1000 }], resultsWithoutFirstPref);
    renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("1 configurations")).toBeDefined();
    });

    expect(screen.getAllByText("Mean latency").length).toBeGreaterThan(0);
  });

  it("toolbar shows the API total, the sort param and the display label", async () => {
    const items = [makeMockItem(1, "cfg-1")];
    setupFetchMock([{ items, total: 1, offset: 0, limit: 1000 }]);
    const { router } = renderView("/leaderboard?sort=correctness&order=desc");

    await waitFor(() => {
      expect(screen.getByText("1 configurations")).toBeDefined();
    });

    expect(screen.getByText(/Sorted by Correctness/)).toBeDefined();
    expect(screen.getByText(/sort=correctness, order=desc/)).toBeDefined();
    expect(router.state.location.search).toContain("sort=correctness");
  });

  it("correctness cell carries the ScoreBar meter and metric cells carry exact intervals for assistive tech", async () => {
    const items = [makeMockItem(1, "cfg-1"), makeMockItem(2, "cfg-2")];
    setupFetchMock([{ items, total: 2, offset: 0, limit: 1000 }]);

    const { container } = renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("2 configurations")).toBeDefined();
    });

    const correctnessCell = container.querySelector('[data-metric="correctness"]')!;
    expect(correctnessCell.querySelector('[role="meter"]')).not.toBeNull();
    expect(correctnessCell.textContent).toContain("95.0% [92.0%, 98.0%]");
  });

  it("a row with latency and cost percentiles shows them from the latency and cost cells, with no pctl chip", async () => {
    const items = [
      makeMockItem(1, "cfg-1", {
        distribution: {
          latency_s: { n: 56, min: 0.463, p50: 0.5125, p90: 0.562, p95: 0.57, p99: 0.59435, max: 0.596 },
          cost_usd: { n: 56, min: 0.001158, p50: 0.001244, p90: 0.001309, p95: 0.001346, p99: 0.00137, max: 0.001378 },
        },
      }),
    ];
    const results = makeMockResults({
      metrics: [
        {
          name: "correctness",
          unit: "%",
          kind: "rate",
          direction: "higher",
          default_tie: 0.01,
          default_tie_relative: false,
        },
        {
          name: "latency_mean_s",
          unit: "s",
          kind: "mean",
          direction: "lower",
          default_tie: 0.05,
          default_tie_relative: false,
        },
        {
          name: "cost_per_run_usd",
          unit: "USD",
          kind: "money",
          direction: "lower",
          default_tie: 0.001,
          default_tie_relative: false,
        },
      ],
    });
    const item = {
      ...items[0]!,
      metrics: {
        ...items[0]!.metrics,
        cost_per_run_usd: {
          value: 0.001246,
          interval: [0.00123, 0.001264],
          interval_kind: "estimate" as const,
          scope: null,
          scope_label: null,
        },
      },
    };
    setupFetchMock([{ items: [item], total: 1, offset: 0, limit: 1000 }], results);

    const { container } = renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("1 configurations")).toBeDefined();
    });

    // The old bordered [pctl] button on every rank cell is gone.
    expect(screen.queryByRole("button", { name: /pctl/i })).toBeNull();

    // The percentiles sit on the latency and the cost cells, as focusable
    // triggers (Radix opens the tooltip on focus; a real browser renders it).
    const latencyTrigger = container.querySelector(
      '[data-metric="latency_mean_s"] [tabindex="0"]'
    );
    const costTrigger = container.querySelector(
      '[data-metric="cost_per_run_usd"] [tabindex="0"]'
    );
    expect(latencyTrigger).not.toBeNull();
    expect(costTrigger).not.toBeNull();
    expect(latencyTrigger!.getAttribute("aria-label")).toContain(
      "search estimate percentiles"
    );
    // Keyboard reachable: the value itself is in the tab order and Radix opens
    // the tooltip on focus (the portal is a real-browser detail).
    expect(latencyTrigger!.getAttribute("tabindex")).toBe("0");
    expect(
      container.querySelectorAll('[data-metric] [tabindex="0"]')
    ).toHaveLength(3);
  });

  it("shows the forest plot under the setup table with the first 20 rows in API order", async () => {
    const items = Array.from({ length: 25 }, (_, index) =>
      makeMockItem(index + 1, `cfg-${index}`)
    );
    setupFetchMock([{ items, total: 25, offset: 0, limit: 1000 }]);

    const { container } = renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("25 configurations")).toBeDefined();
    });

    const forest = container.querySelector('[data-chart="leaderboard-forest"]');
    const table = screen.getByRole("table");
    expect(forest).not.toBeNull();
    // The setup table leads (prototype order); the forest plot supports it and
    // the table remains the accessible alternative.
    expect(
      forest!.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_PRECEDING
    ).toBeTruthy();
    expect(forest!.querySelectorAll("button")).toHaveLength(20);
    // CTO 48L: the parallel-coordinates chart is removed; the table is the
    // accessible alternative and the forest plot carries the comparison.
    expect(container.querySelector('[data-chart="leaderboard-parallel"]')).toBeNull();
    expect(screen.queryByText("Parallel profiles")).toBeNull();
  });

  it("one line per row: fixed 44 px rows with ScoreBar meter and exact interval in sr-only", async () => {
    const items = [makeMockItem(1, "cfg-1"), makeMockItem(2, "cfg-2")];
    setupFetchMock([{ items, total: 2, offset: 0, limit: 1000 }]);

    const { container } = renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("2 configurations")).toBeDefined();
    });

    // Prototype tbody td height: 44 px, and every row the same.
    const rows = screen.getAllByRole("row").slice(1);
    for (const row of rows) {
      expect((row as HTMLElement).style.height).toBe("44px");
    }

    const cell = container.querySelector('[data-metric="correctness"]')!;
    expect(cell.querySelector('[role="meter"]')).not.toBeNull();
    expect(cell.textContent).toContain("95.0%");
    expect(cell.textContent).toContain("[92.0%, 98.0%]");
  });

  it("marks rank 1 with a distinct shape and colour in the rank cell", async () => {
    const items = [makeMockItem(1, "cfg-1"), makeMockItem(2, "cfg-2")];
    setupFetchMock([{ items, total: 2, offset: 0, limit: 1000 }]);

    renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("2 configurations")).toBeDefined();
    });

    const rows = screen.getAllByRole("row").slice(1);
    expect(at(rows, 0).querySelector("[data-rank-1]")).not.toBeNull();
    expect(at(rows, 1).querySelector("[data-rank-1]")).toBeNull();
  });

  it("scrolls the table inside the shared ScrollRegion so the keyboard can pan it (N3)", async () => {
    setupFetchMock([{ items: [makeMockItem(1, "cfg-1")], total: 1, offset: 0, limit: 1000 }]);

    renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("1 configurations")).toBeDefined();
    });

    // The shared component is the table's one scroll box: focusable, named, and
    // wrapping the rows (its focus ring and right-edge fade cover them).
    const region = screen.getByRole("region", { name: "Leaderboard table" });
    expect(region.getAttribute("tabindex")).toBe("0");
    expect(
      region.querySelector('[role="rowgroup"][aria-label="Leaderboard rows"]')
    ).not.toBeNull();
    expect(
      screen.getAllByRole("region", { name: "Leaderboard table" })
    ).toHaveLength(1);
  });

  it("keeps the combined recommended/incumbent badge unclipped, with a short form for phones (F5, N4)", async () => {
    const results = makeMockResults();
    const combined = {
      ...results,
      recommendation: { ...results.recommendation!, config_id: "cfg-1" },
      incumbent: { ...results.incumbent!, config_id: "cfg-1" },
    } as ResultsResponse;
    setupFetchMock(
      [{ items: [makeMockItem(1, "cfg-1")], total: 1, offset: 0, limit: 1000 }],
      combined
    );

    const { container } = renderView("/leaderboard");

    await waitFor(() => {
      expect(screen.getByText("1 configurations")).toBeDefined();
    });

    const configCell = container.querySelector(
      '[role="cell"][data-column="configuration"]'
    ) as HTMLElement;
    const full = configCell.querySelector('[data-rank-combined="full"]');
    expect(full?.textContent).toBe("recommended · incumbent");
    const short = configCell.querySelector('[data-rank-combined="short"]');
    expect(short?.textContent).toBe("rec · inc");
    expect(short?.getAttribute("title")).toBe("recommended · incumbent");
  });

  it("pins select, rank, and configuration without factor offsets, and supports checkbox comparison + short net/month", async () => {
    const items = [
      makeMockItem(1, "cfg-1", {
        metrics: {
          ...makeMockItem(1, "cfg-1").metrics,
          net_value_per_month: {
            value: 71963.14,
            interval: [71960.0, 71966.24],
            interval_kind: "estimate",
            scope: null,
            scope_label: null,
          },
        },
      }),
      makeMockItem(2, "cfg-2", {
        options: { model: "m2", temperature: "0.7" },
      }),
    ];
    const results = makeMockResults({
      demand: { volume_per_month: 10000, prefer: [{ metric: "net_value_per_month" }] },
      metrics: [
        { name: "correctness", unit: "%", kind: "rate", direction: "higher", default_tie: 0.01, default_tie_relative: false },
        { name: "latency_p95_s", unit: "s", kind: "mean", direction: "lower", default_tie: 0.05, default_tie_relative: false },
        { name: "net_value_per_month", unit: "USD/month", kind: "money", direction: "higher", default_tie: 10, default_tie_relative: false },
      ],
    });
    setupFetchMock([{ items, total: 2, offset: 0, limit: 1000 }], results);

    const { container } = renderView("/leaderboard?hide=harness");

    await waitFor(() => {
      expect(screen.getByText("2 configurations")).toBeDefined();
    });

    const selectCell = container.querySelector('[data-column="select"]') as HTMLElement;
    const rankCell = container.querySelector('[data-column="rank"]') as HTMLElement;
    const configCell = container.querySelector(
      '[role="cell"][data-column="configuration"]'
    ) as HTMLElement;
    expect(selectCell.className).toContain("sticky");
    expect(selectCell.className).toContain("left-0");
    expect(rankCell.className).toContain("sticky");
    expect(rankCell.className).toContain("left-[var(--lb-select-width)]");
    expect(configCell.className).toContain("sticky");
    expect(configCell.className).toContain("left-[calc(var(--lb-select-width)+var(--lb-rank-width))]");
    expect(container.querySelector('[data-column="harness"]')).toBeNull();
    expect(container.querySelector('[data-column="model"]')).toBeNull();
    const configText = configCell.textContent ?? "";
    expect(configText).toContain("m1");
    expect(configText).toContain("0.0");

    // Net / month shows the value on line 1 and the interval (unit in the
    // header) on line 2; the full "/month" string stays in sr-only.
    const netCell = container.querySelector('[data-metric="net_value_per_month"]')!;
    expect(netCell.textContent).toContain("$71,963.14");
    expect(netCell.textContent).toContain("[$71,960.00, $71,966.24]");
    expect(netCell.textContent).toContain("$71,963.14/month [$71,960.00/month, $71,966.24/month]");

    // Footer includes the prototype wording
    expect(
      screen.getByText(/2 of 2 ranked setups · Search order from the evaluation · search estimate \(optimistic\)/)
    ).toBeDefined();

    // Selecting 2 setups enables Compare 2 button and opens Compare dialog
    fireEvent.click(screen.getByLabelText("Select rank 1 for comparison"));
    fireEvent.click(screen.getByLabelText("Select rank 2 for comparison"));
    const compareBtn = screen.getByRole("button", { name: "Compare 2" });
    fireEvent.click(compareBtn);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Compare selected setups")).toBeDefined();
  });
});
