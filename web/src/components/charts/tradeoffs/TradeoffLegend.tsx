import React from "react";
import { cn } from "../../../lib/cn";
import type {
  TradeoffSeriesId,
  TradeoffVisibility,
} from "../../../lib/tradeoff";

export const LEGEND_ITEMS: Array<{
  id: TradeoffSeriesId;
  label: string;
  symbol: string;
}> = [
  { id: "recommended", label: "Recommended", symbol: "▲" },
  { id: "incumbent", label: "Incumbent", symbol: "◆" },
  { id: "other", label: "Other configurations", symbol: "●" },
  { id: "pareto", label: "Pareto front", symbol: "---" },
];

export interface TradeoffLegendProps {
  visible: TradeoffVisibility;
  onToggle: (id: TradeoffSeriesId) => void;
  className?: string;
}

/**
 * A real legend: each item is a native button, so Tab then Enter/Space toggles
 * the series. aria-pressed carries the state; the struck-through label is the
 * non-colour cue.
 */
export function TradeoffLegend({
  visible,
  onToggle,
  className,
}: TradeoffLegendProps) {
  return (
    <div
      role="group"
      aria-label="Chart legend"
      className={cn("flex flex-wrap items-center gap-x-3 gap-y-1", className)}
    >
      {LEGEND_ITEMS.map((item) => {
        const on = visible[item.id];
        const color = `var(--color-chart-${
          item.id === "pareto" ? "recommended" : item.id
        })`;
        return (
          <button
            key={item.id}
            type="button"
            aria-pressed={on}
            onClick={() => onToggle(item.id)}
            className={cn(
              "inline-flex min-h-9 items-center gap-1.5 rounded-sm px-2 py-1.5 text-xs transition-colors duration-150 hover:bg-surface-raised md:min-h-7 md:py-0",
              on ? "text-text-secondary" : "text-text-muted",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
            )}
          >
            <span
              aria-hidden="true"
              data-series-symbol
              className={cn(
                "inline-flex h-[11px] w-[11px] shrink-0 items-center justify-center rounded-[3px] text-[9px] font-extrabold leading-none",
                !on && "opacity-40"
              )}
              style={
                on
                  ? { backgroundColor: color, color: "var(--color-surface)" }
                  : {
                      boxShadow: "inset 0 0 0 1px var(--color-text-muted)",
                      color: "transparent",
                    }
              }
            >
              {item.symbol}
            </span>
            <span
              data-series-label
              className={cn(!on && "line-through")}
            >
              {item.label}
            </span>
          </button>
        );
      })}
      {/* The chart draws a pin when one configuration is both marks. */}
      <span className="inline-flex min-h-9 items-center gap-1.5 px-2 py-1.5 text-xs text-text-secondary md:min-h-7 md:py-0">
        <svg
          aria-hidden="true"
          data-series-pin
          width="10"
          height="12"
          viewBox="0 0 10 12"
          className="shrink-0"
        >
          <path
            d="M5 0a5 5 0 0 0-5 5c0 3.6 5 7 5 7s5-3.4 5-7a5 5 0 0 0-5-5Zm0 2.8a2.2 2.2 0 1 1 0 4.4 2.2 2.2 0 0 1 0-4.4Z"
            fill="currentColor"
            style={{ color: "var(--color-chart-recommended)" }}
          />
        </svg>
        <span>Recommended and incumbent</span>
      </span>
    </div>
  );
}
