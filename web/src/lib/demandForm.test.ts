import { describe, it, expect } from "vitest";
import {
  formFromDemand,
  demandFromForm,
  fieldIdForPath,
  isRateNeed,
  metricMustText,
  type Demand,
  type FormMetricMust,
} from "./demandForm";
import { at } from "../test-utils";

describe("demandForm pure functions", () => {
  const completeDemandFixture: Demand = {
    volume_per_month: 50000,
    must: [
      { fact: "residency", in: ["onprem", "eu"] },
      {
        metric: "violation_rate",
        max: 0.001,
        confidence: 0.95,
        scope: "scenario_set",
      },
      {
        metric: "correctness",
        min: 0.85,
        scope: "scenario_set",
      },
    ],
    prefer: [
      { metric: "net_value_per_month" },
      { metric: "latency_mean_s", tie: 0.1 },
    ],
    money: {
      value_per_success_usd: 1.0,
      cost_per_failure_usd: 0.2,
      cost_per_violation_usd: 50.0,
    },
  };

  it("round trip formFromDemand -> demandFromForm keeps the demand", () => {
    const formState = formFromDemand(completeDemandFixture);
    const roundTripped = demandFromForm(formState);
    expect(roundTripped).toEqual(completeDemandFixture);
  });

  it("round trip preserves demand without money block and omits money", () => {
    const demandNoMoney: Demand = {
      volume_per_month: 20000,
      must: [{ fact: "model", not_in: ["gpt-3.5"] }],
      prefer: [{ metric: "correctness" }],
    };
    const formState = formFromDemand(demandNoMoney);
    expect(formState.use_money).toBe(false);

    const roundTripped = demandFromForm(formState);
    expect(roundTripped).toEqual(demandNoMoney);
    expect(roundTripped.money).toBeUndefined();
  });

  it("empty optional fields are omitted from output demand", () => {
    const formState = formFromDemand({
      volume_per_month: 1000,
      must: [
        {
          metric: "calls_per_run",
          min: null,
          max: null,
        },
      ],
      prefer: [
        {
          metric: "calls_per_run",
          tie: null,
        },
      ],
    });

    const output = demandFromForm(formState);
    expect(output.must).toHaveLength(1);
    const must0 = output.must![0] as any;
    expect(must0.metric).toBe("calls_per_run");
    expect(must0.min).toBeUndefined();
    expect(must0.max).toBeUndefined();
    expect(must0.confidence).toBeUndefined();

    const prefer0 = at(output.prefer ?? [], 0);
    expect(prefer0.metric).toBe("calls_per_run");
    expect(prefer0.tie).toBeUndefined();
  });

  it("unparsable numbers are preserved as raw strings so server can reject them (never NaN)", () => {
    const state = formFromDemand({
      volume_per_month: 1000,
      money: {
        value_per_success_usd: 1,
        cost_per_failure_usd: 0.5,
        cost_per_violation_usd: 10,
      },
      must: [
        {
          metric: "correctness",
          min: 0.8,
        },
      ],
    });

    // Enter unparsable text
    state.volume_per_month = "not-a-number";
    state.money.cost_per_failure_usd = "bad-dollar";
    (state.must[0] as any).min = "unparsable-min";

    const output = demandFromForm(state);
    expect(output.volume_per_month).toBe("not-a-number");
    expect(output.money?.cost_per_failure_usd).toBe("bad-dollar");
    expect((output.must![0] as any).min).toBe("unparsable-min");
    expect(Number.isNaN(output.volume_per_month as any)).toBe(false);
  });

  it("fieldIdForPath maps each path form or returns null", () => {
    expect(fieldIdForPath("volume_per_month")).toBe("volume_per_month");
    expect(fieldIdForPath("money.value_per_success_usd")).toBe(
      "money.value_per_success_usd"
    );
    expect(fieldIdForPath("money.cost_per_failure_usd")).toBe(
      "money.cost_per_failure_usd"
    );
    expect(fieldIdForPath("money.cost_per_violation_usd")).toBe(
      "money.cost_per_violation_usd"
    );
    expect(fieldIdForPath("must.0.min")).toBe("must.0.min");
    expect(fieldIdForPath("must.1.max")).toBe("must.1.max");
    expect(fieldIdForPath("must.2.confidence")).toBe("must.2.confidence");
    expect(fieldIdForPath("must.3.scope")).toBe("must.3.scope");
    expect(fieldIdForPath("must.4.metric")).toBe("must.4.metric");
    expect(fieldIdForPath("prefer.0.metric")).toBe("prefer.0.metric");
    expect(fieldIdForPath("prefer.1.tie")).toBe("prefer.1.tie");

    // Invalid or top-level paths return null
    expect(fieldIdForPath("")).toBeNull();
    expect(fieldIdForPath("must")).toBeNull();
    expect(fieldIdForPath("must.0")).toBeNull();
    expect(fieldIdForPath("money")).toBeNull();
    expect(fieldIdForPath("prefer")).toBeNull();
    expect(fieldIdForPath("unknown.path")).toBeNull();
  });

  it("metricMustText names a must by its metric and bounds, for its Remove button", () => {
    const must = (patch: Partial<FormMetricMust>): FormMetricMust => ({
      kind: "metric",
      id: "m1",
      metric: "correctness",
      min: "",
      max: "",
      confidence: "",
      scope: "scenario_set",
      ...patch,
    });

    expect(metricMustText(must({ min: "0.85" }))).toBe("correctness min 0.85");
    expect(metricMustText(must({ max: "1.5" }))).toBe("correctness max 1.5");
    expect(metricMustText(must({ min: "0.5", max: "0.9" }))).toBe(
      "correctness min 0.5 max 0.9"
    );
    expect(metricMustText(must({ min: "  ", max: "" }))).toBe("correctness");
  });

  it("isRateNeed identifies the 3 rate-need forms", () => {    // correctness with min only is a rate need
    expect(isRateNeed("correctness", "0.85", "")).toBe(true);
    expect(isRateNeed("correctness", 0.85, null)).toBe(true);
    // correctness with max is NOT a rate need
    expect(isRateNeed("correctness", "0.85", "0.99")).toBe(false);
    expect(isRateNeed("correctness", "", "0.99")).toBe(false);

    // violation_rate is always a rate need
    expect(isRateNeed("violation_rate", "", "0.01")).toBe(true);
    expect(isRateNeed("violation_rate")).toBe(true);

    // latency_p95_s with max only is a rate need
    expect(isRateNeed("latency_p95_s", "", "1.5")).toBe(true);
    expect(isRateNeed("latency_p95_s", "0.5", "1.5")).toBe(false);

    // Other metrics are not rate needs
    expect(isRateNeed("calls_per_run", "5", "")).toBe(false);
    expect(isRateNeed("monthly_cost_usd", "", "100")).toBe(false);
  });
});
