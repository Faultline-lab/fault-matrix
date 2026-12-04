import React from "react";
import { readCompare } from "../lib/recommendation";
import {
  formatComparisonBudget,
  formatComparisonChange,
  formatComparisonInterval,
  formatComparisonValue,
} from "../lib/comparison";
import { UnknownValue } from "./honesty/UnknownValue";
import { ScrollRegion } from "./ui/scroll-region";
import { cn } from "../lib/cn";

export interface ScorecardProps {
  compare?: unknown;
  className?: string;
}

function resultPillClass(label: string): string {
  const upper = label.toUpperCase();
  if (upper === "BETTER") {
    return "bg-status-met-bg text-status-met-text border-status-met-border";
  }
  if (upper === "WORSE") {
    return "bg-status-failed-bg text-status-failed-text border-status-failed-border";
  }
  if (upper === "INCONCLUSIVE") {
    return "bg-status-provisional-bg text-status-provisional-text border-status-provisional-border";
  }
  return "bg-surface-raised text-text-secondary border-border-hairline";
}

/**
 * Confirmation scorecard table displaying:
 * - dimension
 * - incumbent (baseline)
 * - candidate
 * - change with interval ("delta [lo, hi]")
 * - budget
 * - result (the label as text)
 *
 * Every number is printed in the dimension's own faultgate unit. Missing cells
 * are rendered as <UnknownValue>. Rows are rendered in the compare dict's order.
 */
export function Scorecard({ compare, className }: ScorecardProps) {
  const data = readCompare(compare);
  const dimensions = data?.dimensions ?? [];

  return (
    <div
      className={cn(
        "overflow-hidden rounded-[10px] border border-border-hairline bg-surface shadow-xs",
        className
      )}
    >
      <ScrollRegion label="Confirmation scorecard table">
        <table className="w-full min-w-[720px] border-collapse text-left text-xs">
          <caption className="sr-only">Confirmation scorecard</caption>
          <thead>
            <tr className="bg-surface-raised text-[9px] font-semibold uppercase tracking-[0.075em] text-text-muted">
              <th
                scope="col"
                className="sticky left-0 z-[1] bg-surface-raised py-2 pl-5 pr-4"
              >
                Dimension
              </th>
              <th scope="col" className="py-2 px-4">
                Incumbent (baseline)
              </th>
              <th scope="col" className="py-2 px-4">
                Candidate
              </th>
              <th scope="col" className="py-2 px-4">
                Change with interval
              </th>
              <th scope="col" className="py-2 px-4">
                Budget
              </th>
              <th scope="col" className="py-2 pl-4 pr-5">
                Result
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border-hairline font-mono tabular-nums">
            {dimensions.length === 0 ? (
              <tr>
                <td colSpan={6} className="py-4 text-center font-sans">
                  <UnknownValue reason="No scorecard dimensions available" />
                </td>
              </tr>
            ) : (
              dimensions.map((dim) => {
                let changeCell: React.ReactNode = <UnknownValue />;
                if (dim.delta !== null) {
                  const interval = formatComparisonInterval(dim.name, dim.ci, dim.note);
                  changeCell = `${formatComparisonChange(dim.name, dim.delta, dim.note)}${
                    interval ? ` ${interval}` : ""
                  }`;
                }

                return (
                  <tr key={dim.name} className="group h-[44px] hover:bg-surface-raised">
                    <th
                      scope="row"
                      className="sticky left-0 z-[1] bg-surface py-1.5 pl-5 pr-4 font-sans text-xs font-semibold text-text-primary group-hover:bg-surface-raised"
                    >
                      {dim.name}
                      {dim.note && (
                        <span className="block text-2xs font-normal text-text-muted">
                          {dim.note}
                        </span>
                      )}
                    </th>
                    <td className="py-1.5 px-4 whitespace-nowrap text-text-secondary">
                      {dim.baseline !== null ? (
                        formatComparisonValue(dim.name, dim.baseline, dim.unit)
                      ) : (
                        <UnknownValue />
                      )}
                    </td>
                    <td className="py-1.5 px-4 whitespace-nowrap text-text-secondary">
                      {dim.candidate !== null ? (
                        formatComparisonValue(dim.name, dim.candidate, dim.unit)
                      ) : (
                        <UnknownValue />
                      )}
                    </td>
                    <td className="py-1.5 px-4 whitespace-nowrap text-text-secondary">
                      {changeCell}
                    </td>
                    <td className="py-1.5 px-4 whitespace-nowrap text-text-secondary">
                      {dim.budget !== null ? (
                        formatComparisonBudget(dim.name, dim.budget)
                      ) : (
                        <UnknownValue />
                      )}
                    </td>
                    <td className="py-1.5 pl-4 pr-5 font-sans text-text-primary">
                      {dim.label ? (
                        <span
                          className={cn(
                            "inline-flex items-center rounded-full border px-2 py-0.5 text-[9px] font-bold tracking-[0.055em] leading-[15px] whitespace-nowrap",
                            resultPillClass(dim.label)
                          )}
                        >
                          {dim.label}
                        </span>
                      ) : (
                        <UnknownValue />
                      )}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </ScrollRegion>
    </div>
  );
}
