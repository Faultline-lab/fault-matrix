import React, {
  useEffect,
  useId,
  useRef,
  useState,
  useMemo,
} from "react";
import { useSearchParams, useNavigate } from "react-router";
import { useTitle } from "../lib/useTitle";
import {
  formatCount,
  formatInterval,
  formatIntervalParts,
  formatMetric,
  formatMoney,
  formatRate,
  formatSeconds,
} from "../lib/format";
import { useResults, type ResultsResponse } from "../api/queries";
import {
  useLeaderboard,
  type LeaderboardItem,
} from "../api/leaderboardQueries";
import { LoadingState } from "../components/ui/skeleton";
import { ErrorState } from "../components/ui/error-state";
import { EmptyState } from "../components/ui/empty-state";
import { UnknownValue } from "../components/honesty/UnknownValue";
import { MustStatus } from "../components/honesty/MustStatus";
import { SearchEstimate } from "../components/honesty/SearchEstimate";
import { StatusBadge } from "../components/ui/badge";
import { StatusPill } from "../components/ui/StatusPill";
import { ScoreBar } from "../components/ui/ScoreBar";
import { Tooltip } from "../components/ui/tooltip";
import { Section } from "../components/ui/panel";
import { Button } from "../components/ui/button";
import { KpiStrip, KpiTile } from "../components/ui/KpiStrip";
import { SectionHeader } from "../components/ui/SectionHeader";
import { Layers, MoreHorizontal, Search, Target, X } from "lucide-react";
import { ScrollRegion } from "../components/ui/scroll-region";
import { InTableIntervalBar } from "../components/charts/InTableIntervalBar";
import { LeaderboardForest, ROW_LIMIT } from "../components/charts/LeaderboardForest";
import { intervalDomain, percentileSummary } from "../lib/leaderboardCharts";
import { metricLabel } from "../lib/labels";
import { RATE_DOMAIN, type Domain } from "../lib/charts";
import { stackText } from "../components/Stack";
import { DropdownMenu } from "radix-ui";
import {
  useTable,
  tableFeatures,
  createColumnHelper,
  rowSortingFeature,
  columnVisibilityFeature,
  type SortingState,
  type ColumnVisibilityState,
  type ColumnDef,
} from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";
import { cn } from "../lib/cn";
import type { components } from "../api/schema";

type MetricInfo = components["schemas"]["MetricInfo"];

const features = tableFeatures({
  rowSortingFeature,
  columnVisibilityFeature,
});
type TableFeatures = typeof features;

const columnHelper = createColumnHelper<TableFeatures, LeaderboardItem>();

/** The metrics the API's distribution percentiles describe. */
const DISTRIBUTION_METRICS = new Set([
  "latency_mean_s",
  "latency_p95_s",
  "cost_per_run_usd",
]);

const wholeDollarFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});

function formatShortMetric(
  value: number | null | undefined,
  info?: MetricInfo | null
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "unknown";
  }
  if (info?.kind === "money" && Math.abs(value) >= 100) {
    return wholeDollarFormatter.format(value);
  }
  return formatMetric(value, info);
}

function mustsSummaryStatus(
  musts: LeaderboardItem["musts"] | undefined
): "met" | "failed" | "unknown" {
  if (!musts || musts.length === 0) return "unknown";
  if (musts.some((m) => m.status === "failed")) return "failed";
  if (musts.every((m) => m.status === "met")) return "met";
  return "unknown";
}

function formatLeadingContext(
  item: LeaderboardItem | undefined,
  factorKeys: string[]
): string | undefined {
  if (!item || factorKeys.length === 0) return undefined;
  const lead = item.options?.[factorKeys[0]!];
  const rest = factorKeys
    .slice(1)
    .map((f) => item.options?.[f])
    .filter((v): v is string => Boolean(v));
  if (!lead && rest.length === 0) return undefined;
  return rest.length > 0 ? `${lead ?? "unknown"} · ${rest.join(" / ")}` : String(lead);
}

/**
 * Compact cell renderer matching the prototype's Setup rankings table:
 * - Rate metrics (Correctness): 10-segment ScoreBar + percentage
 * - Money metrics (Net / month): accent short "$71,963"
 * - Latency / other metrics: formatted value
 * Full interval & percentiles live in Tooltip + sr-only span + Inspect dialog.
 */
function MetricValue({
  item,
  name,
  info,
  metric,
  isPrimaryNet,
  isExtraMetric,
  domain,
}: {
  item: LeaderboardItem;
  name: string;
  info?: MetricInfo | null;
  metric: LeaderboardItem["metrics"][string] | undefined;
  isPrimaryNet: boolean;
  isExtraMetric: boolean;
  domain: Domain;
}) {
  const val = metric?.value;
  const hasVal = typeof val === "number" && Number.isFinite(val);
  const fullInterval = formatInterval(val, metric?.interval, (v) =>
    formatMetric(v, info)
  );
  const hasInterval =
    Array.isArray(metric?.interval) &&
    metric.interval.length >= 2 &&
    typeof metric.interval[0] === "number" &&
    typeof metric.interval[1] === "number";

  const latency = item.distribution?.latency_s;
  const cost = item.distribution?.cost_usd;
  const hasPercentiles = DISTRIBUTION_METRICS.has(name) && Boolean(latency || cost);
  const netIntervalText =
    isPrimaryNet && info?.kind === "money" && hasInterval
      ? formatIntervalParts(val, metric?.interval, (x) => formatMoney(x)).interval
      : null;

  let mainContent: React.ReactNode;
  if (!hasVal) {
    mainContent = <UnknownValue />;
  } else if (name === "correctness" || (info?.kind === "rate" && !isExtraMetric)) {
    mainContent = (
      <ScoreBar
        value={val}
        segments={10}
        height={8}
        showValue
        formatValue={(v) => formatRate(v)}
        label={`${metricLabel(name)} ${formatRate(val)}`}
      />
    );
  } else if (isPrimaryNet && info?.kind === "money") {
    mainContent = (
      <span className="flex min-w-0 flex-col items-start justify-center gap-[2px]">
        <span className="font-semibold leading-none tabular-nums text-accent">
          {formatMoney(val)}
        </span>
        {hasInterval && (
          <InTableIntervalBar
            value={val}
            interval={metric?.interval}
            domain={domain}
            className="!h-[3px] !w-full !max-w-none opacity-85"
          />
        )}
        {netIntervalText && (
          <span className="font-mono text-[10px] leading-none tabular-nums text-text-muted">
            {netIntervalText}
          </span>
        )}
      </span>
    );
  } else if (isExtraMetric) {
    mainContent = (
      <span className="flex w-full flex-col items-start justify-center gap-1">
        <span className="whitespace-nowrap tabular-nums">{formatMetric(val, info)}</span>
        <InTableIntervalBar
          value={val}
          interval={metric?.interval}
          domain={domain}
        />
      </span>
    );
  } else {
    mainContent = (
      <span className="whitespace-nowrap tabular-nums text-text-primary">
        {formatMetric(val, info)}
      </span>
    );
  }

  const needsTooltip = hasPercentiles || (hasVal && hasInterval);

  const cellInner = (
    <span data-metric-value className="inline-flex min-w-0 items-center">
      {mainContent}
      {hasVal && fullInterval && (
        <span className="sr-only">{fullInterval}</span>
      )}
    </span>
  );

  if (!needsTooltip) {
    return cellInner;
  }

  const visibleLabelText = !hasVal
    ? "unknown"
    : name === "correctness" || (info?.kind === "rate" && !isExtraMetric)
      ? formatRate(val)
      : isPrimaryNet && info?.kind === "money"
        ? netIntervalText
          ? `${formatMoney(val)} ${netIntervalText}`
          : formatMoney(val)
        : formatMetric(val, info);

  return (
    <Tooltip
      content={
        <div className="space-y-1">
          <div className="text-2xs font-semibold uppercase tracking-wide text-text-muted">
            search estimate (optimistic)
          </div>
          {hasVal && hasInterval && (
            <div className="font-mono text-xs tabular-nums">{fullInterval}</div>
          )}
          {hasPercentiles && (
            <>
              <div>{percentileSummary("latency", latency, formatSeconds)}</div>
              <div>{percentileSummary("cost", cost, formatMoney)}</div>
            </>
          )}
        </div>
      }
    >
      <span
        tabIndex={0}
        role="button"
        data-metric-value
        aria-label={
          hasPercentiles
            ? `${visibleLabelText} — ${metricLabel(name)}: search estimate percentiles`
            : `${visibleLabelText} — ${metricLabel(name)}: ${fullInterval}`
        }
        className="inline-flex min-w-0 items-center rounded-xs whitespace-nowrap focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
      >
        {mainContent}
        {hasVal && fullInterval && (
          <span className="sr-only">{fullInterval}</span>
        )}
      </span>
    </Tooltip>
  );
}

