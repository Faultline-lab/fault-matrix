import React, { useEffect, useState, useRef } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router";
import {
  Activity,
  AlertOctagon,
  BarChart3,
  ChevronDown,
  Cpu,
  GitCompare,
  GitCompareArrows,
  History,
  Layers,
  LayoutDashboard,
  type LucideIcon,
  Menu,
  Moon,
  PanelLeftOpen,
  Rocket,
  ScrollText,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  Sun,
  Table2,
  Target,
  Trophy,
} from "lucide-react";
import { Dialog as RadixDialog } from "radix-ui";
import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "../api/client";
import { useStatus, useResults } from "../api/queries";
import { useWorkspace } from "../api/workspaceQueries";
import { formatUtc } from "../lib/time";
import { cn } from "../lib/cn";
import { UnknownValue } from "../components/honesty/UnknownValue";
import {
  ProvisionalBanner,
  WarningBanner,
} from "../components/honesty/ProvisionalBanner";
import { Tooltip } from "../components/ui/tooltip";
import { StatusWatcher } from "./StatusWatcher";
import { useColorScheme, setColorScheme } from "../lib/colorScheme";
import { CommandSearchDialog } from "./CommandSearchDialog";

// Short enough for a 390 px header; the full string stays in the title and the
// screen-reader text (V2-3).
const utcShortFormatter = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
  timeZone: "UTC",
});

function formatUtcShort(iso: string | null | undefined): string {
  if (!iso || typeof iso !== "string") {
    return "unknown";
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return "unknown";
  }
  return `${utcShortFormatter.format(date)} UTC`;
}

function stringValue(value: unknown): string | undefined {
  return typeof value === "string" && value.trim() ? value.trim() : undefined;
}

/**
 * The evaluation name to show: the demand's own name, else the run directory
 * from the results path (the parent of `.fault-matrix`), else the real file name.
 */
export function evaluationLabel(
  demand: Record<string, unknown> | undefined,
  results: Record<string, unknown> | undefined,
  resultsPath: unknown
): string | undefined {
  const named =
    stringValue(demand?.name) ??
    stringValue(demand?.dataset) ??
    stringValue(results?.name);
  if (named) {
    return named;
  }

  const path = stringValue(resultsPath);
  if (path) {
    const parts = path.replace(/\\/g, "/").split("/").filter(Boolean);
    const file = parts.at(-1);
    const parent = parts.at(-2);
    const runDir = parent === ".fault-matrix" ? parts.at(-3) : parent;
    if (runDir && runDir !== "." && runDir !== ".fault-matrix") {
      return runDir;
    }
    return file;
  }

  return results ? "results.json" : undefined;
}

interface NavItem {
  to?: string;
  label: string;
  icon: LucideIcon;
  end?: boolean;
  disabledReason?: string;
  badge?: React.ReactNode;
}

interface NavGroup {
  label: string;
  items: NavItem[];
}

