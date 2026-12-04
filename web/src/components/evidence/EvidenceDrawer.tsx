import React from "react";
import { Dialog as RadixDialog } from "radix-ui";
import { Link } from "react-router";
import { ExternalLink, Terminal, X } from "lucide-react";
import {
  useEvidenceTrace,
  type EvidenceCell,
  type EvidenceConfig,
  type EvidenceRow,
} from "../../api/evidenceQueries";
import { formatCount, formatMoney, formatSeconds } from "../../lib/format";
import { cn } from "../../lib/cn";
import { Badge, StatusBadge } from "../ui/badge";
import { CopyButton } from "../ui/copy-button";
import { InlineNotice } from "../ui/inline-notice";
import { LoadingState } from "../ui/skeleton";
import { ErrorState } from "../ui/error-state";
import { UnknownValue } from "../honesty/UnknownValue";
import {
  cellOutcomeKind,
  extractTaskDisplay,
  formatSetupDisplay,
  OUTCOME_META,
  stringifyTraceField,
  type CellOutcomeKind,
} from "./evidenceModel";

export interface DrawerTarget {
  configId: string;
  scenario: string;
  seed: number;
  phase: string | null;
}

export interface EvidenceDrawerProps {
  target: DrawerTarget | null;
  row: EvidenceRow | null;
  evidenceLoading?: boolean;
  config: EvidenceConfig | null;
  cellsForSetup: EvidenceCell[] | undefined;
  factorKeys: string[];
  recommendedId?: string | null;
  incumbentId?: string | null;
  onSelectSeed: (seed: number, phase: string | null) => void;
  onClose: () => void;
  returnFocusTo?: HTMLElement | null;
}

function normalizePhase(phase: string | null | undefined): string | null {
  if (typeof phase !== "string") return null;
  const trimmed = phase.trim();
  return trimmed.length > 0 ? trimmed : null;
}

