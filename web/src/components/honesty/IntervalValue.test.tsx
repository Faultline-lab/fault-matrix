import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { IntervalValue } from "./IntervalValue";
import type { components } from "../../api/schema";

type MetricValue = components["schemas"]["MetricValue"];
type MetricInfo = components["schemas"]["MetricInfo"];

describe("IntervalValue", () => {
  const rateInfo: MetricInfo = {
    name: "correctness",
    kind: "rate",
    unit: "fraction",
    direction: "higher",
    default_tie: 0.02,
    default_tie_relative: false,
  };

  const latencyInfo: MetricInfo = {
    name: "latency_mean_s",
    kind: "mean",
    unit: "s",
    direction: "lower",
    default_tie: 0.0,
    default_tie_relative: false,
  };

  it("enforces Product Rule e: point estimate + interval formatted in metric's own format", () => {
    const metric: MetricValue = {
      value: 0.82,
      interval: [0.76, 0.87],
      interval_kind: "estimate",
      scope: null,
      scope_label: null,
    };

    render(<IntervalValue metric={metric} info={rateInfo} />);
    expect(screen.getByText("82.0% [76.0%, 87.0%]")).toBeDefined();
  });

  it("shows point alone when interval is null", () => {
    const metric: MetricValue = {
      value: 1.25,
      interval: null,
      interval_kind: null,
      scope: null,
      scope_label: null,
    };

    render(<IntervalValue metric={metric} info={latencyInfo} />);
    expect(screen.getByText("1.25 s")).toBeDefined();
  });

  it("renders UnknownValue when value is null (Product Rule c)", () => {
    const metric: MetricValue = {
      value: null,
      interval: [0.76, 0.87],
      interval_kind: "estimate",
      scope: null,
      scope_label: null,
    };

    const { container } = render(<IntervalValue metric={metric} info={rateInfo} />);
    expect(screen.getByText("unknown")).toBeDefined();
    expect(container.textContent).not.toContain("0.0%");
    expect(container.textContent).not.toContain("[");
  });

  it("shows scope label next to value when interval_kind is 'rate_bound' and scope_label is set", () => {
    const metric: MetricValue = {
      value: 0.82,
      interval: [0.76, 0.87],
      interval_kind: "rate_bound",
      scope: "scenario_set",
      scope_label: "on your scenario set",
    };

    render(<IntervalValue metric={metric} info={rateInfo} />);
    expect(screen.getByText(/82\.0% \[76\.0%, 87\.0%\]/)).toBeDefined();
    expect(screen.getByText(/on your scenario set/)).toBeDefined();
  });
});
