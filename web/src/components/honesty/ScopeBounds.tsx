import React from "react";
import { formatRate, formatNumber, formatCountBinding } from "../../lib/format";
import { UnknownValue } from "./UnknownValue";
import { Badge } from "../ui/badge";
import { cn } from "../../lib/cn";
import { SCOPE_LABELS } from "../../lib/wording";
import type { components } from "../../api/schema";

type ScopeBound = components["schemas"]["ScopeBound"];

export interface ScopeBoundsProps {
  scenarioSet?: ScopeBound | null;
  population?: ScopeBound | null;
  decidingScope?: string | null;
  /** Visible name of what the bound bounds: "bound" or "failure-rate bound". */
  boundLabel: string;
  /** The rate need's limit, when the API gives one. */
  limit?: number | null;
  format?: (x: number | null | undefined) => string;
  /**
   * "cards": the two-equal-card block (Release Assurance, Reliability).
   * "inline": one compact line per scope, for an Overview summary (F1/A6).
   * Both always show the two scopes, their API labels and the deciding mark.
   */
  layout?: "cards" | "inline";
  className?: string;
}

const DEFAULT_LABELS = SCOPE_LABELS;

/**
 * Enforces Product Rule a:
 * A rate bound is never shown alone: both scopes side by side, labelled with the API's own
 * label strings, the deciding one marked with the visible word "deciding" and visually emphasised
 * (not by colour alone), plus the weight factor line when weights are unequal (factor_up > 1).
 * If either scope object is missing, renders <UnknownValue> in its place: both labels must always be present.
 */
export function ScopeBounds({
  scenarioSet,
  population,
  decidingScope,
  boundLabel,
  limit,
  format = formatRate,
  layout = "cards",
  className,
}: ScopeBoundsProps) {
  const isScenarioSetDeciding =
    Boolean(decidingScope) &&
    (decidingScope === "scenario_set" ||
      decidingScope === scenarioSet?.label ||
      decidingScope === DEFAULT_LABELS.scenario_set);

  const isPopulationDeciding =
    Boolean(decidingScope) &&
    (decidingScope === "population" ||
      decidingScope === population?.label ||
      decidingScope === DEFAULT_LABELS.population);

  // One warning per group when both bounds share the same weight factor;
  // otherwise each widened bound states its own factor (Product Rule a).
  const present = [scenarioSet, population].filter((s): s is ScopeBound => Boolean(s));
  const widened = present.filter((s) => s.factor_up > 1.0);
  const firstWidened = widened[0];
  // Compare the printed value: 1.565217 and 1.565218 are the same factor on screen.
  const sharedFactor =
    present.length === 2 &&
    firstWidened !== undefined &&
    present.every(
      (s) => formatNumber(s.factor_up) === formatNumber(firstWidened.factor_up)
    )
      ? firstWidened.factor_up
      : null;

  const scopeContent = (scope: ScopeBound | null | undefined) =>
    scope ? (
      <>
        <span className="font-mono tabular-nums text-text-primary">
          [{format(scope.lower)}, {format(scope.upper)}]
        </span>
        <span className="ml-1.5 text-xs text-text-muted">
          (n={scope.n}
          {scope.k !== null && scope.k !== undefined ? `, k${formatCountBinding(scope.k)}` : ""})
        </span>
      </>
    ) : (
      <UnknownValue reason="Scope bound missing" />
    );

  const renderScopeItem = (
    key: "scenario_set" | "population",
    scope: ScopeBound | null | undefined,
    isDeciding: boolean
  ) => {
    const label = scope?.label || DEFAULT_LABELS[key];

    if (layout === "inline") {
      return (
        <span
          data-scope={key}
          data-deciding={isDeciding ? "true" : undefined}
          className="inline-flex flex-wrap items-baseline gap-1.5 rounded-sm px-0.5 py-0.5 text-xs"
        >
          {/* Keep the badge on the label's first line; only the label shrinks. */}
          <span className="inline-flex min-w-0 items-start gap-1.5">
            <span className="min-w-0 break-words font-semibold text-text-secondary">
              {label}
            </span>
            {isDeciding && (
              <Badge
                variant="info"
                className="shrink-0 whitespace-nowrap text-2xs font-bold uppercase tracking-wider"
              >
                deciding
              </Badge>
            )}
          </span>
          {scopeContent(scope)}
          {sharedFactor === null && scope && scope.factor_up > 1.0 && (
            <span data-weights-unequal className="basis-full text-2xs text-status-provisional-text">
              weights unequal: bound widened by a factor of up to {formatNumber(scope.factor_up)}
            </span>
          )}
        </span>
      );
    }

    return (
      <div
        data-scope={key}
        data-deciding={isDeciding ? "true" : undefined}
        className="flex-1 rounded-sm border border-border-hairline bg-surface p-3 transition-colors"
      >
        <div className="mb-1.5 flex items-center justify-between gap-2">
          <span className="text-xs font-semibold text-text-secondary">
            {label}
          </span>
          {isDeciding && (
            <Badge
              variant="info"
              className="text-2xs font-bold uppercase tracking-wider"
            >
              deciding
            </Badge>
          )}
        </div>

        <div className="text-sm">{scopeContent(scope)}</div>

        {sharedFactor === null && scope && scope.factor_up > 1.0 && (
          <div data-weights-unequal className="mt-1 text-xs text-status-provisional-text">
            weights unequal: bound widened by a factor of up to {formatNumber(scope.factor_up)}
          </div>
        )}
      </div>
    );
  };

  return (
    <div
      data-scope-bounds
      className={cn(
        "rounded-sm border border-border-hairline p-3",
        className
      )}
    >
      <div
        className={cn(
          "flex flex-wrap items-baseline gap-2 text-xs font-semibold uppercase tracking-wider text-text-secondary",
          layout === "inline" ? "mb-1" : "mb-2"
        )}
      >
        <span>{boundLabel}</span>
        {limit !== null && limit !== undefined && (
          <span className="font-normal normal-case text-text-muted">
            limit {format(limit)}
          </span>
        )}
      </div>
      {sharedFactor !== null && (
        <p
          data-weights-unequal
          className={cn("text-status-provisional-text", layout === "inline" ? "mb-1.5 text-2xs" : "mb-2 text-xs")}
        >
          weights unequal: bound widened by a factor of up to {formatNumber(sharedFactor)}
        </p>
      )}
      {layout === "inline" ? (
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1.5">
          {renderScopeItem("scenario_set", scenarioSet, isScenarioSetDeciding)}
          {renderScopeItem("population", population, isPopulationDeciding)}
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {renderScopeItem("scenario_set", scenarioSet, isScenarioSetDeciding)}
          {renderScopeItem("population", population, isPopulationDeciding)}
        </div>
      )}
    </div>
  );
}
