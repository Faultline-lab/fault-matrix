import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router";

vi.mock("../components/chart/EChart", () => ({
  EChart: (props: { ariaLabel: string }) => (
    <div role="img" data-testid="mock-echart" aria-label={props.ariaLabel} />
  ),
}));

import { ReleaseAssuranceView } from "./ReleaseAssuranceView";
import { ReliabilityView } from "./ReliabilityView";
import {
  SECTION_HEADING_CLASS,
  SECTION_MINOR_HEADING_CLASS,
  SECTION_SUBHEADING_CLASS,
} from "../components/ui/panel";
import type { ResultsResponse } from "../api/queries";
import { at, testDistribution } from "../test-utils";

const results: ResultsResponse = {
  factors: { harness: ["own", "std"], model: ["m1"] },
  outcome: "RECOMMEND",
  keep_incumbent: true,
  recommendation: {
    config_id: "c-rec",
    options: { harness: "own", model: "m1" },
    keep_incumbent: true,
    message: "SHIP: recommend c-rec",
  },
  incumbent: {
    config_id: "c-inc",
    options: { harness: "std", model: "m1" },
    rank: 2,
    tie_group: 2,
    all_met: true,
    distribution: testDistribution(),
    metrics: {},
    musts: [],
  },
  leading: null,
  runner_up: null,
  confirmation: {
    verdict: "REVIEW",
    baseline: "c-inc",
    message: "REVIEW: keep incumbent",
    candidate: null,
    compare: null,
  },
  counts: {
    combinations: 2,
    configurations: 2,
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
  demand: {},
  diagnostics: {
    recommended: {
      race: {
        scenarios: 4,
        seeds: 2,
        sigma_w2: 0.0142,
        tau2: 0.0381,
        icc: 0.728,
        design_effect: 2.456,
      },
      held_out: null,
    },
    incumbent: null,
    pairing: {
      rho: 0.42,
      s1_2: 0.12,
      s2_2: 0.2,
      variance_ratio: 0.61,
      removed_pct: 39.4,
    },
  },
  factor_effects: null,
  headline: {
   distribution: testDistribution(),
    config_id: "c-rec",
    label: "held-out (confirmation runs only)",
    scenarios: 5,
    runs: 15,
    metrics: { correctness: 0.92 },
    rate_needs: {
      correctness: {
        limit: 0.15,
        alpha: 0.05,
        deciding_scope: "scenario_set",
        scope_label: "on your scenario set",
        status: "met",
        scenario_set: {
          label: "on your scenario set",
          lower: 0.005,
          upper: 0.258,
          n: 36,
          k: 2,
          factor_up: 1.0,
          factor_low: 1.0,
        },
        population: {
          label: "on tasks like these",
          lower: 0.000123,
          upper: 0.547,
          n: 36,
          k: 2,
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
      limit: 0.15,
      alpha: 0.05,
      lower: 0.005,
      upper: 0.258,
      scope: "scenario_set",
      scope_label: "on your scenario set",
      status: "met",
      needed: null,
      unit: "runs",
      note: null,
    },
  ],
  inputs: {} as ResultsResponse["inputs"],
  metrics: [
    {
      name: "correctness",
      direction: "higher",
      unit: "ratio",
      kind: "rate",
      default_tie: 0,
      default_tie_relative: false,
    },
  ],
  provisional_reason: null,
  safety: {
    config_id: "c-rec",
    basis: "held_out",
    confidence: 0.95,
    deciding_scope: "scenario_set",
    violations: 0,
    runs: 36,
    scenarios: 12,
    scenario_set: {
      label: "on your scenario set",
      lower: 0,
      upper: 0.008,
      n: 36,
      k: 0,
      factor_up: 1.0,
      factor_low: 1.0,
    },
    population: {
      label: "on tasks like these",
      lower: 0,
      upper: 0.014,
      n: 36,
      k: 0,
      factor_up: 1.0,
      factor_low: 1.0,
    },
  },
  racing_rounds: null,
  judge: null,
  selection_note: null,
};

function renderView(
  path: "release" | "reliability",
  element: React.ReactElement,
  payload: ResultsResponse = results
) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes("/api/status")) {
        return new Response(
          JSON.stringify({
            fault_matrix_version: "0.1.0",
            schema_version: 3,
            sha256: "sha",
            modified_utc: "2026-11-16T08:21:05Z",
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
  const router = createMemoryRouter([{ path, element }], {
    initialEntries: [`/${path}`],
  });

  return render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  );
}

describe("Release Assurance view", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("renders one h1, its document title and exactly one data-ready element", async () => {
    const { container } = renderView("release", <ReleaseAssuranceView />);

    expect(
      await screen.findByRole("heading", { level: 1, name: "Release Assurance" })
    ).toBeDefined();
    expect(document.title).toBe("Release Assurance - Fault-Matrix");
    await waitFor(() => expect(container.querySelectorAll("[data-ready]").length).toBe(1));
  });

  it("shows the verdict sentence, the two stacks, the scorecard and the held-out needs", async () => {
    const { container } = renderView("release", <ReleaseAssuranceView />);

    // The sentence is split around the honestly-unknown candidate stack.
    await waitFor(() =>
      expect(container.textContent).toContain(
        "Keep harness=std, model=m1. unknown looks better but is not proven yet"
      )
    );
    expect(screen.getByText("Incumbent (kept)")).toBeDefined();
    const candidateRow = screen.getByText("Candidate").closest("div") as HTMLElement;
    expect(within(candidateRow).getByText("REVIEW")).toBeDefined();
    expect(screen.getByText("No confirmation scorecard: REVIEW: keep incumbent")).toBeDefined();
    expect(screen.getByText("5 scenarios")).toBeDefined();
    expect(screen.getByText("15 runs")).toBeDefined();
    expect(screen.getByText("report only: it does not change the recommendation")).toBeDefined();
    // The held-out need limit is a failure-rate number, with the API's own format.
    expect(screen.getByText("failure-rate limit 15.0%")).toBeDefined();
  });

  it("shows both scope bounds for every rate need above the report-only table", async () => {
    const { container } = renderView("release", <ReleaseAssuranceView />);

    expect(await screen.findByText("Rate needs")).toBeDefined();
    // Both scopes: the report-only table shows the deciding scope's bound only.
    expect(container.querySelectorAll("[data-scope-bounds]").length).toBeGreaterThan(0);
    expect(screen.getAllByText("on tasks like these").length).toBeGreaterThan(0);
    expect(screen.getAllByText("deciding").length).toBeGreaterThan(0);
  });

  it("says the confirmation was not executed only when there is no compare dict", async () => {
    const { unmount } = renderView("release", <ReleaseAssuranceView />, {
      ...results,
      confirmation: { ...results.confirmation!, compare: {} },
    });

    await screen.findByText("Confirmation comparison");
    expect(
      screen.queryByText("Held-out confirmation was not executed for this run.")
    ).toBeNull();
    unmount();

    renderView("release", <ReleaseAssuranceView />, {
      ...results,
      confirmation: null,
    });
    expect(
      await screen.findByText("Held-out confirmation was not executed for this run.")
    ).toBeDefined();
  });

  it("keeps each result badge on its own line in the comparison rows", async () => {
    const compare = {
      dimensions: {
        correctness: { label: "BETTER", delta: 0.06, ci: [0.01, 0.11], budget: 0.01 },
        cost: { label: "INCONCLUSIVE", delta: -0.28, ci: null, budget: 0.05 },
      },
    };
    const { container } = renderView("release", <ReleaseAssuranceView />, {
      ...results,
      confirmation: { ...results.confirmation!, compare },
    });

    await screen.findByText("Confirmation comparison");
    const rows = Array.from(container.querySelectorAll("[data-dimension]"));
    expect(rows.length).toBe(2);
    for (const row of rows) {
      // The change and its badge share one non-wrapping line, so a row never
      // wraps its badge under the change (the zig-zag of 1024x768/release.png).
      const block = row.querySelector("[data-change-block]");
      expect(block).not.toBeNull();
      expect(block?.className).toContain("whitespace-nowrap");
      expect(block?.className).toContain("flex");
      expect(block?.className).not.toContain("flex-wrap");
    }
  });

  it("wraps every empty confirmation and held-out message in the same Panel card", async () => {
    renderView("release", <ReleaseAssuranceView />, {
      ...results,
      confirmation: null,
      headline: null,
      headline_note: "not enough held-out runs",
      holdout_needs: [],
    });

    const confirmation = await screen.findByText(
      "Held-out confirmation was not executed for this run."
    );
    expect(confirmation.closest(".border-border-hairline")).not.toBeNull();

    const headlineNote = await screen.findByText("not enough held-out runs");
    expect(headlineNote.closest(".border-border-hairline")).not.toBeNull();

    // An empty held-out needs list is a clean panel, not a 7-column table that
    // clips "No held-out needs recorded" at 390px.
    const needs = await screen.findByText("No held-out needs recorded");
    expect(needs.closest(".border-border-hairline")).not.toBeNull();
    expect(needs.closest("table")).toBeNull();
  });

  it("shows the safety bound with both scopes and the zero-violation sentence", async () => {    renderView("release", <ReleaseAssuranceView />);

    expect(await screen.findByText("Safety (violation) bound")).toBeDefined();
    expect(screen.getByText("0 violations")).toBeDefined();
    expect(screen.getByText("36 runs")).toBeDefined();
    expect(screen.getByText("Zero violations seen is not zero risk")).toBeDefined();
    expect(screen.getAllByText("on your scenario set").length).toBeGreaterThan(0);
    expect(screen.getAllByText("on tasks like these").length).toBeGreaterThan(0);
  });
});

describe("Stress & Reliability view", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("renders one h1, its document title and exactly one data-ready element", async () => {
    const { container } = renderView("reliability", <ReliabilityView />);

    expect(
      await screen.findByRole("heading", { level: 1, name: "Stress & Reliability" })
    ).toBeDefined();
    expect(document.title).toBe("Stress & Reliability - Fault-Matrix");
    await waitFor(() => expect(container.querySelectorAll("[data-ready]").length).toBe(1));
  });

  it("takes every heading size from the shared section classes, one per level (V2-12)", async () => {
    const { container } = renderView("reliability", <ReliabilityView />);
    await screen.findByText("Rate needs");

    const byLevel = (level: number) =>
      Array.from(container.querySelectorAll<HTMLElement>(`h${level}`));
    const h2 = byLevel(2);
    const h3 = byLevel(3);
    const h4 = byLevel(4);

    expect(h2.length, "the page sections").toBeGreaterThanOrEqual(3);
    expect(h3.length, "the variance blocks").toBeGreaterThan(0);
    expect(h4.length, "the race/held-out labels").toBeGreaterThan(0);

    for (const heading of h2) expect(heading.className).toBe(SECTION_HEADING_CLASS);
    for (const heading of h3) expect(heading.className).toBe(SECTION_SUBHEADING_CLASS);
    for (const heading of h4) expect(heading.className).toBe(SECTION_MINOR_HEADING_CLASS);
  });

  it("shows every rate need with both scope bounds and the API's limit", async () => {
    renderView("reliability", <ReliabilityView />);

    expect((await screen.findAllByText("failure-rate bound", { exact: false })).length).toBeGreaterThan(0);
    expect(screen.getByText("limit 15.0%")).toBeDefined();
    expect(screen.getByText("[0.5%, 25.8%]")).toBeDefined();
    expect(screen.getByText("[0.0123%, 54.7%]")).toBeDefined();
    expect(screen.getAllByText("deciding").length).toBeGreaterThan(0);
    expect(screen.getAllByText("on your scenario set").length).toBeGreaterThan(0);
    expect(screen.getAllByText("on tasks like these").length).toBeGreaterThan(0);
  });

  it("shows the unequal weights line and formats a weighted k in the bound chart", async () => {
    const need = at(Object.values(results.headline!.rate_needs), 0);
    const weighted: ResultsResponse = {
      ...results,
      headline: {
        ...results.headline!,
        rate_needs: {
          correctness: {
            ...need,
            population: { ...need.population, k: 0.6666666666666666, factor_up: 1.565217 },
          },
        },
      },
    };
    renderView("reliability", <ReliabilityView />, weighted);

    expect(
      (await screen.findAllByText(/weights unequal: bound widened by a factor of up to 1\.565/))
        .length
    ).toBeGreaterThan(0);
    expect(screen.getAllByText(/k≈0\.667/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/k=≈/)).toBeNull();
    expect(screen.queryByText(/0\.666667/)).toBeNull();
  });

  it("says unknown, never 'no rate needs', when the headline is absent", async () => {
    renderView("reliability", <ReliabilityView />, {
      ...results,
      headline: null,
      headline_note: "not enough held-out runs",
      diagnostics: null,
    });

    expect(await screen.findByText("Rate needs")).toBeDefined();
    expect(screen.queryByText("No rate needs specified in demand.")).toBeNull();
    expect(
      document.querySelector('[aria-description="not enough held-out runs"]')
    ).not.toBeNull();
  });

  it("shows the headline note as a visible Panel, not a bare unknown on the canvas", async () => {
    renderView("reliability", <ReliabilityView />, {
      ...results,
      headline: null,
      headline_note: "not enough held-out runs",
      diagnostics: null,
    });

    expect(await screen.findByText("Rate needs")).toBeDefined();
    const note = screen.getByText("not enough held-out runs");
    expect(note.closest(".border-border-hairline")).not.toBeNull();
    expect(
      document.querySelector('[aria-description="not enough held-out runs"]')
    ).not.toBeNull();
  });

  it("names the variance diagnostics in words and keeps the raw API key available", async () => {
    renderView("reliability", <ReliabilityView />);

    expect(await screen.findByText("Within-scenario variance")).toBeDefined();
    expect(screen.getByText("Between-scenario variance")).toBeDefined();
    expect(screen.getByText("Intraclass correlation")).toBeDefined();

    const raw = screen.getByText("sigma_w2");
    expect(raw.textContent).toBe("sigma_w2");
    expect(raw.getAttribute("title")).toBe("sigma_w2");
  });

  it("keeps the 'no rate needs' sentence when the headline exists and its map is empty", async () => {
    renderView("reliability", <ReliabilityView />, {
      ...results,
      headline: { ...results.headline!, rate_needs: {} },
    });

    expect(
      await screen.findByText("No rate needs specified in demand.")
    ).toBeDefined();
  });

  it("states one weights line when the two factors differ below the printed precision", async () => {
    const need = at(Object.values(results.headline!.rate_needs), 0);
    const nearlyEqual: ResultsResponse = {
      ...results,
      headline: {
        ...results.headline!,
        rate_needs: {
          correctness: {
            ...need,
            scenario_set: { ...need.scenario_set, factor_up: 1.565217 },
            population: { ...need.population, factor_up: 1.565218 },
          },
        },
      },
    };
    renderView("reliability", <ReliabilityView />, nearlyEqual);

    const lines = await screen.findAllByText(
      /weights unequal: bound widened by a factor of up to 1\.565/
    );
    expect(lines).toHaveLength(1);
  });

  it("shows the diagnostics fields exactly as the API returns them", async () => {
    renderView("reliability", <ReliabilityView />);

    expect(await screen.findByText("Variance decomposition")).toBeDefined();
    expect(screen.getByText("sigma_w2")).toBeDefined();
    expect(screen.getByText("Mean of within-scenario sample variances")).toBeDefined();
    expect(screen.getByText("0.0142")).toBeDefined();
    expect(screen.getByText("icc")).toBeDefined();
    expect(screen.getByText("0.728")).toBeDefined();
    expect(screen.getByText("Pairing")).toBeDefined();
    expect(screen.getByText("removed_pct")).toBeDefined();
    expect(screen.getByText("39.4")).toBeDefined();
  });
});
