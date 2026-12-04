import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { requestJson } from "./client";

// Typed locally against frozen PLAN.md I5/I7/I8 contracts so Wave 2a builds
// and tests independently before OpenAPI schema regeneration.

export interface WorkspaceResponse {
  workspace_name: string;
  active_run_id: string | null;
  active_project: string | null;
  has_results: boolean;
  write_enabled: boolean;
  active_job_id: string | null;
}

export interface DemoCreateRequest {
  project: string;
  force?: boolean;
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

export interface JobProgressEvent {
  seq: number;
  ts_utc: string;
  kind:
    | "job_started"
    | "stage_changed"
    | "run_done"
    | "round_done"
    | "awaiting_confirmation"
    | "confirmed"
    | "job_completed"
    | "job_failed"
    | "job_cancelled";
  status: JobStatus;
  stage: JobStage;
  round: number;
  total_rounds: number;
  configs_alive: number;
  runs_completed: number;
  runs_total_estimate: number;
  runs_cached: number;
  spent_usd: number | null;
  message: string;
  detail?: Record<string, unknown> | null;
}

export interface JobStatusResponse {
  job_id: string;
  project: string;
  status: JobStatus;
  stage: JobStage;
  searcher: string | null;
  started_utc: string;
  finished_utc: string | null;
  round: number;
  total_rounds: number;
  configs_total: number;
  configs_alive: number;
  runs_completed: number;
  runs_total_estimate: number;
  runs_cached: number;
  spent_usd: number | null;
  pre_smoke: PreSmokeEstimate | null;
  smoke: SmokeEstimate | null;
  result_run_id: string | null;
  outcome: string | null;
  error: string | null;
  events: JobProgressEvent[];
}

export interface JobCreateRequest {
  project: string;
  searcher?: "auto" | "racing" | "smac" | null;
  budget_usd?: number | null;
}

export interface JobConfirmRequest {
  confirm: boolean;
  budget_usd?: number | null;
}

export function fetchWorkspaceStatus(signal?: AbortSignal): Promise<WorkspaceResponse> {
  return requestJson<WorkspaceResponse>("/api/workspace", { signal });
}

export function createWorkspaceDemo(
  req: DemoCreateRequest,
  signal?: AbortSignal
): Promise<ConfigSaveResponse> {
  return requestJson<ConfigSaveResponse>("/api/workspace/demo", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ project: req.project, force: req.force ?? false }),
    signal,
  });
}

export function startSearchJob(
  req: JobCreateRequest,
  signal?: AbortSignal
): Promise<JobStatusResponse> {
  return requestJson<JobStatusResponse>("/api/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(req),
    signal,
  });
}

export function fetchJobStatus(
  jobId: string,
  signal?: AbortSignal
): Promise<JobStatusResponse> {
  return requestJson<JobStatusResponse>(`/api/jobs/${encodeURIComponent(jobId)}`, {
    signal,
  });
}

export function confirmSearchJob(
  jobId: string,
  req: JobConfirmRequest,
  signal?: AbortSignal
): Promise<JobStatusResponse> {
  return requestJson<JobStatusResponse>(
    `/api/jobs/${encodeURIComponent(jobId)}/confirm`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(req),
      signal,
    }
  );
}

export function useWorkspaceStatus() {
  return useQuery<WorkspaceResponse>({
    queryKey: ["workspace-status"],
    queryFn: ({ signal }) => fetchWorkspaceStatus(signal),
    retry: false,
    staleTime: 10_000,
  });
}

const ACTIVE_JOB_STATUSES: ReadonlySet<JobStatus> = new Set([
  "smoke",
  "searching",
  "confirming",
]);

const RESULT_QUERY_KEYS = [
  ["workspace-status"],
  ["results"],
  ["status"],
  ["stored-leaderboard"],
] as const;

function invalidateWorkspaceResults(queryClient: QueryClient) {
  for (const queryKey of RESULT_QUERY_KEYS) {
    void queryClient.invalidateQueries({ queryKey: [...queryKey] });
  }
}

export function useJobStatus(jobId: string | null) {
  const queryClient = useQueryClient();
  return useQuery<JobStatusResponse>({
    queryKey: ["workspace-job", jobId],
    queryFn: async ({ signal }) => {
      if (!jobId) {
        throw new Error("jobId is required");
      }
      const prev = queryClient.getQueryData<JobStatusResponse>(["workspace-job", jobId]);
      const job = await fetchJobStatus(jobId, signal);
      if (job.status === "completed" && prev?.status !== "completed") {
        invalidateWorkspaceResults(queryClient);
      }
      return job;
    },
    enabled: Boolean(jobId),
    retry: false,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status && ACTIVE_JOB_STATUSES.has(status) ? 1500 : false;
    },
  });
}

export function useRunOfflineDemo() {
  const queryClient = useQueryClient();
  return useMutation<JobStatusResponse, unknown, { project?: string; force?: boolean }>({
    mutationFn: async ({ project = "fault-matrix-demo", force = false } = {}) => {
      await createWorkspaceDemo({ project, force });
      return startSearchJob({ project });
    },
    onSuccess: (job) => {
      queryClient.setQueryData(["workspace-job", job.job_id], job);
      if (job.status === "completed") {
        invalidateWorkspaceResults(queryClient);
      } else {
        void queryClient.invalidateQueries({ queryKey: ["workspace-status"] });
      }
    },
  });
}

export function useConfirmJob() {
  const queryClient = useQueryClient();
  return useMutation<
    JobStatusResponse,
    unknown,
    { jobId: string; confirm?: boolean; budget_usd?: number | null }
  >({
    onMutate: async ({ jobId }) => {
      await queryClient.cancelQueries({ queryKey: ["workspace-job", jobId] });
    },
    mutationFn: ({ jobId, confirm = true, budget_usd }) =>
      confirmSearchJob(jobId, { confirm, budget_usd }),
    onSuccess: (job, { jobId }) => {
      const prev = queryClient.getQueryData<JobStatusResponse>(["workspace-job", jobId]);
      queryClient.setQueryData(["workspace-job", jobId], job);
      if (job.status === "completed" && prev?.status !== "completed") {
        invalidateWorkspaceResults(queryClient);
      } else {
        void queryClient.invalidateQueries({ queryKey: ["workspace-status"] });
      }
    },
  });
}