export function getFirstPreferenceMetric(
  results?: ResultsResponse | null
): string | null {
  if (!results) return null;
  const demand = results.demand;
  if (typeof demand === "object" && demand !== null && "prefer" in demand) {
    const prefer = (demand as { prefer?: unknown }).prefer;
    if (Array.isArray(prefer) && prefer.length > 0) {
      const first = prefer[0];
      if (typeof first === "object" && first !== null && "metric" in first) {
        const metric = (first as { metric?: unknown }).metric;
        if (typeof metric === "string" && metric.trim().length > 0) {
          return metric;
        }
      }
    }
  }
  if (
    typeof results.factor_effects?.metric === "string" &&
    results.factor_effects.metric.trim().length > 0
  ) {
    return results.factor_effects.metric;
  }
  return null;
}

function SetupDialog({
  title,
  subtitle,
  onClose,
  children,
}: {
  title: string;
  subtitle?: string;
  onClose: () => void;
  children: React.ReactNode;
}) {
  const titleId = useId();
  const dialogRef = useRef<HTMLDialogElement | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (!dialog.open) dialog.showModal();
    return () => {
      if (dialog.open) dialog.close();
    };
  }, []);

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onClose={onClose}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
      className="m-auto max-h-[85vh] w-[calc(100%-2rem)] max-w-[540px] overflow-hidden rounded-[12px] border border-border-hairline bg-surface p-0 text-text-primary shadow-xl backdrop:bg-black/45 open:flex open:flex-col"
    >
      <div className="flex items-start justify-between gap-3 border-b border-border-hairline px-5 py-3.5">
        <div className="min-w-0">
          <h2 id={titleId} className="truncate text-lg font-semibold text-text-primary">
            {title}
          </h2>
          {subtitle && (
            <p className="mt-0.5 truncate text-xs text-text-muted">{subtitle}</p>
          )}
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close dialog"
          className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-sm text-text-muted hover:bg-surface-raised hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring cursor-pointer"
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>
      <div className="overflow-y-auto px-5 py-4 space-y-4 text-sm">
        {children}
      </div>
    </dialog>
  );
}

function LeaderboardPageTitle() {
  return (
    <header>
      <div className="mb-1.5 flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.12em] text-accent">
        <span aria-hidden="true" className="inline-block h-0.5 w-[17px] bg-accent" />
        <span>Configuration evidence</span>
      </div>
      <h1 className="text-[34px] font-semibold leading-[38px] tracking-[-1.75px] text-text-primary xl:text-[38px] xl:leading-[44px]">
        Leaderboard
      </h1>
      <p className="mt-1 text-sm text-text-muted">
        Every measured configuration in the evaluation&apos;s rank order.
      </p>
    </header>
  );
}

