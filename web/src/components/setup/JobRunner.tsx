import React, { useCallback, useEffect, useId, useState } from "react";
import { Link } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import {
  isJobTerminal,
  useCancelJob,
  useConfirmJob,
  useCreateJob,
  useJobEvents,
  useJobStatus,
  type JobStage,
  type JobStatus,
  type JobStatusResponse,
} from "../../api/jobsQueries";
import { errorMessage } from "../ui/error-state";
import { formatCount, formatMoney } from "../../lib/format";
import { Button } from "../ui/button";
import { Field } from "./fields";
import { Input } from "../ui/input";
import { InlineNotice } from "../ui/inline-notice";
import { Panel } from "../ui/panel";
import { Select } from "../ui/select";
import { StatusBadge } from "../ui/badge";

const STAGE_LABEL: Record<JobStage, string> = {
  pre_smoke: "Pre-smoke",
  smoke: "Smoke",
  awaiting_confirmation: "Awaiting confirmation",
  race: "Race",
  confirm: "Confirmation",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
};

function badgeFor(status: JobStatus): {
  kind: "warning" | "info" | "met" | "failed" | "unknown";
  label: string;
} {
  switch (status) {
    case "awaiting_smoke_confirmation":
    case "awaiting_confirmation":
      return { kind: "warning", label: "Waiting for you" };
    case "smoke":
    case "searching":
    case "confirming":
      return { kind: "info", label: "Running" };
    case "completed":
      return { kind: "met", label: "Completed" };
    case "failed":
      return { kind: "failed", label: "Failed" };
    case "cancelled":
      return { kind: "unknown", label: "Cancelled" };
  }
}

function optionalNumber(value: string): number | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : null;
}

function agentModeLabel(mode: string): string {
  if (mode === "provider") return "Provider API";
  if (mode === "command") return "Command (argv)";
  if (mode === "promptfoo") return "Promptfoo";
  return mode;
}

function Metric({
  label,
  value,
}: {
  label: string;
  value: React.ReactNode;
}) {
  return (
    <div className="min-w-0">
      <dt className="truncate text-text-muted">{label}</dt>
      <dd className="font-semibold tabular-nums text-text-primary">{value}</dd>
    </div>
  );
}

function GateDetails({ job }: { job: JobStatusResponse }) {
  const preSmoke = job.pre_smoke;
  if (!preSmoke) return null;
  return (
    <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs sm:grid-cols-4">
      <Metric label="Smoke runs" value={formatCount(preSmoke.smoke_runs)} />
      <Metric
        label="Worst-case race runs"
        value={formatCount(preSmoke.worst_case_race_runs)}
      />
      <Metric
        label="Confirmation runs"
        value={formatCount(preSmoke.confirmation_runs)}
      />
      <Metric label="Budget" value={formatMoney(preSmoke.budget_usd)} />
      <Metric label="Agent mode" value={agentModeLabel(preSmoke.agent_mode)} />
    </dl>
  );
}

export interface JobRunnerProps {
  project: string;
  activeJobId: string | null;
  writeEnabled: boolean;
}

