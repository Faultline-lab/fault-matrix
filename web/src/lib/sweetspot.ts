/**
 * The sweet spot: the setup with the highest net value for THIS business.
 *
 * Pure arithmetic over measured numbers, equal to src/fault_matrix/bench.py's
 * net_value_per_month:
 *   running        = cost_per_run_usd * volume
 *   failure        = volume * (1 - correctness) * cost_per_failure
 *   violation      = volume * violation_rate * cost_per_violation
 *   poor quality   = failure + violation
 *   total cost     = running + poor quality
 *   net value      = volume * correctness * value_per_success - total cost
 * Nothing here is a statistic and nothing here invents a point: a setup missing
 * any of the five measured numbers is listed as not fully measured, not plotted.
 *
 * Round-2 rules (FIX-R2 D1/D3/D6):
 *  - the monthly budget caps RUNNING cost (cost per run * volume), the server's
 *    monthly_cost_usd; failure and violation costs are losses, not spend;
 *  - money compares at the cent, cents(x) = floor(x * 100 + 0.5), never with a
 *    relative epsilon, exactly as the Python reference does;
 *  - a missing money rate prices nothing: no net or failure number is invented
 *    from a zero substitute, so such a setup is not a priced candidate at all.
 */

export type Money = {
  valuePerSuccess: number | null;
  costPerFailure: number | null;
  costPerViolation: number | null;
};
export type Limits = { maxMonthlyCost?: number; maxLatencyP95?: number; minCorrectness?: number };
/** A stored metric must the form does not edit, compared to the measured point. */
export type MetricMust = { metric: string; min?: number; max?: number };
/** A fact's value keeps its JSON type: true stays true, 4 stays 4, a price map stays a map (D4). */
export type FactValue =
  | string
  | number
  | boolean
  | null
  | FactValue[]
  | { [key: string]: FactValue };
export type SetupIn = {
  configId: string;
  label: string;
  options: Record<string, string>;
  // Every declared value of every fact, with its JSON type (D4): two factors
  // declaring one fact keep both values. Labels stringify for display only.
  facts: Record<string, FactValue[]>;
  tieGroup: number | null;
  correctness: number | null;
  violationRate: number | null;
  costPerRun: number | null;
  latencyP95: number | null;
  consistency: number | null;
};
/**
 * One fact must. `allowed` is an `in` must: a fact nobody declares fails closed,
 * matching the server's all_met. `forbidden` is the `not_in` must: a missing
 * fact PASSES (demand.py's predicate), any declared forbidden value fails.
 */
export type FactMust = { fact: string; allowed: FactValue[]; forbidden?: FactValue[] };
export type Inputs = {
  volume: number;
  money: Money;
  limits: Limits;
  factMusts: FactMust[];
  metricMusts?: MetricMust[];
};
export type SetupOut = SetupIn & {
  measured: boolean;
  runningCost: number;
  failureCost: number;
  violationCost: number;
  poorQualityCost: number;
  totalCost: number;
  netValue: number;
  excluded: boolean;
  excludedBy: string[];
  onFrontier: boolean;
};
export type SweetSpotResult = {
  setups: SetupOut[];
  notMeasured: SetupIn[];
  sweetSpot: string | null;
  top3: { configId: string; reason: string }[];
  tiedWithSweetSpot: string[];
  empty: "none-measured" | "all-excluded" | "one-setup" | null;
};

const MAX_BUDGET = "max monthly budget";
const MAX_LATENCY = "max p95 latency";
const MIN_CORRECTNESS = "min correctness";

/** The three money metrics: the only limits that compare at the cent (D3). */
const MONEY_METRICS = new Set([
  "cost_per_run_usd",
  "monthly_cost_usd",
  "net_value_per_month",
]);

function isNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

/**
 * The one money grain, both languages (D3): floor(x * 100 + 0.5). Never Python's
 * round() and never a relative epsilon, so $900,000,000.10 beats .00 and $0.125
 * lands on 13 cents, above a $0.12 limit, identically in JS and Python.
 */
function toCents(value: number): number {
  return Math.floor(value * 100 + 0.5);
}

/** A fact value as the text a label shows; a list or map keeps its JSON shape. */
export function factLabel(value: FactValue): string {
  return typeof value === "object" && value !== null ? JSON.stringify(value) : String(value);
}

