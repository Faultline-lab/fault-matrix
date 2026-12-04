import React, { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import type { TradeoffItem } from "../../../api/tradeoffQueries";
import type { MetricInfo } from "../../../lib/format";
import { formatMetric } from "../../../lib/format";
import { metricLabel } from "../../../lib/labels";
import { stackText } from "../../Stack";
import { cn } from "../../../lib/cn";

const NARROW_QUERY = "(max-width: 767px)";

function readNarrow(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia(NARROW_QUERY).matches
  );
}

/** True below the md breakpoint, where the chart comes before its point list. */
export function useIsNarrow(): boolean {
  const [narrow, setNarrow] = useState(readNarrow);
  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return;
    }
    const media = window.matchMedia(NARROW_QUERY);
    const onChange = () => setNarrow(media.matches);
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, []);
  return narrow;
}

export interface HighlightedPointsProps {
  /** Recommended, incumbent and Pareto points, in the API's order. */
  items: TradeoffItem[];
  highlightedId: string | null;
  onHighlight: (configId: string | null) => void;
  /** Factor order for the readable stack label, as on the rest of the page. */
  factors: string[];
  xName: string;
  yName: string;
  xInfo?: MetricInfo | null;
  yInfo?: MetricInfo | null;
}

function tags(item: TradeoffItem): string[] {
  const words: string[] = [];
  if (item.is_incumbent) words.push("incumbent");
  if (item.is_recommended) words.push("recommended");
  if (item.pareto) words.push("on the Pareto front");
  return words;
}

/**
 * The keyboard path to the chart's decision points: one tab stop (roving
 * tabindex), arrow keys move the highlight (which shows the chart tooltip),
 * Enter opens the configuration, Escape clears a pinned tooltip. The chip that
 * is drawn as selected is the one actually highlighted, never a fallback.
 */
export function HighlightedPoints({
  items,
  highlightedId,
  onHighlight,
  factors,
  xName,
  yName,
  xInfo,
  yInfo,
}: HighlightedPointsProps) {
  const navigate = useNavigate();
  const narrow = useIsNarrow();
  const buttonsRef = useRef<Array<HTMLButtonElement | null>>([]);
  const [tabStop, setTabStop] = useState(0);

  if (items.length === 0) return null;

  const highlighted = items.find((item) => item.config_id === highlightedId) ?? null;

  const moveTo = (index: number) => {
    const next = Math.max(0, Math.min(items.length - 1, index));
    buttonsRef.current[next]?.focus();
  };

  const onKeyDown = (event: React.KeyboardEvent, index: number) => {
    if (event.key === "Escape") {
      event.preventDefault();
      onHighlight(null);
      return;
    }
    const keys: Record<string, number> = {
      ArrowDown: index + 1,
      ArrowRight: index + 1,
      ArrowUp: index - 1,
      ArrowLeft: index - 1,
      Home: 0,
      End: items.length - 1,
    };
    if (!(event.key in keys)) return;
    event.preventDefault();
    moveTo(keys[event.key]!);
  };

  const list = (
    <>
      <ul
        aria-labelledby="highlighted-points-heading"
        className="mt-1 flex flex-wrap gap-1"
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
            onHighlight(null);
          }
        }}
      >
        {items.map((item, index) => {
          const selected = item.config_id === highlightedId;
          const label = stackText(item.options, factors);
          const words = tags(item);
          return (
            <li key={item.config_id}>
              <button
                ref={(el) => {
                  buttonsRef.current[index] = el;
                }}
                type="button"
                data-config-id={item.config_id}
                title={item.config_id}
                tabIndex={index === tabStop ? 0 : -1}
                aria-current={selected ? "true" : undefined}
                onFocus={() => {
                  setTabStop(index);
                  onHighlight(item.config_id);
                }}
                onClick={() => navigate(`/config/${encodeURIComponent(item.config_id)}`)}
                onKeyDown={(event) => onKeyDown(event, index)}
                className={cn(
                  "inline-flex min-h-[44px] max-w-full items-center gap-2 rounded-sm border px-2 text-left text-xs transition-colors duration-150 md:min-h-7",
                  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring",
                  selected
                    ? "border-accent bg-accent-subtle text-text-primary"
                    : "border-border-hairline bg-surface text-text-secondary hover:bg-surface-raised hover:text-text-primary"
                )}
              >
                <span className="font-mono">{label}</span>
                <span className="text-text-muted">{words.join(", ")}</span>
                {/* The raw id is announced too, so the visible label stays in the name. */}
                <span className="sr-only"> ({item.config_id})</span>
              </button>
            </li>
          );
        })}
      </ul>
      <p className="sr-only" aria-live="polite">
        {highlighted
          ? `Selected configuration ${highlighted.config_id}: ${metricLabel(
              xName
            )} ${formatMetric(highlighted.x?.value, xInfo)}, ${metricLabel(
              yName
            )} ${formatMetric(highlighted.y?.value, yInfo)}. ${tags(
              highlighted
            ).join(", ")}.`
          : ""}
      </p>
    </>
  );

  if (narrow) {
    return (
      <details className="mt-3 rounded-sm border border-border-hairline">
        <summary
          id="highlighted-points-heading"
          className="cursor-pointer px-3 py-2 text-xs font-medium text-text-secondary"
        >
          Highlighted points
        </summary>
        <div className="px-3 pb-2">{list}</div>
      </details>
    );
  }

  return (
    <div>
      <h2
        id="highlighted-points-heading"
        className="text-xs font-medium text-text-secondary"
      >
        Highlighted points
      </h2>
      {list}
    </div>
  );
}
