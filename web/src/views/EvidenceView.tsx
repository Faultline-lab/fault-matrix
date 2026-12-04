import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { AlertOctagon, ChevronsDownUp, ChevronsUpDown, FileText, Search, X } from "lucide-react";
import {
  DEFAULT_SCENARIOS_LIMIT,
  MAX_EVIDENCE_CONFIGS,
  useEvidence,
  type EvidenceConfig,
} from "../api/evidenceQueries";
import { ApiError } from "../api/client";
import { useResults } from "../api/queries";
import { useStoredLeaderboard } from "../api/whatIfQueries";
import { useTitle } from "../lib/useTitle";
import { formatCount } from "../lib/format";
import { cn } from "../lib/cn";
import { PageHeader } from "../components/ui/page-header";
import { QueryBoundary } from "../components/ui/query-boundary";
import { errorMessage } from "../components/ui/error-state";
import { LoadingState } from "../components/ui/skeleton";
import { EmptyState } from "../components/ui/empty-state";
import { Button } from "../components/ui/button";
import { Pager } from "../components/Pager";
import { SetupPicker } from "../components/evidence/SetupPicker";
import { EvidenceGrid } from "../components/evidence/EvidenceGrid";
import {
  EvidenceDrawer,
  type DrawerTarget,
} from "../components/evidence/EvidenceDrawer";
import {
  EVIDENCE_FILTERS,
  filterLoadedRows,
  type EvidenceFilter,
} from "../components/evidence/evidenceModel";

function readOffset(raw: string | null): number {
  return raw ? Math.max(0, parseInt(raw, 10) || 0) : 0;
}

function readFilter(raw: string | null): EvidenceFilter {
  if (
    raw === "failures" ||
    raw === "rule_breaks" ||
    raw === "errors" ||
    raw === "different"
  ) {
    return raw;
  }
  return "all";
}

function readConfigs(raw: string | null): string[] {
  if (!raw) return [];
  const seen = new Set<string>();
  const list: string[] = [];
  for (const part of raw.split(",")) {
    const trimmed = part.trim();
    if (trimmed && !seen.has(trimmed)) {
      seen.add(trimmed);
      list.push(trimmed);
      if (list.length >= MAX_EVIDENCE_CONFIGS) break;
    }
  }
  return list;
}

function readDrawerTarget(params: URLSearchParams): DrawerTarget | null {
  const configId = params.get("drawer_config");
  const scenario = params.get("drawer_scenario");
  if (!configId || !scenario) return null;
  const seedRaw = params.get("drawer_seed");
  const parsedSeed = seedRaw !== null ? parseInt(seedRaw, 10) : 0;
  const seed = Number.isFinite(parsedSeed) ? parsedSeed : 0;
  const phaseRaw = params.get("drawer_phase");
  const phase = phaseRaw && phaseRaw.length > 0 ? phaseRaw : null;
  return { configId, scenario, seed, phase };
}

