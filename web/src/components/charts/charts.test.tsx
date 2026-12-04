import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";

vi.mock("../chart/EChart", () => ({
  EChart: (props: { ariaLabel: string }) => (
    <div role="img" data-testid="mock-echart" aria-label={props.ariaLabel} />
  ),
}));

import { ConfirmationDumbbell } from "./ConfirmationDumbbell";
import { RateBoundChart } from "./RateBoundChart";
import { CheckDeltas } from "./CheckDeltas";
import { SelectionOptimism } from "./SelectionOptimism";

/** The toy results.json compare dict (dimensions + check_deltas), unchanged. */
const TOY_COMPARE = {
  ci_level: 0.99,
  dimensions: {
    approach: {
      baseline: 3.25,
      candidate: 1.472222,
      delta: -0.547009,
      ci: [-0.671875, -0.318681],
      budget: 0.1,
      label: "BETTER",
      unit: "calls",
    },
    correctness: {
      baseline: 0.944444,
      candidate: 0.972222,
      delta: 0.027778,
      ci: [-0.083333, 0.166667],
      budget: 0.083333,
      label: "INCONCLUSIVE",
      unit: "rate",
    },
  },
  check_deltas: {
    abstention: { baseline: 0, candidate: 0, delta: 0 },
    unrecovered_tool_error: {
      baseline: 0.666667,
      candidate: 0.333333,
      delta: -0.333333,
    },
  },
};

const TOY_SCOPE = {
  label: "on your scenario set",
  lower: 0.005197,
  upper: 0.257846,
  n: 36,
  k: 2,
  factor_up: 1,
  factor_low: 1,
};

const TOY_POPULATION = {
  label: "on tasks like these",
  lower: 0.000123,
  upper: 0.546652,
  n: 12,
  k: 0.666667,
  factor_up: 1,
  factor_low: 1,
};

describe("ConfirmationDumbbell (chart A1)", () => {
  it("draws the API's delta, interval and budget on each row, in the API's order", () => {
    const { container } = render(<ConfirmationDumbbell compare={TOY_COMPARE} />);
    const rows = container.querySelectorAll("[data-dimension]");
    expect(Array.from(rows).map((r) => r.getAttribute("data-dimension"))).toEqual([
      "approach",
      "correctness",
    ]);

    const approach = rows[0] as HTMLElement;
    expect(approach.getAttribute("data-delta")).toBe("-0.547009");
    expect(approach.getAttribute("data-ci-low")).toBe("-0.671875");
    expect(approach.getAttribute("data-ci-high")).toBe("-0.318681");
    expect(approach.getAttribute("data-budget")).toBe("0.1");

    // The visible change text is the API value in the house format.
    expect(screen.getByText("-54.7% [-67.2%, -31.9%]")).toBeDefined();
    // correctness is an absolute rate dimension: percentage points, never "%".
    expect(screen.getAllByText(/\+2\.8 pp \[-8\.3 pp, \+16\.7 pp\]/).length).toBeGreaterThan(0);
    expect(screen.getByText("BETTER")).toBeDefined();
    expect(screen.getByText("INCONCLUSIVE")).toBeDefined();
  });

  it("has a screen-reader text summary built only from API values", () => {
    const { container } = render(<ConfirmationDumbbell compare={TOY_COMPARE} />);
    const summary = container.querySelector(".sr-only")?.textContent ?? "";
    expect(summary).toContain("approach: incumbent 3.25 calls, candidate 1.472 calls");
    expect(summary).toContain("change -54.7% [-67.2%, -31.9%]");
    expect(summary).toContain("budget ±10%");
    expect(summary).toContain(
      "correctness: incumbent 94.4%, candidate 97.2%"
    );
    expect(summary).toContain("change +2.8 pp [-8.3 pp, +16.7 pp]");
    expect(summary).toContain("budget 8.3 pp");
    expect(summary).toContain("INCONCLUSIVE");
  });

  it("shows the insufficient-data sentence when no comparison exists", () => {
    render(<ConfirmationDumbbell compare={null} />);
    expect(screen.getByText("Held-out confirmation was not executed for this run.")).toBeDefined();
  });

  it("does not claim the comparison was not executed when the dict exists without dimensions", () => {
    const { container } = render(<ConfirmationDumbbell compare={{ dimensions: {} }} />);

    expect(
      container.querySelector('[aria-description="no dimensions in the compare dict"]')
    ).not.toBeNull();
    expect(
      screen.queryByText("Held-out confirmation was not executed for this run.")
    ).toBeNull();
  });

  it("marks a row with no API delta as unknown with its reason, never a bare change", () => {
    const { container } = render(
      <ConfirmationDumbbell
        compare={{
          dimensions: {
            cost: {
              baseline: 0.0017,
              candidate: 0.0012,
              delta: null,
              ci: null,
              budget: 0.05,
              label: "INCONCLUSIVE",
              unit: "usd",
            },
          },
        }}
      />
    );

    const row = container.querySelector('[data-dimension="cost"]') as HTMLElement;
    expect(row.getAttribute("data-delta")).toBe("");
    const change = row.querySelector("[data-change-block]") as HTMLElement;
    const unknown = change.querySelector(
      '[aria-description="the API gives no change for this dimension"]'
    );
    // The null branch is an honesty value with a reason, not the bare word.
    expect(unknown).not.toBeNull();
    expect(unknown?.textContent).toBe("unknown");
    expect(unknown?.getAttribute("tabindex")).toBe("0");
  });

  it("shows faultgate's own note on the dimension that carries one", () => {
    render(
      <ConfirmationDumbbell
        compare={{
          dimensions: {
            cost: {
              baseline: 0.0017,
              candidate: 0.0012,
              delta: -0.28,
              ci: null,
              budget: 0.05,
              label: "BETTER",
              unit: "usd",
              note: "self-hosted cost is an estimate",
            },
          },
        }}
      />
    );

    expect(screen.getByText("self-hosted cost is an estimate")).toBeDefined();
  });
});

