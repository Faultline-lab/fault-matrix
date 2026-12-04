import React from "react";
import { Link } from "react-router";
import type { TradeoffItem } from "../../../api/tradeoffQueries";
import type { MetricInfo } from "../../../lib/format";
import { metricLabel } from "../../../lib/labels";
import { IntervalValue } from "../../honesty/IntervalValue";
import { Stack } from "../../Stack";
import { StatusBadge } from "../../ui/badge";
import { EmptyState } from "../../ui/empty-state";
import { ScrollRegion } from "../../ui/scroll-region";
import { Pager } from "../../Pager";

export interface TradeoffTableProps {
  /** The items on this page: a slice of the /api/tradeoff array, in its order. */
  items: TradeoffItem[];
  total: number;
  xName: string;
  yName: string;
  xInfo?: MetricInfo | null;
  yInfo?: MetricInfo | null;
  factors: string[];
  offset: number;
  limit: number;
  onOffsetChange: (offset: number) => void;
}

const HEAD_CLASS =
  "sticky top-0 z-10 whitespace-nowrap bg-surface-raised px-3 py-2 text-2xs font-semibold uppercase tracking-wider text-text-muted";

/**
 * The table alternative: one page sliced from the /api/tradeoff array in the
 * API's order. No second endpoint and no local sort or rank.
 */
export function TradeoffTable({
  items,
  total,
  xName,
  yName,
  xInfo,
  yInfo,
  factors,
  offset,
  limit,
  onOffsetChange,
}: TradeoffTableProps) {
  if (items.length === 0) {
    return (
      <div>
        <EmptyState title="No configurations in the trade-off space." />
        <Pager
          total={total}
          offset={offset}
          limit={limit}
          onOffsetChange={onOffsetChange}
          label="Trade-offs table pagination"
        />
      </div>
    );
  }

  return (
    <div>
      <ScrollRegion label="Trade-offs table">
        <table className="w-full min-w-[860px] border-collapse text-left text-xs">
          <caption className="sr-only">
            Configurations in trade-off space for {metricLabel(yName)} against{" "}
            {metricLabel(xName)}
          </caption>
          <thead>
            <tr>
              <th scope="col" className={HEAD_CLASS} title="Row in the API's order">
                #
              </th>
              <th
                scope="col"
                className="sticky left-0 top-0 z-20 whitespace-nowrap border-r border-border-default bg-surface-raised px-3 py-2 text-2xs font-semibold uppercase tracking-wider text-text-muted"
              >
                Configuration
              </th>
              <th scope="col" className={HEAD_CLASS}>
                Stack
              </th>
              <th scope="col" className={HEAD_CLASS}>
                Status
              </th>
              <th scope="col" className={HEAD_CLASS} title={xName}>
                {metricLabel(xName)}
              </th>
              <th scope="col" className={HEAD_CLASS} title={yName}>
                {metricLabel(yName)}
              </th>
              <th scope="col" className={HEAD_CLASS}>
                Pareto front
              </th>
            </tr>
          </thead>
          <tbody>
            {items.map((item, index) => (
              <tr
                key={item.config_id}
                className="group border-t border-border-hairline hover:bg-surface-raised"
              >
                <td
                  className="h-11 whitespace-nowrap px-3 font-mono tabular-nums text-text-muted"
                  data-column="row"
                >
                  {offset + index + 1}
                </td>
                <td
                  className="sticky left-0 z-10 h-11 whitespace-nowrap border-r border-border-default bg-surface px-3 font-mono group-hover:bg-surface-raised"
                  data-column="configuration"
                >
                  <Link
                    to={`/config/${encodeURIComponent(item.config_id)}`}
                    className="text-accent hover:underline"
                  >
                    {item.config_id}
                  </Link>
                </td>
                <td className="h-11 px-3" data-column="stack">
                  <Stack options={item.options} factors={factors} />
                </td>
                <td className="h-11 px-3" data-column="status">
                  <span className="flex flex-wrap gap-1">
                    {item.is_recommended && <StatusBadge kind="recommended" />}
                    {item.is_incumbent && <StatusBadge kind="incumbent" />}
                  </span>
                </td>
                <td
                  className="h-11 whitespace-nowrap px-3 font-mono tabular-nums"
                  data-column="x"
                >
                  <IntervalValue metric={item.x} info={xInfo} />
                </td>
                <td
                  className="h-11 whitespace-nowrap px-3 font-mono tabular-nums"
                  data-column="y"
                >
                  <IntervalValue metric={item.y} info={yInfo} />
                </td>
                <td
                  className="h-11 whitespace-nowrap px-3 text-text-secondary"
                  data-column="pareto"
                >
                  {item.pareto ? "on the frontier" : "no"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </ScrollRegion>
      {/* The fade alone is easy to miss against surface cells; name the gesture. */}
      <p className="px-3 pt-2 text-2xs text-text-muted lg:hidden">
        Scroll sideways to see every column.
      </p>
      <Pager
        total={total}
        offset={offset}
        limit={limit}
        onOffsetChange={onOffsetChange}
        label="Trade-offs table pagination"
        className="flex items-center justify-between gap-4 px-3 py-3 text-xs"
      />
    </div>
  );
}
