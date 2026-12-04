import React from "react";
import { useSearchParams, Link } from "react-router";
import { useTitle } from "../lib/useTitle";
import { formatCount } from "../lib/format";
import { useResults } from "../api/queries";
import {
  useSearchLog,
  useSearchLogCounts,
  SEARCH_LOG_STATUSES,
  type SearchLogStatus,
} from "../api/searchLogQueries";
import { useScenarioMatrix, type MatrixPhase } from "../api/scenarioMatrixQueries";
import { QueryBoundary } from "../components/ui/query-boundary";
import { LoadingState } from "../components/ui/skeleton";
import { EmptyState } from "../components/ui/empty-state";
import { Section } from "../components/ui/panel";
import { Button } from "../components/ui/button";
import { StatusBadge, type StatusKind } from "../components/ui/badge";
import { SegmentedControl } from "../components/ui/SegmentedControl";
import { Stack } from "../components/Stack";
import { Pager } from "../components/Pager";
import { ScrollRegion } from "../components/ui/scroll-region";
import { KpiStrip, KpiTile } from "../components/ui/KpiStrip";
import { UnknownValue } from "../components/honesty/UnknownValue";
import { SearchEstimate } from "../components/honesty/SearchEstimate";
import { SearchFunnel } from "../components/charts/searchlog/SearchFunnel";
import { RacingRoundsChart } from "../components/charts/searchlog/RacingRoundsChart";
import { ScenarioHeatmap } from "../components/charts/searchlog/ScenarioHeatmap";
import { cn } from "../lib/cn";

/** The status word's badge kind; words without a pass/fail meaning stay grey. */
const STATUS_KIND: Record<SearchLogStatus, StatusKind> = {
  survived: "met",
  stopped: "unknown",
  incompatible: "warning",
  "failed must": "failed",
  "lost to leader": "failed",
  "budget-cut": "provisional",
  not_run: "unknown",
  finalist: "info",
  "fact must": "unknown",
  excluded: "unknown",
  proposed: "unknown",
  "never proposed": "unknown",
};

function readStatus(raw: string | null): SearchLogStatus | null {
  return raw && (SEARCH_LOG_STATUSES as readonly string[]).includes(raw)
    ? (raw as SearchLogStatus)
    : null;
}

function readOffset(raw: string | null): number {
  return raw ? Math.max(0, parseInt(raw, 10) || 0) : 0;
}

function ExperimentsPageTitle() {
  return (
    <header>
      <div className="mb-1.5 flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.12em] text-accent">
        <span aria-hidden="true" className="inline-block h-0.5 w-[17px] bg-accent" />
        <span>Evaluation trace</span>
      </div>
      <h1 className="text-[34px] font-semibold leading-[38px] tracking-[-1.75px] text-text-primary xl:text-[38px] xl:leading-[44px]">
        Experiments
      </h1>
      <p className="mt-1 text-sm text-text-muted">
        Search log: the funnel from matrix product to confirmation, the racing rounds, scenario outcomes and every logged trial.
      </p>
    </header>
  );
}

