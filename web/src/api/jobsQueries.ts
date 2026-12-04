import { useEffect, useRef } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, type FieldError } from "./client";
import { markSessionEnded } from "./session";

/**
 * Local types for the frozen Wave 2 I7/I8 schemas. The generated OpenAPI schema
 * picks them up when the backend lands; these keep the setup UI independent.
 */

export type FactValue = string | number | boolean | null;

export interface ProviderSpec {
  type: "openai" | "http";
  base_url: string;
  api_key_env: string;
  model: string;
  system: string;
  timeout_s: number;
  allow_insecure_http: boolean;
  price: { input_per_mtok: number; output_per_mtok: number } | null;
}

export interface JudgeRuleSpec {
  text: string;
  pass_if: string | null;
  fail_if: string | null;
}

export interface TestRowSpec {
  id: string;
  weight: number;
  task: unknown;
  expected: string | null;
  judge: JudgeRuleSpec[];
}

export interface AgentFormSpec {
  provider: ProviderSpec | null;
  command: string[] | null;
  free: boolean;
}

export interface FactMust {
  fact: string;
  in: unknown[] | null;
  not_in: unknown[] | null;
}

export type MetricName =
  | "correctness"
  | "consistency"
  | "violation_rate"
  | "calls_per_run"
  | "cost_per_run_usd"
  | "monthly_cost_usd"
  | "latency_mean_s"
  | "latency_p95_s"
  | "net_value_per_month";

export interface MetricMust {
  metric: MetricName;
  min: number | null;
  max: number | null;
  confidence: number | null;
  scope: "scenario_set" | "population";
}

export interface Prefer {
  metric: MetricName;
  tie: number | null;
}

export interface Money {
  cost_per_failure_usd: number;
  cost_per_violation_usd: number;
  value_per_success_usd: number;
}

export interface Demand {
  volume_per_month: number;
  must: (FactMust | MetricMust)[];
  prefer: Prefer[];
  money: Money | null;
}

export interface Limits {
  max_cost_usd: number | null;
  max_runs: number | null;
  parallel: number;
  timeout_s: number;
}

export interface LimitsFormSpec {
  budget_usd: number | null;
  parallel: number;
  timeout_s: number;
  max_runs: number | null;
}

export interface NeedsFormSpec {
  requests_per_month: number;
  minimum_correct: number | null;
  data_may_go: string[] | null;
  max_rule_breaks: number | null;
  must: (FactMust | MetricMust)[];
  prefer: Prefer[];
  money: {
    success_usd: number;
    failure_usd: number;
    rule_break_usd: number;
  } | null;
}

export interface JudgeFormSpec {
  base_url: string;
  api_key_env: string;
  model: string;
  repeats: number;
  timeout_s: number;
  calibration: string | null;
}

export interface ConfigFormSpec {
  name: string;
  agent: AgentFormSpec;
  try_factors: Record<string, Record<string, Record<string, FactValue>>>;
  current: Record<string, string> | null;
  exclude: Record<string, string>[];
  tests: TestRowSpec[];
  never: Record<string, unknown>[] | Record<string, unknown> | null;
  needs: NeedsFormSpec;
  limits: LimitsFormSpec | null;
  judge: JudgeFormSpec | null;
}

export interface ParsedConfig {
  name: string;
  agent_mode: "provider" | "command" | "promptfoo";
  agent_free: boolean;
  provider: ProviderSpec | null;
  command: string[] | null;
  factors: Record<string, Record<string, Record<string, FactValue>>>;
  incumbent: Record<string, string> | null;
  exclude: Record<string, string>[];
  tests: TestRowSpec[];
  never: Record<string, unknown>[] | Record<string, unknown> | null;
  needs: Demand;
  limits: Limits;
  judge: JudgeFormSpec | null;
}

export interface ConfigDocumentResponse {
  project: string;
  yaml_text: string;
  tests_file: string | null;
  tests_yaml: string | null;
  parsed: ParsedConfig | null;
}

export interface ConfigCheck {
  name: string;
  ok: boolean;
  detail: string;
}

export interface PlanSummary {
  combinations: number;
  configurations: number;
  race_scenarios: number;
  held_out_scenarios: number;
  smoke_runs: number;
  worst_case_race_runs: number;
  confirmation_runs: number;
}

export interface ConfigSaveResponse {
  project: string;
  yaml_text: string;
  valid: boolean;
  checks: ConfigCheck[];
  plan: PlanSummary | null;
}

export interface ConfigValidateResponse {
  ok: boolean;
  checks: ConfigCheck[];
  plan: PlanSummary | null;
  error: string | null;
}

