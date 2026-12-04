import React, { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { History } from "lucide-react";
import { useTitle } from "../lib/useTitle";
import { formatUtc } from "../lib/time";
import { formatCount } from "../lib/format";
import { cn } from "../lib/cn";
import {
  RUNS_PAGE_SIZE,
  useAllWorkspaceRuns,
  useSelectWorkspaceRun,
  useWorkspace,
  useWorkspaceRuns,
  type RunSummary,
} from "../api/workspaceQueries";
import { PageHeader } from "../components/ui/page-header";
import { QueryBoundary } from "../components/ui/query-boundary";
import { InlineNotice } from "../components/ui/inline-notice";
import { EmptyState } from "../components/ui/empty-state";
import { Button } from "../components/ui/button";
import { StatusPill } from "../components/ui/StatusPill";
import {
  DataTable,
  TABLE_CELL_CLASS,
  TABLE_HEADER_CLASS,
  TABLE_HEAD_CELL_CLASS,
  TABLE_ROW_CLASS,
} from "../components/ui/data-table";
import { Pager } from "../components/Pager";
import { errorMessage } from "../components/ui/error-state";

function runMeta(run: RunSummary): string {
  const parts = [run.is_latest ? "Latest" : "Archived"];
  parts.push(`${formatCount(run.configurations)} setups`);
  parts.push(`${formatCount(run.runs_started)} runs`);
  return parts.join(" · ");
}

export function RunsHistoryView() {
  useTitle("Runs");

  const [searchParams, setSearchParams] = useSearchParams();
  const focusedRunId = searchParams.get("run");
  const offset = Math.max(0, parseInt(searchParams.get("offset") ?? "", 10) || 0);
  const [selected, setSelected] = useState<string[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [selectError, setSelectError] = useState<string | null>(null);

  const setOffset = (next: number) => {
    const params = new URLSearchParams(searchParams);
    // Paging moves away from the linked run, so drop its highlight.
    params.delete("run");
    if (next > 0) {
      params.set("offset", String(next));
    } else {
      params.delete("offset");
    }
    setSearchParams(params, { replace: true });
  };

  const workspaceQuery = useWorkspace();
  const runsQuery = useWorkspaceRuns(offset, RUNS_PAGE_SIZE);
  const selectRun = useSelectWorkspaceRun();

  const runs = runsQuery.data?.items ?? [];
  const total = runsQuery.data?.total ?? 0;
  // A linked run may be on another page; resolve its offset from the full list.
  const focusedOnPage =
    !focusedRunId || runs.some((run) => run.run_id === focusedRunId);
  const allRunsQuery = useAllWorkspaceRuns(
    Boolean(focusedRunId) && runsQuery.isSuccess && !focusedOnPage
  );
  const focusedIndex = focusedRunId
    ? (allRunsQuery.data?.items.findIndex((run) => run.run_id === focusedRunId) ?? -1)
    : -1;
  // Clamp an offset past the end instead of claiming the workspace is empty.
  let targetOffset: number | null = null;
  if (focusedIndex >= 0) {
    targetOffset = Math.floor(focusedIndex / RUNS_PAGE_SIZE) * RUNS_PAGE_SIZE;
  } else if (total > 0 && offset >= total) {
    targetOffset = Math.floor((total - 1) / RUNS_PAGE_SIZE) * RUNS_PAGE_SIZE;
  }

  useEffect(() => {
    if (targetOffset === null || targetOffset === offset) return;
    const params = new URLSearchParams(searchParams);
    if (targetOffset > 0) {
      params.set("offset", String(targetOffset));
    } else {
      params.delete("offset");
    }
    setSearchParams(params, { replace: true });
  }, [targetOffset, offset, searchParams, setSearchParams]);

  const readOnly = workspaceQuery.data?.write_enabled === false;
  const compareHref =
    selected.length === 2
      ? `/compare?a=${encodeURIComponent(selected[0]!)}&b=${encodeURIComponent(selected[1]!)}`
      : null;

  const toggleSelected = (runId: string) => {
    setSelected((previous) => {
      if (previous.includes(runId)) {
        return previous.filter((id) => id !== runId);
      }
      return [...previous, runId].slice(-2);
    });
  };

  const openRun = (run: RunSummary) => {
    setSelectError(null);
    selectRun.mutate(run.run_id, {
      onSuccess: () => setNotice(`Opened ${run.name}.`),
      onError: (error) => setSelectError(errorMessage(error)),
    });
  };

  return (
    <div className="space-y-4">
      <PageHeader
        title="Runs"
        eyebrow="Workspace"
        description="Every latest and archived run in this workspace. Open one as the active run, or pick two to compare."
        actions={
          compareHref ? (
            <Link
              to={compareHref}
              className="inline-flex h-[31px] items-center rounded-md bg-accent-solid px-2.5 text-xs font-medium text-on-accent shadow-xs transition-colors hover:bg-accent-solid-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
            >
              Compare selected
            </Link>
          ) : (
            <span
              aria-disabled="true"
              className="inline-flex h-[31px] items-center rounded-md border border-border-hairline px-2.5 text-xs font-medium text-text-muted"
              title="Select two runs to compare"
            >
              Compare selected
            </span>
          )
        }
      />

      {notice ? <InlineNotice kind="success">{notice}</InlineNotice> : null}
      {selectError ? <InlineNotice kind="error">{selectError}</InlineNotice> : null}

      <QueryBoundary
        pending={workspaceQuery.isPending || runsQuery.isPending}
        error={workspaceQuery.error ?? runsQuery.error}
        onRetry={() => {
          void workspaceQuery.refetch();
          void runsQuery.refetch();
        }}
      >
        {total === 0 ? (
          <EmptyState
            icon={History}
            title="No runs in this workspace yet."
            description="Run a setup from Setup & Run, then every run will appear here."
            action={
              <Link
                to="/setup"
                className="text-xs font-medium text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
              >
                Go to Setup & Run
              </Link>
            }
          />
        ) : (
          <>
            <div className="overflow-x-auto rounded-lg border border-border-hairline bg-surface shadow-xs">
              <DataTable aria-label="Workspace runs">
                <thead className={TABLE_HEADER_CLASS}>
                  <tr>
                    <th scope="col" className={cn(TABLE_HEAD_CELL_CLASS, "w-10 text-center")}>
                      <span className="sr-only">Compare</span>
                    </th>
                    <th scope="col" className={TABLE_HEAD_CELL_CLASS}>Project</th>
                    <th scope="col" className={TABLE_HEAD_CELL_CLASS}>Run</th>
                    <th scope="col" className={TABLE_HEAD_CELL_CLASS}>Created</th>
                    <th scope="col" className={TABLE_HEAD_CELL_CLASS}>Outcome</th>
                    <th scope="col" className={TABLE_HEAD_CELL_CLASS}>Verdict</th>
                    <th scope="col" className={TABLE_HEAD_CELL_CLASS}>Recommended setup</th>
                    <th scope="col" className={TABLE_HEAD_CELL_CLASS}>Status</th>
                    <th scope="col" className={cn(TABLE_HEAD_CELL_CLASS, "text-right")}>
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {runs.map((run) => {
                    const isSelected = selected.includes(run.run_id);
                    const isFocused = run.run_id === focusedRunId;
                    return (
                      <tr
                        key={run.run_id}
                        aria-current={isFocused ? "true" : undefined}
                        className={cn(
                          TABLE_ROW_CLASS,
                          isFocused && "bg-accent-subtle"
                        )}
                        data-run-id={run.run_id}
                      >
                        <td className={cn(TABLE_CELL_CLASS, "text-center")}>
                          <label className="flex h-9 w-full cursor-pointer items-center justify-center">
                            <input
                              type="checkbox"
                              checked={isSelected}
                              disabled={!isSelected && selected.length >= 2}
                              onChange={() => toggleSelected(run.run_id)}
                              aria-label={`Select ${run.name} for comparison`}
                              className="h-3.5 w-3.5 rounded-sm border-border-default text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                            />
                          </label>
                        </td>
                        <td className={TABLE_CELL_CLASS}>
                          <span className="font-mono text-xs text-text-secondary">
                            {run.project}
                          </span>
                        </td>
                        <td className={TABLE_CELL_CLASS}>
                          <span className="block font-medium text-text-primary">
                            {run.name}
                          </span>
                          <span className="block text-2xs text-text-muted">
                            {runMeta(run)}
                          </span>
                        </td>
                        <td className={cn(TABLE_CELL_CLASS, "whitespace-nowrap text-xs text-text-secondary")}>
                          {formatUtc(run.created_utc)}
                        </td>
                        <td className={TABLE_CELL_CLASS}>
                          <StatusPill status={run.outcome} />
                        </td>
                        <td className={TABLE_CELL_CLASS}>
                          {run.verdict ? (
                            <StatusPill status={run.verdict} />
                          ) : (
                            <span className="text-xs text-text-muted">unknown</span>
                          )}
                        </td>
                        <td className={cn(TABLE_CELL_CLASS, "max-w-[280px]")}>
                          <span
                            className="block truncate text-xs text-text-secondary"
                            title={run.recommended_setup ?? undefined}
                          >
                            {run.recommended_setup ?? "unknown"}
                          </span>
                        </td>
                        <td className={TABLE_CELL_CLASS}>
                          {run.is_active ? (
                            <StatusPill status="met">Active</StatusPill>
                          ) : run.provisional ? (
                            <StatusPill status="provisional">Provisional</StatusPill>
                          ) : (
                            <span className="text-xs text-text-muted">None</span>
                          )}
                        </td>
                        <td className={cn(TABLE_CELL_CLASS, "text-right")}>
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => openRun(run)}
                            disabled={run.is_active || selectRun.isPending || readOnly}
                            aria-label={`Open ${run.name}`}
                            title={
                              readOnly
                                ? "Opening a run is disabled on this host"
                                : run.is_active
                                  ? "This run is already active"
                                  : `Open ${run.name}`
                            }
                          >
                            Open
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </DataTable>
            </div>

            {(runsQuery.data?.total ?? 0) > RUNS_PAGE_SIZE ? (
              <Pager
                label="Run pages"
                total={runsQuery.data?.total ?? 0}
                offset={offset}
                limit={RUNS_PAGE_SIZE}
                onOffsetChange={setOffset}
              />
            ) : null}
          </>
        )}
      </QueryBoundary>
    </div>
  );
}
