import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import type { ResultsResponse } from "../api/queries";
import { Stacks, stackRows } from "./Stacks";
import { testDistribution } from "../test-utils";

const incumbent = {
  config_id: "c-inc",
  options: { harness: "own", model: "m-local-a" },
  rank: 2,
  tie_group: 2,
  all_met: true,
  distribution: testDistribution(),
  metrics: {},
  musts: [],
};

function results(overrides: Partial<ResultsResponse> = {}): ResultsResponse {
  return {
    factors: { harness: ["own"], model: ["m-local-a", "m-local-b"] },
    outcome: "RECOMMEND",
    keep_incumbent: false,
    recommendation: {
      config_id: "c-rec",
      options: { harness: "own", model: "m-local-b" },
      keep_incumbent: false,
      message: "",
    },
    incumbent,
    leading: null,
    runner_up: null,
    confirmation: {
      verdict: "SHIP",
      baseline: "c-inc",
      message: "",
      candidate: null,
      compare: null,
    },
    counts: {} as ResultsResponse["counts"],
    demand: {},
    diagnostics: null,
    factor_effects: null,
    headline: null,
    headline_note: null,
    holdout_needs: [],
    inputs: {} as ResultsResponse["inputs"],
    metrics: [],
    provisional_reason: null,
    safety: null,
    racing_rounds: null,
    judge: null,
    selection_note: null,
    ...overrides,
  };
}

