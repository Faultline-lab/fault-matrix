import type { components } from "../api/schema";

export type MetricInfo = components["schemas"]["MetricInfo"];

export const UNKNOWN = "unknown";
export const SEARCH_ESTIMATE = "search estimate (optimistic)";

function isInvalid(x: number | null | undefined): x is null | undefined {
  return x === null || x === undefined || typeof x !== "number" || !Number.isFinite(x);
}

const rateDecimalFormatter = new Intl.NumberFormat("en-US", {
  style: "percent",
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

const rateSigFigsFormatter = new Intl.NumberFormat("en-US", {
  style: "percent",
  maximumSignificantDigits: 3,
});

/**
 * Format a fraction as a percentage string.
 * - At 1% and above: one decimal ("82.0%")
 * - Below 1% and at or above 0.1%: one decimal ("0.5%")
 * - Below 0.1% and above 0: three significant figures ("0.0123%")
 * - Exactly 0: "0.0%"
 */
export function formatRate(x: number | null | undefined): string {
  if (isInvalid(x)) return UNKNOWN;
  if (x === 0) return "0.0%";
  if (Math.abs(x) >= 0.001) {
    return rateDecimalFormatter.format(x);
  }
  return rateSigFigsFormatter.format(x);
}

const moneyStandardFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

const moneySigFigsFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumSignificantDigits: 3,
  maximumSignificantDigits: 3,
});

/**
 * Format US dollars.
 * - Absolute value at or above $1: 2 decimals with thousands separators ("$1,234.50")
 * - Below $1 and not 0: 3 significant figures ("$0.0123")
 * - Exactly 0: "$0.00"
 * - Negative: leading minus ("-$12.00")
 */
export function formatMoney(x: number | null | undefined): string {
  if (isInvalid(x)) return UNKNOWN;
  if (x === 0) return "$0.00";
  if (Math.abs(x) >= 1) {
    return moneyStandardFormatter.format(x);
  }
  return moneySigFigsFormatter.format(x);
}

const secondsFormatter = new Intl.NumberFormat("en-US", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/**
 * Format seconds: 2 decimals + " s" ("1.25 s").
 */
export function formatSeconds(x: number | null | undefined): string {
  if (isInvalid(x)) return UNKNOWN;
  return `${secondsFormatter.format(x)} s`;
}

const countFormatter = new Intl.NumberFormat("en-US", {
  maximumFractionDigits: 0,
});

const weightedCountFormatter = new Intl.NumberFormat("en-US", {
  maximumSignificantDigits: 3,
});

/**
 * Format a count with thousands separators ("18,847"). A weighted (fractional)
 * count is not an observation, so it keeps the API's value with at most 3
 * significant figures behind "≈" ("≈0.667"), never a raw float or a rounded lie.
 */
export function formatCount(x: number | null | undefined): string {
  if (isInvalid(x)) return UNKNOWN;
  if (!Number.isInteger(x)) return `≈${weightedCountFormatter.format(x)}`;
  return countFormatter.format(x);
}

/**
 * The assignment after "k": "=2" for an observed count, "≈0.667" for a
 * weighted one, so the pair never reads "k=≈0.667".
 */
export function formatCountBinding(x: number | null | undefined): string {
  if (isInvalid(x)) return UNKNOWN;
  return Number.isInteger(x) ? `=${formatCount(x)}` : formatCount(x);
}

const fallbackNumberFormatter = new Intl.NumberFormat("en-US", {
  maximumSignificantDigits: 4,
});

/**
 * Fallback number formatter, up to 4 significant figures.
 */
export function formatNumber(x: number | null | undefined): string {
  if (isInvalid(x)) return UNKNOWN;
  return fallbackNumberFormatter.format(x);
}

const countMeanFormatter = new Intl.NumberFormat("en-US", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/**
 * Format a metric according to its MetricInfo specification.
 * - kind "rate" -> formatRate
 * - kind "money" -> formatMoney (append "/month" when unit is "USD/month")
 * - unit "s" -> formatSeconds
 * - kind "count" -> formatNumber with 2 decimals (calls per run is a mean, not an integer)
 * - else formatNumber
 */
export function formatMetric(
  value: number | null | undefined,
  info?: MetricInfo | null
): string {
  if (isInvalid(value)) return UNKNOWN;
  if (!info) return formatNumber(value);

  if (info.kind === "rate") {
    return formatRate(value);
  }
  if (info.kind === "money") {
    const formatted = formatMoney(value);
    return info.unit === "USD/month" ? `${formatted}/month` : formatted;
  }
  if (info.unit === "s") {
    return formatSeconds(value);
  }
  if (info.kind === "count") {
    return countMeanFormatter.format(value);
  }
  return formatNumber(value);
}

/**
 * The two halves of a value with an interval: the point estimate and
 * `[lo, hi]` (null when there is no usable interval).
 */
export function formatIntervalParts(
  value: number | null | undefined,
  interval: (number | null | undefined)[] | null | undefined,
  fmt: (x: number | null | undefined) => string
): { point: string; interval: string | null } {
  const point = fmt(value);
  if (isInvalid(value) || !interval || interval.length < 2) {
    return { point, interval: null };
  }
  const lo = interval[0];
  const hi = interval[1];
  if (isInvalid(lo) || isInvalid(hi)) {
    return { point, interval: null };
  }
  return { point, interval: `[${fmt(lo)}, ${fmt(hi)}]` };
}

/**
 * Format a point estimate with an interval: `${fmt(value)} [${fmt(lo)}, ${fmt(hi)}]`.
 * - When interval is null returns just fmt(value).
 * - When value is null returns "unknown".
 */
export function formatInterval(
  value: number | null | undefined,
  interval: (number | null | undefined)[] | null | undefined,
  fmt: (x: number | null | undefined) => string
): string {
  if (isInvalid(value)) return UNKNOWN;
  const parts = formatIntervalParts(value, interval, fmt);
  return parts.interval === null
    ? parts.point
    : `${parts.point} ${parts.interval}`;
}
