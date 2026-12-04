import React from "react";
import { Link } from "react-router";
import { formatCount, formatInterval, formatMetric } from "../../lib/format";
import { metricLabel } from "../../lib/labels";
import { getProvisionalText } from "../../lib/wording";
import { Stack } from "../Stack";
import { MustStatus } from "../honesty/MustStatus";
import { UnknownValue } from "../honesty/UnknownValue";
import { CopyButton } from "../ui/copy-button";
import { KpiStrip, KpiTile } from "../ui/KpiStrip";
import { Section } from "../ui/panel";
import { ScrollRegion } from "../ui/scroll-region";
import { RankMovementSection } from "./RankMovement";
import type { ResultsResponse } from "../../api/queries";
import type {
  LeaderboardItem,
  RankResponse,
} from "../../api/whatIfQueries";
import type { components } from "../../api/schema";
import { WHAT_IF_COMMAND, WHAT_IF_LABEL } from "./text";

type MetricInfo = components["schemas"]["MetricInfo"];
type MetricValue = components["schemas"]["MetricValue"];

export interface RankResultProps {
  result: RankResponse;
  /** The stored results document: stored top stack, metric metadata, factors. */
  results: ResultsResponse;
  /** The stored leaderboard row of the stored top stack, when the API lists it. */
  storedRow: LeaderboardItem | null;
  /** Stored rank of every listed configuration id, or null when that list did not load. */
  storedRanks: ReadonlyMap<string, number> | null;
  /** The stored recommendation's sentence, from recommendation.ts. */
  storedSentence: string;
  factors: string[];
}

/** One API metric value with its point estimate and interval, never a derived number. */
function MetricCell({
  value,
  info,
}: {
  value: MetricValue | undefined;
  info: MetricInfo;
}) {
  if (!value) {
    return (
      <UnknownValue reason="the leaderboard row does not carry this metric" />
    );
  }
  return (
    <>
      <span className="font-mono tabular-nums">
        {formatInterval(value.value, value.interval, (x) => formatMetric(x, info))}
      </span>
      {value.scope_label && (
        <span className="block text-2xs text-text-muted">{value.scope_label}</span>
      )}
    </>
  );
}

function ConfigLink({ id }: { id: string }) {
  return (
    <Link
      to={`/config/${encodeURIComponent(id)}`}
      className="font-mono text-xs font-medium text-accent hover:underline"
    >
      {id}
    </Link>
  );
}

