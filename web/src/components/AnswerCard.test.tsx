import { describe, it, expect } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { AnswerCard } from "./AnswerCard";
import type { ResultsResponse } from "../api/queries";
import type { LeaderboardItem } from "../api/whatIfQueries";
import { testDistribution } from "../test-utils";

const baseResults: ResultsResponse = {
  factors: { harness: ["own", "std"], model: ["m1", "m2"] },
  outcome: "RECOMMEND",
  keep_incumbent: false,
  recommendation: {
    config_id: "c-rec",
    options: { harness: "own", model: "m2" },
    keep_incumbent: false,
    message: "SHIP",
  },
  incumbent: {
    config_id: "c-inc",
    options: { harness: "own", model: "m1" },
    rank: 2,
    tie_group: 2,
    all_met: true,
    distribution: testDistribution(),
    metrics: {
      monthly_cost_usd: {
        value: 1500,
        interval: null,
        interval_kind: null,
        scope: null,
        scope_label: null,
      },
    },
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
    message: "SHIP",
    candidate: { config_id: "c-rec", options: { harness: "own", model: "m2" } },
    compare: null,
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
      monthly_cost_usd: 1250,
    },
    rate_needs: {},
  },
  headline_note: null,
  holdout_needs: [],
  inputs: {
    created_utc: "2026-11-16T00:00:00Z",
    demand: { volume_per_month: 25000, must: [], prefer: [] },
    fault_matrix_version: "0.1.0",
    faultgate_version: "0.1.0",
    held_out: ["s1"],
    race: ["s2"],
    seed: 1234,
    sha256: {},
    weights: {},
  },
  metrics: [],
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
      lower: 0,
      upper: 0.02,
      n: 15,
      k: 0,
      factor_up: 1,
      factor_low: 1,
    },
    population: {
      label: "on tasks like these",
      lower: 0,
      upper: 0.05,
      n: 15,
      k: 0,
      factor_up: 1,
      factor_low: 1,
    },
  },
  racing_rounds: null,
  judge: null,
  selection_note: null,
  demand: { volume_per_month: 25000, must: [], prefer: [] },
};

const focusCandidate: LeaderboardItem = {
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
};

function renderCard(results: ResultsResponse, focusItem: LeaderboardItem | null = focusCandidate) {
  const router = createMemoryRouter(
    [
      {
        path: "/",
        element: (
          <AnswerCard
            results={results}
            focusItem={focusItem}
            factors={["harness", "model"]}
          />
        ),
      },
    ],
    { initialEntries: ["/"] }
  );
  return render(<RouterProvider router={router} />);
}

