import React, { useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import {
  ArrowRight,
  Check,
  ChevronDown,
  Download,
  MoreHorizontal,
  Play,
  Search,
  Wrench,
} from "lucide-react";
import { useResults } from "../api/queries";
import { useStoredLeaderboard, type LeaderboardItem } from "../api/whatIfQueries";
import { useAllRuns, type RecordView } from "../api/runsAllQueries";
import {
  useConfirmJob,
  useJobStatus,
  useRunOfflineDemo,
  useWorkspaceStatus,
  type JobStatus,
  type WorkspaceResponse,
} from "../api/workspaceStatusQueries";
import { useTitle } from "../lib/useTitle";
import { useColorScheme } from "../lib/colorScheme";
import { DESIGN_TOKENS } from "../lib/tokens";
import { cn } from "../lib/cn";
import { stackText } from "../components/Stack";
import { stackRows } from "../components/Stacks";
import { AnswerCard } from "../components/AnswerCard";
import { HeadlineMetrics } from "../components/HeadlineMetrics";
import { SafetyBound } from "../components/SafetyBound";
import { EChart } from "../components/chart/EChart";
import {
  categoryAxis,
  echarts,
  endBadge,
  formatTooltip,
  standardTooltip,
  valueAxis,
} from "../components/chart/echarts";
import { QueryBoundary } from "../components/ui/query-boundary";
import { errorMessage } from "../components/ui/error-state";
import { Panel, Section } from "../components/ui/panel";
import { CopyButton } from "../components/ui/copy-button";
import { Button } from "../components/ui/button";
import { KpiStrip, KpiTile } from "../components/ui/KpiStrip";
import { SectionHeader } from "../components/ui/SectionHeader";
import { SegmentedControl } from "../components/ui/SegmentedControl";
import { ScoreBar } from "../components/ui/ScoreBar";
import { StatusPill } from "../components/ui/StatusPill";
import { ScrollRegion } from "../components/ui/scroll-region";
import { UnknownValue } from "../components/honesty/UnknownValue";
import { RateNeeds } from "../components/honesty/RateNeeds";
import { SearchEstimate } from "../components/honesty/SearchEstimate";
import {
  formatCount,
  formatMetric,
  formatMoney,
  formatNumber,
  formatRate,
  formatSeconds,
} from "../lib/format";
import { metricLabel } from "../lib/labels";
import { exportJson } from "../components/sweetspot/exportUtils";
import { isRateNeed } from "../lib/demandForm";
import {
  recommendationCase,
  readDemand,
  type MetricMustData,
  type ResultsResponse,
} from "../lib/recommendation";
import {
  RECOMMENDATION_WORDING,
  rateBoundLabel,
  rateLimitLabel,
  scopeLabel,
} from "../lib/wording";

export function buildSummaryText(
  results: ResultsResponse,
  sentence: string,
  factors: string[]
): string {
  const lines: string[] = [];

  lines.push(sentence);

  for (const row of stackRows(results)) {
    const text = stackText(row.options, factors);
    const badge = row.verdict ? ` [${row.verdict}]` : "";
    lines.push(`${row.label}: ${text}${badge}`);
  }

  if (results.headline?.rate_needs && Object.keys(results.headline.rate_needs).length > 0) {
    const rateLines: string[] = [];
    for (const [metric, entry] of Object.entries(results.headline.rate_needs)) {
      const scenLabel = entry.scenario_set.label;
      const popLabel = entry.population.label;
      const deciding =
        entry.deciding_scope === "population"
          ? popLabel
          : entry.deciding_scope === "scenario_set"
            ? scenLabel
            : entry.deciding_scope;
      rateLines.push(
        `${metricLabel(metric)} ${rateBoundLabel(metric)}: ${scenLabel} vs ${popLabel} (deciding: ${deciding})`
      );
    }
    lines.push(rateLines.join("; "));
  }

  if (results.safety) {
    const s = results.safety;
    const basisText = s.basis === "held_out" ? "held-out runs" : "search estimate (optimistic)";
    lines.push(
      `Safety (${rateBoundLabel("violation_rate")}): ${s.violations} violations in ${s.runs} runs across ${s.scenarios} scenarios (${basisText})`
    );
  }

  lines.push(RECOMMENDATION_WORDING.REPORT_ONLY);

  return lines.join("\n");
}

const NEXT_LINKS = [
  {
    to: "/release",
    label: "Release Assurance",
    detail: "held-out confirmation, per-dimension comparison and the scorecard",
  },
  {
    to: "/reliability",
    label: "Stress & Reliability",
    detail: "both scopes per rate need, the safety bound and the variance split",
  },
  {
    to: "/leaderboard",
    label: "Leaderboard",
    detail: "every measured configuration in the API's rank order",
  },
];

function useReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function SegmentedProgressMini({
  fraction,
  label,
}: {
  fraction: number | null;
  label: string;
}) {
  const scheme = useColorScheme();
  const tokens = DESIGN_TOKENS[scheme];
  const count = 24;
  const clamped = fraction != null ? Math.max(0, Math.min(1, fraction)) : 0;
  const values = Array.from({ length: count }, (_, i) =>
    fraction == null ? 0 : Math.max(0, Math.min(1, clamped * count - i))
  );

  const option = useMemo(
    () => ({
      animation: false,
      grid: { left: 0, right: 0, top: 4, bottom: 4 },
      xAxis: { type: "value", show: false, min: 0, max: count },
      yAxis: { type: "value", show: false, min: 0, max: 1 },
      series: [
        {
          type: "custom",
          silent: true,
          data: values.map((v, i) => [i, v]),
          renderItem: (params: any, api: any) => {
            const i = api.value(0);
            const f = api.value(1);
            const c = params.coordSys;
            const step = c.width / count;
            const w = Math.max(1.5, step - 2);
            const h = 8;
            const x = c.x + i * step;
            const y = c.y + (c.height - h) / 2;
            return {
              type: "group",
              children: [
                {
                  type: "rect",
                  shape: { x, y, width: w, height: h, r: 1.3 },
                  style: { fill: tokens.grid },
                },
                ...(f > 0
                  ? [
                      {
                        type: "rect",
                        shape: { x, y, width: w * f, height: h, r: 1.3 },
                        style: { fill: tokens.goodLine },
                      },
                    ]
                  : []),
              ],
            };
          },
        },
      ],
    }),
    [tokens, values]
  );

  return <EChart option={option} ariaLabel={label} height={21} />;
}

function BoundThresholdMini({
  upper,
  limit,
  label,
}: {
  upper: number | null;
  limit: number | null;
  label: string;
}) {
  const scheme = useColorScheme();
  const tokens = DESIGN_TOKENS[scheme];

  const option = useMemo(() => {
    const upperPct = upper != null ? upper * 100 : 0;
    const limitPct = limit != null ? limit * 100 : null;
    const maxAxis = Math.max(upperPct, limitPct ?? 0, 5) * 1.2;
    return {
      animation: false,
      grid: { left: 1, right: 1, top: 4, bottom: 4 },
      xAxis: { type: "value", show: false, min: 0, max: maxAxis },
      yAxis: { type: "category", data: [""], show: false },
      series: [
        {
          type: "bar",
          data: upper != null ? [upperPct] : [],
          barWidth: 6,
          silent: true,
          showBackground: true,
          backgroundStyle: { color: tokens.grid, borderRadius: 3 },
          itemStyle: { color: tokens.riskLine, borderRadius: 3 },
          markLine:
            limitPct != null
              ? {
                  symbol: "none",
                  silent: true,
                  label: { show: false },
                  lineStyle: { width: 2, color: tokens.ink, type: "solid" },
                  data: [{ xAxis: limitPct }],
                }
              : undefined,
        },
      ],
    };
  }, [limit, tokens, upper]);

  return <EChart option={option} ariaLabel={label} height={21} />;
}

function MiniBars({
  values,
  color,
  label,
}: {
  values: number[];
  color: string;
  label: string;
}) {
  const option = useMemo(
    () => ({
      animation: false,
      grid: { left: 0, right: 0, top: 2, bottom: 1 },
      xAxis: { type: "category", data: values.map((_, i) => i), show: false },
      yAxis: { type: "value", show: false },
      series: [
        {
          type: "bar",
          data: values,
          barWidth: "69%",
          silent: true,
          itemStyle: { color, borderRadius: [1, 1, 0, 0] },
        },
      ],
    }),
    [color, values]
  );

  if (values.length === 0) {
    return <span className="text-[10px] text-text-muted">unavailable</span>;
  }

  return <EChart option={option} ariaLabel={label} height={21} />;
}

function areaFade(hex: string) {
  const parsed = echarts.color.parse(hex);
  if (!parsed) return undefined;
  const rgb = parsed.slice(0, 3).join(",");
  return new echarts.graphic.LinearGradient(0, 0, 0, 1, [
    { offset: 0, color: `rgba(${rgb}, 0.15)` },
    { offset: 1, color: `rgba(${rgb}, 0.015)` },
  ]);
}

function OperatingCostPanel({
  leadRuns,
  currentRuns,
  leadMonthly,
  currentMonthly,
  volumePerMonth,
  hasCurrent,
}: {
  leadRuns: RecordView[];
  currentRuns: RecordView[];
  leadMonthly: number | null;
  currentMonthly: number | null;
  volumePerMonth: number | null;
  hasCurrent: boolean;
}) {
  const scheme = useColorScheme();
  const tokens = DESIGN_TOKENS[scheme];
  const reducedMotion = useReducedMotion();
  const [costView, setCostView] = useState<"trace" | "month">("trace");
  const [showLead, setShowLead] = useState(true);
  const [showCurrent, setShowCurrent] = useState(true);

  const leadTrace = useMemo(() => leadRuns.map((r) => r.cost_usd), [leadRuns]);
  const currentTrace = useMemo(() => currentRuns.map((r) => r.cost_usd), [currentRuns]);

  const option = useMemo(() => {
    const selected: Record<string, boolean> = {
      "Leading setup": showLead,
      ...(hasCurrent ? { "Current setup": showCurrent } : {}),
    };

    if (costView === "month") {
      const catLabel =
        volumePerMonth != null ? `${formatCount(volumePerMonth)} tasks / month` : "Monthly cost";
      const series = [
        {
          type: "bar",
          name: "Leading setup",
          data: leadMonthly != null ? [leadMonthly] : [],
          barMaxWidth: 50,
          itemStyle: { color: tokens.goodLine, borderRadius: [4, 4, 0, 0] },
          label: {
            show: true,
            position: "top",
            formatter: (p: any) => formatMoney(p.value),
            color: tokens.good,
            fontSize: 11,
          },
        },
        ...(hasCurrent
          ? [
              {
                type: "bar",
                name: "Current setup",
                data: currentMonthly != null ? [currentMonthly] : [],
                barMaxWidth: 50,
                itemStyle: { color: tokens.blue, borderRadius: [4, 4, 0, 0] },
                label: {
                  show: true,
                  position: "top",
                  formatter: (p: any) => formatMoney(p.value),
                  color: tokens.blue,
                  fontSize: 11,
                },
              },
            ]
          : []),
      ];

      return {
        animation: !reducedMotion,
        animationDuration: 280,
        animationDurationUpdate: 150,
        legend: {
          show: false,
          data: Object.keys(selected),
          selected,
        },
        grid: { left: 48, right: 16, top: 24, bottom: 26 },
        xAxis: categoryAxis(scheme, [catLabel], { boundaryGap: true }),
        yAxis: valueAxis(scheme, (v: number) => formatMoney(v)),
        tooltip: standardTooltip(scheme, {
          formatter: (ps: any) => {
            const list = Array.isArray(ps) ? ps : [ps];
            return formatTooltip(
              "Monthly running cost",
              list.map((p: any) => ({
                name: p.seriesName,
                value: formatMoney(p.value),
                color: p.color,
              }))
            );
          },
        }),
        series,
      };
    }

    const runCount = Math.max(leadTrace.length, hasCurrent ? currentTrace.length : 0);
    const categories = Array.from({ length: runCount }, (_, i) => String(i + 1));

    const makeLine = (
      name: string,
      data: (number | null)[],
      color: string,
      isLead: boolean
    ) => ({
      type: "line",
      name,
      data,
      symbol: "circle",
      symbolSize: 5,
      showSymbol: false,
      connectNulls: false,
      lineStyle: { width: 1.8, color },
      itemStyle: { color },
      areaStyle: isLead ? { color: areaFade(color) } : undefined,
      endLabel: endBadge(scheme, (p: any) => formatMoney(p.value), {
        color: isLead ? tokens.good : tokens.blue,
        backgroundColor: isLead ? tokens.goodSoft : tokens.blueSoft,
      }),
      labelLayout: { moveOverlap: "shiftY" },
      emphasis: { focus: "series" },
    });

    const series = [
      makeLine("Leading setup", leadTrace, tokens.goodLine, true),
      ...(hasCurrent ? [makeLine("Current setup", currentTrace, tokens.blue, false)] : []),
    ];

    return {
      animation: !reducedMotion,
      animationDuration: 280,
      animationDurationUpdate: 150,
      legend: {
        show: false,
        data: Object.keys(selected),
        selected,
      },
      grid: { left: 54, right: 66, top: 14, bottom: 22 },
      xAxis: categoryAxis(scheme, categories, {
        axisLabel: {
          fontSize: 10,
          color: tokens.faint,
          hideOverlap: true,
          interval: (i: number) => i === 0 || (i + 1) % 10 === 0,
        },
      }),
      yAxis: valueAxis(scheme, (v: number) => `$${v.toFixed(3)}`),
      tooltip: standardTooltip(scheme, {
        formatter: (ps: any) => {
          const list = (Array.isArray(ps) ? ps : [ps]).filter((p: any) => p.value != null);
          const axisVal = list[0]?.axisValue ?? "";
          return formatTooltip(
            `Recorded run ${axisVal}`,
            list.map((p: any) => ({
              name: p.seriesName,
              value: formatMoney(p.value),
              color: p.color,
            }))
          );
        },
      }),
      series,
    };
  }, [
    costView,
    currentMonthly,
    currentTrace,
    hasCurrent,
    leadMonthly,
    leadTrace,
    reducedMotion,
    scheme,
    showCurrent,
    showLead,
    tokens,
    volumePerMonth,
  ]);

  const legendItems = [
    {
      label: "Leading setup",
      color: tokens.goodLine,
      active: showLead,
      toggle: () => setShowLead((v) => !v),
    },
    ...(hasCurrent
      ? [
          {
            label: "Current setup",
            color: tokens.blue,
            active: showCurrent,
            toggle: () => setShowCurrent((v) => !v),
          },
        ]
      : []),
  ];

  return (
    <Panel
      data-card="operating-cost"
      className="flex flex-col rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs"
    >
      <SectionHeader
        eyebrow="Economics"
        title="Operating cost"
        className="mb-2"
        actions={
          <SegmentedControl
            value={costView}
            onChange={setCostView}
            label="Cost chart view"
            size="sm"
            options={[
              { value: "trace", label: "Per run" },
              { value: "month", label: "Monthly" },
            ]}
          />
        }
      />

      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-3">
          {legendItems.map((item) => (
            <button
              key={item.label}
              type="button"
              aria-pressed={item.active}
              onClick={item.toggle}
              className="inline-flex items-center gap-1.5 text-2xs text-text-secondary hover:text-text-primary cursor-pointer"
            >
              <span
                aria-hidden="true"
                className={cn(
                  "grid h-3 w-3 place-items-center rounded-[3px] text-[9px] font-extrabold leading-none",
                  item.active
                    ? "text-on-accent"
                    : "border border-text-muted bg-transparent text-transparent"
                )}
                style={item.active ? { backgroundColor: item.color } : undefined}
              >
                <Check className="h-2.5 w-2.5 stroke-[3]" aria-hidden="true" />
              </span>
              <span>{item.label}</span>
            </button>
          ))}
        </div>
        <span className="font-mono text-[10px] text-text-muted">
          {costView === "month" ? "USD / month" : "USD / run"}
        </span>
      </div>

      <EChart
        option={option}
        ariaLabel={
          costView === "month"
            ? `Monthly running cost. Leading ${formatMoney(leadMonthly)}, current ${formatMoney(currentMonthly)}`
            : "Cost per recorded run in file order. Leading and current setups in US dollars. Missing cost is a gap."
        }
        height="100%"
        className="min-h-[176px] flex-1"
      />
    </Panel>
  );
}

function itemMustStatus(item: LeaderboardItem): "met" | "failed" | "unknown" {
  if (item.all_met) return "met";
  if (item.musts.some((m) => m.status === "failed")) return "failed";
  return "unknown";
}

type SetupFilter = "all" | "tied" | "current";

function readSetupFilter(raw: string | null, hasCurrent: boolean): SetupFilter {
  if (raw === "tied") return "tied";
  // A shared URL can ask for a filter this run cannot offer; show "all" instead
  // of filtering every row out with no visible selected tab.
  if (raw === "current" && hasCurrent) return "current";
  return "all";
}

function DisclosurePanel({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <details className="group rounded-[10px] border border-border-hairline bg-surface shadow-xs">
      <summary className="flex cursor-pointer list-none items-center justify-between gap-3 rounded-[10px] px-5 py-3.5 text-sm font-semibold text-text-primary select-none hover:bg-surface-raised focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring [&::-webkit-details-marker]:hidden">
        <span>{title}</span>
        <ChevronDown
          aria-hidden="true"
          className="h-4 w-4 shrink-0 text-text-muted transition-transform duration-150 motion-reduce:transition-none group-open:rotate-180"
        />
      </summary>
      <div className="border-t border-border-hairline p-4">{children}</div>
    </details>
  );
}

const JOB_STATUS_LABELS: Record<JobStatus, string> = {
  awaiting_smoke_confirmation: "Confirm initial check before starting",
  smoke: "Running initial check…",
  awaiting_confirmation: "Initial check passed. Confirm full run",
  searching: "Comparing setups…",
  confirming: "Running independent verification…",
  completed: "Evaluation complete",
  failed: "Evaluation failed",
  cancelled: "Evaluation cancelled",
};

const JOB_PILL: Record<JobStatus, { status: string; label: string }> = {
  awaiting_smoke_confirmation: { status: "warning", label: "Confirm" },
  smoke: { status: "info", label: "Running" },
  awaiting_confirmation: { status: "warning", label: "Confirm" },
  searching: { status: "info", label: "Running" },
  confirming: { status: "info", label: "Running" },
  completed: { status: "passed", label: "Done" },
  failed: { status: "failed", label: "Failed" },
  cancelled: { status: "unknown", label: "Cancelled" },
};

const NOT_MEASURED_YET = "not measured yet";

function estimateCount(x: number | null | undefined): string {
  return typeof x === "number" && Number.isFinite(x) ? formatCount(x) : NOT_MEASURED_YET;
}

function estimateMoney(x: number | null | undefined): string {
  return typeof x === "number" && Number.isFinite(x) ? formatMoney(x) : NOT_MEASURED_YET;
}

function EmptyWorkspaceOnboarding({ workspace }: { workspace: WorkspaceResponse }) {
  const runDemo = useRunOfflineDemo();
  const confirmJob = useConfirmJob();
  const demoInFlightRef = useRef(false);
  const confirmInFlightRef = useRef(false);

  const trackedJobId = runDemo.data?.job_id ?? workspace.active_job_id ?? null;
  const { data: job, error: jobStatusError } = useJobStatus(trackedJobId);

  const isRunning =
    job?.status === "smoke" ||
    job?.status === "searching" ||
    job?.status === "confirming";
  const needsConfirmation =
    job?.status === "awaiting_confirmation" ||
    job?.status === "awaiting_smoke_confirmation";
  const jobActive = Boolean(
    job && job.status !== "failed" && job.status !== "cancelled"
  );
  const showJobPanel = jobActive || (Boolean(trackedJobId) && !jobStatusError);

  const handleRunDemo = () => {
    if (demoInFlightRef.current || runDemo.isPending || jobActive) return;
    demoInFlightRef.current = true;
    runDemo.mutate(
      {},
      {
        onSettled: () => {
          demoInFlightRef.current = false;
        },
      }
    );
  };

  const handleConfirm = () => {
    if (
      !job ||
      !needsConfirmation ||
      confirmInFlightRef.current ||
      confirmJob.isPending
    ) {
      return;
    }
    confirmInFlightRef.current = true;
    confirmJob.mutate(
      { jobId: job.job_id, confirm: true },
      {
        onSettled: () => {
          confirmInFlightRef.current = false;
        },
      }
    );
  };

  const actionError = runDemo.error ?? confirmJob.error ?? (jobActive ? null : jobStatusError);
  const actionAlert =
    actionError != null ? (
      <div
        role="alert"
        className="rounded-md border border-status-failed-border bg-status-failed-bg px-4 py-3 text-sm text-status-failed-text"
      >
        {errorMessage(actionError)}
      </div>
    ) : null;
  const pill = job ? (JOB_PILL[job.status] ?? { status: "info", label: "Running" }) : null;
  const statusText = job
    ? (JOB_STATUS_LABELS[job.status] ?? "Evaluation in progress…")
    : "Loading evaluation status…";

  const preSmokeEstimate = job?.pre_smoke ?? null;
  const smokeEstimate = job?.smoke ?? null;
  const runCounts =
    job?.status === "awaiting_smoke_confirmation"
      ? preSmokeEstimate
        ? `${estimateCount(preSmokeEstimate.smoke_runs)} initial check runs, up to ${estimateCount(
            preSmokeEstimate.worst_case_race_runs
          )} runs in the full run, ${estimateCount(
            preSmokeEstimate.confirmation_runs
          )} confirmation runs`
        : NOT_MEASURED_YET
      : smokeEstimate
        ? `${estimateCount(smokeEstimate.ok)} check runs passed, up to ${estimateCount(
            smokeEstimate.worst_case_race_runs
          )} runs in the full run, ${estimateCount(
            smokeEstimate.confirmation_runs
          )} confirmation runs`
        : NOT_MEASURED_YET;

  return (
    <section data-ready className="space-y-6 pb-[0.5px]">
      <header className="flex flex-wrap items-start justify-between gap-3 pb-1">
        <div className="min-w-0">
          <div className="mb-1.5 flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.12em] text-accent">
            <span className="inline-block h-0.5 w-[17px] bg-accent" aria-hidden="true" />
            <span>Evaluation workspace</span>
          </div>
          <h1 className="text-[34px] font-semibold leading-[38px] tracking-[-1.75px] text-text-primary xl:text-[38px] xl:leading-[44px]">
            Overview
          </h1>
          <p className="mt-1 text-sm text-text-muted">
            Workspace: {workspace.workspace_name}
          </p>
        </div>
      </header>

      {!showJobPanel ? (
        <Section
          title="No evaluation results yet"
          description="Run the offline demo to inspect a complete evaluation without an API key, or create a test setup for your own agent."
        >
          <Panel className="space-y-4 p-5">
            <div className="flex flex-wrap items-center gap-3">
              <Button
                variant="primary"
                size="md"
                loading={runDemo.isPending}
                disabled={!workspace.write_enabled}
                onClick={handleRunDemo}
              >
                <Play className="h-4 w-4" aria-hidden="true" />
                Run offline demo
              </Button>
              <Link
                to="/setup"
                className="inline-flex h-9 items-center gap-2 rounded-md border border-border-hairline bg-surface px-3.5 text-sm font-medium text-text-primary shadow-xs transition-colors hover:bg-surface-raised focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring focus-visible:ring-offset-2 focus-visible:ring-offset-canvas"
              >
                <Wrench className="h-4 w-4" aria-hidden="true" />
                Create a test setup
              </Link>
            </div>

            {!workspace.write_enabled && (
              <p className="text-xs text-text-muted">
                Write actions are disabled because the server is not bound to localhost.
              </p>
            )}

            {job && (job.status === "failed" || job.status === "cancelled") && pill ? (
              <div role="status" aria-live="polite" className="flex flex-wrap items-center gap-2 text-sm">
                <StatusPill status={pill.status}>{pill.label}</StatusPill>
                <span className="font-medium text-text-primary">{statusText}</span>
                {job.error ? <span className="text-status-failed-text">{job.error}</span> : null}
              </div>
            ) : null}

            {actionAlert}
          </Panel>
        </Section>
      ) : (
        <Section title="Evaluation run">
          <Panel
            role="status"
            aria-live="polite"
            aria-busy={isRunning || !job}
            className="space-y-3 p-5"
          >
            {job && pill ? (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <StatusPill status={pill.status}>{pill.label}</StatusPill>
                    <span className="text-sm font-medium text-text-primary">
                      {statusText}
                    </span>
                  </div>
                  <span className="font-mono text-xs tabular-nums text-text-muted">
                    {formatCount(job.runs_completed)} /{" "}
                    {formatCount(job.runs_total_estimate)} runs
                  </span>
                </div>

                {actionAlert}

                {job.error ? (
                  <p role="alert" className="text-xs text-status-failed-text">
                    {job.error}
                  </p>
                ) : null}

                <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                  {needsConfirmation && job && (
                    <>
                      {workspace.write_enabled && (
                        <Button
                          variant="primary"
                          size="sm"
                          loading={confirmJob.isPending}
                          onClick={handleConfirm}
                        >
                          Confirm &amp; run
                        </Button>
                      )}
                      <dl
                        data-testid="confirm-estimate"
                        className="flex flex-wrap gap-x-4 gap-y-1 rounded-md border border-border-hairline bg-surface-raised px-3 py-2 text-xs"
                      >
                        <div className="flex items-baseline gap-1.5">
                          <dt className="text-text-muted">Runs</dt>
                          <dd className="font-medium tabular-nums text-text-primary">{runCounts}</dd>
                        </div>
                        <div className="flex items-baseline gap-1.5">
                          <dt className="text-text-muted">Measured cost</dt>
                          <dd className="font-medium tabular-nums text-text-primary">
                            {estimateMoney(smokeEstimate?.cost_usd)}
                          </dd>
                        </div>
                        <div className="flex items-baseline gap-1.5">
                          <dt className="text-text-muted">Projected worst case</dt>
                          <dd className="font-medium tabular-nums text-text-primary">
                            {estimateMoney(smokeEstimate?.projected_worst_case_cost_usd)}
                          </dd>
                        </div>
                        <div className="flex items-baseline gap-1.5">
                          <dt className="text-text-muted">Budget</dt>
                          <dd className="font-medium tabular-nums text-text-primary">
                            {estimateMoney(preSmokeEstimate?.budget_usd)}
                          </dd>
                        </div>
                      </dl>
                    </>
                  )}
                  <Link
                    to="/setup"
                    className="inline-flex items-center gap-1.5 rounded-xs text-xs font-medium text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                  >
                    Open in Setup &amp; Run
                    <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </Link>
                </div>
              </>
            ) : (
              <p className="text-sm text-text-secondary">{statusText}</p>
            )}
          </Panel>
        </Section>
      )}
    </section>
  );
}

export function RecommendationView() {
  useTitle("Overview");
  const scheme = useColorScheme();
  const tokens = DESIGN_TOKENS[scheme];
  const { data: workspace } = useWorkspaceStatus();
  const { data: results, error, refetch } = useResults();
  const { data: leaderboard } = useStoredLeaderboard();

  const incumbentConfigId = results?.incumbent?.config_id ?? null;

  const [searchParams, setSearchParams] = useSearchParams();
  const setupFilter = readSetupFilter(
    searchParams.get("setup"),
    Boolean(incumbentConfigId)
  );
  const setupQuery = searchParams.get("q") ?? "";

  const setSetupFilter = (value: SetupFilter) => {
    const next = new URLSearchParams(searchParams);
    if (value === "all") {
      next.delete("setup");
    } else {
      next.set("setup", value);
    }
    setSearchParams(next);
  };

  const setSetupQuery = (value: string) => {
    const next = new URLSearchParams(searchParams);
    if (value) {
      next.set("q", value);
    } else {
      next.delete("q");
    }
    setSearchParams(next, { replace: true });
  };

  const factors = useMemo(
    () => (results?.factors ? Object.keys(results.factors) : []),
    [results?.factors]
  );

  const leaderboardItems = useMemo(() => leaderboard?.items ?? [], [leaderboard?.items]);

  // Focus configuration for KPIs and operating cost:
  // Held-out headline config when confirmed, else API leading, else rank 1, else incumbent.
  const leadConfigId =
    results?.headline?.config_id ??
    results?.leading?.config_id ??
    (results?.outcome === "RECOMMEND" ? results?.recommendation?.config_id : null) ??
    leaderboardItems[0]?.config_id ??
    results?.incumbent?.config_id ??
    null;

  const { data: leadRunsData } = useAllRuns(leadConfigId);
  const { data: currentRunsData } = useAllRuns(
    incumbentConfigId && incumbentConfigId !== leadConfigId ? incumbentConfigId : null
  );

  const leadRuns = leadRunsData?.items ?? [];
  const currentRuns = currentRunsData?.items ?? [];
  const hasPerRunCost =
    leadRuns.some((r) => typeof r.cost_usd === "number") ||
    currentRuns.some((r) => typeof r.cost_usd === "number");

  if (workspace?.has_results === false) {
    return <EmptyWorkspaceOnboarding workspace={workspace} />;
  }

  if (!results) {
    return (
      <section className="space-y-6">
        <h1 className="text-xl font-semibold text-text-primary">Overview</h1>
        <QueryBoundary pending={!error} error={error} onRetry={() => refetch()}>
          <></>
        </QueryBoundary>
      </section>
    );
  }

  const recCase = recommendationCase(results, factors);
  const demandData = readDemand(results.demand);
  const metricInfo = new Map(
    (results.metrics ?? []).map((info) => [info.name, info] as const)
  );
  const rawDemand =
    results.demand && typeof results.demand === "object"
      ? (results.demand as Record<string, unknown>)
      : null;
  const mustListed = Array.isArray(rawDemand?.must);
  const preferListed = Array.isArray(rawDemand?.prefer);

  const rawEvalName =
    (typeof rawDemand?.name === "string" && rawDemand.name.trim()
      ? rawDemand.name.trim()
      : null) ??
    (typeof rawDemand?.dataset === "string" && rawDemand.dataset.trim()
      ? rawDemand.dataset.trim()
      : null);

  const focusLeaderboardItem =
    leaderboardItems.find((item) => item.config_id === leadConfigId) ??
    leaderboardItems[0] ??
    (results.incumbent?.config_id === leadConfigId ? results.incumbent : null) ??
    null;

  const focusOptions =
    focusLeaderboardItem?.options ??
    results.leading?.options ??
    results.recommendation?.options ??
    results.incumbent?.options ??
    null;

  // Values for the 5 KPI tiles (held-out headline leads when present, else race leaderboard)
  const kpiCorrectness =
    results.headline?.metrics?.correctness ??
    focusLeaderboardItem?.metrics?.correctness?.value ??
    null;

  const violMust = focusLeaderboardItem?.musts?.find((m) => m.must === "violation_rate");
  const violLimit =
    demandData.must.find(
      (m): m is MetricMustData => m.kind === "metric" && m.metric === "violation_rate"
    )?.max ??
    violMust?.bad_limit ??
    null;

  const safetyDecidingBound = results.safety
    ? results.safety.deciding_scope === "population"
      ? results.safety.population
      : results.safety.scenario_set
    : null;
  const violBoundUpper = violMust?.hi ?? safetyDecidingBound?.upper ?? null;
  // Only the API's observed rate; never violations / runs.
  const violObserved =
    results.headline?.metrics?.violation_rate ??
    focusLeaderboardItem?.metrics?.violation_rate?.value ??
    null;

  const kpiMonthlyCost =
    results.headline?.metrics?.monthly_cost_usd ??
    focusLeaderboardItem?.metrics?.monthly_cost_usd?.value ??
    null;
  const kpiNetValue =
    results.headline?.metrics?.net_value_per_month ??
    focusLeaderboardItem?.metrics?.net_value_per_month?.value ??
    null;

  const recentLeadCosts = leadRuns
    .map((r) => r.cost_usd)
    .filter((v): v is number => typeof v === "number" && Number.isFinite(v))
    .slice(-22);

  const netValuesByRank = leaderboardItems
    .map((item) => item.metrics?.net_value_per_month?.value)
    .filter((v): v is number => typeof v === "number" && Number.isFinite(v));

  // Only the API's racing rounds; never run counts under the rounds label.
  const roundBarValues = results.racing_rounds
    ? results.racing_rounds.map((r) => r.scenarios_so_far)
    : [];

  // Setup rankings filtering (preserves API rank order, never sorts)
  const leadTieGroup = leaderboardItems[0]?.tie_group ?? null;
  const normalizedQuery = setupQuery.trim().toLowerCase();
  const visibleSetups = leaderboardItems.filter((item) => {
    if (setupFilter === "current" && item.config_id !== incumbentConfigId) {
      return false;
    }
    if (
      setupFilter === "tied" &&
      leadTieGroup != null &&
      item.tie_group !== leadTieGroup
    ) {
      return false;
    }
    if (!normalizedQuery) return true;
    const label = stackText(item.options, factors).toLowerCase();
    const status = itemMustStatus(item);
    return (
      label.includes(normalizedQuery) ||
      item.config_id.toLowerCase().includes(normalizedQuery) ||
      status.includes(normalizedQuery)
    );
  });

  // Monthly economics values (for the leading/focused setup). Only numbers the
  // API supplies are shown; the dashboard never multiplies volume x rate x money.
  const econVolume = demandData.volume_per_month;
  const econRunningCost = focusLeaderboardItem?.metrics?.monthly_cost_usd?.value ?? kpiMonthlyCost;
  const econNetValue = focusLeaderboardItem?.metrics?.net_value_per_month?.value ?? kpiNetValue;

  const monthlyCostCap =
    demandData.must.find(
      (m): m is MetricMustData => m.kind === "metric" && m.metric === "monthly_cost_usd"
    )?.max ?? null;

  // The banner already names the leading stack; do not print it again above the
  // KPI tiles. Only drop the KPI context when it is the exact same stack.
  const stackLabel = (options: Record<string, string> | null | undefined) =>
    options
      ? factors
          .filter((f) => options[f] != null)
          .map((f) => `${f}: ${options[f]}`)
          .join(" · ")
      : null;
  const focusStackText = stackLabel(focusOptions);
  const bannerLeadingText = stackLabel(
    stackRows(results).find((row) => row.label === "Leading so far, not proven")?.options
  );
  const kpiContext =
    focusStackText && focusStackText !== bannerLeadingText ? focusStackText : null;

  const handleExportResults = () => {
    exportJson(results, "results.json");
  };

  return (
    <section data-ready className="space-y-6 pb-[0.5px]">
      {/* Prototype Page Header */}
      <header className="flex flex-wrap items-start justify-between gap-3 pb-1">
        <div className="min-w-0">
          <div className="mb-1.5 flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.12em] text-accent">
            <span className="inline-block h-0.5 w-[17px] bg-accent" aria-hidden="true" />
            <span>Evaluation workspace</span>
          </div>
          <h1 className="text-[34px] font-semibold leading-[38px] tracking-[-1.75px] text-text-primary xl:text-[38px] xl:leading-[44px]">
            Overview
          </h1>
          <p className="mt-1 text-sm text-text-muted">
            {rawEvalName ? `${rawEvalName} evaluation · ` : ""}
            {results.counts ? (
              <>
                {formatCount(results.counts.configurations)} configurations ·{" "}
                {formatCount(results.counts.race_scenarios)} race scenarios
              </>
            ) : (
              "Evaluation summary"
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <CopyButton
            text={buildSummaryText(results, recCase.sentence, factors)}
            label="Copy as text"
          />
          <Button variant="default" size="sm" onClick={handleExportResults}>
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            Export results
          </Button>
        </div>
      </header>

      {/* Plain-language AnswerCard above the fold */}
      <AnswerCard
        results={results}
        focusItem={focusLeaderboardItem}
        factors={factors}
      />

      {/* 5-Tile KPI Strip with ECharts Microvisuals */}
      <KpiStrip
        eyebrow={results.headline ? "Held-out headline" : "Leading so far"}
        context={
          kpiContext ? (
            <span className="inline-flex flex-wrap items-center gap-1.5 text-xs font-semibold text-text-primary">
              {kpiContext}
            </span>
          ) : focusOptions ? undefined : (
            <UnknownValue reason="No configuration options available" />
          )
        }
        estimate={results.headline ? results.headline.label : <SearchEstimate />}
      >
        <KpiTile
          label="Correctness"
          value={kpiCorrectness != null ? formatRate(kpiCorrectness) : <UnknownValue />}
          visual={
            <SegmentedProgressMini
              fraction={kpiCorrectness}
              label={`Observed correctness ${formatRate(kpiCorrectness)}`}
            />
          }
          caption={
            results.headline ? "Observed on held-out tasks" : "Observed on race tasks"
          }
        />
        <KpiTile
          label="Rule-break bound"
          value={violBoundUpper != null ? formatRate(violBoundUpper) : <UnknownValue />}
          visual={
            <BoundThresholdMini
              upper={violBoundUpper}
              limit={violLimit}
              label={`Deciding upper bound ${formatRate(violBoundUpper)} against limit ${formatRate(violLimit)}`}
            />
          }
          caption={`Observed ${formatRate(violObserved)} · Limit ${formatRate(violLimit)}`}
        />
        <KpiTile
          label="Running cost / mo"
          value={kpiMonthlyCost != null ? formatMoney(kpiMonthlyCost) : <UnknownValue />}
          visual={
            <MiniBars
              values={recentLeadCosts}
              color={tokens.blue}
              label="Last 22 recorded non-null run costs"
            />
          }
          caption={
            demandData.volume_per_month != null
              ? `${formatCount(demandData.volume_per_month)} tasks per month`
              : "Monthly volume unknown"
          }
        />
        <KpiTile
          label="Net value / mo"
          value={kpiNetValue != null ? formatMoney(kpiNetValue) : <UnknownValue />}
          visual={
            <MiniBars
              values={netValuesByRank}
              color={tokens.goodLine}
              label="Net value by reported rank"
            />
          }
          caption="Across ranked setups"
        />
        <KpiTile
          label="Race runs"
          value={results.counts ? formatCount(results.counts.runs_race) : <UnknownValue />}
          visual={
            <MiniBars
              values={roundBarValues}
              color={tokens.blue}
              label="Cumulative scenarios by racing round"
            />
          }
          caption={`${
            results.racing_rounds ? `${results.racing_rounds.length} rounds · ` : ""
          }${results.counts ? formatCount(results.counts.runs_confirm) : "unknown"} confirmation runs`}
        />
      </KpiStrip>

      {/* Setup Rankings Summary Table (from /api/leaderboard in API order) */}
      {leaderboardItems.length > 0 && (
        <section
          id="rankings"
          className="overflow-hidden rounded-[10px] border border-border-hairline bg-surface shadow-xs"
        >
          <div className="px-5 pt-4 pb-3">
            <SectionHeader
              eyebrow="Configuration evidence"
              title="Setup rankings"
              count={leaderboardItems.length}
              className="mb-0"
              actions={
                <div className="flex flex-wrap items-center gap-2">
                  <Link
                    to="/sweet-spot"
                    className="inline-flex h-[31px] items-center gap-1.5 rounded-md border border-border-hairline bg-surface px-2.5 text-xs font-medium text-text-primary shadow-xs hover:bg-surface-raised focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                  >
                    Explore sweet spot
                    <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </Link>
                  <Link
                    to="/leaderboard"
                    className="inline-flex h-[31px] items-center gap-1.5 rounded-md border border-border-hairline bg-surface px-2.5 text-xs font-medium text-text-secondary hover:bg-surface-raised hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                  >
                    Full leaderboard
                  </Link>
                </div>
              }
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border-hairline px-5 pb-2">
            <div className="flex items-center gap-4" role="group" aria-label="Setup filter">
              {[
                { id: "all" as const, label: "All setups" },
                { id: "tied" as const, label: "Leading tie group" },
                ...(incumbentConfigId
                  ? [{ id: "current" as const, label: "Current setup" }]
                  : []),
              ].map((tab) => {
                const active = setupFilter === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    aria-pressed={active}
                    onClick={() => setSetupFilter(tab.id)}
                    className={cn(
                      "border-b-2 pb-1.5 text-xs transition-colors cursor-pointer",
                      active
                        ? "border-accent font-semibold text-accent"
                        : "border-transparent text-text-muted hover:text-text-primary"
                    )}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </div>

            <label className="inline-flex h-7 items-center gap-1.5 rounded-md border border-border-hairline bg-surface-raised px-2 text-xs text-text-muted focus-within:ring-2 focus-within:ring-focus-ring">
              <Search className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <input
                type="search"
                value={setupQuery}
                onChange={(e) => setSetupQuery(e.target.value)}
                placeholder="Find setup"
                aria-label="Find setup"
                className="w-28 bg-transparent text-xs text-text-primary placeholder:text-text-muted focus:outline-none"
              />
            </label>
          </div>

          <ScrollRegion label="Setup rankings table">
            <table className="w-full min-w-[680px] border-collapse text-left text-xs">
              <caption className="sr-only">
                Setups in reported rank order, search estimate (optimistic)
              </caption>
              <thead>
                <tr className="bg-surface-raised text-[9px] font-semibold uppercase tracking-[0.075em] text-text-muted">
                  <th scope="col" className="py-2 pl-5 pr-2">Rank</th>
                  <th scope="col" className="py-2 px-3">Configuration</th>
                  <th scope="col" className="py-2 px-3">Correctness</th>
                  <th scope="col" className="py-2 px-3">p95 latency</th>
                  <th scope="col" className="py-2 px-3">Net / month</th>
                  <th scope="col" className="py-2 px-3">Musts</th>
                  <th scope="col" className="py-2 pl-2 pr-4 text-right">
                    <span className="sr-only">Inspect setup</span>
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-hairline">
                {visibleSetups.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="px-5 py-5 text-center text-text-muted">
                      No setups match this filter.
                    </td>
                  </tr>
                ) : (
                  visibleSetups.map((item) => {
                    const corr = item.metrics?.correctness?.value ?? null;
                    const lat = item.metrics?.latency_p95_s?.value ?? null;
                    const net = item.metrics?.net_value_per_month?.value ?? null;
                    const status = itemMustStatus(item);
                    const primaryFactor = factors[0];
                    const secondaryFactors = factors.slice(1);
                    const primaryVal = primaryFactor
                      ? item.options[primaryFactor] ?? item.config_id
                      : item.config_id;
                    const secondaryText = secondaryFactors
                      .filter((f) => item.options[f] != null)
                      .map((f) => `${f}: ${item.options[f]}`)
                      .join(" / ");

                    return (
                      <tr key={item.config_id} className="h-[44px] hover:bg-surface-raised">
                        <td className="py-1.5 pl-5 pr-2 font-mono text-[11px] text-text-muted">
                          {String(item.rank).padStart(2, "0")}
                        </td>
                        <td className="py-1.5 px-3">
                          <Link
                            to={`/config/${encodeURIComponent(item.config_id)}`}
                            className="inline-flex flex-col text-left hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring rounded-xs"
                          >
                            <span className="font-semibold text-text-primary">{primaryVal}</span>
                            {secondaryText && (
                              <span className="text-[10px] text-text-muted">{secondaryText}</span>
                            )}
                          </Link>
                        </td>
                        <td className="py-1.5 px-3 whitespace-nowrap">
                          {corr != null ? (
                            <ScoreBar
                              value={corr}
                              segments={10}
                              showValue
                              formatValue={(v) => formatRate(v)}
                            />
                          ) : (
                            <UnknownValue />
                          )}
                        </td>
                        <td className="py-1.5 px-3 font-mono tabular-nums text-text-secondary whitespace-nowrap">
                          {lat != null ? formatSeconds(lat) : <UnknownValue />}
                        </td>
                        <td
                          className={cn(
                            "py-1.5 px-3 font-mono font-semibold tabular-nums whitespace-nowrap",
                            net == null
                              ? "text-text-muted"
                              : net < 0
                                ? "text-status-failed-text"
                                : "text-status-met-text"
                          )}
                        >
                          {net != null ? formatMoney(net) : <UnknownValue />}
                        </td>
                        <td className="py-1.5 px-3">
                          <StatusPill status={status} />
                        </td>
                        <td className="py-1.5 pl-2 pr-4 text-right">
                          <Link
                            to={`/config/${encodeURIComponent(item.config_id)}`}
                            aria-label={`Inspect rank ${item.rank}`}
                            className="inline-flex h-7 w-7 items-center justify-center rounded-md text-text-muted hover:bg-surface hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                          >
                            <MoreHorizontal className="h-4 w-4" aria-hidden="true" />
                          </Link>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </ScrollRegion>

          <div className="flex flex-wrap items-center gap-2 border-t border-border-hairline px-5 py-2.5 text-xs text-text-muted">
            <span>
              {visibleSetups.length} of {leaderboard?.total ?? leaderboardItems.length} ranked
              setups · Search order from the evaluation ·
            </span>
            <SearchEstimate />
          </div>
        </section>
      )}

      {/* Collapsed-by-default diagnostic & statistical details */}
      <div className="space-y-3">
        {hasPerRunCost && (
          <DisclosurePanel title="Operating cost chart">
            <OperatingCostPanel
              leadRuns={leadRuns}
              currentRuns={currentRuns}
              leadMonthly={focusLeaderboardItem?.metrics?.monthly_cost_usd?.value ?? null}
              currentMonthly={results.incumbent?.metrics?.monthly_cost_usd?.value ?? null}
              volumePerMonth={demandData.volume_per_month}
              hasCurrent={Boolean(incumbentConfigId && incumbentConfigId !== leadConfigId)}
            />
          </DisclosurePanel>
        )}

        <DisclosurePanel title="Safety bound detail">
          <section
            data-card="safety"
            className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs"
          >
            <SectionHeader
              eyebrow="Release assurance"
              title="Safety (violation) bound"
              className="mb-2"
              actions={
                <Link
                  to="/release"
                  aria-label="Inspect evidence for safety bound"
                  className="inline-flex items-center gap-1 rounded-md border border-border-hairline bg-surface px-2.5 py-1 text-xs font-medium text-text-secondary hover:bg-surface-raised hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                >
                  Inspect evidence
                  <ArrowRight className="h-3 w-3" aria-hidden="true" />
                </Link>
              }
            />
            {results.safety ? (
              <SafetyBound safety={results.safety} limit={violLimit} layout="inline" />
            ) : (
              <UnknownValue reason={RECOMMENDATION_WORDING.NO_RUNS_SAFETY} />
            )}
          </section>
        </DisclosurePanel>

        {focusLeaderboardItem && (
          <DisclosurePanel title="Monthly economics">
            <section
              id="economics"
              className="overflow-hidden rounded-[10px] border border-border-hairline bg-surface shadow-xs"
            >
              <div className="px-5 pt-4 pb-2">
                <SectionHeader
                  eyebrow="Leading setup"
                  title="Monthly economics"
                  className="mb-0"
                  actions={
                    <Link
                      to="/sweet-spot"
                      className="inline-flex h-[31px] items-center gap-1.5 rounded-md border border-border-hairline bg-surface px-2.5 text-xs font-medium text-text-primary shadow-xs hover:bg-surface-raised focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                    >
                      Sweet spot model
                      <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                    </Link>
                  }
                />
              </div>

              <div className="grid grid-cols-2 gap-y-4 px-5 py-4 sm:grid-cols-3 lg:grid-cols-5">
                {[
                  {
                    label: "Correct-task value",
                    value: null,
                    reason: "not in the API; the dashboard does not compute monthly amounts",
                  },
                  { label: "Running cost", value: econRunningCost, reason: null },
                  {
                    label: "Failure cost",
                    value: null,
                    reason: "not in the API; the dashboard does not compute monthly amounts",
                  },
                  {
                    label: "Rule-break cost",
                    value: null,
                    reason: "not in the API; the dashboard does not compute monthly amounts",
                  },
                  { label: "Net value", value: econNetValue, highlight: true, reason: null },
                ].map((item, idx) => (
                  <div
                    key={item.label}
                    className={cn(
                      "min-w-0 px-3 first:pl-0 last:pr-0",
                      idx > 0 && "lg:border-l lg:border-border-hairline"
                    )}
                  >
                    <span className="block text-[10px] font-semibold uppercase tracking-[0.075em] text-text-muted">
                      {item.label}
                    </span>
                    <strong
                      className={cn(
                        "mt-0.5 block truncate font-mono text-xl font-semibold tracking-tight tabular-nums",
                        item.highlight
                          ? item.value != null && item.value < 0
                            ? "text-status-failed-text"
                            : "text-status-met-text"
                          : "text-text-primary"
                      )}
                    >
                      {item.value != null ? (
                        formatMoney(item.value)
                      ) : (
                        <UnknownValue reason={item.reason} />
                      )}
                    </strong>
                  </div>
                ))}
              </div>

              <div className="flex flex-wrap items-center gap-2 border-t border-border-hairline px-5 py-2.5 text-xs text-text-muted">
                <span>
                  {econVolume != null
                    ? `${formatCount(econVolume)} tasks per month`
                    : "Volume unknown"}
                  {monthlyCostCap != null
                    ? ` · ${formatMoney(monthlyCostCap)} running-cost cap`
                    : ""}
                  {" · "}
                </span>
                <SearchEstimate />
              </div>
            </section>
          </DisclosurePanel>
        )}

        {/* Held-out headline (always before Selection note in DOM order) */}
        <DisclosurePanel title="Held-out headline">
          <Section title="Held-out headline">
            {results.headline ? (
              <Panel className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
                <HeadlineMetrics
                  headline={results.headline}
                  metricInfo={results.metrics ?? []}
                />
              </Panel>
            ) : (
              <Panel className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
                <p className="text-sm text-text-secondary">
                  {results.headline_note ?? <UnknownValue reason="Headline unavailable" />}
                </p>
              </Panel>
            )}
          </Section>
        </DisclosurePanel>

        {results.headline && Object.keys(results.headline.rate_needs).length > 0 && (
          <DisclosurePanel title="Rate needs">
            <Section
              title="Rate needs"
              description="Every bound is shown for both scopes; the deciding scope is marked."
            >
              <Panel className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
                <RateNeeds rateNeeds={results.headline.rate_needs} layout="inline" />
              </Panel>
            </Section>
          </DisclosurePanel>
        )}

        {results.selection_note && (
          <DisclosurePanel title="Selection note">
            <Section title="Selection note (indicative)" actions={<SearchEstimate />}>
              <Panel className="rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs">
                <dl className="grid grid-cols-2 gap-4 text-sm sm:grid-cols-4">
                  {[
                    ["Label", results.selection_note.label],
                    ["Optimism", formatNumber(results.selection_note.optimism)],
                    [
                      "Evaluated configurations (K)",
                      formatCount(results.selection_note.K),
                    ],
                    ["z_K", formatNumber(results.selection_note.z_K)],
                  ].map(([label, value]) => (
                    <div key={label}>
                      <dt className="text-[10px] font-semibold uppercase tracking-[0.075em] text-text-muted">
                        {label}
                      </dt>
                      <dd className="mt-0.5 font-mono font-semibold tabular-nums text-text-primary">
                        {value}
                      </dd>
                    </div>
                  ))}
                </dl>
              </Panel>
            </Section>
          </DisclosurePanel>
        )}

        <DisclosurePanel title="Your demand">
          <Section title="Your demand">
            <Panel className="space-y-4 rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs text-sm">
              <div>
                <span className="font-medium text-text-muted">Volume per month: </span>
                <span className="font-mono font-medium tabular-nums text-text-primary">
                  {demandData.volume_per_month !== null ? (
                    formatCount(demandData.volume_per_month)
                  ) : (
                    <UnknownValue reason="the demand gives no volume per month" />
                  )}
                </span>
              </div>

              <div>
                <span className="mb-1 block font-medium text-text-muted">Money model:</span>
                {demandData.money ? (
                  <ul className="list-inside list-disc space-y-0.5 font-mono tabular-nums text-text-primary">
                    <li>
                      Value per success:{" "}
                      {demandData.money.value_per_success_usd !== null ? (
                        formatMoney(demandData.money.value_per_success_usd)
                      ) : (
                        <UnknownValue reason="the demand gives no value per success" />
                      )}
                    </li>
                    <li>
                      Cost per failure:{" "}
                      {demandData.money.cost_per_failure_usd !== null ? (
                        formatMoney(demandData.money.cost_per_failure_usd)
                      ) : (
                        <UnknownValue reason="the demand gives no cost per failure" />
                      )}
                    </li>
                    <li>
                      Cost per violation:{" "}
                      {demandData.money.cost_per_violation_usd !== null ? (
                        formatMoney(demandData.money.cost_per_violation_usd)
                      ) : (
                        <UnknownValue reason="the demand gives no cost per violation" />
                      )}
                    </li>
                  </ul>
                ) : (
                  <UnknownValue reason="the demand carries no money model" />
                )}
              </div>

              <div>
                <span className="mb-1 block font-medium text-text-muted">
                  Must constraints:
                </span>
                {demandData.must.length > 0 ? (
                  <ul className="list-inside list-disc space-y-1 text-text-primary">
                    {demandData.must.map((m, idx) => {
                      if (m.kind === "fact") {
                        return (
                          <li key={idx}>
                            <span>
                              Fact <strong className="font-mono">{m.fact}</strong>
                              {m.in ? ` in [${m.in.join(", ")}]` : ""}
                              {m.not_in ? ` not in [${m.not_in.join(", ")}]` : ""}
                              {!m.in && !m.not_in ? " unknown" : ""}
                            </span>
                          </li>
                        );
                      }
                      const info = metricInfo.get(m.metric);
                      const rateNeed = isRateNeed(m.metric, m.min, m.max);
                      return (
                        <li key={idx}>
                          <span>
                            Metric <strong className="font-mono">{m.metric}</strong>
                            {m.min !== null
                              ? ` min: ${rateNeed ? formatRate(m.min) : formatMetric(m.min, info)}`
                              : ""}
                            {m.max !== null
                              ? rateNeed
                                ? m.metric === "latency_p95_s"
                                  ? ` at most ${formatMetric(m.max, info)} (95th percentile)`
                                  : ` ${rateLimitLabel(m.metric)} ${formatRate(m.max)}`
                                : ` max: ${formatMetric(m.max, info)}`
                              : ""}
                            {m.confidence !== null
                              ? ` confidence: ${formatRate(m.confidence)}`
                              : ""}
                            {rateNeed ? ` scope: ${scopeLabel(m.scope) ?? "unknown"}` : ""}
                          </span>
                        </li>
                      );
                    })}
                  </ul>
                ) : mustListed ? (
                  <span className="text-text-secondary">No musts.</span>
                ) : (
                  <UnknownValue reason="the demand carries no must list" />
                )}
              </div>

              <div>
                <span className="mb-1 block font-medium text-text-muted">
                  Preferences (in priority order):
                </span>
                {demandData.prefer.length > 0 ? (
                  <ol className="list-inside list-decimal space-y-0.5 text-text-primary">
                    {demandData.prefer.map((p, idx) => (
                      <li key={idx}>
                        <strong className="font-mono">{p.metric}</strong>
                        {p.tie !== null && p.tie !== undefined && (
                          <span className="text-text-secondary">
                            {" "}
                            (tie tolerance: {formatMetric(p.tie, metricInfo.get(p.metric))})
                          </span>
                        )}
                      </li>
                    ))}
                  </ol>
                ) : preferListed ? (
                  <span className="text-text-secondary">No preferences.</span>
                ) : (
                  <UnknownValue reason="the demand carries no preference list" />
                )}
              </div>
            </Panel>
          </Section>
        </DisclosurePanel>
      </div>

      <Section title="Where to look next">
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          {NEXT_LINKS.map((link) => (
            <div
              key={link.to}
              className="rounded-[10px] border border-border-hairline bg-surface p-4 shadow-xs"
            >
              <Link
                to={link.to}
                className="inline-flex items-center gap-1.5 text-sm font-semibold text-accent underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring rounded-xs"
              >
                {link.label}
              </Link>
              <p className="mt-1 text-xs text-text-muted">{link.detail}</p>
            </div>
          ))}
        </div>
      </Section>
    </section>
  );
}
