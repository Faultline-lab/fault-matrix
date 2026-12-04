import type { CompareDimension } from "./recommendation";
import { comparisonUnit, type ComparisonUnit } from "./comparison";

/**
 * Chart geometry for the confirmation dumbbell (A1) and the dual-scope rate
 * bound tracks (A2). These functions only turn API numbers into pixel
 * positions; they never derive a statistic.
 */

export type Domain = [number, number];

export interface DumbbellMark {
  name: string;
  deltaX: number | null;
  ciStartX: number | null;
  ciEndX: number | null;
  budgetX: number | null;
}

/** Linear position of `value` in `domain`, from 0 to `width`. */
export function scaleX(value: number, domain: Domain, width: number): number {
  const [lo, hi] = domain;
  if (hi === lo) return width / 2;
  return ((value - lo) / (hi - lo)) * width;
}

/**
 * One shared percentage-change domain for every row: it always contains 0 and
 * every delta, change interval endpoint and budget the API returned, padded by
 * 5% of its span on both sides.
 */
export function percentDomain(rows: CompareDimension[]): Domain {
  const values = [0];
  for (const row of rows) {
    if (row.delta !== null) values.push(row.delta);
    if (row.ci) values.push(row.ci[0], row.ci[1]);
    if (row.budget !== null) values.push(row.budget);
  }
  let lo = Math.min(...values);
  let hi = Math.max(...values);
  const span = hi - lo || 1;
  lo -= span * 0.05;
  hi += span * 0.05;
  return [lo, hi];
}

/** Pixel marks for every dimension, in the API's dimension order. */
export function dumbbellMarks(
  rows: CompareDimension[],
  width: number,
  domain: Domain = percentDomain(rows)
): { domain: Domain; marks: DumbbellMark[] } {
  const marks = rows.map((row) => ({
    name: row.name,
    deltaX: row.delta === null ? null : scaleX(row.delta, domain, width),
    ciStartX: row.ci === null ? null : scaleX(row.ci[0], domain, width),
    ciEndX: row.ci === null ? null : scaleX(row.ci[1], domain, width),
    budgetX: row.budget === null ? null : scaleX(row.budget, domain, width),
  }));
  return { domain, marks };
}

/** Evenly spaced axis ticks over the domain, with their pixel positions. */
export function percentTicks(
  domain: Domain,
  width: number,
  count = 5
): Array<{ value: number; x: number }> {
  const [lo, hi] = domain;
  const step = (hi - lo) / count;
  return Array.from({ length: count + 1 }, (_, i) => {
    const value = lo + step * i;
    return { value, x: scaleX(value, domain, width) };
  });
}

function niceStep(span: number, count: number): number {
  const raw = span / Math.max(1, count);
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const normalized = raw / magnitude;
  const multiple =
    normalized <= 1 ? 1 : normalized <= 2 ? 2 : normalized <= 2.5 ? 2.5 : normalized <= 5 ? 5 : 10;
  return multiple * magnitude;
}

/**
 * Round axis ticks for a continuous change axis: the domain is snapped outward
 * to whole multiples of a 1/2/2.5/5 × 10^n step, so the labels read -75%, -50%,
 * -25%, 0%, +25% instead of -71.0%, -33.5%, +3.9%… (positioning only, rule h).
 */
export function niceTicks(
  domain: Domain,
  width: number,
  count = 4
): { domain: Domain; ticks: Array<{ value: number; x: number }> } {
  const [lo, hi] = domain;
  const span = hi - lo;
  if (!(span > 0)) {
    return { domain, ticks: [{ value: lo, x: scaleX(lo, domain, width) }] };
  }
  const step = niceStep(span, count);
  const niceLo = Math.floor(lo / step + 1e-9) * step;
  const niceHi = Math.ceil(hi / step - 1e-9) * step;
  const snapped: Domain = [niceLo, niceHi];
  const steps = Math.round((niceHi - niceLo) / step);
  const ticks = Array.from({ length: steps + 1 }, (_, i) => {
    const value = Number((niceLo + i * step).toPrecision(12));
    return { value, x: scaleX(value, snapped, width) };
  });
  return { domain: snapped, ticks };
}

export interface DumbbellGroup {
  unit: ComparisonUnit;
  title: string;
  rows: CompareDimension[];
  domain: Domain;
  ticks: Array<{ value: number; x: number }>;
  marks: DumbbellMark[];
}

const GROUP_TITLES: Record<ComparisonUnit, string> = {
  relative: "relative change (%)",
  points: "absolute change (pp)",
  absolute: "absolute change",
};

/**
 * The dumbbell's rows split by unit, each group with its own domain and axis:
 * a percentage change and a percentage-point change never share a scale
 * (faultgate/compare.py RELATIVE vs the absolute dimensions).
 */
export function dumbbellGroups(
  rows: CompareDimension[],
  width: number,
  tickCount = 4
): DumbbellGroup[] {
  const order: ComparisonUnit[] = ["relative", "points", "absolute"];
  const groups: DumbbellGroup[] = [];
  for (const unit of order) {
    const members = rows.filter(
      (row) => comparisonUnit(row.name, row.note) === unit
    );
    if (members.length === 0) continue;
    const { domain, ticks } = niceTicks(percentDomain(members), width, tickCount);
    groups.push({
      unit,
      title: GROUP_TITLES[unit],
      rows: members,
      domain,
      ticks,
      marks: dumbbellMarks(members, width, domain).marks,
    });
  }
  return groups;
}

/** A rate bound is drawn on the fixed 0%..100% domain (CHARTS A2). */
export const RATE_DOMAIN: Domain = [0, 1];

export interface RateTrackMark {
  lowerX: number;
  upperX: number;
  limitX: number | null;
}

export function rateTrackMark(
  lower: number,
  upper: number,
  limit: number | null | undefined,
  width: number
): RateTrackMark {
  return {
    lowerX: scaleX(lower, RATE_DOMAIN, width),
    upperX: scaleX(upper, RATE_DOMAIN, width),
    limitX:
      limit === null || limit === undefined
        ? null
        : scaleX(limit, RATE_DOMAIN, width),
  };
}

/** 0%, 25%, 50%, 75% and 100% ticks on the fixed rate domain. */
export function rateTicks(width: number): Array<{ value: number; x: number }> {
  return [0, 0.25, 0.5, 0.75, 1].map((value) => ({
    value,
    x: scaleX(value, RATE_DOMAIN, width),
  }));
}
