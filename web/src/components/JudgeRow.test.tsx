import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import React from "react";
import type { components } from "../api/schema";
import { JudgeRow } from "./JudgeRow";

type Judge = components["schemas"]["JudgeView"];

const judge: Judge = {
  model: "mistral-large-judge",
  host: "api.mistral.ai",
  prompt_sha256: "a".repeat(64),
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
  vendor_warnings: ["judge shares a vendor with option gpt-4.1"],
  honest_limit:
    "correctness bounds ignore judge error; judge agreement 88% (κ 0.74) on 25 human grades",
  rules: {
    "refuses-politely-and-asks-3f9a1c02": { judged: 4, passed: 3, pass_rate: 0.75 },
    "explains-the-policy-1a2b3c4d": { judged: 0, passed: 0, pass_rate: null },
  },
};

describe("JudgeRow", () => {
  it("shows the judge, its counts and rates, its cost beside the agent cost", () => {
    const { container } = render(<JudgeRow judge={judge} />);

    expect(screen.getByText("mistral-large-judge")).toBeDefined();
    expect(screen.getByText("at api.mistral.ai")).toBeDefined();
    expect(screen.getByText("3 repeats")).toBeDefined();

    const facts = Array.from(container.querySelectorAll("dl > div")).map(
      (row) => row.textContent
    );
    expect(facts).toEqual([
      "Judged answers100",
      "Splits11 11.0%",
      "CANNOT_JUDGE1 1.0%",
      "Judge errors1 1.0%",
      "Judge cost$1.20",
      "Agent cost$0.0123",
      "Agreement88.0%",
      "Kappa0.74 [0.61, 0.86]",
    ]);
  });

  it("shows agreement and kappa with the interval's point estimate", () => {
    render(<JudgeRow judge={judge} />);

    expect(screen.getByText("88.0%")).toBeDefined();
    expect(screen.getByText("0.74 [0.61, 0.86]")).toBeDefined();
  });

  it("shows the pass rate per judged rule from the API, in the API's order", () => {
    render(<JudgeRow judge={judge} />);

    const rows = screen.getAllByRole("row").slice(1); // the header is the first row
    expect(rows.map((row) => row.textContent)).toEqual([
      "refuses-politely-and-asks-3f9a1c02" + "75.0%" + "3" + "4",
      "explains-the-policy-1a2b3c4d" + "unknown" + "0" + "0",
    ]);
  });

  it("says not calibrated and shows the SHIP cap reason when the gate fails", () => {
    render(
      <JudgeRow
        judge={{
          ...judge,
          calibrated: false,
          agreement: null,
          kappa: null,
          kappa_ci: null,
          allow_ship: false,
          ship_cap_reason: "judge not calibrated: SHIP needs 20-30 human-graded answers",
          honest_limit: "correctness bounds ignore judge error; judge not calibrated",
        }}
      />
    );

    expect(screen.getByText("not calibrated")).toBeDefined();
    expect(screen.queryByText("88.0%")).toBeNull();
    expect(
      screen.getByText(
        "SHIP is capped at REVIEW: judge not calibrated: SHIP needs 20-30 human-graded answers"
      )
    ).toBeDefined();
    expect(
      screen.getByText("correctness bounds ignore judge error; judge not calibrated")
    ).toBeDefined();
  });

  it("shows the fairness warnings and the honest-limit line verbatim", () => {
    render(<JudgeRow judge={judge} />);

    expect(screen.getByText("judge shares a vendor with option gpt-4.1")).toBeDefined();
    expect(screen.getByText(judge.honest_limit)).toBeDefined();
    expect(screen.queryByText(/SHIP is capped at REVIEW/)).toBeNull();
  });

  it("shows unknown, never a number, for a missing cost or kappa", () => {
    render(<JudgeRow judge={{ ...judge, cost_usd: null, agent_cost_usd: null, kappa: null }} />);

    // two costs, kappa, and the rule with no judged answer
    expect(screen.getAllByText("unknown")).toHaveLength(4);
    expect(screen.queryByText("$0.00")).toBeNull();
  });

  it("renders no rule table when the run wrote none", () => {
    render(<JudgeRow judge={{ ...judge, rules: {} }} />);

    expect(screen.queryByRole("table")).toBeNull();
  });
});
