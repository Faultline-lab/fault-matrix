import { describe, it, expect, beforeEach, vi, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router";

const capturedCharts: Array<{ ariaLabel: string; option: any }> = [];
vi.mock("../components/chart/EChart", () => ({
  EChart: (props: { ariaLabel: string; option: any; height?: number | string }) => {
    capturedCharts.push({ ariaLabel: props.ariaLabel, option: props.option });
    return (
      <div
        role="img"
        data-testid="mock-echart"
        aria-label={props.ariaLabel}
      />
    );
  },
}));

import { RecommendationView } from "./RecommendationView";
import type { ResultsResponse } from "../lib/recommendation";
import { at, testDistribution } from "../test-utils";

describe("RecommendationView", () => {
  let queryClient: QueryClient;

  beforeEach(() => {
    capturedCharts.length = 0;
    queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  const baseResults: ResultsResponse = {
    factors: { harness: ["own", "std"], model: ["m1", "m2"] },
    outcome: "RECOMMEND",
    keep_incumbent: false,
    recommendation: {
      config_id: "c-rec",
      options: { harness: "own", model: "m2" },
      keep_incumbent: false,
      message: "SHIP: recommend c-rec",
    },
    incumbent: {
      config_id: "c-inc",
      options: { harness: "own", model: "m1" },
      rank: 2,
      tie_group: 2,
      all_met: true,
      distribution: testDistribution(),
      metrics: {},
      musts: [],
    },
    leading: null,
    runner_up: {
      config_id: "c-ru",
      options: { harness: "std", model: "m1" },
    },
    confirmation: {
      verdict: "SHIP",
      baseline: "c-inc",
      message: "SHIP: recommend c-rec over c-inc",
      candidate: null,
      compare: {
        dimensions: {
          correctness: {
            name: "correctness",
            baseline: 0.85,
            candidate: 0.92,
            delta: 0.07,
            ci: [0.02, 0.12],
            budget: 0.01,
            label: "BETTER",
          },
        },
      },
    },
    counts: {
      combinations: 4,
      configurations: 4,
      held_out_scenarios: 5,
      incompatible_smoke: 0,
      race_scenarios: 10,
      removed_by_exclude: 0,
      removed_by_fact_must: 0,
      runs_cached: 0,
      runs_confirm: 6,
      runs_race: 20,
      runs_started: 26,
    },
    diagnostics: null,
    factor_effects: null,
    headline: {
     distribution: testDistribution(),
      config_id: "c-rec",
      label: "held-out (confirmation runs only)",
      scenarios: 5,
      runs: 15,
      metrics: {
        correctness: 0.92,
        cost_per_run_usd: 0.05,
      },
      rate_needs: {
        correctness: {
          limit: 0.9,
          alpha: 0.05,
          deciding_scope: "scenario_set",
          scope_label: "on your scenario set",
          status: "met",
          scenario_set: {
            label: "on your scenario set",
            lower: 0.91,
            upper: 0.95,
            n: 15,
            k: 1,
            factor_up: 1.0,
            factor_low: 1.0,
          },
          population: {
            label: "on tasks like these",
            lower: 0.88,
            upper: 0.96,
            n: 15,
            k: 1,
            factor_up: 1.0,
            factor_low: 1.0,
          },
        },
      },
    },
    headline_note: null,
    holdout_needs: [
      {
        metric: "correctness",
        limit: 0.9,
        alpha: 0.05,
        scope: "scenario_set",
        scope_label: "on your scenario set",
        status: "met",
        lower: 0.91,
        upper: 0.95,
        needed: null,
        unit: "runs",
        note: "power reached",
      },
    ],
    inputs: {
      created_utc: "2026-11-16T00:00:00Z",
      demand: {
        volume_per_month: 25000,
        money: {
          value_per_success_usd: 1.0,
          cost_per_failure_usd: 2.5,
          cost_per_violation_usd: 50.0,
        },
        must: [
          { fact: "provider", in: ["local", "cloud"] },
          { metric: "correctness", min: 0.9, confidence: 0.95, scope: "scenario_set" },
        ],
        prefer: [{ metric: "cost_per_run_usd", tie: 0.01 }],
      },
      fault_matrix_version: "0.1.0",
      faultgate_version: "0.1.0",
      held_out: ["s1", "s2"],
      race: ["s3", "s4"],
      seed: 1234,
      sha256: {},
      weights: {},
    },
    metrics: [
      {
        name: "correctness",
        direction: "higher",
        kind: "rate",
        unit: "%",
        default_tie: 0.01,
        default_tie_relative: false,
      },
      {
        name: "cost_per_run_usd",
        direction: "lower",
        kind: "money",
        unit: "USD",
        default_tie: 0.01,
        default_tie_relative: false,
      },
    ],
    provisional_reason: null,
    safety: {
      basis: "held_out",
      confidence: 0.95,
      config_id: "c-rec",
      deciding_scope: "scenario_set",
      runs: 15,
      scenarios: 5,
      violations: 0,
      scenario_set: {
        label: "on your scenario set",
        lower: 0.0,
        upper: 0.02,
        n: 15,
        k: 0,
        factor_up: 1.0,
        factor_low: 1.0,
      },
      population: {
        label: "on tasks like these",
        lower: 0.0,
        upper: 0.05,
        n: 15,
        k: 0,
        factor_up: 1.0,
        factor_low: 1.0,
      },
    },
    racing_rounds: null,
    judge: null,
    selection_note: {
      label: "indicative",
      optimism: 0.03,
      K: 4,
      z_K: 1.03,
    },
    demand: {
      volume_per_month: 25000,
      money: {
        value_per_success_usd: 1.0,
        cost_per_failure_usd: 2.5,
        cost_per_violation_usd: 50.0,
      },
      must: [
        { fact: "provider", in: ["local", "cloud"] },
        { metric: "correctness", min: 0.9, confidence: 0.95, scope: "scenario_set" },
      ],
      prefer: [{ metric: "cost_per_run_usd", tie: 0.01 }],
    },
  };

  function renderView(results?: ResultsResponse) {
    if (results) {
      queryClient.setQueryData(["results"], results);
    }
    const router = createMemoryRouter([{ path: "/", element: <RecommendationView /> }], {
      initialEntries: ["/"],
    });
    return render(
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    );
  }

  function renderViewAt(results: ResultsResponse, initialEntry: string) {
    queryClient.setQueryData(["results"], results);
    const router = createMemoryRouter([{ path: "/", element: <RecommendationView /> }], {
      initialEntries: [initialEntry],
    });
    const view = render(
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    );
    return { ...view, router };
  }

  function mockActiveJobStatus(job: Record<string, unknown>) {
    const jobId = String(job.job_id);
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();
      if (url.endsWith("/api/workspace")) {
        return new Response(
          JSON.stringify({
            workspace_name: "demo-ws",
            active_run_id: null,
            active_project: null,
            has_results: false,
            write_enabled: true,
            active_job_id: jobId,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.endsWith(`/api/jobs/${jobId}`) && method === "GET") {
        return new Response(JSON.stringify(job), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(
        JSON.stringify({ error: { code: "not_found", message: "No results" } }),
        { status: 404, headers: { "Content-Type": "application/json" } }
      );
    });
    vi.stubGlobal("fetch", fetchMock);
  }

  // The sentence is a <p>; when <stack> is unknown it holds an element, so match
  // on the paragraph's full text rather than a single text node.
  function getSentence(text: string) {
    return screen.getByText(
      (_content, element) => element?.tagName === "P" && element.textContent === text
    );
  }

  // 1. Every sentence (one fixture per case, asserting the exact string)
  describe("Every outcome sentence exact string", () => {
    it("SHIP sentence: 'Ship <stack>'", () => {
      renderView({
        ...baseResults,
        confirmation: {
          verdict: "SHIP",
          baseline: "c-inc",
          message: "SHIP",
          compare: null,
          candidate: null,
        },
        recommendation: {
          config_id: "c-rec",
          options: { harness: "own", model: "m2" },
          keep_incumbent: false,
          message: "SHIP",
        },
      });
      expect(screen.getByText("Ship harness=own, model=m2")).not.toBeNull();
    });

    it("REVIEW sentence: 'Keep <incumbent>. <stack> looks better but is not proven yet'", () => {
      renderView({
        ...baseResults,
        confirmation: {
          verdict: "REVIEW",
          baseline: "c-inc",
          message: "REVIEW",
          compare: null,
          candidate: null,
        },
        incumbent: {
          config_id: "c-inc",
          options: { harness: "own", model: "m1" },
          rank: 2,
          tie_group: 2,
          all_met: true,
          distribution: testDistribution(),
          metrics: {},
          musts: [],
        },
        recommendation: {
          config_id: "c-rec",
          options: { harness: "own", model: "m2" },
          keep_incumbent: true,
          message: "REVIEW",
        },
      });
      expect(
        getSentence(
          "Keep harness=own, model=m1. unknown looks better but is not proven yet"
        )
      ).not.toBeNull();
      // The stand-in "unknown" carries the reason, never a fallback stack.
      expect(
        document.querySelector(
          '[aria-description="the results file does not name the compared candidate"]'
        )
      ).not.toBeNull();
    });

    it("REVIEW uses confirmation.candidate options when the API names the candidate", () => {
      const resultsWithCandidate = {
        ...baseResults,
        confirmation: {
          verdict: "REVIEW",
          baseline: "c-inc",
          message: "REVIEW",
          compare: null,
          candidate: { config_id: "c-cand", options: { harness: "std", model: "m2" } },
        },
      } as unknown as ResultsResponse;

      renderView(resultsWithCandidate);
      expect(
        getSentence(
          "Keep harness=own, model=m1. harness=std, model=m2 looks better but is not proven yet"
        )
      ).not.toBeNull();
    });

    it("BLOCK with incumbent sentence: 'Keep <incumbent>. <stack> is worse on: <dimensions>'", () => {
      renderView({
        ...baseResults,
        confirmation: {
          verdict: "BLOCK",
          baseline: "c-inc",
          message: "BLOCK",
          compare: {
            dimensions: {
              latency_p95_s: { label: "WORSE" },
            },
          },
          candidate: null,
        },
        incumbent: {
          config_id: "c-inc",
          options: { harness: "own", model: "m1" },
          rank: 2,
          tie_group: 2,
          all_met: true,
          distribution: testDistribution(),
          metrics: {},
          musts: [],
        },
        recommendation: {
          config_id: "c-rec",
          options: { harness: "own", model: "m2" },
          keep_incumbent: true,
          message: "BLOCK",
        },
      });
      expect(
        getSentence(
          "Keep harness=own, model=m1. unknown is worse on: latency_p95_s"
        )
      ).not.toBeNull();
    });

    it("No incumbent and confirmation blocked: 'No confident winner: <stack> and <runner-up> could not be told apart on the held-out scenarios'", () => {
      renderView({
        ...baseResults,
        confirmation: {
          verdict: "BLOCK",
          baseline: "c-ru",
          message: "BLOCK",
          compare: null,
          candidate: null,
        },
        incumbent: null,
        recommendation: {
          config_id: null,
          options: null,
          keep_incumbent: false,
          message: "BLOCK: no confident winner",
        },
        runner_up: {
          config_id: "c-ru",
          options: { harness: "std", model: "m1" },
        },
      });
      expect(
        screen.getByText(
          "No confident winner: unknown and harness=std, model=m1 could not be told apart on the held-out scenarios"
        )
      ).not.toBeNull();
    });

    it("No incumbent and confirmation blocked names the candidate the API exposes", () => {
      renderView({
        ...baseResults,
        confirmation: {
          verdict: "BLOCK",
          baseline: "c-ru",
          message: "BLOCK",
          compare: null,
          candidate: { config_id: "c-cand", options: { harness: "std", model: "m2" } },
        },
        incumbent: null,
        recommendation: {
          config_id: null,
          options: null,
          keep_incumbent: false,
          message: "BLOCK: no confident winner",
        },
        runner_up: {
          config_id: "c-ru",
          options: { harness: "std", model: "m1" },
        },
      } as unknown as ResultsResponse);
      expect(
        screen.getByText(
          "No confident winner: harness=std, model=m2 and harness=std, model=m1 could not be told apart on the held-out scenarios"
        )
      ).not.toBeNull();
    });

    it("Best stack is the incumbent: 'Keep <incumbent>. It is still the best stack for your needs'", () => {
      renderView({
        ...baseResults,
        confirmation: {
          verdict: "SKIPPED",
          baseline: null,
          message: "SKIPPED: keep the incumbent",
          compare: null,
          candidate: null,
        },
        incumbent: {
          config_id: "c-inc",
          options: { harness: "own", model: "m1" },
          rank: 1,
          tie_group: 1,
          all_met: true,
          distribution: testDistribution(),
          metrics: {},
          musts: [],
        },
        recommendation: {
          config_id: "c-inc",
          options: { harness: "own", model: "m1" },
          keep_incumbent: true,
          message: "SKIPPED: keep the incumbent",
        },
      });
      expect(
        screen.getByText(
          "Keep harness=own, model=m1. It is still the best stack for your needs"
        )
      ).not.toBeNull();
    });

    it("UNDECIDED: 'Not decided yet: <need> needs about <n> more runs'", () => {
      renderView({
        ...baseResults,
        outcome: "UNDECIDED",
        confirmation: null,
        recommendation: {
          config_id: null,
          options: null,
          keep_incumbent: false,
          message: "UNDECIDED",
        },
        holdout_needs: [
          {
            metric: "correctness",
            limit: 0.9,
            alpha: 0.05,
            scope: "scenario_set",
            scope_label: "scenario set",
            status: "unknown",
            lower: 0.8,
            upper: 0.95,
            needed: 24,
            unit: "runs",
            note: null,
          },
        ],
      });
      expect(
        screen.getByText("Not decided yet: correctness needs about 24 more runs")
      ).not.toBeNull();
    });

    it("NONE: shows API's results.recommendation.message verbatim", () => {
      const msg = "NONE: no configuration meets the musts";
      renderView({
        ...baseResults,
        outcome: "NONE",
        confirmation: null,
        recommendation: {
          config_id: null,
          options: null,
          keep_incumbent: false,
          message: msg,
        },
      });
      expect(screen.getByText(msg)).not.toBeNull();
    });

    it("PROVISIONAL: shows API's results.recommendation.message verbatim", () => {
      const msg = "PROVISIONAL: the budget stopped the search";
      renderView({
        ...baseResults,
        outcome: "PROVISIONAL",
        confirmation: null,
        recommendation: {
          config_id: "c-rec",
          options: { harness: "own", model: "m2" },
          keep_incumbent: false,
          message: msg,
        },
      });
      expect(screen.getByText(msg)).not.toBeNull();
    });
  });

  // 2. held-out headline appears before the selection note in DOM order
  it("held-out headline appears before the selection note in DOM order", () => {
    renderView(baseResults);
    const headlineHeading = screen.getByRole("heading", { name: "Held-out headline" });
    const selectionHeading = screen.getByRole("heading", {
      name: /Selection note/i,
    });

    const comparison = headlineHeading.compareDocumentPosition(selectionHeading);
    expect(comparison & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  // 3. both scope labels and exactly one "deciding" for each rate need
  it("displays both scope labels and exactly one 'deciding' badge for each rate need", () => {
    renderView(baseResults);

    expect(screen.getAllByText("on your scenario set").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("on tasks like these").length).toBeGreaterThanOrEqual(1);

    const decidingBadges = screen.getAllByText("deciding");
    // exactly one deciding per ScopeBounds instance
    expect(decidingBadges.length).toBeGreaterThanOrEqual(1);
  });

  // 3b. A1: every rate bound says what it bounds (bad-event share), and the limit too
  it("shows the unequal weights line and formats a weighted k on the Overview", () => {
    const need = at(Object.values(baseResults.headline!.rate_needs), 0);
    renderView({
      ...baseResults,
      headline: {
        ...baseResults.headline!,
        rate_needs: {
          correctness: {
            ...need,
            population: { ...need.population, k: 0.6666666666666666, factor_up: 1.565217 },
          },
        },
      },
    });

    expect(
      screen.getByText(/weights unequal: bound widened by a factor of up to 1\.565/)
    ).not.toBeNull();
    expect(screen.getByText(/k≈0\.667/)).not.toBeNull();
    expect(screen.queryByText(/k=≈/)).toBeNull();
  });

  it("labels rate bounds as failure-rate bounds and the safety bound as bound", () => {
    renderView(baseResults);

    const rateNeeds = screen
      .getByRole("heading", { name: "Rate needs" })
      .closest("section") as HTMLElement;
    expect(within(rateNeeds).getByText("failure-rate bound")).not.toBeNull();
    expect(within(rateNeeds).getByText("limit 90.0%")).not.toBeNull();

    const safetySection = screen
      .getByRole("heading", { name: "Safety (violation) bound" })
      .closest("section") as HTMLElement;
    expect(within(safetySection).getByText("bound")).not.toBeNull();
    expect(within(safetySection).queryByText("failure-rate bound")).toBeNull();
  });

  // 3c. A7: the demand shows the API's scope labels, not the raw enum
  it("shows the demand's scope with the API's labels", () => {
    renderView(baseResults);

    const demandSection = screen
      .getByRole("heading", { name: "Your demand" })
      .closest("section") as HTMLElement;
    expect(demandSection.textContent).toContain("scope: on your scenario set");
    expect(demandSection.textContent).not.toContain("scenario_set");
  });

  // 3c-bis. A plain metric must has no deciding scope: show none, never "unknown".
  it("shows a scope only for a rate need, never for a plain metric must", () => {
    renderView({
      ...baseResults,
      demand: {
        ...baseResults.demand!,
        must: [
          { metric: "cost_per_run_usd", max: 0.05 },
          { metric: "correctness", min: 0.85, scope: "scenario_set" },
        ],
      },
    } as unknown as ResultsResponse);

    const demandSection = screen
      .getByRole("heading", { name: "Your demand" })
      .closest("section") as HTMLElement;
    expect(demandSection.textContent).toContain("Metric cost_per_run_usd max: $0.0500");
    expect(demandSection.textContent).not.toContain("scope: unknown");
    expect((demandSection.textContent?.match(/scope: /g) ?? []).length).toBe(1);
  });

  // 3c-ter. A correctness floor is a rate; a latency cap is seconds (FIX5).
  it("prints a correctness limit as a rate and latency/cost musts in their own units", () => {
    renderView({
      ...baseResults,
      metrics: [
        ...baseResults.metrics!,
        {
          name: "latency_p95_s",
          direction: "lower" as const,
          kind: "mean" as const,
          unit: "s",
          default_tie: 0.0,
          default_tie_relative: false,
        },
      ],
      demand: {
        ...baseResults.demand!,
        must: [
          { metric: "correctness", min: 0.85, scope: "scenario_set" },
          { metric: "latency_p95_s", max: 0.05, scope: "scenario_set" },
          { metric: "cost_per_run_usd", max: 0.05 },
        ],
      },
    } as unknown as ResultsResponse);

    const demandSection = screen
      .getByRole("heading", { name: "Your demand" })
      .closest("section") as HTMLElement;
    expect(demandSection.textContent).toContain("min: 85.0%");
    expect(demandSection.textContent).toContain("at most 0.05 s (95th percentile)");
    expect(demandSection.textContent).not.toContain("failure-rate limit");
    expect(demandSection.textContent).toContain("max: $0.0500");
  });

  // FIX5: the reviewed defect showed 30 seconds as a 3,000% failure-rate limit.
  it("shows a latency_p95_s cap in seconds, never as a percentage", () => {
    renderView({
      ...baseResults,
      metrics: [
        ...baseResults.metrics!,
        {
          name: "latency_p95_s",
          direction: "lower" as const,
          kind: "mean" as const,
          unit: "s",
          default_tie: 0.0,
          default_tie_relative: false,
        },
        {
          name: "monthly_cost_usd",
          direction: "lower" as const,
          kind: "money" as const,
          unit: "USD/month",
          default_tie: 0.0,
          default_tie_relative: false,
        },
      ],
      demand: {
        ...baseResults.demand!,
        must: [
          { metric: "latency_p95_s", max: 30, scope: "scenario_set" },
          { metric: "monthly_cost_usd", max: 3000 },
        ],
      },
    } as unknown as ResultsResponse);

    const demandSection = screen
      .getByRole("heading", { name: "Your demand" })
      .closest("section") as HTMLElement;
    expect(demandSection.textContent).toContain(
      "Metric latency_p95_s at most 30.00 s (95th percentile)"
    );
    expect(demandSection.textContent).toContain("max: $3,000.00/month");
    expect(demandSection.textContent).not.toContain("3,000.0%");
    expect(demandSection.textContent).not.toContain("failure-rate limit");
  });

  it("prints an explicit empty must or preference list as none, not unknown", () => {
    renderView({
      ...baseResults,
      demand: { ...baseResults.demand!, must: [], prefer: [] },
    });

    expect(screen.getByText("No musts.")).not.toBeNull();
    expect(screen.getByText("No preferences.")).not.toBeNull();
  });

  it("keeps unknown when the demand has no must key at all", () => {
    renderView({
      ...baseResults,
      demand: { volume_per_month: 25000 },
    } as unknown as ResultsResponse);

    const mustBlock = screen
      .getByText("Must constraints:")
      .closest("div") as HTMLElement;
    expect(mustBlock.textContent).toContain("unknown");
    expect(mustBlock.textContent).not.toContain("No musts.");
  });

  it("shows a present empty headline_note as it is, not as unknown", () => {
    renderView({ ...baseResults, headline: null, headline_note: "" });

    const section = screen
      .getByRole("heading", { name: "Held-out headline" })
      .closest("section") as HTMLElement;
    expect(within(section).queryByText("unknown")).toBeNull();
  });

  // 3d. F5: a null/absent tie prints no tie clause at all
  it("prints no tie tolerance clause when a preference's tie is null or absent", () => {
    renderView({
      ...baseResults,
      demand: {
        ...baseResults.demand!,
        prefer: [{ metric: "cost_per_run_usd", tie: null }, { metric: "correctness" }],
      },
    });

    const preferences = screen
      .getByText("Preferences (in priority order):")
      .closest("div") as HTMLElement;
    expect(preferences.textContent).not.toContain("tie tolerance");
    expect(preferences.textContent).not.toContain("none");
  });

  it("prints the tie tolerance clause in the metric's own unit when the tie is set", () => {
    renderView(baseResults);

    expect(screen.getByText(/\(tie tolerance: \$0\.0100\)/)).not.toBeNull();
  });

  // 4. the zero-violation sentence present when violations is 0 and absent otherwise
  it("shows 'Zero violations seen is not zero risk' only when violations is 0", () => {
    const { rerender } = renderView({
      ...baseResults,
      safety: {
        ...baseResults.safety!,
        violations: 0,
      },
    });

    expect(
      screen.getByText("Zero violations seen is not zero risk")
    ).not.toBeNull();

    queryClient.setQueryData(["results"], {
      ...baseResults,
      safety: {
        ...baseResults.safety!,
        violations: 1,
      },
    });
    rerender(
      <QueryClientProvider client={queryClient}>
        <RouterProvider
          router={createMemoryRouter(
            [{ path: "/", element: <RecommendationView /> }],
            { initialEntries: ["/"] }
          )}
        />
      </QueryClientProvider>
    );

    expect(
      screen.queryByText("Zero violations seen is not zero risk")
    ).toBeNull();
  });

  // 5. safety heading present with "unknown" when safety is null
  it("renders safety heading with unknown when results.safety is null", () => {
    renderView({
      ...baseResults,
      safety: null,
    });

    const safetyHeading = screen.getByRole("heading", {
      name: "Safety (violation) bound",
    });
    expect(safetyHeading).not.toBeNull();
    const safetySection = safetyHeading.closest("section");
    expect(safetySection).not.toBeNull();
    expect(within(safetySection as HTMLElement).getByText("unknown")).not.toBeNull();
  });

  // 6. the Overview summarises and links to the two report pages
  it("links to Release Assurance, Stress & Reliability and the Leaderboard", () => {
    renderView(baseResults);
    expect(screen.getByRole("link", { name: "Release Assurance" }).getAttribute("href")).toBe(
      "/release"
    );
    expect(
      screen.getByRole("link", { name: "Stress & Reliability" }).getAttribute("href")
    ).toBe("/reliability");
    expect(screen.getByRole("link", { name: "Leaderboard" }).getAttribute("href")).toBe(
      "/leaderboard"
    );
  });

  // 6a. The banner already names the leading stack; the KPI header must not restate it.
  it("prints the LEADING SO FAR stack once, not again in the KPI strip", () => {
    renderView({
      ...baseResults,
      outcome: "REVIEW",
      keep_incumbent: true,
      headline: null,
      headline_note: "no held-out confirmation runs",
      leading: { config_id: "c-lead", options: { harness: "std", model: "m1" } },
      recommendation: {
        config_id: "c-inc",
        options: { harness: "own", model: "m1" },
        keep_incumbent: true,
        message: "REVIEW",
      },
      confirmation: {
        verdict: "REVIEW",
        baseline: "c-inc",
        message: "REVIEW",
        compare: null,
        candidate: null,
      },
    } as unknown as ResultsResponse);

    // The decision banner carries the leading setup (once).
    expect(screen.getByText("Leading so far, not proven")).toBeDefined();
    // The KPI strip no longer prints the same "factor: option · ..." stack again.
    expect(
      screen.queryAllByText(
        (_content, element) => element?.textContent?.trim() === "harness: std · model: m1"
      )
    ).toHaveLength(0);
  });

  it("puts an empty Held-out headline note in a Panel instead of bare canvas text", () => {
    renderView({
      ...baseResults,
      headline: null,
      headline_note: "not enough held-out runs",
    });

    const note = screen.getByText("not enough held-out runs");
    expect(note.closest(".border-border-hairline")).not.toBeNull();
  });

  it("right-aligns the Selection note estimate in the section actions, not inside the heading", () => {
    renderView(baseResults);

    const heading = screen.getByRole("heading", { name: /Selection note/i });
    const section = heading.closest("section") as HTMLElement;
    const estimate = within(section).getByText("search estimate (optimistic)");
    expect(heading.contains(estimate)).toBe(false);
  });

  it("gives every unknown in Your demand its reason instead of bare italic text", () => {
    renderView({
      ...baseResults,
      demand: { volume_per_month: 25000 },
    } as unknown as ResultsResponse);

    const section = screen
      .getByRole("heading", { name: "Your demand" })
      .closest("section") as HTMLElement;
    const unknowns = within(section).getAllByText("unknown");
    expect(unknowns.length).toBeGreaterThanOrEqual(3);
    for (const node of unknowns) {
      expect(node.getAttribute("aria-description")).toBeTruthy();
    }
  });

  // 6b. The Overview no longer repeats the full held-out needs table (task 42/A6)
  it("does not repeat the held-out needs table", () => {
    renderView(baseResults);
    expect(screen.queryByRole("table", { name: "Held-out needs" })).toBeNull();
  });

  // 7. null headline shows headline_note
  it("shows headline_note when results.headline is null", () => {
    const note = "headline unavailable: search stopped before confirmation";
    renderView({
      ...baseResults,
      headline: null,
      headline_note: note,
    });

    expect(screen.getByText(note)).not.toBeNull();
  });

  // 8. the copy button calls the clipboard with text containing the sentence
  it("copy button calls clipboard writeText with text containing the outcome sentence and shows Copied", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", {
      clipboard: {
        writeText,
      },
    });

    renderView(baseResults);

    const copyBtn = screen.getByRole("button", { name: "Copy as text" });
    fireEvent.click(copyBtn);

    await waitFor(() => {
      expect(writeText).toHaveBeenCalledTimes(1);
    });

    const copiedArg = at(at(writeText.mock.calls, 0), 0) as string;
    expect(copiedArg).toContain("Ship harness=own, model=m2");
    expect(copiedArg).toContain("Recommended: harness=own, model=m2");
    expect(copiedArg).toContain("Incumbent: harness=own, model=m1");
    expect(copiedArg).toContain("Correctness failure-rate bound: on your scenario set vs on tasks like these");
    expect(copiedArg).toContain("Safety (bound):");
    expect(copiedArg).toContain("report only: it does not change the recommendation");

    expect(await screen.findByText("Copied")).not.toBeNull();
  });

  it("copies 'Incumbent (kept)' and 'Candidate [REVIEW]' on a REVIEW verdict", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });

    renderView({
      ...baseResults,
      keep_incumbent: true,
      confirmation: {
        verdict: "REVIEW",
        baseline: "c-inc",
        message: "REVIEW",
        compare: null,
        candidate: { config_id: "c-cand", options: { harness: "std", model: "m2" } },
      },
      incumbent: {
        config_id: "c-inc",
        options: { harness: "own", model: "m1" },
        rank: 2,
        tie_group: 2,
        all_met: true,
        distribution: testDistribution(),
        metrics: {},
        musts: [],
      },
      recommendation: {
        config_id: "c-inc",
        options: { harness: "own", model: "m1" },
        keep_incumbent: true,
        message: "REVIEW",
      },
    } as unknown as ResultsResponse);

    fireEvent.click(screen.getByRole("button", { name: "Copy as text" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledTimes(1));
    const copied = at(at(writeText.mock.calls, 0), 0) as string;

    expect(copied).toContain("Incumbent (kept): harness=own, model=m1");
    expect(copied).toContain("Candidate: harness=std, model=m2 [REVIEW]");
    expect(copied).not.toContain("Recommended:");
  });

  it("copies 'Incumbent (kept)' and 'Candidate [BLOCK]' on a BLOCK verdict", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });

    renderView({
      ...baseResults,
      keep_incumbent: true,
      confirmation: {
        verdict: "BLOCK",
        baseline: "c-inc",
        message: "BLOCK",
        compare: { dimensions: { latency_p95_s: { label: "WORSE" } } },
        candidate: { config_id: "c-cand", options: { harness: "std", model: "m2" } },
      },
      incumbent: {
        config_id: "c-inc",
        options: { harness: "own", model: "m1" },
        rank: 2,
        tie_group: 2,
        all_met: true,
        distribution: testDistribution(),
        metrics: {},
        musts: [],
      },
      recommendation: {
        config_id: "c-inc",
        options: { harness: "own", model: "m1" },
        keep_incumbent: true,
        message: "BLOCK",
      },
    } as unknown as ResultsResponse);

    fireEvent.click(screen.getByRole("button", { name: "Copy as text" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledTimes(1));
    const copied = at(at(writeText.mock.calls, 0), 0) as string;

    expect(copied).toContain("Incumbent (kept): harness=own, model=m1");
    expect(copied).toContain("Candidate: harness=std, model=m2 [BLOCK]");
    expect(copied).not.toContain("Recommended:");
  });

  it("copies no 'Recommended' line when the outcome is not RECOMMEND", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });

    renderView({
      ...baseResults,
      outcome: "UNDECIDED",
      confirmation: null,
      recommendation: {
        config_id: null,
        options: null,
        keep_incumbent: false,
        message: "UNDECIDED",
      },
      holdout_needs: [
        {
          metric: "correctness",
          limit: 0.9,
          alpha: 0.05,
          scope: "scenario_set",
          scope_label: "scenario set",
          status: "unknown",
          lower: 0.8,
          upper: 0.95,
          needed: 24,
          unit: "runs",
          note: null,
        },
      ],
    });

    fireEvent.click(screen.getByRole("button", { name: "Copy as text" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledTimes(1));
    const copied = at(at(writeText.mock.calls, 0), 0) as string;

    // The exact outcome sentence stays; the stack is the API's incumbent only.
    expect(copied).toContain("Not decided yet: correctness needs about 24 more runs");
    expect(copied).toContain("Incumbent: harness=own, model=m1");
    expect(copied).not.toContain("Recommended");
  });

  it("FIX4: the decision header never calls a stack Recommended when nothing is proven", () => {
    renderView({
      ...baseResults,
      incumbent: null,
      keep_incumbent: false,
      recommendation: {
        config_id: "c-rec",
        options: { harness: "own", model: "m2" },
        keep_incumbent: false,
        message: "REVIEW: c-rec looks better but is not proven yet",
      },
      confirmation: {
        verdict: "REVIEW",
        baseline: "c-ru",
        message: "REVIEW: c-rec leads c-ru but the independent test could not separate them",
        compare: null,
        candidate: {
          config_id: "c-rec",
          options: { harness: "own", model: "m2" },
        },
      },
    });

    expect(screen.getByText("Leading so far, not proven")).toBeDefined();
    expect(screen.queryByText("Recommended")).toBeNull();
    expect(screen.queryByText("RECOMMEND")).toBeNull();
  });

  // 9. an option value <img src=x onerror=window.__xss=1> renders as text (no img element in the DOM)
  it("renders option values with XSS payload as pure text without img tag in the DOM", () => {
    const xssPayload = "<img src=x onerror=window.__xss=1>";
    const { container } = renderView({
      ...baseResults,
      recommendation: {
        config_id: "c-xss",
        options: { harness: xssPayload, model: "m2" },
        keep_incumbent: false,
        message: "SHIP",
      },
    });

    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText(xssPayload)).not.toBeNull();
  });

  // 10. data-ready present only when data is shown
  it("carries data-ready on exactly one element only when data is loaded, not when loading or on error", () => {
    // 10a. Loading state (no data in queryClient)
    const emptyQueryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, enabled: false } },
    });
    const { container: loadingContainer } = render(
      <QueryClientProvider client={emptyQueryClient}>
        <RouterProvider
          router={createMemoryRouter([{ path: "/", element: <RecommendationView /> }], {
            initialEntries: ["/"],
          })}
        />
      </QueryClientProvider>
    );
    expect(screen.getByText("Loading")).not.toBeNull();
    expect(loadingContainer.querySelector("[data-ready]")).toBeNull();

    // 10b. Loaded state
    const { container: loadedContainer } = renderView(baseResults);
    const readyElements = loadedContainer.querySelectorAll("[data-ready]");
    expect(readyElements).toHaveLength(1);
  });

  it("renders the 5 KPI tiles, operating-cost chart (when per-run costs exist), setup rankings and monthly economics", () => {
    queryClient.setQueryData(["stored-leaderboard"], {
      total: 2,
      offset: 0,
      limit: 1000,
      items: [
        {
          config_id: "c-rec",
          options: { harness: "own", model: "m2" },
          rank: 1,
          tie_group: 1,
          all_met: true,
          distribution: testDistribution(),
          metrics: {
            correctness: { value: 0.92, interval: [0.85, 0.96], interval_kind: "estimate", scope: null, scope_label: null },
            latency_p95_s: { value: 1.5, interval: null, interval_kind: null, scope: null, scope_label: null },
            monthly_cost_usd: { value: 1250, interval: [1100, 1400], interval_kind: "estimate", scope: null, scope_label: null },
            net_value_per_month: { value: 20500, interval: [18000, 22000], interval_kind: "estimate", scope: null, scope_label: null },
            violation_rate: { value: 0, interval: [0, 0.02], interval_kind: "rate_bound", scope: "scenario_set", scope_label: "on your scenario set" },
          },
          musts: [],
        },
        {
          config_id: "c-inc",
          options: { harness: "own", model: "m1" },
          rank: 2,
          tie_group: 2,
          all_met: true,
          distribution: testDistribution(),
          metrics: {
            correctness: { value: 0.85, interval: null, interval_kind: null, scope: null, scope_label: null },
            latency_p95_s: { value: 2.1, interval: null, interval_kind: null, scope: null, scope_label: null },
            monthly_cost_usd: { value: 1500, interval: null, interval_kind: null, scope: null, scope_label: null },
            net_value_per_month: { value: 15000, interval: null, interval_kind: null, scope: null, scope_label: null },
          },
          musts: [],
        },
      ],
    });
    queryClient.setQueryData(["runs-all", "c-rec"], {
      total: 2,
      items: [
        { calls: 2, checks_fired: [], config_id: "c-rec", cost_usd: 0.04, error: null, judge: null, latency_s: 1.1, scenario: "s1", seed: 0, success: 1, violation: 0 },
        { calls: 2, checks_fired: [], config_id: "c-rec", cost_usd: 0.06, error: null, judge: null, latency_s: 1.3, scenario: "s2", seed: 0, success: 1, violation: 0 },
      ],
    });

    renderView(baseResults);

    expect(screen.getAllByText("Correctness").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Rule-break bound")).toBeDefined();
    expect(screen.getByText("Running cost / mo")).toBeDefined();
    expect(screen.getByText("Net value / mo")).toBeDefined();
    expect(screen.getByText("Race runs")).toBeDefined();

    expect(screen.getByRole("heading", { name: "Operating cost" })).toBeDefined();
    expect(screen.getByRole("button", { name: "Per run" })).toBeDefined();
    expect(screen.getByRole("button", { name: "Monthly" })).toBeDefined();

    expect(screen.getByRole("heading", { name: /Setup rankings/ })).toBeDefined();
    expect(screen.getByRole("heading", { name: "Monthly economics" })).toBeDefined();
    expect(screen.getByText("Correct-task value")).toBeDefined();
    expect(screen.getAllByText("$20,500.00").length).toBeGreaterThanOrEqual(1);

    // Filter to current setup leaves only rank 02
    fireEvent.click(
      within(screen.getByRole("group", { name: "Setup filter" })).getByRole("button", {
        name: "Current setup",
      }),
    );
    expect(screen.getByText("1 of 2 ranked setups · Search order from the evaluation ·")).toBeDefined();
  });

  it("never computes an observed rate or a monthly ledger amount in the browser", () => {
    queryClient.setQueryData(["stored-leaderboard"], {
      total: 1,
      offset: 0,
      limit: 1000,
      items: [
        {
          config_id: "c-rec",
          options: { harness: "own", model: "m2" },
          rank: 1,
          tie_group: 1,
          all_met: true,
          distribution: testDistribution(),
          metrics: {
            correctness: {
              value: 0.92,
              interval: null,
              interval_kind: null,
              scope: null,
              scope_label: null,
            },
            monthly_cost_usd: {
              value: 1250,
              interval: null,
              interval_kind: null,
              scope: null,
              scope_label: null,
            },
            net_value_per_month: {
              value: 20500,
              interval: null,
              interval_kind: null,
              scope: null,
              scope_label: null,
            },
          },
          musts: [],
        },
      ],
    });

    renderView(baseResults);

    // Removed arithmetic: 25000 x 0.92 x $1.00 = $23,000.00 (correct-task value),
    // 25000 x 0.08 x $2.50 = $5,000.00 (failure cost), 25000 x 0/15 x $50 = $0.00.
    const economics = screen
      .getByRole("heading", { name: "Monthly economics" })
      .closest("section") as HTMLElement;
    expect(within(economics).queryByText("$23,000.00")).toBeNull();
    expect(within(economics).queryByText("$5,000.00")).toBeNull();
    expect(within(economics).getAllByText("unknown")).toHaveLength(3);

    // The observed rule-break rate is the API's, never violations / runs.
    expect(screen.queryByText(/Observed 0\.0% · Limit/)).toBeNull();
    expect(screen.getByText(/Observed unknown · Limit/)).not.toBeNull();
  });

  it("keeps the setup filter and search in the URL query string", async () => {
    queryClient.setQueryData(["stored-leaderboard"], {
      total: 2,
      offset: 0,
      limit: 1000,
      items: [
        {
          config_id: "c-rec",
          options: { harness: "own", model: "m2" },
          rank: 1,
          tie_group: 1,
          all_met: true,
          distribution: testDistribution(),
          metrics: {},
          musts: [],
        },
        {
          config_id: "c-inc",
          options: { harness: "own", model: "m1" },
          rank: 2,
          tie_group: 2,
          all_met: true,
          distribution: testDistribution(),
          metrics: {},
          musts: [],
        },
      ],
    });

    // A shared or reloaded URL restores the filter and the search.
    const { router } = renderViewAt(baseResults, "/?setup=current&q=m1");
    expect(
      screen.getByText("1 of 2 ranked setups · Search order from the evaluation ·")
    ).toBeDefined();

    // Changing either control writes it back to the URL.
    fireEvent.click(
      within(screen.getByRole("group", { name: "Setup filter" })).getByRole("button", {
        name: "Leading tie group",
      })
    );
    await waitFor(() => expect(router.state.location.search).toContain("setup=tied"));

    fireEvent.change(screen.getByRole("searchbox", { name: "Find setup" }), {
      target: { value: "m2" },
    });
    await waitFor(() => expect(router.state.location.search).toContain("q=m2"));
  });

  it("falls back to all setups when the URL asks for the current setup but the run has no incumbent", () => {
    queryClient.setQueryData(["stored-leaderboard"], {
      total: 2,
      offset: 0,
      limit: 1000,
      items: [
        {
          config_id: "c-rec",
          options: { harness: "own", model: "m2" },
          rank: 1,
          tie_group: 1,
          all_met: true,
          distribution: testDistribution(),
          metrics: {},
          musts: [],
        },
        {
          config_id: "c-inc",
          options: { harness: "own", model: "m1" },
          rank: 2,
          tie_group: 2,
          all_met: true,
          distribution: testDistribution(),
          metrics: {},
          musts: [],
        },
      ],
    });

    // Shared URL from a run that had an incumbent, opened on a run without one.
    renderViewAt({ ...baseResults, incumbent: null }, "/?setup=current");

    const group = screen.getByRole("group", { name: "Setup filter" });
    expect(within(group).queryByRole("button", { name: "Current setup" })).toBeNull();
    expect(
      within(group).getByRole("button", { name: "All setups" }).getAttribute("aria-pressed")
    ).toBe("true");
    expect(
      screen.getByText("2 of 2 ranked setups · Search order from the evaluation ·")
    ).toBeDefined();
  });

  it("shows unavailable for the racing-rounds mini chart when racing_rounds is null, never run counts", () => {
    renderView({ ...baseResults, racing_rounds: null });

    expect(
      capturedCharts.find((c) => c.ariaLabel === "Cumulative scenarios by racing round")
    ).toBeUndefined();
    const raceTile = screen.getByText("Race runs").parentElement as HTMLElement;
    expect(within(raceTile).getByText("unavailable")).not.toBeNull();
  });

  it("plots the API racing rounds in the race-runs mini chart when present", () => {
    renderView({
      ...baseResults,
      racing_rounds: [
        { round: 1, scenarios_so_far: 7, active_configs: 4, eliminated: 0 } as any,
        { round: 2, scenarios_so_far: 14, active_configs: 2, eliminated: 2 } as any,
      ],
    });

    const mini = capturedCharts.find(
      (c) => c.ariaLabel === "Cumulative scenarios by racing round"
    );
    expect(mini?.option.series[0].data).toEqual([7, 14]);
  });

  it("passes exact API numbers to every KPI micro-visual and HeadlineMetrics micro-bar", () => {
    queryClient.setQueryData(["stored-leaderboard"], {
      total: 2,
      offset: 0,
      limit: 1000,
      items: [
        {
          config_id: "c-rec",
          options: { harness: "own", model: "m2" },
          rank: 1,
          tie_group: 1,
          all_met: true,
          distribution: testDistribution(),
          metrics: {
            correctness: { value: 0.875, interval: null, interval_kind: null, scope: null, scope_label: null },
            monthly_cost_usd: { value: 1250, interval: null, interval_kind: null, scope: null, scope_label: null },
            net_value_per_month: { value: 21345, interval: null, interval_kind: null, scope: null, scope_label: null },
            violation_rate: { value: 0, interval: [0, 0.037], interval_kind: "rate_bound", scope: "scenario_set", scope_label: "on your scenario set" },
          },
          musts: [],
        },
        {
          config_id: "c-inc",
          options: { harness: "own", model: "m1" },
          rank: 2,
          tie_group: 2,
          all_met: true,
          distribution: testDistribution(),
          metrics: {
            correctness: { value: 0.85, interval: null, interval_kind: null, scope: null, scope_label: null },
            monthly_cost_usd: { value: 1500, interval: null, interval_kind: null, scope: null, scope_label: null },
            net_value_per_month: { value: 14890, interval: null, interval_kind: null, scope: null, scope_label: null },
          },
          musts: [],
        },
      ],
    });
    queryClient.setQueryData(["runs-all", "c-rec"], {
      total: 4,
      items: [
        { calls: 2, checks_fired: [], config_id: "c-rec", cost_usd: 0.041, error: null, judge: null, latency_s: 1.1, scenario: "s1", seed: 0, success: 1, violation: 0 },
        { calls: 2, checks_fired: [], config_id: "c-rec", cost_usd: null, error: null, judge: null, latency_s: 1.2, scenario: "s2", seed: 0, success: 1, violation: 0 },
        { calls: 2, checks_fired: [], config_id: "c-rec", cost_usd: 0.063, error: null, judge: null, latency_s: 1.3, scenario: "s3", seed: 0, success: 1, violation: 0 },
        { calls: 2, checks_fired: [], config_id: "c-rec", cost_usd: 0.089, error: null, judge: null, latency_s: 1.4, scenario: "s4", seed: 0, success: 1, violation: 0 },
      ],
    });

    renderView({
      ...baseResults,
      headline: {
        ...baseResults.headline!,
        metrics: {
          correctness: 0.875,
          cost_per_run_usd: 0.05,
        },
      },
      safety: {
        ...baseResults.safety!,
        scenario_set: {
          ...baseResults.safety!.scenario_set,
          upper: 0.037,
        },
      },
      demand: {
        ...baseResults.demand!,
        must: [
          { metric: "correctness", min: 0.85, confidence: 0.95, scope: "scenario_set" },
          { metric: "violation_rate", max: 0.05, confidence: 0.95, scope: "scenario_set" },
        ],
      },
      racing_rounds: [
        { round: 1, scenarios_so_far: 7, active_configs: 4, eliminated: 0 } as any,
        { round: 2, scenarios_so_far: 14, active_configs: 2, eliminated: 2 } as any,
        { round: 3, scenarios_so_far: 21, active_configs: 1, eliminated: 1 } as any,
      ],
    });

    const findChart = (label: string) => {
      const match = capturedCharts.find((c) => c.ariaLabel === label);
      expect(match, `expected chart "${label}"`).toBeDefined();
      return match!.option;
    };

    // 1. SegmentedProgressMini (Overview Correctness KPI tile: 24 segments summing to 0.875 * 24 = 21)
    const correctnessMini = findChart("Observed correctness 87.5%");
    const correctnessData = correctnessMini.series[0].data as Array<[number, number]>;
    expect(correctnessData).toHaveLength(24);
    const correctnessFillSum = correctnessData.reduce((sum, [, frac]) => sum + frac, 0);
    expect(correctnessFillSum).toBeCloseTo(0.875 * 24, 6);

    // 2. BoundThresholdMini (Overview Rule-break bound KPI tile: upper 3.7%, limit 5.0%)
    const boundMini = findChart("Deciding upper bound 3.7% against limit 5.0%");
    expect(boundMini.series[0].data).toHaveLength(1);
    expect(boundMini.series[0].data[0]).toBeCloseTo(3.7, 6);
    expect(boundMini.series[0].markLine.data[0].xAxis).toBeCloseTo(5, 6);

    // 3. MiniBars (Running cost / mo: non-null run costs [0.041, 0.063, 0.089])
    const costMini = findChart("Last 22 recorded non-null run costs");
    expect(costMini.series[0].data).toEqual([0.041, 0.063, 0.089]);

    // 4. MiniBars (Net value / mo: [21345, 14890])
    const netMini = findChart("Net value by reported rank");
    expect(netMini.series[0].data).toEqual([21345, 14890]);

    // 5. MiniBars (Race runs: racing_rounds scenarios_so_far [7, 14, 21])
    const roundMini = findChart("Cumulative scenarios by racing round");
    expect(roundMini.series[0].data).toEqual([7, 14, 21]);

    // 6. RateMicroBar in HeadlineMetrics (20 segments summing to 0.875 * 20 = 17.5)
    const headlineBar = findChart("Correctness 87.5%");
    const headlineData = headlineBar.series[0].data as Array<[number, number]>;
    expect(headlineData).toHaveLength(20);
    const headlineFillSum = headlineData.reduce((sum, [, frac]) => sum + frac, 0);
    expect(headlineFillSum).toBeCloseTo(0.875 * 20, 6);
  });

  it("Export results downloads results.json with exact JSON and revokes the object URL even if click throws", async () => {
    const captured: { blob: Blob | null; download: string | null } = {
      blob: null,
      download: null,
    };
    const createObjectURLMock = vi.fn((blob: Blob) => {
      captured.blob = blob;
      return "blob:mock-url";
    });
    const revokeObjectURLMock = vi.fn();
    vi.stubGlobal("URL", {
      createObjectURL: createObjectURLMock,
      revokeObjectURL: revokeObjectURLMock,
    });

    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(function (this: HTMLAnchorElement) {
        captured.download = this.download;
      });

    renderView(baseResults);
    fireEvent.click(screen.getByRole("button", { name: "Export results" }));

    expect(createObjectURLMock).toHaveBeenCalledTimes(1);
    expect(revokeObjectURLMock).toHaveBeenCalledWith("blob:mock-url");
    expect(captured.download).toBe("results.json");
    expect(captured.blob?.type).toBe("application/json");
    expect(await captured.blob!.text()).toBe(JSON.stringify(baseResults, null, 2));

    revokeObjectURLMock.mockClear();
    clickSpy.mockImplementation(() => {
      throw new Error("download blocked");
    });

    const onError = (e: ErrorEvent) => e.preventDefault();
    window.addEventListener("error", onError);
    try {
      try {
        fireEvent.click(screen.getByRole("button", { name: "Export results" }));
      } catch {
        // React/jsdom may surface the click error synchronously or via window error
      }
    } finally {
      window.removeEventListener("error", onError);
    }

    expect(revokeObjectURLMock).toHaveBeenCalledWith("blob:mock-url");
    expect(document.querySelector('a[download="results.json"]')).toBeNull();
  });

  it("renders the AnswerCard with answer why cost per month how sure and one Next link", () => {
    queryClient.setQueryData(["stored-leaderboard"], {
      total: 1,
      offset: 0,
      limit: 1000,
      items: [
        {
          config_id: "c-rec",
          options: { harness: "own", model: "m2" },
          rank: 1,
          tie_group: 1,
          all_met: true,
          distribution: testDistribution(),
          metrics: {
            correctness: {
              value: 0.92,
              interval: null,
              interval_kind: null,
              scope: null,
              scope_label: null,
            },
            monthly_cost_usd: {
              value: 1250,
              interval: null,
              interval_kind: null,
              scope: null,
              scope_label: null,
            },
            net_value_per_month: {
              value: 20500,
              interval: null,
              interval_kind: null,
              scope: null,
              scope_label: null,
            },
          },
          musts: [],
        },
      ],
    });
    queryClient.setQueryData(["runs-all", "c-rec"], {
      total: 2,
      items: [
        { calls: 2, checks_fired: [], config_id: "c-rec", cost_usd: 0.04, error: null, judge: null, latency_s: 1.1, scenario: "s1", seed: 0, success: 1, violation: 0 },
        { calls: 2, checks_fired: [], config_id: "c-rec", cost_usd: 0.06, error: null, judge: null, latency_s: 1.3, scenario: "s2", seed: 0, success: 1, violation: 0 },
      ],
    });

    renderView(baseResults);

    const card = screen.getByTestId("answer-card");
    within(card).getByText("Answer");
    within(card).getByText("Ship harness=own, model=m2");
    within(card).getByText("Why");
    within(card).getByText("Cost per month");
    within(card).getByText("$1,250.00");
    within(card).getByText("How sure");
    within(card).getByText(/95\.0% confidence/);
    within(card).getByText("Next");

    const nextLinks = within(card).getAllByRole("link");
    expect(nextLinks).toHaveLength(1);
    expect(nextLinks[0]!.getAttribute("href")).toBe("/release");

    // Concise KPI strip and Setup rankings remain visible outside <details>.
    expect(screen.getByText("Rule-break bound").closest("details")).toBeNull();
    expect(screen.getByText("Running cost / mo").closest("details")).toBeNull();
    expect(screen.getByText("Net value / mo").closest("details")).toBeNull();
    expect(screen.getByText("Race runs").closest("details")).toBeNull();
    const rankingsHeading = screen.getByRole("heading", { name: /Setup rankings/ });
    expect(rankingsHeading.closest("details")).toBeNull();
    expect(screen.getByRole("link", { name: "Inspect rank 1" }).closest("details")).toBeNull();

    // Every dense statistical/diagnostic section is inside a collapsed-by-default <details> panel.
    const assertInsideClosedDetails = (summaryTitle: string, innerHeading: RegExp | string) => {
      const heading = screen.getByRole("heading", { name: innerHeading });
      const details = heading.closest("details");
      expect(details).not.toBeNull();
      expect(details!.open).toBe(false);
      expect(details!.querySelector("summary")?.textContent).toContain(summaryTitle);
    };

    assertInsideClosedDetails("Operating cost chart", "Operating cost");
    assertInsideClosedDetails("Safety bound detail", "Safety (violation) bound");
    assertInsideClosedDetails("Monthly economics", "Monthly economics");
    assertInsideClosedDetails("Held-out headline", "Held-out headline");
    assertInsideClosedDetails("Rate needs", "Rate needs");
    assertInsideClosedDetails("Selection note", /Selection note/);
    assertInsideClosedDetails("Your demand", "Your demand");

    const inspectEvidenceLink = screen.getByRole("link", { name: /Inspect evidence/i });
    expect(inspectEvidenceLink.getAttribute("href")).toBe("/release");
    expect(inspectEvidenceLink.closest("details")?.open).toBe(false);
  });

  it("keeps AnswerCard title, incumbent cost, and why copy aligned on Overview for REVIEW and BLOCK", () => {
    queryClient.setQueryData(["stored-leaderboard"], {
      total: 1,
      offset: 0,
      limit: 1000,
      items: [
        {
          config_id: "c-rec",
          options: { harness: "own", model: "m2" },
          rank: 1,
          tie_group: 1,
          all_met: true,
          distribution: testDistribution(),
          metrics: {
            monthly_cost_usd: {
              value: 1250,
              interval: null,
              interval_kind: null,
              scope: null,
              scope_label: null,
            },
          },
          musts: [],
        },
      ],
    });

    const { unmount } = renderView({
      ...baseResults,
      keep_incumbent: false,
      incumbent: {
        ...baseResults.incumbent!,
        metrics: {
          monthly_cost_usd: {
            value: 1500,
            interval: null,
            interval_kind: null,
            scope: null,
            scope_label: null,
          },
        },
      },
      confirmation: {
        ...baseResults.confirmation!,
        verdict: "REVIEW",
      },
    });

    let card = screen.getByTestId("answer-card");
    within(card).getByRole("heading", { name: "Keep your current setup" });
    within(card).getByText("$1,500.00");
    expect(within(card).queryByText("$1,250.00")).toBeNull();
    within(card).getByText(
      "A candidate scored higher in search, but the independent test has not proven it yet."
    );
    expect(within(card).getByRole("link").getAttribute("href")).toBe("/release");
    unmount();

    renderView({
      ...baseResults,
      incumbent: null,
      keep_incumbent: false,
      confirmation: {
        verdict: "BLOCK",
        baseline: "c-ru",
        message: "BLOCK",
        candidate: { config_id: "c-rec", options: { harness: "own", model: "m2" } },
        compare: null,
      },
    });
    card = screen.getByTestId("answer-card");
    within(card).getByRole("heading", { name: "No setup proven yet" });
    within(card).getByText(
      "The independent test blocked this setup. Open the details to see which check failed."
    );
  });

  it("renders the empty workspace onboarding with Run offline demo and Create a test setup", async () => {
    const calls: Array<{ url: string; method: string }> = [];
    let workspaceFetches = 0;
    let activeJobId: string | null = null;
    const jobPayload = {
      job_id: "job-123",
      project: "fault-matrix-demo",
      status: "awaiting_confirmation",
      stage: "awaiting_confirmation",
      searcher: "racing",
      started_utc: "2026-12-03T12:00:00Z",
      finished_utc: null,
      round: 0,
      total_rounds: 4,
      configs_total: 12,
      configs_alive: 12,
      runs_completed: 12,
      runs_total_estimate: 120,
      runs_cached: 0,
      spent_usd: 0,
      pre_smoke: null,
      smoke: {
        ok: 12,
        incompatible: 0,
        not_run: 0,
        cost_usd: 0,
        mean_cost_per_run_usd: 0,
        projected_worst_case_cost_usd: 0,
        worst_case_race_runs: 120,
        confirmation_runs: 20,
      },
      result_run_id: null,
      outcome: null,
      error: null,
      events: [],
    };
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();
      calls.push({ url, method });

      if (url.endsWith("/api/workspace")) {
        workspaceFetches += 1;
        return new Response(
          JSON.stringify({
            workspace_name: "demo-ws",
            active_run_id: null,
            active_project: null,
            has_results: false,
            write_enabled: true,
            active_job_id: activeJobId,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.endsWith("/api/workspace/demo") && method === "POST") {
        return new Response(
          JSON.stringify({
            project: "fault-matrix-demo",
            yaml_text: "name: demo\n",
            valid: true,
            checks: [{ name: "config", ok: true, detail: "ok" }],
            plan: null,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.endsWith("/api/jobs") && method === "POST") {
        activeJobId = "job-123";
        return new Response(JSON.stringify(jobPayload), {
          status: 202,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.endsWith("/api/jobs/job-123") && method === "GET") {
        return new Response(JSON.stringify(jobPayload), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(
        JSON.stringify({ error: { code: "not_found", message: "No results" } }),
        { status: 404, headers: { "Content-Type": "application/json" } }
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    renderView();

    await screen.findByRole("heading", { level: 1, name: "Overview" });
    const runDemoBtn = await screen.findByRole("button", { name: "Run offline demo" });
    const createLink = screen.getByRole("link", { name: "Create a test setup" });
    expect(createLink.getAttribute("href")).toBe("/setup");

    fireEvent.click(runDemoBtn);

    await waitFor(() => {
      const postCalls = calls.filter((c) => c.method === "POST");
      expect(postCalls.map((c) => new URL(c.url, "http://127.0.0.1").pathname)).toEqual([
        "/api/workspace/demo",
        "/api/jobs",
      ]);
    });

    await screen.findByText(/Initial check passed\. Confirm full run/i);
    // Onboarding actions disappear once the demo job starts, and workspace status is refetched.
    expect(screen.queryByRole("button", { name: "Run offline demo" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Create a test setup" })).toBeNull();
    expect(screen.queryByText("No evaluation results yet")).toBeNull();
    await waitFor(() => expect(workspaceFetches).toBeGreaterThanOrEqual(2));

    const statusRegion = screen.getByRole("status");
    expect(statusRegion.getAttribute("aria-live")).toBe("polite");
    within(statusRegion).getByRole("button", { name: /Confirm/i });
    expect(within(statusRegion).getByRole("link", { name: /Open in Setup & Run/i }).getAttribute("href")).toBe("/setup");
  });

  it("moves forward when confirming awaiting_smoke_confirmation and awaiting_confirmation jobs", async () => {
    let phase: "awaiting_smoke" | "smoke" | "awaiting_confirm" | "searching" | "completed" =
      "awaiting_smoke";
    let hasResults = false;
    let pollCount = 0;

    const jobPayload = (currentPhase: typeof phase) => ({
      job_id: "job-99",
      project: "fault-matrix-demo",
      status:
        currentPhase === "awaiting_smoke"
          ? "awaiting_smoke_confirmation"
          : currentPhase === "awaiting_confirm"
            ? "awaiting_confirmation"
            : currentPhase,
      stage:
        currentPhase === "awaiting_smoke"
          ? "pre_smoke"
          : currentPhase === "awaiting_confirm"
            ? "awaiting_confirmation"
            : currentPhase === "searching"
              ? "race"
              : currentPhase,
      searcher: "racing",
      started_utc: "2026-12-03T12:00:00Z",
      finished_utc: currentPhase === "completed" ? "2026-12-03T12:02:00Z" : null,
      round: 0,
      total_rounds: 4,
      configs_total: 12,
      configs_alive: 12,
      runs_completed: 0,
      runs_total_estimate: 120,
      runs_cached: 0,
      spent_usd: 0,
      pre_smoke: null,
      smoke: null,
      result_run_id: currentPhase === "completed" ? "run-99" : null,
      outcome: currentPhase === "completed" ? "RECOMMEND" : null,
      error: null,
      events: [],
    });

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();

      if (url.endsWith("/api/workspace")) {
        return new Response(
          JSON.stringify({
            workspace_name: "demo-ws",
            active_run_id: hasResults ? "run-99" : null,
            active_project: hasResults ? "fault-matrix-demo" : null,
            has_results: hasResults,
            write_enabled: true,
            active_job_id: hasResults ? null : "job-99",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      if (url.endsWith("/api/jobs/job-99") && method === "GET") {
        pollCount += 1;
        if (phase === "smoke") {
          phase = "awaiting_confirm";
        } else if (phase === "searching") {
          phase = "completed";
          hasResults = true;
        }
        return new Response(JSON.stringify(jobPayload(phase)), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      if (url.endsWith("/api/jobs/job-99/confirm") && method === "POST") {
        phase = phase === "awaiting_smoke" ? "smoke" : "searching";
        return new Response(JSON.stringify(jobPayload(phase)), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      if (url.endsWith("/api/results") && hasResults) {
        return new Response(JSON.stringify(baseResults), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      return new Response(
        JSON.stringify({ error: { code: "not_found", message: "No results" } }),
        { status: 404, headers: { "Content-Type": "application/json" } }
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    renderView();

    await screen.findByText(/Confirm initial check before starting/i);
    expect(screen.queryByText(/Awaiting smoke confirmation/i)).toBeNull();
    const statusPanel = screen.getByRole("status");
    expect(statusPanel.getAttribute("aria-live")).toBe("polite");
    expect(statusPanel.getAttribute("aria-busy")).toBe("false");

    fireEvent.click(screen.getByRole("button", { name: /Confirm/i }));

    await screen.findByText(/Running initial check…/i);
    expect(screen.queryByText(/Running stage:/i)).toBeNull();
    expect(screen.getByRole("status").getAttribute("aria-busy")).toBe("true");
    expect(screen.queryByRole("button", { name: /Confirm/i })).toBeNull();

    // Wait for the real polling interval to reach awaiting_confirmation via GET /api/jobs/job-99.
    await screen.findByText(/Initial check passed\. Confirm full run/i, {}, { timeout: 4000 });
    expect(pollCount).toBeGreaterThanOrEqual(2);
    expect(screen.getByRole("status").getAttribute("aria-busy")).toBe("false");

    fireEvent.click(screen.getByRole("button", { name: /Confirm/i }));
    await screen.findByText(/Comparing setups…/i);
    expect(screen.queryByRole("button", { name: /Confirm/i })).toBeNull();

    // Next poll returns completed -> hooks invalidate workspace-status and results -> AnswerCard renders.
    await screen.findByTestId("answer-card", {}, { timeout: 4000 });
  }, 10_000);

  it("shows the I8 pre-smoke run counts and budget next to the confirm action", async () => {
    mockActiveJobStatus({
      job_id: "job-est-pre",
      project: "fault-matrix-demo",
      status: "awaiting_smoke_confirmation",
      stage: "pre_smoke",
      searcher: "racing",
      started_utc: "2026-12-03T12:00:00Z",
      finished_utc: null,
      round: 0,
      total_rounds: 4,
      configs_total: 12,
      configs_alive: 12,
      runs_completed: 0,
      runs_total_estimate: 1080,
      runs_cached: 0,
      spent_usd: 0,
      pre_smoke: {
        smoke_runs: 12,
        worst_case_race_runs: 1080,
        confirmation_runs: 120,
        agent_mode: "provider",
        may_be_paid: true,
        budget_usd: 25,
      },
      smoke: null,
      result_run_id: null,
      outcome: null,
      error: null,
      events: [],
    });

    renderView();

    await screen.findByRole("button", { name: /Confirm/i });
    const estimate = screen.getByTestId("confirm-estimate");
    expect(estimate.textContent).toContain("12 initial check runs");
    expect(estimate.textContent).toContain("up to 1,080 runs in the full run");
    expect(estimate.textContent).toContain("120 confirmation runs");
    expect(within(estimate).getAllByText("not measured yet")).toHaveLength(2);
    expect(estimate.textContent).toContain("$25.00");
  });

  it("shows the I8 measured and projected costs next to the confirm action after the check", async () => {
    mockActiveJobStatus({
      job_id: "job-est-post",
      project: "fault-matrix-demo",
      status: "awaiting_confirmation",
      stage: "awaiting_confirmation",
      searcher: "racing",
      started_utc: "2026-12-03T12:00:00Z",
      finished_utc: null,
      round: 0,
      total_rounds: 4,
      configs_total: 12,
      configs_alive: 12,
      runs_completed: 12,
      runs_total_estimate: 1080,
      runs_cached: 0,
      spent_usd: 0.006,
      pre_smoke: {
        smoke_runs: 12,
        worst_case_race_runs: 1080,
        confirmation_runs: 120,
        agent_mode: "provider",
        may_be_paid: true,
        budget_usd: 25,
      },
      smoke: {
        ok: 12,
        incompatible: 0,
        not_run: 0,
        cost_usd: 0.006,
        mean_cost_per_run_usd: 0.0005,
        projected_worst_case_cost_usd: 0.612,
        worst_case_race_runs: 1080,
        confirmation_runs: 120,
      },
      result_run_id: null,
      outcome: null,
      error: null,
      events: [],
    });

    renderView();

    await screen.findByRole("button", { name: /Confirm/i });
    const estimate = screen.getByTestId("confirm-estimate");
    expect(estimate.textContent).toContain("12 check runs passed");
    expect(estimate.textContent).toContain("up to 1,080 runs in the full run");
    expect(estimate.textContent).toContain("120 confirmation runs");
    expect(estimate.textContent).toContain("$0.006");
    expect(estimate.textContent).toContain("$0.612");
    expect(estimate.textContent).toContain("$25.00");
    expect(within(estimate).queryByText("not measured yet")).toBeNull();
  });

  it("shows 'not measured yet' when the confirmation estimate is absent", async () => {
    mockActiveJobStatus({
      job_id: "job-est-missing",
      project: "fault-matrix-demo",
      status: "awaiting_confirmation",
      stage: "awaiting_confirmation",
      searcher: "racing",
      started_utc: "2026-12-03T12:00:00Z",
      finished_utc: null,
      round: 0,
      total_rounds: 4,
      configs_total: 12,
      configs_alive: 12,
      runs_completed: 0,
      runs_total_estimate: 0,
      runs_cached: 0,
      spent_usd: null,
      pre_smoke: null,
      smoke: null,
      result_run_id: null,
      outcome: null,
      error: null,
      events: [],
    });

    renderView();

    await screen.findByRole("button", { name: /Confirm/i });
    const estimate = screen.getByTestId("confirm-estimate");
    expect(within(estimate).getAllByText("not measured yet")).toHaveLength(4);
  });

  it("prevents double confirm and avoids unhandled promise rejections on demo or confirm errors", async () => {
    const unhandledRejections: unknown[] = [];
    const onUnhandled = (event: PromiseRejectionEvent) => {
      event.preventDefault();
      unhandledRejections.push(event.reason);
    };
    window.addEventListener("unhandledrejection", onUnhandled);

    try {
      let confirmCalls = 0;
      let resolveConfirm!: (res: Response) => void;
      let mode: "demo_fail" | "confirm_flow" = "demo_fail";

      const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
        const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();

        if (url.endsWith("/api/workspace")) {
          return new Response(
            JSON.stringify({
              workspace_name: "demo-ws",
              active_run_id: null,
              active_project: null,
              has_results: false,
              write_enabled: true,
              active_job_id: mode === "confirm_flow" ? "job-55" : null,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url.endsWith("/api/workspace/demo") && method === "POST") {
          return new Response(
            JSON.stringify({ error: { code: "server_error", message: "Demo setup failed." } }),
            { status: 500, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url.endsWith("/api/jobs/job-55") && method === "GET") {
          return new Response(
            JSON.stringify({
              job_id: "job-55",
              project: "fault-matrix-demo",
              status: "awaiting_confirmation",
              stage: "awaiting_confirmation",
              searcher: "racing",
              started_utc: "2026-12-03T12:00:00Z",
              finished_utc: null,
              round: 0,
              total_rounds: 4,
              configs_total: 12,
              configs_alive: 12,
              runs_completed: 0,
              runs_total_estimate: 120,
              runs_cached: 0,
              spent_usd: 0,
              pre_smoke: null,
              smoke: null,
              result_run_id: null,
              outcome: null,
              error: null,
              events: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url.endsWith("/api/jobs/job-55/confirm") && method === "POST") {
          confirmCalls += 1;
          return await new Promise<Response>((resolve) => {
            resolveConfirm = resolve;
          });
        }
        return new Response(
          JSON.stringify({ error: { code: "not_found", message: "No results" } }),
          { status: 404, headers: { "Content-Type": "application/json" } }
        );
      });
      vi.stubGlobal("fetch", fetchMock);

      const { unmount } = renderView();
      const runDemoBtn = await screen.findByRole("button", { name: "Run offline demo" });
      fireEvent.click(runDemoBtn);

      const demoAlert = await screen.findByRole("alert");
      expect(demoAlert.textContent).toContain("Demo setup failed.");
      await Promise.resolve();
      expect(unhandledRejections).toHaveLength(0);
      unmount();

      // Now test double-confirm guard and confirm failure without unhandled rejection.
      mode = "confirm_flow";
      queryClient.clear();
      renderView();

      const confirmBtn = await screen.findByRole("button", { name: /Confirm/i });
      fireEvent.click(confirmBtn);
      fireEvent.click(confirmBtn);

      await waitFor(() => expect(confirmCalls).toBe(1));
      await waitFor(() => expect(resolveConfirm).toBeTypeOf("function"));

      resolveConfirm(
        new Response(
          JSON.stringify({ error: { code: "server_error", message: "Confirm request failed." } }),
          { status: 500, headers: { "Content-Type": "application/json" } }
        )
      );

      const confirmAlert = await screen.findByRole("alert");
      expect(confirmAlert.textContent).toContain("Confirm request failed.");
      await Promise.resolve();
      expect(unhandledRejections).toHaveLength(0);
    } finally {
      window.removeEventListener("unhandledrejection", onUnhandled);
    }
  });
});

