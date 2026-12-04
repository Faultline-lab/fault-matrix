import React from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { WhatIfView, WHAT_IF_LABEL, downloadDemandJson, WHAT_IF_COMMAND } from "./WhatIfView";
import type { ResultsResponse } from "../api/queries";
import type { LeaderboardPage, RankResponse } from "../api/whatIfQueries";
import { demandFromForm, formFromDemand } from "../lib/demandForm";
import { at, testDistribution } from "../test-utils";

// jsdom has no layout, pointer capture or scrollIntoView; Radix reads all three.
Element.prototype.hasPointerCapture ??= () => false;
Element.prototype.setPointerCapture ??= () => {};
Element.prototype.releasePointerCapture ??= () => {};
Element.prototype.scrollIntoView ??= () => {};

// The rank-movement chart paints on a canvas jsdom does not have; its option is
// covered by RankMovement.test.tsx.
vi.mock("../components/chart/EChart", () => ({
  EChart: (props: any) => (
    <div data-testid="mock-echart" aria-label={props.ariaLabel} />
  ),
}));

describe("WhatIfView", () => {
  let queryClient: QueryClient;

  const mockMetrics = [
    {
      name: "correctness",
      kind: "rate" as const,
      unit: "fraction",
      direction: "higher" as const,
      default_tie: 0.02,
      default_tie_relative: false,
    },
    {
      name: "violation_rate",
      kind: "rate" as const,
      unit: "fraction",
      direction: "lower" as const,
      default_tie: 0.02,
      default_tie_relative: false,
    },
    {
      name: "latency_mean_s",
      kind: "mean" as const,
      unit: "s",
      direction: "lower" as const,
      default_tie: 0.0,
      default_tie_relative: false,
    },
  ];

  const defaultResults: ResultsResponse = {
    counts: {
      combinations: 10,
      configurations: 10,
      held_out_scenarios: 5,
      race_scenarios: 5,
      incompatible_smoke: 0,
      removed_by_exclude: 0,
      removed_by_fact_must: 0,
      runs_cached: 0,
      runs_confirm: 0,
      runs_race: 0,
      runs_started: 0,
    },
    factors: {
      model: ["m1", "m2"],
    },
    metrics: mockMetrics,
    outcome: "RECOMMEND",
    provisional_reason: null,
    recommendation: {
      config_id: "cfg-1",
      keep_incumbent: false,
      message: "Recommend cfg-1",
      options: { model: "m1" },
    },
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
      demand: {},
      fault_matrix_version: "0.1.0",
      faultgate_version: "0.1.0",
      held_out: [],
      race: [],
      seed: 0,
      sha256: {},
      weights: {},
    },
    keep_incumbent: false,
    demand: {
      volume_per_month: 50000,
      must: [
        { fact: "residency", in: ["onprem", "eu"] },
        { metric: "correctness", min: 0.85, scope: "scenario_set" },
      ],
      prefer: [
        { metric: "correctness" },
        { metric: "latency_mean_s", tie: 0.1 },
      ],
      money: {
        value_per_success_usd: 1.0,
        cost_per_failure_usd: 0.2,
        cost_per_violation_usd: 50.0,
      },
    },
  };

  const defaultStoredLeaderboard: LeaderboardPage = {
    items: [
      {
        config_id: "cfg-known",
        rank: 5,
        tie_group: 5,
        all_met: true,
        distribution: testDistribution(),
        options: { model: "m1" },
        metrics: {},
        musts: [],
      },
    ],
    total: 1,
    offset: 0,
    limit: 1000,
  };

  beforeEach(() => {
    queryClient = new QueryClient({
      defaultOptions: {
        queries: { retry: false, staleTime: Infinity },
        mutations: { retry: false },
      },
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  function renderView(
    results: Partial<ResultsResponse> = {},
    storedLeaderboard: Partial<LeaderboardPage> = {}
  ) {
    const fullResults = { ...defaultResults, ...results };
    const fullLeaderboard = { ...defaultStoredLeaderboard, ...storedLeaderboard };

    queryClient.setQueryData(["results"], fullResults);
    queryClient.setQueryData(["stored-leaderboard"], fullLeaderboard);

    return render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <WhatIfView />
        </MemoryRouter>
      </QueryClientProvider>
    );
  }

  it("the form is prefilled from a stored demand fixture; fact musts are read-only with the exact note", () => {
    const { container } = renderView();

    // View has data-ready
    expect(container.querySelector("[data-ready]")).not.toBeNull();

    // Volume per month input prefilled
    const volumeInput = screen.getByLabelText("Volume per month") as HTMLInputElement;
    expect(volumeInput.value).toBe("50000");

    // Money checkbox and values
    const moneyCheckbox = screen.getByLabelText("Use money values") as HTMLInputElement;
    expect(moneyCheckbox.checked).toBe(true);

    const valSuccess = screen.getByLabelText("Value per success (USD)") as HTMLInputElement;
    expect(valSuccess.value).toBe("1");

    const costFail = screen.getByLabelText("Cost per failure (USD)") as HTMLInputElement;
    expect(costFail.value).toBe("0.2");

    const costViol = screen.getByLabelText("Cost per violation (USD)") as HTMLInputElement;
    expect(costViol.value).toBe("50");

    // Fact must is rendered read-only
    expect(screen.getByText("residency")).toBeDefined();
    expect(screen.getByText("in [onprem, eu]")).toBeDefined();

    // Exact note is present
    expect(
      screen.getByText(
        "Fact musts are fixed here: configurations removed before running cannot come back without a new run."
      )
    ).toBeDefined();

    // Metric must prefilled
    const minInput = screen.getByLabelText("Min") as HTMLInputElement;
    expect(minInput.value).toBe("0.85");
  });

  it("page header renders the shared PageHeader eyebrow 'Analysis & exploration'", () => {
    renderView();

    const heading = screen.getByRole("heading", { level: 1, name: "What-if Analysis" });
    const header = heading.closest("header")!;
    expect(header).not.toBeNull();
    expect(within(header).getByText("Analysis & exploration")).toBeDefined();
  });

  it("Move up / Move down reorder preferences and request body carries new order; add and remove must and preference", async () => {
    let capturedBody: any = null;
    const fetchStub = vi.fn().mockImplementation((request: Request) => {
      if (request.url.includes("/api/rank")) {
        return request.json().then((body) => {
          capturedBody = body;
          return new Response(
            JSON.stringify({
              outcome: "RECOMMEND",
              candidate: "cfg-1",
              provisional: false,
              search_provisional: false,
              provisional_reason: null,
              leaderboard: [],
              runner_up: null,
              runs_needed: {},
              race_again: [],
              newly_allowed: [],
              warnings: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        });
      }
      return Promise.resolve(new Response("{}", { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchStub);

    renderView();

    // Two preferences originally: 1: correctness, 2: latency_mean_s
    const moveUpButtons = screen.getAllByRole("button", { name: /Move up preference/i });
    const moveDownButtons = screen.getAllByRole("button", { name: /Move down preference/i });

    // In first row, Move up is disabled
    expect(at(moveUpButtons, 0).hasAttribute("disabled")).toBe(true);
    // In last row, Move down is disabled
    expect(at(moveDownButtons, 1).hasAttribute("disabled")).toBe(true);

    // Click Move down on preference 1
    fireEvent.click(at(moveDownButtons, 0));

    // Now preference 1 is latency_mean_s, preference 2 is correctness
    // Add a preference
    fireEvent.click(screen.getByRole("button", { name: "Add preference" }));
    // Verify 3 preferences now exist
    expect(screen.getAllByRole("button", { name: /Remove preference/i })).toHaveLength(3);

    // Remove the 3rd preference
    const removePrefButtons = screen.getAllByRole("button", { name: /Remove preference/i });
    fireEvent.click(at(removePrefButtons, 2));
    expect(screen.getAllByRole("button", { name: /Remove preference/i })).toHaveLength(2);

    // Add a must
    fireEvent.click(screen.getByRole("button", { name: "Add must" }));
    expect(screen.getAllByRole("button", { name: /Remove must/i })).toHaveLength(2);

    // Remove the newly added must
    const removeMustButtons = screen.getAllByRole("button", { name: /Remove must/i });
    fireEvent.click(at(removeMustButtons, 1));
    expect(screen.getAllByRole("button", { name: /Remove must/i })).toHaveLength(1);

    // Submit re-rank
    fireEvent.click(screen.getByRole("button", { name: "Re-rank" }));

    await waitFor(() => expect(capturedBody).not.toBeNull());

    // Verify preference order in request body
    expect(capturedBody.prefer[0].metric).toBe("latency_mean_s");
    expect(capturedBody.prefer[1].metric).toBe("correctness");
  });

  it("Re-rank posts exactly demandFromForm(state) to /api/rank and typing alone sends nothing", async () => {
    let capturedBody: any = null;
    const fetchStub = vi.fn().mockImplementation((request: Request) => {
      if (request.url.includes("/api/rank")) {
        return request.json().then((body) => {
          capturedBody = body;
          return new Response(
            JSON.stringify({
              outcome: "RECOMMEND",
              candidate: "cfg-1",
              provisional: false,
              search_provisional: false,
              provisional_reason: null,
              leaderboard: [],
              runner_up: null,
              runs_needed: {},
              race_again: [],
              newly_allowed: [],
              warnings: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        });
      }
      return Promise.resolve(new Response("{}", { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchStub);

    renderView();

    const volumeInput = screen.getByLabelText("Volume per month");
    fireEvent.change(volumeInput, { target: { value: "75000" } });

    // Typing alone sends nothing: no re-rank request is made before submit
    const rankCalls = () =>
      fetchStub.mock.calls.filter((c) =>
        (typeof c[0] === "string" ? c[0] : (c[0] as Request).url).includes("/api/rank")
      );
    expect(rankCalls()).toHaveLength(0);

    // Click Re-rank
    fireEvent.click(screen.getByRole("button", { name: "Re-rank" }));

    await waitFor(() => expect(capturedBody).not.toBeNull());
    expect(capturedBody.volume_per_month).toBe(75000);
  });

  it("the result label is exactly the required string; top stack, runs needed, race again and the exact command text render from a fixture", async () => {
    const mockRankResponse: RankResponse = {
      outcome: "RECOMMEND",
      candidate: "cfg-top",
      provisional: true,
      search_provisional: true,
      provisional_reason: "changed_demand",
      leaderboard: [
        {
          config_id: "cfg-top",
          rank: 1,
          tie_group: 1,
          all_met: true,
          distribution: testDistribution(),
          options: { model: "m1" },
          metrics: {},
          musts: [
            {
              must: "correctness",
              status: "met",
              point: 0.9,
              bad_limit: null,
              bounds: null,
              hi: null,
              lo: null,
              note: null,
              runs_needed: null,
              scope: null,
              scope_label: null,
              warnings: [],
            },
          ],
        },
      ],
      runner_up: {
        config_id: "cfg-runner",
        options: { model: "m2" },
      },
      runs_needed: {
        correctness: 42,
        violation_rate: "more scenarios needed",
      },
      race_again: [
        {
          config_id: "cfg-dropped",
          reason: "lost to leader in round 2",
        },
      ],
      newly_allowed: ["cfg-allowed-1"],
      warnings: ["High latency detected"],
    };

    const fetchStub = vi.fn().mockImplementation((request: Request) => {
      if (request.url.includes("/api/rank")) {
        return Promise.resolve(
          new Response(JSON.stringify(mockRankResponse), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      return Promise.resolve(new Response("{}", { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchStub);

    renderView();

    fireEvent.click(screen.getByRole("button", { name: "Re-rank" }));

    // Exact label rendered
    await waitFor(() => expect(screen.getByText(WHAT_IF_LABEL)).toBeDefined());

    // Top stack heading and candidate
    expect(screen.getByRole("heading", { name: "New top stack" })).toBeDefined();
    expect(screen.getAllByText("cfg-top").length).toBeGreaterThan(0);

    // Outcome
    expect(screen.getByText("RECOMMEND")).toBeDefined();

    // Runner-up stack
    expect(screen.getByRole("heading", { name: "Runner-up stack" })).toBeDefined();
    expect(screen.getByText("cfg-runner")).toBeDefined();

    // Provisional banner & exact command
    expect(
      screen.getByText("Provisional: the demand differs from the one that was searched.")
    ).toBeDefined();
    expect(screen.getByText("The stored search was itself provisional.")).toBeDefined();
    expect(screen.getByText(/cfg-dropped/)).toBeDefined();
    expect(screen.getByText(/lost to leader in round 2/)).toBeDefined();
    expect(
      screen.getByText(
        "fault-matrix run <your matrix.json> --demand <downloaded demand.json> --yes"
      )
    ).toBeDefined();

    // Runs needed table
    expect(screen.getByRole("rowheader", { name: "correctness" })).toBeDefined();
    expect(screen.getByText("42")).toBeDefined();
    expect(screen.getByText("violation_rate")).toBeDefined();
    expect(screen.getByText("more scenarios needed")).toBeDefined();

    // Newly allowed link
    expect(screen.getByText("cfg-allowed-1")).toBeDefined();

    // Warnings list
    expect(screen.getByText("High latency detected")).toBeDefined();
  });

  it("candidate null renders UnknownValue under New top stack and outcome text", async () => {
    const mockRankResponse: RankResponse = {
      outcome: "NONE",
      candidate: null,
      provisional: false,
      search_provisional: false,
      provisional_reason: null,
      leaderboard: [],
      runner_up: null,
      runs_needed: {},
      race_again: [],
      newly_allowed: [],
      warnings: [],
    };

    const fetchStub = vi.fn().mockImplementation((request: Request) => {
      if (request.url.includes("/api/rank")) {
        return Promise.resolve(
          new Response(JSON.stringify(mockRankResponse), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      return Promise.resolve(new Response("{}", { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchStub);

    renderView();

    fireEvent.click(screen.getByRole("button", { name: "Re-rank" }));

    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "New top stack" })).toBeDefined()
    );

    // UnknownValue reason is "the re-rank named no candidate"
    expect(screen.getByText("unknown")).toBeDefined();
    expect(screen.getByText("NONE")).toBeDefined();
  });

  it("an unexpected provisional reason renders the reason-unknown sentence", async () => {
    const mockRankResponse = {
      outcome: "UNDECIDED",
      candidate: null,
      provisional: true,
      search_provisional: false,
      provisional_reason: "runner_stop",
      leaderboard: [],
      runner_up: null,
      runs_needed: {},
      race_again: [],
      newly_allowed: [],
      warnings: [],
    } as unknown as RankResponse;

    const fetchStub = vi.fn().mockImplementation((request: Request) => {
      if (request.url.includes("/api/rank")) {
        return Promise.resolve(
          new Response(JSON.stringify(mockRankResponse), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      return Promise.resolve(new Response("{}", { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchStub);

    renderView();

    fireEvent.click(screen.getByRole("button", { name: "Re-rank" }));

    await waitFor(() =>
      expect(screen.getByText("Provisional: reason unknown.")).toBeDefined()
    );
  });

  it("a 422 with fields puts messages next to controls and unmapped in top alert", async () => {
    const mock422Error = {
      error: {
        code: "invalid_request",
        message: "Invalid request.",
        fields: [
          { path: "volume_per_month", message: "Must be greater than 0." },
          { path: "must.0.min", message: "Must be a number." },
          { path: "", message: "Overall demand is invalid." },
        ],
      },
    };

    const fetchStub = vi.fn().mockImplementation((request: Request) => {
      if (request.url.includes("/api/rank")) {
        return Promise.resolve(
          new Response(JSON.stringify(mock422Error), {
            status: 422,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      return Promise.resolve(new Response("{}", { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchStub);

    // Form with metric must at index 0 so must.0.min maps to a control
    renderView({
      demand: {
        volume_per_month: 0,
        must: [{ metric: "correctness", min: 0 }],
      },
    });

    fireEvent.click(screen.getByRole("button", { name: "Re-rank" }));

    await waitFor(() => expect(screen.getByText("Must be greater than 0.")).toBeDefined());

    // volume_per_month control has aria-invalid and aria-describedby
    const volumeInput = screen.getByLabelText("Volume per month");
    expect(volumeInput.getAttribute("aria-invalid")).toBe("true");
    expect(volumeInput.getAttribute("aria-describedby")).toBe("volume_per_month-error");

    // must.0.min control has aria-invalid and aria-describedby
    const minInput = screen.getByLabelText("Min");
    expect(minInput.getAttribute("aria-invalid")).toBe("true");
    expect(minInput.getAttribute("aria-describedby")).toBe("must.0.min-error");
    expect(screen.getByText("Must be a number.")).toBeDefined();

    // Top alert contains error.message and the unmapped message
    const alert = screen.getByRole("alert", { name: "" });
    expect(alert.textContent).toContain("Invalid request.");
    expect(alert.textContent).toContain("Overall demand is invalid.");
  });

  it("cancel: with a never-resolving fetch, pressing Cancel aborts, previous result stays and cancelled line appears", async () => {
    const captured: { signal: AbortSignal | null } = { signal: null };
    let callCount = 0;

    const initialResult: RankResponse = {
      outcome: "RECOMMEND",
      candidate: "cfg-initial",
      provisional: false,
      search_provisional: false,
      provisional_reason: null,
      leaderboard: [
        {
          config_id: "cfg-initial",
          rank: 1,
          tie_group: 1,
          all_met: true,
          distribution: testDistribution(),
          options: { model: "m1" },
          metrics: {},
          musts: [],
        },
      ],
      runner_up: null,
      runs_needed: {},
      race_again: [],
      newly_allowed: [],
      warnings: [],
    };

    const fetchStub = vi.fn().mockImplementation((request: Request) => {
      if (request.url.includes("/api/rank")) {
        callCount++;
        if (callCount === 1) {
          return Promise.resolve(
            new Response(JSON.stringify(initialResult), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            })
          );
        }
        // Second call: never resolving, save signal
        captured.signal = request.signal;
        return new Promise(() => {});
      }
      return Promise.resolve(new Response("{}", { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchStub);

    renderView();

    // First re-rank: success
    fireEvent.click(screen.getByRole("button", { name: "Re-rank" }));
    await waitFor(() =>
      expect(screen.getAllByText("cfg-initial").length).toBeGreaterThan(0)
    );

    // Second re-rank: pending
    fireEvent.click(screen.getByRole("button", { name: "Re-rank" }));

    // Wait until the pending request exists before cancelling it
    await waitFor(() => expect(captured.signal).not.toBeNull());

    // Pending text in polite live region
    expect(
      screen.getByText("Re-ranking. This can take up to 30 seconds.")
    ).toBeDefined();

    // Cancel button appears
    const cancelButton = screen.getByRole("button", { name: "Cancel" });
    fireEvent.click(cancelButton);

    // Fetch signal was aborted
    expect(captured.signal?.aborted).toBe(true);

    // Previous result is still shown
    expect(screen.getAllByText("cfg-initial").length).toBeGreaterThan(0);

    // Cancelled notice appears
    expect(
      screen.getByText("Cancelled. Showing the previous result.")
    ).toBeDefined();
  });

  it("Download creates a Blob whose text parses to demandFromForm(state), and URL.revokeObjectURL is called", async () => {
    const captured: { blob: Blob | null } = { blob: null };
    const createObjectURLMock = vi.fn((blob: Blob) => {
      captured.blob = blob;
      return "blob:mock-url";
    });
    const revokeObjectURLMock = vi.fn();

    vi.stubGlobal("URL", {
      createObjectURL: createObjectURLMock,
      revokeObjectURL: revokeObjectURLMock,
    });

    renderView();

    fireEvent.click(screen.getByRole("button", { name: "Download demand.json" }));

    expect(createObjectURLMock).toHaveBeenCalled();
    expect(revokeObjectURLMock).toHaveBeenCalledWith("blob:mock-url");

    expect(captured.blob).not.toBeNull();
    expect(captured.blob?.type).toBe("application/json");

    if (captured.blob) {
      const text = await (captured.blob as Blob).text();
      const parsed = JSON.parse(text);
      expect(parsed.volume_per_month).toBe(50000);
      expect(parsed.must).toHaveLength(2);
      expect(parsed.prefer).toHaveLength(2);
      expect(parsed.money?.value_per_success_usd).toBe(1);
    }
  });

  it("revokes the object URL and removes the anchor even when click throws", () => {
    const revokeObjectURLMock = vi.fn();
    vi.stubGlobal("URL", {
      createObjectURL: vi.fn(() => "blob:mock-url"),
      revokeObjectURL: revokeObjectURLMock,
    });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {
      throw new Error("download blocked");
    });

    expect(() => downloadDemandJson("{}")).toThrow("download blocked");

    expect(revokeObjectURLMock).toHaveBeenCalledWith("blob:mock-url");
    expect(document.querySelector('a[download="demand.json"]')).toBeNull();
  });

  it("stored rank lookup shows 'not ranked before' for an unknown id and never a computed difference", async () => {
    const mockRankResponse: RankResponse = {
      outcome: "RECOMMEND",
      candidate: "cfg-known",
      provisional: false,
      search_provisional: false,
      provisional_reason: null,
      leaderboard: [
        {
          config_id: "cfg-known",
          rank: 1,
          tie_group: 1,
          all_met: true,
          distribution: testDistribution(),
          options: {},
          metrics: {},
          musts: [],
        },
        {
          config_id: "cfg-unknown",
          rank: 2,
          tie_group: 2,
          all_met: true,
          distribution: testDistribution(),
          options: {},
          metrics: {},
          musts: [],
        },
      ],
      runner_up: null,
      runs_needed: {},
      race_again: [],
      newly_allowed: [],
      warnings: [],
    };

    const fetchStub = vi.fn().mockImplementation((request: Request) => {
        if (request.url.includes("/api/rank")) {
        return Promise.resolve(
          new Response(JSON.stringify(mockRankResponse), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
        );
      }
      return Promise.resolve(new Response("{}", { status: 200 }));
    });
    vi.stubGlobal("fetch", fetchStub);

    // Stored leaderboard has cfg-known with stored rank 5
    renderView(
      {},
      {
        items: [
          {
            config_id: "cfg-known",
            rank: 5,
            tie_group: 5,
            all_met: true,
            distribution: testDistribution(),
            options: {},
            metrics: {},
            musts: [],
          },
        ],
      }
    );

    fireEvent.click(screen.getByRole("button", { name: "Re-rank" }));

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "What changed in rank" })
      ).toBeDefined()
    );

    // For cfg-known: new rank is 1, stored rank is 5
    expect(screen.getByText("5")).toBeDefined();

    // For cfg-unknown: stored rank is "not ranked before"
    expect(screen.getByText("not ranked before")).toBeDefined();

    // Verify sentence under table: "Showing the first 20 of 2 rows."
    expect(screen.getByText("Showing the first 20 of 2 rows.")).toBeDefined();

    // Verify no difference calculation (+4 or -4 or Î”) exists in table
    expect(screen.queryByText("+4")).toBeNull();
    expect(screen.queryByText("-4")).toBeNull();
  });

  it("lays the demand editor out as four labelled fieldsets at one field height", () => {
    renderView();

    for (const name of ["Volume", "Money model", "Musts", "Preferences"]) {
      expect(screen.getByRole("group", { name }).tagName).toBe("FIELDSET");
    }

    const volume = screen.getByLabelText("Volume per month");
    expect(volume.className).toContain("h-8");
    const preferenceSelect = screen.getByRole("combobox", {
      name: "Preference 1 metric",
    });
    expect(preferenceSelect.className).toContain("h-8");

    // Every visible form control text box is the same 32 px height.
    const textBoxes = screen.getAllByRole("textbox");
    for (const box of textBoxes) {
      expect(box.className).toContain("h-8");
    }
  });

  it("after a 422 focus moves to the first invalid control and it is marked (BUGS D1)", async () => {
    const mock422Error = {
      error: {
        code: "invalid_request",
        message: "Invalid request.",
        fields: [
          { path: "must.0.min", message: "Must be a number." },
          { path: "volume_per_month", message: "Must be greater than 0." },
        ],
      },
    };

    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((request: Request) => {
        if (request.url.includes("/api/rank")) {
          return Promise.resolve(
            new Response(JSON.stringify(mock422Error), {
              status: 422,
              headers: { "Content-Type": "application/json" },
            })
          );
        }
        return Promise.resolve(new Response("{}", { status: 200 }));
      })
    );

    renderView({
      demand: {
        volume_per_month: 0,
        must: [{ metric: "correctness", min: 0 }],
      },
    });

    fireEvent.click(screen.getByRole("button", { name: "Re-rank" }));

    const volumeInput = screen.getByLabelText("Volume per month");
    await waitFor(() => expect(document.activeElement).toBe(volumeInput));

    // The invalid state is visible: the input carries the invalid styling rule.
    expect(volumeInput.getAttribute("aria-invalid")).toBe("true");
    expect(volumeInput.className).toContain(
      "aria-[invalid=true]:border-status-failed-border"
    );
    expect(volumeInput.getAttribute("aria-describedby")).toBe(
      "volume_per_month-error"
    );
  });

  it("Reset to stored demand restores the stored values and drops added rows", () => {
    renderView();

    fireEvent.change(screen.getByLabelText("Volume per month"), {
      target: { value: "1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add preference" }));
    expect(
      screen.getAllByRole("button", { name: /Remove preference/i })
    ).toHaveLength(3);

    fireEvent.click(
      screen.getByRole("button", { name: "Reset to stored demand" })
    );

    expect(
      (screen.getByLabelText("Volume per month") as HTMLInputElement).value
    ).toBe("50000");
    expect(
      screen.getAllByRole("button", { name: /Remove preference/i })
    ).toHaveLength(2);
    expect(
      (screen.getByLabelText("Value per success (USD)") as HTMLInputElement)
        .value
    ).toBe("1");
  });

  it("names each Remove button after the item it deletes, unique when two rows read the same", () => {
    renderView();

    // The first metric must is array index 1 because a fact must precedes it.
    expect(
      screen.getByRole("button", {
        name: "Remove must: correctness min 0.85",
      })
    ).toBeDefined();
    expect(
      screen.getByRole("button", { name: "Remove preference: correctness" })
    ).toBeDefined();
    expect(
      screen.getByRole("button", {
        name: "Remove preference: latency_mean_s",
      })
    ).toBeDefined();

    // "Add preference" starts a second correctness row and "Add must" a second
    // empty correctness must: those read the same, so the row position names them.
    fireEvent.click(screen.getByRole("button", { name: "Add preference" }));
    fireEvent.click(screen.getByRole("button", { name: "Add must" }));
    fireEvent.click(screen.getByRole("button", { name: "Add must" }));

    expect(
      screen.getByRole("button", { name: "Remove must: correctness min 0.85" })
    ).toBeDefined();
    expect(
      screen.getByRole("button", { name: "Remove must 2: correctness" })
    ).toBeDefined();
    expect(
      screen.getByRole("button", { name: "Remove must 3: correctness" })
    ).toBeDefined();
    expect(
      screen.getByRole("button", { name: "Remove preference 1: correctness" })
    ).toBeDefined();
    // The unique preference keeps the short name.
    expect(
      screen.getByRole("button", { name: "Remove preference: latency_mean_s" })
    ).toBeDefined();
    expect(
      screen.getByRole("button", { name: "Remove preference 3: correctness" })
    ).toBeDefined();

    // No two Remove buttons share an accessible name.
    const names = screen
      .getAllByRole("button", { name: /^Remove / })
      .map((button) => button.getAttribute("aria-label"));
    expect(new Set(names).size).toBe(names.length);
  });

  it("names each tie field after its preference and its unit, with a visible label", () => {
    renderView();

    // The accessible name is unique per row (it names the preference) and carries
    // the metric's unit, which the visible chip hides from assistive tech.
    const first = screen.getByLabelText(
      "Tie tolerance for preference 1 in fraction"
    ) as HTMLInputElement;
    const second = screen.getByLabelText(
      "Tie tolerance for preference 2 in s"
    ) as HTMLInputElement;
    expect(first.id).toBe("prefer.0.tie");
    expect(second.id).toBe("prefer.1.tie");

    // The visible label stays short, is not sr-only and still labels the control
    // (WCAG 2.5.3: the visible text is contained in the accessible name).
    const labelOf = (input: HTMLElement) => input.closest("div.flex.flex-col")!.querySelector("label")!;
    expect(labelOf(first).textContent).toBe("Tie tolerance");
    expect(labelOf(first).className).not.toContain("sr-only");
    expect(labelOf(first).getAttribute("for")).toBe("prefer.0.tie");
    expect(labelOf(second).getAttribute("for")).toBe("prefer.1.tie");

    const unitOf = (input: HTMLElement) =>
      Array.from(
        input.closest("div.flex.flex-col")!.querySelectorAll('span[aria-hidden="true"]')
      )
        .map((span) => span.textContent)
        .filter((text) => text !== "");
    expect(unitOf(first)).toContain("fraction");
    expect(unitOf(second)).toContain("s");
  });

  it("after deleting a must or preference, focus moves to the next Remove button, then the Add button", async () => {
    renderView();

    fireEvent.click(screen.getByRole("button", { name: "Add must" }));
    fireEvent.click(
      screen.getByRole("button", { name: "Remove must: correctness min 0.85" })
    );
    await waitFor(() =>
      expect(document.activeElement).toBe(
        screen.getByRole("button", { name: "Remove must: correctness" })
      )
    );

    fireEvent.click(
      screen.getByRole("button", { name: "Remove must: correctness" })
    );
    await waitFor(() =>
      expect(document.activeElement).toBe(
        screen.getByRole("button", { name: "Add must" })
      )
    );

    fireEvent.click(
      screen.getByRole("button", { name: "Remove preference: correctness" })
    );
    await waitFor(() =>
      expect(document.activeElement).toBe(
        screen.getByRole("button", {
          name: "Remove preference: latency_mean_s",
        })
      )
    );

    fireEvent.click(
      screen.getByRole("button", {
        name: "Remove preference: latency_mean_s",
      })
    );
    await waitFor(() =>
      expect(document.activeElement).toBe(
        screen.getByRole("button", { name: "Add preference" })
      )
    );
  });

  it("deleting the last of several rows focuses the Add button; a middle row focuses the next row", async () => {
    renderView();

    // Preferences: correctness, latency_mean_s, correctness (the Add default).
    fireEvent.click(screen.getByRole("button", { name: "Add preference" }));

    // The middle row (index 1) is unique, so it keeps the short name; deleting it
    // lands on the row that slid into its place.
    fireEvent.click(
      screen.getByRole("button", { name: "Remove preference: latency_mean_s" })
    );
    await waitFor(() =>
      expect(document.activeElement).toBe(
        screen.getByRole("button", { name: "Remove preference 2: correctness" })
      )
    );

    // Deleting the last of the remaining two rows lands on the Add button, not on
    // the row above it.
    fireEvent.click(
      screen.getByRole("button", { name: "Remove preference 2: correctness" })
    );
    await waitFor(() =>
      expect(document.activeElement).toBe(
        screen.getByRole("button", { name: "Add preference" })
      )
    );

    // The same for metric musts: three rows, the last one deleted.
    fireEvent.click(screen.getByRole("button", { name: "Add must" }));
    fireEvent.click(screen.getByRole("button", { name: "Add must" }));
    fireEvent.click(
      screen.getByRole("button", { name: "Remove must 3: correctness" })
    );
    await waitFor(() =>
      expect(document.activeElement).toBe(
        screen.getByRole("button", { name: "Add must" })
      )
    );
  });

  it("a keyboard user reorders a preference and focus stays on the moved row", async () => {
    renderView();

    expect(
      screen.getByRole("combobox", { name: "Preference 1 metric" }).textContent
    ).toContain("Correctness");

    const moveDown = at(
      screen.getAllByRole("button", { name: /Move down preference/i }),
      0
    );
    moveDown.focus();
    // A native <button> activates on Enter/Space as a click; jsdom dispatches
    // the click without the key, so this drives the same handler a keyboard does.
    fireEvent.click(moveDown);

    await waitFor(() =>
      expect(
        screen.getByRole("combobox", { name: "Preference 1 metric" }).textContent
      ).toContain("Mean latency")
    );
    expect(document.activeElement?.getAttribute("aria-label")).toBe(
      "Move up preference 2"
    );
  });

  it("the CLI command block has a copy button that writes the exact command", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText },
    });

    const mockRankResponse: RankResponse = {
      outcome: "RECOMMEND",
      candidate: "cfg-top",
      provisional: false,
      search_provisional: false,
      provisional_reason: null,
      leaderboard: [],
      runner_up: null,
      runs_needed: {},
      race_again: [],
      newly_allowed: [],
      warnings: [],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((request: Request) => {
        if (request.url.includes("/api/rank")) {
          return Promise.resolve(
            new Response(JSON.stringify(mockRankResponse), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            })
          );
        }
        return Promise.resolve(new Response("{}", { status: 200 }));
      })
    );

    renderView();
    fireEvent.click(screen.getByRole("button", { name: "Re-rank" }));

    await waitFor(() =>
      expect(screen.getByText(WHAT_IF_COMMAND)).toBeDefined()
    );

    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(WHAT_IF_COMMAND));
  });

  it("hints a correctness floor as a rate and a latency cap in seconds", () => {
    renderView({
      metrics: [
        ...mockMetrics,
        {
          name: "latency_p95_s",
          kind: "mean" as const,
          unit: "s",
          direction: "lower" as const,
          default_tie: 0.0,
          default_tie_relative: false,
        },
      ],
      demand: {
        volume_per_month: 1000,
        must: [
          { metric: "correctness", min: 0.85, scope: "scenario_set" },
          {
            metric: "latency_p95_s",
            max: 30,
            confidence: 0.95,
            scope: "scenario_set",
          },
        ],
        prefer: [],
      },
    });

    // correctness min is a success-rate floor; latency_p95_s max is seconds.
    expect(
      screen.getByText("Success-rate floor, between 0 and 1.")
    ).toBeDefined();
    expect(screen.queryByText("Failure-rate limit, between 0 and 1.")).toBeNull();
    expect(screen.getAllByText("Measured in s.")).toHaveLength(2);
  });

  it("adds no invented metric when the results file lists no metrics", () => {
    renderView({
      metrics: [],
      demand: { volume_per_month: 1000, must: [], prefer: [] },
    });

    expect(
      screen.getAllByText("No metrics are listed in this results file.")
    ).toHaveLength(2);
    expect(
      screen.getByRole("button", { name: "Add must" }).hasAttribute("disabled")
    ).toBe(true);
    expect(
      screen
        .getByRole("button", { name: "Add preference" })
        .hasAttribute("disabled")
    ).toBe(true);
  });

  it("announces a completed re-rank in the live region", async () => {
    const mockRankResponse: RankResponse = {
      outcome: "RECOMMEND",
      candidate: "cfg-top",
      provisional: false,
      search_provisional: false,
      provisional_reason: null,
      leaderboard: [],
      runner_up: null,
      runs_needed: {},
      race_again: [],
      newly_allowed: [],
      warnings: [],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((request: Request) => {
        if (request.url.includes("/api/rank")) {
          return Promise.resolve(
            new Response(JSON.stringify(mockRankResponse), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            })
          );
        }
        return Promise.resolve(new Response("{}", { status: 200 }));
      })
    );

    renderView();
    fireEvent.click(screen.getByRole("button", { name: "Re-rank" }));

    await waitFor(() => expect(screen.getByText(WHAT_IF_LABEL)).toBeDefined());
    const line = screen.getByText("Re-ranked. The result is below.");
    expect(line.closest('[aria-live="polite"]')).not.toBeNull();
  });

  it("shows the stored and re-ranked stacks side by side with both leaderboard metric rows", async () => {
    const metric = (value: number, interval: [number, number]) => ({
      value,
      interval,
      interval_kind: "estimate" as const,
      scope: "scenario_set",
      scope_label: "on your scenario set",
    });

    const mockRankResponse: RankResponse = {
      outcome: "RECOMMEND",
      candidate: "cfg-new",
      provisional: false,
      search_provisional: false,
      provisional_reason: null,
      leaderboard: [
        {
          config_id: "cfg-new",
          rank: 1,
          tie_group: 1,
          all_met: true,
          distribution: testDistribution(),
          options: { model: "m2" },
          metrics: { correctness: metric(0.82, [0.75, 0.89]) },
          musts: [],
        },
      ],
      runner_up: null,
      runs_needed: {},
      race_again: [],
      newly_allowed: [],
      warnings: [],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((request: Request) => {
        if (request.url.includes("/api/rank")) {
          return Promise.resolve(
            new Response(JSON.stringify(mockRankResponse), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            })
          );
        }
        return Promise.resolve(new Response("{}", { status: 200 }));
      })
    );

    renderView(
      {
        recommendation: {
          config_id: "cfg-stored",
          keep_incumbent: false,
          message: "Recommend cfg-stored",
          options: { model: "m1" },
        },
      },
      {
        items: [
          {
            config_id: "cfg-stored",
            rank: 2,
            tie_group: 2,
            all_met: true,
            distribution: testDistribution(),
            options: { model: "m1" },
            metrics: { correctness: metric(0.78, [0.7, 0.86]) },
            musts: [],
          },
        ],
      }
    );

    fireEvent.click(screen.getByRole("button", { name: "Re-rank" }));

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Leaderboard metrics" })
      ).toBeDefined()
    );

    expect(
      screen.getByRole("heading", { name: "Stored top stack" })
    ).toBeDefined();
    expect(
      screen.getByRole("heading", { name: "New top stack" })
    ).toBeDefined();

    // Point estimates and intervals, exactly as the API returned them.
    expect(screen.getByText("78.0% [70.0%, 86.0%]")).toBeDefined();
    expect(screen.getByText("82.0% [75.0%, 89.0%]")).toBeDefined();
    // No computed difference between the two stacks.
    expect(screen.queryByText("+4.0%")).toBeNull();
    expect(screen.queryByText("-4.0%")).toBeNull();
  });
});
