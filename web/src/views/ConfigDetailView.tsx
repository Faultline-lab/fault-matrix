import React from "react";
import { useParams, useSearchParams, Link } from "react-router";
import { useTitle } from "../lib/useTitle";
import {
  formatCount,
  formatInterval,
  formatMetric,
  formatMoney,
  formatRate,
  formatSeconds,
} from "../lib/format";
import { metricLabel } from "../lib/labels";
import { rateBoundLabel } from "../lib/wording";
import { useResults, type ResultsResponse } from "../api/queries";
import {
  useConfigDetail,
  useRuns,
  type ConfigDetail,
  type RunsPage,
} from "../api/configQueries";
import { useAllRuns } from "../api/runsAllQueries";
import type { components } from "../api/schema";
import { ApiError } from "../api/client";
import { ErrorMessage } from "../components/ErrorMessage";
import { Stack } from "../components/Stack";
import { Scorecard } from "../components/Scorecard";
import { Pager } from "../components/Pager";
import { Button } from "../components/ui/button";
import { Badge, StatusBadge } from "../components/ui/badge";
import { Section } from "../components/ui/panel";
import { PageHeader } from "../components/ui/page-header";
import { EmptyState } from "../components/ui/empty-state";
import { LoadingState } from "../components/ui/skeleton";
import { ErrorState } from "../components/ui/error-state";
import { QueryBoundary } from "../components/ui/query-boundary";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../components/ui/tabs";
import { Tooltip } from "../components/ui/tooltip";
import { CopyButton } from "../components/ui/copy-button";
import { ScrollRegion } from "../components/ui/scroll-region";
import { KpiStrip, KpiTile } from "../components/ui/KpiStrip";
import { ScoreBar } from "../components/ui/ScoreBar";
import { SearchEstimate } from "../components/honesty/SearchEstimate";
import { IntervalValue } from "../components/honesty/IntervalValue";
import { MustStatus } from "../components/honesty/MustStatus";
import { ScopeBounds } from "../components/honesty/ScopeBounds";
import { UnknownValue } from "../components/honesty/UnknownValue";
import { DistributionTable } from "../components/charts/config/DistributionTable";
import { ScenarioBoxPlots } from "../components/charts/config/ScenarioBoxPlots";
import { getFirstPreferenceMetric } from "./LeaderboardView";
import { OutcomeGrid } from "../components/charts/config/OutcomeGrid";
import { latencyDomain } from "../components/charts/config/builders";
import { cn } from "../lib/cn";

type ScopeBound = components["schemas"]["ScopeBound"];

const TABS = [
  { value: "overview", label: "Overview" },
  { value: "metrics", label: "Metrics & musts" },
  { value: "failure", label: "Failure profile" },
  { value: "runs", label: "Runs" },
] as const;

type TabValue = (typeof TABS)[number]["value"];

function readTab(raw: string | null): TabValue {
  return TABS.some((tab) => tab.value === raw) ? (raw as TabValue) : "overview";
}

function readOffset(raw: string | null): number {
  return raw ? Math.max(0, parseInt(raw, 10) || 0) : 0;
}

const NOT_RANKED = "Not ranked: this configuration was not fully measured.";

