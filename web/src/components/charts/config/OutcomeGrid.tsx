import React from "react";
import type { components } from "../../../api/schema";
import { cn } from "../../../lib/cn";
import { ScrollRegion } from "../../ui/scroll-region";
import { Badge } from "../../ui/badge";
import { SearchEstimate } from "../../honesty/SearchEstimate";
import {
  NOT_RUN_TOOLTIP,
  OUTCOME_GLYPH,
  outcomeDetail,
  outcomeGroups,
  outcomeKind,
  type OutcomeGroup,
  type OutcomeKind,
} from "./builders";

type RecordView = components["schemas"]["RecordView"];

const CELL_CLASS: Record<OutcomeKind, string> = {
  success: "bg-status-met-bg text-status-met-text border-status-met-border",
  failure: "bg-status-failed-bg text-status-failed-text border-status-failed-border",
  violation:
    "bg-identity-incumbent-bg text-identity-incumbent-text border-identity-incumbent-border",
  error:
    "bg-status-provisional-bg text-status-provisional-text border-status-provisional-border",
};

const CELL_LABEL: Record<OutcomeKind, string> = {
  success: "pass",
  failure: "check failure",
  violation: "policy violation",
  error: "runner error",
};

const GROUP_TITLE: Record<"race" | "held_out" | "none", string> = {
  race: "Race scenarios, by seed",
  held_out: "Held-out scenarios, by seed",
  none: "Scenarios without a phase in the inputs",
};

const CAPTION_PHASE: Record<"race" | "held_out" | "none", string> = {
  race: "race scenarios",
  held_out: "held-out scenarios",
  none: "scenarios outside the inputs' lists",
};

const PHASE_NOUN: Record<"race" | "held_out" | "none", string> = {
  race: "race",
  held_out: "held-out",
  none: "unlisted",
};

function groupKey(group: OutcomeGroup): "race" | "held_out" | "none" {
  return group.phase ?? "none";
}

/**
 * Chart A8a: scenario × seed run matrix for one configuration, split by the
 * phase the inputs' scenario lists give. Every filled cell is one API run
 * record, dual coded (glyph + colour); an empty cell means the complete run
 * list has no such run and says "not run". "unknown" is reserved for a run
 * whose own field is null, which the record schema does not allow here.
 */
export function OutcomeGrid({
  runs,
  race,
  heldOut,
}: {
  runs: RecordView[];
  race: string[];
  heldOut: string[];
}) {
  if (runs.length === 0) {
    return <p className="text-sm text-text-muted">No runs recorded for this configuration.</p>;
  }

  const groups = outcomeGroups(runs, race, heldOut);

  return (
    <div className="space-y-5">
      {groups.map((group) => {
        const key = groupKey(group);
        // A presence check, not a count: no number is derived in the browser.
        const hasAnyRun = group.rows.some((row) => row.cells.some(Boolean));
        return (
          <div key={key} className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm font-semibold text-text-primary">{GROUP_TITLE[key]}</h3>
              {key === "race" && <SearchEstimate />}
              {key === "held_out" && <Badge variant="info">held-out</Badge>}
            </div>

            {!hasAnyRun ? (
              <p data-phase-not-run={key} className="text-sm italic text-text-muted">
                {`not run: no ${PHASE_NOUN[key]} run records in the results file.`}
              </p>
            ) : (
              <ScrollRegion label={`${GROUP_TITLE[key]} outcome grid`}>
                <table
                  data-chart="outcome-grid"
                  data-phase={key}
                  className="border-collapse text-left text-xs"
                >
                  <caption className="sr-only">
                    {`Scenario and seed outcomes, ${CAPTION_PHASE[key]}, from this configuration's run records`}
                  </caption>
                  <thead>
                    <tr className="border-b border-border-default text-text-muted">
                      <th scope="col" className="py-1.5 pr-4 font-medium">
                        Scenario
                      </th>
                      {group.seeds.map((seed) => (
                        <th key={seed} scope="col" className="px-2 py-1.5 text-center font-medium">
                          Seed {seed}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border-hairline">
                    {group.rows.map((row) => (
                      <tr key={row.scenario}>
                        <th
                          scope="row"
                          className="py-1 pr-4 font-mono font-normal text-text-primary"
                        >
                          {row.scenario}
                        </th>
                        {row.cells.map((run, index) => {
                          const seed = group.seeds[index];
                          if (!run) {
                            return (
                              <td
                                key={seed}
                                data-not-run="true"
                                title={NOT_RUN_TOOLTIP}
                                aria-label={`${row.scenario}, seed ${seed}: not run. ${NOT_RUN_TOOLTIP}`}
                                className="border border-border-hairline px-2 py-1 text-center text-2xs italic text-text-muted"
                              >
                                not run
                              </td>
                            );
                          }
                          const kind = outcomeKind(run);
                          return (
                            <td
                              key={seed}
                              data-kind={kind}
                              className={cn(
                                "border px-2 py-1 text-center font-mono text-sm font-semibold",
                                CELL_CLASS[kind]
                              )}
                            >
                              <span aria-hidden="true">{OUTCOME_GLYPH[kind]}</span>
                              <span className="sr-only">
                                {`${row.scenario}, seed ${run.seed}: ${CELL_LABEL[kind]}. ${outcomeDetail(run)}`}
                              </span>
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </ScrollRegion>
            )}
          </div>
        );
      })}

      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-2xs text-text-muted">
        <span>✓ pass</span>
        <span>✗ check failure</span>
        <span>⚠ policy violation</span>
        <span>⚡ runner error</span>
        <span>{`not run: ${NOT_RUN_TOOLTIP}`}</span>
      </p>
    </div>
  );
}