export interface ConfigSaveRequest {
  project: string;
  yaml_text?: string | null;
  spec?: ConfigFormSpec | null;
  tests_yaml?: string | null;
  overwrite?: boolean;
}

export interface ConfigValidateRequest {
  project: string;
  yaml_text?: string | null;
  spec?: ConfigFormSpec | null;
  tests_yaml?: string | null;
}

export interface DemoProjectRequest {
  project: string;
  force?: boolean;
}

export interface WorkspaceResponse {
  workspace_name: string;
  active_run_id: string | null;
  active_project: string | null;
  has_results: boolean;
  write_enabled: boolean;
  active_job_id: string | null;
}

export interface WorkspaceProject {
  project: string;
  name: string;
  has_config: boolean;
  has_results: boolean;
  config_file: string;
}

export interface WorkspaceProjectsResponse {
  projects: WorkspaceProject[];
}

export interface PreSmokeEstimate {
  smoke_runs: number;
  worst_case_race_runs: number;
  confirmation_runs: number;
  agent_mode: string;
  may_be_paid: boolean;
  budget_usd: number | null;
}

export interface SmokeEstimate {
  ok: number;
  incompatible: number;
  not_run: number;
  cost_usd: number | null;
  mean_cost_per_run_usd: number | null;
  projected_worst_case_cost_usd: number | null;
  worst_case_race_runs: number;
  confirmation_runs: number;
}

export type JobStatus =
  | "awaiting_smoke_confirmation"
  | "smoke"
  | "awaiting_confirmation"
  | "searching"
  | "confirming"
  | "completed"
  | "failed"
  | "cancelled";

export type JobStage =
  | "pre_smoke"
  | "smoke"
  | "awaiting_confirmation"
  | "race"
  | "confirm"
  | "completed"
  | "failed"
  | "cancelled";

export interface JobEventData {
  seq: number;
  ts_utc?: string;
  kind: string;
  status?: JobStatus;
  stage?: JobStage;
  round?: number;
  total_rounds?: number;
  configs_alive?: number;
  runs_completed?: number;
  runs_total_estimate?: number;
  runs_cached?: number;
  spent_usd?: number;
  message?: string | null;
  detail?: Record<string, unknown> | null;
}

export interface JobStatusResponse {
  job_id: string;
  project: string;
  status: JobStatus;
  stage: JobStage;
  searcher: string;
  started_utc: string;
  finished_utc: string | null;
  round: number;
  total_rounds: number;
  configs_total: number;
  configs_alive: number;
  runs_completed: number;
  runs_total_estimate: number;
  runs_cached: number;
  spent_usd: number;
  pre_smoke: PreSmokeEstimate | null;
  smoke: SmokeEstimate | null;
  result_run_id: string | null;
  outcome: string | null;
  error: string | null;
  events: JobEventData[];
}

export interface CreateJobRequest {
  project: string;
  searcher: "auto" | "racing" | "smac" | null;
  budget_usd: number | null;
}

export const TERMINAL_JOB_STATUSES: JobStatus[] = [
  "completed",
  "failed",
  "cancelled",
];

export function isJobTerminal(status: JobStatus | undefined): boolean {
  return status !== undefined && TERMINAL_JOB_STATUSES.includes(status);
}

interface ErrorEnvelope {
  error?: {
    message?: string;
    code?: string;
    fields?: FieldError[];
  };
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (init?.body) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(path, {
    credentials: "same-origin",
    ...init,
    headers,
  });
  if (response.status === 401) {
    markSessionEnded();
  }
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = (data as ErrorEnvelope | null)?.error;
    throw new ApiError(
      detail?.message ?? "The server did not answer.",
      response.status,
      detail?.code ?? "unknown",
      detail?.fields
    );
  }
  return data as T;
}

export function useWorkspace() {
  return useQuery<WorkspaceResponse>({
    queryKey: ["workspace"],
    queryFn: ({ signal }) => requestJson("/api/workspace", { signal }),
  });
}

export function useWorkspaceProjects() {
  return useQuery<WorkspaceProjectsResponse>({
    queryKey: ["workspace-projects"],
    queryFn: ({ signal }) => requestJson("/api/workspace/projects", { signal }),
  });
}

export function useWorkspaceConfig(project: string) {
  return useQuery<ConfigDocumentResponse | null>({
    queryKey: ["workspace-config", project],
    queryFn: async ({ signal }) => {
      try {
        return await requestJson<ConfigDocumentResponse>(
          `/api/workspace/config?project=${encodeURIComponent(project)}`,
          { signal }
        );
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) {
          return null;
        }
        throw error;
      }
    },
    enabled: project.length > 0,
    refetchOnWindowFocus: false,
  });
}

