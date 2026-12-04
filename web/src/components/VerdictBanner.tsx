import React from "react";
import type { ResultsResponse } from "../api/queries";
import { recommendationCase } from "../lib/recommendation";
import { RECOMMENDATION_WORDING } from "../lib/wording";
import { UnknownValue } from "./honesty/UnknownValue";
import { DecisionBanner } from "./ui/DecisionBanner";
import { Stacks } from "./Stacks";

function bannerTitle(results: ResultsResponse): string {
  const verdict = results.confirmation?.verdict;
  if (
    verdict === "SKIPPED" &&
    results.incumbent?.config_id &&
    results.recommendation?.config_id === results.incumbent.config_id
  ) {
    return "Keep the current setup";
  }
  if (verdict === "SHIP") {
    return "Ship the recommended setup";
  }
  if (verdict === "BLOCK" && !results.incumbent) {
    return "No confident winner";
  }
  if (results.keep_incumbent || verdict === "REVIEW" || verdict === "BLOCK") {
    return "Keep the current setup";
  }
  if (results.outcome === "NONE") {
    return "No qualifying setup";
  }
  if (results.outcome === "PROVISIONAL") {
    return "Provisional decision";
  }
  if (results.outcome === "UNDECIDED") {
    return "Release decision undecided";
  }
  return "Release decision";
}

/**
 * The executive decision gate: prototype DecisionBanner with shield icon,
 * outcome pill, headline, exact outcome sentence, and the compared stacks
 * (CTO F1/F7). The sentence is never reformatted; the stacks restate only what
 * the API says.
 */
export function VerdictBanner({ results }: { results: ResultsResponse }) {
  const factors = results.factors ? Object.keys(results.factors) : [];
  const recCase = recommendationCase(results, factors);
  const verdict = results.confirmation?.verdict;
  const pillStatus = verdict ?? results.outcome ?? "unknown";

  const description = (
    <span className="text-text-secondary">
      {recCase.candidateMissing ? (
        <>
          {recCase.sentenceBeforeUnknown}
          <UnknownValue reason={RECOMMENDATION_WORDING.NO_COMPARED_CANDIDATE} />
          {recCase.sentenceAfterUnknown}
        </>
      ) : (
        recCase.sentence
      )}
    </span>
  );

  return (
    <div className="space-y-2.5">
      <DecisionBanner
        outcome={pillStatus}
        title={bannerTitle(results)}
        description={description}
      />
      <Stacks
        results={results}
        inline
        className="rounded-[10px] border border-border-hairline bg-surface px-4 py-2.5 shadow-xs"
      />
    </div>
  );
}