export function SearchLogView() {
  useTitle("Experiments");

  const [searchParams, setSearchParams] = useSearchParams();
  const statusParam = readStatus(searchParams.get("status"));
  const offset = readOffset(searchParams.get("offset"));
  const matrixOffset = readOffset(searchParams.get("matrix_offset"));
  const phase: MatrixPhase = searchParams.get("phase") === "held_out" ? "held_out" : "race";

  const {
    data: results,
    error: resultsError,
    refetch: refetchResults,
    isPending: resultsPending,
  } = useResults();
  const { data, error, refetch, isPending } = useSearchLog({
    status: statusParam,
    offset,
    limit: 100,
  });
  const statusCounts = useSearchLogCounts();
  const matrix = useScenarioMatrix({ phase, offset: matrixOffset, limit: 25 });

  const setParam = (key: string, value: string | null) => {
    const next = new URLSearchParams(searchParams);
    if (value === null) {
      next.delete(key);
    } else {
      next.set(key, value);
    }
    setSearchParams(next);
  };

  const handleStatusChange = (event: React.ChangeEvent<HTMLSelectElement>) => {
    const value = event.target.value;
    const next = new URLSearchParams(searchParams);
    if (value) {
      next.set("status", value);
    } else {
      next.delete("status");
    }
    next.delete("offset");
    setSearchParams(next);
  };

  const handleOffsetChange = (newOffset: number) => {
    setParam("offset", newOffset > 0 ? String(newOffset) : null);
  };

  const handlePhaseChange = (value: string) => {
    const next = new URLSearchParams(searchParams);
    if (value === "held_out") {
      next.set("phase", value);
    } else {
      next.delete("phase");
    }
    next.delete("matrix_offset");
    setSearchParams(next);
  };

  // Only statuses the API reports entries for (D2): an unavailable count (loading
  // or failed) keeps the status with its name alone — it is not a zero (rule c).
  const statusOptions = SEARCH_LOG_STATUSES.filter((status) => {
    const count = statusCounts[status];
    return status === statusParam || typeof count !== "number" || count > 0;
  });

  const ready = Boolean(data && results);

  return (
    <section data-ready={ready ? true : undefined} className="space-y-6">
      <ExperimentsPageTitle />

      <QueryBoundary
        pending={(isPending || resultsPending) && !ready}
        error={error ?? resultsError}
        onRetry={() => {
          refetch();
          refetchResults();
        }}
        skeleton={<LoadingState rows={12} />}
      >
        {ready && data && results && (
          <>
            <KpiStrip
              columns={4}
              eyebrow="Search pipeline"
              context={`${formatCount(results.counts.runs_race)} race runs`}
              estimate={<SearchEstimate />}
            >
              <KpiTile
                label="Logged configurations"
                value={formatCount(data.total)}
                visual={
                  data.items.length > 0 ? (
                    <div
                      aria-hidden="true"
                      className="flex h-2 w-full items-center gap-[2px]"
                    >
                      {data.items.slice(0, 16).map((entry) => {
                        const kind = STATUS_KIND[entry.status] ?? "unknown";
                        return (
                          <span
                            key={entry.config_id}
                            className={cn(
                              "h-full flex-1 rounded-[1.5px]",
                              kind === "met"
                                ? "bg-status-met-border"
                                : kind === "failed"
                                  ? "bg-status-failed-border"
                                  : kind === "warning" || kind === "provisional"
                                    ? "bg-status-provisional-border"
                                    : "bg-border-default"
                            )}
                          />
                        );
                      })}
                    </div>
                  ) : undefined
                }
                subline={
                  statusParam
                    ? `status “${statusParam}” · API search log`
                    : "every status · API search log"
                }
              />
              <KpiTile
                label="Planned configurations"
                value={formatCount(results.counts.configurations)}
                subline={`${formatCount(results.counts.combinations)} matrix combinations`}
              />
              <KpiTile
                label="Raced configurations"
                value={
                  results.racing_rounds?.[0]
                    ? formatCount(results.racing_rounds[0].alive_before)
                    : "—"
                }
                visual={
                  results.racing_rounds && results.racing_rounds.length > 0 ? (
                    <div
                      aria-hidden="true"
                      className="flex h-[21px] w-full items-end gap-[3px]"
                    >
                      {(() => {
                        const maxSc = Math.max(
                          ...results.racing_rounds.map((r) => r.scenarios_so_far),
                          1
                        );
                        return results.racing_rounds.map((r) => (
                          <span
                            key={r.round}
                            className="flex-1 rounded-t-[1.5px] bg-status-info-border"
                            style={{
                              height: `${Math.max(20, Math.round((r.scenarios_so_far / maxSc) * 100))}%`,
                            }}
                          />
                        ));
                      })()}
                    </div>
                  ) : undefined
                }
                subline={
                  results.counts.race_scenarios !== null &&
                  results.counts.race_scenarios !== undefined
                    ? `${formatCount(results.counts.race_scenarios)} race scenarios`
                    : "no race scenario count"
                }
              />
              <KpiTile
                label="Confirmation runs"
                value={formatCount(results.counts.runs_confirm)}
                subline={`${formatCount(results.counts.held_out_scenarios)} held-out scenarios`}
              />
            </KpiStrip>

            <Section
              title="Search funnel"
              description="Every stage is one integer the API returns, in the search's order."
              actions={<SearchEstimate />}
            >
              <SearchFunnel
                counts={results.counts}
                racedConfigurationCount={results.racing_rounds?.[0]?.alive_before ?? null}
              />
            </Section>

            <Section title="Racing rounds" actions={<SearchEstimate />}>
              <RacingRoundsChart rounds={results.racing_rounds} />
            </Section>

            <Section
              title="Scenario outcomes"
              description="Rows are the API's configuration order, columns its scenario order."
              actions={
                <div className="flex flex-wrap items-center gap-2">
                  {phase === "race" && <SearchEstimate />}
                  <SegmentedControl
                    label="Run phase"
                    size="sm"
                    value={phase}
                    onChange={handlePhaseChange}
                    options={[
                      { value: "race", label: "Race" },
                      { value: "held_out", label: "Held-out" },
                    ]}
                  />
                </div>
              }
            >
              <QueryBoundary
                pending={matrix.isPending && !matrix.data}
                error={matrix.error}
                onRetry={() => matrix.refetch()}
                skeleton={<LoadingState rows={6} />}
              >
                {matrix.data && (
                  <div className="space-y-3">
                    <ScenarioHeatmap page={matrix.data} />
                    <Pager
                      total={matrix.data.total}
                      offset={matrix.data.offset}
                      limit={matrix.data.limit}
                      onOffsetChange={(newOffset) =>
                        setParam("matrix_offset", newOffset > 0 ? String(newOffset) : null)
                      }
                      label="Scenario matrix pagination"
                    />
                  </div>
                )}
              </QueryBoundary>
            </Section>

            <Section
              title="Search log"
              actions={
                <div className="flex items-center gap-2">
                  <label
                    htmlFor="search-log-status"
                    className="text-xs font-medium text-text-secondary"
                  >
                    Status
                  </label>
                  <select
                    id="search-log-status"
                    value={statusParam ?? ""}
                    onChange={handleStatusChange}
                    className="h-8 rounded-md border border-border-hairline bg-surface px-2.5 text-xs text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                  >
                    <option value="">All statuses</option>
                    {statusOptions.map((status) => {
                      const count = statusCounts[status];
                      const label =
                        typeof count === "number" ? `${status} (${formatCount(count)})` : status;
                      return (
                        <option key={status} value={status}>
                          {label}
                        </option>
                      );
                    })}
                  </select>
                </div>
              }
            >
              {data.total === 0 ? (
                <EmptyState
                  title={
                    statusParam
                      ? `No entries with status ${statusParam}`
                      : "No search log entries"
                  }
                  description="The results file records no search log entry for this filter."
                  action={
                    statusParam ? (
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => {
                          const next = new URLSearchParams(searchParams);
                          next.delete("status");
                          next.delete("offset");
                          setSearchParams(next);
                        }}
                      >
                        Clear filter
                      </Button>
                    ) : undefined
                  }
                />
              ) : data.items.length === 0 ? (
                <EmptyState
                  title="No entries at this offset"
                  description="The page starts past the last matching entry."
                  action={
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => handleOffsetChange(0)}
                    >
                      First page
                    </Button>
                  }
                />
              ) : (
                <SearchLogTable
                  items={data.items}
                  total={data.total}
                  factorKeys={results.factors ? Object.keys(results.factors) : []}
                />
              )}

              {data.total > 0 && data.items.length > 0 && (
                <Pager
                  total={data.total}
                  offset={data.offset}
                  limit={data.limit}
                  onOffsetChange={handleOffsetChange}
                  label="Search log pagination"
                />
              )}
            </Section>
          </>
        )}
      </QueryBoundary>
    </section>
  );
}