/** Create a job, pass both confirmation gates, and follow its progress. */
export function JobRunner({ project, activeJobId, writeEnabled }: JobRunnerProps) {
  const queryClient = useQueryClient();
  const [startedJobId, setStartedJobId] = useState<string | null>(null);
  const [searcher, setSearcher] = useState<"auto" | "racing" | "smac">("auto");
  const [budget, setBudget] = useState("");
  const titleId = useId();
  const searcherId = useId();
  const budgetId = useId();

  const jobId = startedJobId ?? activeJobId;
  const createJob = useCreateJob();
  const confirmJob = useConfirmJob();
  const cancelJob = useCancelJob();
  const jobQuery = useJobStatus(jobId);
  const job = jobQuery.data;
  const jobStatus = job?.status;

  const onChange = useCallback(() => {
    if (jobId) {
      void queryClient.invalidateQueries({ queryKey: ["job", jobId] });
    }
  }, [jobId, queryClient]);
  useJobEvents(jobId, onChange);

  useEffect(() => {
    if (!jobStatus || !isJobTerminal(jobStatus)) return;
    void queryClient.invalidateQueries({ queryKey: ["workspace"] });
    void queryClient.invalidateQueries({ queryKey: ["workspace-projects"] });
    if (jobStatus === "completed") {
      void queryClient.invalidateQueries({ queryKey: ["status"] });
      void queryClient.invalidateQueries({ queryKey: ["results"] });
    }
  }, [jobStatus, queryClient]);

  const error = createJob.error ?? confirmJob.error ?? cancelJob.error;
  const busy =
    Boolean(jobId) &&
    (jobQuery.isPending || Boolean(jobStatus && !isJobTerminal(jobStatus)));
  const budgetValue = optionalNumber(budget);

  const run = () => {
    createJob.mutate(
      { project, searcher, budget_usd: budgetValue },
      { onSuccess: (created) => setStartedJobId(created.job_id) }
    );
  };

  const confirm = () => {
    if (!job) return;
    confirmJob.mutate({
      jobId: job.job_id,
      confirm: true,
      budget_usd: budgetValue,
    });
  };

  const cancel = () => {
    if (!job) return;
    cancelJob.mutate({ jobId: job.job_id });
  };

  const badge = job ? badgeFor(job.status) : null;
  const showProgressCancel =
    Boolean(job) &&
    !isJobTerminal(job?.status) &&
    job?.status !== "awaiting_smoke_confirmation" &&
    job?.status !== "awaiting_confirmation";

  return (
    <section aria-labelledby={titleId} className="space-y-3">
      <div>
        <h2 id={titleId} className="text-xl font-semibold tracking-tight text-text-primary">
          Run Search
        </h2>
        <p className="mt-0.5 text-xs text-text-muted">
          Paid calls start only after you clear both confirmation gates. A free
          local agent skips the first gate.
        </p>
      </div>

      <div className="grid gap-3 sm:grid-cols-[12rem_12rem_auto] sm:items-end">
        <Field label="Searcher" htmlFor={searcherId}>
          <Select
            id={searcherId}
            label="Searcher"
            value={searcher}
            onValueChange={(value) =>
              setSearcher(value === "racing" || value === "smac" ? value : "auto")
            }
            options={[
              { value: "auto", label: "Auto" },
              { value: "racing", label: "Racing" },
              { value: "smac", label: "SMAC" },
            ]}
            className="w-full"
          />
        </Field>
        <Field label="Budget (USD, optional)" htmlFor={budgetId}>
          <Input
            id={budgetId}
            type="number"
            min="0"
            step="any"
            value={budget}
            onChange={(event) => setBudget(event.target.value)}
            placeholder="25"
          />
        </Field>
        <Button
          variant="primary"
          onClick={run}
          loading={createJob.isPending}
          disabled={!writeEnabled || busy}
        >
          Run search
        </Button>
      </div>
      {busy && (
        <p className="text-xs text-text-muted">
          A search job is already active. Confirm it or cancel it before starting
          another.
        </p>
      )}
      {Boolean(error) && (
        <InlineNotice kind="error" title="The search action failed">
          {errorMessage(error)}
        </InlineNotice>
      )}

      {jobId && jobQuery.isPending && (
        <p role="status" className="text-xs text-text-muted">
          Loading job…
        </p>
      )}
      {jobQuery.error && (
        <InlineNotice kind="error" title="Could not load the job">
          {errorMessage(jobQuery.error)}
        </InlineNotice>
      )}

      {job && (
        <div className="space-y-3">
          {job.status === "awaiting_smoke_confirmation" && (
            <Panel
              title="Confirm smoke runs before any paid call"
              role="status"
              aria-live="polite"
            >
              <p className="text-xs text-text-secondary">
                This setup can make paid API calls. No smoke run starts until you
                confirm.
              </p>
              <GateDetails job={job} />
              <div className="mt-3 flex flex-wrap gap-2">
                <Button
                  variant="primary"
                  onClick={confirm}
                  loading={confirmJob.isPending}
                  disabled={!writeEnabled}
                >
                  Confirm smoke runs
                </Button>
                <Button
                  variant="outline"
                  onClick={cancel}
                  loading={cancelJob.isPending}
                  disabled={!writeEnabled}
                >
                  Cancel job
                </Button>
              </div>
            </Panel>
          )}

          {job.status === "awaiting_confirmation" && job.smoke && (
            <Panel
              title="Confirm before spend"
              role="status"
              aria-live="polite"
            >
              <p className="text-xs text-text-secondary">
                Smoke finished. The measured cost and the worst case are below.
                No race runs start until you confirm.
              </p>
              <p className="mt-2 text-xs font-semibold tabular-nums text-text-primary">
                {`${formatCount(job.smoke.ok)} ok, ${formatCount(
                  job.smoke.incompatible
                )} incompatible, ${formatCount(job.smoke.not_run)} not run`}
              </p>
              <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs sm:grid-cols-4">
                <Metric
                  label="Measured smoke cost"
                  value={formatMoney(job.smoke.cost_usd)}
                />
                <Metric
                  label="Mean cost per run"
                  value={formatMoney(job.smoke.mean_cost_per_run_usd)}
                />
                <Metric
                  label="Projected worst-case cost"
                  value={formatMoney(job.smoke.projected_worst_case_cost_usd)}
                />
                <Metric
                  label="Worst-case race runs"
                  value={formatCount(job.smoke.worst_case_race_runs)}
                />
                <Metric
                  label="Confirmation runs"
                  value={formatCount(job.smoke.confirmation_runs)}
                />
                <Metric
                  label="Budget"
                  value={formatMoney(job.pre_smoke?.budget_usd)}
                />
              </dl>
              <div className="mt-3 flex flex-wrap gap-2">
                <Button
                  variant="primary"
                  onClick={confirm}
                  loading={confirmJob.isPending}
                  disabled={!writeEnabled}
                >
                  Confirm and start search
                </Button>
                <Button
                  variant="outline"
                  onClick={cancel}
                  loading={cancelJob.isPending}
                  disabled={!writeEnabled}
                >
                  Cancel job
                </Button>
              </div>
            </Panel>
          )}

          <div className="rounded-lg border border-border-hairline bg-surface p-4 shadow-xs">
            <div role="status" aria-live="polite" aria-label="Search progress">
              <div className="flex flex-wrap items-center gap-2">
                {badge && <StatusBadge kind={badge.kind} label={badge.label} />}
                <span className="text-xs font-semibold text-text-primary">
                  {STAGE_LABEL[job.stage]}
                </span>
                {(job.status === "searching" || job.status === "confirming") && (
                  <span className="text-xs tabular-nums text-text-muted">
                    Round {job.round} of {job.total_rounds}
                  </span>
                )}
              </div>
              <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs sm:grid-cols-5">
                <Metric label="Stage" value={STAGE_LABEL[job.stage]} />
                <Metric
                  label="Alive configs"
                  value={`${formatCount(job.configs_alive)} of ${formatCount(
                    job.configs_total
                  )}`}
                />
                <Metric
                  label="Runs completed"
                  value={`${formatCount(job.runs_completed)} of ${formatCount(
                    job.runs_total_estimate
                  )}`}
                />
                <Metric label="Cached runs" value={formatCount(job.runs_cached)} />
                <Metric label="Spend" value={formatMoney(job.spent_usd)} />
              </dl>
            </div>
            {showProgressCancel && (
              <div className="mt-3">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={cancel}
                  loading={cancelJob.isPending}
                  disabled={!writeEnabled}
                >
                  Cancel job
                </Button>
              </div>
            )}
          </div>

          {job.status === "completed" && (
            <InlineNotice kind="success" title="Search complete">
              Outcome: {job.outcome ?? "unknown"}.{" "}
              <Link
                to="/"
                className="font-semibold underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
              >
                View the answer
              </Link>
            </InlineNotice>
          )}
          {job.status === "failed" && (
            <InlineNotice kind="error" title="Search failed">
              {job.error ?? "The job stopped without an error message."}
            </InlineNotice>
          )}
          {job.status === "cancelled" && (
            <InlineNotice kind="info">Search cancelled.</InlineNotice>
          )}
        </div>
      )}
    </section>
  );
}