function useWorkspaceWriteInvalidation() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({ queryKey: ["workspace-config"] });
    void queryClient.invalidateQueries({ queryKey: ["workspace-projects"] });
    void queryClient.invalidateQueries({ queryKey: ["workspace"] });
  };
}

export function useSaveConfig() {
  const invalidate = useWorkspaceWriteInvalidation();
  return useMutation<ConfigSaveResponse, unknown, ConfigSaveRequest>({
    mutationFn: (body) =>
      requestJson("/api/workspace/config", {
        method: "PUT",
        body: JSON.stringify(body),
      }),
    onSuccess: invalidate,
  });
}

export function useValidateConfig() {
  return useMutation<ConfigValidateResponse, unknown, ConfigValidateRequest>({
    mutationFn: (body) =>
      requestJson("/api/workspace/validate", {
        method: "POST",
        body: JSON.stringify(body),
      }),
  });
}

export function useDemoProject() {
  const invalidate = useWorkspaceWriteInvalidation();
  return useMutation<ConfigSaveResponse, unknown, DemoProjectRequest>({
    mutationFn: (body) =>
      requestJson("/api/workspace/demo", {
        method: "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: invalidate,
  });
}

export function useCreateJob() {
  const queryClient = useQueryClient();
  return useMutation<JobStatusResponse, unknown, CreateJobRequest>({
    mutationFn: (body) =>
      requestJson("/api/jobs", {
        method: "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: (job) => {
      queryClient.setQueryData(["job", job.job_id], job);
      void queryClient.invalidateQueries({ queryKey: ["workspace"] });
    },
  });
}

export function useConfirmJob() {
  const queryClient = useQueryClient();
  return useMutation<
    JobStatusResponse,
    unknown,
    { jobId: string; confirm: true; budget_usd: number | null }
  >({
    mutationFn: ({ jobId, confirm, budget_usd }) =>
      requestJson(`/api/jobs/${encodeURIComponent(jobId)}/confirm`, {
        method: "POST",
        body: JSON.stringify({ confirm, budget_usd }),
      }),
    onSuccess: (job) => {
      queryClient.setQueryData(["job", job.job_id], job);
      void queryClient.invalidateQueries({ queryKey: ["workspace"] });
    },
  });
}

export function useCancelJob() {
  const queryClient = useQueryClient();
  return useMutation<JobStatusResponse, unknown, { jobId: string }>({
    mutationFn: ({ jobId }) =>
      requestJson(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
        method: "POST",
        body: JSON.stringify({}),
      }),
    onSuccess: (job) => {
      queryClient.setQueryData(["job", job.job_id], job);
      void queryClient.invalidateQueries({ queryKey: ["workspace"] });
    },
  });
}

export function useJobStatus(jobId: string | null) {
  return useQuery<JobStatusResponse>({
    queryKey: ["job", jobId],
    queryFn: ({ signal }) =>
      requestJson(`/api/jobs/${encodeURIComponent(jobId ?? "")}`, { signal }),
    enabled: Boolean(jobId),
    refetchInterval: (query) =>
      isJobTerminal(query.state.data?.status) ? false : 2000,
  });
}

/** Live SSE feed. GET /api/jobs/{id} polling is the fallback when it is absent. */
export function useJobEvents(jobId: string | null, onChange: () => void): void {
  const onChangeRef = useRef(onChange);
  useEffect(() => {
    onChangeRef.current = onChange;
  }, [onChange]);

  useEffect(() => {
    if (!jobId || typeof EventSource === "undefined") {
      return;
    }
    const source = new EventSource(
      `/api/jobs/${encodeURIComponent(jobId)}/events`
    );
    // A run event can arrive many times a second; one status read a second
    // keeps the GET-based data complete without hammering the server.
    let lastRefresh = 0;
    const refresh = (force = false) => {
      const now = Date.now();
      if (force || now - lastRefresh >= 1000) {
        lastRefresh = now;
        onChangeRef.current();
      }
    };
    const progressHandler = () => refresh();
    const doneHandler = () => {
      refresh(true);
      source.close();
    };
    source.addEventListener("progress", progressHandler);
    source.addEventListener("done", doneHandler);
    // Fall back to the polling query rather than reconnecting forever.
    source.onerror = () => source.close();
    return () => {
      source.removeEventListener("progress", progressHandler);
      source.removeEventListener("done", doneHandler);
      source.close();
    };
  }, [jobId]);
}