export function LeaderboardView() {
  useTitle("Leaderboard");

  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();

  const sortParam = searchParams.get("sort");
  const orderRaw = searchParams.get("order");
  const orderParam = orderRaw === "asc" || orderRaw === "desc" ? orderRaw : null;
  const hideParam = searchParams.get("hide");
  const showParam = searchParams.get("show");

  const [tab, setTab] = useState<"all" | "tied" | "picks">("all");
  const [query, setQuery] = useState("");
  const [pickedIds, setPickedIds] = useState<Set<string>>(() => new Set());
  const [inspectedItem, setInspectedItem] = useState<LeaderboardItem | null>(null);
  const [compareOpen, setCompareOpen] = useState(false);
  const searchRef = useRef<HTMLInputElement | null>(null);

  const {
    data: leaderboardData,
    isLoading: isLeaderboardLoading,
    error: leaderboardError,
    refetch: refetchLeaderboard,
  } = useLeaderboard({
    sort: sortParam,
    order: orderParam,
  });

  const {
    data: results,
    isLoading: isResultsLoading,
    error: resultsError,
    refetch: refetchResults,
  } = useResults();

  const items = useMemo(() => leaderboardData?.items ?? [], [leaderboardData?.items]);
  const total = leaderboardData?.total ?? 0;

  const factorKeys = useMemo(() => {
    return Object.keys(results?.factors ?? {});
  }, [results?.factors]);

  const metricsMap = useMemo(() => {
    const map = new Map<string, MetricInfo>();
    for (const m of results?.metrics ?? []) {
      map.set(m.name, m);
    }
    return map;
  }, [results?.metrics]);

  const firstPrefMetric = useMemo(() => {
    return getFirstPreferenceMetric(results);
  }, [results]);

  // Prototype order for metric columns: Correctness, p95 (or mean) latency,
  // Net / month (or first preference metric), followed by any additional metrics.
  const orderedMetrics = useMemo(() => {
    const all = results?.metrics ?? [];
    const byName = new Map(all.map((m) => [m.name, m]));
    const primaryOrder: string[] = [];
    if (byName.has("correctness")) primaryOrder.push("correctness");
    if (byName.has("latency_p95_s")) primaryOrder.push("latency_p95_s");
    else if (byName.has("latency_mean_s")) primaryOrder.push("latency_mean_s");
    if (firstPrefMetric && byName.has(firstPrefMetric) && !primaryOrder.includes(firstPrefMetric)) {
      primaryOrder.push(firstPrefMetric);
    }
    const rest = all.filter((m) => !primaryOrder.includes(m.name));
    return {
      primaryNames: new Set(primaryOrder),
      ordered: [
        ...primaryOrder.map((n) => byName.get(n)!),
        ...rest,
      ],
    };
  }, [results?.metrics, firstPrefMetric]);

  // When a run carries >3 metrics (e.g. refunds' 9 metrics), show the 3 prototype
  // columns by default so the table fits 1440px without cutoff; the rest remain
  // toggleable in the Columns menu via ?show=.
  const defaultHiddenMetricIds = useMemo(() => {
    const all = orderedMetrics.ordered;
    if (all.length <= 3) return new Set<string>();
    const set = new Set<string>();
    for (const m of all) {
      if (!orderedMetrics.primaryNames.has(m.name)) {
        set.add(m.name);
      }
    }
    return set;
  }, [orderedMetrics]);

  const firstRowMusts = useMemo(() => {
    return items[0]?.musts ?? [];
  }, [items]);

  const recommendedConfigId = results?.recommendation?.config_id;
  const incumbentConfigId = results?.incumbent?.config_id;
  const leadTieGroup = items[0]?.tie_group ?? null;

  const filteredItems = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return items.filter((item) => {
      if (tab === "tied") {
        if (leadTieGroup === null || leadTieGroup === undefined) {
          if (item.rank !== 1) return false;
        } else if (item.tie_group !== leadTieGroup) {
          return false;
        }
      } else if (tab === "picks") {
        if (
          item.config_id !== recommendedConfigId &&
          item.config_id !== incumbentConfigId
        ) {
          return false;
        }
      }
      if (!needle) return true;
      const hay = [
        item.config_id,
        stackText(item.options, factorKeys),
        ...factorKeys.map((factor) => String(item.options?.[factor] ?? "")),
      ]
        .join(" ")
        .toLowerCase();
      return hay.includes(needle);
    });
  }, [
    items,
    query,
    tab,
    leadTieGroup,
    recommendedConfigId,
    incumbentConfigId,
    factorKeys,
  ]);

  const metricDomains = useMemo(() => {
    const map = new Map<string, Domain>();
    for (const m of results?.metrics ?? []) {
      const cells = items.map((item) => item.metrics?.[m.name] ?? null);
      map.set(
        m.name,
        m.kind === "rate" ? RATE_DOMAIN : intervalDomain(cells)
      );
    }
    return map;
  }, [items, results?.metrics]);

  const chosenMetric = useMemo(() => {
    if (sortParam && metricsMap.has(sortParam)) return sortParam;
    if (firstPrefMetric) return firstPrefMetric;
    return results?.metrics?.[0]?.name ?? null;
  }, [sortParam, metricsMap, firstPrefMetric, results?.metrics]);

  const chosenHasInterval = useMemo(() => {
    if (!chosenMetric) return false;
    return items.slice(0, ROW_LIMIT).some((item) => {
      const interval = item.metrics?.[chosenMetric]?.interval;
      return (
        typeof interval?.[0] === "number" && typeof interval?.[1] === "number"
      );
    });
  }, [items, chosenMetric]);

  const metricColumnIds = useMemo(() => {
    return new Set(orderedMetrics.ordered.map((m) => m.name));
  }, [orderedMetrics.ordered]);

  const visibleSelectedCount = useMemo(() => {
    return filteredItems.filter((item) => pickedIds.has(item.config_id)).length;
  }, [filteredItems, pickedIds]);

  const allVisibleSelected =
    filteredItems.length > 0 && visibleSelectedCount === filteredItems.length;
  const someVisibleSelected =
    visibleSelectedCount > 0 && visibleSelectedCount < filteredItems.length;

  const toggleSelectAllVisible = () => {
    setPickedIds((prev) => {
      const next = new Set(prev);
      if (allVisibleSelected) {
        for (const item of filteredItems) next.delete(item.config_id);
      } else {
        for (const item of filteredItems) next.add(item.config_id);
      }
      return next;
    });
  };

  const toggleSelectOne = (configId: string) => {
    setPickedIds((prev) => {
      const next = new Set(prev);
      if (next.has(configId)) next.delete(configId);
      else next.add(configId);
      return next;
    });
  };

  const columns = useMemo(() => {
    const cols: ColumnDef<TableFeatures, LeaderboardItem>[] = [];

    // 1. Checkbox selection column (prototype)
    cols.push(
      columnHelper.display({
        id: "select",
        header: () => (
          <input
            type="checkbox"
            checked={allVisibleSelected}
            ref={(el) => {
              if (el) el.indeterminate = someVisibleSelected;
            }}
            disabled={filteredItems.length === 0}
            onChange={toggleSelectAllVisible}
            aria-label="Select all visible setups"
            className="h-3.5 w-3.5 rounded-[3px] border-border-default accent-accent cursor-pointer"
          />
        ),
        enableHiding: false,
        enableSorting: false,
        cell: ({ row }) => {
          const item = row.original;
          return (
            <input
              type="checkbox"
              checked={pickedIds.has(item.config_id)}
              onChange={() => toggleSelectOne(item.config_id)}
              onClick={(e) => e.stopPropagation()}
              aria-label={`Select rank ${item.rank} for comparison`}
              className="h-3.5 w-3.5 rounded-[3px] border-border-default accent-accent cursor-pointer"
            />
          );
        },
      })
    );

    // 2. Rank (2-digit mono: 01, 02...)
    cols.push(
      columnHelper.display({
        id: "rank",
        header: "Rank",
        enableHiding: false,
        enableSorting: false,
        cell: (info) => {
          const item = info.row.original;
          const isLeader = item.rank === 1;
          const padded = String(item.rank).padStart(2, "0");

          return (
            <div className="flex min-w-0 items-center gap-1.5 whitespace-nowrap">
              {isLeader && (
                <span
                  data-rank-1
                  aria-hidden="true"
                  className="inline-block h-1.5 w-1.5 shrink-0 rounded-[2px] bg-accent"
                />
              )}
              <span
                className={cn(
                  "font-mono text-[11px] tabular-nums",
                  isLeader ? "font-semibold text-accent" : "text-text-muted"
                )}
              >
                {padded}
              </span>
            </div>
          );
        },
      })
    );

    // 3. Configuration (model icon + bold model name + options sub-line + tie/rec/inc badges)
    cols.push(
      columnHelper.display({
        id: "configuration",
        header: "Configuration",
        enableHiding: false,
        enableSorting: false,
        cell: ({ row }) => {
          const item = row.original;
          const leadFactor = factorKeys[0];
          const lead = leadFactor ? item.options?.[leadFactor] : null;
          const leadText =
            lead === null || lead === undefined
              ? leadFactor
                ? null
                : item.config_id
              : String(lead);
          const restValues = factorKeys
            .slice(1)
            .map((factor) => String(item.options?.[factor] ?? "unknown"));
          const fullTitle = `${item.config_id} — ${stackText(item.options, factorKeys)}`;
          const isGemini = String(leadText ?? "").toLowerCase().includes("gemini");
          const isRecommended = Boolean(
            recommendedConfigId && item.config_id === recommendedConfigId
          );
          const isIncumbent = Boolean(
            incumbentConfigId && item.config_id === incumbentConfigId
          );

          return (
            <div className="flex min-w-0 items-center gap-2">
              <span
                aria-hidden="true"
                className="grid h-[27px] w-[27px] shrink-0 place-items-center rounded-[6px] border border-border-hairline bg-surface-raised text-text-muted"
              >
                {isGemini ? (
                  <Target className="h-3.5 w-3.5" />
                ) : (
                  <Layers className="h-3.5 w-3.5" />
                )}
              </span>
              <div className="flex min-w-0 flex-1 flex-col justify-center gap-0.5">
                <div className="flex min-w-0 items-center gap-1.5">
                  <strong
                    data-setup-name
                    title={fullTitle}
                    className="truncate text-[12px] font-semibold leading-tight text-text-primary"
                  >
                    {leadText === null ? <UnknownValue /> : leadText}
                  </strong>
                  {isRecommended && isIncumbent ? (
                    <>
                      <span
                        data-rank-combined="full"
                        className="hidden shrink-0 rounded-[3px] border border-border-hairline bg-surface-raised px-1 py-px text-[9px] font-semibold text-text-secondary xl:inline-block"
                      >
                        recommended · incumbent
                      </span>
                      <span
                        data-rank-combined="short"
                        title="recommended · incumbent"
                        className="shrink-0 rounded-[3px] border border-border-hairline bg-surface-raised px-1 py-px text-[9px] font-semibold text-text-secondary xl:hidden"
                      >
                        rec · inc
                      </span>
                    </>
                  ) : isRecommended ? (
                    <StatusBadge
                      kind="recommended"
                      label="recommended"
                      className="shrink-0 py-0 text-[9px]"
                    />
                  ) : isIncumbent ? (
                    <StatusBadge
                      kind="incumbent"
                      label="incumbent"
                      className="shrink-0 py-0 text-[9px]"
                    />
                  ) : null}
                </div>
                <div className="flex min-w-0 items-center gap-1.5">
                  <small
                    data-setup-options
                    title={fullTitle}
                    className="truncate text-[10px] leading-tight text-text-muted"
                  >
                    {restValues.length > 0 ? restValues.join(" / ") : item.config_id}
                  </small>
                  {item.tie_group !== null && item.tie_group !== undefined && (
                    <span className="shrink-0 rounded-[3px] border border-border-hairline bg-surface-raised px-1 py-px font-mono text-[9px] leading-none text-text-muted">
                      tie {item.tie_group}
                    </span>
                  )}
                </div>
              </div>
            </div>
          );
        },
      })
    );

    // 4. Metric columns (prototype order: Correctness, p95 latency, Net / month, plus optional extras)
    for (const m of orderedMetrics.ordered) {
      const isPrimary = orderedMetrics.primaryNames.has(m.name);
      const isPrimaryNet = m.name === firstPrefMetric && m.kind === "money";
      cols.push(
        columnHelper.display({
          id: m.name,
          header:
            m.name === "net_value_per_month" ? "Net / month" : metricLabel(m.name),
          enableHiding: true,
          enableSorting: true,
          cell: ({ row }) => {
            const item = row.original;
            const metricVal = item.metrics?.[m.name];
            return (
              <MetricValue
                item={item}
                name={m.name}
                info={m}
                metric={metricVal}
                isPrimaryNet={isPrimaryNet}
                isExtraMetric={!isPrimary}
                domain={metricDomains.get(m.name) ?? RATE_DOMAIN}
              />
            );
          },
        })
      );
    }

    // 5. Single Musts summary StatusPill column (per-must breakdown in Tooltip + Inspect dialog)
    cols.push(
      columnHelper.display({
        id: "musts",
        header: "Musts",
        enableHiding: true,
        enableSorting: false,
        cell: ({ row }) => {
          const item = row.original;
          const musts = item.musts ?? [];
          const summary = mustsSummaryStatus(musts);
          const metCount = musts.filter((m) => m.status === "met").length;

          const pill = <StatusPill status={summary} />;
          if (musts.length === 0) {
            return pill;
          }

          return (
            <Tooltip
              content={
                <div className="space-y-1.5">
                  <div className="text-2xs font-semibold uppercase tracking-wide text-text-muted">
                    Must checks ({formatCount(metCount)}/{formatCount(musts.length)} met)
                  </div>
                  <ul className="space-y-1 text-xs">
                    {musts.map((m, i) => (
                      <li key={`${m.must}-${i}`} className="flex items-center justify-between gap-3">
                        <span className="text-text-secondary">{metricLabel(m.must)}</span>
                        <span className="font-semibold uppercase text-text-primary">{m.status}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              }
            >
              <span
                tabIndex={0}
                onClick={(e) => e.stopPropagation()}
                aria-label={`Must checks summary: ${summary}, ${metCount} of ${musts.length} met`}
                className="inline-flex rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
              >
                {pill}
              </span>
            </Tooltip>
          );
        },
      })
    );

    // 6. Row action ("..." opens inspect modal with full intervals and per-must detail)
    cols.push(
      columnHelper.display({
        id: "actions",
        header: () => <span className="sr-only">Inspect setup</span>,
        enableHiding: false,
        enableSorting: false,
        cell: ({ row }) => (
          <button
            type="button"
            title={`Inspect ${row.original.config_id}`}
            aria-label={`Inspect rank ${row.original.rank} details`}
            onClick={(event) => {
              event.stopPropagation();
              setInspectedItem(row.original);
            }}
            className="inline-flex h-7 w-7 items-center justify-center rounded-sm text-text-muted transition-colors hover:bg-surface-raised hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring cursor-pointer"
          >
            <MoreHorizontal aria-hidden="true" className="h-4 w-4" />
          </button>
        ),
      })
    );

    return cols;
  }, [
    allVisibleSelected,
    someVisibleSelected,
    filteredItems.length,
    pickedIds,
    factorKeys,
    orderedMetrics,
    firstPrefMetric,
    metricDomains,
    recommendedConfigId,
    incumbentConfigId,
  ]);

  const hiddenSet = useMemo(() => {
    const explicitHide = new Set(
      (hideParam ?? "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean)
    );
    const explicitShow = new Set(
      (showParam ?? "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean)
    );
    const merged = new Set<string>(explicitHide);
    for (const colId of defaultHiddenMetricIds) {
      if (!explicitShow.has(colId)) {
        merged.add(colId);
      }
    }
    return merged;
  }, [hideParam, showParam, defaultHiddenMetricIds]);

  const columnVisibility = useMemo<ColumnVisibilityState>(() => {
    const map: ColumnVisibilityState = {
      select: true,
      rank: true,
      configuration: true,
      actions: true,
    };
    for (const col of columns) {
      if (col.id && !(col.id in map)) {
        map[col.id] = !hiddenSet.has(col.id);
      }
    }
    return map;
  }, [columns, hiddenSet]);

  const toggleColumn = (colId: string, makeVisible: boolean) => {
    const nextHide = new Set(
      (hideParam ?? "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean)
    );
    const nextShow = new Set(
      (showParam ?? "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean)
    );

    if (defaultHiddenMetricIds.has(colId)) {
      if (makeVisible) nextShow.add(colId);
      else nextShow.delete(colId);
    } else {
      if (makeVisible) nextHide.delete(colId);
      else nextHide.add(colId);
    }

    const nextParams = new URLSearchParams(searchParams);
    const hideArr = Array.from(nextHide).sort();
    const showArr = Array.from(nextShow).sort();
    if (hideArr.length > 0) nextParams.set("hide", hideArr.join(","));
    else nextParams.delete("hide");
    if (showArr.length > 0) nextParams.set("show", showArr.join(","));
    else nextParams.delete("show");
    setSearchParams(nextParams);
  };

  const sorting = useMemo<SortingState>(() => {
    if (!sortParam) return [];
    const info = metricsMap.get(sortParam);
    const defaultDir = info?.direction === "lower" ? "asc" : "desc";
    const activeDir =
      orderParam === "asc" || orderParam === "desc" ? orderParam : defaultDir;
    return [{ id: sortParam, desc: activeDir === "desc" }];
  }, [sortParam, orderParam, metricsMap]);

  const handleMetricSort = (metricName: string) => {
    const info = metricsMap.get(metricName);
    const defaultDir: "asc" | "desc" =
      info?.direction === "lower" ? "asc" : "desc";
    const otherDir: "asc" | "desc" = defaultDir === "asc" ? "desc" : "asc";

    const nextParams = new URLSearchParams(searchParams);
    const currentSort = nextParams.get("sort");
    const currentOrder = nextParams.get("order");

    if (currentSort !== metricName) {
      nextParams.set("sort", metricName);
      nextParams.set("order", defaultDir);
    } else {
      const activeDir =
        currentOrder === "asc" || currentOrder === "desc"
          ? currentOrder
          : defaultDir;
      if (activeDir === defaultDir) {
        nextParams.set("sort", metricName);
        nextParams.set("order", otherDir);
      } else {
        nextParams.delete("sort");
        nextParams.delete("order");
      }
    }
    setSearchParams(nextParams);
  };

  const table = useTable({
    features,
    data: filteredItems,
    columns,
    state: {
      sorting,
      columnVisibility,
    },
    manualSorting: true,
    enableSortingRemoval: true,
  });

  const [scrollElement, setScrollElement] = useState<HTMLDivElement | null>(null);
  const attachSection = React.useCallback((node: HTMLElement | null) => {
    setScrollElement(
      node?.querySelector<HTMLDivElement>(
        '[role="region"][aria-label="Leaderboard table"]'
      ) ?? null
    );
  }, []);
  const rowRefs = useRef<Map<number, HTMLDivElement>>(new Map());
  const [focusedIndex, setFocusedIndex] = useState<number>(0);

  const rowVirtualizer = useVirtualizer({
    count: table.getRowModel().rows.length,
    getScrollElement: () => scrollElement,
    estimateSize: () => 44,
    overscan: 10,
    initialRect: { width: 1000, height: 600 },
    observeElementRect: (instance, cb) => {
      const element = instance.scrollElement;
      if (!element) return;
      const width = element.clientWidth || 1000;
      const height = element.clientHeight || 600;
      cb({ width, height });
      if (typeof ResizeObserver !== "undefined") {
        const observer = new ResizeObserver(() => {
          cb({
            width: element.clientWidth || 1000,
            height: element.clientHeight || 600,
          });
        });
        observer.observe(element);
        return () => observer.disconnect();
      }
    },
  });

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
      const input = searchRef.current;
      if (!input) return;
      event.preventDefault();
      input.focus();
    };
    window.addEventListener("keydown", onSlash);
    return () => window.removeEventListener("keydown", onSlash);
  }, []);

  const handleRowKeyDown = (
    e: React.KeyboardEvent,
    index: number,
    configId: string
  ) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      const next = Math.min(filteredItems.length - 1, index + 1);
      setFocusedIndex(next);
      rowVirtualizer.scrollToIndex(next, { align: "auto" });
      rowRefs.current.get(next)?.focus();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      const prev = Math.max(0, index - 1);
      setFocusedIndex(prev);
      rowVirtualizer.scrollToIndex(prev, { align: "auto" });
      rowRefs.current.get(prev)?.focus();
    } else if (e.key === "Home") {
      e.preventDefault();
      setFocusedIndex(0);
      rowVirtualizer.scrollToIndex(0, { align: "auto" });
      rowRefs.current.get(0)?.focus();
    } else if (e.key === "End") {
      e.preventDefault();
      const last = filteredItems.length - 1;
      setFocusedIndex(last);
      rowVirtualizer.scrollToIndex(last, { align: "auto" });
      rowRefs.current.get(last)?.focus();
    } else if (e.key === "Enter") {
      e.preventDefault();
      navigate(`/config/${encodeURIComponent(configId)}`);
    }
  };

  const visibleColumns = table.getVisibleLeafColumns();
  const gridTemplate = useMemo(() => {
    return visibleColumns
      .map((col) => {
        if (col.id === "select") return "var(--lb-select-width)";
        if (col.id === "rank") return "var(--lb-rank-width)";
        if (col.id === "configuration") return "var(--lb-config-width)";
        if (col.id === "actions") return "52px";
        if (col.id === "musts") return "116px";
        if (col.id === "correctness") return "164px";
        if (col.id === "latency_p95_s" || col.id === "latency_mean_s") return "112px";
        if (col.id === firstPrefMetric) return "184px";
        if (metricColumnIds.has(col.id)) return "240px";
        return "120px";
      })
      .join(" ");
  }, [visibleColumns, firstPrefMetric, metricColumnIds]);

  const pinClass = (colId: string, layer: "header" | "body"): string | null => {
    const z = layer === "header" ? "z-[2]" : "z-[1]";
    if (colId === "select") return cn("sticky left-0", z);
    if (colId === "rank") return cn("sticky left-[var(--lb-select-width)]", z);
    if (colId === "configuration") {
      return cn(
        "sticky left-[calc(var(--lb-select-width)+var(--lb-rank-width))]",
        z
      );
    }
    return null;
  };

  const hideableColumns = useMemo(() => {
    return columns.filter(
      (c) =>
        c.id !== "select" &&
        c.id !== "rank" &&
        c.id !== "configuration" &&
        c.id !== "actions"
    );
  }, [columns]);

  // KPI strip values and mini visuals (API-supplied numbers only)
  const leadItem = items[0];
  const leadingContext = formatLeadingContext(leadItem, factorKeys);
  const correctnessInfo = metricsMap.get("correctness") ?? null;
  const leadCorrectness = leadItem?.metrics?.correctness;
  const kpiMetricName =
    chosenMetric && chosenMetric !== "correctness"
      ? chosenMetric
      : orderedMetrics.ordered.find((m) => m.name !== "correctness")?.name ?? chosenMetric;
  const kpiMetricInfo = kpiMetricName ? metricsMap.get(kpiMetricName) ?? null : null;
  const kpiMetricCell = kpiMetricName ? leadItem?.metrics?.[kpiMetricName] : undefined;

  const kpiSparkValues = useMemo(() => {
    if (!kpiMetricName) return [] as Array<{ id: string; value: number; isLead: boolean }>;
    return items
      .slice(0, 12)
      .map((item, idx) => ({
        id: item.config_id,
        value: item.metrics?.[kpiMetricName]?.value,
        isLead: idx === 0,
      }))
      .filter((entry): entry is { id: string; value: number; isLead: boolean } =>
        typeof entry.value === "number" && Number.isFinite(entry.value)
      );
  }, [items, kpiMetricName]);

  if (isLeaderboardLoading || isResultsLoading) {
    return (
      <section className="space-y-4">
        <LeaderboardPageTitle />
        <LoadingState rows={10} />
      </section>
    );
  }

  const error = leaderboardError || resultsError;
  if (error) {
    return (
      <section className="space-y-4">
        <LeaderboardPageTitle />
        <ErrorState
          error={error}
          onRetry={() => {
            void refetchLeaderboard();
            void refetchResults();
          }}
        />
      </section>
    );
  }

  if (items.length === 0) {
    return (
      <section data-ready className="space-y-4">
        <LeaderboardPageTitle />
        <p className="text-sm font-medium text-text-secondary">
          {formatCount(total)} configurations
        </p>
        <EmptyState
          title="No configurations found"
          description="No measured configuration is available in this result."
        />
      </section>
    );
  }

  const comparedItems = items.filter((item) => pickedIds.has(item.config_id));

  return (
    <section data-ready ref={attachSection} className="space-y-6">
      <LeaderboardPageTitle />

      <KpiStrip
        columns={4}
        eyebrow="Leading so far"
        context={leadingContext}
        estimate={<SearchEstimate />}
      >
        <KpiTile
          label="Setups ranked"
          value={formatCount(total)}
          visual={
            <div
              aria-hidden="true"
              className="flex h-2 w-full items-center gap-[2px]"
            >
              {items.slice(0, 16).map((item) => {
                const status = mustsSummaryStatus(item.musts);
                return (
                  <span
                    key={item.config_id}
                    className={cn(
                      "h-full flex-1 rounded-[1.5px]",
                      status === "met"
                        ? "bg-status-met-border"
                        : status === "failed"
                          ? "bg-status-failed-border"
                          : "bg-status-provisional-border"
                    )}
                  />
                );
              })}
            </div>
          }
          subline="API ranking, best first"
        />

        {typeof leadCorrectness?.value === "number" ? (
          <KpiTile
            label="Correctness · rank 1"
            value={formatMetric(leadCorrectness.value, correctnessInfo)}
            visual={
              <ScoreBar
                value={leadCorrectness.value}
                segments={20}
                height={8}
                label={`Rank 1 correctness ${formatRate(leadCorrectness.value)}`}
              />
            }
            subline={
              leadCorrectness.interval
                ? formatInterval(
                    leadCorrectness.value,
                    leadCorrectness.interval,
                    (x) => formatMetric(x, correctnessInfo)
                  )
                : "Observed on race tasks"
            }
          />
        ) : (
          <KpiTile
            label="Correctness · rank 1"
            value="—"
            subline="Not measured on rank 1"
          />
        )}

        <KpiTile
          label={
            kpiMetricName === "net_value_per_month"
              ? "Net value / mo · rank 1"
              : kpiMetricName
                ? `${metricLabel(kpiMetricName)} · rank 1`
                : "Rank 1 metric"
          }
          value={
            kpiMetricName
              ? formatShortMetric(kpiMetricCell?.value, kpiMetricInfo)
              : "—"
          }
          visual={
            kpiSparkValues.length > 1 ? (
              <div
                aria-hidden="true"
                className="flex h-[21px] w-full items-end gap-[3px]"
              >
                {(() => {
                  const vals = kpiSparkValues.map((v) => v.value);
                  const min = Math.min(...vals);
                  const max = Math.max(...vals);
                  const span = max - min;
                  return kpiSparkValues.map((entry) => {
                    const pct =
                      span > 0
                        ? 24 + ((entry.value - min) / span) * 76
                        : 75;
                    return (
                      <span
                        key={entry.id}
                        className={cn(
                          "flex-1 rounded-t-[1.5px]",
                          entry.isLead
                            ? "bg-chart-recommended"
                            : "bg-chart-recommended/60"
                        )}
                        style={{ height: `${Math.round(pct)}%` }}
                      />
                    );
                  });
                })()}
              </div>
            ) : undefined
          }
          subline={
            kpiMetricName
              ? formatInterval(
                  kpiMetricCell?.value,
                  kpiMetricCell?.interval,
                  (x) => formatMetric(x, kpiMetricInfo)
                )
              : "no metric in this result"
          }
        />

        <KpiTile
          label="Musts met · rank 1"
          value={
            firstRowMusts.length > 0
              ? `${formatCount(
                  firstRowMusts.filter((m) => m.status === "met").length
                )}/${formatCount(firstRowMusts.length)}`
              : "—"
          }
          visual={
            firstRowMusts.length > 0 ? (
              <div
                aria-hidden="true"
                className="flex h-2 w-full items-center gap-[3px]"
              >
                {firstRowMusts.map((m, idx) => (
                  <span
                    key={`${m.must}-${idx}`}
                    className={cn(
                      "h-full flex-1 rounded-[1.5px]",
                      m.status === "met"
                        ? "bg-status-met-border"
                        : m.status === "failed"
                          ? "bg-status-failed-border"
                          : "bg-status-provisional-border"
                    )}
                  />
                ))}
              </div>
            ) : undefined
          }
          subline="must statuses on the leading setup"
        />
      </KpiStrip>

      <div className="overflow-hidden rounded-[10px] border border-border-hairline bg-surface shadow-xs">
        <div className="px-5 pt-4 pb-3">
          <SectionHeader
            level={2}
            title="Setup rankings"
            count={`${formatCount(total)} configurations`}
            className="mb-0"
            actions={
              <DropdownMenu.Root modal={false}>
                <DropdownMenu.Trigger asChild>
                  <button
                    type="button"
                    aria-label="Columns. Toggle column visibility"
                    className="inline-flex items-center gap-1.5 rounded-md border border-border-hairline bg-surface px-2.5 py-1 text-xs font-medium text-text-secondary hover:bg-surface-raised focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring cursor-pointer"
                  >
                    Columns
                  </button>
                </DropdownMenu.Trigger>
                <DropdownMenu.Portal>
                  <DropdownMenu.Content
                    align="end"
                    className="z-50 min-w-48 max-h-80 overflow-y-auto bg-surface border border-border-hairline rounded-md p-1.5 shadow-lg text-xs"
                  >
                    <DropdownMenu.Label className="px-2 py-1 text-text-muted font-semibold">
                      Toggle columns
                    </DropdownMenu.Label>
                    {hideableColumns.map((col) => {
                      const colId = col.id;
                      if (!colId) return null;
                      const isVisible = !hiddenSet.has(colId);
                      const headerText =
                        typeof col.header === "string" ? col.header : colId;
                      return (
                        <DropdownMenu.CheckboxItem
                          key={colId}
                          checked={isVisible}
                          onCheckedChange={(checked) =>
                            toggleColumn(colId, checked)
                          }
                          className="flex items-center gap-2 px-2 py-1.5 rounded outline-none cursor-pointer hover:bg-surface-raised focus:bg-surface-raised text-text-secondary select-none"
                        >
                          <DropdownMenu.ItemIndicator className="w-3.5 h-3.5 inline-flex items-center justify-center text-accent font-bold">
                            ✓
                          </DropdownMenu.ItemIndicator>
                          <span>{headerText}</span>
                        </DropdownMenu.CheckboxItem>
                      );
                    })}
                  </DropdownMenu.Content>
                </DropdownMenu.Portal>
              </DropdownMenu.Root>
            }
          />
          {sortParam && (
            <p className="mt-2 text-xs text-text-muted">
              Sorted by {metricLabel(sortParam)}{" "}
              <span className="font-mono text-2xs">
                (sort={sortParam}
                {orderParam ? `, order=${orderParam}` : ""})
              </span>
              . Rank is the API&apos;s ranking and does not change.
            </p>
          )}
        </div>

        <div className="flex min-h-[43px] flex-wrap items-center gap-3 border-b border-border-hairline px-5">
          <div
            role="group"
            aria-label="Which setups"
            className="flex items-center gap-[18px]"
          >
            {(
              [
                { value: "all", label: "All setups" },
                { value: "tied", label: "Leading tie group" },
                { value: "picks", label: "Recommended & incumbent" },
              ] as const
            ).map((option) => (
              <button
                key={option.value}
                type="button"
                aria-pressed={tab === option.value}
                onClick={() => setTab(option.value)}
                className={cn(
                  "border-b-2 border-transparent pt-[3px] pb-1.5 text-sm text-text-muted transition-colors hover:text-text-primary cursor-pointer",
                  tab === option.value &&
                    "border-accent font-semibold text-accent"
                )}
              >
                {option.label}
              </button>
            ))}
          </div>

          <div className="ml-auto flex items-center gap-2">
            {pickedIds.size >= 2 && (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => setCompareOpen(true)}
              >
                Compare {formatCount(pickedIds.size)}
              </Button>
            )}
            <label className="flex h-[27px] items-center gap-1.5 rounded-[5px] border border-border-hairline bg-surface-raised px-2 text-text-muted focus-within:ring-2 focus-within:ring-focus-ring">
              <Search aria-hidden="true" className="h-3 w-3 shrink-0" />
              <input
                ref={searchRef}
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Escape") setQuery("");
                }}
                aria-label="Search configurations"
                placeholder="Find setup"
                className="w-[95px] bg-transparent text-2xs text-text-primary outline-none placeholder:text-text-muted"
              />
              <kbd
                aria-hidden="true"
                className="rounded-[3px] border border-border-hairline px-1 text-[9px] text-text-muted"
              >
                /
              </kbd>
            </label>
          </div>
        </div>

        <ScrollRegion
          label="Leaderboard table"
          className="[--lb-select-width:42px] [--lb-rank-width:56px] [--lb-config-width:minmax(250px,1fr)] xl:[--lb-config-width:minmax(330px,1fr)] [&>div:first-child]:max-h-[600px] [&>div:first-child]:focus-visible:ring-inset"
        >
          <div
            role="table"
            aria-label="Leaderboard"
            aria-rowcount={filteredItems.length + 1}
            aria-colcount={visibleColumns.length}
            className="w-max min-w-full"
          >
            <div role="rowgroup" aria-label="Leaderboard header">
              {table.getHeaderGroups().map((headerGroup) => (
                <div
                  key={headerGroup.id}
                  role="row"
                  aria-rowindex={1}
                  style={{
                    display: "grid",
                    gridTemplateColumns: gridTemplate,
                    width: "100%",
                  }}
                  className="sticky top-0 z-10 border-b border-border-hairline bg-surface-raised"
                >
                  {headerGroup.headers.map((header) => {
                    const colId = header.column.id;
                    const pin = pinClass(colId, "header");
                    const isMetric = metricColumnIds.has(colId);
                    const isSorted = sortParam === colId;
                    const info = metricsMap.get(colId);
                    const defaultDir =
                      info?.direction === "lower" ? "asc" : "desc";
                    const currentDir =
                      orderParam === "asc" || orderParam === "desc"
                        ? orderParam
                        : defaultDir;

                    let ariaSort: "ascending" | "descending" | "none" | undefined;
                    if (isMetric) {
                      if (isSorted) {
                        ariaSort = currentDir === "asc" ? "ascending" : "descending";
                      } else {
                        ariaSort = "none";
                      }
                    }

                    return (
                      <div
                        key={header.id}
                        role="columnheader"
                        aria-sort={ariaSort}
                        data-column={colId}
                        className={cn(
                          "flex items-center px-2 py-2 text-left text-[9px] font-semibold uppercase tracking-[0.075em] text-text-secondary xl:px-2.5",
                          colId === "select" && "justify-center pl-4 pr-1",
                          isMetric && "justify-between gap-1",
                          pin !== null && "bg-surface-raised",
                          pin
                        )}
                      >
                        {isMetric ? (
                          <button
                            type="button"
                            title={`API metric name: ${colId}`}
                            onClick={() => handleMetricSort(colId)}
                            className="flex w-full items-center justify-between gap-1 hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring rounded cursor-pointer"
                          >
                            <table.FlexRender header={header} />
                            {isSorted && (
                              <span aria-hidden="true" className="font-bold">
                                {currentDir === "asc" ? " ▲" : " ▼"}
                              </span>
                            )}
                          </button>
                        ) : (
                          <span>
                            <table.FlexRender header={header} />
                          </span>
                        )}
                      </div>
                    );
                  })}
                </div>
              ))}
            </div>

            <div
              role="rowgroup"
              aria-label="Leaderboard rows"
              style={{
                height: `${rowVirtualizer.getTotalSize()}px`,
                width: "100%",
                position: "relative",
              }}
            >
              {rowVirtualizer.getVirtualItems().map((virtualRow) => {
                const row = table.getRowModel().rows[virtualRow.index];
                if (!row) return null;
                const item = row.original;
                const isFocused = virtualRow.index === focusedIndex;
                const previousTie =
                  virtualRow.index > 0 ? filteredItems[virtualRow.index - 1]?.tie_group : undefined;
                const newTieGroup =
                  virtualRow.index > 0 && item.tie_group !== previousTie;

                return (
                  <div
                    key={item.config_id}
                    role="row"
                    aria-rowindex={virtualRow.index + 2}
                    tabIndex={isFocused ? 0 : -1}
                    ref={(el) => {
                      if (el) rowRefs.current.set(virtualRow.index, el);
                      else rowRefs.current.delete(virtualRow.index);
                    }}
                    aria-label={
                      factorKeys.length > 0
                        ? stackText(item.options, factorKeys)
                        : undefined
                    }
                    aria-description="Press Enter to open this configuration"
                    onClick={() => navigate(`/config/${encodeURIComponent(item.config_id)}`)}
                    onFocus={() => setFocusedIndex(virtualRow.index)}
                    onKeyDown={(e) =>
                      handleRowKeyDown(e, virtualRow.index, item.config_id)
                    }
                    style={{
                      display: "grid",
                      gridTemplateColumns: gridTemplate,
                      position: "absolute",
                      top: 0,
                      left: 0,
                      width: "100%",
                      height: `${virtualRow.size}px`,
                      transform: `translateY(${virtualRow.start}px)`,
                    }}
                    className={cn(
                      "group items-stretch hover:bg-surface-raised cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-focus-ring select-none border-b border-border-hairline",
                      newTieGroup && "border-t-2 border-border-strong"
                    )}
                  >
                    {row.getVisibleCells().map((cell) => {
                      const pin = pinClass(cell.column.id, "body");
                      const isMetric = metricColumnIds.has(cell.column.id);
                      return (
                        <div
                          role="cell"
                          key={cell.id}
                          data-column={cell.column.id}
                          data-metric={isMetric ? cell.column.id : undefined}
                          className={cn(
                            "relative flex min-w-0 items-center px-2 text-text-primary xl:px-2.5",
                            cell.column.id === "select" && "justify-center pl-4 pr-1",
                            cell.column.id === "actions" && "justify-end pr-3",
                            isMetric ? "text-xs" : "text-xs",
                            pin !== null &&
                              "bg-surface group-hover:bg-surface-raised group-focus-visible:bg-surface-raised",
                            pin
                          )}
                        >
                          <table.FlexRender cell={cell} />
                        </div>
                      );
                    })}
                  </div>
                );
              })}
            </div>
          </div>
        </ScrollRegion>

        <p className="border-t border-border-hairline px-5 py-[9px] text-2xs text-text-muted">
          {`${formatCount(filteredItems.length)} of ${formatCount(total)} ranked setups · Search order from the evaluation · search estimate (optimistic)`}
        </p>
      </div>

      {filteredItems.length === 0 && (
        <p className="text-xs text-text-muted">
          No setup matches this filter. The counts above still describe the whole result.
        </p>
      )}

      {chosenMetric && (
        <Section
          title={`${
            chosenHasInterval ? "Confidence intervals" : "Point estimates"
          }: ${metricLabel(chosenMetric)}`}
          description="The first 20 configurations on this page, in API order. The setup table above is the table alternative."
        >
          <LeaderboardForest
            items={items}
            metric={chosenMetric}
            info={metricsMap.get(chosenMetric)}
            factors={factorKeys}
            recommendedConfigId={recommendedConfigId}
            incumbentConfigId={incumbentConfigId}
            onSelect={(configId) => navigate(`/config/${encodeURIComponent(configId)}`)}
          />
        </Section>
      )}

      <p className="text-xs text-text-muted xl:hidden">
        Scroll sideways to see every column.
      </p>

      {inspectedItem && (
        <SetupDialog
          title={
            factorKeys[0]
              ? String(inspectedItem.options?.[factorKeys[0]] ?? inspectedItem.config_id)
              : inspectedItem.config_id
          }
          subtitle={`${stackText(inspectedItem.options, factorKeys)} · Rank ${inspectedItem.rank} · Tie group ${inspectedItem.tie_group}`}
          onClose={() => setInspectedItem(null)}
        >
          <div className="flex items-center justify-between gap-2">
            <SearchEstimate />
            <Button
              type="button"
              variant="primary"
              size="sm"
              onClick={() => {
                const id = inspectedItem.config_id;
                setInspectedItem(null);
                navigate(`/config/${encodeURIComponent(id)}`);
              }}
            >
              Open full configuration
            </Button>
          </div>

          <div>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-text-muted">
              Metrics &amp; intervals
            </h3>
            <dl className="divide-y divide-border-hairline rounded-md border border-border-hairline">
              {orderedMetrics.ordered.map((m) => {
                const cell = inspectedItem.metrics?.[m.name];
                return (
                  <div
                    key={m.name}
                    className="flex items-baseline justify-between gap-4 px-3 py-2 text-xs"
                  >
                    <dt className="text-text-secondary">{metricLabel(m.name)}</dt>
                    <dd className="font-mono tabular-nums text-text-primary">
                      {cell && typeof cell.value === "number" ? (
                        formatInterval(cell.value, cell.interval, (v) =>
                          formatMetric(v, m)
                        )
                      ) : (
                        <UnknownValue />
                      )}
                    </dd>
                  </div>
                );
              })}
            </dl>
          </div>

          <div>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-text-muted">
              Must statuses
            </h3>
            {inspectedItem.musts && inspectedItem.musts.length > 0 ? (
              <dl className="divide-y divide-border-hairline rounded-md border border-border-hairline">
                {inspectedItem.musts.map((m, idx) => (
                  <div
                    key={`${m.must}-${idx}`}
                    className="flex items-center justify-between gap-4 px-3 py-2 text-xs"
                  >
                    <div>
                      <dt className="font-medium text-text-primary">
                        {metricLabel(m.must)}
                      </dt>
                      {typeof m.runs_needed === "number" && (
                        <span className="text-2xs text-text-muted">
                          {formatCount(m.runs_needed)} more runs needed
                        </span>
                      )}
                    </div>
                    <dd>
                      <MustStatus status={m.status} note={m.note} />
                    </dd>
                  </div>
                ))}
              </dl>
            ) : (
              <p className="text-xs text-text-muted">No musts evaluated.</p>
            )}
          </div>
        </SetupDialog>
      )}

      {compareOpen && comparedItems.length >= 2 && (
        <SetupDialog
          title="Compare selected setups"
          subtitle={`${formatCount(comparedItems.length)} configurations`}
          onClose={() => setCompareOpen(false)}
        >
          <SearchEstimate />
          <div className="space-y-4">
            {comparedItems.map((item) => (
              <div
                key={item.config_id}
                className="rounded-md border border-border-hairline p-3 space-y-2"
              >
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <strong className="text-sm font-semibold text-text-primary">
                      #{formatCount(item.rank)}{" "}
                      {factorKeys[0]
                        ? String(item.options?.[factorKeys[0]] ?? item.config_id)
                        : item.config_id}
                    </strong>
                    <p className="text-xs text-text-muted">
                      {stackText(item.options, factorKeys)} · Tie group {item.tie_group}
                    </p>
                  </div>
                  <StatusPill status={mustsSummaryStatus(item.musts)} />
                </div>
                <dl className="grid grid-cols-1 gap-1 text-xs sm:grid-cols-2">
                  {orderedMetrics.ordered
                    .filter((m) => orderedMetrics.primaryNames.has(m.name))
                    .map((m) => {
                      const cell = item.metrics?.[m.name];
                      return (
                        <div key={m.name} className="flex justify-between gap-2">
                          <dt className="text-text-muted">{metricLabel(m.name)}</dt>
                          <dd className="font-mono tabular-nums text-text-primary">
                            {cell && typeof cell.value === "number"
                              ? formatInterval(cell.value, cell.interval, (v) =>
                                  formatMetric(v, m)
                                )
                              : "unknown"}
                          </dd>
                        </div>
                      );
                    })}
                </dl>
              </div>
            ))}
          </div>
        </SetupDialog>
      )}
    </section>
  );
}
