import React from "react";
import type { ResultsResponse } from "../api/queries";
import { RECOMMENDATION_WORDING } from "../lib/wording";
import { cn } from "../lib/cn";
import { Stack } from "./Stack";
import { UnknownValue } from "./honesty/UnknownValue";
import { StatusBadge, type StatusKind } from "./ui/badge";

const VERDICT_KIND: Record<string, StatusKind> = {
  SHIP: "met",
  REVIEW: "provisional",
  BLOCK: "failed",
  SKIPPED: "info",
};

export interface StackRow {
  label: string;
  options: Record<string, string> | null;
  /** The API's verdict word, shown as a status badge on the candidate row. */
  verdict?: string | null;
}

function sameOptions(
  a: Record<string, string> | null,
  b: Record<string, string> | null
): boolean {
  if (!a || !b) return false;
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every((key) => a[key] === b[key]);
}

/**
 * The stacks the outcome compares, labelled from the API's own facts (CTO F1):
 * REVIEW/BLOCK keep the incumbent, the compared candidate is the row under
 * `confirmation.candidate`, and no stack is called "recommended" unless the
 * outcome is RECOMMEND.
 */
export function stackRows(results: ResultsResponse): StackRow[] {
  const verdict = results.confirmation?.verdict ?? null;
  const keepingIncumbent =
    (verdict === "REVIEW" || verdict === "BLOCK") && results.keep_incumbent === true;

  // FIX5: the API names the stack that leads without proof; the browser never
  // re-ranks the leaderboard itself. It is never shown twice, nor as the incumbent.
  const leadingRow = (
    incumbentOptions: Record<string, string> | null,
    candidateOptions: Record<string, string> | null = null
  ): StackRow | null => {
    const options = results.leading?.options ?? null;
    if (!options) return null;
    if (sameOptions(options, incumbentOptions) || sameOptions(options, candidateOptions)) {
      return null;
    }
    return { label: "Leading so far, not proven", options };
  };

  if (keepingIncumbent) {
    const incumbentOptions = results.recommendation?.options ?? null;
    const candidateOptions = results.confirmation?.candidate?.options ?? null;
    const rows: StackRow[] = [
      {
        label: "Incumbent (kept)",
        options: incumbentOptions,
      },
    ];
    const lead = leadingRow(incumbentOptions, candidateOptions);
    if (lead) rows.push(lead);
    rows.push({
      label: "Candidate",
      options: candidateOptions,
      verdict,
    });
    return rows;
  }

  // SKIPPED: the API kept the incumbent, so it is both recommended and
  // incumbent; one row states that once instead of printing the same stack twice.
  if (verdict === "SKIPPED") {
    const options = results.recommendation?.options ?? results.incumbent?.options ?? null;
    return options ? [{ label: "Incumbent (kept)", options }] : [];
  }

  // CTO: only a proven recommendation (SHIP) may call a stack "Recommended".
  // UNDECIDED, a REVIEW/BLOCK confirmation, NONE and PROVISIONAL say so in their
  // outcome sentence; their API pick is a candidate, and the same stack is never
  // printed twice. FIX4: a non-incumbent that leads without proof is labelled so.
  const proven = results.outcome === "RECOMMEND" && verdict === "SHIP";
  if (!proven) {
    const rows: StackRow[] = [];
    const recommended = results.recommendation?.options ?? null;
    const incumbentOptions = results.incumbent?.options ?? null;
    if (incumbentOptions) {
      rows.push({ label: "Incumbent", options: incumbentOptions });
    }
    const lead = leadingRow(incumbentOptions);
    if (lead) {
      rows.push(lead);
    } else if (recommended && !sameOptions(recommended, incumbentOptions)) {
      const leading =
        results.outcome === "UNDECIDED" || verdict === "REVIEW" || verdict === "BLOCK";
      const nonIncumbentLeads =
        leading &&
        results.recommendation?.config_id != null &&
        results.recommendation.config_id !== results.incumbent?.config_id;
      rows.push({
        label: nonIncumbentLeads ? "Leading so far, not proven" : "Candidate",
        options: recommended,
      });
    }
    return rows;
  }

  const rows: StackRow[] = [];
  if (results.recommendation?.options) {
    rows.push({ label: "Recommended", options: results.recommendation.options });
  }
  if (results.incumbent) {
    rows.push({ label: "Incumbent", options: results.incumbent.options });
  }
  return rows;
}

export interface StacksProps {
  results: ResultsResponse;
  className?: string;
  /** Rendered between the label and the stack, for the compact banner variant. */
  inline?: boolean;
}

/** One labelled row per compared stack. */
export function Stacks({ results, className, inline = false }: StacksProps) {
  const factors = results.factors ? Object.keys(results.factors) : [];
  const rows = stackRows(results);
  if (rows.length === 0) return null;

  return (
    <dl className={cn("space-y-1.5", className)}>
      {rows.map((row) => (
        <div
          key={row.label}
          className={cn(
            "flex flex-wrap items-baseline gap-x-3 gap-y-1",
            inline ? "text-xs" : "text-sm"
          )}
        >
          <dt className="min-w-32 text-2xs font-semibold uppercase tracking-wider text-text-muted">
            {row.label}
          </dt>
          <dd className="flex min-w-0 flex-wrap items-center gap-2">
            {row.options ? (
              <Stack options={row.options} factors={factors} />
            ) : (
              <UnknownValue reason={RECOMMENDATION_WORDING.NO_COMPARED_CANDIDATE} />
            )}
            {row.verdict && (
              <StatusBadge
                kind={VERDICT_KIND[row.verdict] ?? "unknown"}
                label={row.verdict}
              />
            )}
          </dd>
        </div>
      ))}
    </dl>
  );
}
