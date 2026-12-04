import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { Value } from "./Value";
import type { components } from "../../api/schema";

type MetricInfo = components["schemas"]["MetricInfo"];

describe("Value", () => {
  const rateInfo: MetricInfo = {
    name: "correctness",
    kind: "rate",
    unit: "fraction",
    direction: "higher",
    default_tie: 0.02,
    default_tie_relative: false,
  };

  const moneyInfo: MetricInfo = {
    name: "cost_per_run_usd",
    kind: "money",
    unit: "USD",
    direction: "lower",
    default_tie: 0.0,
    default_tie_relative: false,
  };

  it("formats valid metric value using formatMetric", () => {
    render(<Value value={0.82} info={rateInfo} />);
    expect(screen.getByText("82.0%")).toBeDefined();
  });

  it("formats valid money metric value", () => {
    render(<Value value={1234.5} info={moneyInfo} />);
    expect(screen.getByText("$1,234.50")).toBeDefined();
  });

  it("renders UnknownValue when value is null (Product Rule c)", () => {
    const { container } = render(<Value value={null} info={moneyInfo} />);
    expect(screen.getByText("unknown")).toBeDefined();
    expect(container.textContent).not.toBe("$0.00");
    expect(container.textContent).not.toBe("0");
    expect(container.textContent).not.toBe("-");
  });

  it("renders UnknownValue when value is undefined (Product Rule c)", () => {
    const { container } = render(<Value value={undefined} info={rateInfo} />);
    expect(screen.getByText("unknown")).toBeDefined();
    expect(container.textContent).not.toBe("0.0%");
    expect(container.textContent).not.toBe("0");
    expect(container.textContent).not.toBe("-");
  });

  it("passes reason to UnknownValue when value is null", () => {
    render(<Value value={null} info={rateInfo} reason="Cost was unmeasured" />);
    const el = screen.getByText("unknown");
    expect(el.getAttribute("aria-description")).toBe("Cost was unmeasured");
  });
});
