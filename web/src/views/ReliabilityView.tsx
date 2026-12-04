import React from "react";
import { Activity } from "lucide-react";
import { useResults, type ResultsResponse } from "../api/queries";
import { useTitle } from "../lib/useTitle";
import { formatNumber } from "../lib/format";
import { metricLabel } from "../lib/labels";
import { rateBoundLabel } from "../lib/wording";
import { readDemand, type MetricMustData } from "../lib/recommendation";
import type { components } from "../api/schema";
import { UnknownValue } from "../components/honesty/UnknownValue";
import { MustStatus } from "../components/honesty/MustStatus";
import { SafetyBound } from "../components/SafetyBound";
import { RateBoundEChart } from "../components/charts/RateBoundChart";
import { SelectionOptimism } from "../components/charts/SelectionOptimism";
import {
  Panel,
  Section,
  SECTION_MINOR_HEADING_CLASS,
  SECTION_SUBHEADING_CLASS,
} from "../components/ui/panel";
import { EmptyState } from "../components/ui/empty-state";
import { LoadingState } from "../components/ui/skeleton";
import { QueryBoundary } from "../components/ui/query-boundary";

type VarianceSplit = components["schemas"]["VarianceSplit"];
type PairingDiagnostics = components["schemas"]["PairingDiagnostics"];

interface Row {
  /** Readable title; the raw API key stays visible beside it. */
  title: string;
  name: string;
  description: string;
  value: number | null;
}

const SPLIT_FIELDS: Array<{ key: keyof VarianceSplit; title: string; description: string }> = [
  { key: "scenarios", title: "Scenarios", description: "Number of usable scenarios" },
  { key: "seeds", title: "Seeds per scenario", description: "Common minimum number of seeds per scenario" },
  { key: "sigma_w2", title: "Within-scenario variance", description: "Mean of within-scenario sample variances" },
  { key: "tau2", title: "Between-scenario variance", description: "Sample variance between scenario means" },
  { key: "icc", title: "Intraclass correlation", description: "Intraclass correlation coefficient" },
  { key: "design_effect", title: "Design effect", description: "Design effect 1 + (M - 1) * icc" },
];

const PAIRING_FIELDS: Array<{
  key: keyof PairingDiagnostics;
  title: string;
  description: string;
}> = [
  { key: "s1_2", title: "Candidate scenario variance", description: "Sample variance of candidate scenario means" },
  { key: "s2_2", title: "Incumbent scenario variance", description: "Sample variance of incumbent scenario means" },
  { key: "rho", title: "Candidate / incumbent correlation", description: "Correlation between candidate and incumbent scenario means" },
  { key: "variance_ratio", title: "Paired to independent variance", description: "Ratio of paired variance to independent variance" },
  { key: "removed_pct", title: "Variance removed by pairing", description: "Percentage of variance removed by scenario pairing" },
];

function splitRows(split: VarianceSplit | null | undefined): Row[] | null {
  if (!split) return null;
  return SPLIT_FIELDS.map(({ key, title, description }) => ({
    title,
    name: key,
    description,
    value: split[key] as number | null,
  }));
}

