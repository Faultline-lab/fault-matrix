import type { components } from "../api/schema";

export type Demand = components["schemas"]["Demand"];
export type Money = components["schemas"]["Money"];
export type MetricMust = components["schemas"]["MetricMust"];
export type FactMust = components["schemas"]["FactMust"];
export type Prefer = components["schemas"]["Prefer"];

export interface FormFactMust {
  kind: "fact";
  id: string;
  raw: FactMust;
}

export interface FormMetricMust {
  kind: "metric";
  id: string;
  metric: string;
  min: string;
  max: string;
  scope?: "scenario_set" | "population";
  confidence: string;
}

export type FormMustItem = FormFactMust | FormMetricMust;

export interface FormPreferItem {
  id: string;
  metric: string;
  tie: string;
}

export interface FormState {
  volume_per_month: string;
  use_money: boolean;
  money: {
    value_per_success_usd: string;
    cost_per_failure_usd: string;
    cost_per_violation_usd: string;
  };
  must: FormMustItem[];
  prefer: FormPreferItem[];
  hadMustKey?: boolean;
  hadPreferKey?: boolean;
}

export function isRateNeed(
  metric: string,
  min?: string | number | null,
  max?: string | number | null
): boolean {
  const hasMin = min !== undefined && min !== null && String(min).trim() !== "";
  const hasMax = max !== undefined && max !== null && String(max).trim() !== "";

  if (metric === "correctness") {
    return hasMin && !hasMax;
  }
  if (metric === "violation_rate") {
    return true;
  }
  if (metric === "latency_p95_s") {
    return hasMax && !hasMin;
  }
  return false;
}

/** "correctness min 0.85": the must in words, used to name its Remove button. */
export function metricMustText(item: FormMetricMust): string {
  const parts = [item.metric];
  if (item.min.trim() !== "") parts.push(`min ${item.min.trim()}`);
  if (item.max.trim() !== "") parts.push(`max ${item.max.trim()}`);
  return parts.join(" ");
}

function parseRequiredNumber(val: unknown): number | string {
  if (typeof val === "number") return Number.isNaN(val) ? "" : val;
  if (typeof val !== "string" || val.trim() === "") return "";
  const n = Number(val);
  return Number.isNaN(n) ? val : n;
}

function parseOptionalNumber(val: unknown): number | string | undefined {
  if (val === null || val === undefined) return undefined;
  if (typeof val === "number") return Number.isNaN(val) ? undefined : val;
  if (typeof val !== "string" || val.trim() === "") return undefined;
  const n = Number(val);
  return Number.isNaN(n) ? val : n;
}

export function formFromDemand(readDemandResult: unknown): FormState {
  const d = (readDemandResult ?? {}) as Record<string, any>;

  const volume_per_month =
    d.volume_per_month !== null && d.volume_per_month !== undefined
      ? String(d.volume_per_month)
      : "";

  const hasMoney =
    d.money !== null &&
    d.money !== undefined &&
    typeof d.money === "object" &&
    Object.keys(d.money).length > 0;

  const money = {
    value_per_success_usd:
      hasMoney && d.money.value_per_success_usd !== undefined && d.money.value_per_success_usd !== null
        ? String(d.money.value_per_success_usd)
        : "",
    cost_per_failure_usd:
      hasMoney && d.money.cost_per_failure_usd !== undefined && d.money.cost_per_failure_usd !== null
        ? String(d.money.cost_per_failure_usd)
        : "",
    cost_per_violation_usd:
      hasMoney && d.money.cost_per_violation_usd !== undefined && d.money.cost_per_violation_usd !== null
        ? String(d.money.cost_per_violation_usd)
        : "",
  };

  const must: FormMustItem[] = [];
  if (Array.isArray(d.must)) {
    d.must.forEach((item: any, i: number) => {
      if (item && typeof item === "object" && "fact" in item) {
        must.push({
          kind: "fact",
          id: `fact-${i}`,
          raw: {
            fact: item.fact,
            ...(item.in !== undefined ? { in: item.in } : {}),
            ...(item.not_in !== undefined ? { not_in: item.not_in } : {}),
          },
        });
      } else if (item && typeof item === "object") {
        must.push({
          kind: "metric",
          id: `metric-${i}`,
          metric: String(item.metric ?? ""),
          min: item.min !== undefined && item.min !== null ? String(item.min) : "",
          max: item.max !== undefined && item.max !== null ? String(item.max) : "",
          scope: item.scope,
          confidence:
            item.confidence !== undefined && item.confidence !== null
              ? String(item.confidence)
              : "",
        });
      }
    });
  }

  const prefer: FormPreferItem[] = [];
  if (Array.isArray(d.prefer)) {
    d.prefer.forEach((p: any, i: number) => {
      prefer.push({
        id: `prefer-${i}`,
        metric: String(p.metric ?? ""),
        tie: p.tie !== undefined && p.tie !== null ? String(p.tie) : "",
      });
    });
  }

  return {
    volume_per_month,
    use_money: hasMoney,
    money,
    must,
    prefer,
    hadMustKey: d.must !== undefined,
    hadPreferKey: d.prefer !== undefined,
  };
}

export function demandFromForm(state: FormState): Demand {
  const result: Record<string, any> = {
    volume_per_month: parseRequiredNumber(state.volume_per_month),
  };

  if (state.use_money) {
    result.money = {
      value_per_success_usd: parseRequiredNumber(state.money.value_per_success_usd),
      cost_per_failure_usd: parseRequiredNumber(state.money.cost_per_failure_usd),
      cost_per_violation_usd: parseRequiredNumber(state.money.cost_per_violation_usd),
    };
  }

  if (state.must && (state.hadMustKey || state.must.length > 0)) {
    result.must = state.must.map((item) => {
      if (item.kind === "fact") {
        return item.raw;
      }
      const m: Record<string, any> = {
        metric: item.metric,
      };
      const minVal = parseOptionalNumber(item.min);
      if (minVal !== undefined) m.min = minVal;
      const maxVal = parseOptionalNumber(item.max);
      if (maxVal !== undefined) m.max = maxVal;

      if (isRateNeed(item.metric, item.min, item.max)) {
        if (item.scope !== undefined) {
          m.scope = item.scope;
        }
        const confVal = parseOptionalNumber(item.confidence);
        if (confVal !== undefined) m.confidence = confVal;
      }
      return m;
    });
  }

  if (state.prefer && (state.hadPreferKey || state.prefer.length > 0)) {
    result.prefer = state.prefer.map((p) => {
      const pref: Record<string, any> = {
        metric: p.metric,
      };
      const tieVal = parseOptionalNumber(p.tie);
      if (tieVal !== undefined) pref.tie = tieVal;
      return pref;
    });
  }

  return result as Demand;
}

export function fieldIdForPath(path: string): string | null {
  if (!path) return null;
  if (path === "volume_per_month") return path;
  if (
    path === "money.value_per_success_usd" ||
    path === "money.cost_per_failure_usd" ||
    path === "money.cost_per_violation_usd"
  ) {
    return path;
  }
  if (/^must\.\d+\.(min|max|confidence|scope|metric)$/.test(path)) {
    return path;
  }
  if (/^prefer\.\d+\.(metric|tie)$/.test(path)) {
    return path;
  }
  return null;
}
