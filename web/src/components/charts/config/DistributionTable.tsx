import React from "react";
import type { components } from "../../../api/schema";
import { formatMoney, formatSeconds } from "../../../lib/format";
import { ScrollRegion } from "../../ui/scroll-region";
import { percentileLine } from "./builders";

type Distribution = components["schemas"]["Distribution"];
type Percentiles = components["schemas"]["Percentiles"];

interface Basis {
  key: string;
  label: string;
  percentiles: Percentiles | null;
  format: (value: number) => string;
}

/**
 * Chart B2 / B4 source: the latency and cost percentile strip of this
 * configuration's race runs, in the required "p50 · p90 · p95 · p99 (n=…)"
 * form, with the same numbers and min/max in a table.
 */
export function DistributionTable({ distribution }: { distribution: Distribution }) {
  const rows: Basis[] = [
    {
      key: "latency_s",
      label: "Latency",
      percentiles: distribution.latency_s,
      format: formatSeconds,
    },
    {
      key: "cost_usd",
      label: "Cost per run",
      percentiles: distribution.cost_usd,
      format: formatMoney,
    },
  ];

  return (
    <div data-chart="distribution" className="space-y-2">
      <ul className="space-y-1">
        {rows.map((row) => (
          <li key={row.key} data-basis={row.key} className="font-mono text-sm tabular-nums text-text-secondary">
            <span className="font-sans text-text-primary">{row.label}: </span>
            {percentileLine(row.percentiles, row.format)}
          </li>
        ))}
      </ul>

      <ScrollRegion label="Latency and cost percentiles table">
        <table className="min-w-[540px] border-collapse text-left text-sm">
          <caption className="sr-only">
            Latency and cost percentiles of this configuration's race runs
          </caption>
        <thead>
          <tr className="border-b border-border-default text-text-muted">
            <th scope="col" className="py-1.5 pr-4 font-medium">Basis</th>
            <th scope="col" className="py-1.5 px-4 font-medium">Min</th>
            <th scope="col" className="py-1.5 px-4 font-medium">p50</th>
            <th scope="col" className="py-1.5 px-4 font-medium">p90</th>
            <th scope="col" className="py-1.5 px-4 font-medium">p95</th>
            <th scope="col" className="py-1.5 px-4 font-medium">p99</th>
            <th scope="col" className="py-1.5 px-4 font-medium">Max</th>
            <th scope="col" className="py-1.5 pl-4 font-medium">n</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border-hairline font-mono tabular-nums">
          {rows.map((row) => (
            <tr key={row.key}>
              <th scope="row" className="py-1.5 pr-4 font-sans font-normal text-text-primary">
                {row.label}
              </th>
              {row.percentiles ? (
                <>
                  <td className="py-1.5 px-4 text-text-secondary">{row.format(row.percentiles.min)}</td>
                  <td className="py-1.5 px-4 text-text-secondary">{row.format(row.percentiles.p50)}</td>
                  <td className="py-1.5 px-4 text-text-secondary">{row.format(row.percentiles.p90)}</td>
                  <td className="py-1.5 px-4 text-text-secondary">{row.format(row.percentiles.p95)}</td>
                  <td className="py-1.5 px-4 text-text-secondary">{row.format(row.percentiles.p99)}</td>
                  <td className="py-1.5 px-4 text-text-secondary">{row.format(row.percentiles.max)}</td>
                  <td className="py-1.5 pl-4 text-text-secondary">{row.percentiles.n}</td>
                </>
              ) : (
                <td colSpan={7} className="py-1.5 px-4 italic text-text-muted">
                  unknown: no race run with a usable value
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      </ScrollRegion>
    </div>
  );
}
