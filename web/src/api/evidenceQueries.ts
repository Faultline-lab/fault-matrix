import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { unwrap } from "./client";
import { markSessionEnded } from "./session";

export const MAX_EVIDENCE_CONFIGS = 6;
export const DEFAULT_SCENARIOS_LIMIT = 20;

export interface EvidenceSetup {
  config_id: string;
  options: Record<string, string>;
  rank: number | null;
}

export type EvidenceConfig = EvidenceSetup;

export type EvidencePhase = "race" | "held_out";

export interface EvidenceCell {
  seed: number;
  phase: EvidencePhase;
  answer: string | null;
  success: boolean;
  violation: boolean;
  checks_fired: string[];
  cost_usd: number | null;
  latency_s: number | null;
  error: string | null;
  steps: number;
  trace_available: boolean;
}

export interface EvidenceRow {
  scenario: string;
  task: string | null;
  expected: string | null;
  weight: number | null;
  cells: Record<string, EvidenceCell[]>;
}

export interface EvidenceResponse {
  total_scenarios: number;
  configs: EvidenceSetup[];
  rows: EvidenceRow[];
}

export interface EvidenceTraceStep {
  name: string;
  kind: string;
  input: string;
  output: string;
  error: string | null;
}

export interface EvidenceTraceResponse {
  steps: EvidenceTraceStep[];
  answer: string;
  truncated: boolean;
}

async function fetchEvidenceJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const response = await globalThis.fetch(
    new Request(url, { credentials: "same-origin", signal })
  );
  if (response.status === 401) {
    markSessionEnded();
  }
  if (!response.ok) {
    let errorBody: unknown;
    try {
      errorBody = await response.json();
    } catch {
      errorBody = undefined;
    }
    return unwrap<T>({ error: errorBody, response });
  }
  const data = (await response.json()) as T;
  return unwrap<T>({ data, response });
}

export interface UseEvidenceOptions {
  scenariosOffset?: number;
  scenariosLimit?: number;
  configs?: string[];
}

export function buildEvidenceUrl({
  scenariosOffset = 0,
  scenariosLimit = DEFAULT_SCENARIOS_LIMIT,
  configs,
}: UseEvidenceOptions): string {
  const params = new URLSearchParams();
  params.set("scenarios_offset", String(Math.max(0, scenariosOffset)));
  params.set("scenarios_limit", String(Math.max(1, scenariosLimit)));
  if (configs && configs.length > 0) {
    params.set("configs", configs.slice(0, MAX_EVIDENCE_CONFIGS).join(","));
  }
  return `/api/evidence?${params.toString()}`;
}

export function useEvidence({
  scenariosOffset = 0,
  scenariosLimit = DEFAULT_SCENARIOS_LIMIT,
  configs,
}: UseEvidenceOptions) {
  const cappedConfigs = configs?.slice(0, MAX_EVIDENCE_CONFIGS) ?? [];
  const configsKey = cappedConfigs.join(",");

  return useQuery<EvidenceResponse>({
    queryKey: ["evidence", scenariosOffset, scenariosLimit, configsKey],
    queryFn: ({ signal }) =>
      fetchEvidenceJson<EvidenceResponse>(
        buildEvidenceUrl({
          scenariosOffset,
          scenariosLimit,
          configs: cappedConfigs,
        }),
        signal
      ),
    placeholderData: keepPreviousData,
  });
}

export interface UseEvidenceTraceOptions {
  config: string | null | undefined;
  scenario: string | null | undefined;
  seed: number | null | undefined;
  phase?: string | null;
  enabled?: boolean;
}

export function buildEvidenceTraceUrl({
  config,
  scenario,
  seed,
  phase,
}: Omit<UseEvidenceTraceOptions, "enabled">): string {
  const params = new URLSearchParams();
  params.set("config", config ?? "");
  params.set("scenario", scenario ?? "");
  params.set("seed", seed !== null && seed !== undefined ? String(seed) : "");
  params.set("phase", phase ?? "");
  return `/api/evidence/trace?${params.toString()}`;
}

export function useEvidenceTrace({
  config,
  scenario,
  seed,
  phase,
  enabled = true,
}: UseEvidenceTraceOptions) {
  const hasPhase = typeof phase === "string" && phase.trim().length > 0;
  const canFetch =
    enabled &&
    Boolean(config) &&
    Boolean(scenario) &&
    typeof seed === "number" &&
    Number.isFinite(seed) &&
    hasPhase;

  return useQuery<EvidenceTraceResponse>({
    queryKey: ["evidence-trace", config ?? null, scenario ?? null, seed ?? null, phase ?? null],
    queryFn: ({ signal }) =>
      fetchEvidenceJson<EvidenceTraceResponse>(
        buildEvidenceTraceUrl({ config, scenario, seed, phase }),
        signal
      ),
    enabled: canFetch,
  });
}
