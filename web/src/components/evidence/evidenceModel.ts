import {
  AlertTriangle,
  CheckCircle2,
  HelpCircle,
  ShieldAlert,
  XCircle,
  type LucideIcon,
} from "lucide-react";
import type {
  EvidenceCell,
  EvidenceConfig,
  EvidenceRow,
} from "../../api/evidenceQueries";
import type { StatusKind } from "../ui/badge";
import { stackText } from "../Stack";

export type EvidenceFilter =
  | "all"
  | "failures"
  | "rule_breaks"
  | "errors"
  | "different";

export const EVIDENCE_FILTERS: Array<{
  value: EvidenceFilter;
  label: string;
}> = [
  { value: "all", label: "All" },
  { value: "failures", label: "Failures" },
  { value: "rule_breaks", label: "Rule breaks" },
  { value: "errors", label: "Errors" },
  { value: "different", label: "Different" },
];

export type CellOutcomeKind = "pass" | "fail" | "violation" | "error" | "unknown";

export const OUTCOME_META: Record<
  CellOutcomeKind,
  {
    statusKind: StatusKind;
    label: string;
    Icon: LucideIcon;
    chipStyle: string;
    cellAccent: string;
  }
> = {
  pass: {
    statusKind: "met",
    label: "Pass",
    Icon: CheckCircle2,
    chipStyle: "bg-status-met-bg text-status-met-text border-status-met-border",
    cellAccent: "border-l-[3px] border-l-status-met-border bg-surface",
  },
  fail: {
    statusKind: "failed",
    label: "Fail",
    Icon: XCircle,
    chipStyle: "bg-status-failed-bg text-status-failed-text border-status-failed-border",
    cellAccent: "border-l-[3px] border-l-status-failed-border bg-status-failed-bg/35",
  },
  violation: {
    statusKind: "warning",
    label: "Rule break",
    Icon: ShieldAlert,
    chipStyle: "bg-status-warning-bg text-status-warning-text border-status-warning-border",
    cellAccent: "border-l-[3px] border-l-status-warning-border bg-status-warning-bg/45",
  },
  error: {
    statusKind: "provisional",
    label: "Error",
    Icon: AlertTriangle,
    chipStyle:
      "bg-status-provisional-bg text-status-provisional-text border-status-provisional-border",
    cellAccent: "border-l-[3px] border-l-status-provisional-border bg-status-provisional-bg/45",
  },
  unknown: {
    statusKind: "unknown",
    label: "Unknown",
    Icon: HelpCircle,
    chipStyle: "bg-status-unknown-bg text-status-unknown-text border-status-unknown-border",
    cellAccent: "border-l-[3px] border-l-status-unknown-border bg-surface-raised/60",
  },
};

export function cellOutcomeKind(cell: EvidenceCell): CellOutcomeKind {
  if (cell.error !== null && cell.error !== undefined) return "error";
  if (cell.violation === true) return "violation";
  if (cell.success === true) return "pass";
  if (cell.success === false) return "fail";
  return "unknown";
}

export function isNonPassingKind(kind: CellOutcomeKind): boolean {
  return kind === "fail" || kind === "violation" || kind === "error";
}

const OUTCOME_SEVERITY: Record<CellOutcomeKind, number> = {
  violation: 3,
  error: 2,
  fail: 1,
  pass: 0,
  unknown: 0,
};

/**
 * Pick the most informative seed to preview first when a cell contains multiple
 * seeds: prefer rule breaks, then errors, then check failures over passing seeds.
 */
export function pickDefaultSeedIndex(cells: readonly EvidenceCell[]): number {
  let bestIdx = 0;
  let bestSeverity = 0;
  for (let i = 0; i < cells.length; i += 1) {
    const severity = OUTCOME_SEVERITY[cellOutcomeKind(cells[i]!)];
    if (severity > bestSeverity) {
      bestSeverity = severity;
      bestIdx = i;
    }
  }
  return bestIdx;
}

export interface MultiSeedSummary {
  collapsed: boolean;
  label: string;
}

/**
 * Collapse multi-seed cells into a single summary line when every seed gives
 * the exact same non-null answer string.
 */
export function summarizeCellSeeds(cells: readonly EvidenceCell[]): MultiSeedSummary {
  if (cells.length <= 1) {
    return { collapsed: false, label: "" };
  }
  const firstAnswer = typeof cells[0]!.answer === "string" ? cells[0]!.answer.trim() : null;
  const allSameAnswer =
    firstAnswer !== null &&
    cells.every((c) => typeof c.answer === "string" && c.answer.trim() === firstAnswer);

  if (allSameAnswer) {
    const passCount = cells.filter((c) => cellOutcomeKind(c) === "pass").length;
    return {
      collapsed: true,
      label: `${passCount} of ${cells.length} runs pass, same answer`,
    };
  }

  return { collapsed: false, label: "" };
}

export interface TaskDisplay {
  question: string | null;
  rawJson: string | null;
  isJson: boolean;
}

/**
 * Extract `task.message` as the readable customer question when `task` is JSON.
 */
export function extractTaskDisplay(task: string | null | undefined): TaskDisplay {
  if (task === null || task === undefined) {
    return { question: null, rawJson: null, isJson: false };
  }
  const trimmed = task.trim();
  if (!trimmed) {
    return { question: "", rawJson: null, isJson: false };
  }
  if (trimmed.startsWith("{")) {
    try {
      const parsed: unknown = JSON.parse(trimmed);
      if (typeof parsed === "object" && parsed !== null && !Array.isArray(parsed)) {
        const record = parsed as Record<string, unknown>;
        if (typeof record.message === "string" && record.message.trim().length > 0) {
          return {
            question: record.message.trim(),
            rawJson: JSON.stringify(parsed, null, 2),
            isJson: true,
          };
        }
      }
    } catch {
      // Plain text fallback when JSON parsing fails
    }
  }
  return { question: task, rawJson: null, isJson: false };
}

