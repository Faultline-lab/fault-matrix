import React from "react";
import { cn } from "../../lib/cn";

export interface ScoreBarProps extends React.HTMLAttributes<HTMLDivElement> {
  /** Value from 0 to 1 (fraction) or 0 to 100 (percentage). */
  value: number;
  /** Explicit maximum (defaults to 1 if value <= 1, otherwise 100). */
  max?: number;
  /** Number of segments (defaults to 10). */
  segments?: number;
  /** Whether to show a text readout beside the bar. */
  showValue?: boolean;
  /** Custom formatter for the displayed value. */
  formatValue?: (val: number) => string;
  /** Accessible label for the meter. */
  label?: string;
  /** Custom height for each segment in px (default 8). */
  height?: number;
}

export function ScoreBar({
  value,
  max,
  segments = 10,
  showValue = false,
  formatValue,
  label,
  height = 8,
  className,
  ...props
}: ScoreBarProps) {
  // Normalize value to a 0..1 fraction
  const effectiveMax = max ?? (value > 1 ? 100 : 1);
  const fraction = Math.max(0, Math.min(1, effectiveMax > 0 ? value / effectiveMax : 0));

  const segmentFractions = Array.from({ length: segments }, (_, i) =>
    Math.max(0, Math.min(1, fraction * segments - i))
  );

  const percentageString = `${(fraction * 100).toFixed(1)}%`;
  const defaultAriaLabel = label ?? `${percentageString} score`;

  return (
    <div
      role="meter"
      aria-valuenow={Math.round(fraction * 100)}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-label={defaultAriaLabel}
      className={cn("inline-flex items-center gap-1.5", className)}
      {...props}
    >
      <div
        className="inline-flex items-center gap-[2px]"
        style={{ height }}
        aria-hidden="true"
      >
        {segmentFractions.map((fillFraction, index) => (
          <div
            key={index}
            className="relative h-full w-1 rounded-[1.3px] overflow-hidden bg-border-hairline"
            style={{ width: "3.5px" }}
          >
            {fillFraction > 0 && (
              <div
                className="absolute inset-y-0 left-0 bg-status-met-border"
                style={{ width: `${fillFraction * 100}%` }}
              />
            )}
          </div>
        ))}
      </div>
      {showValue && (
        <span className="text-xs font-semibold tabular-nums text-text-primary">
          {formatValue ? formatValue(value) : percentageString}
        </span>
      )}
    </div>
  );
}
