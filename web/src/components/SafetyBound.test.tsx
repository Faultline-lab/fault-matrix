import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import React from "react";

vi.mock("./chart/EChart", () => ({
  EChart: (props: { ariaLabel: string }) => (
    <div role="img" data-testid="mock-echart" aria-label={props.ariaLabel} />
  ),
}));

import { SafetyBound } from "./SafetyBound";

const safety = {
  config_id: "c-rec",
  basis: "race" as const,
  confidence: 0.95,
  deciding_scope: "scenario_set" as const,
  violations: 0,
  runs: 36,
  scenarios: 12,
  scenario_set: {
    label: "on your scenario set",
    lower: 0,
    upper: 0.125,
    n: 36,
    k: 0,
    factor_up: 1,
    factor_low: 1,
  },
  population: {
    label: "on tasks like these",
    lower: 0,
    upper: 0.346,
    n: 12,
    k: 0,
    factor_up: 1,
    factor_low: 1,
  },
};

describe("SafetyBound", () => {
  it("shows the API's counts, both scopes and the estimate basis", () => {
    render(<SafetyBound safety={safety} />);
    expect(screen.getByText("0 violations")).toBeDefined();
    expect(screen.getByText("36 runs")).toBeDefined();
    expect(screen.getByText("95.0% confidence")).toBeDefined();
    expect(screen.getByText("search estimate (optimistic)")).toBeDefined();
    expect(screen.getAllByText("on your scenario set").length).toBeGreaterThan(0);
    expect(screen.getAllByText("on tasks like these").length).toBeGreaterThan(0);
    expect(screen.getByText("Zero violations seen is not zero risk")).toBeDefined();
  });

  it("shows the Overview inline safety readout once: the chart is the only scope summary", () => {
    const { container } = render(
      <SafetyBound safety={safety} limit={0.05} layout="inline" />
    );

    const group = container.querySelector("[data-scope-bounds]") as HTMLElement;
    expect(group).not.toBeNull();
    // One labelled row per scope, from the chart gutter. A second ScopeBounds
    // summary would double these and stretch the Overview card.
    expect(group.querySelectorAll('[data-scope="scenario_set"]')).toHaveLength(1);
    expect(group.querySelectorAll('[data-scope="population"]')).toHaveLength(1);
    expect(group.querySelectorAll('[data-deciding="true"]')).toHaveLength(1);
    expect(screen.getAllByText("on your scenario set")).toHaveLength(1);
    expect(screen.getAllByText("on tasks like these")).toHaveLength(1);
    // The honesty lines stay visible, each once.
    expect(screen.getByText("Zero violations seen is not zero risk")).toBeDefined();
    expect(screen.getByText(/5\.0% rule-break limit/)).toBeDefined();
  });

  it("names held-out runs as the basis and drops the zero-violation caveat when violations exist", () => {
    render(
      <SafetyBound safety={{ ...safety, basis: "held_out", violations: 2 }} />
    );
    expect(screen.getByText("held-out runs")).toBeDefined();
    expect(screen.queryByText("Zero violations seen is not zero risk")).toBeNull();
  });
});
