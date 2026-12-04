import type { components } from "../api/schema";
import { stackText } from "../components/Stack";
import { formatCount, UNKNOWN } from "./format";

export type ResultsResponse = components["schemas"]["ResultsResponse"];

// ---------------------------------------------------------------------------
// readCompare: narrow type-guard reader for the untyped compare dict
// ---------------------------------------------------------------------------

export interface CompareDimension {
  name: string;
  baseline: number | null;
  candidate: number | null;
  delta: number | null;
  ci: [number, number] | null;
  budget: number | null;
  label: string | null;
  unit: string | null;
  scenarios_needed: number | null;
  /** faultgate's own qualification for the dimension ("self-hosted cost is an estimate"). */
  note?: string | null;
}

export interface CompareSafety {
  violations: number | null;
}

/** One faultgate check's bad-event rate for baseline and candidate (compare.check_deltas). */
export interface CheckDelta {
  name: string;
  baseline: number | null;
  candidate: number | null;
  delta: number | null;
}

export interface CompareData {
  dimensions: CompareDimension[];
  safety: CompareSafety | null;
  /** Check deltas in the compare dict's own order (empty when absent). */
  checkDeltas: CheckDelta[];
  /** Confidence level of the change intervals (compare.ci_level), when given. */
  ciLevel: number | null;
}

function parseNum(val: unknown): number | null {
  if (typeof val === "number" && Number.isFinite(val)) {
    return val;
  }
  return null;
}

function parseStr(val: unknown): string | null {
  if (typeof val === "string" && val.trim().length > 0) {
    return val;
  }
  return null;
}

/**
 * ONE narrow type-guard reader for the untyped faultgate compare dict.
 * Returns only fields present with the right type:
 * per dimension {name, baseline, candidate, delta, ci: [lo, hi] | null, budget, label, unit, scenarios_needed},
 * and safety. Everything else is ignored.
 */
export function readCompare(x: unknown): CompareData | null {
  if (!x || typeof x !== "object" || Array.isArray(x)) {
    return null;
  }
  const obj = x as Record<string, unknown>;

  const dimensions: CompareDimension[] = [];
  if (obj.dimensions && typeof obj.dimensions === "object") {
    const rawDims = obj.dimensions as Record<string, unknown>;
    for (const [key, rawEntry] of Object.entries(rawDims)) {
      if (!rawEntry || typeof rawEntry !== "object") {
        continue;
      }
      const entry = rawEntry as Record<string, unknown>;

      let ci: [number, number] | null = null;
      if (Array.isArray(entry.ci) && entry.ci.length >= 2) {
        const lo = parseNum(entry.ci[0]);
        const hi = parseNum(entry.ci[1]);
        if (lo !== null && hi !== null) {
          ci = [lo, hi];
        }
      }

      dimensions.push({
        name: parseStr(entry.name) ?? key,
        baseline: parseNum(entry.baseline),
        candidate: parseNum(entry.candidate),
        delta: parseNum(entry.delta),
        ci,
        budget: parseNum(entry.budget),
        label: parseStr(entry.label),
        unit: parseStr(entry.unit),
        scenarios_needed: parseNum(entry.scenarios_needed),
        note: parseStr(entry.note),
      });
    }
  }

  let safety: CompareSafety | null = null;
  if (obj.safety && typeof obj.safety === "object") {
    const rawSafety = obj.safety as Record<string, unknown>;
    safety = { violations: parseNum(rawSafety.violations) };
  }

  const checkDeltas: CheckDelta[] = [];
  if (obj.check_deltas && typeof obj.check_deltas === "object") {
    for (const [key, rawEntry] of Object.entries(obj.check_deltas as Record<string, unknown>)) {
      if (!rawEntry || typeof rawEntry !== "object") continue;
      const entry = rawEntry as Record<string, unknown>;
      checkDeltas.push({
        name: key,
        baseline: parseNum(entry.baseline),
        candidate: parseNum(entry.candidate),
        delta: parseNum(entry.delta),
      });
    }
  }

  return {
    dimensions,
    safety,
    checkDeltas,
    ciLevel: parseNum(obj.ci_level),
  };
}

// ---------------------------------------------------------------------------
// readDemand: narrow reader for the untyped stored demand
// ---------------------------------------------------------------------------

