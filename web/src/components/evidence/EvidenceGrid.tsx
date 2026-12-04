import React, { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { ChevronDown, ChevronRight, GitCompare } from "lucide-react";
import type {
  EvidenceCell,
  EvidenceConfig,
  EvidenceRow,
} from "../../api/evidenceQueries";
import { formatCount, formatMoney, formatSeconds } from "../../lib/format";
import { cn } from "../../lib/cn";
import { StatusBadge } from "../ui/badge";
import { ScrollRegion } from "../ui/scroll-region";
import { UnknownValue } from "../honesty/UnknownValue";
import {
  cellOutcomeKind,
  extractTaskDisplay,
  formatSetupDisplay,
  OUTCOME_META,
  pickDefaultSeedIndex,
  rowHasDifferentOutputs,
  summarizeCellSeeds,
  summarizeSetupColumn,
  type SetupDisplay,
} from "./evidenceModel";
import type { DrawerTarget } from "./EvidenceDrawer";

export interface EvidenceGridProps {
  configs: EvidenceConfig[];
  rows: EvidenceRow[];
  allLoadedRows: EvidenceRow[];
  factorKeys: string[];
  recommendedId?: string | null;
  incumbentId?: string | null;
  globalExpanded: boolean;
  expandedRows: Set<string>;
  onToggleRowExpand: (scenario: string) => void;
  onInspectCell: (target: DrawerTarget, openerEl: HTMLElement) => void;
}

function buildCellInspectLabel(
  scenario: string,
  display: SetupDisplay,
  cell: EvidenceCell
): string {
  const outcome = OUTCOME_META[cellOutcomeKind(cell)].label;
  const setup = display.secondary
    ? `${display.primary} (${display.secondary})`
    : display.primary;
  const checks = cell.checks_fired ?? [];
  const checksPart =
    checks.length > 0 ? `, failed checks: ${checks.join(", ")}` : "";
  return `Inspect ${scenario} for ${setup}, seed ${cell.seed}, ${outcome}${checksPart}`;
}

function CellRunBody({
  cell,
  expanded,
  seedLine,
}: {
  cell: EvidenceCell;
  expanded: boolean;
  seedLine?: string | null;
}) {
  const kind = cellOutcomeKind(cell);
  const meta = OUTCOME_META[kind];
  const checks = cell.checks_fired ?? [];
  const visibleChecks = expanded ? checks : checks.slice(0, 2);
  const extraChecks = checks.length - visibleChecks.length;

  return (
    <span className="block min-w-0 space-y-1.5 text-left">
      <span className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <span className="inline-flex flex-wrap items-center gap-1.5">
          <StatusBadge
            kind={meta.statusKind}
            label={meta.label}
            className="px-2 py-0.5 text-2xs font-bold"
          />
          {cell.phase && (
            <span className="rounded-xs border border-border-hairline bg-surface-raised px-1 py-px text-[10px] font-medium text-text-muted">
              {cell.phase === "held_out" ? "held-out" : cell.phase}
            </span>
          )}
        </span>
        <span className="inline-flex flex-wrap items-center gap-x-1 gap-y-0.5 font-mono text-[10px] tabular-nums text-text-muted">
          {cell.latency_s !== null && (
            <>
              <span>{formatSeconds(cell.latency_s)}</span>
              <span aria-hidden="true">·</span>
            </>
          )}
          {cell.cost_usd !== null && (
            <>
              <span>{formatMoney(cell.cost_usd)}</span>
              <span aria-hidden="true">·</span>
            </>
          )}
          <span>
            {formatCount(cell.steps)} {cell.steps === 1 ? "step" : "steps"}
          </span>
        </span>
      </span>

      {seedLine && (
        <span className="block text-[10px] font-medium text-text-secondary [overflow-wrap:anywhere]">
          {seedLine}
        </span>
      )}

      {cell.error !== null && cell.error !== undefined && (
        <span
          className={cn(
            "block rounded-sm border border-status-provisional-border bg-status-provisional-bg px-2 py-1 font-mono text-2xs text-status-provisional-text [overflow-wrap:anywhere]",
            !expanded && "line-clamp-3"
          )}
        >
          {cell.error}
        </span>
      )}

      {cell.answer !== null && cell.answer !== undefined ? (
        cell.answer === "" ? (
          <span className="block text-xs italic text-text-muted">Empty answer</span>
        ) : (
          <span className="block w-full min-w-0 whitespace-pre-wrap break-words text-xs leading-relaxed text-text-primary [overflow-wrap:anywhere]">
            {cell.answer}
          </span>
        )
      ) : cell.error === null ? (
        <span className="block text-xs text-text-muted">
          <UnknownValue />
        </span>
      ) : null}

      {checks.length > 0 && (
        <span className="flex flex-wrap items-center gap-1 pt-0.5">
          {visibleChecks.map((check, i) => (
            <span
              key={`${check}-${i}`}
              className={cn(
                "inline-block max-w-full rounded-xs border px-1.5 py-px font-mono text-[10px] [overflow-wrap:anywhere]",
                cell.violation === true
                  ? "border-status-warning-border bg-status-warning-bg text-status-warning-text"
                  : "border-status-failed-border bg-status-failed-bg text-status-failed-text"
              )}
            >
              {check}
            </span>
          ))}
          {extraChecks > 0 && (
            <span className="font-mono text-[10px] text-text-muted">
              +{extraChecks} more
            </span>
          )}
        </span>
      )}
    </span>
  );
}

export function EvidenceGrid({
  configs,
  rows,
  allLoadedRows,
  factorKeys,
  recommendedId,
  incumbentId,
  globalExpanded,
  expandedRows,
  onToggleRowExpand,
  onInspectCell,
}: EvidenceGridProps) {
  const tableRef = useRef<HTMLTableElement | null>(null);
  const [activePos, setActivePos] = useState<{ row: number; col: number }>({
    row: 0,
    col: 0,
  });
  const [selectedSeedByCell, setSelectedSeedByCell] = useState<Record<string, number>>({});

  const activeRow = rows.length > 0 ? Math.min(activePos.row, rows.length - 1) : 0;
  const activeCol = configs.length > 0 ? Math.min(activePos.col, configs.length - 1) : 0;

  useEffect(() => {
    setActivePos((prev) => {
      const maxRow = Math.max(0, rows.length - 1);
      const maxCol = Math.max(0, configs.length - 1);
      const nextRow = Math.min(prev.row, maxRow);
      const nextCol = Math.min(prev.col, maxCol);
      return nextRow === prev.row && nextCol === prev.col
        ? prev
        : { row: nextRow, col: nextCol };
    });
  }, [rows.length, configs.length]);

  const columnMeta = useMemo(() => {
    return configs.map((cfg) => ({
      config: cfg,
      display: formatSetupDisplay(cfg, factorKeys, recommendedId, incumbentId),
      summary: summarizeSetupColumn(allLoadedRows, cfg.config_id),
    }));
  }, [configs, allLoadedRows, factorKeys, recommendedId, incumbentId]);

  const configIds = useMemo(() => configs.map((c) => c.config_id), [configs]);

  const moveFocus = (nextRow: number, nextCol: number) => {
    if (rows.length === 0 || configs.length === 0) return;
    const clampedRow = Math.max(0, Math.min(rows.length - 1, nextRow));
    const clampedCol = Math.max(0, Math.min(configs.length - 1, nextCol));
    setActivePos({ row: clampedRow, col: clampedCol });
    const target = tableRef.current?.querySelector<HTMLElement>(
      `[data-grid-cell="${clampedRow}-${clampedCol}"]`
    );
    target?.focus();
    target?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  };

  const handleCellKeyDown = (
    event: React.KeyboardEvent<HTMLButtonElement>,
    rowIndex: number,
    colIndex: number
  ) => {
    const moves: Record<string, [number, number]> = {
      ArrowUp: [-1, 0],
      ArrowDown: [1, 0],
      ArrowLeft: [0, -1],
      ArrowRight: [0, 1],
    };
    if (event.key in moves) {
      event.preventDefault();
      const [dr, dc] = moves[event.key]!;
      moveFocus(rowIndex + dr, colIndex + dc);
      return;
    }
    if (event.key === "Home") {
      event.preventDefault();
      moveFocus(event.ctrlKey ? 0 : rowIndex, 0);
      return;
    }
    if (event.key === "End") {
      event.preventDefault();
      moveFocus(event.ctrlKey ? rows.length - 1 : rowIndex, configs.length - 1);
    }
  };

  return (
    <div className="overflow-hidden rounded-[10px] border border-border-hairline bg-surface shadow-xs [--ev-scen:120px] sm:[--ev-scen:180px] lg:[--ev-scen:200px] xl:[--ev-scen:230px] [--ev-col:206px] sm:[--ev-col:280px] lg:[--ev-col:300px] xl:[--ev-col:312px]">
      <ScrollRegion
        label="Scenario outputs matrix"
        className="[&>div:first-child]:max-h-[72vh] [&>div:first-child]:overflow-y-auto [&>div:first-child]:focus-visible:ring-inset"
      >
        <table
          ref={tableRef}
          role="grid"
          aria-label="Scenario outputs"
          aria-rowcount={rows.length + 1}
          aria-colcount={configs.length + 1}
          style={{ width: `calc(var(--ev-scen) + ${configs.length} * var(--ev-col))` }}
          className="table-fixed border-separate border-spacing-0 text-left text-xs"
        >
          <colgroup>
            <col className="w-[var(--ev-scen)]" />
            {configs.map((cfg) => (
              <col key={cfg.config_id} className="w-[var(--ev-col)]" />
            ))}
          </colgroup>

          <thead>
            <tr>
              <th
                scope="col"
                className="sticky left-0 top-0 z-30 w-[var(--ev-scen)] min-w-[var(--ev-scen)] max-w-[var(--ev-scen)] border-b border-r border-border-default bg-surface-raised px-2.5 py-2.5 align-bottom shadow-[4px_0_8px_-4px_rgba(16,44,30,0.08)] sm:px-3"
              >
                <div className="space-y-0.5">
                  <span className="block text-[10px] font-semibold uppercase tracking-wider text-text-secondary">
                    Scenario
                  </span>
                  <span className="block text-2xs font-normal text-text-muted">
                    Question &amp; expected
                  </span>
                </div>
              </th>

              {columnMeta.map(({ config, display, summary }) => {
                const total = summary.totalRuns;
                const passPct = total > 0 ? (summary.pass / total) * 100 : 0;
                const warnPct = total > 0 ? (summary.violation / total) * 100 : 0;
                const errPct = total > 0 ? (summary.error / total) * 100 : 0;
                const failPct = total > 0 ? (summary.fail / total) * 100 : 0;

                return (
                  <th
                    key={config.config_id}
                    scope="col"
                    className="sticky top-0 z-20 w-[var(--ev-col)] min-w-[var(--ev-col)] max-w-[var(--ev-col)] border-b border-r border-border-default bg-surface-raised px-3 py-2.5 align-top last:border-r-0"
                  >
                    <div className="space-y-1.5">
                      <div className="flex flex-wrap items-start justify-between gap-1.5">
                        <div className="min-w-0">
                          <Link
                            to={`/config/${encodeURIComponent(config.config_id)}`}
                            title={display.fullLabel}
                            className="block truncate rounded-xs text-xs font-semibold text-text-primary hover:text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                          >
                            {display.primary}
                          </Link>
                          {display.secondary ? (
                            <span
                              title={display.fullLabel}
                              className="block truncate text-2xs font-normal text-text-muted"
                            >
                              {display.secondary}
                            </span>
                          ) : (
                            <span className="block truncate font-mono text-2xs font-normal text-text-muted">
                              {config.config_id}
                            </span>
                          )}
                        </div>

                        <div className="flex shrink-0 flex-wrap items-center justify-end gap-1">
                          {config.rank !== null && (
                            <span className="rounded-xs border border-border-hairline bg-surface px-1.5 py-px font-mono text-[10px] font-semibold tabular-nums text-text-secondary">
                              #{String(config.rank).padStart(2, "0")}
                            </span>
                          )}
                          {display.isRecommended && (
                            <StatusBadge
                              kind="recommended"
                              label="recommended"
                              className="py-0 text-[9px]"
                            />
                          )}
                          {display.isIncumbent && (
                            <StatusBadge
                              kind="incumbent"
                              label="incumbent"
                              className="py-0 text-[9px]"
                            />
                          )}
                        </div>
                      </div>

                      {/* Proportional outcome bar across loaded runs */}
                      <div
                        aria-hidden="true"
                        className="flex h-1.5 w-full overflow-hidden rounded-full bg-border-hairline"
                      >
                        {passPct > 0 && (
                          <span
                            className="bg-status-met-border"
                            style={{ width: `${passPct}%` }}
                          />
                        )}
                        {warnPct > 0 && (
                          <span
                            className="bg-status-warning-border"
                            style={{ width: `${warnPct}%` }}
                          />
                        )}
                        {errPct > 0 && (
                          <span
                            className="bg-status-provisional-border"
                            style={{ width: `${errPct}%` }}
                          />
                        )}
                        {failPct > 0 && (
                          <span
                            className="bg-status-failed-border"
                            style={{ width: `${failPct}%` }}
                          />
                        )}
                      </div>

                      {/* Counts + Cost + Latency (strictly on loaded rows; unknown stays "unknown") */}
                      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 text-[10px] font-normal tabular-nums text-text-secondary">
                        <span
                          title="Outcome counts on loaded runs"
                          className="flex flex-wrap items-center gap-1.5 font-mono"
                        >
                          <span
                            className={
                              summary.pass > 0
                                ? "font-semibold text-status-met-text"
                                : "font-medium text-text-muted"
                            }
                          >
                            {formatCount(summary.pass)} pass
                          </span>
                          {summary.fail > 0 && (
                            <span className="font-semibold text-status-failed-text">
                              · {formatCount(summary.fail)} fail
                            </span>
                          )}
                          {summary.violation > 0 && (
                            <span className="font-semibold text-status-warning-text">
                              · {formatCount(summary.violation)} rule
                            </span>
                          )}
                          {summary.error > 0 && (
                            <span className="font-semibold text-status-provisional-text">
                              · {formatCount(summary.error)} err
                            </span>
                          )}
                        </span>

                        <span className="flex items-center gap-1.5 font-mono text-text-muted">
                          <span title="Mean cost per run across loaded runs with known cost">
                            {summary.meanCostUsd !== null ? (
                              formatMoney(summary.meanCostUsd)
                            ) : (
                              <UnknownValue reason="cost unknown on loaded runs" />
                            )}
                          </span>
                          <span aria-hidden="true">·</span>
                          <span title="Mean latency across loaded runs with known latency">
                            {summary.meanLatencyS !== null ? (
                              formatSeconds(summary.meanLatencyS)
                            ) : (
                              <UnknownValue reason="latency unknown on loaded runs" />
                            )}
                          </span>
                        </span>
                      </div>
                    </div>
                  </th>
                );
              })}
            </tr>
          </thead>

          <tbody>
            {rows.map((row, rowIndex) => {
              const isExpanded = globalExpanded || expandedRows.has(row.scenario);
              const isDifferent =
                configs.length > 1 && rowHasDifferentOutputs(row, configIds);
              const taskDisplay = extractTaskDisplay(row.task);

              return (
                <tr key={row.scenario} className="group align-top">
                  <th
                    scope="row"
                    className="sticky left-0 z-10 w-[var(--ev-scen)] min-w-[var(--ev-scen)] max-w-[var(--ev-scen)] border-b border-r border-border-hairline bg-surface px-2.5 py-2.5 align-top font-normal shadow-[4px_0_8px_-4px_rgba(16,44,30,0.08)] transition-colors group-hover:bg-surface-raised sm:px-3"
                  >
                    <div className="min-w-0 space-y-1.5">
                      <div className="flex flex-wrap items-start justify-between gap-1">
                        <button
                          type="button"
                          onClick={() => onToggleRowExpand(row.scenario)}
                          aria-expanded={isExpanded}
                          aria-label={`${isExpanded ? "Collapse" : "Expand"} row ${row.scenario}`}
                          className="inline-flex min-w-0 cursor-pointer touch-manipulation items-center gap-1 rounded-xs text-left font-mono text-xs font-semibold text-text-primary hover:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                        >
                          {isExpanded ? (
                            <ChevronDown aria-hidden="true" className="h-3.5 w-3.5 shrink-0 text-text-muted" />
                          ) : (
                            <ChevronRight aria-hidden="true" className="h-3.5 w-3.5 shrink-0 text-text-muted" />
                          )}
                          <span className="truncate [overflow-wrap:anywhere]">
                            {row.scenario}
                          </span>
                        </button>

                        <div className="flex shrink-0 items-center gap-1">
                          {row.weight !== null && row.weight !== 1 && (
                            <span
                              title={`Scenario weight ${row.weight}`}
                              className="rounded-xs border border-border-hairline bg-surface-raised px-1 py-px font-mono text-[10px] tabular-nums text-text-muted"
                            >
                              w={row.weight}
                            </span>
                          )}
                          {isDifferent && (
                            <span
                              title="Setups produced differing outcomes or answers"
                              className="inline-flex items-center gap-0.5 rounded-xs border border-status-info-border bg-status-info-bg px-1 py-px text-[9px] font-semibold text-status-info-text"
                            >
                              <GitCompare aria-hidden="true" className="h-2.5 w-2.5" />
                              <span className="hidden sm:inline">diff</span>
                            </span>
                          )}
                        </div>
                      </div>

                      {taskDisplay.question !== null && taskDisplay.question !== "" && (
                        <div className="space-y-1">
                          <p className="text-xs font-medium leading-snug text-text-primary [overflow-wrap:anywhere]">
                            {taskDisplay.question}
                          </p>
                          {isExpanded && taskDisplay.isJson && taskDisplay.rawJson && (
                            <pre className="max-h-32 overflow-auto rounded-xs border border-border-hairline bg-surface-raised p-1.5 whitespace-pre-wrap break-words font-mono text-[10px] text-text-secondary [overflow-wrap:anywhere]">
                              {taskDisplay.rawJson}
                            </pre>
                          )}
                        </div>
                      )}

                      {row.expected !== null && row.expected !== "" && (
                        <div className="rounded-xs border border-border-hairline bg-surface-raised px-2 py-1">
                          <span className="block text-[9px] font-semibold uppercase tracking-wider text-text-muted">
                            Expected
                          </span>
                          <p
                            className={cn(
                              "font-mono text-[10px] leading-snug text-text-secondary [overflow-wrap:anywhere]",
                              !isExpanded && "line-clamp-3"
                            )}
                          >
                            {row.expected}
                          </p>
                        </div>
                      )}
                    </div>
                  </th>

                  {columnMeta.map(({ config, display }, colIndex) => {
                    const cells = row.cells[config.config_id] ?? [];
                    const cellMapKey = `${row.scenario}\u0000${config.config_id}`;
                    const defaultSeedIdx = pickDefaultSeedIndex(cells);
                    const rawIdx = selectedSeedByCell[cellMapKey] ?? defaultSeedIdx;
                    const activeSeedIdx =
                      rawIdx >= 0 && rawIdx < cells.length ? rawIdx : 0;
                    const activeCell = cells[activeSeedIdx];
                    const isRovingActive =
                      activeRow === rowIndex && activeCol === colIndex;

                    if (cells.length === 0 || !activeCell) {
                      return (
                        <td
                          key={config.config_id}
                          className="w-[var(--ev-col)] min-w-[var(--ev-col)] max-w-[var(--ev-col)] border-b border-r border-border-hairline bg-canvas/40 px-2.5 py-2.5 align-top last:border-r-0"
                        >
                          <button
                            type="button"
                            data-grid-cell={`${rowIndex}-${colIndex}`}
                            data-testid={`evidence-cell-${rowIndex}-${colIndex}`}
                            tabIndex={isRovingActive ? 0 : -1}
                            onFocus={() => setActivePos({ row: rowIndex, col: colIndex })}
                            onKeyDown={(e) => handleCellKeyDown(e, rowIndex, colIndex)}
                            onClick={(e) =>
                              onInspectCell(
                                {
                                  configId: config.config_id,
                                  scenario: row.scenario,
                                  seed: 0,
                                  phase: null,
                                },
                                e.currentTarget
                              )
                            }
                            aria-label={`Inspect ${row.scenario} for ${display.primary}: not run`}
                            className="flex h-full min-h-[68px] w-full cursor-pointer touch-manipulation items-center justify-center rounded-sm border border-dashed border-border-hairline px-2 py-3 text-xs italic text-text-muted transition-colors hover:bg-surface-raised focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring scroll-mt-28 scroll-ml-[var(--ev-scen)]"
                          >
                            not run
                          </button>
                        </td>
                      );
                    }

                    const activeKind = cellOutcomeKind(activeCell);
                    const activeMeta = OUTCOME_META[activeKind];
                    const seedSummary = summarizeCellSeeds(cells);
                    const allNoTrace = cells.every((c) => !c.trace_available);
                    const seedLine = seedSummary.collapsed
                      ? `${seedSummary.label}${allNoTrace ? " · no trace" : ""}`
                      : cells.length === 1
                        ? `seed ${activeCell.seed}${!activeCell.trace_available ? " · no trace" : ""}`
                        : null;

                    const inspectLabel = buildCellInspectLabel(
                      row.scenario,
                      display,
                      activeCell
                    );

                    return (
                      <td
                        key={config.config_id}
                        className="w-[var(--ev-col)] min-w-[var(--ev-col)] max-w-[var(--ev-col)] border-b border-r border-border-hairline bg-surface px-2.5 py-2 align-top transition-colors group-hover:bg-surface-raised/50 last:border-r-0"
                      >
                        <div className="min-w-0 space-y-2">
                          {/* Interactive seed chips only when multiple seeds differ */}
                          {cells.length > 1 && !seedSummary.collapsed && (
                            <div
                              role="group"
                              aria-label={`Seeds for ${row.scenario} on ${display.primary}`}
                              className="flex flex-wrap items-center gap-1"
                            >
                              {cells.map((c, idx) => {
                                const cKind = cellOutcomeKind(c);
                                const cMeta = OUTCOME_META[cKind];
                                const Icon = cMeta.Icon;
                                const isActive = idx === activeSeedIdx;
                                return (
                                  <button
                                    key={`${c.seed}-${c.phase ?? idx}`}
                                    type="button"
                                    aria-pressed={isActive}
                                    aria-label={`Seed ${c.seed}: ${cMeta.label}`}
                                    onClick={() =>
                                      setSelectedSeedByCell((prev) => ({
                                        ...prev,
                                        [cellMapKey]: idx,
                                      }))
                                    }
                                    className={cn(
                                      "inline-flex cursor-pointer touch-manipulation items-center gap-1 rounded-xs border px-1.5 py-0.5 font-mono text-[10px] font-medium tabular-nums transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring",
                                      cMeta.chipStyle,
                                      isActive
                                        ? "ring-1 ring-border-strong font-bold"
                                        : "opacity-75 hover:opacity-100"
                                    )}
                                  >
                                    <Icon aria-hidden="true" className="h-3 w-3 shrink-0" />
                                    <span>seed {c.seed}</span>
                                  </button>
                                );
                              })}
                            </div>
                          )}

                          {/* Primary clickable answer trigger with pass/fail accent */}
                          <button
                            type="button"
                            data-grid-cell={`${rowIndex}-${colIndex}`}
                            data-testid={`evidence-cell-${rowIndex}-${colIndex}`}
                            tabIndex={isRovingActive ? 0 : -1}
                            onFocus={() => setActivePos({ row: rowIndex, col: colIndex })}
                            onKeyDown={(e) => handleCellKeyDown(e, rowIndex, colIndex)}
                            onClick={(e) =>
                              onInspectCell(
                                {
                                  configId: config.config_id,
                                  scenario: row.scenario,
                                  seed: activeCell.seed,
                                  phase: activeCell.phase,
                                },
                                e.currentTarget
                              )
                            }
                            aria-label={inspectLabel}
                            className={cn(
                              "block w-full min-w-0 cursor-pointer touch-manipulation whitespace-normal rounded-sm border border-border-hairline p-2 text-left transition-colors hover:border-border-default focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring scroll-mt-28 scroll-ml-[var(--ev-scen)]",
                              activeMeta.cellAccent
                            )}
                          >
                            <CellRunBody
                              cell={activeCell}
                              expanded={isExpanded}
                              seedLine={seedLine}
                            />
                          </button>

                          {/* When expanded and multi-seed, stack remaining seeds clearly below */}
                          {isExpanded && cells.length > 1 && (
                            <div className="space-y-1.5 border-t border-border-hairline pt-1.5">
                              {cells.map((c, idx) => {
                                if (idx === activeSeedIdx) return null;
                                const extraMeta = OUTCOME_META[cellOutcomeKind(c)];
                                return (
                                  <button
                                    key={`${c.seed}-${c.phase ?? idx}-extra`}
                                    type="button"
                                    aria-label={buildCellInspectLabel(row.scenario, display, c)}
                                    onClick={(e) =>
                                      onInspectCell(
                                        {
                                          configId: config.config_id,
                                          scenario: row.scenario,
                                          seed: c.seed,
                                          phase: c.phase,
                                        },
                                        e.currentTarget
                                      )
                                    }
                                    className={cn(
                                      "block w-full min-w-0 cursor-pointer touch-manipulation whitespace-normal rounded-sm border border-border-hairline p-2 text-left transition-colors hover:border-border-default focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring",
                                      extraMeta.cellAccent
                                    )}
                                  >
                                    <CellRunBody
                                      cell={c}
                                      expanded
                                      seedLine={`seed ${c.seed}${!c.trace_available ? " · no trace" : ""}`}
                                    />
                                  </button>
                                );
                              })}
                            </div>
                          )}
                        </div>
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </ScrollRegion>
    </div>
  );
}
