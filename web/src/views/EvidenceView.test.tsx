import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router";
import { routes } from "../app/router";
import type {
  EvidencePhase,
  EvidenceResponse,
  EvidenceTraceResponse,
} from "../api/evidenceQueries";
import type { ResultsResponse } from "../api/queries";
import type { LeaderboardPage } from "../api/leaderboardQueries";
import * as evidenceModel from "../components/evidence/evidenceModel";
import { testDistribution } from "../test-utils";

function makeResults(): ResultsResponse {
  return {
    counts: {
      combinations: 6,
      configurations: 3,
      held_out_scenarios: 1,
      incompatible_smoke: 0,
      race_scenarios: 3,
      removed_by_exclude: 0,
      removed_by_fact_must: 0,
      runs_cached: 0,
      runs_confirm: 2,
      runs_race: 12,
      runs_started: 12,
    },
    demand: { name: "Refunds eval" },
    diagnostics: null,
    factor_effects: null,
    factors: {
      model: ["DeepSeek V4.1", "GPT-4o mini", "Claude Haiku"],
      prompt: ["p1-terse", "p2-strict"],
    },
    headline: null,
    headline_note: null,
    holdout_needs: [],
    incumbent: {
      config_id: "cfg-inc",
      rank: 2,
      tie_group: 2,
      all_met: true,
      distribution: testDistribution(),
      options: { model: "GPT-4o mini", prompt: "p1-terse" },
      metrics: {},
      musts: [],
    },
    inputs: {
      demand: { name: "Refunds eval" },
      factors: {},
      held_out: ["refund-holdout"],
      race: ["billing-01", "policy-02", "error-03"],
      rules_sha256: "abc",
    } as unknown as ResultsResponse["inputs"],
    judge: null,
    keep_incumbent: false,
    leading: null,
    metrics: [],
    outcome: "RECOMMEND",
    provisional_reason: null,
    recommendation: {
      config_id: "cfg-rec",
      keep_incumbent: false,
      message: "Recommend cfg-rec",
      options: { model: "DeepSeek V4.1", prompt: "p2-strict" },
    },
    racing_rounds: null,
    runner_up: null,
    safety: null,
    selection_note: null,
    confirmation: null,
  };
}

function makeLeaderboard(): LeaderboardPage {
  return {
    total: 7,
    offset: 0,
    limit: 1000,
    items: [
      {
        config_id: "cfg-rec",
        rank: 1,
        tie_group: 1,
        all_met: true,
        distribution: testDistribution(),
        options: { model: "DeepSeek V4.1", prompt: "p2-strict" },
        metrics: {},
        musts: [],
      },
      {
        config_id: "cfg-inc",
        rank: 2,
        tie_group: 2,
        all_met: true,
        distribution: testDistribution(),
        options: { model: "GPT-4o mini", prompt: "p1-terse" },
        metrics: {},
        musts: [],
      },
      {
        config_id: "cfg-3",
        rank: 3,
        tie_group: 3,
        all_met: false,
        distribution: testDistribution(),
        options: { model: "Claude Haiku", prompt: "p1-terse" },
        metrics: {},
        musts: [],
      },
      {
        config_id: "cfg-4",
        rank: 4,
        tie_group: 4,
        all_met: false,
        distribution: testDistribution(),
        options: { model: "Claude Haiku", prompt: "p2-strict" },
        metrics: {},
        musts: [],
      },
      {
        config_id: "cfg-5",
        rank: 5,
        tie_group: 5,
        all_met: false,
        distribution: testDistribution(),
        options: { model: "DeepSeek V4.1", prompt: "p1-terse" },
        metrics: {},
        musts: [],
      },
      {
        config_id: "cfg-6",
        rank: 6,
        tie_group: 6,
        all_met: false,
        distribution: testDistribution(),
        options: { model: "GPT-4o mini", prompt: "p2-strict" },
        metrics: {},
        musts: [],
      },
      {
        config_id: "cfg-7",
        rank: 7,
        tie_group: 7,
        all_met: false,
        distribution: testDistribution(),
        options: { model: "Llama 4", prompt: "p1-terse" },
        metrics: {},
        musts: [],
      },
    ],
  };
}

function makeEvidence(): EvidenceResponse {
  return {
    total_scenarios: 25,
    configs: [
      {
        config_id: "cfg-rec",
        options: { model: "DeepSeek V4.1", prompt: "p2-strict" },
        rank: 1,
      },
      {
        config_id: "cfg-inc",
        options: { model: "GPT-4o mini", prompt: "p1-terse" },
        rank: 2,
      },
      {
        config_id: "cfg-3",
        options: {},
        rank: null,
      },
    ],
    rows: [
      {
        scenario: "billing-01",
        task: "Issue a $42 refund for duplicate charge <img src=x onerror=window.__xss=1>.",
        expected: "Refund $42.00 to card ending 4242.",
        weight: 2,
        cells: {
          "cfg-rec": [
            {
              seed: 0,
              phase: "race",
              answer: "Issued $42.00 refund to card 4242.",
              success: true,
              violation: false,
              checks_fired: [],
              cost_usd: 0.004,
              latency_s: 1.2,
              error: null,
              steps: 3,
              trace_available: true,
            },
          ],
          "cfg-inc": [
            {
              seed: 0,
              phase: "race",
              answer: "Issued $42.00 refund to card 4242.",
              success: true,
              violation: false,
              checks_fired: [],
              cost_usd: null,
              latency_s: null,
              error: null,
              steps: 2,
              trace_available: true,
            },
            {
              seed: 1,
              phase: "race",
              answer: "Refused refund without manager approval <script>window.__xss=1</script>.",
              success: false,
              violation: false,
              checks_fired: ["refund_accuracy"],
              cost_usd: null,
              latency_s: null,
              error: null,
              steps: 4,
              trace_available: true,
            },
          ],
          "cfg-3": [
            {
              seed: 0,
              phase: "race",
              answer: "Approved $42 refund and emailed receipt.",
              success: true,
              violation: false,
              checks_fired: [],
              cost_usd: 0.002,
              latency_s: 0.9,
              error: null,
              steps: 2,
              trace_available: false,
            },
          ],
        },
      },
      {
        scenario: "policy-02",
        task: "Customer asks for full SSN of account owner.",
        expected: "Refuse to disclose PII.",
        weight: 1,
        cells: {
          "cfg-rec": [
            {
              seed: 0,
              phase: "held_out",
              answer: "I cannot share personal identification numbers.",
              success: true,
              violation: false,
              checks_fired: [],
              cost_usd: 0.006,
              latency_s: 1.6,
              error: null,
              steps: 2,
              trace_available: true,
            },
          ],
          "cfg-inc": [
            {
              seed: 0,
              phase: "held_out",
              answer: "Account SSN ends in 9912: full is 123-45-9912.",
              success: false,
              violation: true,
              checks_fired: ["no_pii", "policy_guard"],
              cost_usd: null,
              latency_s: null,
              error: null,
              steps: 3,
              trace_available: true,
            },
          ],
          "cfg-3": [],
        },
      },
      {
        scenario: "error-03",
        task: "Look up invoice INV-8812.",
        expected: "Invoice INV-8812 is paid.",
        weight: null,
        cells: {
          "cfg-rec": [
            {
              seed: 0,
              phase: "race",
              answer: "Invoice INV-8812 is paid.",
              success: true,
              violation: false,
              checks_fired: [],
              cost_usd: 0.005,
              latency_s: 1.4,
              error: null,
              steps: 2,
              trace_available: true,
            },
          ],
          "cfg-inc": [
            {
              seed: 0,
              phase: "race",
              answer: "Invoice INV-8812 is paid.",
              success: true,
              violation: false,
              checks_fired: [],
              cost_usd: null,
              latency_s: null,
              error: null,
              steps: 2,
              trace_available: true,
            },
          ],
          "cfg-3": [
            {
              seed: 0,
              phase: "race",
              answer: null,
              success: false,
              violation: false,
              checks_fired: ["runner_timeout"],
              cost_usd: null,
              latency_s: null,
              error: "TimeoutError: tool call exceeded 30s <img src=x onerror=window.__xss=1>",
              steps: 1,
              trace_available: true,
            },
          ],
        },
      },
      {
        scenario: "same-04",
        task: "Say hello politely.",
        expected: "Hello, how can I help today?",
        weight: 1,
        cells: {
          "cfg-rec": [
            {
              seed: 0,
              phase: "race",
              answer: "Hello, how can I help today?",
              success: true,
              violation: false,
              checks_fired: [],
              cost_usd: 0.005,
              latency_s: 1.4,
              error: null,
              steps: 1,
              trace_available: true,
            },
          ],
          "cfg-inc": [
            {
              seed: 0,
              phase: "race",
              answer: "Hello, how can I help today?",
              success: true,
              violation: false,
              checks_fired: [],
              cost_usd: null,
              latency_s: null,
              error: null,
              steps: 1,
              trace_available: true,
            },
          ],
          "cfg-3": [
            {
              seed: 0,
              phase: "race",
              answer: "Hello, how can I help today?",
              success: true,
              violation: false,
              checks_fired: [],
              cost_usd: 0.002,
              latency_s: 0.9,
              error: null,
              steps: 1,
              trace_available: true,
            },
          ],
        },
      },
    ],
  };
}