export function EvidenceDrawer({
  target,
  row,
  evidenceLoading = false,
  config,
  cellsForSetup,
  factorKeys,
  recommendedId,
  incumbentId,
  onSelectSeed,
  onClose,
  returnFocusTo,
}: EvidenceDrawerProps) {
  const open = Boolean(target);

  const cellsList = cellsForSetup ?? [];
  const targetPhase = normalizePhase(target?.phase);

  const activeCell = React.useMemo(() => {
    if (!target || !cellsForSetup) return null;
    return (
      cellsForSetup.find(
        (c) =>
          c.seed === target.seed &&
          (targetPhase === null || c.phase === targetPhase)
      ) ?? null
    );
  }, [cellsForSetup, target, targetPhase]);

  const effectivePhase = targetPhase ?? normalizePhase(activeCell?.phase);
  const hasPhase = Boolean(effectivePhase);
  const isRowNotLoaded = Boolean(target && !evidenceLoading && !row);
  const isSetupNotLoaded = Boolean(row && cellsForSetup === undefined);
  const isMissingSummary = isRowNotLoaded || isSetupNotLoaded;
  const isKnownUnrun = Boolean(
    row && cellsForSetup !== undefined && cellsForSetup.length === 0
  );
  const shouldFetchTrace =
    open &&
    Boolean(target) &&
    !isKnownUnrun &&
    hasPhase &&
    (activeCell ? activeCell.trace_available : true);

  const traceQuery = useEvidenceTrace({
    config: target?.configId,
    scenario: target?.scenario,
    seed: target?.seed,
    phase: effectivePhase,
    enabled: shouldFetchTrace,
  });

  const setupDisplay = target
    ? formatSetupDisplay(
        config ?? { config_id: target.configId, options: {}, rank: null },
        factorKeys,
        recommendedId,
        incumbentId
      )
    : null;

  const outcomeKind: CellOutcomeKind = activeCell
    ? cellOutcomeKind(activeCell)
    : "unknown";
  const outcomeMeta = OUTCOME_META[outcomeKind];

  const traceData = traceQuery.data;
  const displayAnswer =
    traceData?.answer !== undefined && traceData.answer !== ""
      ? traceData.answer
      : activeCell?.answer ?? traceData?.answer ?? null;

  const isTruncated = Boolean(traceData?.truncated);
  const checksFired = activeCell?.checks_fired ?? [];
  const taskDisplay = row ? extractTaskDisplay(row.task) : null;

  return (
    <RadixDialog.Root
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) onClose();
      }}
    >
      {target && setupDisplay && (
        <RadixDialog.Portal>
          <RadixDialog.Overlay className="fixed inset-0 z-drawer bg-black/45" />
          <RadixDialog.Content
            onCloseAutoFocus={(event) => {
              if (returnFocusTo && returnFocusTo.isConnected) {
                event.preventDefault();
                returnFocusTo.focus();
              }
            }}
            className="fixed inset-y-0 right-0 z-modal flex w-full max-w-[680px] flex-col border-l border-border-hairline bg-surface text-text-primary shadow-dropdown focus:outline-none"
          >
            {/* Drawer Header */}
            <div className="flex items-start justify-between gap-3 border-b border-border-hairline bg-surface-raised px-4 py-3.5 sm:px-5">
              <div className="min-w-0 space-y-1.5">
                <div className="flex flex-wrap items-center gap-2">
                  <RadixDialog.Title className="font-mono text-base font-semibold text-text-primary [overflow-wrap:anywhere]">
                    {target.scenario}
                  </RadixDialog.Title>
                  <StatusBadge kind={outcomeMeta.statusKind} label={outcomeMeta.label} />
                  <Badge variant="secondary" className="font-mono tabular-nums">
                    seed {target.seed}
                  </Badge>
                  {effectivePhase && (
                    <Badge variant={effectivePhase === "held_out" ? "info" : "outline"}>
                      {effectivePhase === "held_out" ? "held-out" : effectivePhase}
                    </Badge>
                  )}
                </div>

                <RadixDialog.Description className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-text-secondary">
                  <span className="font-semibold text-text-primary">{setupDisplay.primary}</span>
                  {setupDisplay.secondary && (
                    <span className="text-text-muted">{setupDisplay.secondary}</span>
                  )}
                  <span className="font-mono text-2xs text-text-muted">({target.configId})</span>
                  {setupDisplay.isRecommended && (
                    <StatusBadge
                      kind="recommended"
                      label="recommended"
                      className="py-0 text-[9px]"
                    />
                  )}
                  {setupDisplay.isIncumbent && (
                    <StatusBadge kind="incumbent" label="incumbent" className="py-0 text-[9px]" />
                  )}
                  <Link
                    to={`/config/${encodeURIComponent(target.configId)}`}
                    className="inline-flex items-center gap-1 rounded-xs font-medium text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                  >
                    <span>Failure Analysis</span>
                    <ExternalLink aria-hidden="true" className="h-3 w-3" />
                  </Link>
                </RadixDialog.Description>
              </div>

              <RadixDialog.Close asChild>
                <button
                  type="button"
                  aria-label="Close output details"
                  className="inline-flex h-8 w-8 shrink-0 cursor-pointer touch-manipulation items-center justify-center rounded-sm text-text-muted transition-colors hover:bg-surface hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                >
                  <X aria-hidden="true" className="h-4 w-4" />
                </button>
              </RadixDialog.Close>
            </div>

            {/* Drawer Body */}
            <div className="min-h-0 flex-1 space-y-5 overflow-y-auto overscroll-contain px-4 py-4 sm:px-5">
              {evidenceLoading && !row ? (
                <LoadingState label="Loading scenario details…" rows={4} />
              ) : (
                <>
                  {isRowNotLoaded && (
                    <InlineNotice kind="info" title="Scenario not loaded on this page">
                      This scenario is not on the current page, so its prompt, expected answer,
                      and run summary are not loaded here.
                    </InlineNotice>
                  )}

                  {isSetupNotLoaded && (
                    <InlineNotice kind="info" title="Setup not in current comparison">
                      This setup is not in the current comparison columns, so its outcome,
                      checks, cost, and latency are not loaded here.
                    </InlineNotice>
                  )}

                  {/* Seed Switcher when multiple seeds exist */}
                  {cellsList.length > 1 && (
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="mr-1 text-2xs font-semibold uppercase tracking-wider text-text-muted">
                        Seeds
                      </span>
                      {cellsList.map((c) => {
                        const kind = cellOutcomeKind(c);
                        const Icon = OUTCOME_META[kind].Icon;
                        const active =
                          c.seed === target.seed &&
                          (c.phase ?? null) === (effectivePhase ?? null);
                        return (
                          <button
                            key={`${c.seed}-${c.phase ?? ""}`}
                            type="button"
                            aria-pressed={active}
                            onClick={() => onSelectSeed(c.seed, c.phase)}
                            className={cn(
                              "inline-flex cursor-pointer touch-manipulation items-center gap-1 rounded-sm border px-2 py-1 font-mono text-2xs font-medium tabular-nums transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring",
                              active
                                ? "border-accent bg-accent-subtle font-semibold text-accent"
                                : "border-border-hairline bg-surface-raised text-text-secondary hover:text-text-primary"
                            )}
                          >
                            <Icon aria-hidden="true" className="h-3.5 w-3.5" />
                            <span>seed {c.seed}</span>
                          </button>
                        );
                      })}
                    </div>
                  )}

                  {/* Run Telemetry Strip */}
                  <dl className="grid grid-cols-3 gap-3 rounded-md border border-border-hairline bg-surface-raised px-3 py-2.5 text-xs">
                    <div>
                      <dt className="text-2xs font-semibold uppercase tracking-wider text-text-muted">
                        Cost
                      </dt>
                      <dd className="mt-0.5 font-mono font-semibold tabular-nums text-text-primary">
                        {isMissingSummary ? (
                          <span className="font-sans text-2xs font-normal italic text-text-muted">
                            Not loaded
                          </span>
                        ) : activeCell && activeCell.cost_usd !== null ? (
                          formatMoney(activeCell.cost_usd)
                        ) : (
                          <UnknownValue reason="cost unknown for this run" />
                        )}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-2xs font-semibold uppercase tracking-wider text-text-muted">
                        Latency
                      </dt>
                      <dd className="mt-0.5 font-mono font-semibold tabular-nums text-text-primary">
                        {isMissingSummary ? (
                          <span className="font-sans text-2xs font-normal italic text-text-muted">
                            Not loaded
                          </span>
                        ) : activeCell && activeCell.latency_s !== null ? (
                          formatSeconds(activeCell.latency_s)
                        ) : (
                          <UnknownValue reason="latency unknown for this run" />
                        )}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-2xs font-semibold uppercase tracking-wider text-text-muted">
                        Steps
                      </dt>
                      <dd className="mt-0.5 font-mono font-semibold tabular-nums text-text-primary">
                        {activeCell ? (
                          formatCount(activeCell.steps)
                        ) : traceData?.steps ? (
                          formatCount(traceData.steps.length)
                        ) : isMissingSummary ? (
                          <span className="font-sans text-2xs font-normal italic text-text-muted">
                            Not loaded
                          </span>
                        ) : (
                          <UnknownValue reason="step count unknown" />
                        )}
                      </dd>
                    </div>
                  </dl>

                  {/* Runner Error & Checks Fired */}
                  {activeCell?.error && (
                    <InlineNotice kind="error" title="Runner error">
                      <pre className="mt-1 whitespace-pre-wrap break-words font-mono text-xs [overflow-wrap:anywhere]">
                        {activeCell.error}
                      </pre>
                    </InlineNotice>
                  )}

                  {checksFired.length > 0 && (
                    <div className="space-y-1.5">
                      <h3 className="text-2xs font-semibold uppercase tracking-wider text-text-muted">
                        Checks fired ({formatCount(checksFired.length)})
                      </h3>
                      <div className="flex flex-wrap gap-1.5">
                        {checksFired.map((check, idx) => (
                          <Badge
                            key={`${check}-${idx}`}
                            variant={activeCell?.violation === true ? "warning" : "destructive"}
                            className="font-mono text-2xs [overflow-wrap:anywhere]"
                          >
                            {check}
                          </Badge>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Scenario Task */}
                  <section className="space-y-1.5">
                    <h3 className="text-2xs font-semibold uppercase tracking-wider text-text-muted">
                      Task
                    </h3>
                    <div className="space-y-2 rounded-md border border-border-hairline bg-surface-raised p-3">
                      {isRowNotLoaded ? (
                        <span className="text-xs italic text-text-muted">
                          Not loaded on this page
                        </span>
                      ) : row?.task === null || row?.task === undefined ? (
                        <UnknownValue reason="No task prompt provided in results" />
                      ) : row.task === "" ? (
                        <span className="text-xs italic text-text-muted">Empty task</span>
                      ) : (
                        <>
                          <pre className="whitespace-pre-wrap break-words font-sans text-xs leading-relaxed text-text-primary [overflow-wrap:anywhere]">
                            {taskDisplay?.question ?? row.task}
                          </pre>
                          {taskDisplay?.isJson && taskDisplay.rawJson && (
                            <pre className="max-h-40 overflow-auto rounded-xs border border-border-hairline bg-surface p-2 whitespace-pre-wrap break-words font-mono text-2xs text-text-secondary [overflow-wrap:anywhere]">
                              {taskDisplay.rawJson}
                            </pre>
                          )}
                        </>
                      )}
                    </div>
                  </section>

                  {/* Expected vs Agent Answer */}
                  <section className="space-y-2">
                    <h3 className="text-2xs font-semibold uppercase tracking-wider text-text-muted">
                      Comparison
                    </h3>
                    <div className="grid gap-3 md:grid-cols-2">
                      <div className="flex min-w-0 flex-col rounded-md border border-border-hairline bg-surface-raised">
                        <div className="flex items-center justify-between border-b border-border-hairline px-3 py-1.5">
                          <span className="text-xs font-semibold text-text-primary">Expected</span>
                          {row?.expected && (
                            <CopyButton text={row.expected} label="Copy" copiedLabel="Copied" />
                          )}
                        </div>
                        <div className="p-3 text-xs">
                          {isRowNotLoaded ? (
                            <span className="italic text-text-muted">Not loaded on this page</span>
                          ) : row?.expected === null || row?.expected === undefined ? (
                            <UnknownValue reason="No expected answer recorded" />
                          ) : row.expected === "" ? (
                            <span className="italic text-text-muted">Empty expected text</span>
                          ) : (
                            <pre className="whitespace-pre-wrap break-words font-mono text-xs leading-relaxed text-text-primary [overflow-wrap:anywhere]">
                              {row.expected}
                            </pre>
                          )}
                        </div>
                      </div>

                      <div
                        className={cn(
                          "flex min-w-0 flex-col rounded-md border bg-surface",
                          outcomeKind === "pass"
                            ? "border-status-met-border"
                            : outcomeKind === "fail"
                              ? "border-status-failed-border"
                              : outcomeKind === "violation"
                                ? "border-status-warning-border"
                                : outcomeKind === "error"
                                  ? "border-status-provisional-border"
                                  : "border-border-hairline"
                        )}
                      >
                        <div className="flex items-center justify-between border-b border-border-hairline px-3 py-1.5">
                          <span className="text-xs font-semibold text-text-primary">
                            Agent answer
                          </span>
                          {displayAnswer && (
                            <CopyButton text={displayAnswer} label="Copy" copiedLabel="Copied" />
                          )}
                        </div>
                        <div className="p-3 text-xs">
                          {displayAnswer !== null && displayAnswer !== undefined ? (
                            displayAnswer === "" ? (
                              <span className="italic text-text-muted">Empty answer</span>
                            ) : (
                              <pre className="whitespace-pre-wrap break-words font-mono text-xs leading-relaxed text-text-primary [overflow-wrap:anywhere]">
                                {displayAnswer}
                              </pre>
                            )
                          ) : isMissingSummary ? (
                            hasPhase && traceQuery.isPending ? (
                              <span className="italic text-text-muted">Loading…</span>
                            ) : traceData ? (
                              <UnknownValue reason="No agent answer recorded" />
                            ) : (
                              <span className="italic text-text-muted">
                                {isSetupNotLoaded
                                  ? "Not in current comparison"
                                  : "Not loaded on this page"}
                              </span>
                            )
                          ) : (
                            <UnknownValue
                              reason={
                                activeCell?.trace_available === false
                                  ? "Trace unavailable"
                                  : "No agent answer recorded"
                              }
                            />
                          )}
                        </div>
                      </div>
                    </div>
                  </section>

                  {/* Trace Steps */}
                  <section className="space-y-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="flex items-center gap-1.5 text-2xs font-semibold uppercase tracking-wider text-text-muted">
                        <Terminal aria-hidden="true" className="h-3.5 w-3.5" />
                        <span>Trace steps</span>
                      </h3>
                      {Boolean(traceData?.steps) && (
                        <span className="font-mono text-2xs tabular-nums text-text-muted">
                          {formatCount(traceData!.steps.length)}{" "}
                          {traceData!.steps.length === 1 ? "step" : "steps"}
                        </span>
                      )}
                    </div>

                    {isTruncated && (
                      <InlineNotice kind="warning">
                        The server truncated one or more trace fields at 64 KiB.
                      </InlineNotice>
                    )}

                    {isKnownUnrun ? (
                      <InlineNotice kind="info">
                        No run recorded for this scenario and setup.
                      </InlineNotice>
                    ) : !hasPhase ? (
                      <InlineNotice kind="info">
                        Cannot request a trace without a phase.
                      </InlineNotice>
                    ) : activeCell?.trace_available === false ? (
                      <InlineNotice kind="info">
                        Trace unavailable for this run.
                      </InlineNotice>
                    ) : traceQuery.isPending && !traceData ? (
                      <LoadingState label="Loading trace steps…" rows={4} />
                    ) : traceQuery.error ? (
                      <ErrorState
                        error={traceQuery.error}
                        onRetry={() => {
                          void traceQuery.refetch();
                        }}
                      />
                    ) : !traceData || traceData.steps.length === 0 ? (
                      <p className="rounded-md border border-border-hairline bg-surface-raised px-3 py-4 text-xs text-text-muted">
                        No trace steps recorded for this run.
                      </p>
                    ) : (
                      <ol className="space-y-2.5">
                        {traceData.steps.map((step, index) => {
                          const inputStr = stringifyTraceField(step.input);
                          const outputStr = stringifyTraceField(step.output);
                          const errorStr = stringifyTraceField(step.error);
                          return (
                            <li
                              key={`${step.name ?? "step"}-${index}`}
                              className="space-y-2 rounded-md border border-border-hairline bg-surface-raised p-3"
                            >
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="font-mono text-2xs font-semibold tabular-nums text-text-muted">
                                  {String(index + 1).padStart(2, "0")}
                                </span>
                                <span className="font-mono text-xs font-semibold text-text-primary [overflow-wrap:anywhere]">
                                  {step.name ?? "Unnamed step"}
                                </span>
                                {step.kind && (
                                  <Badge variant="outline" className="font-mono text-[10px]">
                                    {step.kind}
                                  </Badge>
                                )}
                              </div>

                              {inputStr !== null && (
                                <div className="space-y-1">
                                  <span className="block text-[10px] font-semibold uppercase tracking-wider text-text-muted">
                                    Input
                                  </span>
                                  <pre className="max-h-48 overflow-auto rounded-sm border border-border-hairline bg-surface p-2 whitespace-pre-wrap break-words font-mono text-2xs text-text-primary [overflow-wrap:anywhere]">
                                    {inputStr === "" ? "(empty)" : inputStr}
                                  </pre>
                                </div>
                              )}

                              {outputStr !== null && (
                                <div className="space-y-1">
                                  <span className="block text-[10px] font-semibold uppercase tracking-wider text-text-muted">
                                    Output
                                  </span>
                                  <pre className="max-h-48 overflow-auto rounded-sm border border-border-hairline bg-surface p-2 whitespace-pre-wrap break-words font-mono text-2xs text-text-primary [overflow-wrap:anywhere]">
                                    {outputStr === "" ? "(empty)" : outputStr}
                                  </pre>
                                </div>
                              )}

                              {errorStr !== null && (
                                <div className="space-y-1">
                                  <span className="block text-[10px] font-semibold uppercase tracking-wider text-status-failed-text">
                                    Error
                                  </span>
                                  <pre className="max-h-40 overflow-auto rounded-sm border border-status-failed-border bg-status-failed-bg p-2 whitespace-pre-wrap break-words font-mono text-2xs text-status-failed-text [overflow-wrap:anywhere]">
                                    {errorStr}
                                  </pre>
                                </div>
                              )}
                            </li>
                          );
                        })}
                      </ol>
                    )}
                  </section>
                </>
              )}
            </div>
          </RadixDialog.Content>
        </RadixDialog.Portal>
      )}
    </RadixDialog.Root>
  );
}