function DiagnosticsList({ caption, rows }: { caption: string; rows: Row[] }) {
  return (
    <div className="text-sm">
      <div className="flex border-b border-border-default pb-1.5 text-[10px] font-semibold uppercase tracking-[0.075em] text-text-muted">
        <span className="flex-1">Parameter</span>
        <span>Value</span>
      </div>
      <dl aria-label={caption}>
        {rows.map((row) => (
          <div
            key={row.name}
            className="flex items-baseline justify-between gap-4 border-b border-border-hairline py-2 last:border-b-0"
          >
            <dt className="min-w-0">
              <span className="block text-xs font-medium text-text-primary" title={row.name}>
                {row.title}
              </span>
              <span className="block font-mono text-2xs text-text-muted" title={row.name}>
                {row.name}
              </span>
              <span className="block text-2xs text-text-muted">{row.description}</span>
            </dt>
            <dd className="shrink-0 font-mono font-semibold tabular-nums text-text-primary">
              {row.value === null || row.value === undefined ? (
                <UnknownValue />
              ) : (
                formatNumber(row.value)
              )}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function ReliabilityContent({ results }: { results: ResultsResponse }) {
  const rateNeeds = Object.entries(results.headline?.rate_needs ?? {});
  const diagnostics = results.diagnostics;
  const demandData = readDemand(results.demand);
  const violLimit =
    demandData.must.find(
      (m): m is MetricMustData => m.kind === "metric" && m.metric === "violation_rate"
    )?.max ?? null;

  const recommendedSplit = diagnostics?.recommended
    ? {
        race: splitRows(diagnostics.recommended.race),
        heldOut: splitRows(diagnostics.recommended.held_out),
      }
    : null;
  const incumbentSplit = diagnostics?.incumbent
    ? {
        race: splitRows(diagnostics.incumbent.race),
        heldOut: splitRows(diagnostics.incumbent.held_out),
      }
    : null;
  const pairingRows = diagnostics?.pairing
    ? PAIRING_FIELDS.map(({ key, title, description }) => ({
        title,
        name: key,
        description,
        value: diagnostics.pairing?.[key] ?? null,
      }))
    : null;

  const hasAnything =
    rateNeeds.length > 0 ||
    Boolean(results.safety) ||
    Boolean(recommendedSplit || incumbentSplit || pairingRows);

  if (!hasAnything) {
    return (
      <EmptyState
        icon={Activity}
        title="No reliability data in this result"
        description="The results file carries no rate needs, safety bound or diagnostics."
      />
    );
  }

  return (
    <div className="space-y-6">
      <Section
        title="Rate needs"
        description="Both scopes are drawn on the same axis; the deciding scope is marked."
      >
        {results.headline === null ? (
          <Panel className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
            <p className="text-sm text-text-muted">
              <UnknownValue reason={results.headline_note ?? "no held-out headline"} />
              <span className="ml-1.5">
                {results.headline_note ??
                  "The API gives no held-out headline for this run, so there are no rate needs to draw."}
              </span>
            </p>
          </Panel>
        ) : rateNeeds.length === 0 ? (
          <p className="text-sm text-text-muted">No rate needs specified in demand.</p>
        ) : (
          <div className="space-y-4">
            {rateNeeds.map(([name, need]) => (
              <Panel
                key={name}
                className="space-y-3 rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span title={name} className="text-sm font-semibold text-text-primary">
                    {metricLabel(name)}
                  </span>
                  <MustStatus status={need.status} />
                </div>
                <RateBoundEChart
                  name={name}
                  label={metricLabel(name)}
                  boundLabel={rateBoundLabel(name)}
                  limit={need.limit}
                  scenarioSet={need.scenario_set}
                  population={need.population}
                  decidingScope={need.deciding_scope}
                />
              </Panel>
            ))}
          </div>
        )}
      </Section>

      <Section title="Safety (violation) bound">
        <Panel className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
          {results.safety ? (
            <SafetyBound safety={results.safety} limit={violLimit} layout="chart" />
          ) : (
            <UnknownValue reason="no runs for a recommended or incumbent configuration" />
          )}
        </Panel>
      </Section>

      {results.selection_note && (
        <Section title="Selection optimism (indicative)">
          <SelectionOptimism note={results.selection_note} />
        </Section>
      )}

      <Section
        title="Variance decomposition"
        description="The API's diagnostics fields, labelled with the API's own descriptions."
      >
        <div className="grid gap-4 lg:grid-cols-2">
          {recommendedSplit && (
            <Panel className="space-y-3 rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
              <h3 className={SECTION_SUBHEADING_CLASS}>Recommended configuration</h3>
              {recommendedSplit.race && (
                <div className="space-y-1">
                  <h4 className={SECTION_MINOR_HEADING_CLASS}>Race scenarios</h4>
                  <DiagnosticsList
                    caption="Variance split across race scenarios for the recommended configuration"
                    rows={recommendedSplit.race}
                  />
                </div>
              )}
              {recommendedSplit.heldOut && (
                <div className="space-y-1">
                  <h4 className={SECTION_MINOR_HEADING_CLASS}>Held-out scenarios</h4>
                  <DiagnosticsList
                    caption="Variance split across held-out scenarios for the recommended configuration"
                    rows={recommendedSplit.heldOut}
                  />
                </div>
              )}
            </Panel>
          )}

          {incumbentSplit && (
            <Panel className="space-y-3 rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
              <h3 className={SECTION_SUBHEADING_CLASS}>Incumbent configuration</h3>
              {incumbentSplit.race && (
                <div className="space-y-1">
                  <h4 className={SECTION_MINOR_HEADING_CLASS}>Race scenarios</h4>
                  <DiagnosticsList
                    caption="Variance split across race scenarios for the incumbent configuration"
                    rows={incumbentSplit.race}
                  />
                </div>
              )}
              {incumbentSplit.heldOut && (
                <div className="space-y-1">
                  <h4 className={SECTION_MINOR_HEADING_CLASS}>Held-out scenarios</h4>
                  <DiagnosticsList
                    caption="Variance split across held-out scenarios for the incumbent configuration"
                    rows={incumbentSplit.heldOut}
                  />
                </div>
              )}
            </Panel>
          )}

          {pairingRows && (
            <Panel className="space-y-3 rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
              <h3 className={SECTION_SUBHEADING_CLASS}>Pairing</h3>
              <DiagnosticsList
                caption="Pairing analysis between recommended and incumbent"
                rows={pairingRows}
              />
            </Panel>
          )}
        </div>

        {!recommendedSplit && !incumbentSplit && !pairingRows && (
          <Panel className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
            <UnknownValue reason="The results file carries no diagnostics" />
          </Panel>
        )}
      </Section>
    </div>
  );
}

export function ReliabilityView() {
  useTitle("Stress & Reliability");
  const { data: results, error, refetch, isPending } = useResults();

  return (
    <section data-ready={results ? true : undefined} className="space-y-6">
      <header className="pb-1">
        <div className="mb-1.5 flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.12em] text-accent">
          <span className="inline-block h-0.5 w-[17px] bg-accent" aria-hidden="true" />
          <span>Reliability &amp; diagnostics</span>
        </div>
        <h1 className="text-[34px] font-semibold leading-[1.12] tracking-[-1.75px] text-text-primary xl:text-[38px]">
          Stress &amp; Reliability
        </h1>
        <p className="mt-1 text-sm text-text-muted">
          Two-scope statistical bounds, the safety bound and the variance split.
        </p>
      </header>

      <QueryBoundary
        pending={isPending && !results}
        error={error}
        onRetry={() => refetch()}
        skeleton={<LoadingState rows={10} />}
      >
        {results && <ReliabilityContent results={results} />}
      </QueryBoundary>
    </section>
  );
}

export default ReliabilityView;