export interface FactMustData {
  kind: "fact";
  fact: string;
  in: unknown[] | null;
  not_in: unknown[] | null;
}

export interface MetricMustData {
  kind: "metric";
  metric: string;
  min: number | null;
  max: number | null;
  confidence: number | null;
  scope: string | null;
}

export type MustData = FactMustData | MetricMustData;

export interface MoneyData {
  value_per_success_usd: number | null;
  cost_per_failure_usd: number | null;
  cost_per_violation_usd: number | null;
}

export interface PreferData {
  metric: string;
  tie: number | null;
}

export interface StoredDemand {
  volume_per_month: number | null;
  money: MoneyData | null;
  must: MustData[];
  prefer: PreferData[];
}

/**
 * Narrow reader for the untyped stored demand:
 * volume_per_month, money {value_per_success_usd, cost_per_failure_usd, cost_per_violation_usd},
 * must[] (fact musts: fact + in / not_in; metric musts: metric, min, max, confidence, scope),
 * prefer[] (metric, tie). Unknown shapes -> null fields.
 */
export function readDemand(x: unknown): StoredDemand {
  if (!x || typeof x !== "object") {
    return {
      volume_per_month: null,
      money: null,
      must: [],
      prefer: [],
    };
  }

  const obj = x as Record<string, unknown>;

  const volume_per_month = parseNum(obj.volume_per_month);

  let money: MoneyData | null = null;
  if (obj.money && typeof obj.money === "object") {
    const rawMoney = obj.money as Record<string, unknown>;
    money = {
      value_per_success_usd: parseNum(rawMoney.value_per_success_usd),
      cost_per_failure_usd: parseNum(rawMoney.cost_per_failure_usd),
      cost_per_violation_usd: parseNum(rawMoney.cost_per_violation_usd),
    };
  }

  const must: MustData[] = [];
  if (Array.isArray(obj.must)) {
    for (const item of obj.must) {
      if (!item || typeof item !== "object") continue;
      const m = item as Record<string, unknown>;
      if (typeof m.fact === "string") {
        must.push({
          kind: "fact",
          fact: m.fact,
          in: Array.isArray(m.in) ? m.in : Array.isArray(m.in_) ? (m.in_ as unknown[]) : null,
          not_in: Array.isArray(m.not_in) ? (m.not_in as unknown[]) : null,
        });
      } else if (typeof m.metric === "string") {
        must.push({
          kind: "metric",
          metric: m.metric,
          min: parseNum(m.min),
          max: parseNum(m.max),
          confidence: parseNum(m.confidence),
          scope: parseStr(m.scope),
        });
      }
    }
  }

  const prefer: PreferData[] = [];
  if (Array.isArray(obj.prefer)) {
    for (const item of obj.prefer) {
      if (!item || typeof item !== "object") continue;
      const p = item as Record<string, unknown>;
      if (typeof p.metric === "string") {
        prefer.push({
          metric: p.metric,
          tie: parseNum(p.tie),
        });
      }
    }
  }

  return {
    volume_per_month,
    money,
    must,
    prefer,
  };
}

// ---------------------------------------------------------------------------
// readConfirmationCandidate: the compared candidate named by the typed API
// ---------------------------------------------------------------------------

/**
 * `confirmation.candidate` is in the generated contract (RunnerUp | null, added
 * by feat/m4b-ui 398ed6c). Older results files store null; the sentence then
 * says "unknown" — never the incumbent, the leaderboard or the message.
 */
export function readConfirmationCandidate(
  results: ResultsResponse
): components["schemas"]["RunnerUp"] | null {
  return results.confirmation?.candidate ?? null;
}

// ---------------------------------------------------------------------------
// recommendationCase: PURE function matching the exact product sentences
// ---------------------------------------------------------------------------

export type RecommendationCaseType =
  | "SHIP"
  | "REVIEW"
  | "BLOCK_INCUMBENT"
  | "BLOCK_NO_INCUMBENT"
  | "BEST_IS_INCUMBENT"
  | "UNDECIDED"
  | "VERBATIM";

export interface RecommendationCaseResult {
  type: RecommendationCaseType;
  sentence: string;
  stack?: string;
  incumbent?: string;
  runnerUp?: string;
  dimensions?: string;
  need?: string;
  n?: number | string;
  /** REVIEW/BLOCK when the API does not expose the compared candidate's stack. */
  candidateMissing?: boolean;
  /** Sentence text before/after the word "unknown" that stands in for <stack>. */
  sentenceBeforeUnknown?: string;
  sentenceAfterUnknown?: string;
}