export function EvidenceView() {
  useTitle("Outputs");

  const [searchParams, setSearchParams] = useSearchParams();
  const offset = readOffset(searchParams.get("offset"));
  const filter = readFilter(searchParams.get("filter"));
  const urlQuery = searchParams.get("q") ?? "";
  const explicitConfigs = useMemo(
    () => readConfigs(searchParams.get("configs")),
    [searchParams]
  );
  const globalExpanded = searchParams.get("expanded") === "1";
  const drawerTarget = useMemo(
    () => readDrawerTarget(searchParams),
    [searchParams]
  );

  const [expandedRows, setExpandedRows] = useState<Set<string>>(() => new Set());
  const drawerOpenerRef = useRef<HTMLElement | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const searchInputId = useId();

  const { data: results } = useResults();
  const { data: leaderboard } = useStoredLeaderboard();
  const evidenceQuery = useEvidence({
    scenariosOffset: offset,
    scenariosLimit: DEFAULT_SCENARIOS_LIMIT,
    configs: explicitConfigs,
  });

  const { data: rawEvidence, error, isPending, isFetching, refetch } = evidenceQuery;
  const outOfRange = Boolean(
    rawEvidence &&
      !evidenceQuery.isPlaceholderData &&
      (rawEvidence.total_scenarios <= 0
        ? offset !== 0
        : offset >= rawEvidence.total_scenarios)
  );
  const isEmptyPlaceholder = Boolean(
    rawEvidence &&
      evidenceQuery.isPlaceholderData &&
      rawEvidence.rows.length === 0 &&
      offset > 0
  );
  const evidence = error || outOfRange || isEmptyPlaceholder ? undefined : rawEvidence;

  const factorKeys = useMemo(
    () => Object.keys(results?.factors ?? {}),
    [results?.factors]
  );
  const recommendedId = results?.recommendation?.config_id ?? null;
  const incumbentId = results?.incumbent?.config_id ?? null;

  // Merge ranked setups from leaderboard with any configs returned by /api/evidence
  const availableConfigs = useMemo<EvidenceConfig[]>(() => {
    const byId = new Map<string, EvidenceConfig>();
    for (const item of leaderboard?.items ?? []) {
      byId.set(item.config_id, {
        config_id: item.config_id,
        options: item.options ?? null,
        rank: item.rank ?? null,
      });
    }
    for (const cfg of evidence?.configs ?? []) {
      if (!byId.has(cfg.config_id)) {
        byId.set(cfg.config_id, cfg);
      }
    }
    return Array.from(byId.values());
  }, [leaderboard?.items, evidence?.configs]);

  const activeConfigs = useMemo(() => evidence?.configs ?? [], [evidence?.configs]);
  const visibleConfigIds = useMemo(
    () => activeConfigs.map((c) => c.config_id),
    [activeConfigs]
  );
  const selectedConfigIds = useMemo(
    () =>
      explicitConfigs.length > 0
        ? explicitConfigs
        : visibleConfigIds.slice(0, MAX_EVIDENCE_CONFIGS),
    [explicitConfigs, visibleConfigIds]
  );

  const loadedRows = useMemo(() => evidence?.rows ?? [], [evidence?.rows]);
  const filteredRows = useMemo(
    () => filterLoadedRows(loadedRows, visibleConfigIds, filter, urlQuery),
    [loadedRows, visibleConfigIds, filter, urlQuery]
  );

  // Recover out-of-range offsets (e.g. deep-linked past end or after rerun) to a valid page.
  useEffect(() => {
    if (!rawEvidence || evidenceQuery.isPlaceholderData) return;
    const total = rawEvidence.total_scenarios;
    if (total <= 0) {
      if (offset !== 0) {
        setSearchParams(
          (prev) => {
            const next = new URLSearchParams(prev);
            next.delete("offset");
            return next;
          },
          { replace: true }
        );
      }
      return;
    }
    if (offset >= total) {
      const lastPageOffset =
        Math.floor((total - 1) / DEFAULT_SCENARIOS_LIMIT) * DEFAULT_SCENARIOS_LIMIT;
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (lastPageOffset > 0) next.set("offset", String(lastPageOffset));
          else next.delete("offset");
          return next;
        },
        { replace: true }
      );
    }
  }, [rawEvidence, evidenceQuery.isPlaceholderData, offset, setSearchParams]);

  useEffect(() => {
    const onSlash = (event: KeyboardEvent) => {
      if (event.key !== "/" || event.metaKey || event.ctrlKey || event.altKey) {
        return;
      }
      const target = event.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (
        tag === "input" ||
        tag === "textarea" ||
        tag === "select" ||
        target?.isContentEditable
      ) {
        return;
      }
      if (drawerTarget || document.querySelector('[role="dialog"]')) {
        return;
      }
      if (!searchInputRef.current) return;
      event.preventDefault();
      searchInputRef.current.focus();
    };
    window.addEventListener("keydown", onSlash);
    return () => window.removeEventListener("keydown", onSlash);
  }, [drawerTarget]);

  const updateParams = (
    mutate: (next: URLSearchParams) => void,
    options?: { replace?: boolean }
  ) => {
    const next = new URLSearchParams(searchParams);
    mutate(next);
    setSearchParams(next, options);
  };

  const handleFilterChange = (nextFilter: EvidenceFilter) => {
    updateParams(
      (next) => {
        if (nextFilter === "all") next.delete("filter");
        else next.set("filter", nextFilter);
      },
      { replace: true }
    );
  };

  const handleQueryChange = (nextQuery: string) => {
    updateParams(
      (next) => {
        if (nextQuery) next.set("q", nextQuery);
        else next.delete("q");
      },
      { replace: true }
    );
  };

  const handleConfigsChange = (nextIds: string[]) => {
    const capped = nextIds.slice(0, MAX_EVIDENCE_CONFIGS);
    updateParams((next) => {
      if (capped.length === 0) next.delete("configs");
      else next.set("configs", capped.join(","));
    });
  };

  const handleResetDefaultConfigs = () => {
    updateParams((next) => {
      next.delete("configs");
    });
  };

  const handleToggleGlobalExpand = () => {
    updateParams((next) => {
      if (globalExpanded) next.delete("expanded");
      else next.set("expanded", "1");
    });
    if (globalExpanded) {
      setExpandedRows(new Set());
    }
  };

  const handleToggleRowExpand = (scenario: string) => {
    if (globalExpanded) {
      const nextSet = new Set(
        loadedRows.map((r) => r.scenario).filter((s) => s !== scenario)
      );
      setExpandedRows(nextSet);
      updateParams((next) => {
        next.delete("expanded");
      });
      return;
    }
    setExpandedRows((prev) => {
      const next = new Set(prev);
      if (next.has(scenario)) next.delete(scenario);
      else next.add(scenario);
      return next;
    });
  };

  const handleOffsetChange = (newOffset: number) => {
    updateParams((next) => {
      if (newOffset > 0) next.set("offset", String(newOffset));
      else next.delete("offset");
    });
  };

  const handleInspectCell = (target: DrawerTarget, openerEl: HTMLElement) => {
    drawerOpenerRef.current = openerEl;
    updateParams((next) => {
      next.set("drawer_config", target.configId);
      next.set("drawer_scenario", target.scenario);
      next.set("drawer_seed", String(target.seed));
      if (target.phase) next.set("drawer_phase", target.phase);
      else next.delete("drawer_phase");
    });
  };

  const handleDrawerSeedChange = (seed: number, phase: string | null) => {
    updateParams((next) => {
      next.set("drawer_seed", String(seed));
      if (phase) next.set("drawer_phase", phase);
      else next.delete("drawer_phase");
    });
  };

  const handleCloseDrawer = () => {
    updateParams((next) => {
      next.delete("drawer_config");
      next.delete("drawer_scenario");
      next.delete("drawer_seed");
      next.delete("drawer_phase");
    });
  };

  const clearFilters = () => {
    updateParams(
      (next) => {
        next.delete("filter");
        next.delete("q");
      },
      { replace: true }
    );
  };

  const drawerRow = useMemo(() => {
    if (!drawerTarget) return null;
    return loadedRows.find((r) => r.scenario === drawerTarget.scenario) ?? null;
  }, [drawerTarget, loadedRows]);

  const drawerConfig = useMemo(() => {
    if (!drawerTarget) return null;
    return (
      activeConfigs.find((c) => c.config_id === drawerTarget.configId) ??
      availableConfigs.find((c) => c.config_id === drawerTarget.configId) ??
      null
    );
  }, [drawerTarget, activeConfigs, availableConfigs]);

  const drawerCells = useMemo(() => {
    if (!drawerTarget || !drawerRow) return undefined;
    return Object.hasOwn(drawerRow.cells, drawerTarget.configId)
      ? drawerRow.cells[drawerTarget.configId]
      : undefined;
  }, [drawerTarget, drawerRow]);

  const hasActiveFilterOrSearch = filter !== "all" || urlQuery.trim().length > 0;
  const totalScenarios = evidence?.total_scenarios ?? 0;
  const isStaleConfigsError =
    explicitConfigs.length > 0 &&
    error instanceof ApiError &&
    error.status === 404;

  return (
    <section data-ready={evidence ? true : undefined} className="space-y-5">
      <PageHeader
        eyebrow="Analysis & exploration"
        title="Outputs"
        description="Compare agent answers, failed checks, and trace steps across scenarios and setups."
      />

      {isStaleConfigsError ? (
        <div
          role="alert"
          aria-live="assertive"
          className="mx-auto my-8 max-w-lg rounded-md border border-status-failed-border bg-surface p-5 text-center shadow-xs"
        >
          <AlertOctagon
            aria-hidden="true"
            className="mx-auto mb-2 h-6 w-6 text-status-failed-text"
          />
          <p className="text-sm font-semibold text-text-primary">
            Selected setups are unavailable
          </p>
          <pre className="my-3 overflow-x-auto rounded-sm border border-border-hairline bg-surface-raised p-3 text-left font-mono text-2xs text-status-failed-text">
            {errorMessage(error)}
          </pre>
          <div className="flex flex-wrap items-center justify-center gap-2">
            <Button
              variant="primary"
              size="sm"
              onClick={handleResetDefaultConfigs}
            >
              Reset to default setups
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                void refetch();
              }}
            >
              Retry
            </Button>
          </div>
        </div>
      ) : (
        <QueryBoundary
          pending={(isPending && !evidence) || outOfRange || isEmptyPlaceholder}
          error={error ?? undefined}
          onRetry={() => {
            void refetch();
          }}
          skeleton={<LoadingState rows={10} />}
        >
        {evidence && (
          <div className="space-y-3.5">
            {/* Toolbar: Filters, Search, Setup Picker, Expand/Collapse */}
            <div className="rounded-[10px] border border-border-hairline bg-surface p-3 shadow-xs space-y-2.5">
              <div className="flex flex-wrap items-center gap-2.5">
                <div
                  role="group"
                  aria-label="Filter loaded rows by outcome"
                  className="flex flex-wrap items-center gap-1 rounded-md border border-border-hairline bg-surface-raised p-0.5"
                >
                  {EVIDENCE_FILTERS.map((opt) => {
                    const active = filter === opt.value;
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        aria-pressed={active}
                        onClick={() => handleFilterChange(opt.value)}
                        className={cn(
                          "cursor-pointer touch-manipulation rounded-sm px-2.5 py-1 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring",
                          active
                            ? "bg-surface text-text-primary shadow-xs font-semibold"
                            : "text-text-muted hover:text-text-primary"
                        )}
                      >
                        {opt.label}
                      </button>
                    );
                  })}
                </div>

                <div className="flex h-8 w-full basis-full min-w-0 items-center gap-2 rounded-sm border border-border-default bg-surface px-2.5 text-text-muted focus-within:ring-2 focus-within:ring-focus-ring sm:basis-auto sm:w-auto sm:min-w-[180px] sm:max-w-xs sm:flex-1">
                  <label
                    htmlFor={searchInputId}
                    className="flex min-w-0 flex-1 cursor-text items-center gap-2"
                  >
                    <Search aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
                    <input
                      id={searchInputId}
                      ref={searchInputRef}
                      type="search"
                      name="evidence-search"
                      autoComplete="off"
                      spellCheck={false}
                      value={urlQuery}
                      onChange={(event) => handleQueryChange(event.target.value)}
                      onKeyDown={(event) => {
                        if (event.key === "Escape") {
                          handleQueryChange("");
                        }
                      }}
                      aria-label="Filter loaded outputs"
                      placeholder="Filter loaded scenarios, answers…"
                      className="min-w-0 flex-1 bg-transparent text-xs text-text-primary outline-none placeholder:text-text-muted"
                    />
                  </label>
                  {urlQuery ? (
                    <button
                      type="button"
                      aria-label="Clear search"
                      onClick={() => handleQueryChange("")}
                      className="inline-flex h-5 w-5 shrink-0 cursor-pointer items-center justify-center rounded-xs text-text-muted hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                    >
                      <X aria-hidden="true" className="h-3 w-3" />
                    </button>
                  ) : (
                    <kbd
                      aria-hidden="true"
                      className="hidden sm:inline-block rounded-xs border border-border-hairline bg-surface-raised px-1 font-mono text-[10px] text-text-muted"
                    >
                      /
                    </kbd>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2 sm:ml-auto">
                  <SetupPicker
                    availableConfigs={availableConfigs}
                    selectedIds={selectedConfigIds}
                    hasExplicitSelection={explicitConfigs.length > 0}
                    factorKeys={factorKeys}
                    recommendedId={recommendedId}
                    incumbentId={incumbentId}
                    onChangeSelection={handleConfigsChange}
                    onResetDefault={handleResetDefaultConfigs}
                  />

                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={handleToggleGlobalExpand}
                    className="h-8 gap-1.5 border-border-hairline bg-surface text-xs"
                  >
                    {globalExpanded ? (
                      <>
                        <ChevronsDownUp aria-hidden="true" className="h-3.5 w-3.5" />
                        <span>Collapse all</span>
                      </>
                    ) : (
                      <>
                        <ChevronsUpDown aria-hidden="true" className="h-3.5 w-3.5" />
                        <span>Expand all</span>
                      </>
                    )}
                  </Button>
                </div>
              </div>

              {/* Honest loaded-rows-only scope disclosure */}
              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border-hairline pt-2 text-2xs text-text-muted">
                <p>
                  <span className="font-medium text-text-secondary">
                    Filtering loaded rows only:
                  </span>{" "}
                  showing{" "}
                  <span className="font-mono font-semibold tabular-nums text-text-primary">
                    {formatCount(filteredRows.length)}
                  </span>{" "}
                  of{" "}
                  <span className="font-mono tabular-nums text-text-primary">
                    {formatCount(loadedRows.length)}
                  </span>{" "}
                  loaded scenarios on this page (
                  <span className="font-mono tabular-nums">
                    {formatCount(totalScenarios)}
                  </span>{" "}
                  total).
                </p>

                {isFetching && (
                  <span aria-live="polite" className="font-medium text-accent">
                    Updating…
                  </span>
                )}
              </div>
            </div>

            {/* Grid or Empty States */}
            {totalScenarios === 0 || (loadedRows.length === 0 && offset === 0) ? (
              <EmptyState
                icon={FileText}
                title="No outputs recorded"
                description="This evaluation result has no scenario outputs to display."
              />
            ) : activeConfigs.length === 0 ? (
              <EmptyState
                icon={FileText}
                title="No setups to compare"
                description="Choose at least one setup from the setup picker to inspect its outputs."
                action={
                  explicitConfigs.length > 0 ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={handleResetDefaultConfigs}
                    >
                      Reset to default setups
                    </Button>
                  ) : undefined
                }
              />
            ) : loadedRows.length === 0 ? (
              <EmptyState
                icon={FileText}
                title="No scenarios on this page"
                description="This offset starts past the last scenario in the evaluation."
                action={
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => handleOffsetChange(0)}
                  >
                    First page
                  </Button>
                }
              />
            ) : filteredRows.length === 0 ? (
              <EmptyState
                icon={FileText}
                title="No matching loaded scenarios"
                description={
                  hasActiveFilterOrSearch
                    ? `0 of ${formatCount(loadedRows.length)} loaded scenarios on this page match your filter. Clear filters or check another page.`
                    : "No loaded scenarios match."
                }
                action={
                  hasActiveFilterOrSearch ? (
                    <Button variant="secondary" size="sm" onClick={clearFilters}>
                      Clear filters
                    </Button>
                  ) : undefined
                }
              />
            ) : (
              <EvidenceGrid
                configs={activeConfigs}
                rows={filteredRows}
                allLoadedRows={loadedRows}
                factorKeys={factorKeys}
                recommendedId={recommendedId}
                incumbentId={incumbentId}
                globalExpanded={globalExpanded}
                expandedRows={expandedRows}
                onToggleRowExpand={handleToggleRowExpand}
                onInspectCell={handleInspectCell}
              />
            )}

            {totalScenarios > 0 && loadedRows.length > 0 && (
              <Pager
                total={totalScenarios}
                offset={offset}
                limit={DEFAULT_SCENARIOS_LIMIT}
                onOffsetChange={handleOffsetChange}
                label="Scenarios pagination"
              />
            )}
          </div>
        )}
      </QueryBoundary>
      )}

      <EvidenceDrawer
        target={drawerTarget}
        row={drawerRow}
        evidenceLoading={isPending && !evidence}
        config={drawerConfig}
        cellsForSetup={drawerCells}
        factorKeys={factorKeys}
        recommendedId={recommendedId}
        incumbentId={incumbentId}
        onSelectSeed={handleDrawerSeedChange}
        onClose={handleCloseDrawer}
        returnFocusTo={drawerOpenerRef.current}
      />
    </section>
  );
}

export default EvidenceView;