export function useNavGroups(): NavGroup[] {
  const { data: results } = useResults();
  const configId =
    results?.recommendation?.config_id || results?.incumbent?.config_id || null;

  const failureAnalysis: NavItem = configId
    ? { to: `/config/${encodeURIComponent(configId)}`, label: "Failure Analysis", icon: AlertOctagon }
    : {
        label: "Failure Analysis",
        icon: AlertOctagon,
        disabledReason:
          "Open a configuration from the Leaderboard to inspect its failures",
      };

  const leaderboardCount = results?.counts?.configurations ?? null;

  return [
    {
      label: "Workspace",
      items: [
        { to: "/setup", label: "Setup & Run", icon: Rocket },
        { to: "/runs", label: "Runs", icon: History },
        { to: "/compare", label: "Compare Runs", icon: GitCompareArrows },
      ],
    },
    {
      label: "Decision & Assurance",
      items: [
        { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
        { to: "/sweet-spot", label: "Sweet spot", icon: Target },
        { to: "/release", label: "Release Assurance", icon: ShieldCheck },
        { to: "/leaderboard", label: "Leaderboard", icon: Trophy },
      ],
    },
    {
      label: "Analysis & Exploration",
      items: [
        { to: "/evidence", label: "Outputs", icon: Table2 },
        { to: "/tradeoffs", label: "Trade-offs", icon: GitCompare },
        { to: "/effects", label: "Factor Effects", icon: BarChart3 },
        { to: "/what-if", label: "What-if Analysis", icon: SlidersHorizontal },
      ],
    },
    {
      label: "Reliability & Trace",
      items: [
        { to: "/reliability", label: "Stress & Reliability", icon: Activity },
        failureAnalysis,
        { to: "/search-log", label: "Experiments", icon: ScrollText },
      ],
    },
  ];
}

function BrandMark() {
  return (
    <span className="brand-mark" aria-hidden="true">
      <svg
        className="h-6 w-6"
        viewBox="0 0 32 32"
        fill="currentColor"
      >
        <path d="M3 23 14 4h6L9 23zm7 4L23 5h6L16 27zm9 0 7-12h6l-7 12z" />
      </svg>
    </span>
  );
}

function SearchWorkspaceButton({ onClick }: { onClick?: () => void }) {
  return (
    <button
      id="search-open"
      type="button"
      onClick={onClick}
      className="mb-3.5 flex h-[33px] w-full items-center gap-2 rounded-md border border-border-hairline bg-surface px-2.5 text-xs text-text-muted shadow-xs transition-colors hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
    >
      <Search className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span className="hidden truncate xl:inline">Search workspace</span>
      <span className="truncate xl:hidden">Search</span>
      <kbd className="ml-auto inline-flex shrink-0 items-center whitespace-nowrap rounded border border-border-hairline bg-surface-raised px-1 font-mono text-[10px] text-text-muted">
        ⌘ K
      </kbd>
    </button>
  );
}

function NavGroups({
  onNavigate,
  compact = false,
}: {
  onNavigate?: () => void;
  compact?: boolean;
}) {
  const groups = useNavGroups();
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>(() => {
    try {
      const stored = typeof window !== "undefined" ? window.localStorage?.getItem("fm-nav-collapsed") : null;
      return stored ? JSON.parse(stored) : {};
    } catch {
      return {};
    }
  });

  const toggleGroup = (label: string) => {
    setCollapsedGroups((prev) => {
      const next = { ...prev, [label]: !prev[label] };
      try {
        window.localStorage?.setItem("fm-nav-collapsed", JSON.stringify(next));
      } catch {}
      return next;
    });
  };

  return (
    <nav aria-label="Views" className="space-y-4">
      {groups.map((group) => {
        const isCollapsed = Boolean(collapsedGroups[group.label]);
        const groupId = `nav-group-${group.label.toLowerCase().replace(/[^a-z0-9]/g, "-")}`;
        return (
          <div key={group.label}>
            {compact ? (
              <p className="px-2 pb-1 text-2xs font-semibold uppercase tracking-wider text-text-muted">
                {group.label}
              </p>
            ) : (
              <button
                type="button"
                aria-expanded={!isCollapsed}
                aria-controls={groupId}
                onClick={() => toggleGroup(group.label)}
                className="flex w-full items-center justify-between whitespace-nowrap px-2 pb-1 text-left text-[9px] font-semibold uppercase tracking-wide text-text-muted hover:text-text-primary transition-colors cursor-pointer xl:text-[10px] xl:tracking-wider"
              >
                <span className="min-w-0">{group.label}</span>
                <ChevronDown
                  className={cn("h-3 w-3 transition-transform duration-150", isCollapsed && "-rotate-90")}
                  aria-hidden="true"
                />
              </button>
            )}
            <ul id={groupId} className={cn("space-y-0.5", !compact && isCollapsed && "hidden")}>
              {group.items.map((item) => (
              <li key={item.label}>
                {item.to ? (
                  <NavLink
                    to={item.to}
                    end={item.end}
                    onClick={onNavigate}
                    aria-label={compact ? item.label : undefined}
                    className={({ isActive }) =>
                      cn(
                        "flex h-8 items-center gap-2.5 rounded-md px-2.5 text-sm transition-colors duration-150",
                        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring",
                        compact && "justify-center px-0",
                        isActive
                          ? "bg-nav-active font-semibold text-nav-active-text shadow-xs"
                          : "text-text-secondary hover:bg-surface-raised hover:text-text-primary"
                      )
                    }
                  >
                    <item.icon aria-hidden="true" className="h-4 w-4 shrink-0" />
                    {!compact && <span className="truncate">{item.label}</span>}
                    {!compact && item.badge != null && (
                      <span className="ml-auto rounded border border-border-hairline bg-surface px-1 text-[10px] text-text-muted">
                        {item.badge}
                      </span>
                    )}
                  </NavLink>
                ) : (
                  <span
                    role="link"
                    tabIndex={0}
                    aria-disabled="true"
                    aria-label={compact ? item.label : undefined}
                    className={cn(
                      "flex h-8 cursor-not-allowed items-center gap-2.5 rounded-md px-2.5 text-sm text-text-muted",
                      compact && "justify-center px-0"
                    )}
                    title={item.disabledReason}
                  >
                    <item.icon aria-hidden="true" className="h-4 w-4 shrink-0" />
                    {!compact && <span className="truncate">{item.label}</span>}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      );
    })}
  </nav>
);
}

export interface SidebarFooterProps {
  evaluationName?: string;
  engineVersion?: string;
  rankedCount?: number | null;
  totalCount?: number | null;
}

export function SidebarFooter({
  evaluationName,
  engineVersion,
  rankedCount,
  totalCount,
}: SidebarFooterProps) {
  const hasCoverage =
    typeof rankedCount === "number" &&
    typeof totalCount === "number" &&
    totalCount > 0;

  const hasEvalCard = Boolean(evaluationName || hasCoverage);

  return (
    <div className="mt-auto pt-4 space-y-3">
      {hasEvalCard && (
        <div className="rounded-[10px] border border-border-hairline bg-surface p-2.5 shadow-xs space-y-1">
          <div className="flex items-center gap-1.5 text-[9px] font-bold uppercase tracking-wider text-text-muted">
            <span className="h-1.5 w-1.5 rounded-full bg-status-met-text inline-block" />
            <span>Loaded evaluation</span>
          </div>
          {evaluationName && (
            <div className="text-sm font-semibold text-text-primary truncate">
              {evaluationName}
            </div>
          )}
          {hasCoverage && (
            <>
              <div className="text-2xs text-text-muted">
                {rankedCount} of {totalCount} configurations ranked
              </div>
              <div
                id="coverage"
                role="img"
                aria-label={`Coverage: ${rankedCount} of ${totalCount} configurations ranked`}
                className="h-1.5 w-full flex items-center gap-0.5 mt-1.5"
              >
                {Array.from({ length: totalCount <= 16 ? totalCount : 8 }, (_, i) => {
                  const isMet =
                    totalCount <= 16
                      ? i < (rankedCount ?? 0)
                      : i < Math.round(((rankedCount ?? 0) / totalCount) * 8);
                  return (
                    <div
                      key={i}
                      className={cn(
                        "h-full flex-1 rounded-[1px]",
                        isMet ? "bg-status-met-border" : "bg-border-hairline"
                      )}
                    />
                  );
                })}
              </div>
            </>
          )}
        </div>
      )}

      {engineVersion && (
        <div className="flex items-center gap-2 px-1 text-xs text-text-muted">
          <span className="flex h-7 w-7 items-center justify-center rounded-[7px] border border-border-hairline bg-surface text-text-muted">
            <Cpu className="h-3.5 w-3.5" aria-hidden="true" />
          </span>
          <div className="text-2xs leading-tight">
            <span className="font-medium text-text-secondary">Fault-Matrix Engine</span>
            <small id="engine-version" className="block text-text-muted">
              v{engineVersion}
            </small>
          </div>
        </div>
      )}
    </div>
  );
}

function IconRail({ onExpand }: { onExpand: (event: React.MouseEvent<HTMLButtonElement>) => void }) {
  const groups = useNavGroups();
  return (
    <nav
      aria-label="Views"
      className="hidden w-16 shrink-0 border-r border-border-hairline bg-surface-raised md:flex lg:hidden flex-col self-stretch"
    >
      <div className="sticky top-0 h-screen flex flex-col p-2 overflow-y-auto">
        <button
          type="button"
          onClick={onExpand}
          aria-label="Expand navigation"
          className="mb-3 flex h-9 w-9 items-center justify-center self-center rounded-md border border-border-hairline text-text-muted hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
        >
          <PanelLeftOpen aria-hidden="true" className="h-4 w-4" />
        </button>
        <div className="space-y-3">
          {groups.map((group) => (
            <ul key={group.label} className="space-y-1">
              {group.items.map((item) => (
                <li key={item.label} className="flex justify-center">
                  {item.to ? (
                    <Tooltip content={item.label} side="right">
                      <NavLink
                        to={item.to}
                        end={item.end}
                        aria-label={item.label}
                        className={({ isActive }) =>
                          cn(
                            "flex h-9 w-9 items-center justify-center rounded-md transition-colors duration-150",
                            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring",
                            isActive
                              ? "bg-nav-active font-semibold text-nav-active-text shadow-xs"
                              : "text-text-secondary hover:bg-surface hover:text-text-primary"
                          )
                        }
                      >
                        <item.icon aria-hidden="true" className="h-4 w-4" />
                      </NavLink>
                    </Tooltip>
                  ) : (
                    <Tooltip content={item.disabledReason ?? item.label} side="right">
                      <span
                        role="link"
                        tabIndex={0}
                        aria-disabled="true"
                        aria-label={item.label}
                        className="flex h-9 w-9 cursor-not-allowed items-center justify-center rounded-md text-sm text-text-muted"
                      >
                        <item.icon aria-hidden="true" className="h-4 w-4" />
                      </span>
                    </Tooltip>
                  )}
                </li>
              ))}
            </ul>
          ))}
        </div>
      </div>
    </nav>
  );
}

export function Shell() {
  const { data: status } = useStatus();
  const { data: results } = useResults();
  const { data: workspace } = useWorkspace();
  const colorScheme = useColorScheme();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const drawerOpener = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && (e.key === "k" || e.key === "K")) {
        e.preventDefault();
        setSearchOpen((prev) => !prev);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  const openDrawer = (event: React.MouseEvent<HTMLButtonElement>) => {
    drawerOpener.current = event.currentTarget;
    setDrawerOpen(true);
  };

  const searcher = status?.searcher?.name;
  const fullTimestamp = `Results from ${formatUtc(status?.modified_utc)}`;
  const warnings = (status?.warnings ?? []).filter(
    (warning) =>
      !(status?.provisional && warning.toLowerCase().startsWith("provisional"))
  );
  const hasBanners = Boolean(
    status?.provisional || warnings.length > 0 || status?.reload_warning
  );

  const demandObj = results?.inputs?.demand as Record<string, unknown> | undefined;
  const resultsPath = (status as unknown as Record<string, unknown> | undefined)
    ?.results_path;
  const evaluationName = evaluationLabel(
    demandObj,
    results as unknown as Record<string, unknown> | undefined,
    resultsPath
  );
  const location = useLocation();
  const isTradeoffs = location.pathname.startsWith("/tradeoffs");
  const { data: leaderboard } = useQuery<{ total?: number }>({
    queryKey: ["stored-leaderboard"],
    queryFn: async ({ signal }) => {
      const result = await api.GET("/api/leaderboard", {
        params: { query: { offset: 0, limit: 1000 } },
        signal,
      });
      return unwrap(result);
    },
    staleTime: 60_000,
    enabled: !isTradeoffs,
  });
  const totalCount =
    typeof results?.counts?.configurations === "number"
      ? results.counts.configurations
      : typeof results?.counts?.combinations === "number"
      ? results.counts.combinations
      : null;
  const rankedCount =
    typeof leaderboard?.total === "number"
      ? leaderboard.total
      : null;

  const runsRace = typeof results?.counts?.runs_race === "number" ? results.counts.runs_race : null;
  const runsStarted = typeof results?.counts?.runs_started === "number" ? results.counts.runs_started : null;
  const runsLabel =
    runsRace != null
      ? `${runsRace} race runs`
      : runsStarted != null
      ? `${runsStarted} runs started`
      : null;

  return (
    <>
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-skip-link focus:rounded-md focus:bg-accent-solid focus:px-4 focus:py-2 focus:text-on-accent focus:shadow-md"
      >
        Skip to content
      </a>

      <div className="flex min-h-screen bg-canvas text-text-primary">
        {/* Full-height sticky sidebar on desktop: outer column self-stretch runs full page height, inner sticky sticks to viewport */}
        <aside
          aria-label="Workspace sidebar"
          className="sidebar hidden w-[177px] xl:w-[208px] shrink-0 border-r border-border-hairline bg-surface-raised lg:flex flex-col self-stretch"
        >
          <div className="sticky top-0 h-screen flex flex-col px-3.5 py-4 overflow-y-auto">
            <div className="mb-4 flex items-center gap-2.5">
              <BrandMark />
              <span className="whitespace-nowrap text-lg font-bold tracking-tight text-text-primary xl:text-xl">
                Fault-Matrix
              </span>
            </div>

            <SearchWorkspaceButton onClick={() => setSearchOpen(true)} />

            <div className="flex-1 overflow-y-auto">
              <NavGroups />
            </div>

            <SidebarFooter
              evaluationName={evaluationName}
              engineVersion={status?.fault_matrix_version}
              rankedCount={rankedCount}
              totalCount={totalCount}
            />
          </div>
        </aside>

        <IconRail onExpand={openDrawer} />

        {/* Main layout area */}
        <div className="flex min-w-0 flex-1 flex-col">
          {/* Top header / role="banner" */}
          <header
            role="banner"
            className="sticky top-0 z-sticky border-b border-border-hairline bg-surface"
          >
            <div className="flex h-[54px] items-center justify-between gap-2 px-3 sm:gap-3 sm:px-4 md:px-6">
              {/* Left: Mobile trigger & breadcrumb */}
              <div className="flex min-w-0 items-center gap-1.5 sm:gap-3">
                <button
                  id="mobile-menu"
                  type="button"
                  onClick={openDrawer}
                  aria-label="Open navigation"
                  className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-border-hairline text-text-secondary hover:bg-surface-raised focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring lg:hidden"
                >
                  <Menu aria-hidden="true" className="h-4 w-4" />
                </button>

                <div className="flex min-w-0 items-center gap-1.5 sm:gap-2 text-xs text-text-muted">
                  <Layers className="hidden min-[400px]:inline-block h-3.5 w-3.5 shrink-0 text-text-muted" aria-hidden="true" />
                  <span className="hidden sm:inline">Evaluations</span>
                  <span className="hidden sm:inline text-text-muted">/</span>
                  {evaluationName ? (
                    <b className="min-w-0 truncate font-semibold text-text-primary">{evaluationName}</b>
                  ) : (
                    <span
                      data-testid="eval-skeleton"
                      className="inline-block h-3.5 w-20 animate-pulse rounded bg-border-hairline"
                    />
                  )}
                </div>

                {/* Product & searcher name in banner for accessibility and tests */}
                <span className="sr-only">
                  Fault-Matrix: {searcher ?? <UnknownValue />}
                </span>
              </div>

              {/* Right: Run summary, timestamp & appearance switch */}
              <div className="flex shrink-0 items-center gap-1.5 sm:gap-2 text-xs text-text-muted">
                {workspace?.active_job_id ? (
                  <span role="status" aria-live="polite" className="inline-flex">
                    <Link
                      to="/setup"
                      aria-label="Run in progress"
                      title={`Job ${workspace.active_job_id}`}
                      className="inline-flex h-5 items-center gap-1.5 rounded-full border border-status-info-border bg-status-info-bg px-2 text-[9px] font-bold uppercase tracking-[0.055em] text-status-info-text transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                    >
                      <span
                        aria-hidden="true"
                        className="h-1.5 w-1.5 animate-pulse rounded-full bg-current"
                      />
                      <span aria-hidden="true" className="hidden sm:inline">
                        Run in progress
                      </span>
                    </Link>
                  </span>
                ) : null}

                {searcher && (
                  <span id="top-searcher" className="hidden sm:inline font-mono text-2xs text-text-muted">
                    {searcher}
                  </span>
                )}

                {searcher && runsLabel && (
                  <span className="hidden sm:inline text-text-muted">·</span>
                )}

                {runsLabel && (
                  <span id="top-run" className="hidden sm:inline text-xs text-text-primary">
                    {runsLabel}
                  </span>
                )}

                {(searcher || runsLabel) && (
                  <span className="hidden sm:inline h-4 border-l border-border-hairline mx-1" />
                )}

                <span
                  id="run-date"
                  className="truncate text-[10px] sm:text-xs"
                  title={fullTimestamp}
                >
                  <span aria-hidden="true" className="sm:hidden">
                    Results from {formatUtcShort(status?.modified_utc)}
                  </span>
                  <span aria-hidden="true" className="hidden sm:inline">
                    {fullTimestamp}
                  </span>
                  <span className="sr-only">{fullTimestamp}</span>
                </span>

                <span className="h-4 border-l border-border-hairline mx-1" />

                {/* Light/Dark switch matching prototype */}
                <div
                  className="theme-switch flex items-center rounded-md border border-border-hairline bg-surface-raised p-0.5 gap-0.5"
                  role="group"
                  aria-label="Appearance"
                >
                  <button
                    id="theme-light"
                    type="button"
                    aria-label="Light theme"
                    aria-pressed={colorScheme === "light"}
                    onClick={() => setColorScheme("light")}
                    className={cn(
                      "flex h-6 w-7 items-center justify-center rounded-sm transition-colors cursor-pointer",
                      colorScheme === "light"
                        ? "bg-surface border border-border-hairline text-text-primary shadow-xs font-semibold"
                        : "text-text-muted hover:text-text-primary"
                    )}
                  >
                    <Sun className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                  <button
                    id="theme-dark"
                    type="button"
                    aria-label="Dark theme"
                    aria-pressed={colorScheme === "dark"}
                    onClick={() => setColorScheme("dark")}
                    className={cn(
                      "flex h-6 w-7 items-center justify-center rounded-sm transition-colors cursor-pointer",
                      colorScheme === "dark"
                        ? "bg-surface border border-border-hairline text-text-primary shadow-xs font-semibold"
                        : "text-text-muted hover:text-text-primary"
                    )}
                  >
                    <Moon className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
              </div>
            </div>

            <StatusWatcher />

            {hasBanners && (
              <div className="space-y-1 px-4 pb-3 md:px-6">
                <ProvisionalBanner
                  provisional={status?.provisional}
                  reason={status?.provisional_reason}
                />
                <WarningBanner
                  warnings={warnings}
                  reloadWarning={status?.reload_warning}
                />
              </div>
            )}
          </header>

          {/* Main content view */}
          <main
            id="content"
            tabIndex={-1}
            className="min-w-0 flex-1 outline-none"
          >
            <div className="mx-auto w-full max-w-[var(--content-max)] p-4 md:p-6 lg:px-[21px] lg:py-6 xl:p-8">
              <Outlet />
            </div>
          </main>

          {/* Footer */}
          <footer
            role="contentinfo"
            className="flex h-10 shrink-0 items-center justify-between border-t border-border-hairline bg-surface px-6 text-2xs text-text-muted"
          >
            <span className="flex items-center gap-1.5">
              <span className="h-1.5 w-1.5 rounded-full bg-status-met-text inline-block" />
              fault-matrix {status?.fault_matrix_version ?? <UnknownValue />}
            </span>
            <a
              href="/THIRD_PARTY_LICENSES.txt"
              className="rounded-xs hover:text-text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
            >
              Third-party licences
            </a>
          </footer>
        </div>
      </div>

      {/* Mobile Drawer */}
      <RadixDialog.Root open={drawerOpen} onOpenChange={setDrawerOpen}>
        <RadixDialog.Portal>
          <RadixDialog.Overlay className="fixed inset-0 z-drawer bg-black/50" />
          <RadixDialog.Content
            className="fixed inset-y-0 left-0 z-modal flex w-72 max-w-[85vw] flex-col border-r border-border-hairline bg-surface p-4 shadow-dropdown focus:outline-none"
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              drawerOpener.current?.focus();
            }}
          >
            <div className="flex items-center gap-2.5 pb-3 border-b border-border-hairline mb-3">
              <BrandMark />
              <RadixDialog.Title className="text-base font-bold text-text-primary">
                Fault-Matrix
              </RadixDialog.Title>
            </div>
            <RadixDialog.Description className="sr-only">
              Dashboard sections
            </RadixDialog.Description>
            <div className="flex-1 overflow-y-auto">
              <NavGroups onNavigate={() => setDrawerOpen(false)} />
            </div>
            <RadixDialog.Close asChild>
              <button
                type="button"
                className="mt-3 h-8 rounded-md border border-border-default text-xs text-text-secondary hover:bg-surface-raised focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
              >
                Close
              </button>
            </RadixDialog.Close>
          </RadixDialog.Content>
        </RadixDialog.Portal>
      </RadixDialog.Root>

      <CommandSearchDialog open={searchOpen} onOpenChange={setSearchOpen} />
    </>
  );
}