describe("RateBoundChart (chart A2)", () => {
  it("draws both scope intervals with the API's numbers and the deciding mark", () => {
    const { container } = render(
      <RateBoundChart
        name="correctness"
        label="Correctness"
        boundLabel="failure-rate bound"
        limit={0.15}
        scenarioSet={TOY_SCOPE}
        population={TOY_POPULATION}
        decidingScope="scenario_set"
      />
    );

    const scenario = container.querySelector('[data-scope="scenario_set"]');
    const population = container.querySelector('[data-scope="population"]');
    expect(scenario?.getAttribute("data-lower")).toBe("0.005197");
    expect(scenario?.getAttribute("data-upper")).toBe("0.257846");
    expect(scenario?.getAttribute("data-deciding")).toBe("true");
    expect(population?.getAttribute("data-lower")).toBe("0.000123");
    expect(population?.getAttribute("data-deciding")).toBeNull();

    // Drawn marks: the whisker spans are the API bounds on the 0..1 axis.
    const whisker = container.querySelector("svg line[stroke-width='3']");
    expect(Number(whisker?.getAttribute("x1"))).toBeCloseTo(2.4946, 3);
    expect(Number(whisker?.getAttribute("x2"))).toBeCloseTo(123.7661, 3);

    // The table alternative carries the API's n, k and limit.
    expect(screen.getAllByText("[0.5%, 25.8%]").length).toBeGreaterThan(0);
    expect(screen.getAllByText("[0.0123%, 54.7%]").length).toBeGreaterThan(0);
    expect(screen.getAllByText("limit 15.0%").length).toBeGreaterThan(0);
    expect(screen.getAllByText("36").length).toBeGreaterThan(0);
  });

  it("shows unknown instead of a mark when a scope is missing", () => {
    const { container } = render(
      <RateBoundChart
        name="correctness"
        label="Correctness"
        boundLabel="failure-rate bound"
        limit={0.15}
        scenarioSet={TOY_SCOPE}
        population={null}
        decidingScope="scenario_set"
      />
    );
    expect(container.querySelectorAll("svg line[stroke-width='3']")).toHaveLength(1);
    expect(screen.getAllByText("unknown").length).toBeGreaterThan(0);
  });
});

describe("CheckDeltas (chart A9)", () => {
  it("renders the compare dict's check deltas in order with their API rates", () => {
    const { container } = render(
      <CheckDeltas
        rows={[
          { name: "abstention", baseline: 0, candidate: 0, delta: 0 },
          {
            name: "unrecovered_tool_error",
            baseline: 0.666667,
            candidate: 0.333333,
            delta: -0.333333,
          },
        ]}
      />
    );
    const rows = container.querySelectorAll("[data-check]");
    expect(Array.from(rows).map((r) => r.getAttribute("data-check"))).toEqual([
      "abstention",
      "unrecovered_tool_error",
    ]);
    expect((rows[1] as HTMLElement).getAttribute("data-delta")).toBe("-0.333333");
    // A check delta is candidate rate minus baseline rate: percentage points.
    expect(screen.getByText("-33.3 pp")).toBeDefined();
    expect(screen.getAllByText("66.7%").length).toBeGreaterThan(0);
    expect(screen.getAllByText("33.3%").length).toBeGreaterThan(0);
    // Neutral text: the API gives no better/worse label for a check delta.
    expect(
      screen.getByText("-33.3 pp").className
    ).not.toMatch(/status-met|status-failed/);
  });

  it("shows the empty sentence when the API has no check deltas", () => {
    render(<CheckDeltas rows={[]} />);
    expect(screen.getByText("No check deltas in this result.")).toBeDefined();
  });
});

describe("SelectionOptimism (chart A10)", () => {
  it("shows the selection note's numbers exactly as the API returns them", () => {
    render(
      <SelectionOptimism note={{ K: 335, label: "indicative", optimism: 1.262261, z_K: 2.900258 }} />
    );
    expect(screen.getByText("335")).toBeDefined();
    expect(screen.getByText("2.9")).toBeDefined();
    expect(screen.getByText("1.262")).toBeDefined();
    expect(screen.getByText("label: indicative")).toBeDefined();
    expect(screen.getByText("search estimate (optimistic)")).toBeDefined();
  });
});
