import { describe, it, expect } from "vitest";
import { rateBoundLabel } from "./wording";

describe("rateBoundLabel", () => {  it("calls the violation-rate bound 'bound' (it is the metric itself)", () => {
    expect(rateBoundLabel("violation_rate")).toBe("bound");
  });

  it("calls every other rate need's bound a 'failure-rate bound'", () => {
    expect(rateBoundLabel("correctness")).toBe("failure-rate bound");
    expect(rateBoundLabel("latency_p95_s")).toBe("failure-rate bound");
    expect(rateBoundLabel("something_else")).toBe("failure-rate bound");
  });
});
