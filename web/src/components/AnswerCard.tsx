import React from "react";
import { Link } from "react-router";
import { ArrowRight, Shield } from "lucide-react";
import type { ResultsResponse } from "../api/queries";
import type { LeaderboardItem } from "../api/whatIfQueries";
import { cn } from "../lib/cn";
import { formatCount, formatMoney, formatRate } from "../lib/format";
import { metricLabel } from "../lib/labels";
import { readCompare, readDemand, recommendationCase } from "../lib/recommendation";
import { getProvisionalText, RECOMMENDATION_WORDING } from "../lib/wording";
import { SearchEstimate } from "./honesty/SearchEstimate";
import { UnknownValue } from "./honesty/UnknownValue";
import { Stacks } from "./Stacks";
import { StatusPill } from "./ui/StatusPill";

export interface AnswerCardProps {
  results: ResultsResponse;
  focusItem?: LeaderboardItem | null;
  factors: string[];
}

interface AnswerSummary {
  title: string;
  why: string;
  nextTo: string;
  nextLabel: string;
}

function summarizeOutcome(
  results: ResultsResponse,
  keepingIncumbent: boolean,
  keepingBestIncumbent: boolean
): AnswerSummary {
  const verdict = results.confirmation?.verdict;
  const compare = readCompare(results.confirmation?.compare);

  if (keepingBestIncumbent) {
    return {
      title: "Keep your current setup",
      why: "No tested setup beat your current setup on value while meeting every requirement.",
      nextTo: "/release",
      nextLabel: "Inspect release proof",
    };
  }

  if (verdict === "SHIP") {
    const betterDims = (compare?.dimensions ?? [])
      .filter((d) => d.label === "BETTER")
      .map((d) => metricLabel(d.name).toLowerCase());
    const base = "This setup met every required check and passed the independent test";
    const why =
      betterDims.length > 0
        ? `This setup met every required check and improved on ${betterDims.join(", ")} in the independent test.`
        : results.incumbent
          ? `${base} against your current setup.`
          : `${base}.`;
    return {
      title: "Use this setup",
      why,
      nextTo: "/release",
      nextLabel: "Inspect release proof",
    };
  }

  if (verdict === "REVIEW") {
    return keepingIncumbent
      ? {
          title: "Keep your current setup",
          why: "A candidate scored higher in search, but the independent test has not proven it yet.",
          nextTo: "/release",
          nextLabel: "Review independent test",
        }
      : {
          title: "No setup proven yet",
          why: "A setup led in search, but the independent test is still inconclusive.",
          nextTo: "/release",
          nextLabel: "Review independent test",
        };
  }

  if (verdict === "BLOCK") {
    if (keepingIncumbent) {
      const againstIncumbent =
        results.confirmation?.baseline != null &&
        results.confirmation.baseline === results.incumbent?.config_id;
      return {
        title: "Keep your current setup",
        why: againstIncumbent
          ? "The candidate failed the independent test against your current setup."
          : "The independent test blocked this candidate. Open the details to see which check failed.",
        nextTo: "/release",
        nextLabel: "Inspect blocked checks",
      };
    }

    const worseDims = (compare?.dimensions ?? [])
      .filter((d) => d.label === "WORSE")
      .map((d) => metricLabel(d.name).toLowerCase());
    const violations = compare?.safety?.violations ?? 0;

    let why: string;
    if (violations > 0 && worseDims.length > 0) {
      why = `The top candidate had ${formatCount(violations)} safety ${violations === 1 ? "violation" : "violations"} and was worse than the runner-up on ${worseDims.join(", ")} in the independent test.`;
    } else if (violations > 0) {
      why = `The top candidate had ${formatCount(violations)} safety ${violations === 1 ? "violation" : "violations"} in the independent test.`;
    } else if (worseDims.length > 0) {
      why = `The top candidate was worse than the runner-up on ${worseDims.join(", ")} in the independent test.`;
    } else {
      why = "The independent test blocked this setup. Open the details to see which check failed.";
    }

    return {
      title: "No setup proven yet",
      why,
      nextTo: "/release",
      nextLabel: "Inspect independent test",
    };
  }

  if (results.outcome === "UNDECIDED") {
    return {
      title: "No setup proven yet",
      why: "The current sample size is too small to prove every required check with confidence.",
      nextTo: "/reliability",
      nextLabel: "Check needed runs",
    };
  }

  if (results.outcome === "NONE") {
    return {
      title: "Nothing met your requirements",
      why: "Every tested setup failed at least one required check.",
      nextTo: "/leaderboard",
      nextLabel: "See why setups failed",
    };
  }

  if (results.outcome === "PROVISIONAL") {
    return {
      title: "No setup proven yet",
      why: getProvisionalText(results.provisional_reason),
      nextTo: "/leaderboard",
      nextLabel: "Inspect provisional rankings",
    };
  }

  return {
    title: "No setup proven yet",
    why: "Review the independent test details for this evaluation.",
    nextTo: "/release",
    nextLabel: "Inspect release proof",
  };
}