describe("Stacks (CTO F1)", () => {
  it("SHIP: labels the recommendation 'Recommended' and the incumbent 'Incumbent'", () => {
    render(<Stacks results={results()} />);
    expect(screen.getByText("Recommended")).toBeDefined();
    expect(screen.getByText("Incumbent")).toBeDefined();
    expect(screen.queryByText("Candidate")).toBeNull();
    expect(screen.getByText("m-local-b")).toBeDefined();
  });

  it("REVIEW keeps the incumbent: labels the recommendation 'Incumbent (kept)' and badges the candidate with REVIEW", () => {
    const data = results({
      keep_incumbent: true,
      recommendation: {
        config_id: "c-inc",
        options: incumbent.options,
        keep_incumbent: true,
        message: "",
      },
      confirmation: {
        verdict: "REVIEW",
        baseline: "c-inc",
        message: "",
        compare: null,
        candidate: {
          config_id: "c-cand",
          options: { harness: "own", model: "m-local-b" },
        },
      },
    });
    render(<Stacks results={data} />);

    expect(screen.getByText("Incumbent (kept)")).toBeDefined();
    expect(screen.getByText("Candidate")).toBeDefined();
    expect(screen.getByText("REVIEW")).toBeDefined();
    expect(screen.queryByText("Recommended")).toBeNull();
    // No "unproven" / "rejected" wording anywhere.
    expect(screen.queryByText(/unproven|rejected/i)).toBeNull();
  });

  it("BLOCK keeps the incumbent: the candidate row carries the API's BLOCK word", () => {
    const data = results({
      keep_incumbent: true,
      recommendation: {
        config_id: "c-inc",
        options: incumbent.options,
        keep_incumbent: true,
        message: "",
      },
      confirmation: {
        verdict: "BLOCK",
        baseline: "c-inc",
        message: "",
        compare: null,
        candidate: {
          config_id: "c-cand",
          options: { harness: "own", model: "m-local-b" },
        },
      },
    });
    render(<Stacks results={data} />);

    expect(screen.getByText("Incumbent (kept)")).toBeDefined();
    expect(screen.getByText("Candidate")).toBeDefined();
    expect(screen.getByText("BLOCK")).toBeDefined();
  });

  it("REVIEW without an incumbent is not a recommendation: the leading stack is not 'Recommended'", () => {
    // FIX4: outcome RECOMMEND only means a candidate was chosen; a REVIEW confirmation
    // proves nothing, so the header must not show a stack as RECOMMEND.
    const data = results({
      incumbent: null,
      confirmation: {
        verdict: "REVIEW",
        baseline: null,
        message: "REVIEW: c-rec leads c-ru but the independent test could not separate them",
        compare: null,
        candidate: {
          config_id: "c-rec",
          options: { harness: "own", model: "m-local-b" },
        },
      },
    });
    render(<Stacks results={data} />);

    expect(screen.getByText("Leading so far, not proven")).toBeDefined();
    expect(screen.queryByText("Recommended")).toBeNull();
    expect(screen.queryByText("Incumbent")).toBeNull();
  });

  it("FIX5: an unproven outcome shows the API's leading stack under the incumbent", () => {
    const data = results({
      outcome: "UNDECIDED",
      keep_incumbent: true,
      recommendation: {
        config_id: "c-inc",
        options: incumbent.options,
        keep_incumbent: true,
        message: "UNDECIDED",
      },
      confirmation: null,
      leading: {
        config_id: "c-lead",
        options: { harness: "own", model: "m-local-b" },
      },
    });
    const { container } = render(<Stacks results={data} />);

    const incumbentLabel = screen.getByText("Incumbent");
    const leadingLabel = screen.getByText("Leading so far, not proven");
    expect(
      incumbentLabel.compareDocumentPosition(leadingLabel) &
        Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
    expect(container.textContent).toContain("m-local-b");
    expect(screen.queryByText("Recommended")).toBeNull();
  });

  it("SKIPPED shows the kept incumbent once, never a duplicate Recommended row", () => {
    const data = results({
      keep_incumbent: true,
      recommendation: {
        config_id: "c-inc",
        options: incumbent.options,
        keep_incumbent: true,
        message: "",
      },
      confirmation: {
        verdict: "SKIPPED",
        baseline: null,
        message: "",
        compare: null,
        candidate: null,
      },
    });
    render(<Stacks results={data} />);

    expect(screen.getByText("Incumbent (kept)")).toBeDefined();
    expect(screen.queryByText("Recommended")).toBeNull();
    expect(screen.queryByText("Candidate")).toBeNull();
  });

  it("no incumbent: only the recommendation is shown", () => {
    render(<Stacks results={results({ incumbent: null })} />);
    expect(screen.getByText("Recommended")).toBeDefined();
    expect(screen.queryByText("Incumbent")).toBeNull();
    expect(screen.queryByText("Incumbent (kept)")).toBeNull();
  });

  it("UNDECIDED is not a recommendation: one Incumbent row, never 'Recommended'", () => {
    // The API's pick and the incumbent are the same stack (the reviewed defect
    // showed it twice: 'RECOMMENDED m-local-a' and 'INCUMBENT m-local-a').
    const data = results({
      outcome: "UNDECIDED",
      keep_incumbent: false,
      recommendation: {
        config_id: "c-inc",
        options: incumbent.options,
        keep_incumbent: false,
        message: "UNDECIDED",
      },
      confirmation: null,
    });
    render(<Stacks results={data} />);

    expect(screen.getByText("Incumbent")).toBeDefined();
    expect(screen.getAllByText("m-local-a")).toHaveLength(1);
    expect(screen.queryByText("Recommended")).toBeNull();
  });

  it("PROVISIONAL is not a recommendation: the API's pick is a Candidate, never 'Recommended'", () => {
    const data = results({
      outcome: "PROVISIONAL",
      recommendation: {
        config_id: "c-rec",
        options: { harness: "own", model: "m-local-b" },
        keep_incumbent: false,
        message: "PROVISIONAL: the budget stopped the search",
      },
      confirmation: null,
    });
    render(<Stacks results={data} />);

    expect(screen.getByText("Candidate")).toBeDefined();
    expect(screen.getByText("Incumbent")).toBeDefined();
    expect(screen.queryByText("Recommended")).toBeNull();
  });

  it("candidate null on REVIEW: the Candidate row shows 'unknown' with the existing tooltip reason", () => {
    const data = results({
      keep_incumbent: true,
      recommendation: {
        config_id: "c-inc",
        options: incumbent.options,
        keep_incumbent: true,
        message: "",
      },
      confirmation: {
        verdict: "REVIEW",
        baseline: "c-inc",
        message: "",
        compare: null,
        candidate: null,
      },
    });
    render(<Stacks results={data} />);

    const candidateRow = screen.getByText("Candidate").closest("div") as HTMLElement;
    const unknown = candidateRow.querySelector("[aria-description]");
    expect(unknown?.textContent).toBe("unknown");
    expect(unknown?.getAttribute("aria-description")).toBe(
      "the results file does not name the compared candidate"
    );
    expect(candidateRow.textContent).not.toContain("m-local-a");
  });

  it("stackRows returns no rows when neither a recommendation nor an incumbent exists", () => {
    const data = results({
      recommendation: {
        config_id: null,
        options: null,
        keep_incumbent: false,
        message: "NONE",
      },
      incumbent: null,
      confirmation: null,
    });
    expect(stackRows(data)).toEqual([]);
  });
});
