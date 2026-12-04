import { describe, it, expect } from "vitest";
import {
  UNKNOWN,
  SEARCH_ESTIMATE,
  formatRate,
  formatMoney,
  formatSeconds,
  formatCount,
  formatCountBinding,
  formatNumber,
  formatMetric,
  formatInterval,
} from "./format";
import type { components } from "../api/schema";

type MetricInfo = components["schemas"]["MetricInfo"];

describe("format constants", () => {
  it("exports exact UNKNOWN and SEARCH_ESTIMATE strings", () => {
    expect(UNKNOWN).toBe("unknown");
    expect(SEARCH_ESTIMATE).toBe("search estimate (optimistic)");
  });
});

describe("formatRate", () => {
  it("formats every required boundary correctly", () => {
    // Exact 0: "0.0%"
    expect(formatRate(0)).toBe("0.0%");

    // Below 0.1% and above 0: three significant figures ("0.0123%")
    expect(formatRate(0.0005)).toBe("0.05%");
    expect(formatRate(0.000123)).toBe("0.0123%");

    // Below 1% and at or above 0.1%: one decimal ("0.5%")
    expect(formatRate(0.001)).toBe("0.1%");
    expect(formatRate(0.005)).toBe("0.5%");
    expect(formatRate(0.0099)).toBe("1.0%");

    // At 1% and above: one decimal ("82.0%")
    expect(formatRate(0.01)).toBe("1.0%");
    expect(formatRate(0.825)).toBe("82.5%");
    expect(formatRate(1)).toBe("100.0%");
  });

  it("handles null, undefined, NaN, and non-finite inputs", () => {
    expect(formatRate(null)).toBe(UNKNOWN);
    expect(formatRate(undefined)).toBe(UNKNOWN);
    expect(formatRate(NaN)).toBe(UNKNOWN);
    expect(formatRate(Infinity)).toBe(UNKNOWN);
    expect(formatRate(-Infinity)).toBe(UNKNOWN);
  });
});

describe("formatMoney", () => {
  it("formats every required money boundary correctly", () => {
    // Exactly 0: "$0.00"
    expect(formatMoney(0)).toBe("$0.00");

    // Below $1 and not 0: exactly 3 significant figures ("$0.200", "$0.00120")
    expect(formatMoney(0.2)).toBe("$0.200");
    expect(formatMoney(0.0012)).toBe("$0.00120");
    expect(formatMoney(0.0123)).toBe("$0.0123");
    expect(formatMoney(0.999)).toBe("$0.999");

    // Absolute value at or above $1: 2 decimals with thousands separators ("$1,234.50")
    expect(formatMoney(1)).toBe("$1.00");
    expect(formatMoney(1234.5)).toBe("$1,234.50");

    // Negative: leading minus ("-$12.00")
    expect(formatMoney(-12)).toBe("-$12.00");
    expect(formatMoney(-0.2)).toBe("-$0.200");
    expect(formatMoney(-0.0012)).toBe("-$0.00120");
    expect(formatMoney(-0.0123)).toBe("-$0.0123");
  });

  it("handles null, undefined, NaN, and non-finite inputs", () => {
    expect(formatMoney(null)).toBe(UNKNOWN);
    expect(formatMoney(undefined)).toBe(UNKNOWN);
    expect(formatMoney(NaN)).toBe(UNKNOWN);
    expect(formatMoney(Infinity)).toBe(UNKNOWN);
    expect(formatMoney(-Infinity)).toBe(UNKNOWN);
  });
});

describe("formatSeconds", () => {
  it("formats 2 decimals + ' s'", () => {
    expect(formatSeconds(1.25)).toBe("1.25 s");
    expect(formatSeconds(0)).toBe("0.00 s");
    expect(formatSeconds(10)).toBe("10.00 s");
    expect(formatSeconds(1.256)).toBe("1.26 s");
  });

  it("handles null, undefined, NaN, and non-finite inputs", () => {
    expect(formatSeconds(null)).toBe(UNKNOWN);
    expect(formatSeconds(undefined)).toBe(UNKNOWN);
    expect(formatSeconds(NaN)).toBe(UNKNOWN);
    expect(formatSeconds(Infinity)).toBe(UNKNOWN);
    expect(formatSeconds(-Infinity)).toBe(UNKNOWN);
  });
});

describe("formatCount", () => {
  it("formats integers with thousands separators", () => {
    expect(formatCount(18847)).toBe("18,847");
    expect(formatCount(0)).toBe("0");
    expect(formatCount(1000000)).toBe("1,000,000");
  });

  it("prints a weighted (fractional) count with ≈ and at most 3 significant figures", () => {
    expect(formatCount(0.6666666666666666)).toBe("≈0.667");
    expect(formatCount(12.3456789)).toBe("≈12.3");
    expect(formatCount(2.0)).toBe("2");
  });

  it("handles null, undefined, NaN, and non-finite inputs", () => {
    expect(formatCount(null)).toBe(UNKNOWN);
    expect(formatCount(undefined)).toBe(UNKNOWN);
    expect(formatCount(NaN)).toBe(UNKNOWN);
    expect(formatCount(Infinity)).toBe(UNKNOWN);
    expect(formatCount(-Infinity)).toBe(UNKNOWN);
  });
});

