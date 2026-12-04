import React from "react";
import type { components } from "../../api/schema";
import { formatCount, formatNumber } from "../../lib/format";
import { SearchEstimate } from "../honesty/SearchEstimate";
import { Panel } from "../ui/panel";

type SelectionNote = components["schemas"]["SelectionNote"];

/**
 * Chart A10 (selection optimism). /api/results returns one optimism value with
 * its K / z_K inputs, not the search-estimate/held-out pair CHARTS A10 assumes,
 * so nothing is computed and no bar is drawn on an invented scale: the numbers
 * are shown exactly as the API gives them.
 */
export function SelectionOptimism({ note }: { note: SelectionNote }) {
  return (
    <Panel
      data-chart="selection-optimism"
      className="space-y-3 rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs text-sm"
    >
      <div className="flex flex-wrap items-center gap-2">
        <SearchEstimate />
        <span className="text-xs text-text-muted">label: {note.label}</span>
      </div>
      <dl className="grid grid-cols-1 gap-4 border-t border-border-hairline pt-3 sm:grid-cols-3">
        <div>
          <dt className="text-[10px] font-semibold uppercase tracking-[0.075em] text-text-muted">
            Optimism
          </dt>
          <dd className="mt-0.5 font-mono text-lg font-semibold tabular-nums text-text-primary">
            {formatNumber(note.optimism)}
          </dd>
        </div>
        <div>
          <dt className="text-[10px] font-semibold uppercase tracking-[0.075em] text-text-muted">
            Evaluated configurations (K)
          </dt>
          <dd className="mt-0.5 font-mono text-lg font-semibold tabular-nums text-text-primary">
            {formatCount(note.K)}
          </dd>
        </div>
        <div>
          <dt className="text-[10px] font-semibold uppercase tracking-[0.075em] text-text-muted">
            z_K
          </dt>
          <dd className="mt-0.5 font-mono text-lg font-semibold tabular-nums text-text-primary">
            {formatNumber(note.z_K)}
          </dd>
        </div>
      </dl>
    </Panel>
  );
}
