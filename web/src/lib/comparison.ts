import { formatMoney, formatNumber, formatRate } from "./format";

/**
 * faultgate/compare.py:22 `RELATIVE = {"approach", "cost", "speed"}`: those
 * changes are `(candidate - baseline) / baseline`, so they are percentages.
 * speed_p95 belongs to them too: its delta is `(c95 - b95) / b95`
 * (faultgate/compare.py:377) and report.py:134 prints its budget as a percent.
 * Every other dimension is an absolute difference.
 */
const RELATIVE = new Set(["approach", "cost", "speed", "speed_p95"]);
/** faultgate/report.py:110 `ABSOLUTE_DIMS = {"correctness", "consistency"}`: a rate difference (percentage points). */
const ABSOLUTE_RATE = new Set(["correctness", "consistency"]);

export type ComparisonUnit = "relative" | "points" | "absolute";

/**
 * The unit faultgate uses for a dimension. An unknown dimension is an absolute
 * plain number: never a percentage.
 *
 * `note` is the dimension's own faultgate note: a relative dimension whose
 * baseline mean is 0 falls back to an absolute change and says so in the note
 * (compare.py:344-346, report.py:115) — then the delta is a plain difference.
 */
export function comparisonUnit(
  dimension: string,
  note?: string | null
): ComparisonUnit {
  if (note?.includes("absolute change")) return "absolute";
  if (RELATIVE.has(dimension)) return "relative";
  if (ABSOLUTE_RATE.has(dimension)) return "points";
  return "absolute";
}

const signedPercent = new Intl.NumberFormat("en-US", {
  style: "percent",
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
  signDisplay: "exceptZero",
});

const unsignedPercent = new Intl.NumberFormat("en-US", {
  style: "percent",
  minimumFractionDigits: 0,
  maximumFractionDigits: 0,
});

const pointsNumber = new Intl.NumberFormat("en-US", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
  signDisplay: "exceptZero",
});

const pointsBudgetNumber = new Intl.NumberFormat("en-US", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

function signedPlain(x: number): string {
  const text = formatNumber(x);
  return x > 0 ? `+${text}` : text;
}

/** A signed percentage, e.g. "-54.7%". */
export function formatSignedPercent(x: number | null | undefined): string {
  return x === null || x === undefined || !Number.isFinite(x)
    ? "unknown"
    : signedPercent.format(x);
}

/** A signed percentage-point number without the unit, e.g. "+8.3". */
export function formatSignedPoints(x: number | null | undefined): string {
  return x === null || x === undefined || !Number.isFinite(x)
    ? "unknown"
    : pointsNumber.format(x * 100);
}

/** A change in its dimension's unit: "8.3 pp", "-54.7%", "+0.08333". */
export function formatComparisonChange(
  dimension: string,
  value: number | null | undefined,
  note?: string | null
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "unknown";
  }
  const unit = comparisonUnit(dimension, note);
  if (unit === "relative") return signedPercent.format(value);
  if (unit === "points") return `${formatSignedPoints(value)} pp`;
  return signedPlain(value);
}

/** A change interval in its dimension's unit: "[-16.7 pp, +33.3 pp]". */
export function formatComparisonInterval(
  dimension: string,
  ci: (number | null | undefined)[] | null | undefined,
  note?: string | null
): string | null {
  if (!ci || ci.length < 2) return null;
  const lo = ci[0];
  const hi = ci[1];
  if (
    lo === null ||
    lo === undefined ||
    hi === null ||
    hi === undefined ||
    !Number.isFinite(lo) ||
    !Number.isFinite(hi)
  ) {
    return null;
  }
  return `[${formatComparisonChange(dimension, lo, note)}, ${formatComparisonChange(dimension, hi, note)}]`;
}

/**
 * The budget in the dimension's unit. faultgate's `_cmp_budget` prints relative
 * budgets as a signed percent; the absolute-rate budget is the plain fraction,
 * shown here in percentage points ("8.3 pp"). A fixed allowance reads better
 * with "±" than with a direction.
 */
export function formatComparisonBudget(
  dimension: string,
  value: number | null | undefined
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "unknown";
  }
  const unit = comparisonUnit(dimension);
  if (unit === "relative") {
    return `±${unsignedPercent.format(Math.abs(value))}`;
  }
  if (unit === "points") return `${pointsBudgetNumber.format(value * 100)} pp`;
  return formatNumber(value);
}

/** A baseline/candidate value in the dimension's own unit ("83.3%", "$0.00172", "591.7 ms", "3.25 calls"). */
export function formatComparisonValue(
  dimension: string,
  value: number | null | undefined,
  unit: string | null
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "unknown";
  }
  if (comparisonUnit(dimension) === "points" || unit === "rate") {
    return formatRate(value);
  }
  if (unit === "usd") return formatMoney(value);
  if (unit === "ms") return `${formatNumber(value)} ms`;
  if (unit === "calls") return `${formatNumber(value)} calls`;
  return formatNumber(value);
}

/** An axis tick for a group: signed percent for relative, signed points for absolute rates. */
export function formatComparisonTick(
  unit: ComparisonUnit,
  value: number
): string {
  if (unit === "relative") return formatSignedPercent(value);
  if (unit === "points") return formatSignedPoints(value);
  return signedPlain(value);
}
