import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router";

vi.mock("../components/chart/EChart", () => ({
  EChart: (props: { ariaLabel: string }) => (
    <div role="img" data-testid="mock-echart" aria-label={props.ariaLabel} />
  ),
}));

import { ReleaseAssuranceView } from "./ReleaseAssuranceView";
import type { ResultsResponse } from "../api/queries";
import { testDistribution } from "../test-utils";

const judge: NonNullable<ResultsResponse["judge"]> = {
  model: "mistral-large-judge",
  host: "api.mistral.ai",
  prompt_sha256: "b".repeat(64),
  repeats: 3,
  answers: 100,
  splits: 11,
  cannot: 1,
  errors: 1,
  split_rate: 0.11,
  cannot_rate: 0.01,
  error_rate: 0.01,
  calibrated: true,
  agreement: 0.88,
  kappa: 0.74,
  kappa_ci: [0.61, 0.86],
  cost_usd: 1.2,
  agent_cost_usd: 0.0123,
  allow_ship: true,
  ship_cap_reason: "",
  vendor_warnings: [],
  honest_limit:
    "correctness bounds ignore judge error; judge agreement 88% (κ 0.74) on 25 human grades",
  rules: { "refuses-politely-and-asks-3f9a1c02": { judged: 4, passed: 3, pass_rate: 0.75 } },
};

const results: ResultsResponse = {
  factors: { model: ["m1"] },
  outcome: "RECOMMEND",
  keep_incumbent: false,
  recommendation: {
    config_id: "c-rec",
    options: { model: "m1" },
    keep_incumbent: false,
    message: "SHIP: recommend c-rec",
  },
  incumbent: null,
  leading: null,
  runner_up: null,
  confirmation: {
    verdict: "SHIP",
    baseline: "c-inc",
    message: "SHIP: recommend c-rec over c-inc",
    candidate: null,
    compare: null,
  },
  counts: {
    combinations: 1,
    configurations: 1,
    held_out_scenarios: 1,
    incompatible_smoke: 0,
    race_scenarios: 1,
    removed_by_exclude: 0,
    removed_by_fact_must: 0,
    runs_cached: 0,
    runs_confirm: 2,
    runs_race: 2,
    runs_started: 4,
  },
  demand: {},
  diagnostics: null,
  factor_effects: null,
  headline: {
    distribution: testDistribution(),
    config_id: "c-rec",
    label: "held-out (confirmation runs only)",
    scenarios: 1,
    runs: 2,
    metrics: { correctness: 0.92 },
    rate_needs: {},
  },
  headline_note: null,
  holdout_needs: [],
  inputs: {} as ResultsResponse["inputs"],
  metrics: [],
  provisional_reason: null,
  safety: null,
  racing_rounds: null,
  selection_note: null,
  judge,
};

function renderRelease(payload: ResultsResponse) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes("/api/status")) {
        return new Response(
          JSON.stringify({
            fault_matrix_version: "0.1.0",
            schema_version: 3,
            sha256: "sha",
            modified_utc: "2026-11-18T08:21:05Z",
            provisional: false,
            provisional_reason: null,
            warnings: [],
            reload_warning: null,
            searcher: null,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.includes("/api/results")) {
        return new Response(JSON.stringify(payload), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response("Not found", { status: 404 });
    })
  );

  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/release", element: <ReleaseAssuranceView /> }], {
    initialEntries: ["/release"],
  });

  return render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  );
}

describe("Release Assurance: the judge row", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("shows the judge section with the pass rate per rule and the honest limit", async () => {
    renderRelease(results);

    expect(await screen.findByRole("heading", { level: 2, name: "Judge" })).toBeDefined();
    expect(screen.getByText("mistral-large-judge")).toBeDefined();
    expect(screen.getByText("refuses-politely-and-asks-3f9a1c02")).toBeDefined();
    expect(screen.getByText("75.0%")).toBeDefined();
    expect(screen.getByText(judge.honest_limit)).toBeDefined();
  });

  it("shows nothing when the results file has no judge", async () => {
    renderRelease({ ...results, judge: null });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Release Assurance" })
    ).toBeDefined();
    expect(screen.queryByRole("heading", { level: 2, name: "Judge" })).toBeNull();
    expect(screen.queryByText("Judged answers")).toBeNull();
  });
});
