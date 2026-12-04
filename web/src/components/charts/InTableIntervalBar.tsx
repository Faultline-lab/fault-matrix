import React from "react";
import { intervalBarGeometry } from "../../lib/leaderboardCharts";
import type { Domain } from "../../lib/charts";

export interface InTableIntervalBarProps {
  value: number;
  interval?: (number | null)[] | null;
  /** Column domain from lib/leaderboardCharts (positioning only). */
  domain: Domain;
  className?: string;
}

/**
 * CHARTS A5: the compact interval bar inside a metric cell.
 *
 * Plain HTML/CSS (three divs, no chart instance, no inline SVG): the parent
 * cell's formatted text carries the numbers, so the bar is aria-hidden. Six
 * pixels high so it shares the row with the value instead of adding a second
 * text line.
 */
export function InTableIntervalBar({
  value,
  interval,
  domain,
  className,
}: InTableIntervalBarProps) {
  const bar = intervalBarGeometry(value, interval, domain);
  return (
    <span
      aria-hidden="true"
      data-interval-bar
      className={
        "relative block h-1.5 w-full max-w-[120px] bg-border-default " +
        (className ?? "")
      }
    >
      {bar.width > 0 && (
        <span
          data-interval-span
          className="absolute top-0 h-full bg-chart-recommended"
          style={{
            left: `${bar.start * 100}%`,
            width: `${bar.width * 100}%`,
          }}
        />
      )}
      <span
        data-interval-point
        className="absolute top-0 h-full w-0.5 bg-text-primary"
        style={{ left: `${Math.min(98, Math.max(0, bar.point * 100 - 1))}%` }}
      />
    </span>
  );
}