function extractWorseDimensions(compare: unknown): string {
  if (!compare || typeof compare !== "object") {
    return UNKNOWN;
  }
  const obj = compare as Record<string, unknown>;
  if (!obj.dimensions || typeof obj.dimensions !== "object") {
    return UNKNOWN;
  }
  const rawDims = obj.dimensions as Record<string, unknown>;
  const worseKeys: string[] = [];
  for (const [key, val] of Object.entries(rawDims)) {
    if (val && typeof val === "object") {
      const dimEntry = val as Record<string, unknown>;
      if (dimEntry.label === "WORSE") {
        worseKeys.push(key);
      }
    }
  }
  return worseKeys.length > 0 ? worseKeys.join(", ") : UNKNOWN;
}

function extractUndecidedNeedAndN(results: ResultsResponse): { need: string; n: number | string } | null {
  // 1. Look at results.holdout_needs
  if (Array.isArray(results.holdout_needs) && results.holdout_needs.length > 0) {
    const unknownNeed = results.holdout_needs.find((item) => item.status === "unknown");
    if (unknownNeed && unknownNeed.metric) {
      const nVal = unknownNeed.needed !== null && unknownNeed.needed !== undefined
        ? unknownNeed.needed
        : unknownNeed.note ?? undefined;
      if (nVal !== undefined) {
        return { need: unknownNeed.metric, n: nVal };
      }
    }
  }

  // 2. Look at results.incumbent?.musts
  if (results.incumbent?.musts && Array.isArray(results.incumbent.musts)) {
    const unknownMust = results.incumbent.musts.find((m) => m.status === "unknown");
    if (unknownMust && unknownMust.must) {
      const nVal = unknownMust.runs_needed !== null && unknownMust.runs_needed !== undefined
        ? unknownMust.runs_needed
        : unknownMust.note ?? undefined;
      if (nVal !== undefined) {
        return { need: unknownMust.must, n: nVal };
      }
    }
  }

  return null;
}

/**
 * PURE function returning which product outcome sentence applies and its parts.
 *
 * Python codebase citations:
 * - SHIP: src/fault_matrix/confirm.py:85-86,102-103; src/fault_matrix/search.py:579-586; src/fault_matrix/server/models.py:286-293
 * - REVIEW: src/fault_matrix/confirm.py:87-97,106-107; src/fault_matrix/search.py:581-586
 * - BLOCK with an incumbent: src/fault_matrix/confirm.py:98-100,104-105; src/fault_matrix/search.py:581-586
 * - No incumbent and confirmation blocked: src/fault_matrix/confirm.py:99-100,105; src/fault_matrix/search.py:581-586; src/fault_matrix/server/api.py:178-187,276
 * - Best stack is the incumbent: src/fault_matrix/confirm.py:49-50; src/fault_matrix/search.py:521-524,527-530
 * - UNDECIDED: src/fault_matrix/decide.py:312-364,425-434; src/fault_matrix/search.py:587-611; src/fault_matrix/results.py:132-138
 * - NONE / PROVISIONAL: src/fault_matrix/decide.py:306-310; src/fault_matrix/search.py:566-577,612-615
 */
