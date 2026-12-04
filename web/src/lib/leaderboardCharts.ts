import type { Domain } from "./charts";
import { scaleX } from "./charts";
import { formatCount } from "./format";

export interface IntervalCellLike {
  value: number | null | undefined;
  interval?: (number | null | undefined)[] | null;
}

function isNum(x: number | null | undefined): x is number {
  return typeof x === "number" && Number.isFinite(x);
}

/**
 * The in-table interval bar's axis for one column: the smallest interval lower
 * bound and the largest interval upper bound among the rows the API returned.
 * This is a drawing position for those rows, not a statistic: passing `fixed`
 * (the 0..1 domain for rate metrics) skips the scan.
 */
export function intervalDomain(
  cells: Array<IntervalCellLike | null | undefined>,
  fixed?: Domain
): Domain {
  if (fixed) return fixed;
  const values: number[] = [];
  for (const cell of cells) {
    if (!cell) continue;
    const interval = cell.interval;
    if (
      interval &&
      interval.length >= 2 &&
      isNum(interval[0]) &&
      isNum(interval[1])
    ) {
      values.push(interval[0], interval[1]);
    } else if (isNum(cell.value)) {
      values.push(cell.value);
    }
  }
  if (values.length === 0) return [0, 1];
  let lo = Math.min(...values);
  let hi = Math.max(...values);
  if (hi === lo) {
    const pad = Math.abs(lo) * 0.05 || 1;
    lo -= pad;
    hi += pad;
  }
  return [lo, hi];
}

/** Widen a domain by `fraction` of its span on both sides (marker breathing room). */
export function padDomain([lo, hi]: Domain, fraction = 0.02): Domain {
  const span = hi - lo || 1;
  return [lo - span * fraction, hi + span * fraction];
}

const NICE_STEPS = [1, 2, 2.5, 5, 10];

/**
 * Round axis ticks inside `domain`: the step is a 1/2/2.5/5 multiple of a power
 * of ten, so a money axis reads $46,000 not $45,180.07. These are drawing
 * positions for the axis, never a statistic (the values plotted are the API's).
 */
export function niceTicks(
  domain: Domain,
  width: number,
  count = 4
): Array<{ value: number; x: number }> {
  const [lo, hi] = domain;
  const span = hi - lo;
  if (!(span > 0)) {
    return [{ value: lo, x: scaleX(lo, domain, width) }];
  }
  const raw = span / Math.max(1, count);
  const base = Math.pow(10, Math.floor(Math.log10(raw)));
  const step =
    (NICE_STEPS.find((fraction) => fraction * base >= raw) ?? 10) * base;
  const first = Math.ceil(lo / step) * step;
  const ticks: Array<{ value: number; x: number }> = [];
  for (let value = first; value <= hi + step * 1e-9; value += step) {
    // 0.25 steps accumulate float noise; snap each tick to 10 decimals.
    const snapped = Number(value.toFixed(10));
    ticks.push({ value: snapped, x: scaleX(snapped, domain, width) });
  }
  return ticks;
}

export interface IntervalBarGeometry {
  /** Lower and upper bounds as 0..1 fractions of the track. */
  start: number;
  width: number;
  /** Point tick as a 0..1 fraction of the track. */
  point: number;
}

function fraction(value: number, [lo, hi]: Domain): number {
  if (hi === lo) return 0.5;
  return Math.min(1, Math.max(0, (value - lo) / (hi - lo)));
}

/** "label: p50 0.51 s · p90 ... · p95 ... · p99 ... (n=56)" for one distribution side. */
export function percentileSummary(
  label: string,
  percentiles: {
    n: number;
    p50: number;
    p90: number;
    p95: number;
    p99: number;
  } | null | undefined,
  fmt: (value: number) => string
): string {
  if (!percentiles) return `${label}: unknown`;
  const p = percentiles;
  return `${label}: p50 ${fmt(p.p50)} · p90 ${fmt(p.p90)} · p95 ${fmt(p.p95)} · p99 ${fmt(p.p99)} (n=${formatCount(p.n)})`;
}

/**
 * Positions for one cell's interval bar: the interval distance and the point
 * tick, both clamped inside the track so a bar can never overflow it.
 */
export function intervalBarGeometry(
  value: number,
  interval: (number | null | undefined)[] | null | undefined,
  domain: Domain
): IntervalBarGeometry {
  const point = fraction(value, domain);
  if (!interval || interval.length < 2 || !isNum(interval[0]) || !isNum(interval[1])) {
    return { start: point, width: 0, point };
  }
  const a = fraction(interval[0], domain);
  const b = fraction(interval[1], domain);
  const start = Math.min(a, b);
  return {
    start,
    width: Math.min(Math.abs(b - a), 1 - start),
    point,
  };
}