function SearchLogTable({
  items,
  total,
  factorKeys,
}: {
  items: Array<{
    config_id: string;
    options: Record<string, string> | null;
    status: SearchLogStatus;
    reason: string;
    round: number | null;
    trials: number | null;
  }>;
  total: number;
  factorKeys: string[];
}) {
  // D3: a column is shown only when it carries something on this page; the
  // reason column only when it says more than the status.
  const showReason = items.some((item) => item.reason !== item.status);
  const showRound = items.some((item) => item.round !== null);
  const showTrials = items.some((item) => item.trials !== null);

  return (
    <div className="space-y-2">
      <div className="overflow-hidden rounded-[10px] border border-border-hairline bg-surface shadow-xs">
        <div className="flex items-center justify-between border-b border-border-hairline px-4 py-2.5">
          <p className="text-xs font-medium text-text-secondary">
            {formatCount(total)} entries
          </p>
        </div>

        <ScrollRegion label="Search log">
          <table className="w-full min-w-[640px] border-collapse text-left text-sm">
            <caption className="sr-only">Search log</caption>
            <thead>
              <tr className="border-b border-border-hairline bg-surface-raised text-[9px] font-semibold uppercase tracking-[0.075em] text-text-secondary">
                <th scope="col" className="px-4 py-2">
                  Configuration ID
                </th>
                <th scope="col" className="px-4 py-2">
                  Options
                </th>
                <th scope="col" className="px-4 py-2">
                  Status
                </th>
                {showReason && (
                  <th scope="col" className="px-4 py-2">
                    Reason
                  </th>
                )}
                {showRound && (
                  <th
                    scope="col"
                    className="px-4 py-2"
                    title="The API returns null for an entry that was not dropped in a racing round."
                  >
                    Round
                  </th>
                )}
                {showTrials && (
                  <th
                    scope="col"
                    className="px-4 py-2"
                    title="The API returns null where the searcher logs no trial count."
                  >
                    Trials
                  </th>
                )}
              </tr>
            </thead>
            <tbody className="divide-y divide-border-hairline bg-surface">
              {items.map((item, index) => {
                const keys =
                  factorKeys.length > 0
                    ? factorKeys
                    : item.options
                      ? Object.keys(item.options)
                      : [];
                return (
                  <tr
                    key={`${item.config_id}-${index}`}
                    className="h-[44px] hover:bg-surface-raised"
                  >
                    <td className="px-4 py-1.5">
                      <Link
                        to={`/config/${encodeURIComponent(item.config_id)}`}
                        className="whitespace-nowrap font-mono text-xs font-semibold text-accent hover:underline"
                      >
                        {item.config_id}
                      </Link>
                    </td>
                    <td className="px-4 py-1.5 text-xs">
                      {item.options ? (
                        <Stack options={item.options} factors={keys} />
                      ) : (
                        <UnknownValue />
                      )}
                    </td>
                    <td className="px-4 py-1.5">
                      <StatusBadge
                        kind={STATUS_KIND[item.status] ?? "unknown"}
                        label={item.status}
                      />
                    </td>
                    {showReason && (
                      <td className="px-4 py-1.5 text-xs text-text-primary">{item.reason}</td>
                    )}
                    {showRound && (
                      <td className="px-4 py-1.5 font-mono text-xs tabular-nums text-text-primary">
                        {item.round !== null ? formatCount(item.round) : <UnknownValue />}
                      </td>
                    )}
                    {showTrials && (
                      <td className="px-4 py-1.5 font-mono text-xs tabular-nums text-text-primary">
                        {item.trials !== null ? formatCount(item.trials) : <UnknownValue />}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </ScrollRegion>

        <div className="border-t border-border-hairline px-4 py-2 text-2xs text-text-muted space-y-0.5">
          {(!showRound || !showTrials) && (
            <p>
              {showRound
                ? "Trials are unknown for every entry on this page, so the column is hidden."
                : showTrials
                  ? "Round is unknown for every entry on this page, so the column is hidden."
                  : "Round and trials are unknown for every entry on this page, so their columns are hidden."}
            </p>
          )}
          {showRound && (
            <p>The API returns null for an entry that was not dropped in a racing round.</p>
          )}
          {showTrials && <p>The API returns null where the searcher logs no trial count.</p>}
        </div>
      </div>
    </div>
  );
}

export default SearchLogView;