export function ConfigDetailView() {
  const { configId } = useParams<{ configId: string }>();
  useTitle("Failure Analysis");

  const [searchParams, setSearchParams] = useSearchParams();
  const tab = readTab(searchParams.get("tab"));
  const runsOffset = readOffset(searchParams.get("runs_offset"));
  const scenarioParam = searchParams.get("scenario") || "";

  const [scenarioInput, setScenarioInput] = React.useState(scenarioParam);

  React.useEffect(() => {
    setScenarioInput(scenarioParam);
  }, [scenarioParam]);

  const { data: results } = useResults();
  const {
    data: config,
    isLoading: configLoading,
    error: configError,
    refetch: refetchConfig,
  } = useConfigDetail(configId);

  const {
    data: runsData,
    isLoading: runsLoading,
    error: runsError,
    refetch: refetchRuns,
  } = useRuns({
    configId,
    scenario: scenarioParam || null,
    offset: runsOffset,
    limit: 50,
  });

  // The outcome grid needs every run of the configuration, not one page.
  const {
    data: allRuns,
    isLoading: allRunsLoading,
    error: allRunsError,
    refetch: refetchAllRuns,
  } = useAllRuns(configId);

  const setParam = (key: string, value: string | null) => {
    const next = new URLSearchParams(searchParams);
    if (value === null) {
      next.delete(key);
    } else {
      next.set(key, value);
    }
    setSearchParams(next);
  };

  const handleTabChange = (value: string) => {
    setParam("tab", value === "overview" ? null : value);
  };

  const handleScenarioSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    const next = new URLSearchParams(searchParams);
    const trimmed = scenarioInput.trim();
    if (trimmed) {
      next.set("scenario", trimmed);
    } else {
      next.delete("scenario");
    }
    next.delete("runs_offset");
    setSearchParams(next);
  };

  const clearScenario = () => {
    setScenarioInput("");
    const next = new URLSearchParams(searchParams);
    next.delete("scenario");
    next.delete("runs_offset");
    setSearchParams(next);
  };

  if (configLoading) {
    return (
      <section className="space-y-4">
        <PageHeader title="Failure Analysis" />
        <LoadingState rows={12} />
      </section>
    );
  }

  if (configError) {
    const is404 =
      (configError instanceof ApiError && configError.status === 404) ||
      (typeof configError === "object" &&
        configError !== null &&
        "status" in configError &&
        (configError as { status: unknown }).status === 404);

    return (
      <section className="space-y-4">
        <PageHeader title="Failure Analysis" />
        <ErrorMessage error={configError} />
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="secondary" size="sm" onClick={() => refetchConfig()}>
            Retry
          </Button>
          {is404 && (
            <Link to="/leaderboard" className="text-sm font-medium text-accent hover:underline">
              Back to Leaderboard
            </Link>
          )}
        </div>
      </section>
    );
  }

  if (!config) {
    return (
      <section className="space-y-4">
        <PageHeader title="Failure Analysis" />
        <p className="text-text-secondary">Configuration not found.</p>
      </section>
    );
  }

  const factorKeys = results?.factors
    ? Object.keys(results.factors)
    : Object.keys(config.options ?? {});

  // The strip mirrors the prototype's KPI band: only numbers the API sent for
  // this configuration, with the interval under the one metric that carries it.
  const musts = config.leaderboard?.musts ?? [];
  const mustMet = musts.filter((must) => must.status === "met").length;
  const prefMetric = getFirstPreferenceMetric(results);
  const prefInfo = prefMetric
    ? results?.metrics?.find((info) => info.name === prefMetric) ?? null
    : null;
  const prefValue = prefMetric
    ? config.leaderboard?.metrics?.[prefMetric] ?? null
    : null;

  const seedEntries = Object.entries(config.runs.by_seed ?? {});
  const prefDisplayValue =
    prefInfo?.kind === "money" && prefInfo.unit === "USD/month"
      ? formatMoney(prefValue?.value)
      : formatMetric(prefValue?.value, prefInfo);
  const prefDisplayLabel =
    prefMetric === "net_value_per_month"
      ? "Net value / mo"
      : prefMetric
        ? metricLabel(prefMetric)
        : "Preference metric";

  return (
    <section data-ready className="space-y-6">
      <header>
        <div className="mb-1.5 flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.12em] text-accent">
          <span aria-hidden="true" className="inline-block h-0.5 w-[17px] bg-accent" />
          <span>Configuration detail</span>
        </div>
        <h1 className="text-[34px] font-semibold leading-[38px] tracking-[-1.75px] text-text-primary xl:text-[38px] xl:leading-[44px]">
          Failure Analysis
        </h1>
        <p className="mt-1 text-sm text-text-muted">
          Configuration detail: stack, metrics and musts, failure profile and runs.
        </p>
      </header>

      <KpiStrip
        columns={4}
        eyebrow="Configuration"
        context={config.config_id}
        estimate={<SearchEstimate />}
      >
        <KpiTile
          label="Rank"
          value={
            config.leaderboard
              ? formatCount(config.leaderboard.rank)
              : "unranked"
          }
          subline={
            config.leaderboard
              ? `tie group ${config.leaderboard.tie_group} · API ranking`
              : "not in this result's leaderboard"
          }
        />
        <KpiTile
          label={prefDisplayLabel}
          value={prefDisplayValue}
          visual={
            prefInfo?.kind === "rate" && typeof prefValue?.value === "number" ? (
              <ScoreBar
                value={prefValue.value}
                segments={20}
                height={8}
                label={`${prefDisplayLabel} ${formatRate(prefValue.value)}`}
              />
            ) : undefined
          }
          subline={
            prefMetric
              ? formatInterval(
                  prefValue?.value,
                  prefValue?.interval,
                  (x) => formatMetric(x, prefInfo)
                )
              : "no preference metric in this result"
          }
        />
        <KpiTile
          label="Musts met"
          value={
            musts.length > 0
              ? `${formatCount(mustMet)}/${formatCount(musts.length)}`
              : "—"
          }
          visual={
            musts.length > 0 ? (
              <div
                aria-hidden="true"
                className="flex h-2 w-full items-center gap-[3px]"
              >
                {musts.map((m, idx) => (
                  <span
                    key={`${m.must}-${idx}`}
                    className={cn(
                      "h-full flex-1 rounded-[1.5px]",
                      m.status === "met"
                        ? "bg-status-met-border"
                        : m.status === "failed"
                          ? "bg-status-failed-border"
                          : "bg-status-provisional-border"
                    )}
                  />
                ))}
              </div>
            ) : undefined
          }
          subline="must statuses from the race runs"
        />
        <KpiTile
          label="Runs measured"
          value={formatCount(config.runs.total)}
          visual={
            seedEntries.length > 0 ? (
              <div
                aria-hidden="true"
                className="flex h-[21px] w-full items-end gap-[3px]"
              >
                {(() => {
                  const maxRuns = Math.max(...seedEntries.map(([, c]) => c), 1);
                  return seedEntries.map(([seed, count]) => (
                    <span
                      key={seed}
                      className="flex-1 rounded-t-[1.5px] bg-status-info-border"
                      style={{
                        height: `${Math.max(20, Math.round((count / maxRuns) * 100))}%`,
                      }}
                    />
                  ));
                })()}
              </div>
            ) : undefined
          }
          subline={`${formatCount(config.runs.errors)} runner ${
            config.runs.errors === 1 ? "error" : "errors"
          }`}
        />
      </KpiStrip>

      <Tabs value={tab} onValueChange={handleTabChange}>
        <TabsList aria-label="Configuration detail sections" className="overflow-x-auto">
          {TABS.map((entry) => (
            <TabsTrigger key={entry.value} value={entry.value} className="whitespace-nowrap">
              {entry.label}
            </TabsTrigger>
          ))}
        </TabsList>

        <TabsContent value="overview" className="grid gap-6 pt-4 xl:grid-cols-2">
          <OverviewTab config={config} results={results} factorKeys={factorKeys} />
        </TabsContent>

        <TabsContent value="metrics" className="space-y-6 pt-4">
          <MetricsTab config={config} results={results} />
        </TabsContent>

        <TabsContent value="failure" className="space-y-6 pt-4">
          <FailureTab
            config={config}
            runs={allRuns?.items}
            raceScenarios={results?.inputs.race ?? []}
            heldOutScenarios={results?.inputs.held_out ?? []}
            runsLoading={allRunsLoading}
            runsError={allRunsError}
            refetchRuns={refetchAllRuns}
          />
        </TabsContent>

        <TabsContent value="runs" className="space-y-6 pt-4">
          <RunsTab
            runs={runsData}
            loading={runsLoading}
            error={runsError}
            refetch={refetchRuns}
            scenarioParam={scenarioParam}
            scenarioInput={scenarioInput}
            setScenarioInput={setScenarioInput}
            onSubmit={handleScenarioSubmit}
            onClear={clearScenario}
            onOffsetChange={(newOffset) =>
              setParam("runs_offset", newOffset > 0 ? String(newOffset) : null)
            }
          />
        </TabsContent>
      </Tabs>
    </section>
  );
}