describe("formatCountBinding", () => {
  it("binds an observed count with '=' and a weighted count with only the ≈ sign", () => {
    expect(formatCountBinding(2)).toBe("=2");
    expect(formatCountBinding(0)).toBe("=0");
    expect(formatCountBinding(0.6666666666666666)).toBe("≈0.667");
    expect(formatCountBinding(12.3456789)).toBe("≈12.3");
  });

  it("handles invalid inputs", () => {
    expect(formatCountBinding(null)).toBe(UNKNOWN);
    expect(formatCountBinding(undefined)).toBe(UNKNOWN);
    expect(formatCountBinding(NaN)).toBe(UNKNOWN);
  });
});

describe("formatNumber", () => {
  it("formats fallback with up to 4 significant figures", () => {
    expect(formatNumber(1234.5)).toBe("1,235");
    expect(formatNumber(0.12345)).toBe("0.1235");
    expect(formatNumber(42)).toBe("42");
    expect(formatNumber(0)).toBe("0");
  });

  it("handles null, undefined, NaN, and non-finite inputs", () => {
    expect(formatNumber(null)).toBe(UNKNOWN);
    expect(formatNumber(undefined)).toBe(UNKNOWN);
    expect(formatNumber(NaN)).toBe(UNKNOWN);
    expect(formatNumber(Infinity)).toBe(UNKNOWN);
    expect(formatNumber(-Infinity)).toBe(UNKNOWN);
  });
});

describe("formatMetric", () => {
  const rateInfo: MetricInfo = {
    name: "correctness",
    kind: "rate",
    unit: "fraction",
    direction: "higher",
    default_tie: 0.02,
    default_tie_relative: false,
  };

  const moneyPerRunInfo: MetricInfo = {
    name: "cost_per_run_usd",
    kind: "money",
    unit: "USD",
    direction: "lower",
    default_tie: 0.0,
    default_tie_relative: false,
  };

  const monthlyMoneyInfo: MetricInfo = {
    name: "monthly_cost_usd",
    kind: "money",
    unit: "USD/month",
    direction: "lower",
    default_tie: 0.0,
    default_tie_relative: false,
  };

  const secondsInfo: MetricInfo = {
    name: "latency_mean_s",
    kind: "mean",
    unit: "s",
    direction: "lower",
    default_tie: 0.0,
    default_tie_relative: false,
  };

  const countInfo: MetricInfo = {
    name: "calls_per_run",
    kind: "count",
    unit: "calls",
    direction: "lower",
    default_tie: 0.0,
    default_tie_relative: false,
  };

  it("picks formatRate when kind is rate", () => {
    expect(formatMetric(0.82, rateInfo)).toBe("82.0%");
    expect(formatMetric(0.0005, rateInfo)).toBe("0.05%");
  });

  it("picks formatMoney when kind is money and appends /month for USD/month", () => {
    expect(formatMetric(1234.5, moneyPerRunInfo)).toBe("$1,234.50");
    expect(formatMetric(0.0123, moneyPerRunInfo)).toBe("$0.0123");
    expect(formatMetric(41250, monthlyMoneyInfo)).toBe("$41,250.00/month");
  });

  it("picks formatSeconds when unit is s", () => {
    expect(formatMetric(1.25, secondsInfo)).toBe("1.25 s");
  });

  it("formats count with 2 decimals (calls per run is a mean)", () => {
    expect(formatMetric(3.25, countInfo)).toBe("3.25");
    expect(formatMetric(3, countInfo)).toBe("3.00");
    expect(formatMetric(18847.2, countInfo)).toBe("18,847.20");
  });

  it("falls back to formatNumber when info is missing or unknown", () => {
    expect(formatMetric(1234.5, null)).toBe("1,235");
  });

  it("returns unknown for invalid inputs", () => {
    expect(formatMetric(null, rateInfo)).toBe(UNKNOWN);
    expect(formatMetric(undefined, monthlyMoneyInfo)).toBe(UNKNOWN);
    expect(formatMetric(NaN, secondsInfo)).toBe(UNKNOWN);
    expect(formatMetric(Infinity, countInfo)).toBe(UNKNOWN);
  });
});

describe("formatInterval", () => {
  it("formats point with interval as 'fmt(value) [fmt(lo), fmt(hi)]'", () => {
    expect(formatInterval(0.82, [0.76, 0.87], formatRate)).toBe("82.0% [76.0%, 87.0%]");
    expect(formatInterval(1.25, [1.1, 1.4], formatSeconds)).toBe("1.25 s [1.10 s, 1.40 s]");
  });

  it("returns just fmt(value) when interval is null", () => {
    expect(formatInterval(0.82, null, formatRate)).toBe("82.0%");
  });

  it("returns 'unknown' when value is null or invalid", () => {
    expect(formatInterval(null, [0.76, 0.87], formatRate)).toBe(UNKNOWN);
    expect(formatInterval(undefined, [0.76, 0.87], formatRate)).toBe(UNKNOWN);
    expect(formatInterval(NaN, [0.76, 0.87], formatRate)).toBe(UNKNOWN);
  });
});
