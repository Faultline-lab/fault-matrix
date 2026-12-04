import React from "react";
import type { ConfigCheck, PlanSummary } from "../../api/jobsQueries";
import { formatCount } from "../../lib/format";
import { StatusBadge } from "../ui/badge";

const PLAN_LABELS: Array<[keyof PlanSummary, string]> = [
  ["combinations", "Combinations"],
  ["configurations", "Configurations"],
  ["race_scenarios", "Race scenarios"],
  ["held_out_scenarios", "Held-out scenarios"],
  ["smoke_runs", "Smoke runs"],
  ["worst_case_race_runs", "Worst-case race runs"],
  ["confirmation_runs", "Confirmation runs"],
];

export interface ChecksPanelProps {
  checks: ConfigCheck[];
  plan: PlanSummary | null;
}

/** Validation checks and plan counts returned by save or validate. */
export function ChecksPanel({ checks, plan }: ChecksPanelProps) {
  if (checks.length === 0 && !plan) {
    return null;
  }
  return (
    <div className="space-y-3" aria-live="polite">
      {checks.length > 0 && (
        <ul aria-label="Configuration checks" className="space-y-1.5">
          {checks.map((check) => (
            <li key={check.name} className="flex min-w-0 items-start gap-2 text-xs">
              <StatusBadge
                kind={check.ok ? "met" : "failed"}
                label={check.ok ? "passed" : "failed"}
                className="shrink-0"
              />
              <span className="min-w-0">
                <span className="font-mono font-semibold text-text-primary">
                  {check.name}
                </span>
                <span className="text-text-muted"> - {check.detail}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
      {plan && (
        <div role="group" aria-label="Plan summary">
          <p className="mb-1.5 text-2xs font-semibold uppercase tracking-wider text-text-muted">
            Plan
          </p>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
            {PLAN_LABELS.map(([key, label]) => (
              <div key={key} className="min-w-0">
                <dt className="truncate text-text-muted">{label}</dt>
                <dd className="font-semibold tabular-nums text-text-primary">
                  {formatCount(plan[key])}
                </dd>
              </div>
            ))}
          </dl>
        </div>
      )}
    </div>
  );
}