export function recommendationCase(
  results: ResultsResponse,
  factorList?: string[]
): RecommendationCaseResult {
  const factors =
    factorList ??
    (results.factors && Object.keys(results.factors).length > 0
      ? Object.keys(results.factors)
      : Object.keys(
          results.recommendation?.options ||
            results.incumbent?.options ||
            results.runner_up?.options ||
            {}
        ));

  const stack = stackText(results.recommendation?.options, factors);
  const incumbent = stackText(results.incumbent?.options, factors);
  const runnerUp = stackText(results.runner_up?.options, factors);

  // REVIEW/BLOCK: <stack> is the compared candidate, never the incumbent the
  // API's recommendation names (src/fault_matrix/confirm.py:104-107 keeps the
  // incumbent in `recommendation`). The candidate is not in the typed contract
  // yet, so it is read through one guard; absent -> "unknown", never a fallback.
  const candidateStack = stackText(readConfirmationCandidate(results)?.options, factors);
  const candidateMissing = candidateStack === UNKNOWN;

  const verdict = results.confirmation?.verdict;

  // Case 1: Best stack is the incumbent
  // Citation: src/fault_matrix/confirm.py:49-50; src/fault_matrix/search.py:521-524,527-530
  // Verdict SKIPPED and recommendation.config_id equals incumbent.config_id
  if (
    verdict === "SKIPPED" &&
    results.incumbent?.config_id &&
    results.recommendation?.config_id === results.incumbent.config_id
  ) {
    return {
      type: "BEST_IS_INCUMBENT",
      sentence: `Keep ${incumbent}. It is still the best stack for your needs`,
      incumbent,
    };
  }

  // Case 2: SHIP
  // Citation: src/fault_matrix/confirm.py:85-86,102-103; src/fault_matrix/search.py:579-586
  if (verdict === "SHIP") {
    return {
      type: "SHIP",
      sentence: `Ship ${stack}`,
      stack,
    };
  }

  // Case 3: REVIEW with an incumbent
  // Citation: src/fault_matrix/confirm.py:87-97,106-107; src/fault_matrix/search.py:581-586
  if (verdict === "REVIEW" && results.incumbent) {
    const tail = " looks better but is not proven yet";
    return {
      type: "REVIEW",
      sentence: `Keep ${incumbent}. ${candidateStack}${tail}`,
      stack: candidateStack,
      incumbent,
      candidateMissing,
      sentenceBeforeUnknown: candidateMissing ? `Keep ${incumbent}. ` : undefined,
      sentenceAfterUnknown: candidateMissing ? tail : undefined,
    };
  }

  // Case 4: BLOCK with an incumbent
  // Citation: src/fault_matrix/confirm.py:98-100,104-105; src/fault_matrix/search.py:581-586
  if (verdict === "BLOCK" && results.incumbent) {
    const dimensions = extractWorseDimensions(results.confirmation?.compare);
    const tail = ` is worse on: ${dimensions}`;
    return {
      type: "BLOCK_INCUMBENT",
      sentence: `Keep ${incumbent}. ${candidateStack}${tail}`,
      stack: candidateStack,
      incumbent,
      dimensions,
      candidateMissing,
      sentenceBeforeUnknown: candidateMissing ? `Keep ${incumbent}. ` : undefined,
      sentenceAfterUnknown: candidateMissing ? tail : undefined,
    };
  }

  // Case 5: No incumbent and confirmation blocked
  // Citation: src/fault_matrix/confirm.py:99-100,105; src/fault_matrix/search.py:581-586; src/fault_matrix/server/api.py:178-187
  // <stack> is the compared candidate, which the API exposes as
  // confirmation.candidate (server/api.py:383-387); absent -> "unknown".
  if (verdict === "BLOCK" && !results.incumbent) {
    return {
      type: "BLOCK_NO_INCUMBENT",
      sentence: `No confident winner: ${candidateStack} and ${runnerUp} could not be told apart on the held-out scenarios`,
      stack: candidateStack,
      runnerUp,
    };
  }

  // Case 6: UNDECIDED
  // Citation: src/fault_matrix/decide.py:312-364; src/fault_matrix/search.py:587-611
  if (results.outcome === "UNDECIDED") {
    const undecidedInfo = extractUndecidedNeedAndN(results);
    if (undecidedInfo) {
      const n =
        typeof undecidedInfo.n === "number"
          ? formatCount(undecidedInfo.n)
          : undecidedInfo.n;
      return {
        type: "UNDECIDED",
        sentence: `Not decided yet: ${undecidedInfo.need} needs about ${n} more runs`,
        need: undecidedInfo.need,
        n,
      };
    }
    const apiMsg = results.recommendation?.message ?? "";
    const sentence = apiMsg
      ? apiMsg.startsWith("Not decided yet")
        ? apiMsg
        : `Not decided yet: ${apiMsg}`
      : "Not decided yet";
    return {
      type: "UNDECIDED",
      sentence,
    };
  }

  // Case 7: NONE, PROVISIONAL, or any combination not listed above
  // Citation: src/fault_matrix/decide.py:306-310; src/fault_matrix/search.py:566-577,612-615
  return {
    type: "VERBATIM",
    sentence: results.recommendation?.message ?? "",
  };
}
