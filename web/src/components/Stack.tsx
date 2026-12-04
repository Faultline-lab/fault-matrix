import React from "react";
import { UnknownValue } from "./honesty/UnknownValue";
import { UNKNOWN } from "../lib/format";
import { cn } from "../lib/cn";

export interface StackProps {
  options?: Record<string, string> | null;
  factors: string[];
  className?: string;
}

/**
 * Produce a readable string of the chosen options in the given factor order:
 * "harness=own, model=m-local-b, prompt=p2, rules=v4".
 * Factors missing from options are skipped; null or undefined options -> "unknown".
 */
export function stackText(
  options: Record<string, string> | null | undefined,
  factors: string[]
): string {
  if (options === null || options === undefined) {
    return UNKNOWN;
  }
  const parts = factors
    .filter((f) => f in options && options[f] !== undefined && options[f] !== null)
    .map((f) => `${f}=${options[f]}`);
  return parts.length > 0 ? parts.join(", ") : UNKNOWN;
}

/**
 * An inline description list, one "factor: option" pair per factor, text only;
 * null or undefined options -> <UnknownValue>.
 */
export function Stack({ options, factors, className }: StackProps) {
  if (options === null || options === undefined) {
    return <UnknownValue className={className} />;
  }

  const items = factors
    .filter((f) => f in options && options[f] !== undefined && options[f] !== null)
    .map((f) => ({
      factor: f,
      option: options[f],
    }));

  if (items.length === 0) {
    return <UnknownValue className={className} />;
  }

  return (
    <dl className={cn("inline-flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm", className)}>
      {items.map(({ factor, option }) => (
        <div key={factor} className="inline-flex items-baseline gap-1">
          <dt className="text-text-muted  font-medium">{factor}:</dt>
          <dd className="text-text-primary  font-mono">{option}</dd>
        </div>
      ))}
    </dl>
  );
}