/**
 * JSON equality, exactly as demand.py's same_json: a boolean never equals the
 * number it equals in JavaScript, a string never equals a boolean or a number,
 * 1 equals 1.0, and two objects compare by their members (D4).
 */
export function sameFact(left: FactValue, right: FactValue): boolean {
  if (typeof left !== typeof right) return false;
  if (left === null || right === null) return left === right;
  if (typeof left !== "object") return left === right;
  if (Array.isArray(left) !== Array.isArray(right)) return false;
  if (Array.isArray(left) && Array.isArray(right)) {
    return (
      left.length === right.length &&
      left.every((value, index) => sameFact(value, right[index] as FactValue))
    );
  }
  const a = left as { [key: string]: FactValue };
  const b = right as { [key: string]: FactValue };
  const keys = Object.keys(a);
  return (
    keys.length === Object.keys(b).length &&
    keys.every((key) => key in b && sameFact(a[key] as FactValue, b[key] as FactValue))
  );
}

/** Every declared value of a fact, with its JSON type (D4). */
function declaredFacts(setup: SetupIn, fact: string): FactValue[] {
  return setup.facts[fact] ?? [];
}

/** Whether this setup breaks the fact must. */
function brokenFact(setup: SetupIn, must: FactMust): boolean {
  const values = declaredFacts(setup, must.fact);
  if (must.forbidden !== undefined) {
    // not_in: a missing fact passes, any declared forbidden value fails.
    return values.some((value) => must.forbidden?.some((bad) => sameFact(value, bad)));
  }
  // in: every declared value must be allowed; a fact nobody declares fails closed,
  // matching the server's all_met (every must "met", never "unknown").
  return (
    values.length === 0 ||
    values.some((value) => !must.allowed.some((wanted) => sameFact(value, wanted)))
  );
}

/**
 * The frontier: ids no other point beats on both cost and quality (lower-or-equal
 * cost AND higher-or-equal quality, one strictly). Returned in cost order, then id.
 */
export function frontier(points: { id: string; cost: number; quality: number }[]): string[] {
  // ponytail: O(n^2) scan, fine for a page of setups; a sort-based sweep if thousands.
  const onFrontier = points.filter(
    (point) =>
      !points.some(
        (other) =>
          other !== point &&
          other.cost <= point.cost &&
          other.quality >= point.quality &&
          (other.cost < point.cost || other.quality > point.quality)
      )
  );
  onFrontier.sort((a, b) => a.cost - b.cost || a.id.localeCompare(b.id));
  return onFrontier.map((point) => point.id);
}

/** USD to the display currency; the rate is the user's, never ours. */
export function convert(usd: number, currency: "USD" | "INR", inrPerUsd: number): number {
  return currency === "INR" ? usd * inrPerUsd : usd;
}

