import React from "react";
import { useResults } from "../api/queries";
import { useTitle } from "../lib/useTitle";
import { readCompare, readDemand, type MetricMustData } from "../lib/recommendation";
import { RECOMMENDATION_WORDING, HELD_OUT_LABEL } from "../lib/wording";
import { VerdictBanner } from "../components/VerdictBanner";
import { Scorecard } from "../components/Scorecard";
import { HeldOutNeeds } from "../components/HeldOutNeeds";
import { HeadlineMetrics } from "../components/HeadlineMetrics";
import { SafetyBound } from "../components/SafetyBound";
import { JudgeRow } from "../components/JudgeRow";
import { ConfirmationDumbbell } from "../components/charts/ConfirmationDumbbell";
import { CheckDeltas } from "../components/charts/CheckDeltas";
import { UnknownValue } from "../components/honesty/UnknownValue";
import { RateNeeds } from "../components/honesty/RateNeeds";
import { Panel, Section } from "../components/ui/panel";
import { LoadingState } from "../components/ui/skeleton";
import { QueryBoundary } from "../components/ui/query-boundary";

export function ReleaseAssuranceView() {
  useTitle("Release Assurance");
  const { data: results, error, refetch, isPending } = useResults();

  const demandData = results ? readDemand(results.demand) : null;
  const violLimit =
    demandData?.must.find(
      (m): m is MetricMustData => m.kind === "metric" && m.metric === "violation_rate"
    )?.max ?? null;

  return (
    <section data-ready={results ? true : undefined} className="space-y-6">
      <header className="pb-1">
        <div className="mb-1.5 flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.12em] text-accent">
          <span className="inline-block h-0.5 w-[17px] bg-accent" aria-hidden="true" />
          <span>Confirmation &amp; gate</span>
        </div>
        <h1 className="text-[34px] font-semibold leading-[1.12] tracking-[-1.75px] text-text-primary xl:text-[38px]">
          Release Assurance
        </h1>
        <p className="mt-1 text-sm text-text-muted">
          The held-out confirmation that decides whether the candidate can ship.
        </p>
      </header>

      <QueryBoundary
        pending={isPending && !results}
        error={error}
        onRetry={() => refetch()}
        skeleton={<LoadingState rows={10} />}
      >
        {results && (
          <>
            <VerdictBanner results={results} />

            <Section
              title="Confirmation comparison"
              description={results.headline?.label ?? HELD_OUT_LABEL}
            >
              <ConfirmationDumbbell compare={results.confirmation?.compare} />
            </Section>

            <Section
              title="Confirmation scorecard"
              description="Table alternative for the comparison above."
            >
              {results.confirmation?.compare ? (
                <Scorecard compare={results.confirmation.compare} />
              ) : results.confirmation ? (
                <Panel className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
                  <p className="text-sm text-text-muted">
                    {RECOMMENDATION_WORDING.NO_CONFIRMATION_SCORECARD_PREFIX}
                    {results.confirmation.message}
                  </p>
                </Panel>
              ) : (
                <Panel className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
                  <p className="text-sm text-text-muted">
                    {RECOMMENDATION_WORDING.NO_CONFIRMATION_RUN}
                  </p>
                </Panel>
              )}
            </Section>

            <Section
              title="Check deltas"
              description={results.headline?.label ?? HELD_OUT_LABEL}
            >
              {results.confirmation?.compare ? (
                <CheckDeltas
                  rows={readCompare(results.confirmation.compare)?.checkDeltas ?? []}
                />
              ) : (
                <Panel className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
                  <p className="text-sm text-text-muted">
                    {RECOMMENDATION_WORDING.NO_CONFIRMATION_RUN}
                  </p>
                </Panel>
              )}
            </Section>

            {results.judge && (
              <Section
                title="Judge"
                description="The rules no machine check settles, graded by one judge."
              >
                <JudgeRow judge={results.judge} />
              </Section>
            )}

            <Section title="Held-out headline">
              {results.headline ? (
                <Panel className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
                  <HeadlineMetrics
                    headline={results.headline}
                    metricInfo={results.metrics ?? []}
                  />
                </Panel>
              ) : (
                <Panel className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
                  <p className="text-sm text-text-muted">
                    {results.headline_note ?? <UnknownValue reason="Headline unavailable" />}
                  </p>
                </Panel>
              )}
            </Section>

            {results.headline &&
              Object.keys(results.headline.rate_needs).length > 0 && (
                <Section
                  title="Rate needs"
                  description="Every bound is shown for both scopes; the deciding scope is marked."
                >
                  <Panel className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
                    <RateNeeds rateNeeds={results.headline.rate_needs} />
                  </Panel>
                </Section>
              )}

            <Section
              title="Held-out needs"
              description={RECOMMENDATION_WORDING.REPORT_ONLY}
            >
              {results.holdout_needs.length === 0 ? (
                <Panel className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
                  <p className="text-sm text-text-muted">No held-out needs recorded</p>
                </Panel>
              ) : (
                <HeldOutNeeds results={results} />
              )}
            </Section>

            <Section title="Safety (violation) bound">
              {results.safety ? (
                <SafetyBound safety={results.safety} limit={violLimit} layout="cards" />
              ) : (
                <Panel className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
                  <UnknownValue reason={RECOMMENDATION_WORDING.NO_RUNS_SAFETY} />
                </Panel>
              )}
            </Section>
          </>
        )}
      </QueryBoundary>
    </section>
  );
}

export default ReleaseAssuranceView;
