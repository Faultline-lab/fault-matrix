import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { ScopeBounds } from "./ScopeBounds";
import { formatRate } from "../../lib/format";
import type { components } from "../../api/schema";

type ScopeBound = components["schemas"]["ScopeBound"];

describe("ScopeBounds", () => {
  const scenarioSetBound: ScopeBound = {
    label: "on your scenario set",
    lower: 0.0,
    upper: 0.0521,
    n: 56,
    k: 0,
    factor_up: 1.0,
    factor_low: 1.0,
  };

  const populationBound: ScopeBound = {
    label: "on tasks like these",
    lower: 0.0,
    upper: 0.0832,
    n: 28,
    k: 0,
    factor_up: 1.5,
    factor_low: 0.8,
  };

  it("enforces Product Rule a: both scopes side by side, both labels present", () => {
    render(
      <ScopeBounds
        boundLabel="failure-rate bound"
        scenarioSet={scenarioSetBound}
        population={populationBound}
        decidingScope="scenario_set"
        format={formatRate}
      />
    );

    expect(screen.getByText("on your scenario set")).toBeDefined();
    expect(screen.getByText("on tasks like these")).toBeDefined();
    expect(screen.getByText(/\[0\.0%, 5\.2%\]/)).toBeDefined();
    expect(screen.getByText(/\[0\.0%, 8\.3%\]/)).toBeDefined();
  });

  it("uses one bordered block for both scopes; the deciding chip is the only difference", () => {
    const { container: inline } = render(
      <ScopeBounds
        boundLabel="failure-rate bound"
        scenarioSet={scenarioSetBound}
        population={populationBound}
        decidingScope="scenario_set"
        format={formatRate}
        layout="inline"
      />
    );
    const inlineBlock = inline.querySelector("[data-scope-bounds]");
    expect(inlineBlock?.className).toContain("border");
    const inlineItems = Array.from(inline.querySelectorAll("[data-scope]"));
    expect(inlineItems).toHaveLength(2);
    expect(inlineItems[0]?.className).toBe(inlineItems[1]?.className);
    expect(inlineItems[0]?.getAttribute("data-deciding")).toBe("true");

    const { container: cards } = render(
      <ScopeBounds
        boundLabel="failure-rate bound"
        scenarioSet={scenarioSetBound}
        population={populationBound}
        decidingScope="scenario_set"
        format={formatRate}
      />
    );
    const cardItems = Array.from(cards.querySelectorAll("[data-scope]"));
    expect(cardItems).toHaveLength(2);
    expect(cardItems[0]?.className).toBe(cardItems[1]?.className);
  });

  it("marks exactly the deciding scope with the visible word 'deciding' and visual emphasis", () => {
    render(
      <ScopeBounds
        boundLabel="failure-rate bound"
        scenarioSet={scenarioSetBound}
        population={populationBound}
        decidingScope="scenario_set"
        format={formatRate}
      />
    );

    const decidingBadges = screen.getAllByText("deciding");
    expect(decidingBadges).toHaveLength(1);
  });

  it("marks population as deciding when decidingScope is population", () => {
    render(
      <ScopeBounds
        boundLabel="failure-rate bound"
        scenarioSet={scenarioSetBound}
        population={populationBound}
        decidingScope="population"
        format={formatRate}
      />
    );

    const decidingBadges = screen.getAllByText("deciding");
    expect(decidingBadges).toHaveLength(1);
  });

  it("renders the weight factor line ONLY when factor_up > 1", () => {
    render(
      <ScopeBounds
        boundLabel="failure-rate bound"
        scenarioSet={scenarioSetBound} // factor_up = 1.0
        population={populationBound}  // factor_up = 1.5
        decidingScope="scenario_set"
        format={formatRate}
      />
    );

    const factorLines = screen.getAllByText(/weights unequal: bound widened by a factor of up to/i);
    expect(factorLines).toHaveLength(1);
    expect(factorLines[0]?.textContent).toContain("1.5");
  });

  it("renders the weight factor line in the inline layout too (Overview)", () => {
    render(
      <ScopeBounds
        boundLabel="failure-rate bound"
        scenarioSet={scenarioSetBound} // factor_up = 1.0
        population={populationBound}  // factor_up = 1.5
        decidingScope="scenario_set"
        format={formatRate}
        layout="inline"
      />
    );

    const factorLines = screen.getAllByText(/weights unequal: bound widened by a factor of up to/i);
    expect(factorLines).toHaveLength(1);
    expect(factorLines[0]?.textContent).toContain("1.5");
  });

  it("prints a weighted k with the count rule, never the raw float", () => {
    render(
      <ScopeBounds
        boundLabel="failure-rate bound"
        scenarioSet={scenarioSetBound}
        population={{ ...populationBound, k: 0.6666666666666666 }}
        decidingScope="scenario_set"
        format={formatRate}
        layout="inline"
      />
    );

    expect(screen.getByText(/k≈0\.667/)).toBeDefined();
    expect(screen.queryByText(/k=≈/)).toBeNull();
    expect(screen.queryByText(/0\.666667/)).toBeNull();
  });

  it("prints one group-level weights line when both scopes share the factor (inline)", () => {
    render(
      <ScopeBounds
        boundLabel="failure-rate bound"
        scenarioSet={{ ...scenarioSetBound, factor_up: 1.565217 }}
        population={{ ...populationBound, factor_up: 1.565217 }}
        decidingScope="scenario_set"
        format={formatRate}
        layout="inline"
      />
    );

    const factorLines = screen.getAllByText(/weights unequal: bound widened by a factor of up to/i);
    expect(factorLines).toHaveLength(1);
    expect(factorLines[0]?.textContent).toContain("1.565");
    // The single line belongs to the group, not to one bound.
    expect(factorLines[0]?.closest("[data-scope]")).toBeNull();
  });

  it("prints one group-level weights line when both scopes share the factor (cards)", () => {
    render(
      <ScopeBounds
        boundLabel="failure-rate bound"
        scenarioSet={{ ...scenarioSetBound, factor_up: 1.565217 }}
        population={{ ...populationBound, factor_up: 1.565217 }}
        decidingScope="scenario_set"
        format={formatRate}
      />
    );

    const factorLines = screen.getAllByText(/weights unequal: bound widened by a factor of up to/i);
    expect(factorLines).toHaveLength(1);
    expect(factorLines[0]?.closest("[data-scope]")).toBeNull();
  });

  it("renders UnknownValue when a scope is missing while keeping both labels present", () => {
    render(
      <ScopeBounds
        boundLabel="failure-rate bound"
        scenarioSet={null}
        population={populationBound}
        decidingScope="population"
        format={formatRate}
      />
    );

    // Both labels must be present
    expect(screen.getByText("on your scenario set")).toBeDefined();
    expect(screen.getByText("on tasks like these")).toBeDefined();

    // The missing scope shows unknown
    expect(screen.getByText("unknown")).toBeDefined();
  });

  it("renders n and k counts when present", () => {
    render(
      <ScopeBounds
        boundLabel="failure-rate bound"
        scenarioSet={scenarioSetBound}
        population={populationBound}
        decidingScope="scenario_set"
        format={formatRate}
      />
    );

    expect(screen.getAllByText(/n=56/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/k=0/).length).toBeGreaterThan(0);
  });

  it("shows the bound's own label inside the group and the limit next to it when known", () => {
    render(
      <ScopeBounds
        boundLabel="failure-rate bound"
        limit={0.1}
        scenarioSet={scenarioSetBound}
        population={populationBound}
        decidingScope="scenario_set"
        format={formatRate}
      />
    );

    expect(screen.getByText("failure-rate bound")).toBeDefined();
    expect(screen.getByText("limit 10.0%")).toBeDefined();
  });

  it("shows 'bound' as the label for the violation-rate bound", () => {
    render(
      <ScopeBounds
        boundLabel="bound"
        scenarioSet={scenarioSetBound}
        population={populationBound}
        decidingScope="scenario_set"
        format={formatRate}
      />
    );

    expect(screen.getByText("bound")).toBeDefined();
    // No limit line when the API gives no limit.
    expect(screen.queryByText(/limit /)).toBeNull();
  });
});