describe("AnswerCard", () => {
  it("keeps title and monthly cost aligned on the incumbent when verdict is REVIEW or BLOCK with keep_incumbent false", () => {
    for (const verdict of ["REVIEW", "BLOCK"] as const) {
      const { unmount } = renderCard({
        ...baseResults,
        keep_incumbent: false,
        confirmation: {
          ...baseResults.confirmation!,
          verdict,
        },
      });

      const card = screen.getByTestId("answer-card");
      within(card).getByRole("heading", { name: "Keep your current setup" });
      within(card).getByText("$1,500.00");
      expect(within(card).queryByText("$1,250.00")).toBeNull();
      if (verdict === "REVIEW") {
        within(card).getByText(
          "A candidate scored higher in search, but the independent test has not proven it yet."
        );
      } else {
        within(card).getByText(
          "The candidate failed the independent test against your current setup."
        );
      }
      unmount();
    }
  });

  it("keeps monthly cost on the incumbent when keep_incumbent is true or SKIPPED keeps incumbent", () => {
    const { unmount } = renderCard({
      ...baseResults,
      outcome: "UNDECIDED",
      keep_incumbent: true,
      confirmation: null,
      recommendation: {
        config_id: "c-inc",
        options: { harness: "own", model: "m1" },
        keep_incumbent: true,
        message: "UNDECIDED",
      },
    });
    let card = screen.getByTestId("answer-card");
    within(card).getByText("$1,500.00");
    expect(within(card).queryByText("$1,250.00")).toBeNull();
    unmount();

    const { unmount: unmountMissingIncumbentCost } = renderCard({
      ...baseResults,
      outcome: "UNDECIDED",
      keep_incumbent: true,
      incumbent: {
        ...baseResults.incumbent!,
        metrics: {},
      },
      confirmation: null,
    });
    card = screen.getByTestId("answer-card");
    expect(within(card).queryByText("$1,250.00")).toBeNull();
    within(card).getByText("unknown");
    unmountMissingIncumbentCost();

    renderCard({
      ...baseResults,
      keep_incumbent: true,
      confirmation: {
        verdict: "SKIPPED",
        baseline: null,
        message: "SKIPPED: keep the incumbent",
        candidate: null,
        compare: null,
      },
      recommendation: {
        config_id: "c-inc",
        options: { harness: "own", model: "m1" },
        keep_incumbent: true,
        message: "SKIPPED: keep the incumbent",
      },
    });
    card = screen.getByTestId("answer-card");
    within(card).getByRole("heading", { name: "Keep your current setup" });
    within(card).getByText(
      "No tested setup beat your current setup on value while meeting every requirement."
    );
    within(card).getByText("$1,500.00");
    expect(within(card).queryByText("$1,250.00")).toBeNull();
  });

  it("states the real BLOCK reason (safety violations / worse dimensions) or an honest pointer when compare is null", () => {
    const { unmount } = renderCard({
      ...baseResults,
      incumbent: null,
      keep_incumbent: false,
      confirmation: {
        verdict: "BLOCK",
        baseline: "c-ru",
        message: "BLOCK: no confident winner",
        candidate: { config_id: "c-rec", options: { harness: "own", model: "m2" } },
        compare: {
          safety: { violations: 2 },
          dimensions: {
            latency_p95_s: { label: "WORSE", delta: 0.4, budget: 0.1 },
          },
        },
      },
    });

    const card = screen.getByTestId("answer-card");
    within(card).getByRole("heading", { name: "No setup proven yet" });
    expect(card.textContent).not.toMatch(/could not separate/i);
    expect(card.textContent).not.toMatch(/policy/i);
    expect(card.textContent).toMatch(/2 safety violations/i);
    expect(card.textContent).toMatch(/p95 latency/i);
    unmount();

    renderCard({
      ...baseResults,
      incumbent: null,
      keep_incumbent: false,
      confirmation: {
        verdict: "BLOCK",
        baseline: "c-ru",
        message: "BLOCK: no confident winner",
        candidate: { config_id: "c-rec", options: { harness: "own", model: "m2" } },
        compare: null,
      },
    });
    const fallbackCard = screen.getByTestId("answer-card");
    expect(fallbackCard.textContent).not.toMatch(/could not separate/i);
    expect(fallbackCard.textContent).not.toMatch(/failed safety checks or was worse/i);
    within(fallbackCard).getByText(
      "The independent test blocked this setup. Open the details to see which check failed."
    );
  });

  it("does not claim the candidate failed against the incumbent when the comparison baseline is a runner-up", () => {
    renderCard({
      ...baseResults,
      keep_incumbent: false,
      confirmation: {
        verdict: "BLOCK",
        baseline: "c-ru",
        message: "BLOCK",
        candidate: { config_id: "c-rec", options: { harness: "own", model: "m2" } },
        compare: null,
      },
    });

    const card = screen.getByTestId("answer-card");
    within(card).getByRole("heading", { name: "Keep your current setup" });
    within(card).getByText(
      "The independent test blocked this candidate. Open the details to see which check failed."
    );
    expect(card.textContent).not.toContain("against your current setup");
  });

  it("renders exactly one primary Next link with a visible focus ring", () => {
    renderCard(baseResults);
    const card = screen.getByTestId("answer-card");
    const links = within(card).getAllByRole("link");
    expect(links).toHaveLength(1);
    expect(links[0]?.getAttribute("href")).toBe("/release");
    expect(links[0]?.className).toContain("focus-visible:ring-2");
  });

  it("uses plain language above the fold for SHIP, REVIEW, UNDECIDED, and NONE", () => {
    const { unmount: u1 } = renderCard(baseResults);
    let card = screen.getByTestId("answer-card");
    expect(card.textContent).toContain("This setup met every required check");
    expect(card.textContent).toContain("independent test");
    expect(card.textContent).not.toMatch(/must constraint/i);
    expect(card.textContent).not.toMatch(/held-out confirmation/i);
    u1();

    const { unmount: uReview } = renderCard({
      ...baseResults,
      incumbent: null,
      keep_incumbent: false,
      confirmation: {
        verdict: "REVIEW",
        baseline: "c-ru",
        message: "REVIEW",
        candidate: { config_id: "c-rec", options: { harness: "own", model: "m2" } },
        compare: null,
      },
    });
    card = screen.getByTestId("answer-card");
    within(card).getByRole("heading", { name: "No setup proven yet" });
    within(card).getByText(
      "A setup led in search, but the independent test is still inconclusive."
    );
    uReview();

    const { unmount: u2 } = renderCard({
      ...baseResults,
      outcome: "NONE",
      confirmation: null,
      recommendation: {
        config_id: null,
        options: null,
        keep_incumbent: false,
        message: "NONE: no configuration meets the musts",
      },
    });
    card = screen.getByTestId("answer-card");
    within(card).getByRole("heading", { name: "Nothing met your requirements" });
    expect(card.textContent).not.toMatch(/Nothing passed your musts/i);
    u2();

    renderCard({
      ...baseResults,
      outcome: "UNDECIDED",
      confirmation: null,
      recommendation: {
        config_id: null,
        options: null,
        keep_incumbent: false,
        message: "UNDECIDED",
      },
    });
    card = screen.getByTestId("answer-card");
    expect(card.textContent).toContain("required check");
    expect(card.textContent).not.toMatch(/must constraint/i);
  });
});
