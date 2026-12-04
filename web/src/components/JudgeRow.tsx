import React from "react";
import type { ResultsResponse } from "../api/queries";
import {
  formatCount,
  formatInterval,
  formatMoney,
  formatNumber,
  formatRate,
} from "../lib/format";
import { UnknownValue } from "./honesty/UnknownValue";
import { Panel } from "./ui/panel";
import { ScrollRegion } from "./ui/scroll-region";
import { cn } from "../lib/cn";

type Judge = NonNullable<ResultsResponse["judge"]>;

export interface JudgeRowProps {
  judge: Judge;
  className?: string;
}

function Count({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-[10px] font-semibold uppercase tracking-[0.075em] text-text-muted">
        {label}
      </dt>
      <dd className="mt-0.5 font-mono text-sm font-semibold tabular-nums text-text-primary">
        {children}
      </dd>
    </div>
  );
}

/**
 * The judge row of Release Assurance: who graded the run, the one judge's counts
 * and rates, its cost beside the agent cost, the pass rate per judged rule, the
 * fairness warnings and the honest limit. Every number is the API's own; nothing
 * here is derived, sorted or counted in the browser.
 */
export function JudgeRow({ judge, className }: JudgeRowProps) {
  const rules = Object.entries(judge.rules);

  return (
    <Panel
      className={cn(
        "space-y-4 rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs",
        className
      )}
    >
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-sm">
        <span className="font-semibold text-text-primary">{judge.model}</span>
        <span className="text-text-muted">at {judge.host}</span>
        <span aria-hidden="true" className="text-text-muted">
          ·
        </span>
        <span className="text-text-muted">{formatCount(judge.repeats)} repeats</span>
      </div>

      <dl className="grid grid-cols-2 gap-x-6 gap-y-3 border-t border-border-hairline pt-3 sm:grid-cols-4">
        <Count label="Judged answers">{formatCount(judge.answers)}</Count>
        <Count label="Splits">
          {formatCount(judge.splits)}{" "}
          <span className="font-normal text-text-muted">{formatRate(judge.split_rate)}</span>
        </Count>
        <Count label="CANNOT_JUDGE">
          {formatCount(judge.cannot)}{" "}
          <span className="font-normal text-text-muted">{formatRate(judge.cannot_rate)}</span>
        </Count>
        <Count label="Judge errors">
          {formatCount(judge.errors)}{" "}
          <span className="font-normal text-text-muted">{formatRate(judge.error_rate)}</span>
        </Count>
        <Count label="Judge cost">
          {judge.cost_usd === null ? (
            <UnknownValue reason="the judge model has no catalogue price" />
          ) : (
            formatMoney(judge.cost_usd)
          )}
        </Count>
        <Count label="Agent cost">
          {judge.agent_cost_usd === null ? (
            <UnknownValue reason="no run in this file reports a cost" />
          ) : (
            formatMoney(judge.agent_cost_usd)
          )}
        </Count>
        {judge.calibrated ? (
          <>
            <Count label="Agreement">
              {judge.agreement === null ? (
                <UnknownValue reason="no usable human grades" />
              ) : (
                formatRate(judge.agreement)
              )}
            </Count>
            <Count label="Kappa">
              {judge.kappa === null ? (
                <UnknownValue reason="κ not computable" />
              ) : (
                formatInterval(judge.kappa, judge.kappa_ci, formatNumber)
              )}
            </Count>
          </>
        ) : (
          <Count label="Calibration">not calibrated</Count>
        )}
      </dl>

      {rules.length > 0 && (
        <ScrollRegion
          label="Judge pass rate per judged rule"
          className="rounded-lg border border-border-hairline"
        >
          <table className="w-full min-w-[480px] border-collapse text-left text-xs">
            <caption className="sr-only">Judge pass rate per judged rule</caption>
            <thead>
              <tr className="bg-surface-raised text-[9px] font-semibold uppercase tracking-[0.075em] text-text-muted">
                <th scope="col" className="py-2 pl-4 pr-4">
                  Judged rule
                </th>
                <th scope="col" className="py-2 px-4">
                  Pass rate
                </th>
                <th scope="col" className="py-2 px-4">
                  Passed
                </th>
                <th scope="col" className="py-2 pl-4 pr-4">
                  Judged
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-hairline">
              {rules.map(([ruleId, rule]) => (
                <tr key={ruleId} className="h-[44px] hover:bg-surface-raised">
                  <th
                    scope="row"
                    className="py-1.5 pl-4 pr-4 font-mono text-xs font-medium text-text-primary"
                  >
                    {ruleId}
                  </th>
                  <td className="py-1.5 px-4 font-mono tabular-nums text-text-secondary">
                    {rule.pass_rate === null ? (
                      <UnknownValue reason="nothing was judged for this rule" />
                    ) : (
                      formatRate(rule.pass_rate)
                    )}
                  </td>
                  <td className="py-1.5 px-4 font-mono tabular-nums text-text-secondary">
                    {formatCount(rule.passed)}
                  </td>
                  <td className="py-1.5 pl-4 pr-4 font-mono tabular-nums text-text-secondary">
                    {formatCount(rule.judged)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </ScrollRegion>
      )}

      {!judge.allow_ship && (
        <p className="rounded-md border border-status-provisional-border bg-status-provisional-bg px-3 py-2 text-xs font-medium text-status-provisional-text">
          SHIP is capped at REVIEW: {judge.ship_cap_reason}
        </p>
      )}

      {judge.vendor_warnings.length > 0 && (
        <ul className="space-y-1 text-xs text-status-provisional-text">
          {judge.vendor_warnings.map((warning, index) => (
            <li key={`${index}-${warning}`}>{warning}</li>
          ))}
        </ul>
      )}

      <p className="border-t border-border-hairline pt-2.5 text-xs italic text-text-muted">
        {judge.honest_limit}
      </p>
    </Panel>
  );
}