function OverviewTab({
  config,
  results,
  factorKeys,
}: {
  config: ConfigDetail;
  results: ResultsResponse | undefined;
  factorKeys: string[];
}) {
  const factRows: Array<{ factor: string; fact: string; value: unknown }> = [];
  for (const [factor, facts] of Object.entries(config.facts ?? {})) {
    for (const [fact, value] of Object.entries(facts ?? {})) {
      factRows.push({ factor, fact, value });
    }
  }

  const musts = config.leaderboard?.musts ?? [];
  const isRecommended = Boolean(
    results?.recommendation?.config_id &&
      results.recommendation.config_id === config.config_id
  );
  const isIncumbent = Boolean(
    results?.incumbent?.config_id && results.incumbent.config_id === config.config_id
  );
  const showScorecard =
    (isRecommended || isIncumbent) && Boolean(results?.confirmation?.compare);

  return (
    <>
      <Section title="Configuration" className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <SearchEstimate />
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <span className="font-mono text-base font-semibold text-text-primary">
            {config.config_id}
          </span>
          <CopyButton text={config.config_id} label="Copy id" copiedLabel="Copied" />
          {config.excluded && <StatusBadge kind="failed" label="excluded" />}
        </div>

        <div className="mt-2">
          <Stack options={config.options} factors={factorKeys} />
        </div>

        {config.leaderboard && (
          <dl className="mt-3 flex flex-wrap items-baseline gap-6 text-sm">
            <div className="flex items-baseline gap-1.5">
              <dt className="text-text-muted">Rank</dt>
              <dd className="font-mono tabular-nums font-semibold text-text-primary">
                {config.leaderboard.rank}
              </dd>
            </div>
            <div className="flex items-baseline gap-1.5">
              <dt className="text-text-muted">Tie group</dt>
              <dd className="flex items-baseline gap-1.5">
                <span className="rounded-sm border border-border-hairline px-1.5 py-0.5 text-2xs font-semibold text-text-secondary">
                  {`tie ${config.leaderboard.tie_group}`}
                </span>
              </dd>
            </div>
          </dl>
        )}
      </Section>

      <Section title="Must statuses" className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <SearchEstimate />
        </div>
        {config.leaderboard === null ? (
          <p className="text-sm text-text-secondary">{NOT_RANKED}</p>
        ) : musts.length === 0 ? (
          <p className="text-sm text-text-secondary">No musts evaluated.</p>
        ) : (
          <ul className="flex flex-wrap gap-x-4 gap-y-2">
            {musts.map((must, index) => (
              <li key={`${must.must}-${index}`} className="flex items-center gap-2">
                <span className="font-mono text-xs text-text-secondary" title={must.must}>
                  {metricLabel(must.must)}
                </span>
                <MustStatus status={must.status} />
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="Run counts" className="min-w-0">
        <div className="flex flex-wrap gap-6">
          <div className="rounded-md border border-border-hairline px-3 py-2">
            <span className="block text-2xs font-medium uppercase tracking-wider text-text-muted">
              Total
            </span>
            <span className="font-mono text-lg font-semibold tabular-nums text-text-primary">
              {formatCount(config.runs.total)}
            </span>
          </div>
          <div className="rounded-md border border-border-hairline px-3 py-2">
            <span className="block text-2xs font-medium uppercase tracking-wider text-text-muted">
              Errors
            </span>
            <span className="font-mono text-lg font-semibold tabular-nums text-text-primary">
              {formatCount(config.runs.errors)}
            </span>
          </div>
        </div>

        {Object.keys(config.runs.by_seed).length > 0 && (
          <ScrollRegion label="Run counts by seed" className="mt-3">
            <table className="border-collapse text-left text-sm">
              <caption className="sr-only">Run counts by seed</caption>
              <thead>
                <tr className="border-b border-border-default text-text-muted">
                  <th scope="col" className="py-1.5 pr-4 font-medium">Seed</th>
                  <th scope="col" className="py-1.5 pl-4 font-medium">Runs</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-hairline font-mono tabular-nums">
                {Object.entries(config.runs.by_seed).map(([seed, count]) => (
                  <tr key={seed}>
                    <th scope="row" className="py-1.5 pr-4 font-mono font-normal text-text-primary">
                      {seed}
                    </th>
                    <td className="py-1.5 pl-4 text-text-secondary">{formatCount(count)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </ScrollRegion>
        )}
      </Section>

      <Section title="Search-log entry" className="min-w-0">
        {config.search_log === null ? (
          <p className="text-sm text-text-secondary">No search-log entry.</p>
        ) : (
          <dl className="flex flex-wrap gap-x-8 gap-y-3">
            <div>
              <dt className="text-2xs font-medium uppercase tracking-wider text-text-muted">
                Status
              </dt>
              <dd className="mt-1">
                <StatusBadge kind="info" label={config.search_log.status} />
              </dd>
            </div>
            {config.search_log.reason !== config.search_log.status && (
              <div>
                <dt className="text-2xs font-medium uppercase tracking-wider text-text-muted">
                  Reason
                </dt>
                <dd className="mt-1 text-sm text-text-primary">
                  {config.search_log.reason === "" ? "no reason recorded" : config.search_log.reason}
                </dd>
              </div>
            )}
            <div>
              <dt className="text-2xs font-medium uppercase tracking-wider text-text-muted">
                Round
              </dt>
              <dd className="mt-1 font-mono text-sm tabular-nums text-text-primary">
                {/* null is not "not raced": a survived entry also has round None
                    (racing.py:183-187), so the API's null stays "unknown". */}
                {config.search_log.round !== null ? (
                  formatCount(config.search_log.round)
                ) : (
                  <UnknownValue />
                )}
              </dd>
            </div>
            <div>
              <dt className="text-2xs font-medium uppercase tracking-wider text-text-muted">
                Trials
              </dt>
              <dd className="mt-1 font-mono text-sm tabular-nums text-text-primary">
                {/* trials is set only where applicable (random_search.py:72); null
                    therefore does not mean the configuration was not raced. */}
                {config.search_log.trials !== null ? (
                  formatCount(config.search_log.trials)
                ) : (
                  <UnknownValue />
                )}
              </dd>
            </div>
          </dl>
        )}
      </Section>

      <Section title="Facts" className="min-w-0 xl:col-span-2">
        {factRows.length === 0 ? (
          <p className="text-sm text-text-secondary">No facts recorded.</p>
        ) : (
          <ScrollRegion label="Facts">
            <table className="border-collapse text-left text-sm">
              <caption className="sr-only">Facts</caption>
              <thead>
                <tr className="border-b border-border-default text-text-muted">
                  <th scope="col" className="py-1.5 pr-4 font-medium">Factor</th>
                  <th scope="col" className="py-1.5 px-4 font-medium">Fact</th>
                  <th scope="col" className="py-1.5 pl-4 font-medium">Value</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-hairline">
                {factRows.map((row, index) => (
                  <tr key={`${row.factor}-${row.fact}-${index}`}>
                    <td className="py-1.5 pr-4 text-text-primary">{row.factor}</td>
                    <td className="py-1.5 px-4 text-text-primary">{row.fact}</td>
                    <td className="py-1.5 pl-4 font-mono text-text-primary">
                      {row.value === null || row.value === undefined ? (
                        <UnknownValue />
                      ) : typeof row.value === "string" ? (
                        row.value
                      ) : (
                        JSON.stringify(row.value)
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </ScrollRegion>
        )}
      </Section>

      {showScorecard && (
        <Section title="Confirmation scorecard" className="min-w-0 xl:col-span-2">
          <Scorecard compare={results?.confirmation?.compare} />
        </Section>
      )}
    </>
  );
}

function MetricsTab({
  config,
  results,
}: {
  config: ConfigDetail;
  results: ResultsResponse | undefined;
}) {
  const definedMetrics = results?.metrics ?? [];
  const metricsToRender =
    definedMetrics.length > 0
      ? definedMetrics.map((info) => ({
          info,
          name: info.name,
          value: config.leaderboard?.metrics[info.name],
        }))
      : Object.entries(config.leaderboard?.metrics ?? {}).map(([name, value]) => ({
          info: null,
          name,
          value,
        }));

  return (
    <>
      <Section
        title="Metrics"
        description="Race runs: the API's point estimate and interval per metric."
      >
        {config.leaderboard === null ? (
          <p className="text-sm text-text-secondary">{NOT_RANKED}</p>
        ) : (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <SearchEstimate />
            </div>
            <ScrollRegion label="Metrics">
              <table className="border-collapse text-left text-sm">
                <caption className="sr-only">Metrics</caption>
                <thead>
                  <tr className="border-b border-border-default text-text-muted">
                    <th scope="col" className="py-2 pr-8 font-medium">Metric</th>
                    <th scope="col" className="py-2 pl-8 font-medium">Value</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border-hairline">
                  {metricsToRender.map((row) => (
                    <tr key={row.name}>
                      <th
                        scope="row"
                        title={row.name}
                        className="py-2 pr-8 font-sans font-medium text-text-primary"
                      >
                        {metricLabel(row.name)}
                      </th>
                      <td className="py-2 pl-8 text-text-secondary">
                        <IntervalValue metric={row.value} info={row.info} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </ScrollRegion>
          </div>
        )}
      </Section>

      <Section
        title="Distribution"
        description="Percentiles of this configuration's race runs."
      >
        <div className="flex flex-wrap items-center gap-2">
          <SearchEstimate />
        </div>
        <DistributionTable distribution={config.distribution} />
      </Section>

      <Section title="Must statuses">
        {config.leaderboard === null ? (
          <p className="text-sm text-text-secondary">{NOT_RANKED}</p>
        ) : !config.leaderboard.musts || config.leaderboard.musts.length === 0 ? (
          <p className="text-sm text-text-secondary">No musts evaluated.</p>
        ) : (
          <div className="space-y-3">
            <SearchEstimate />
            <ScrollRegion
              label="Must statuses"
              className="overflow-hidden rounded-[10px] border border-border-hairline"
            >
              <table className="w-full min-w-[720px] divide-y divide-border-hairline text-left text-sm">
                <caption className="sr-only">Must statuses</caption>
                <thead className="bg-surface-raised">
                  <tr className="text-[9px] font-semibold uppercase tracking-[0.075em] text-text-secondary">
                    <th scope="col" className="px-3 py-2">
                      Must
                    </th>
                    <th scope="col" className="px-3 py-2">
                      Status
                    </th>
                    <th scope="col" className="px-3 py-2">
                      Point
                    </th>
                    <th scope="col" className="px-3 py-2">
                      Lo
                    </th>
                    <th scope="col" className="px-3 py-2">
                      Hi
                    </th>
                    <th scope="col" className="px-3 py-2">
                      <Tooltip content="Runs still needed before this must can be decided.">
                        <span tabIndex={0} className="cursor-help underline decoration-dotted underline-offset-2">
                          Must runs still needed
                        </span>
                      </Tooltip>
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border-hairline bg-surface">
                  {config.leaderboard.musts.map((must, index) => {
                    const metricInfo = results?.metrics?.find((entry) => entry.name === must.must);
                    const bounds = must.bounds as Record<string, unknown> | null;
                    const hasBothScopes = Boolean(
                      bounds && bounds["scenario_set"] && bounds["population"]
                    );

                    let runsNeeded: React.ReactNode = <UnknownValue />;
                    if (typeof must.runs_needed === "number") {
                      runsNeeded = formatCount(must.runs_needed);
                    } else if (typeof must.runs_needed === "string") {
                      runsNeeded = must.runs_needed;
                    } else if (must.status === "met" || must.status === "failed") {
                      // runs_needed is null for a decided must: metrics.py only
                      // computes it for status "unknown".
                      runsNeeded = "none";
                    }

                    return (
                      <React.Fragment key={`${must.must}-${index}`}>
                        <tr>
                          <th
                            scope="row"
                            title={must.must}
                            className="px-3 py-2 font-sans font-medium text-text-primary"
                          >
                            {metricLabel(must.must)}
                          </th>
                          <td className="px-3 py-2">
                            <MustStatus status={must.status} note={must.note} />
                          </td>
                          <td className="px-3 py-2 font-mono tabular-nums text-text-primary">
                            {must.point !== null && must.point !== undefined ? (
                              formatMetric(must.point, metricInfo)
                            ) : (
                              <UnknownValue />
                            )}
                          </td>
                          <td className="px-3 py-2 font-mono tabular-nums text-text-primary">
                            {must.lo !== null && must.lo !== undefined ? (
                              formatMetric(must.lo, metricInfo)
                            ) : (
                              <UnknownValue />
                            )}
                          </td>
                          <td className="px-3 py-2 font-mono tabular-nums text-text-primary">
                            {must.hi !== null && must.hi !== undefined ? (
                              formatMetric(must.hi, metricInfo)
                            ) : (
                              <UnknownValue />
                            )}
                          </td>
                          <td className="px-3 py-2 font-mono tabular-nums text-text-primary">
                            {runsNeeded}
                          </td>
                        </tr>
                        {hasBothScopes && bounds && (
                          <tr className="bg-canvas">
                            <td colSpan={6} className="px-3 py-2">
                              <ScopeBounds
                                boundLabel={rateBoundLabel(must.must)}
                                limit={must.bad_limit}
                                scenarioSet={bounds["scenario_set"] as ScopeBound}
                                population={bounds["population"] as ScopeBound}
                                decidingScope={must.scope}
                                format={formatRate}
                              />
                            </td>
                          </tr>
                        )}
                      </React.Fragment>
                    );
                  })}
                </tbody>
              </table>
            </ScrollRegion>
          </div>
        )}
      </Section>
    </>
  );
}

function FailureTab({
  config,
  runs,
  raceScenarios,
  heldOutScenarios,
  runsLoading,
  runsError,
  refetchRuns,
}: {
  config: ConfigDetail;
  runs: components["schemas"]["RecordView"][] | undefined;
  raceScenarios: string[];
  heldOutScenarios: string[];
  runsLoading: boolean;
  runsError: unknown;
  refetchRuns: () => void;
}) {
  const race = config.scenario_summary ?? [];
  const heldOut = config.held_out_scenario_summary ?? [];
  const domain = latencyDomain([...race, ...heldOut]);
  const checks = Object.entries(config.checks_fired ?? {});

  return (
    <>
      <Section
        title="Scenario latency"
        description="Box: q1 to q3 with the median. Whiskers: min to max. Dots: values beyond 1.5 x IQR (Tukey)."
      >
        {race.length === 0 && heldOut.length === 0 ? (
          <p className="text-sm text-text-muted">No per-scenario summaries in this result.</p>
        ) : (
          <div className="grid gap-6 lg:grid-cols-2">
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-sm font-semibold text-text-primary">Race scenarios</h3>
                <SearchEstimate />
              </div>
              <ScenarioBoxPlots
                label="Race scenarios"
                summaries={race}
                domain={domain ?? [0, 1]}
              />
            </div>
            {heldOut.length > 0 && (
              <div className="space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-sm font-semibold text-text-primary">Held-out scenarios</h3>
                  <Badge variant="info">held-out</Badge>
                </div>
                <ScenarioBoxPlots
                  label="Held-out scenarios"
                  summaries={heldOut}
                  domain={domain ?? [0, 1]}
                />
              </div>
            )}
          </div>
        )}
      </Section>

      <Section
        title="Scenario outcomes"
        description="One cell per scenario and seed, straight from the run records. The tables are split by the inputs' race and held-out scenario lists."
      >
        {runsLoading ? (
          <LoadingState rows={6} />
        ) : runsError ? (
          <ErrorState error={runsError} onRetry={() => refetchRuns()} />
        ) : runs ? (
          <OutcomeGrid runs={runs} race={raceScenarios} heldOut={heldOutScenarios} />
        ) : null}
      </Section>

      <div className="grid gap-6 md:grid-cols-2">
        <Section title="Failed scenarios">
          {config.failed_scenarios.length === 0 ? (
            <p className="text-sm text-text-secondary">No failed scenarios.</p>
          ) : (
            <ul className="list-inside list-disc space-y-1 text-sm text-text-primary">
              {config.failed_scenarios.map((scenario) => (
                <li key={scenario} className="font-mono">
                  {scenario}
                </li>
              ))}
            </ul>
          )}
        </Section>

        <Section title="Checks fired">
          {checks.length === 0 ? (
            <p className="text-sm text-text-secondary">No checks fired.</p>
          ) : (
            <ScrollRegion label="Checks fired">
              <table className="border-collapse text-left text-sm">
                <caption className="sr-only">Checks fired</caption>
                <thead>
                  <tr className="border-b border-border-default text-text-muted">
                    <th scope="col" className="py-1.5 pr-4 font-medium">Check</th>
                    <th scope="col" className="py-1.5 pl-4 font-medium">Count</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border-hairline font-mono tabular-nums">
                  {checks.map(([check, count]) => (
                    <tr key={check}>
                      <th scope="row" className="py-1.5 pr-4 font-mono font-normal text-text-primary">
                        {check}
                      </th>
                      <td className="py-1.5 pl-4 text-text-secondary">{formatCount(count)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </ScrollRegion>
          )}
        </Section>
      </div>

      <Section title="Runner errors">
        <p className="text-sm text-text-secondary">
          {`${formatCount(config.runs.errors)} of ${formatCount(config.runs.total)} runs ended in a runner error.`}
        </p>
      </Section>
    </>
  );
}

function RunsTab({
  runs,
  loading,
  error,
  refetch,
  scenarioParam,
  scenarioInput,
  setScenarioInput,
  onSubmit,
  onClear,
  onOffsetChange,
}: {
  runs: RunsPage | undefined;
  loading: boolean;
  error: unknown;
  refetch: () => void;
  scenarioParam: string;
  scenarioInput: string;
  setScenarioInput: (value: string) => void;
  onSubmit: (event: React.FormEvent) => void;
  onClear: () => void;
  onOffsetChange: (offset: number) => void;
}) {
  return (
    <Section
      title="Runs"
      description="Every recorded run of this configuration, paged by the API."
    >
      <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-3">
        <div>
          <label
            htmlFor="scenario-filter-input"
            className="mb-1 block text-xs font-medium text-text-secondary"
          >
            Filter by scenario
          </label>
          <input
            id="scenario-filter-input"
            type="text"
            value={scenarioInput}
            onChange={(event) => setScenarioInput(event.target.value)}
            placeholder="e.g. billing-01"
            className="h-8 rounded-sm border border-border-default bg-surface px-2.5 text-xs text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
          />
        </div>
        <Button type="submit" variant="secondary" size="sm">
          Filter
        </Button>
        {scenarioParam && (
          <Button type="button" variant="ghost" size="sm" onClick={onClear}>
            Clear
          </Button>
        )}
      </form>

      <QueryBoundary
        pending={loading && !runs}
        error={error}
        onRetry={() => refetch()}
        skeleton={<LoadingState rows={5} />}
      >
        {runs &&
          (runs.items.length === 0 ? (
            <EmptyState
              title={
                scenarioParam ? `No runs for scenario ${scenarioParam}` : "No runs recorded"
              }
              description="The API returned no run record for this filter."
              action={
                scenarioParam ? (
                  <Button variant="secondary" size="sm" onClick={onClear}>
                    Clear filter
                  </Button>
                ) : undefined
              }
            />
          ) : (
            <div className="space-y-3">
              <ScrollRegion label="Runs" className="overflow-hidden rounded-[10px] border border-border-hairline">
                <table className="w-full min-w-[720px] divide-y divide-border-hairline text-left text-sm">
                  <caption className="sr-only">Runs</caption>
                  <thead className="bg-surface-raised">
                    <tr className="text-[9px] font-semibold uppercase tracking-[0.075em] text-text-secondary">
                      {[
                        "Scenario",
                        "Seed",
                        "Error",
                        "Success",
                        "Violation",
                        "Calls",
                        "Cost USD",
                        "Latency",
                        "Checks fired",
                      ].map((heading) => (
                        <th
                          key={heading}
                          scope="col"
                          className="px-3 py-2"
                        >
                          {heading}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border-hairline bg-surface font-mono tabular-nums">
                    {runs.items.map((run, index) => (
                      <tr key={`${run.scenario}-${run.seed}-${index}`}>
                        <td className="whitespace-nowrap px-3 py-1.5 text-text-primary">
                          {run.scenario}
                        </td>
                        <td className="px-3 py-1.5 text-text-primary">{run.seed}</td>
                        <td className="px-3 py-1.5 font-sans text-text-primary">
                          {run.error ?? "no error"}
                        </td>
                        <td className="px-3 py-1.5 text-text-primary">{run.success}</td>
                        <td className="px-3 py-1.5 text-text-primary">{run.violation}</td>
                        <td className="px-3 py-1.5 text-text-primary">{formatCount(run.calls)}</td>
                        <td className="px-3 py-1.5 text-text-primary">
                          {run.cost_usd === null ? <UnknownValue /> : formatMoney(run.cost_usd)}
                        </td>
                        <td className="px-3 py-1.5 text-text-primary">
                          {run.latency_s === null ? (
                            <UnknownValue />
                          ) : (
                            formatSeconds(run.latency_s)
                          )}
                        </td>
                        <td className="px-3 py-1.5 font-sans text-text-primary">
                          {run.checks_fired.length > 0 ? run.checks_fired.join(", ") : "none"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </ScrollRegion>

              <Pager
                total={runs.total}
                offset={runs.offset}
                limit={runs.limit}
                onOffsetChange={onOffsetChange}
                label="Runs pagination"
              />
            </div>
          ))}
      </QueryBoundary>
    </Section>
  );
}

export default ConfigDetailView;
