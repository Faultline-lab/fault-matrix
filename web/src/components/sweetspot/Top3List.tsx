import React, { useState } from "react";
import { Dialog } from "radix-ui";
import { ChevronDown, ChevronRight, Layers, List, Target, X, XCircle } from "lucide-react";
import type { SetupOut } from "./types";
import {
  formatCurrencyValue,
  formatModelName,
  formatPct,
  formatSetupOptions,
  INR_PER_USD,
} from "./format";
import { SectionHeader } from "../ui/SectionHeader";
import { StatusPill } from "../ui/StatusPill";
import { cn } from "../../lib/cn";

interface Top3ListProps {
  top3: { configId: string; reason: string }[];
  setups: SetupOut[];
  tiedWithSweetSpot: string[];
  sweetSpotId: string | null;
  sweetSpotTieGroup: number | null;
  currency: "USD" | "INR";
  volume: number;
  outcome?: string | null;
  rankById: Map<string, number>;
  provisional?: boolean;
  provisionalReason?: string | null;
}

export function Top3List({
  top3,
  setups,
  tiedWithSweetSpot,
  sweetSpotId,
  sweetSpotTieGroup,
  currency,
  volume,
  outcome,
  rankById,
  provisional,
  provisionalReason,
}: Top3ListProps) {
  const [showAllModal, setShowAllModal] = useState(false);
  const [inspectedSetup, setInspectedSetup] = useState<SetupOut | null>(null);
  const [showExcluded, setShowExcluded] = useState(false);

  const rate = currency === "INR" ? INR_PER_USD : 1;
  const setupMap = new Map(setups.map((s) => [s.configId, s] as const));
  const excludedSetups = setups.filter((s) => s.excluded);
  const uniqueExclusionReasons = [
    ...new Set(excludedSetups.flatMap((s) => s.excludedBy)),
  ];

  const sweetSpotSetup = sweetSpotId ? setupMap.get(sweetSpotId) ?? null : null;
  const sweetSpotRank = sweetSpotId ? rankById.get(sweetSpotId) : undefined;
  const tiedEntries =
    sweetSpotTieGroup != null
      ? setups
          .filter((s) => s.tieGroup === sweetSpotTieGroup)
          .map((s) => ({
            id: s.configId,
            rank: rankById.get(s.configId),
          }))
          .sort(
            (a, b) =>
              (a.rank ?? Number.MAX_SAFE_INTEGER) -
                (b.rank ?? Number.MAX_SAFE_INTEGER) ||
              a.id.localeCompare(b.id)
          )
      : [];
  const allTiedHaveRank = tiedEntries.every((e) => e.rank != null);
  const tiedRanks = tiedEntries.map((e) => (e.rank != null ? `#${e.rank}` : e.id));

  return (
    <div className="space-y-4">
      {provisional && (
        <div
          role="status"
          data-testid="provisional-warning"
          className="rounded-[8px] border border-status-provisional-border/40 bg-status-provisional-bg px-4 py-2.5 text-xs text-status-provisional-text"
        >
          <span className="font-semibold">
            Provisional: demand differs from the searched run.
          </span>{" "}
          <span>
            {provisionalReason || "Counterfactual parameters were applied."}
          </span>
        </div>
      )}

      <section className="overflow-hidden rounded-[10px] border border-border-hairline bg-surface shadow-xs">
        <div className="px-5 pt-[17px] pb-3">
          <SectionHeader
            eyebrow="Scenario results"
            title="Top eligible setups"
            className="mb-0"
            actions={
              <button
                type="button"
                onClick={() => setShowAllModal(true)}
                className="inline-flex min-h-[31px] items-center gap-2 rounded-[6px] border border-border-hairline bg-surface px-2.5 py-1.5 text-[12px] font-medium text-text-primary shadow-xs hover:bg-surface-raised focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring transition-colors duration-150 cursor-pointer"
              >
                <span>View all estimates</span>
                <List className="h-3.5 w-3.5 text-text-muted" aria-hidden="true" />
              </button>
            }
          />
        </div>

        {top3.length === 0 ? (
          <p className="border-t border-border-hairline px-5 py-4 text-[12px] text-text-muted">
            {uniqueExclusionReasons.length > 0
              ? `Exclusions in this scenario: ${uniqueExclusionReasons.join(" · ")}.`
              : "No eligible setups found."}
          </p>
        ) : (
          <div>
            {top3.map((item, index) => {
              const setup = setupMap.get(item.configId);
              const position = index + 1;
              const isLoss = (setup?.netValue ?? 0) < 0;
              const isGemini = setup?.options?.model?.startsWith("gemini");

              return (
                <div
                  key={item.configId}
                  data-testid={`top3-item-${position}`}
                  data-config-id={item.configId}
                  className="grid grid-cols-[18px_1fr_auto] items-center gap-2.5 border-t border-border-hairline px-5 py-2.5 sm:grid-cols-[24px_minmax(150px,1fr)_minmax(160px,1.5fr)_auto]"
                >
                  <span className="font-mono text-[11px] text-text-muted">
                    {String(position).padStart(2, "0")}
                  </span>

                  <button
                    type="button"
                    onClick={() => setup && setInspectedSetup(setup)}
                    className="flex min-w-0 items-center gap-2 text-left rounded-xs hover:opacity-85 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring cursor-pointer"
                  >
                    <span className="grid h-[27px] w-[27px] shrink-0 place-items-center rounded-[6px] border border-border-hairline bg-surface-raised text-text-muted">
                      {isGemini ? (
                        <Target className="h-[15px] w-[15px]" aria-hidden="true" />
                      ) : (
                        <Layers className="h-[15px] w-[15px]" aria-hidden="true" />
                      )}
                    </span>
                    <span className="min-w-0">
                      <span className="sr-only">Inspect </span>
                      <strong className="block truncate text-[12px] font-semibold text-text-primary">
                        {formatModelName(setup?.options, item.configId)}
                      </strong>{" "}
                      <small className="block truncate text-[10px] text-text-muted">
                        {formatSetupOptions(setup?.options, item.configId)}
                      </small>
                    </span>
                  </button>

                  <p className="col-start-2 col-end-4 row-start-2 text-[12px] text-text-secondary sm:col-auto sm:row-auto">
                    {item.reason}
                  </p>

                  <strong
                    className={cn(
                      "font-semibold tabular-nums text-[13px] whitespace-nowrap",
                      isLoss ? "text-status-failed-text" : "text-status-met-text"
                    )}
                  >
                    {setup?.netValue != null
                      ? formatCurrencyValue(setup.netValue * rate, currency)
                      : "unknown"}
                  </strong>
                </div>
              );
            })}
          </div>
        )}

        <p className="border-t border-border-hairline px-5 py-3 text-[11px] leading-normal text-text-muted">
          {tiedWithSweetSpot.length > 0 ? (
            <span data-testid="tied-warning">
              {allTiedHaveRank ? "Ranks" : "Setups"} {tiedRanks.join(", ")} share tie group{" "}
              {sweetSpotTieGroup}.
            </span>
          ) : sweetSpotTieGroup == null ? (
            <span data-testid="tie-unknown">
              The statistical tie group of this setup is not known, so no claim is made about a difference from another setup.
            </span>
          ) : (
            <span data-testid="tie-none">
              {sweetSpotRank != null ? `Rank #${sweetSpotRank}` : sweetSpotId} is the only setup in tie group {sweetSpotTieGroup}.
            </span>
          )}
          {" "}Projected net values use point estimates.
          {outcome ? ` The release decision is ${outcome.toLowerCase()}.` : ""}
        </p>

        {excludedSetups.length > 0 && (
          <div className="border-t border-border-hairline px-5 py-2.5 text-[11px]">
            <button
              type="button"
              onClick={() => setShowExcluded((v) => !v)}
              aria-expanded={showExcluded}
              className="flex w-full items-center justify-between text-text-secondary hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring rounded-xs cursor-pointer"
            >
              <span className="inline-flex items-center gap-1.5 font-medium">
                {showExcluded ? (
                  <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                ) : (
                  <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                Excluded setups ({excludedSetups.length})
              </span>
              <span className="text-text-muted">
                {showExcluded ? "Collapse" : "Show reasons"}
              </span>
            </button>

            {showExcluded && (
              <div className="mt-2.5 space-y-1.5 border-t border-border-hairline pt-2.5">
                {excludedSetups.map((s) => (
                  <div
                    key={s.configId}
                    data-testid={`excluded-setup-${s.configId}`}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-xs bg-surface-raised px-2.5 py-1.5"
                  >
                    <span className="inline-flex items-center gap-1.5 text-text-muted line-through">
                      <XCircle
                        className="h-3.5 w-3.5 text-status-failed-text"
                        aria-hidden="true"
                      />
                      <span>
                        {formatModelName(s.options, s.configId)} ·{" "}
                        {formatSetupOptions(s.options, s.configId)}
                      </span>
                    </span>
                    <StatusPill status="fails">
                      {s.excludedBy.join(" · ")}
                    </StatusPill>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </section>

      {/* All modeled setups dialog */}
      <Dialog.Root open={showAllModal} onOpenChange={setShowAllModal}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-modal bg-black/40" />
          <Dialog.Content className="fixed top-1/2 left-1/2 z-modal max-h-[85vh] w-[min(540px,92vw)] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-[12px] border border-border-hairline bg-surface shadow-dropdown focus:outline-none">
            <div className="sticky top-0 z-10 flex items-center justify-between border-b border-border-hairline bg-surface px-5 py-3.5">
              <Dialog.Title className="text-[19px] font-semibold tracking-tight text-text-primary">
                All modeled setups
              </Dialog.Title>
              <Dialog.Close asChild>
                <button
                  type="button"
                  aria-label="Close dialog"
                  className="inline-flex h-7 w-7 items-center justify-center rounded-[5px] text-text-muted hover:bg-surface-raised hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring cursor-pointer"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </button>
              </Dialog.Close>
            </div>

            <div className="space-y-4 px-5 py-4 text-[12px]">
              <Dialog.Description className="text-[11px] text-text-muted">
                search estimate (optimistic) · {volume.toLocaleString("en-US")} tasks / month · {currency}
              </Dialog.Description>
              {setups.map((r) => {
                const rank = rankById.get(r.configId);
                return (
                  <div key={r.configId} className="space-y-1.5 border-t border-border-hairline pt-3">
                    <h3 className="text-[15px] font-semibold text-text-primary">
                      {rank != null ? `#${rank} ` : ""}
                      {formatModelName(r.options, r.configId)}
                    </h3>
                    <p className="text-[11px] text-text-muted">
                      {formatSetupOptions(r.options, r.configId)} ({r.configId})
                    </p>
                    <dl className="divide-y divide-border-hairline">
                      {[
                        ["Correctness", formatPct(r.correctness, 2)],
                        ["p95 latency", r.latencyP95 != null ? `${r.latencyP95.toFixed(2)} s` : "unknown"],
                        ["Running cost", formatCurrencyValue(r.runningCost * rate, currency)],
                        ["Failure cost", formatCurrencyValue(r.failureCost * rate, currency)],
                        ["Rule-break cost", formatCurrencyValue(r.violationCost * rate, currency)],
                        ["Total cost", formatCurrencyValue(r.totalCost * rate, currency)],
                        ["Monthly net", formatCurrencyValue(r.netValue * rate, currency)],
                        ["Eligibility", r.excludedBy.join(" · ") || "Eligible"],
                      ].map(([dt, dd]) => (
                        <div key={dt} className="flex items-baseline justify-between gap-2.5 py-1.5">
                          <dt className="text-text-muted">{dt}</dt>
                          <dd className="font-medium tabular-nums text-text-primary text-right">{dd}</dd>
                        </div>
                      ))}
                    </dl>
                  </div>
                );
              })}
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>

      {/* Setup detail dialog */}
      <Dialog.Root
        open={inspectedSetup !== null}
        onOpenChange={(open) => !open && setInspectedSetup(null)}
      >
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-modal bg-black/40" />
          <Dialog.Content className="fixed top-1/2 left-1/2 z-modal max-h-[85vh] w-[min(510px,92vw)] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-[12px] border border-border-hairline bg-surface shadow-dropdown focus:outline-none">
            <div className="sticky top-0 z-10 flex items-center justify-between border-b border-border-hairline bg-surface px-5 py-3.5">
              <Dialog.Title className="text-[19px] font-semibold tracking-tight text-text-primary">
                {inspectedSetup
                  ? formatModelName(inspectedSetup.options, inspectedSetup.configId)
                  : ""}
              </Dialog.Title>
              <Dialog.Close asChild>
                <button
                  type="button"
                  aria-label="Close dialog"
                  className="inline-flex h-7 w-7 items-center justify-center rounded-[5px] text-text-muted hover:bg-surface-raised hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring cursor-pointer"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </button>
              </Dialog.Close>
            </div>

            {inspectedSetup && (
              <div className="space-y-3 px-5 py-4 text-[12px]">
                <Dialog.Description className="text-[12px] text-text-muted">
                  {formatSetupOptions(inspectedSetup.options, inspectedSetup.configId)}
                  {rankById.get(inspectedSetup.configId) != null
                    ? ` · Reported rank ${rankById.get(inspectedSetup.configId)}`
                    : ""}
                  {inspectedSetup.tieGroup != null
                    ? ` · Tie group ${inspectedSetup.tieGroup}`
                    : ""}
                </Dialog.Description>
                <p className="text-[11px] text-text-muted">search estimate (optimistic)</p>
                <dl className="divide-y divide-border-hairline">
                  {[
                    ["Correctness", formatPct(inspectedSetup.correctness, 2)],
                    ["Observed rule breaks", formatPct(inspectedSetup.violationRate, 2)],
                    [
                      "p95 latency",
                      inspectedSetup.latencyP95 != null
                        ? `${inspectedSetup.latencyP95.toFixed(2)} s`
                        : "unknown",
                    ],
                    ["Consistency", formatPct(inspectedSetup.consistency, 2)],
                    [
                      "Cost per run",
                      inspectedSetup.costPerRun != null
                        ? formatCurrencyValue(inspectedSetup.costPerRun * rate, currency, 6)
                        : "unknown",
                    ],
                    [
                      "Monthly running cost",
                      formatCurrencyValue(inspectedSetup.runningCost * rate, currency),
                    ],
                    [
                      "Monthly net value",
                      formatCurrencyValue(inspectedSetup.netValue * rate, currency),
                    ],
                    [
                      "Eligibility",
                      inspectedSetup.excludedBy.join(" · ") || "Eligible",
                    ],
                  ].map(([dt, dd]) => (
                    <div key={dt} className="flex items-baseline justify-between gap-2.5 py-1.5">
                      <dt className="text-text-muted">{dt}</dt>
                      <dd className="font-medium tabular-nums text-text-primary text-right">{dd}</dd>
                    </div>
                  ))}
                </dl>
              </div>
            )}
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
