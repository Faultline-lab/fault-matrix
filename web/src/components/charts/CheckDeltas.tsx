import React from "react";
import type { CheckDelta } from "../../lib/recommendation";
import { formatRate } from "../../lib/format";
import { formatSignedPoints } from "../../lib/comparison";
import { ScrollRegion } from "../ui/scroll-region";

function deltaText(delta: number | null): string {
  return delta === null ? "unknown" : `${formatSignedPoints(delta)} pp`;
}

/**
 * Chart A9: the faultgate check-delta matrix. Rows follow the compare dict's
 * order; `delta` is candidate rate minus baseline rate (a percentage-point
 * change, faultgate/compare.py check_deltas). The sign is always printed and
 * the text is neutral: the API gives no better/worse label here.
 */
export function CheckDeltas({ rows }: { rows: CheckDelta[] }) {
  if (rows.length === 0) {
    return <p className="text-sm text-text-muted">No check deltas in this result.</p>;
  }

  const summary = `Faultgate check deltas. ${rows
    .map(
      (row) =>
        `${row.name}: baseline ${row.baseline === null ? "unknown" : formatRate(row.baseline)}, candidate ${
          row.candidate === null ? "unknown" : formatRate(row.candidate)
        }, change ${deltaText(row.delta)}.`
    )
    .join(" ")}`;

  return (
    <div className="overflow-hidden rounded-[10px] border border-border-hairline bg-surface shadow-xs">
      <ScrollRegion label="Faultgate check deltas table">
        <p className="sr-only">{summary}</p>
        <table data-chart="check-deltas" className="w-full min-w-[560px] border-collapse text-left text-xs">
          <caption className="sr-only">Faultgate check deltas</caption>
          <thead>
            <tr className="bg-surface-raised text-[9px] font-semibold uppercase tracking-[0.075em] text-text-muted">
              <th
                scope="col"
                className="sticky left-0 z-[1] bg-surface-raised py-2 pl-5 pr-4"
              >
                Faultgate check
              </th>
              <th scope="col" className="py-2 px-4">Baseline rate</th>
              <th scope="col" className="py-2 px-4">Candidate rate</th>
              <th scope="col" className="py-2 pl-4 pr-5">Change</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border-hairline font-mono tabular-nums">
            {rows.map((row) => (
              <tr
                key={row.name}
                data-check={row.name}
                data-baseline={row.baseline === null ? "" : String(row.baseline)}
                data-candidate={row.candidate === null ? "" : String(row.candidate)}
                data-delta={row.delta === null ? "" : String(row.delta)}
                className="group h-[44px] hover:bg-surface-raised"
              >
                <th
                  scope="row"
                  className="sticky left-0 z-[1] bg-surface py-1.5 pl-5 pr-4 font-sans text-xs font-semibold text-text-primary group-hover:bg-surface-raised"
                >
                  {row.name}
                </th>
                <td className="py-1.5 px-4 text-text-secondary">
                  {row.baseline === null ? "unknown" : formatRate(row.baseline)}
                </td>
                <td className="py-1.5 px-4 text-text-secondary">
                  {row.candidate === null ? "unknown" : formatRate(row.candidate)}
                </td>
                <td className="py-1.5 pl-4 pr-5 text-text-secondary">
                  {deltaText(row.delta)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </ScrollRegion>
    </div>
  );
}
