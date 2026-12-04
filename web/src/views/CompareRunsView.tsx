import React, { useMemo, useState } from "react";
import { useSearchParams } from "react-router";
import { GitCompareArrows } from "lucide-react";
import { useTitle } from "../lib/useTitle";
import { formatUtc } from "../lib/time";
import {
  formatCount,
  formatMoney,
  formatNumber,
  formatRate,
  formatSeconds,
} from "../lib/format";
import { metricLabel } from "../lib/labels";
import { cn } from "../lib/cn";
import {
  useAllWorkspaceRuns,
  useCompareRuns,
  type CompareRunsResponse,
  type RunSummary,
} from "../api/workspaceQueries";
import { PageHeader } from "../components/ui/page-header";
import { QueryBoundary } from "../components/ui/query-boundary";
import { EmptyState } from "../components/ui/empty-state";
import { Panel, Section } from "../components/ui/panel";
import { StatusPill } from "../components/ui/StatusPill";
import {
  DataTable,
  TABLE_CELL_CLASS,
  TABLE_HEADER_CLASS,
  TABLE_HEAD_CELL_CLASS,
  TABLE_NUMERIC_CLASS,
  TABLE_ROW_CLASS,
} from "../components/ui/data-table";

const RATE_METRICS = new Set(["correctness", "consistency", "violation_rate"]);
// A native select with a few hundred options is slow to open; typing narrows it.
const MAX_VISIBLE_RUNS = 50;
const MONEY_METRICS = new Set([
  "monthly_cost_usd",
  "cost_per_run_usd",
  "net_value_per_month",
]);
const SECONDS_METRICS = new Set(["latency_mean_s", "latency_p95_s"]);

function formatMetricValue(metric: string, value: number | null): string {
  if (value == null) return "unknown";
  if (RATE_METRICS.has(metric)) return formatRate(value);
  if (MONEY_METRICS.has(metric)) return formatMoney(value);
  if (SECONDS_METRICS.has(metric)) return formatSeconds(value);
  return formatNumber(value);
}

function formatMetricDelta(metric: string, delta: number | null): string {
  if (delta == null) return "unknown";
  const sign = delta > 0 ? "+" : "";
  if (RATE_METRICS.has(metric)) {
    return `${sign}${(delta * 100).toFixed(1)} pp`;
  }
  if (MONEY_METRICS.has(metric)) {
    return `${sign}${formatMoney(delta)}`;
  }
  if (SECONDS_METRICS.has(metric)) {
    return `${sign}${delta.toFixed(2)} s`;
  }
  return `${sign}${formatNumber(delta)}`;
}

function runLabel(run: RunSummary): string {
  return `${run.name} · ${run.project} · ${formatUtc(run.created_utc)}`;
}

function bitmap(value: boolean | null): string {
  if (value == null) return "unknown";
  return value ? "Met" : "Not met";
}

function RunSelector({
  id,
  label,
  filterLabel,
  value,
  runs,
  onChange,
}: {
  id: string;
  label: string;
  filterLabel: string;
  value: string;
  runs: RunSummary[];
  onChange: (value: string) => void;
}) {
  const [filter, setFilter] = useState("");
  const labeledRuns = useMemo(
    () => runs.map((run) => ({ run, label: runLabel(run) })),
    [runs]
  );
  const needle = filter.trim().toLowerCase();
  const matches = needle
    ? labeledRuns
        .filter(({ label }) => label.toLowerCase().includes(needle))
        .map(({ run }) => run)
    : runs;
  const selected = runs.find((run) => run.run_id === value);
  // Keep the current selection first so the option cap cannot hide it.
  const visible = selected
    ? [selected, ...matches.filter((run) => run.run_id !== selected.run_id)]
    : matches;
  const shown = visible.slice(0, MAX_VISIBLE_RUNS);

  return (
    <div className="space-y-1">
      <label
        htmlFor={id}
        className="block text-xs font-medium text-text-secondary"
      >
        {label}
      </label>
      <input
        type="search"
        name={`${id}-filter`}
        autoComplete="off"
        aria-label={filterLabel}
        value={filter}
        onChange={(event) => setFilter(event.target.value)}
        placeholder="Search runs by name, project or date…"
        className="h-8 w-full rounded-sm border border-border-default bg-surface px-2.5 text-xs text-text-primary placeholder:text-text-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
      />
      <select
        id={id}
        name={id}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="h-8 w-full rounded-sm border border-border-default bg-surface px-2.5 text-xs text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
      >
        <option value="">Select a run…</option>
        {shown.map((run) => (
          <option key={run.run_id} value={run.run_id}>
            {runLabel(run)}
          </option>
        ))}
      </select>
      <p className="text-2xs text-text-muted">
        {visible.length > shown.length
          ? `Showing ${formatCount(shown.length)} of ${formatCount(visible.length)} matches. Type to narrow.`
          : needle
            ? `${formatCount(visible.length)} of ${formatCount(runs.length)} runs`
            : `${formatCount(runs.length)} runs`}
      </p>
    </div>
  );
}