function toneForOutcome(outcome: string) {
  const normalized = outcome.toLowerCase().trim();
  if (["met", "passed", "recommend", "recommended", "ship"].includes(normalized)) {
    return {
      container: "border-status-met-border bg-status-met-bg",
      icon: "border-status-met-border text-status-met-text",
      eyebrow: "text-status-met-text",
    };
  }
  if (["unknown", "undecided", "provisional", "warning", "review", "skipped"].includes(normalized)) {
    return {
      container: "border-status-provisional-border bg-status-provisional-bg",
      icon: "border-status-provisional-border text-status-provisional-text",
      eyebrow: "text-status-provisional-text",
    };
  }
  return {
    container: "border-status-failed-border bg-status-failed-bg",
    icon: "border-status-failed-border text-status-failed-text",
    eyebrow: "text-status-failed-text",
  };
}

/**
 * Plain-language above-the-fold decision card for Overview:
 * Answer, Why, Cost per month, How sure, and one primary Next link.
 */
export function AnswerCard({ results, focusItem, factors }: AnswerCardProps) {
  const recCase = recommendationCase(results, factors);
  const demandData = readDemand(results.demand);
  const verdict = results.confirmation?.verdict;
  const keepingBestIncumbent =
    verdict === "SKIPPED" &&
    Boolean(results.incumbent?.config_id) &&
    results.recommendation?.config_id === results.incumbent?.config_id;
  const keepingIncumbent =
    verdict !== "SHIP" &&
    Boolean(results.incumbent) &&
    (keepingBestIncumbent ||
      verdict === "REVIEW" ||
      verdict === "BLOCK" ||
      results.keep_incumbent === true);

  const summary = summarizeOutcome(results, keepingIncumbent, keepingBestIncumbent);
  const pillStatus = verdict ?? results.outcome ?? "unknown";
  const tone = toneForOutcome(pillStatus);

  const headlineMatchesIncumbent =
    results.headline?.config_id != null &&
    results.headline.config_id === results.incumbent?.config_id;

  const monthlyCost = keepingIncumbent
    ? results.incumbent?.metrics?.monthly_cost_usd?.value ??
      (headlineMatchesIncumbent
        ? results.headline?.metrics?.monthly_cost_usd
        : undefined) ??
      null
    : results.headline?.metrics?.monthly_cost_usd ??
      focusItem?.metrics?.monthly_cost_usd?.value ??
      null;

  const firstRateNeed = results.headline?.rate_needs
    ? Object.values(results.headline.rate_needs)[0]
    : undefined;

  return (
    <section
      data-testid="answer-card"
      aria-labelledby="answer-card-heading"
      className="overflow-hidden rounded-[10px] border border-border-hairline bg-surface shadow-xs"
    >
      <div className={cn("flex items-start gap-3.5 border-b px-5 py-4", tone.container)}>
        <div
          className={cn(
            "flex h-10 w-10 shrink-0 items-center justify-center rounded-[9px] border bg-surface shadow-xs",
            tone.icon
          )}
        >
          <Shield className="h-5 w-5 stroke-[1.75]" aria-hidden="true" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="mb-1 flex flex-wrap items-center gap-2">
            <span
              className={cn(
                "text-[10px] font-bold uppercase tracking-[0.085em]",
                tone.eyebrow
              )}
            >
              Decision summary
            </span>
            <StatusPill status={pillStatus} />
          </div>
          <h2
            id="answer-card-heading"
            className="text-balance text-[22px] font-semibold leading-snug tracking-tight text-text-primary"
          >
            {summary.title}
          </h2>
        </div>
      </div>

      <dl className="divide-y divide-border-hairline px-5 text-sm">
        <div className="grid grid-cols-1 gap-1.5 py-3.5 sm:grid-cols-[148px_minmax(0,1fr)] sm:gap-4">
          <dt className="text-2xs font-semibold uppercase tracking-wider text-text-muted sm:pt-0.5">
            Answer
          </dt>
          <dd className="min-w-0 space-y-2">
            <p className="font-medium text-text-primary break-words">
              {recCase.candidateMissing ? (
                <>
                  {recCase.sentenceBeforeUnknown}
                  <UnknownValue reason={RECOMMENDATION_WORDING.NO_COMPARED_CANDIDATE} />
                  {recCase.sentenceAfterUnknown}
                </>
              ) : (
                recCase.sentence
              )}
            </p>
            <Stacks results={results} inline />
          </dd>
        </div>

        <div className="grid grid-cols-1 gap-1.5 py-3.5 sm:grid-cols-[148px_minmax(0,1fr)] sm:gap-4">
          <dt className="text-2xs font-semibold uppercase tracking-wider text-text-muted sm:pt-0.5">
            Why
          </dt>
          <dd className="min-w-0 text-text-secondary break-words">{summary.why}</dd>
        </div>

        <div className="grid grid-cols-1 gap-4 py-3.5 sm:grid-cols-2">
          <div className="grid grid-cols-1 gap-1 sm:grid-cols-[148px_minmax(0,1fr)] sm:gap-4">
            <dt className="text-2xs font-semibold uppercase tracking-wider text-text-muted sm:pt-0.5">
              Cost per month
            </dt>
            <dd className="min-w-0">
              <strong className="font-mono text-base font-semibold tabular-nums text-text-primary">
                {monthlyCost != null ? (
                  formatMoney(monthlyCost)
                ) : (
                  <UnknownValue reason="Monthly cost is not reported for this setup" />
                )}
              </strong>
              {demandData.volume_per_month != null && (
                <span className="mt-0.5 block text-2xs tabular-nums text-text-muted">
                  for {formatCount(demandData.volume_per_month)} tasks/month
                </span>
              )}
            </dd>
          </div>

          <div className="grid grid-cols-1 gap-1 sm:grid-cols-[110px_minmax(0,1fr)] sm:gap-4">
            <dt className="text-2xs font-semibold uppercase tracking-wider text-text-muted sm:pt-0.5">
              How sure
            </dt>
            <dd className="min-w-0 text-text-secondary">
              {results.safety ? (
                <div className="space-y-0.5">
                  <span className="font-semibold tabular-nums text-text-primary">
                    {formatRate(results.safety.confidence)} confidence
                  </span>
                  <div className="flex flex-wrap items-center gap-1.5 text-2xs tabular-nums text-text-muted">
                    {results.safety.basis === "held_out" ? (
                      <span>
                        {formatCount(results.safety.runs)} independent test runs across{" "}
                        {formatCount(results.safety.scenarios)} scenarios
                      </span>
                    ) : (
                      <SearchEstimate />
                    )}
                  </div>
                </div>
              ) : results.headline && firstRateNeed ? (
                <div className="space-y-0.5">
                  <span className="font-semibold tabular-nums text-text-primary">
                    {formatRate(1 - firstRateNeed.alpha)} confidence
                  </span>
                  <span className="block text-2xs tabular-nums text-text-muted">
                    {formatCount(results.headline.runs)} independent test runs across{" "}
                    {formatCount(results.headline.scenarios)} scenarios
                  </span>
                </div>
              ) : results.outcome === "PROVISIONAL" ? (
                <SearchEstimate />
              ) : (
                <UnknownValue reason="No independent test confidence bound available" />
              )}
            </dd>
          </div>
        </div>

        <div className="grid grid-cols-1 items-center gap-2 py-3.5 sm:grid-cols-[148px_minmax(0,1fr)] sm:gap-4">
          <dt className="text-2xs font-semibold uppercase tracking-wider text-text-muted">
            Next
          </dt>
          <dd className="min-w-0">
            <Link
              to={summary.nextTo}
              className="inline-flex h-9 items-center gap-2 rounded-md bg-accent-solid px-3.5 text-sm font-medium text-on-accent shadow-xs transition-colors hover:bg-accent-solid-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring focus-visible:ring-offset-2 focus-visible:ring-offset-canvas"
            >
              <span>{summary.nextLabel}</span>
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
          </dd>
        </div>
      </dl>
    </section>
  );
}