export interface SetupDisplay {
  primary: string;
  secondary: string;
  fullLabel: string;
  isRecommended: boolean;
  isIncumbent: boolean;
}

export function formatSetupDisplay(
  config: EvidenceConfig,
  factorKeys: string[],
  recommendedId?: string | null,
  incumbentId?: string | null
): SetupDisplay {
  const opts = config.options;
  const keys =
    factorKeys.length > 0
      ? factorKeys.filter((k) => opts && k in opts && opts[k] != null)
      : Object.keys(opts ?? {});

  let primary = config.config_id;
  let secondary = "";
  let fullLabel = config.config_id;

  if (opts && keys.length > 0) {
    primary = String(opts[keys[0]!] ?? config.config_id);
    secondary = keys
      .slice(1)
      .map((k) => opts[k])
      .filter((v): v is string => typeof v === "string" && v.length > 0)
      .join(" / ");
    fullLabel = `${config.config_id}: ${stackText(opts, keys)}`;
  }

  return {
    primary,
    secondary,
    fullLabel,
    isRecommended: Boolean(recommendedId && config.config_id === recommendedId),
    isIncumbent: Boolean(incumbentId && config.config_id === incumbentId),
  };
}

export interface SetupColumnSummary {
  pass: number;
  fail: number;
  violation: number;
  error: number;
  totalRuns: number;
  meanCostUsd: number | null;
  meanLatencyS: number | null;
}

/**
 * Compute per-setup counts, cost, and latency strictly across the loaded rows.
 * Unknown prices/latencies remain null (never coerced to 0).
 */
export function summarizeSetupColumn(
  rows: readonly EvidenceRow[],
  configId: string
): SetupColumnSummary {
  let pass = 0;
  let fail = 0;
  let violation = 0;
  let error = 0;
  let totalRuns = 0;
  let knownCostCount = 0;
  let totalCostUsd = 0;
  let knownLatencyCount = 0;
  let totalLatencyS = 0;

  for (const row of rows) {
    const cells = row.cells[configId] ?? [];
    for (const cell of cells) {
      totalRuns += 1;
      const kind = cellOutcomeKind(cell);
      if (kind === "pass") pass += 1;
      else if (kind === "fail") fail += 1;
      else if (kind === "violation") violation += 1;
      else if (kind === "error") error += 1;

      if (typeof cell.cost_usd === "number" && Number.isFinite(cell.cost_usd)) {
        knownCostCount += 1;
        totalCostUsd += cell.cost_usd;
      }
      if (typeof cell.latency_s === "number" && Number.isFinite(cell.latency_s)) {
        knownLatencyCount += 1;
        totalLatencyS += cell.latency_s;
      }
    }
  }

  return {
    pass,
    fail,
    violation,
    error,
    totalRuns,
    meanCostUsd: knownCostCount > 0 ? totalCostUsd / knownCostCount : null,
    meanLatencyS: knownLatencyCount > 0 ? totalLatencyS / knownLatencyCount : null,
  };
}

export function rowHasDifferentOutputs(
  row: EvidenceRow,
  visibleConfigIds: readonly string[]
): boolean {
  const outcomes = new Set<CellOutcomeKind>();
  const answers = new Set<string>();

  for (const configId of visibleConfigIds) {
    const cells = row.cells[configId] ?? [];
    for (const cell of cells) {
      outcomes.add(cellOutcomeKind(cell));
      if (typeof cell.answer === "string") {
        answers.add(cell.answer.trim());
      }
    }
  }

  return outcomes.size > 1 || answers.size > 1;
}

export function filterLoadedRows(
  rows: readonly EvidenceRow[],
  visibleConfigIds: readonly string[],
  filter: EvidenceFilter,
  query: string
): EvidenceRow[] {
  const needle = query.trim().toLowerCase();

  return rows.filter((row) => {
    const visibleCells = visibleConfigIds.flatMap((id) => row.cells[id] ?? []);

    if (filter === "failures") {
      if (!visibleCells.some((c) => isNonPassingKind(cellOutcomeKind(c)))) {
        return false;
      }
    } else if (filter === "rule_breaks") {
      if (!visibleCells.some((c) => c.violation === true)) {
        return false;
      }
    } else if (filter === "errors") {
      if (!visibleCells.some((c) => c.error !== null && c.error !== undefined)) {
        return false;
      }
    } else if (filter === "different") {
      if (!rowHasDifferentOutputs(row, visibleConfigIds)) {
        return false;
      }
    }

    if (!needle) return true;

    const parts: string[] = [row.scenario];
    if (row.task) parts.push(row.task);
    if (row.expected) parts.push(row.expected);
    for (const cell of visibleCells) {
      if (cell.answer) parts.push(cell.answer);
      if (cell.error) parts.push(cell.error);
      if (cell.phase) parts.push(cell.phase);
      if (cell.checks_fired?.length) parts.push(cell.checks_fired.join(" "));
      parts.push(`seed ${cell.seed}`);
    }

    return parts.join("\n").toLowerCase().includes(needle);
  });
}

export function stringifyTraceField(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}