export function RankResult({
  result,
  results,
  storedRow,
  storedRanks,
  storedSentence,
  factors,
}: RankResultProps) {
  const storedTop = results.recommendation ?? null;
  const newRow = result.candidate
    ? result.leaderboard.find((row) => row.config_id === result.candidate) ?? null
    : null;
  const topChanged =
    result.candidate !== null && result.candidate !== storedTop?.config_id;
  const card = "rounded-[10px] border border-border-hairline bg-surface p-4 shadow-xs";

  return (
    <div className="space-y-4">
      <p
        role="status"
        className="rounded-[10px] border border-status-provisional-border bg-status-provisional-bg px-4 py-2.5 text-xs font-medium text-status-provisional-text"
      >
        {WHAT_IF_LABEL}
      </p>

      <KpiStrip
        columns={5}
        eyebrow="Re-ranked"
        context={result.candidate ?? "no candidate named"}
      >
        <KpiTile
          label="Rows re-ranked"
          value={result.leaderboard.length}
          caption="counted from the re-rank's leaderboard"
        />
        <KpiTile
          label="Musts awaiting runs"
          value={Object.keys(result.runs_needed).length}
          caption="counted from the API's runs-needed entries"
        />
        <KpiTile
          label="Race again"
          value={result.race_again.length}
          caption="counted from the API's race-again list"
        />
        <KpiTile
          label="Warnings"
          value={result.warnings.length}
          caption="counted from the API's warning list"
        />
        <KpiTile
          label="Stored top stack"
          value={storedTop?.config_id ?? "not named"}
          caption="unchanged by this re-rank"
        />
      </KpiStrip>

      <Section title="Top stack" className={card}>
        <div className="grid gap-4 md:grid-cols-2">
          <div className="min-w-0 rounded-md border border-border-hairline bg-surface p-4">
            <h3 className="mb-2 text-sm font-semibold text-text-primary">
              Stored top stack
            </h3>
            {storedTop ? (
              <div className="space-y-2">
                {storedTop.config_id ? (
                  <ConfigLink id={storedTop.config_id} />
                ) : (
                  <UnknownValue reason="the results file names no stored configuration id" />
                )}
                <Stack options={storedTop.options} factors={factors} className="flex" />
                {storedSentence && (
                  <p className="text-xs text-text-secondary">{storedSentence}</p>
                )}
              </div>
            ) : (
              <UnknownValue reason="the results file names no stored recommendation" />
            )}
          </div>

          <div className="min-w-0 rounded-md border border-border-hairline bg-surface p-4">
            <h3 className="mb-2 text-sm font-semibold text-text-primary">
              New top stack
            </h3>
            {result.candidate ? (
              <div className="space-y-2">
                <ConfigLink id={result.candidate} />
                <Stack options={newRow?.options ?? null} factors={factors} className="flex" />
              </div>
            ) : (
              <UnknownValue reason="the re-rank named no candidate" />
            )}
            <p className="mt-3 text-xs text-text-secondary">
              Outcome:{" "}
              <span className="font-semibold text-text-primary">
                {result.outcome}
              </span>
            </p>
          </div>
        </div>

        {result.runner_up && (
          <div className="space-y-2 border-t border-border-hairline pt-3">
            <h3 className="text-sm font-semibold text-text-primary">
              Runner-up stack
            </h3>
            <ConfigLink id={result.runner_up.config_id} />
            <Stack options={result.runner_up.options} factors={factors} className="flex" />
          </div>
        )}
      </Section>

      {topChanged && (
        <Section
          title="Leaderboard metrics"
          description="Both stacks' leaderboard values, exactly as the API returned them."
          className={card}
        >
          <ScrollRegion label="Leaderboard metrics of the stored and re-ranked top stacks">
            <table className="w-full text-left text-xs">
              <caption className="sr-only">
                Leaderboard metrics of the stored and re-ranked top stacks
              </caption>
              <thead className="bg-surface-raised text-text-muted">
                <tr>
                  <th scope="col" className="px-3 py-2 text-2xs font-semibold uppercase tracking-wider">
                    Metric
                  </th>
                  <th scope="col" className="px-3 py-2 text-right text-2xs font-semibold uppercase tracking-wider">
                    Stored top stack
                  </th>
                  <th scope="col" className="px-3 py-2 text-right text-2xs font-semibold uppercase tracking-wider">
                    New top stack
                  </th>
                </tr>
              </thead>
              <tbody>
                {(results.metrics ?? []).map((info) => (
                  <tr key={info.name} className="border-t border-border-hairline">
                    <th scope="row" className="h-10 px-3 font-normal text-text-primary">
                      <span title={info.name}>{metricLabel(info.name)}</span>
                    </th>
                    <td className="h-10 px-3 text-right align-top">
                      <MetricCell value={storedRow?.metrics?.[info.name]} info={info} />
                    </td>
                    <td className="h-10 px-3 text-right align-top">
                      <MetricCell value={newRow?.metrics?.[info.name]} info={info} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </ScrollRegion>
        </Section>
      )}

      <Section title="What changed in rank" className={card}>
        {result.leaderboard.length === 0 ? (
          <p className="text-sm text-text-muted">
            The re-rank returned no leaderboard rows.
          </p>
        ) : (
          <>
            <ScrollRegion label="What changed in rank">
              <table className="w-full text-left text-xs">
                <caption className="sr-only">What changed in rank</caption>
                <thead className="bg-surface-raised text-text-muted">
                  <tr>
                    <th scope="col" className="px-3 py-2 text-2xs font-semibold uppercase tracking-wider">
                      Configuration
                    </th>
                    <th scope="col" className="px-3 py-2 text-2xs font-semibold uppercase tracking-wider">
                      Stack
                    </th>
                    <th scope="col" className="px-3 py-2 text-right text-2xs font-semibold uppercase tracking-wider">
                      New rank
                    </th>
                    <th scope="col" className="px-3 py-2 text-right text-2xs font-semibold uppercase tracking-wider">
                      Stored rank
                    </th>
                    <th scope="col" className="px-3 py-2 text-2xs font-semibold uppercase tracking-wider">
                      Must statuses
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {result.leaderboard.slice(0, 20).map((row) => (
                    <tr
                      key={row.config_id}
                      className="border-t border-border-hairline hover:bg-surface-raised"
                    >
                      <td className="h-11 px-3">
                        <ConfigLink id={row.config_id} />
                      </td>
                      <td className="h-11 px-3">
                        <Stack options={row.options} factors={factors} />
                      </td>
                      <td className="h-11 px-3 text-right font-mono font-medium tabular-nums text-text-primary">
                        {row.rank}
                      </td>
                      <td className="h-11 px-3 text-right font-mono tabular-nums text-text-secondary">
                        {storedRanks === null ? (
                          <UnknownValue reason="the stored leaderboard did not load" />
                        ) : (
                          storedRanks.get(row.config_id) ?? "not ranked before"
                        )}
                      </td>
                      <td className="h-11 px-3">
                        <div className="flex flex-wrap gap-1">
                          {row.musts.map((m) => (
                            <MustStatus
                              key={m.must}
                              status={m.status}
                              note={m.note}
                            />
                          ))}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </ScrollRegion>
            <p className="text-2xs text-text-muted">
              {`Showing the first 20 of ${result.leaderboard.length} rows.`}
            </p>
          </>
        )}
      </Section>

      <Section title="Rank movement" className={card}>
        <RankMovementSection
          rows={result.leaderboard}
          storedRanks={storedRanks}
        />
      </Section>

      <Section title="Runs still needed" className={card}>
        {Object.keys(result.runs_needed).length === 0 ? (
          <p className="text-sm text-text-muted">No must is waiting for more runs.</p>
        ) : (
          <ScrollRegion label="Runs still needed">
            <table className="w-full max-w-md text-left text-xs">
              <caption className="sr-only">Runs still needed</caption>
              <thead className="bg-surface-raised text-text-muted">
                <tr>
                  <th scope="col" className="px-3 py-2 text-2xs font-semibold uppercase tracking-wider">
                    Need
                  </th>
                  <th scope="col" className="px-3 py-2 text-right text-2xs font-semibold uppercase tracking-wider">
                    Runs needed
                  </th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(result.runs_needed).map(([need, val]) => (
                  <tr key={need} className="border-t border-border-hairline">
                    <th scope="row" className="h-10 px-3 text-left font-normal text-text-primary">
                      {need}
                    </th>
                    <td className="h-10 px-3 text-right font-mono tabular-nums text-text-secondary">
                      {typeof val === "number" ? formatCount(val) : String(val)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </ScrollRegion>
        )}
      </Section>

      <Section title="Re-run with this demand" className={card}>
        <div className="flex flex-wrap items-start gap-2">
          <pre className="min-w-0 flex-1 overflow-x-auto rounded-sm border border-border-hairline bg-surface-raised p-2.5 text-xs">
            <code>{WHAT_IF_COMMAND}</code>
          </pre>
          <CopyButton text={WHAT_IF_COMMAND} />
        </div>
      </Section>

      {result.provisional && (
        <Section title="Provisional" className={card}>
          <div
            role="region"
            aria-label="Provisional status"
            className="space-y-3 rounded-md border border-status-provisional-border bg-status-provisional-bg p-4 text-xs text-status-provisional-text"
          >
            <p className="font-semibold">
              {getProvisionalText(result.provisional_reason)}
            </p>
            {result.search_provisional && (
              <p>The stored search was itself provisional.</p>
            )}
            {result.race_again.length > 0 && (
              <div>
                <h3 className="mb-1 text-xs font-semibold">
                  Configurations to race again
                </h3>
                <ul className="list-disc space-y-1 pl-5">
                  {result.race_again.map((item) => (
                    <li key={item.config_id}>
                      <ConfigLink id={item.config_id} />: {item.reason}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </Section>
      )}

      <Section title="Configurations the new fact musts would allow" className={card}>
        {result.newly_allowed.length > 0 ? (
          <ul className="list-disc space-y-1 pl-5 text-sm">
            {result.newly_allowed.map((id) => (
              <li key={id}>
                <ConfigLink id={id} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-text-muted">None.</p>
        )}
      </Section>

      {result.warnings.length > 0 && (
        <Section title="Warnings" className={card}>
          <ul className="list-disc space-y-1 pl-5 text-sm text-status-provisional-text">
            {result.warnings.map((warning, index) => (
              <li key={index}>{warning}</li>
            ))}
          </ul>
        </Section>
      )}
    </div>
  );
}