function RunCard({ title, run }: { title: string; run: RunSummary }) {
  return (
    <Panel title={title}>
      <div className="space-y-1.5">
        <p className="break-words text-sm font-semibold text-text-primary">{run.name}</p>
        <p className="text-xs text-text-muted">
          <span className="font-mono">{run.project}</span> · {formatUtc(run.created_utc)}
        </p>
        <div className="flex flex-wrap items-center gap-1.5">
          <StatusPill status={run.outcome} />
          {run.verdict ? (
            <StatusPill status={run.verdict} />
          ) : (
            <span className="text-xs text-text-muted">No verdict</span>
          )}
          {run.provisional && <StatusPill status="provisional">Provisional</StatusPill>}
        </div>
        <p className="text-xs text-text-secondary">
          <span className="text-text-muted">Focus setup: </span>
          <span className="font-mono">{run.config_id ?? "unknown"}</span>
        </p>
      </div>
    </Panel>
  );
}

function CompareBody({ data }: { data: CompareRunsResponse }) {
  const changes = data.scenario_changes;

  return (
    <div className="space-y-6">
      <div className="grid gap-3 sm:grid-cols-2">
        <RunCard title="Baseline run A" run={data.run_a} />
        <RunCard title="Comparison run B" run={data.run_b} />
      </div>

      <Section
        title="Metric changes"
        description={
          data.summary_a && data.summary_b
            ? "The delta is B minus A for the focus setup in each run. Rates use percentage points."
            : "At least one run has no focus setup, so metric values are unknown."
        }
      >
        {data.metric_deltas.length === 0 ? (
          <p className="text-xs text-text-muted">No metrics to compare.</p>
        ) : (
          <ul className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
            {data.metric_deltas.map((delta) => {
              const status =
                delta.improved === true
                  ? "Improved"
                  : delta.improved === false
                    ? "Regressed"
                    : delta.delta === 0
                      ? "No change"
                      : "Unknown";
              return (
                <li
                  key={delta.metric}
                  className="rounded-md border border-border-hairline bg-surface p-3 shadow-xs"
                >
                  <div className="flex items-start justify-between gap-2">
                    <p className="text-xs font-semibold text-text-primary">
                      {metricLabel(delta.metric)}
                    </p>
                    <span
                      className={cn(
                        "rounded-full border px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-[0.055em]",
                        delta.improved === true
                          ? "border-status-met-border bg-status-met-bg text-status-met-text"
                          : delta.improved === false
                            ? "border-status-failed-border bg-status-failed-bg text-status-failed-text"
                            : "border-border-default bg-surface-raised text-text-muted"
                      )}
                    >
                      {status}
                    </span>
                  </div>
                  <p className="mt-2 flex flex-wrap items-baseline gap-1.5 font-mono text-sm tabular-nums text-text-primary">
                    <span>{formatMetricValue(delta.metric, delta.value_a)}</span>
                    <span aria-hidden="true" className="text-text-muted">
                      →
                    </span>
                    <span>{formatMetricValue(delta.metric, delta.value_b)}</span>
                  </p>
                  <p className="mt-1 text-xs text-text-muted">
                    Delta:{" "}
                    <span className="font-mono tabular-nums">
                      {formatMetricDelta(delta.metric, delta.delta)}
                    </span>{" "}
                    · {delta.direction} is better
                  </p>
                </li>
              );
            })}
          </ul>
        )}
      </Section>

      <Section
        title="Shared configurations"
        description="Configurations tested in both runs, with each run's leaderboard rank and measured metrics."
      >
        {data.shared_configs.length === 0 ? (
          <p className="text-xs text-text-muted">
            No configuration appears in both runs.
          </p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-border-hairline bg-surface shadow-xs">
            <DataTable aria-label="Shared configurations">
              <thead className={TABLE_HEADER_CLASS}>
                <tr>
                  <th scope="col" className={TABLE_HEAD_CELL_CLASS}>Setup</th>
                  <th scope="col" className={cn(TABLE_HEAD_CELL_CLASS, "text-right")}>Rank A</th>
                  <th scope="col" className={cn(TABLE_HEAD_CELL_CLASS, "text-right")}>Rank B</th>
                  <th scope="col" className={TABLE_HEAD_CELL_CLASS}>All musts A</th>
                  <th scope="col" className={TABLE_HEAD_CELL_CLASS}>All musts B</th>
                  <th scope="col" className={cn(TABLE_HEAD_CELL_CLASS, "text-right")}>Correctness A</th>
                  <th scope="col" className={cn(TABLE_HEAD_CELL_CLASS, "text-right")}>Correctness B</th>
                  <th scope="col" className={cn(TABLE_HEAD_CELL_CLASS, "text-right")}>Violation A</th>
                  <th scope="col" className={cn(TABLE_HEAD_CELL_CLASS, "text-right")}>Violation B</th>
                  <th scope="col" className={cn(TABLE_HEAD_CELL_CLASS, "text-right")}>Monthly cost A</th>
                  <th scope="col" className={cn(TABLE_HEAD_CELL_CLASS, "text-right")}>Monthly cost B</th>
                  <th scope="col" className={cn(TABLE_HEAD_CELL_CLASS, "text-right")}>Net value A</th>
                  <th scope="col" className={cn(TABLE_HEAD_CELL_CLASS, "text-right")}>Net value B</th>
                </tr>
              </thead>
              <tbody>
                {data.shared_configs.map((config) => (
                  <tr key={config.config_id} className={TABLE_ROW_CLASS}>
                    <td className={TABLE_CELL_CLASS}>
                      <span className="block text-xs text-text-primary">
                        {Object.entries(config.options)
                          .map(([factor, option]) => `${factor}: ${option}`)
                          .join(" · ") || config.config_id}
                      </span>
                      <span className="block font-mono text-2xs text-text-muted">
                        {config.config_id}
                      </span>
                    </td>
                    <td className={TABLE_NUMERIC_CLASS}>{config.rank_a ?? "unknown"}</td>
                    <td className={TABLE_NUMERIC_CLASS}>{config.rank_b ?? "unknown"}</td>
                    <td className={TABLE_CELL_CLASS}>{bitmap(config.all_met_a)}</td>
                    <td className={TABLE_CELL_CLASS}>{bitmap(config.all_met_b)}</td>
                    <td className={TABLE_NUMERIC_CLASS}>{formatRate(config.correctness_a)}</td>
                    <td className={TABLE_NUMERIC_CLASS}>{formatRate(config.correctness_b)}</td>
                    <td className={TABLE_NUMERIC_CLASS}>{formatRate(config.violation_rate_a)}</td>
                    <td className={TABLE_NUMERIC_CLASS}>{formatRate(config.violation_rate_b)}</td>
                    <td className={TABLE_NUMERIC_CLASS}>{formatMoney(config.monthly_cost_usd_a)}</td>
                    <td className={TABLE_NUMERIC_CLASS}>{formatMoney(config.monthly_cost_usd_b)}</td>
                    <td className={TABLE_NUMERIC_CLASS}>{formatMoney(config.net_value_per_month_a)}</td>
                    <td className={TABLE_NUMERIC_CLASS}>{formatMoney(config.net_value_per_month_b)}</td>
                  </tr>
                ))}
              </tbody>
            </DataTable>
          </div>
        )}
      </Section>

      <Section
        title="Scenario changes"
        description="Outcome class changes for the focus setup, compared scenario by scenario."
      >
        <div className="flex flex-wrap items-center gap-2 text-xs text-text-secondary">
          <span className="font-semibold text-text-primary">
            {formatCount(changes.total_shared)} shared scenarios
          </span>
          <StatusPill status="met">{formatCount(changes.improved)} improved</StatusPill>
          <StatusPill status="fails">{formatCount(changes.regressed)} regressed</StatusPill>
          <StatusPill status="unknown">{formatCount(changes.unchanged)} unchanged</StatusPill>
        </div>

        {changes.items.length === 0 ? (
          <p className="mt-2 text-xs text-text-muted">
            No scenario changed outcome class between these runs.
          </p>
        ) : (
          <ul className="divide-y divide-border-hairline rounded-lg border border-border-hairline bg-surface shadow-xs">
            {changes.items.map((item) => (
              <li
                key={item.scenario}
                className="flex flex-col gap-1.5 px-3 py-2.5 sm:flex-row sm:items-start sm:justify-between"
              >
                <div className="min-w-0 space-y-1">
                  <p className="break-words font-mono text-xs text-text-primary">
                    {item.scenario}
                  </p>
                  <p className="text-xs text-text-secondary">
                    <span className="font-mono">{`${item.status_a} to ${item.status_b}`}</span>
                    {item.checks_a.length > 0 ? (
                      <span className="ml-2 text-text-muted">
                        <span>Checks A:</span>{" "}
                        <span className="font-mono">{item.checks_a.join(", ")}</span>
                      </span>
                    ) : null}
                    {item.checks_b.length > 0 ? (
                      <span className="ml-2 text-text-muted">
                        <span>Checks B:</span>{" "}
                        <span className="font-mono">{item.checks_b.join(", ")}</span>
                      </span>
                    ) : null}
                  </p>
                </div>
                <StatusPill
                  status={item.change === "regressed" ? "fails" : "met"}
                  className="self-start"
                >
                  {item.change}
                </StatusPill>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}

export function CompareRunsView() {
  useTitle("Compare runs");

  const [searchParams, setSearchParams] = useSearchParams();
  const runA = searchParams.get("a") ?? "";
  const runB = searchParams.get("b") ?? "";
  const runsQuery = useAllWorkspaceRuns();
  const compareQuery = useCompareRuns(runA || null, runB || null);

  const runs = runsQuery.data?.items ?? [];

  const setRun = (key: "a" | "b", value: string) => {
    const next = new URLSearchParams(searchParams);
    if (value) {
      next.set(key, value);
    } else {
      next.delete(key);
    }
    setSearchParams(next, { replace: true });
  };

  return (
    <div className="space-y-4">
      <PageHeader
        title="Compare runs"
        eyebrow="Workspace"
        description="Read-only comparison of two workspace runs. The active report is not changed."
      />

      <QueryBoundary
        pending={runsQuery.isPending}
        error={runsQuery.error}
        onRetry={() => void runsQuery.refetch()}
      >
        <Panel title="Runs to compare">
          <div className="grid gap-3 sm:grid-cols-2">
            <RunSelector
              id="compare-run-a"
              label="Run A (baseline)"
              filterLabel="Filter runs A"
              value={runA}
              runs={runs}
              onChange={(value) => setRun("a", value)}
            />
            <RunSelector
              id="compare-run-b"
              label="Run B (comparison)"
              filterLabel="Filter runs B"
              value={runB}
              runs={runs}
              onChange={(value) => setRun("b", value)}
            />
          </div>
        </Panel>
      </QueryBoundary>

      {!runA || !runB ? (
        <EmptyState
          icon={GitCompareArrows}
          title="Select two runs to compare."
          description="Pick a baseline and a comparison run above, or select two rows on Runs."
        />
      ) : (
        <QueryBoundary
          pending={compareQuery.isPending}
          error={compareQuery.error}
          onRetry={() => void compareQuery.refetch()}
        >
          {compareQuery.data ? <CompareBody data={compareQuery.data} /> : null}
        </QueryBoundary>
      )}
    </div>
  );
}