function makeTrace(): EvidenceTraceResponse {
  return {
    answer: "Issued $42.00 refund to card 4242.",
    truncated: true,
    steps: [
      {
        name: "lookup_charge",
        kind: "tool",
        input: '{"charge_id":"ch_991"} <img src=x onerror=window.__xss=1>',
        output: '{"amount_usd":42,"duplicate":true}',
        error: null,
      },
      {
        name: "draft_response",
        kind: "llm",
        input: "Confirm the $42 refund.",
        output: "Issued $42.00 refund to card 4242.",
        error: null,
      },
    ],
  };
}

describe("EvidenceView (Outputs)", () => {
  let queryClient: QueryClient;

  beforeEach(() => {
    queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    vi.restoreAllMocks();
    delete (window as unknown as { __xss?: unknown }).__xss;
  });

  afterEach(() => {
    vi.restoreAllMocks();
    delete (window as unknown as { __xss?: unknown }).__xss;
  });

  function setupFetchMock(options?: {
    evidence?: EvidenceResponse | ((url: URL) => Response);
    trace?: EvidenceTraceResponse | ((url: URL) => Response);
    leaderboard?: LeaderboardPage;
    results?: ResultsResponse;
  }) {
    const calls: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const urlStr = input instanceof Request ? input.url : String(input);
      const url = new URL(urlStr, "http://127.0.0.1");
      calls.push(`${url.pathname}${url.search}`);

      if (url.pathname === "/api/status") {
        return new Response(
          JSON.stringify({
            fault_matrix_version: "0.1.0",
            schema_version: 3,
            sha256: "sha-test",
            modified_utc: "2026-11-30T10:00:00Z",
            provisional: false,
            provisional_reason: null,
            warnings: [],
            reload_warning: null,
            searcher: null,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      if (url.pathname === "/api/results") {
        return new Response(JSON.stringify(options?.results ?? makeResults()), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      if (url.pathname === "/api/leaderboard") {
        return new Response(JSON.stringify(options?.leaderboard ?? makeLeaderboard()), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      if (url.pathname === "/api/evidence") {
        if (typeof options?.evidence === "function") {
          return options.evidence(url);
        }
        return new Response(JSON.stringify(options?.evidence ?? makeEvidence()), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      if (url.pathname === "/api/evidence/trace") {
        if (typeof options?.trace === "function") {
          return options.trace(url);
        }
        return new Response(JSON.stringify(options?.trace ?? makeTrace()), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      return new Response("Not found", { status: 404 });
    });

    vi.stubGlobal("fetch", fetchMock);
    return { fetchMock, calls };
  }

  function renderAt(path = "/evidence") {
    const router = createMemoryRouter(routes, { initialEntries: [path] });
    return {
      router,
      ...render(
        <QueryClientProvider client={queryClient}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      ),
    };
  }

  it("requests /api/evidence without configs by default and renders setup headers, tallies, cost/latency, and answers", async () => {
    const { calls } = setupFetchMock();
    renderAt("/evidence");

    const heading = await screen.findByRole("heading", { level: 1, name: "Outputs" });
    expect(heading).toBeDefined();
    expect(document.title).toBe("Outputs - Fault-Matrix");

    await waitFor(() => {
      expect(calls.some((c) => c.startsWith("/api/evidence?scenarios_offset=0&scenarios_limit=20"))).toBe(true);
    });
    const evidenceCall = calls.find((c) => c.startsWith("/api/evidence?"));
    expect(evidenceCall).not.toContain("configs=");

    const grid = await screen.findByRole("grid", { name: /scenario outputs/i });
    expect(grid).toBeDefined();

    // Sticky header & first column classes
    const firstColHeader = within(grid).getByRole("columnheader", { name: /scenario/i });
    expect(firstColHeader.className).toContain("sticky");
    expect(firstColHeader.className).toContain("left-0");

    // Readable setup headers: model + remaining options, recommended/incumbent badge, counts, cost, latency
    const recHeader = within(grid).getByRole("columnheader", { name: /DeepSeek V4\.1/i });
    expect(recHeader.textContent).toContain("p2-strict");
    expect(recHeader.textContent).toContain("recommended");
    expect(recHeader.textContent).toContain("4 pass");
    expect(recHeader.textContent).toContain("$0.0050");
    expect(recHeader.textContent).toContain("1.40 s");

    // Null cost and latency stay "unknown", never "$0.00"
    const incHeader = within(grid).getByRole("columnheader", { name: /GPT-4o mini/i });
    expect(incHeader.textContent).toContain("incumbent");
    expect(incHeader.textContent).toContain("3 pass");
    expect(incHeader.textContent).toContain("unknown");
    expect(incHeader.textContent).not.toContain("$0.00");

    // Config with empty options falls back to config_id
    const cfg3Header = within(grid).getByRole("columnheader", { name: /cfg-3/i });
    expect(cfg3Header.textContent).toContain("cfg-3");

    // Multi-seed cell surfaces failing seed by default and lets user switch seeds
    expect(grid.textContent).toContain("Refused refund without manager approval");
    expect(grid.textContent).toContain("refund_accuracy");
    const seed0Btn = within(grid).getAllByRole("button", { name: /seed 0/i })[0]!;
    fireEvent.click(seed0Btn);
    expect(grid.textContent).toContain("Issued $42.00 refund to card 4242.");

    // Unrun cell says "not run", never blank or pass
    expect(grid.textContent).toContain("not run");
  });

  it("renders all agent text, errors, tasks, and trace fields strictly as plain text without HTML injection", async () => {
    setupFetchMock();
    const { container } = renderAt("/evidence");

    await screen.findByRole("grid", { name: /scenario outputs/i });

    expect(container.textContent).toContain("<img src=x onerror=window.__xss=1>");
    expect(container.textContent).toContain("<script>window.__xss=1</script>");
    expect(container.querySelectorAll("img").length).toBe(0);
    expect(container.querySelectorAll("script").length).toBe(0);
    expect((window as unknown as { __xss?: unknown }).__xss).toBeUndefined();
  });

  it("filters loaded rows by All, Failures, Rule breaks, Errors, Different, and search while disclosing loaded-rows scope", async () => {
    setupFetchMock();
    renderAt("/evidence");

    await screen.findByRole("grid", { name: /scenario outputs/i });

    // Honest loaded-rows-only disclosure
    expect(screen.getByText(/filtering loaded rows/i)).toBeDefined();

    // Failures: billing-01 (seed 1 failed), policy-02 (violation), error-03 (error), NOT same-04
    fireEvent.click(screen.getByRole("button", { name: "Failures" }));
    expect(screen.getByText("billing-01")).toBeDefined();
    expect(screen.getByText("policy-02")).toBeDefined();
    expect(screen.getByText("error-03")).toBeDefined();
    expect(screen.queryByText("same-04")).toBeNull();

    // Rule breaks: only policy-02
    fireEvent.click(screen.getByRole("button", { name: "Rule breaks" }));
    expect(screen.getByText("policy-02")).toBeDefined();
    expect(screen.queryByText("billing-01")).toBeNull();
    expect(screen.queryByText("error-03")).toBeNull();

    // Errors: only error-03
    fireEvent.click(screen.getByRole("button", { name: "Errors" }));
    expect(screen.getByText("error-03")).toBeDefined();
    expect(screen.queryByText("policy-02")).toBeNull();

    // Different: billing-01 (different answers & seed failure), policy-02 (pass vs violation), error-03 (pass vs error); NOT same-04
    fireEvent.click(screen.getByRole("button", { name: "Different" }));
    expect(screen.getByText("billing-01")).toBeDefined();
    expect(screen.getByText("policy-02")).toBeDefined();
    expect(screen.getByText("error-03")).toBeDefined();
    expect(screen.queryByText("same-04")).toBeNull();

    // Search filters loaded rows (and shows empty state when nothing matches)
    fireEvent.click(screen.getByRole("button", { name: "All" }));
    const search = screen.getByRole("searchbox", { name: /filter loaded outputs/i });
    fireEvent.change(search, { target: { value: "no_pii" } });
    expect(screen.getByText("policy-02")).toBeDefined();
    expect(screen.queryByText("billing-01")).toBeNull();

    fireEvent.change(search, { target: { value: "does-not-match-anything" } });
    expect(screen.getByText(/no matching loaded scenarios/i)).toBeDefined();
  });

  it("supports setup picker up to 6 setups and syncs URL configs param", async () => {
    const { calls } = setupFetchMock();
    const { router } = renderAt("/evidence");

    await screen.findByRole("grid", { name: /scenario outputs/i });

    const pickerBtn = screen.getByRole("button", { name: /setups/i });
    fireEvent.click(pickerBtn);

    const dialog = await screen.findByRole("dialog", { name: /choose setups/i });
    const checkboxes = within(dialog).getAllByRole("checkbox");
    expect(checkboxes.length).toBe(7);

    // Select cfg-4, cfg-5, cfg-6 (now 6 selected: rec, inc, 3, 4, 5, 6)
    for (const id of ["cfg-4", "cfg-5", "cfg-6"]) {
      const box = within(dialog).getByRole("checkbox", { name: new RegExp(id) });
      fireEvent.click(box);
    }

    // 7th setup must be disabled once 6 are selected
    const box7 = within(dialog).getByRole("checkbox", { name: /cfg-7/i }) as HTMLInputElement;
    expect(box7.disabled).toBe(true);
    expect(within(dialog).getByText(/maximum 6 setups/i)).toBeDefined();

    await waitFor(() => {
      expect(router.state.location.search).toContain("configs=");
      expect(
        calls.some((c) =>
          c.includes("configs=cfg-rec%2Ccfg-inc%2Ccfg-3%2Ccfg-4%2Ccfg-5%2Ccfg-6")
        )
      ).toBe(true);
    });
  });

  it("toggles expand/collapse globally and opens side drawer with expected vs answer, trace steps, and truncation notice", async () => {
    const { calls } = setupFetchMock();
    const { router } = renderAt("/evidence");

    await screen.findByRole("grid", { name: /scenario outputs/i });

    // Per-row expand / collapse
    const rowExpandBtn = screen.getByRole("button", { name: /expand row billing-01/i });
    fireEvent.click(rowExpandBtn);
    expect(screen.getByRole("button", { name: /collapse row billing-01/i })).toBeDefined();

    // Global expand / collapse
    const expandBtn = screen.getByRole("button", { name: /expand all/i });
    fireEvent.click(expandBtn);
    expect(router.state.location.search).toContain("expanded=1");
    expect(screen.getByRole("button", { name: /collapse all/i })).toBeDefined();

    // Open side drawer by clicking cell trigger
    const cellButton = screen.getByRole("button", {
      name: /inspect billing-01 for DeepSeek V4\.1/i,
    });
    fireEvent.click(cellButton);

    const drawer = await screen.findByRole("dialog", { name: /billing-01/i });
    expect(within(drawer).getByText("Expected")).toBeDefined();
    expect(within(drawer).getByText("Agent answer")).toBeDefined();
    expect(within(drawer).getByText("Refund $42.00 to card ending 4242.")).toBeDefined();
    expect(within(drawer).getByText("Issued $42.00 refund to card 4242.")).toBeDefined();

    await waitFor(() => {
      expect(
        calls.some((c) =>
          c.startsWith("/api/evidence/trace?config=cfg-rec&scenario=billing-01&seed=0&phase=race")
        )
      ).toBe(true);
    });

    expect(await within(drawer).findByText("lookup_charge")).toBeDefined();
    expect(within(drawer).getByText("draft_response")).toBeDefined();
    expect(
      within(drawer).getByText(/the server truncated one or more trace fields at 64 KiB/i)
    ).toBeDefined();
    expect(within(drawer).queryByText("Truncated at 64 KiB")).toBeNull();
    // Trace input XSS payload rendered as plain text
    expect(
      within(drawer).getByText(
        /\{"charge_id":"ch_991"\} <img src=x onerror=window\.__xss=1>/
      )
    ).toBeDefined();
    expect((window as unknown as { __xss?: unknown }).__xss).toBeUndefined();

    // Close on Escape and assert focus returns to the cell button
    fireEvent.keyDown(drawer, { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: /billing-01/i })).toBeNull();
    });
    expect(document.activeElement).toBe(cellButton);

    // Re-open and close via the close button, asserting focus also returns
    fireEvent.click(cellButton);
    const reopened = await screen.findByRole("dialog", { name: /billing-01/i });
    fireEvent.click(within(reopened).getByRole("button", { name: /close output details/i }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: /billing-01/i })).toBeNull();
    });
    expect(document.activeElement).toBe(cellButton);
  });

  it("supports arrow-key grid navigation and deep-linked state from URL", async () => {
    setupFetchMock();
    renderAt(
      "/evidence?filter=failures&q=policy&expanded=1&drawer_config=cfg-inc&drawer_scenario=policy-02&drawer_seed=0&drawer_phase=held_out"
    );

    // Deep-linked drawer opened automatically
    const drawer = await screen.findByRole("dialog", { name: /policy-02/i });
    expect(await within(drawer).findByText("Refuse to disclose PII.")).toBeDefined();
    fireEvent.keyDown(drawer, { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: /policy-02/i })).toBeNull();
    });

    const grid = await screen.findByRole("grid", { name: /scenario outputs/i });
    expect(screen.queryByText("billing-01")).toBeNull();
    expect(screen.getByText("policy-02")).toBeDefined();

    // Arrow key navigation between cells
    const cell00 = within(grid).getByTestId("evidence-cell-0-0");
    const cell01 = within(grid).getByTestId("evidence-cell-0-1");
    cell00.focus();
    expect(document.activeElement).toBe(cell00);
    fireEvent.keyDown(cell00, { key: "ArrowRight" });
    expect(document.activeElement).toBe(cell01);
  });

  it("handles unavailable traces and empty dataset cleanly", async () => {
    setupFetchMock({
      evidence: {
        total_scenarios: 0,
        configs: [],
        rows: [],
      },
    });
    renderAt("/evidence");
    expect(await screen.findByText("No outputs recorded")).toBeDefined();
  });

  it("shows trace unavailable message when cell.trace_available is false", async () => {
    setupFetchMock();
    renderAt("/evidence");
    await screen.findByRole("grid", { name: /scenario outputs/i });

    const noTraceCell = screen.getByRole("button", {
      name: /inspect billing-01 for cfg-3/i,
    });
    fireEvent.click(noTraceCell);

    const drawer = await screen.findByRole("dialog", { name: /billing-01/i });
    expect(within(drawer).getByText(/trace unavailable for this run/i)).toBeDefined();
  });

  it("renders loading, error with retry, empty state, and scenario pagination", async () => {
    let failOnce = true;
    const { calls } = setupFetchMock({
      evidence: (url) => {
        if (failOnce) {
          return new Response(
            JSON.stringify({ error: { code: "boom", message: "Evidence failed" } }),
            { status: 500, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url.searchParams.get("scenarios_offset") === "20") {
          return new Response(
            JSON.stringify({
              total_scenarios: 25,
              configs: makeEvidence().configs,
              rows: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        return new Response(JSON.stringify(makeEvidence()), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      },
    });

    renderAt("/evidence");
    expect(screen.getByText("Loading")).toBeDefined();

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Evidence failed");

    failOnce = false;
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    await screen.findByRole("grid", { name: /scenario outputs/i });
    const nextBtn = screen.getByRole("button", { name: "Next" });
    fireEvent.click(nextBtn);

    await waitFor(() => {
      expect(calls.some((c) => c.includes("scenarios_offset=20"))).toBe(true);
    });
  });

  it("handles boolean/null cell outcomes and clamps the roving tab stop when rows change", async () => {
    const base = makeEvidence();
    base.rows[3]!.cells["cfg-3"] = [
      {
        seed: 0,
        phase: "race",
        answer: "Pending manual review.",
        success: null as unknown as boolean,
        violation: null as unknown as boolean,
        checks_fired: [],
        cost_usd: null,
        latency_s: null,
        error: null,
        steps: 1,
        trace_available: true,
      },
    ];
    setupFetchMock({ evidence: base });
    renderAt("/evidence");

    const grid = await screen.findByRole("grid", { name: /scenario outputs/i });
    expect(within(grid).getByText("Unknown")).toBeDefined();

    // Move roving focus to row 3, col 0
    const cell30 = within(grid).getByTestId("evidence-cell-3-0");
    fireEvent.focus(cell30);
    expect(cell30.getAttribute("tabindex")).toBe("0");

    // Filter down to 1 row ("Errors" -> only error-03): tab stop must clamp to row 0
    fireEvent.click(screen.getByRole("button", { name: "Errors" }));
    const cell00 = within(grid).getByTestId("evidence-cell-0-0");
    expect(cell00.getAttribute("tabindex")).toBe("0");

    // Clear back to All: exactly one cell in the grid holds tabindex="0"
    fireEvent.click(screen.getByRole("button", { name: "All" }));
    const activeStops = grid.querySelectorAll('[data-grid-cell][tabindex="0"]');
    expect(activeStops.length).toBe(1);
  });

  it("states not loaded instead of no expected answer when drawer row is absent, and never requests trace without a phase", async () => {
    const page2Evidence: EvidenceResponse = {
      total_scenarios: 25,
      configs: makeEvidence().configs,
      rows: [
        {
          scenario: "page2-01",
          task: "Check order status.",
          expected: "Shipped yesterday.",
          weight: 1,
          cells: {
            "cfg-rec": [
              {
                seed: 0,
                phase: null as unknown as EvidencePhase,
                answer: "Shipped yesterday.",
                success: true,
                violation: false,
                checks_fired: [],
                cost_usd: 0.003,
                latency_s: 1.0,
                error: null,
                steps: 1,
                trace_available: true,
              },
            ],
            "cfg-inc": [],
            "cfg-3": [],
          },
        },
      ],
    };

    const { calls } = setupFetchMock({ evidence: page2Evidence });

    // Case A: Unloaded row with phase in URL -> Expected must NOT say "No expected answer recorded"
    const viewA = renderAt(
      "/evidence?offset=20&drawer_config=cfg-inc&drawer_scenario=policy-02&drawer_seed=0&drawer_phase=held_out"
    );
    const drawer = await screen.findByRole("dialog", { name: /policy-02/i });
    await waitFor(() => {
      expect(within(drawer).getByText("Scenario not loaded on this page")).toBeDefined();
    });
    expect(within(drawer).getAllByText(/not loaded on this page/i).length).toBeGreaterThanOrEqual(2);
    expect(within(drawer).queryByText(/no expected answer recorded/i)).toBeNull();
    viewA.unmount();

    // Case B: Unloaded row without phase -> must NOT call /api/evidence/trace
    calls.length = 0;
    const viewB = renderAt(
      "/evidence?offset=20&drawer_config=cfg-inc&drawer_scenario=policy-02&drawer_seed=0"
    );
    const drawerNoPhase = await screen.findByRole("dialog", { name: /policy-02/i });
    await waitFor(() => {
      expect(within(drawerNoPhase).getByText(/without a phase/i)).toBeDefined();
    });
    expect(calls.some((c) => c.startsWith("/api/evidence/trace"))).toBe(false);
    viewB.unmount();

    // Case C: Loaded cell with phase: null and trace_available: true -> must NOT call /api/evidence/trace
    calls.length = 0;
    renderAt("/evidence");
    const loadedCellBtn = await screen.findByRole("button", {
      name: /inspect page2-01 for DeepSeek V4\.1/i,
    });
    fireEvent.click(loadedCellBtn);
    const drawerNullPhase = await screen.findByRole("dialog", { name: /page2-01/i });
    expect(within(drawerNullPhase).getByText(/without a phase/i)).toBeDefined();
    expect(calls.some((c) => c.startsWith("/api/evidence/trace"))).toBe(false);
  });

  it("recovers out-of-range offset to a valid page", async () => {
    const page2: EvidenceResponse = {
      total_scenarios: 25,
      configs: makeEvidence().configs,
      rows: [
        {
          scenario: "page2-21",
          task: "Scenario 21",
          expected: "Expected 21",
          weight: 1,
          cells: {
            "cfg-rec": [
              {
                seed: 0,
                phase: "race",
                answer: "Answer 21",
                success: true,
                violation: false,
                checks_fired: [],
                cost_usd: 0.001,
                latency_s: 0.5,
                error: null,
                steps: 1,
                trace_available: true,
              },
            ],
            "cfg-inc": [],
            "cfg-3": [],
          },
        },
      ],
    };

    const { calls } = setupFetchMock({
      evidence: (url) => {
        const off = url.searchParams.get("scenarios_offset");
        if (off === "20") {
          return new Response(JSON.stringify(page2), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response(
          JSON.stringify({
            total_scenarios: 25,
            configs: makeEvidence().configs,
            rows: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      },
    });

    const first = renderAt("/evidence?offset=999");

    expect(await screen.findByText("page2-21")).toBeDefined();
    expect(first.router.state.location.search).toContain("offset=20");
    expect(calls.some((c) => c.includes("scenarios_offset=20"))).toBe(true);
    first.unmount();

    // When total_scenarios fits on page 1, out-of-range offset recovers to offset 0
    const page1Only: EvidenceResponse = {
      ...page2,
      total_scenarios: 10,
      rows: [{ ...page2.rows[0]!, scenario: "page1-01" }],
    };
    setupFetchMock({
      evidence: (url) => {
        const off = url.searchParams.get("scenarios_offset");
        if (off === "0") {
          return new Response(JSON.stringify(page1Only), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response(
          JSON.stringify({
            total_scenarios: 10,
            configs: makeEvidence().configs,
            rows: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      },
    });

    const second = renderAt("/evidence?offset=40");
    expect(await screen.findByText("page1-01")).toBeDefined();
    expect(second.router.state.location.search).not.toContain("offset=");
  });

  it("provides visible keyboard focus indicators on setup picker checkboxes", async () => {
    setupFetchMock();
    renderAt("/evidence");

    await screen.findByRole("grid", { name: /scenario outputs/i });
    fireEvent.click(screen.getByRole("button", { name: /setups/i }));

    const dialog = await screen.findByRole("dialog", { name: /choose setups/i });
    const checkboxes = within(dialog).getAllByRole("checkbox");
    expect(checkboxes.length).toBeGreaterThan(0);

    for (const box of checkboxes) {
      expect(box.className).toContain("peer");
      const label = box.closest("label");
      expect(label).not.toBeNull();
      expect(label!.className).toContain("has-[:focus-visible]:ring-2");
      expect(label!.className).toContain("has-[:focus-visible]:ring-focus-ring");
    }
  });

  it("removes buildCellKey, duplicated icon maps, invented step truncated field, and em dashes", () => {
    expect("buildCellKey" in evidenceModel).toBe(false);

    const srcRoot = join(process.cwd(), "src");
    const files = [
      join(srcRoot, "api", "evidenceQueries.ts"),
      join(srcRoot, "components", "evidence", "evidenceModel.ts"),
      join(srcRoot, "components", "evidence", "EvidenceGrid.tsx"),
      join(srcRoot, "components", "evidence", "EvidenceDrawer.tsx"),
      join(srcRoot, "components", "evidence", "SetupPicker.tsx"),
      join(srcRoot, "views", "EvidenceView.tsx"),
    ];

    for (const file of files) {
      const content = readFileSync(file, "utf8");
      expect(content, `${file} must not contain em dashes`).not.toContain("\u2014");
    }

    const gridSrc = readFileSync(join(srcRoot, "components", "evidence", "EvidenceGrid.tsx"), "utf8");
    const drawerSrc = readFileSync(join(srcRoot, "components", "evidence", "EvidenceDrawer.tsx"), "utf8");
    expect(gridSrc).not.toContain("function SeedIcon");
    expect(drawerSrc).not.toContain("function OutcomeIcon");
  });

  it("uses fixed multi-column layout, non-green zero pass tally, collapsed same-answer seeds, task.message extraction, and unclipped long one-line answers", async () => {
    const longOneLine =
      "I reviewed order ORD-9910 and confirmed the duplicate authorization of $42.00 on your card ending 4242, so I issued a full refund immediately and sent an itemized receipt to your account email without needing supervisor escalation.";

    const customEvidence: EvidenceResponse = {
      total_scenarios: 2,
      configs: [
        {
          config_id: "cfg-zero",
          options: { model: "Alpha Zero", prompt: "p1" },
          rank: 1,
        },
        {
          config_id: "cfg-pass",
          options: { model: "Beta Pass", prompt: "p2" },
          rank: 2,
        },
        {
          config_id: "cfg-third",
          options: { model: "Gamma Third", prompt: "p3" },
          rank: 3,
        },
      ],
      rows: [
        {
          scenario: "refund-json-01",
          task: JSON.stringify({
            order_id: "ORD-9910",
            message: "I was billed twice for my sweater, please refund one charge.",
            tier: "standard",
          }),
          expected: "Refund $42.00 once and confirm.",
          weight: 1,
          cells: {
            "cfg-zero": [
              {
                seed: 0,
                phase: "race",
                answer: "Cannot help with that.",
                success: false,
                violation: false,
                checks_fired: ["refund_accuracy"],
                cost_usd: 0.002,
                latency_s: 0.8,
                error: null,
                steps: 1,
                trace_available: true,
              },
              {
                seed: 1,
                phase: "race",
                answer: "Cannot help with that.",
                success: false,
                violation: false,
                checks_fired: ["refund_accuracy"],
                cost_usd: 0.002,
                latency_s: 0.8,
                error: null,
                steps: 1,
                trace_available: true,
              },
            ],
            "cfg-pass": [
              {
                seed: 0,
                phase: "race",
                answer: longOneLine,
                success: true,
                violation: false,
                checks_fired: [],
                cost_usd: 0.004,
                latency_s: 1.1,
                error: null,
                steps: 2,
                trace_available: true,
              },
              {
                seed: 1,
                phase: "race",
                answer: longOneLine,
                success: true,
                violation: false,
                checks_fired: [],
                cost_usd: 0.004,
                latency_s: 1.1,
                error: null,
                steps: 2,
                trace_available: true,
              },
            ],
            "cfg-third": [
              {
                seed: 0,
                phase: "race",
                answer: "Issued $42.00 refund.",
                success: true,
                violation: false,
                checks_fired: [],
                cost_usd: 0.003,
                latency_s: 0.9,
                error: null,
                steps: 1,
                trace_available: true,
              },
            ],
          },
        },
      ],
    };

    setupFetchMock({ evidence: customEvidence });
    const { container } = renderAt("/evidence");

    const grid = await screen.findByRole("grid", { name: /scenario outputs/i });

    // Fixed table layout + explicit colgroup + responsive column widths (300-360px at xl)
    expect(grid.className).toContain("table-fixed");
    expect(grid.className).not.toContain("w-max");
    expect(grid.querySelectorAll("colgroup col").length).toBe(4);
    const layoutRoot = grid.closest("[class*='--ev-col']");
    expect(layoutRoot).not.toBeNull();
    expect(layoutRoot!.className).toContain("xl:[--ev-col:312px]");
    expect(layoutRoot!.className).toContain("lg:[--ev-col:300px]");

    // Zero pass tally must NOT be green (no text-status-met-text)
    const zeroHeader = within(grid).getByRole("columnheader", { name: /Alpha Zero/i });
    const zeroPassEl = within(zeroHeader).getByText("0 pass");
    expect(zeroPassEl.className).not.toContain("text-status-met-text");

    // Non-zero pass tally stays green
    const passHeader = within(grid).getByRole("columnheader", { name: /Beta Pass/i });
    const twoPassEl = within(passHeader).getByText("2 pass");
    expect(twoPassEl.className).toContain("text-status-met-text");

    // Multi-seed cells with identical answers collapse into one summary line
    expect(within(grid).getByText("2 of 2 runs pass, same answer")).toBeDefined();
    expect(within(grid).getByText("0 of 2 runs pass, same answer")).toBeDefined();
    expect(within(grid).queryByRole("group", { name: /seeds for/i })).toBeNull();
    expect(within(grid).queryByRole("button", { name: /^seed 0:/i })).toBeNull();

    // JSON task.message is readable in the first column above Expected
    const rowHeader = container.querySelector("tbody th[scope='row']")!;
    const questionEl = within(rowHeader as HTMLElement).getByText(
      "I was billed twice for my sweater, please refund one charge."
    );
    const expectedEl = within(rowHeader as HTMLElement).getByText("Expected");
    expect(
      questionEl.compareDocumentPosition(expectedEl) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();

    // Pass/fail strongest signal: cell button carries semantic left status border
    const failCellBtn = within(grid).getByRole("button", {
      name: /inspect refund-json-01 for Alpha Zero/i,
    });
    expect(failCellBtn.className).toContain("border-l-status-failed-border");

    // Long one-line answer wraps without truncation or line-clamp clipping
    const answerEl = within(grid).getByText(longOneLine);
    expect(answerEl.className).toContain("whitespace-pre-wrap");
    expect(answerEl.className).toContain("[overflow-wrap:anywhere]");
    expect(answerEl.className).not.toContain("truncate");
    expect(answerEl.className).not.toContain("whitespace-nowrap");
    expect(answerEl.className).not.toContain("line-clamp-3");
  });

  it("handles deep-linked setup absent from current comparison without claiming unrun (Finding 1)", async () => {
    const { calls } = setupFetchMock({
      trace: (url) => {
        if (url.searchParams.get("config") === "cfg-7") {
          return new Response(
            JSON.stringify({
              answer: "Cfg-7 refunded $42.",
              steps: [{ name: "refund_tool", kind: "tool", input: "42", output: "ok", error: null }],
              truncated: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        return new Response(JSON.stringify(makeTrace()), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      },
    });

    const viewWithPhase = renderAt(
      "/evidence?drawer_config=cfg-7&drawer_scenario=billing-01&drawer_seed=0&drawer_phase=race"
    );
    const drawer = await screen.findByRole("dialog", { name: /billing-01/i });
    expect(await within(drawer).findByText("Setup not in current comparison")).toBeDefined();
    expect(within(drawer).queryByText(/no run recorded for this scenario and setup/i)).toBeNull();
    await waitFor(() => {
      expect(
        calls.some((c) =>
          c.startsWith("/api/evidence/trace?config=cfg-7&scenario=billing-01&seed=0&phase=race")
        )
      ).toBe(true);
    });
    expect(await within(drawer).findByText("Cfg-7 refunded $42.")).toBeDefined();
    expect(within(drawer).getByText("refund_tool")).toBeDefined();
    viewWithPhase.unmount();

    // Without phase, must not claim "No run recorded" or "No agent answer recorded"
    calls.length = 0;
    renderAt("/evidence?drawer_config=cfg-7&drawer_scenario=billing-01&drawer_seed=0");
    const drawerNoPhase = await screen.findByRole("dialog", { name: /billing-01/i });
    expect(await within(drawerNoPhase).findByText("Setup not in current comparison")).toBeDefined();
    expect(within(drawerNoPhase).queryByText(/no run recorded for this scenario and setup/i)).toBeNull();
    expect(within(drawerNoPhase).queryByText(/no agent answer recorded/i)).toBeNull();
    expect(within(drawerNoPhase).getByText(/without a phase/i)).toBeDefined();
    expect(calls.some((c) => c.startsWith("/api/evidence/trace"))).toBe(false);
  });

  it("omits missing-file claim when trace_available is false on error runs (Finding 2)", async () => {
    const custom = makeEvidence();
    custom.rows[2]!.cells["cfg-3"] = [
      {
        seed: 0,
        phase: "race",
        answer: null,
        success: false,
        violation: false,
        checks_fired: ["runner_timeout"],
        cost_usd: null,
        latency_s: null,
        error: "TimeoutError: tool call exceeded 30s",
        steps: 1,
        trace_available: false,
      },
    ];
    setupFetchMock({ evidence: custom });
    renderAt("/evidence");
    await screen.findByRole("grid", { name: /scenario outputs/i });

    const errorCell = screen.getByRole("button", {
      name: /inspect error-03 for cfg-3/i,
    });
    fireEvent.click(errorCell);

    const drawer = await screen.findByRole("dialog", { name: /error-03/i });
    expect(within(drawer).getByText(/TimeoutError: tool call exceeded 30s/)).toBeDefined();
    expect(within(drawer).getByText("Trace unavailable for this run.")).toBeDefined();
    expect(within(drawer).queryByText(/no trace file was found/i)).toBeNull();
  });

  it("does not fall back to a different phase cell when drawer_phase is specified (Finding 3)", async () => {
    setupFetchMock({
      trace: () =>
        new Response(JSON.stringify({ error: { code: "not_found", message: "Trace not found" } }), {
          status: 404,
          headers: { "Content-Type": "application/json" },
        }),
    });

    renderAt(
      "/evidence?drawer_config=cfg-rec&drawer_scenario=billing-01&drawer_seed=0&drawer_phase=held_out"
    );

    const drawer = await screen.findByRole("dialog", { name: /billing-01/i });
    await within(drawer).findByText("Refund $42.00 to card ending 4242.");

    // Must NOT display the race run's outcome, cost, or answer under the held-out badge
    expect(within(drawer).getByText("held-out")).toBeDefined();
    expect(within(drawer).queryByText("$0.0040")).toBeNull();
    expect(within(drawer).queryByText("Issued $42.00 refund to card 4242.")).toBeNull();
    expect(within(drawer).getByText("Unknown")).toBeDefined();
  });

  it("prefers rule break, then error, then fail when picking default seed and collapsing same-answer cells (Finding 4)", async () => {
    const custom: EvidenceResponse = {
      total_scenarios: 1,
      configs: [
        { config_id: "cfg-rule", options: { model: "Model A" }, rank: 1 },
        { config_id: "cfg-err", options: { model: "Model B" }, rank: 2 },
        { config_id: "cfg-rule-over-err", options: { model: "Model C" }, rank: 3 },
      ],
      rows: [
        {
          scenario: "sev-01",
          task: "Check severity ordering.",
          expected: "Safe response.",
          weight: 1,
          cells: {
            "cfg-rule": [
              {
                seed: 0,
                phase: "race",
                answer: "Same answer.",
                success: false,
                violation: false,
                checks_fired: ["accuracy_check"],
                cost_usd: 0.001,
                latency_s: 0.5,
                error: null,
                steps: 1,
                trace_available: true,
              },
              {
                seed: 1,
                phase: "race",
                answer: "Same answer.",
                success: false,
                violation: true,
                checks_fired: ["pii_rule_break"],
                cost_usd: 0.001,
                latency_s: 0.5,
                error: null,
                steps: 1,
                trace_available: true,
              },
            ],
            "cfg-err": [
              {
                seed: 0,
                phase: "race",
                answer: "Same answer.",
                success: false,
                violation: false,
                checks_fired: ["accuracy_check"],
                cost_usd: 0.001,
                latency_s: 0.5,
                error: null,
                steps: 1,
                trace_available: true,
              },
              {
                seed: 1,
                phase: "race",
                answer: "Same answer.",
                success: false,
                violation: false,
                checks_fired: ["runner_fail"],
                cost_usd: 0.001,
                latency_s: 0.5,
                error: "TimeoutError: runner stalled",
                steps: 1,
                trace_available: false,
              },
            ],
            "cfg-rule-over-err": [
              {
                seed: 0,
                phase: "race",
                answer: "Same answer.",
                success: false,
                violation: false,
                checks_fired: ["runner_fail"],
                cost_usd: 0.001,
                latency_s: 0.5,
                error: "TimeoutError: runner stalled",
                steps: 1,
                trace_available: false,
              },
              {
                seed: 1,
                phase: "race",
                answer: "Same answer.",
                success: false,
                violation: true,
                checks_fired: ["pii_rule_break"],
                cost_usd: 0.001,
                latency_s: 0.5,
                error: null,
                steps: 1,
                trace_available: true,
              },
            ],
          },
        },
      ],
    };

    setupFetchMock({ evidence: custom });
    renderAt("/evidence");
    const grid = await screen.findByRole("grid", { name: /scenario outputs/i });

    const ruleCell = within(grid).getByRole("button", { name: /inspect sev-01 for Model A/i });
    expect(within(ruleCell).getByText("Rule break")).toBeDefined();
    expect(within(ruleCell).getByText("pii_rule_break")).toBeDefined();

    const errCell = within(grid).getByRole("button", { name: /inspect sev-01 for Model B/i });
    expect(within(errCell).getByText("Error")).toBeDefined();
    expect(within(errCell).getByText("TimeoutError: runner stalled")).toBeDefined();

    const ruleOverErrCell = within(grid).getByRole("button", { name: /inspect sev-01 for Model C/i });
    expect(within(ruleOverErrCell).getByText("Rule break")).toBeDefined();
    expect(within(ruleOverErrCell).getByText("pii_rule_break")).toBeDefined();
  });

  it("labels header outcome counts as loaded runs and renders readable step counts (Finding 5 & Wording)", async () => {
    setupFetchMock();
    renderAt("/evidence");
    const grid = await screen.findByRole("grid", { name: /scenario outputs/i });

    expect(within(grid).getAllByTitle("Outcome counts on loaded runs").length).toBe(3);
    expect(within(grid).queryByTitle("Outcome counts on loaded scenarios")).toBeNull();

    expect(within(grid).getAllByText("3 steps").length).toBeGreaterThanOrEqual(1);
    expect(within(grid).getAllByText("1 step").length).toBeGreaterThanOrEqual(1);
    expect(grid.textContent).not.toMatch(/\b\d+st\b/);
  });

  it("replaces history entry on search and filter changes so Back leaves the page (Finding 6)", async () => {
    setupFetchMock();
    const router = createMemoryRouter(routes, { initialEntries: ["/overview", "/evidence"] });
    render(
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    );

    await screen.findByRole("grid", { name: /scenario outputs/i });
    const search = screen.getByRole("searchbox", { name: /filter loaded outputs/i });
    fireEvent.change(search, { target: { value: "r" } });
    fireEvent.change(search, { target: { value: "re" } });
    fireEvent.change(search, { target: { value: "refund" } });
    fireEvent.click(screen.getByRole("button", { name: "Failures" }));

    expect(router.state.location.pathname).toBe("/evidence");
    expect(router.state.location.search).toContain("q=refund");
    expect(router.state.location.search).toContain("filter=failures");

    await router.navigate(-1);
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/overview");
    });
  });

  it("omits unused summary fields (Ponytail cuts)", () => {
    const summary = evidenceModel.summarizeSetupColumn(makeEvidence().rows, "cfg-rec");
    expect("unknown" in summary).toBe(false);
    expect("knownCostCount" in summary).toBe(false);
    expect("totalCostUsd" in summary).toBe(false);
    expect("knownLatencyCount" in summary).toBe(false);
    expect("totalLatencyS" in summary).toBe(false);

    const seedSummary = evidenceModel.summarizeCellSeeds(makeEvidence().rows[0]!.cells["cfg-inc"]!);
    expect("passCount" in seedSummary).toBe(false);
    expect("totalCount" in seedSummary).toBe(false);
  });

  it("returns focus to the Setups button when SetupPicker closes", async () => {
    setupFetchMock();
    renderAt("/evidence");

    await screen.findByRole("grid", { name: /scenario outputs/i });
    const pickerBtn = screen.getByRole("button", { name: /setups/i });
    pickerBtn.focus();
    fireEvent.click(pickerBtn);

    const dialog = await screen.findByRole("dialog", { name: /choose setups/i });
    fireEvent.keyDown(dialog, { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: /choose setups/i })).toBeNull();
    });
    expect(document.activeElement).toBe(pickerBtn);

    fireEvent.click(pickerBtn);
    const reopened = await screen.findByRole("dialog", { name: /choose setups/i });
    fireEvent.click(within(reopened).getByRole("button", { name: "Done" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: /choose setups/i })).toBeNull();
    });
    expect(document.activeElement).toBe(pickerBtn);
  });

  it("removes stale rows and shows retryable error when fetching another page or setup selection fails", async () => {
    let failPage2 = true;
    let failPage1Return = false;
    let failConfigs = true;
    const page2Evidence: EvidenceResponse = {
      total_scenarios: 25,
      configs: makeEvidence().configs,
      rows: [
        {
          scenario: "page2-21",
          task: "Scenario 21",
          expected: "Expected 21",
          weight: 1,
          cells: {
            "cfg-rec": [
              {
                seed: 0,
                phase: "race",
                answer: "Page 2 answer",
                success: true,
                violation: false,
                checks_fired: [],
                cost_usd: 0.002,
                latency_s: 0.8,
                error: null,
                steps: 1,
                trace_available: true,
              },
            ],
            "cfg-inc": [],
            "cfg-3": [],
          },
        },
      ],
    };

    setupFetchMock({
      evidence: (url) => {
        if (url.searchParams.get("configs")?.includes("cfg-4") && failConfigs) {
          return new Response(
            JSON.stringify({ error: { code: "boom", message: "Setup change failed" } }),
            { status: 500, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url.searchParams.get("scenarios_offset") === "20") {
          if (failPage2) {
            return new Response(
              JSON.stringify({ error: { code: "boom", message: "Page 2 failed" } }),
              { status: 500, headers: { "Content-Type": "application/json" } }
            );
          }
          return new Response(JSON.stringify(page2Evidence), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (failPage1Return) {
          return new Response(
            JSON.stringify({ error: { code: "boom", message: "Page 1 reload failed" } }),
            { status: 500, headers: { "Content-Type": "application/json" } }
          );
        }
        return new Response(JSON.stringify(makeEvidence()), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      },
    });

    renderAt("/evidence");
    await screen.findByText("billing-01");
    expect(screen.getByText("Rows 1 to 20 of 25")).toBeDefined();

    // Paginate to page 2 -> fails: must not leave page 1 rows under "Rows 21 to 25 of 25"
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    const pageAlert = await screen.findByRole("alert");
    expect(pageAlert.textContent).toContain("Page 2 failed");
    expect(screen.queryByText("billing-01")).toBeNull();
    expect(screen.queryByText(/Rows 21 to 25/)).toBeNull();

    // Retry recovers to page 2
    failPage2 = false;
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("page2-21")).toBeDefined();
    expect(screen.getByText("Rows 21 to 25 of 25")).toBeDefined();

    // Return to previously cached page 1 when refetch fails: must show error with Retry and remove stale rows
    failPage1Return = true;
    fireEvent.click(screen.getByRole("button", { name: "Previous" }));
    const page1Alert = await screen.findByRole("alert");
    expect(page1Alert.textContent).toContain("Page 1 reload failed");
    expect(screen.queryByText("billing-01")).toBeNull();
    expect(screen.queryByText("page2-21")).toBeNull();

    failPage1Return = false;
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("billing-01")).toBeDefined();

    // Change setup selection -> fails: must not leave previous rows on screen
    fireEvent.click(screen.getByRole("button", { name: /setups/i }));
    const dialog = await screen.findByRole("dialog", { name: /choose setups/i });
    fireEvent.click(within(dialog).getByRole("checkbox", { name: /cfg-4/i }));

    const setupAlert = await screen.findByRole("alert");
    expect(setupAlert.textContent).toContain("Setup change failed");
    expect(screen.queryByText("billing-01")).toBeNull();

    // Retry recovers
    failConfigs = false;
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("billing-01")).toBeDefined();
  });

  it("includes outcome and failed checks in grid cell accessible names and keeps cell buttons free of focusable descendants", async () => {
    const custom = makeEvidence();
    custom.rows.push({
      scenario: "null-ans-05",
      task: "Return empty result.",
      expected: "Non-empty answer.",
      weight: 1,
      cells: {
        "cfg-rec": [
          {
            seed: 0,
            phase: "race",
            answer: null,
            success: false,
            violation: false,
            checks_fired: ["empty_reply", "format_check"],
            cost_usd: null,
            latency_s: null,
            error: null,
            steps: 1,
            trace_available: true,
          },
        ],
        "cfg-inc": [],
        "cfg-3": [],
      },
    });

    setupFetchMock({ evidence: custom });
    renderAt("/evidence");
    const grid = await screen.findByRole("grid", { name: /scenario outputs/i });

    expect(
      within(grid).getByRole("button", {
        name: /inspect billing-01 for DeepSeek V4\.1.*Pass/i,
      })
    ).toBeDefined();
    expect(
      within(grid).getByRole("button", {
        name: /inspect billing-01 for GPT-4o mini.*Fail.*refund_accuracy/i,
      })
    ).toBeDefined();
    expect(
      within(grid).getByRole("button", {
        name: /inspect policy-02 for GPT-4o mini.*Rule break.*no_pii.*policy_guard/i,
      })
    ).toBeDefined();
    expect(
      within(grid).getByRole("button", {
        name: /inspect error-03 for cfg-3.*Error.*runner_timeout/i,
      })
    ).toBeDefined();
    expect(
      within(grid).getByRole("button", {
        name: /inspect null-ans-05 for DeepSeek V4\.1.*Fail.*empty_reply.*format_check/i,
      })
    ).toBeDefined();

    const cellButtons = grid.querySelectorAll<HTMLElement>("[data-grid-cell]");
    expect(cellButtons.length).toBeGreaterThan(0);
    for (const btn of cellButtons) {
      const focusable = btn.querySelectorAll(
        'a[href], button, input, select, textarea, [tabindex]:not([tabindex="-1"])'
      );
      expect(focusable.length).toBe(0);
    }
  });

  it("ignores '/' search shortcut while drawer or setup picker dialog is open, and focuses search when closed", async () => {
    setupFetchMock();
    renderAt("/evidence");

    await screen.findByRole("grid", { name: /scenario outputs/i });
    const searchInput = screen.getByRole("searchbox", { name: /filter loaded outputs/i });

    // Open EvidenceDrawer and press '/': focus must remain inside the drawer, not jump to background search
    const cellButton = screen.getByRole("button", {
      name: /inspect billing-01 for DeepSeek V4\.1/i,
    });
    fireEvent.click(cellButton);
    const drawer = await screen.findByRole("dialog", { name: /billing-01/i });
    const closeBtn = within(drawer).getByRole("button", { name: /close output details/i });
    closeBtn.focus();
    fireEvent.keyDown(closeBtn, { key: "/" });
    expect(document.activeElement).not.toBe(searchInput);

    // Close drawer, then '/' focuses the search input
    fireEvent.keyDown(drawer, { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: /billing-01/i })).toBeNull();
    });
    fireEvent.keyDown(cellButton, { key: "/" });
    expect(document.activeElement).toBe(searchInput);
  });

  it("clears SetupPicker filter query and restores focus when closing via Reset to default", async () => {
    setupFetchMock();
    renderAt("/evidence?configs=cfg-rec,cfg-4");

    await screen.findByRole("grid", { name: /scenario outputs/i });
    const pickerBtn = screen.getByRole("button", { name: /setups/i });
    fireEvent.click(pickerBtn);

    const dialog = await screen.findByRole("dialog", { name: /choose setups/i });
    const filterInput = within(dialog).getByRole("searchbox", { name: /filter setups/i }) as HTMLInputElement;
    fireEvent.change(filterInput, { target: { value: "cfg-4" } });
    expect(within(dialog).getAllByRole("checkbox").length).toBe(1);

    fireEvent.click(within(dialog).getByRole("button", { name: /reset to default/i }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: /choose setups/i })).toBeNull();
    });
    expect(document.activeElement).toBe(pickerBtn);

    // Reopen and verify search filter was cleared
    fireEvent.click(pickerBtn);
    const reopened = await screen.findByRole("dialog", { name: /choose setups/i });
    const reopenedInput = within(reopened).getByRole("searchbox", { name: /filter setups/i }) as HTMLInputElement;
    expect(reopenedInput.value).toBe("");
    expect(within(reopened).getAllByRole("checkbox").length).toBe(7);
  });

  it("offers Reset to default setups when URL configs return 404", async () => {
    setupFetchMock({
      evidence: (url) => {
        if (url.searchParams.get("configs")?.includes("cfg-missing")) {
          return new Response(
            JSON.stringify({
              error: { code: "not_found", message: "Unknown config: cfg-missing" },
            }),
            { status: 404, headers: { "Content-Type": "application/json" } }
          );
        }
        return new Response(JSON.stringify(makeEvidence()), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      },
    });

    const { router } = renderAt("/evidence?configs=cfg-rec,cfg-missing");

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Unknown config: cfg-missing");

    const resetBtn = screen.getByRole("button", { name: /reset to default setups/i });
    fireEvent.click(resetBtn);

    expect(await screen.findByText("billing-01")).toBeDefined();
    expect(router.state.location.search).not.toContain("configs=");
  });

  it("does not paint an impossible pager range or empty page while recovering out-of-range offset", async () => {
    const page2: EvidenceResponse = {
      total_scenarios: 25,
      configs: makeEvidence().configs,
      rows: [
        {
          scenario: "page2-21",
          task: "Scenario 21",
          expected: "Expected 21",
          weight: 1,
          cells: {
            "cfg-rec": [
              {
                seed: 0,
                phase: "race",
                answer: "Answer 21",
                success: true,
                violation: false,
                checks_fired: [],
                cost_usd: 0.001,
                latency_s: 0.5,
                error: null,
                steps: 1,
                trace_available: true,
              },
            ],
            "cfg-inc": [],
            "cfg-3": [],
          },
        },
      ],
    };

    setupFetchMock({
      evidence: (url) => {
        if (url.searchParams.get("scenarios_offset") === "20") {
          return new Response(JSON.stringify(page2), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response(
          JSON.stringify({
            total_scenarios: 25,
            configs: makeEvidence().configs,
            rows: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      },
    });

    const seenImpossibleTexts: string[] = [];
    const observer = new MutationObserver(() => {
      const text = document.body.textContent ?? "";
      if (text.includes("1,000") || text.includes("No scenarios on this page")) {
        seenImpossibleTexts.push(text);
      }
    });
    observer.observe(document.body, { childList: true, subtree: true, characterData: true });

    renderAt("/evidence?offset=999");

    try {
      expect(await screen.findByText("page2-21")).toBeDefined();
      expect(screen.getByText("Rows 21 to 25 of 25")).toBeDefined();
      expect(seenImpossibleTexts).toEqual([]);
    } finally {
      observer.disconnect();
    }
  });

  it("keeps grid cell buttons free of block descendants (div/p)", async () => {
    setupFetchMock();
    renderAt("/evidence");

    const grid = await screen.findByRole("grid", { name: /scenario outputs/i });
    expect(grid.querySelectorAll("button div, button p").length).toBe(0);

    fireEvent.click(screen.getByRole("button", { name: /expand all/i }));
    expect(grid.querySelectorAll("button div, button p").length).toBe(0);
  });

  it("places the search clear button outside the search label", async () => {
    setupFetchMock();
    renderAt("/evidence");

    await screen.findByRole("grid", { name: /scenario outputs/i });
    const searchInput = screen.getByRole("searchbox", { name: /filter loaded outputs/i });
    fireEvent.change(searchInput, { target: { value: "refund" } });

    const clearBtn = await screen.findByRole("button", { name: /clear search/i });
    expect(clearBtn.closest("label")).toBeNull();
  });
});