function pct(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

/** The measured point a stored metric must compares to, or null when unknown. */
function metricPoint(setup: SetupOut, metric: string): number | null {
  switch (metric) {
    case "correctness":
      return setup.correctness;
    case "violation_rate":
      return setup.violationRate;
    case "cost_per_run_usd":
      return setup.costPerRun;
    case "latency_p95_s":
      return setup.latencyP95;
    case "consistency":
      return setup.consistency;
    case "monthly_cost_usd":
      // The server's monthly_cost_usd is running cost (D1); a stored cap on it
      // must be enforced here too, not skipped.
      return setup.runningCost;
    case "net_value_per_month":
      return setup.netValue;
    default:
      return null;
  }
}

function money(value: number): string {
  return `$${value.toFixed(2)}`;
}

/** One plain sentence against the next setup in the net-value order. */
export function reasonFor(
  spot: SetupOut,
  next: SetupOut | undefined,
  candidateCount: number,
  formatMoney: (value: number) => string = money
): string {
  const correctness = spot.correctness ?? 0;
  if (!next) {
    const which = candidateCount === 1 ? "only" : "last";
    return `${spot.label} is the ${which} setup that meets every must and limit: ${pct(
      correctness
    )} correctness at ${formatMoney(spot.totalCost)} a month.`;
  }
  const points = (correctness - (next.correctness ?? 0)) * 100;
  const quality =
    points > 0
      ? `${points.toFixed(1)} points more correctness`
      : points < 0
        ? `${Math.abs(points).toFixed(1)} points less correctness`
        : "the same correctness";
  const delta = spot.totalCost - next.totalCost;
  const cost =
    delta === 0
      ? "the same monthly cost"
      : `${formatMoney(Math.abs(delta))} ${delta > 0 ? "more" : "less"}`;
  return `${quality} than ${next.label} for ${cost} a month.`;
}

export function computeSweetSpot(setups: SetupIn[], inputs: Inputs): SweetSpotResult {
  const { volume, money: rates, limits, factMusts } = inputs;

  // No rate, no money numbers (D6): a missing rate is never read as zero, so no
  // setup is priced and none is a candidate. The rows stay reported as not
  // measured rather than carrying an invented $0.00 failure cost or net value.
  const priced =
    isNumber(rates.valuePerSuccess) &&
    isNumber(rates.costPerFailure) &&
    isNumber(rates.costPerViolation)
      ? {
          valuePerSuccess: rates.valuePerSuccess,
          costPerFailure: rates.costPerFailure,
          costPerViolation: rates.costPerViolation,
        }
      : null;

  const notMeasured: SetupIn[] = [];
  const measured: SetupOut[] = [];

  for (const setup of setups) {
    const { correctness, violationRate, costPerRun, latencyP95, consistency } = setup;
    if (
      priced === null ||
      !isNumber(correctness) ||
      !isNumber(violationRate) ||
      !isNumber(costPerRun) ||
      !isNumber(latencyP95) ||
      !isNumber(consistency)
    ) {
      notMeasured.push(setup);
      continue;
    }

    const runningCost = costPerRun * volume;
    const failureCost = volume * (1 - correctness) * priced.costPerFailure;
    const violationCost = volume * violationRate * priced.costPerViolation;
    const poorQualityCost = failureCost + violationCost;
    const totalCost = runningCost + poorQualityCost;
    const netValue = volume * correctness * priced.valuePerSuccess - totalCost;

    const row: SetupOut = {
      ...setup,
      measured: true,
      runningCost,
      failureCost,
      violationCost,
      poorQualityCost,
      totalCost,
      netValue,
      excluded: false,
      excludedBy: [],
      onFrontier: false,
    };

    const excludedBy: string[] = [];
    for (const must of factMusts) {
      if (brokenFact(setup, must)) excludedBy.push(must.fact);
    }
    // Stored metric musts the form does not edit (e.g. violation_rate, and the
    // money ones D5 asks for) are part of the demand, so the browser's eligible
    // set matches the server's.
    for (const must of inputs.metricMusts ?? []) {
      const value = metricPoint(row, must.metric);
      if (value === null) continue;
      // Money compares at the cent; every other limit compares raw (D3, CTO).
      const moneyMetric = MONEY_METRICS.has(must.metric);
      const below = (a: number, b: number) =>
        moneyMetric ? toCents(a) < toCents(b) : a < b;
      const above = (a: number, b: number) =>
        moneyMetric ? toCents(a) > toCents(b) : a > b;
      if (must.min !== undefined && below(value, must.min)) {
        excludedBy.push(must.metric);
      }
      if (must.max !== undefined && above(value, must.max)) {
        excludedBy.push(must.metric);
      }
    }
    // The budget caps running cost, not the all-in cost (D1).
    if (limits.maxMonthlyCost !== undefined && toCents(runningCost) > toCents(limits.maxMonthlyCost)) {
      excludedBy.push(MAX_BUDGET);
    }
    if (
      limits.maxLatencyP95 !== undefined &&
      latencyP95 > limits.maxLatencyP95
    ) {
      excludedBy.push(MAX_LATENCY);
    }
    if (limits.minCorrectness !== undefined && correctness < limits.minCorrectness) {
      excludedBy.push(MIN_CORRECTNESS);
    }
    row.excluded = excludedBy.length > 0;
    row.excludedBy = excludedBy;
    measured.push(row);
  }

  const frontierIds = new Set(
    frontier(
      measured
        .filter((setup) => !setup.excluded)
        .map((setup) => ({
          id: setup.configId,
          cost: setup.totalCost,
          quality: setup.correctness ?? 0,
        }))
    )
  );
  for (const setup of measured) setup.onFrontier = frontierIds.has(setup.configId);

  // Chart 1 joins along increasing quality: correctness ascending.
  measured.sort(
    (a, b) => (a.correctness ?? 0) - (b.correctness ?? 0) || a.configId.localeCompare(b.configId)
  );

  // Ties on net value: higher cents(net), then lower cents(total), then configId
  // (D3). No relative epsilon: ten cents on a large net is a real difference.
  const candidates = measured
    .filter((setup) => !setup.excluded)
    .sort((a, b) => {
      const net = toCents(b.netValue) - toCents(a.netValue);
      return net !== 0
        ? net
        : toCents(a.totalCost) - toCents(b.totalCost) || a.configId.localeCompare(b.configId);
    });

  const spot = candidates[0];
  const sweetSpot = spot?.configId ?? null;

  const top3 = candidates
    .slice(0, 3)
    .map((setup, index) => ({
      configId: setup.configId,
      reason: reasonFor(setup, candidates[index + 1], candidates.length),
    }));

  const tiedWithSweetSpot =
    spot !== undefined && spot.tieGroup !== null
      ? measured
          .filter((setup) => setup.configId !== spot.configId && setup.tieGroup === spot.tieGroup)
          .map((setup) => setup.configId)
      : [];

  const empty =
    measured.length === 0
      ? "none-measured"
      : candidates.length === 0
        ? "all-excluded"
        : measured.length === 1
          ? "one-setup"
          : null;

  return { setups: measured, notMeasured, sweetSpot, top3, tiedWithSweetSpot, empty };
}

// ---------------------------------------------------------------------------
// API mapping (GET /api/leaderboard's LeaderboardItem)
// ---------------------------------------------------------------------------

type Json = Record<string, unknown>;

function isObject(value: unknown): value is Json {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function metricValue(metrics: unknown, name: string): number | null {
  if (!isObject(metrics)) return null;
  const entry = metrics[name];
  if (!isObject(entry)) return null;
  return isNumber(entry.value) ? entry.value : null;
}

function stringMap(value: unknown): Record<string, string> {
  if (!isObject(value)) return {};
  const out: Record<string, string> = {};
  for (const [key, entry] of Object.entries(value)) {
    if (typeof entry === "string") out[key] = entry;
  }
  return out;
}

/** A value the API may send as a fact: any JSON value, nested lists and maps included (D4). */
export function isFactValue(value: unknown): value is FactValue {
  if (value === null) return true;
  if (typeof value === "string" || typeof value === "boolean") return true;
  if (typeof value === "number") return Number.isFinite(value);
  if (Array.isArray(value)) return value.every(isFactValue);
  return (
    typeof value === "object" &&
    Object.values(value as Record<string, unknown>).every(isFactValue)
  );
}

/**
 * `facts` as the API sends them: every declared value keeps its JSON type (D4),
 * so a boolean stays true and a number stays 4 instead of becoming "True"/"4".
 */
function factValueListMap(value: unknown): Record<string, FactValue[]> {
  if (!isObject(value)) return {};
  const out: Record<string, FactValue[]> = {};
  for (const [key, entry] of Object.entries(value)) {
    if (Array.isArray(entry)) {
      const values = entry.filter(isFactValue);
      // An empty or malformed list declares nothing; keep a single old-style value.
      if (values.length > 0) out[key] = values;
    } else if (isFactValue(entry)) {
      out[key] = [entry];
    }
  }
  return out;
}

/**
 * Maps leaderboard items to setups. `facts` is optional per item (ticket SERVER
 * adds it; the schema version stays 3), so an item without it has no facts.
 * Unknown or malformed entries are dropped rather than thrown on.
 */
export function setupsFromLeaderboard(items: unknown[]): SetupIn[] {
  const out: SetupIn[] = [];
  for (const item of items) {
    if (!isObject(item)) continue;
    const configId = item.config_id;
    if (typeof configId !== "string") continue;

    const options = stringMap(item.options);
    const pairs = Object.entries(options).map(([factor, option]) => `${factor}=${option}`);

    out.push({
      configId,
      label: pairs.length > 0 ? pairs.join(", ") : configId,
      options,
      facts: factValueListMap(item.facts),
      tieGroup: isNumber(item.tie_group) ? item.tie_group : null,
      correctness: metricValue(item.metrics, "correctness"),
      violationRate: metricValue(item.metrics, "violation_rate"),
      costPerRun: metricValue(item.metrics, "cost_per_run_usd"),
      latencyP95: metricValue(item.metrics, "latency_p95_s"),
      consistency: metricValue(item.metrics, "consistency"),
    });
  }
  return out;
}
