import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router";

vi.mock("../components/chart/EChart", () => ({
  EChart: (props: { ariaLabel: string }) => (
    <div role="img" data-testid="mock-echart" aria-label={props.ariaLabel} />
  ),
}));

import { routes } from "./router";
import type { StatusResponse, ResultsResponse } from "../api/queries";
import type { RunSummary, WorkspaceResponse } from "../api/workspaceQueries";
import { testDistribution } from "../test-utils";

const WORKSPACE_FIXTURE: WorkspaceResponse = {
  workspace_name: "launch",
  active_run_id: "run-1",
  active_project: ".",
  has_results: true,
  write_enabled: true,
  active_job_id: null,
};

function fixtureRun(index: number): RunSummary {
  return {
    run_id: `run-${index}`,
    project: index === 500 ? "billing-archive" : "my-demo",
    name: index === 500 ? "Billing policy check archive" : `Run ${index}`,
    is_latest: index === 0,
    is_active: index === 0,
    created_utc: "2026-12-02T09:30:00+00:00",
    outcome: "UNDECIDED",
    verdict: null,
    recommended_setup: null,
    config_id: null,
    configurations: 1,
    runs_started: 1,
    provisional: false,
    sha256: `${index}`.padStart(16, "0"),
  };
}

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** One workspace fetch fixture for the status pill and Ctrl+K tests. */
function stubWorkspaceFetch({
  workspace,
  runs = [],
}: { workspace?: Partial<WorkspaceResponse>; runs?: RunSummary[] } = {}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const raw =
      typeof input === "string"
        ? input
        : input instanceof URL
          ? input.toString()
          : input.url;
    const url = new URL(raw, "http://127.0.0.1");
    if (url.pathname === "/api/workspace") {
      return jsonResponse({ ...WORKSPACE_FIXTURE, ...workspace });
    }
    if (url.pathname === "/api/workspace/runs") {
      const offset = Number(url.searchParams.get("offset") ?? "0");
      const limit = Number(url.searchParams.get("limit") ?? "500");
      return jsonResponse({
        items: runs.slice(offset, offset + limit),
        total: runs.length,
        offset,
        limit,
      });
    }
    return jsonResponse({ error: { code: "not_found", message: "Not found." } }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("Shell Component", () => {
  let queryClient: QueryClient;

  beforeEach(() => {
    queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
  });

  type DeepResults = Partial<Omit<ResultsResponse, "counts">> & {
    counts?: Partial<ResultsResponse["counts"]>;
  };

  function renderShell(
    initialEntry = "/",
    status?: Partial<StatusResponse>,
    results?: DeepResults
  ) {
    const fullStatus: StatusResponse = {
      fault_matrix_version: "0.1.0",
      schema_version: 3,
      sha256: "sha-abc",
      modified_utc: "2026-11-16T08:21:05Z",
      provisional: false,
      provisional_reason: null,
      warnings: [],
      reload_warning: null,
      searcher: {
        name: "racing",
        version: null,
        seed: 0,
        reason: null,
        stop_reason: null,
        seconds_per_trial: null,
      },
      ...status,
    };

    queryClient.setQueryData(["status"], fullStatus);
    if (results) {
      const fullResults = {
        ...results,
        counts: results.counts
          ? {
              combinations: 12,
              configurations: 12,
              held_out_scenarios: 0,
              incompatible_smoke: 0,
              race_scenarios: 0,
              removed_by_exclude: 0,
              removed_by_fact_must: 0,
              runs_cached: 0,
              runs_confirm: 0,
              ...results.counts,
            }
          : undefined,
      };
      queryClient.setQueryData(["results"], fullResults);
    }

    const router = createMemoryRouter(routes, {
      initialEntries: [initialEntry],
    });

    return {
      router,
      ...render(
        <QueryClientProvider client={queryClient}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      ),
    };
  }

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("navigates to Setup & Run from the sidebar and opens /setup", async () => {
    function json(data: unknown, status = 200): Response {
      return new Response(JSON.stringify(data), {
        status,
        headers: { "Content-Type": "application/json" },
      });
    }

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url =
          typeof input === "string"
            ? input
            : input instanceof URL
              ? input.toString()
              : input.url;
        const path = url.split("?")[0];
        if (path === "/api/workspace") {
          return json({
            workspace_name: "launch",
            active_run_id: null,
            active_project: ".",
            has_results: false,
            write_enabled: true,
            active_job_id: null,
          });
        }
        if (path === "/api/workspace/projects") {
          return json({
            projects: [
              {
                project: ".",
                name: "launch",
                has_config: false,
                has_results: false,
                config_file: "faultmatrix.yaml",
              },
            ],
          });
        }
        return json(
          { error: { code: "not_found", message: "Not found." } },
          404
        );
      })
    );

    const { router } = renderShell("/");
    const links = screen.getAllByRole("link", { name: "Setup & Run" });
    expect(links.length).toBeGreaterThan(0);
    for (const link of links) {
      expect(link.getAttribute("href")).toBe("/setup");
    }

    fireEvent.click(links[0]!);
    await waitFor(() =>
      expect(router.state.location.pathname).toBe("/setup")
    );
    expect(
      await screen.findByRole("heading", { level: 1, name: "Setup & Run" })
    ).toBeDefined();
  });

  it("header shows product name, searcher name and formatted time", () => {
    renderShell("/", {
      searcher: {
        name: "racing",
        version: null,
        seed: 0,
        reason: null,
        stop_reason: null,
        seconds_per_trial: null,
      },
      modified_utc: "2026-11-16T08:21:05Z",
    });

    const banner = screen.getByRole("banner");
    expect(banner.textContent).toContain("Fault-Matrix");
    expect(banner.textContent).toContain("racing");
    expect(banner.textContent).toContain("Results from Nov 16, 2026");
    expect(banner.textContent).toContain("8:21:05");
  });

  it("shows a short timestamp that fits at 390, with the full time in title and accessible text (V2-3)", () => {
    renderShell("/", { modified_utc: "2026-11-16T08:21:05Z" });

    const banner = screen.getByRole("banner");
    const full = "Results from Nov 16, 2026, 8:21:05 AM UTC";

    // The visible mobile variant: shorter than the full string, hidden from AT so
    // the screen reader hears the full sentence exactly once.
    const short = screen.getByText("Results from Nov 16, 8:21 AM UTC");
    expect(short.getAttribute("aria-hidden")).toBe("true");
    expect(short.className).toContain("sm:hidden");

    // The desktop variant and the screen-reader text carry the full sentence.
    const desktop = Array.from(banner.querySelectorAll("span")).find(
      (span) => span.textContent === full && span.className.includes("hidden sm:inline")
    );
    expect(desktop, "the desktop variant shows the full timestamp").toBeDefined();
    const accessible = Array.from(banner.querySelectorAll("span")).filter(
      (span) => span.textContent === full && span.className.includes("sr-only")
    );
    expect(accessible.length, "one screen-reader copy of the full timestamp").toBe(1);

    // The full string is also the tooltip.
    expect(short.closest("[title]")?.getAttribute("title")).toBe(full);
  });

  it("shows one provisional stack: the duplicated provisional warning is not a second banner (CTO F9)", () => {
    renderShell("/", {
      provisional: true,
      provisional_reason: "budget_stop",
      warnings: [
        "provisional: the budget stopped the search; rerun to continue from the cache",
        "holdout: confirmation was skipped",
      ],
    });

    const banner = screen.getByRole("banner");
    // The exact provisional sentence is shown once.
    expect((banner.textContent?.match(/Provisional:/g) ?? []).length).toBe(1);
    // The provisional warning line is filtered; the real warning still renders.
    expect(banner.textContent).not.toContain("rerun to continue from the cache");
    expect(banner.textContent).toContain("holdout: confirmation was skipped");
  });

  it("header shows UnknownValue when searcher is null", () => {    renderShell("/", {
      searcher: null,
    });

    const banner = screen.getByRole("banner");
    expect(banner.textContent).toContain("unknown");
  });

  it("footer shows version and licences link with exact href", () => {
    renderShell("/", {
      fault_matrix_version: "0.1.0",
    });

    const footer = screen.getByRole("contentinfo");
    expect(footer.textContent).toContain("fault-matrix 0.1.0");

    const link = screen.getByRole("link", { name: "Third-party licences" });
    expect(link.getAttribute("href")).toBe("/THIRD_PARTY_LICENSES.txt");
  });

  it("footer shows unknown when the API gives no version (rule c)", () => {
    renderShell("/", { fault_matrix_version: undefined });

    expect(screen.getByRole("contentinfo").textContent).toContain(
      "fault-matrix unknown"
    );
  });

  it("the skip link is first in tab order and points at #content", () => {
    const { container } = renderShell("/");

    const skipLink = screen.getByRole("link", { name: "Skip to content" });
    expect(skipLink.getAttribute("href")).toBe("#content");

    // Must be the first focusable element
    const focusable = container.querySelectorAll(
      'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'
    );
    expect(focusable.length).toBeGreaterThan(0);
    expect(focusable[0]).toBe(skipLink);

    // Target main element must exist with id="content" and tabIndex={-1}
    const main = container.querySelector("#content");
    expect(main).not.toBeNull();
    expect(main?.tagName.toLowerCase()).toBe("main");
    expect(main?.getAttribute("tabindex")).toBe("-1");
    // The global :focus-visible ring is the only confirmation that the skip worked.
    expect(main?.className).not.toContain("focus:outline-none");
  });

  it("warning banner lists every warning and reload warning as text without parsing HTML", () => {
    const { container } = renderShell("/", {
      warnings: ["First test warning", "<img src=x onerror=alert(1)>"],
      reload_warning: "Reload of results.json failed",
    });

    const alert = screen.getByRole("alert");
    expect(alert).toBeDefined();
    expect(alert.textContent).toContain("First test warning");
    expect(alert.textContent).toContain("<img src=x onerror=alert(1)>");
    expect(alert.textContent).toContain("Reload of results.json failed");

    // XSS injection test: img element must NOT exist in the DOM
    const img = container.querySelector("img");
    expect(img).toBeNull();
  });

  it("warning banner is absent when there are no warnings or reload_warning", () => {
    renderShell("/", {
      warnings: [],
      reload_warning: null,
    });

    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("Failure Analysis links to recommendation config_id when available", () => {
    renderShell(
      "/",
      {},
      {
        recommendation: {
          config_id: "cfg-rec-123",
          keep_incumbent: false,
          message: "recommend cfg-rec-123",
          options: null,
        },
      }
    );

    const links = screen.getAllByRole("link", { name: "Failure Analysis" });
    expect(links.length).toBeGreaterThan(0);
    for (const link of links) {
      expect(link.getAttribute("href")).toBe("/config/cfg-rec-123");
    }
  });

  it("Failure Analysis falls back to incumbent config_id when recommendation has none", () => {
    renderShell(
      "/",
      {},
      {
        recommendation: {
          config_id: null,
          keep_incumbent: true,
          message: "keep incumbent",
          options: null,
        },
        incumbent: {
          config_id: "cfg-inc-456",
          rank: 2,
          tie_group: 2,
          all_met: true,
          distribution: testDistribution(),
          options: {},
          metrics: {},
          musts: [],
        },
      }
    );

    const link = screen.getAllByRole("link", { name: "Failure Analysis" })[0];
    expect(link?.getAttribute("href")).toBe("/config/cfg-inc-456");
  });

  it("Failure Analysis is disabled with the reason when neither config exists", () => {
    const { container } = renderShell(
      "/",
      {},
      {
        recommendation: {
          config_id: null,
          keep_incumbent: false,
          message: "none",
          options: null,
        },
        incumbent: null,
      }
    );

    // No navigable Failure Analysis link exists: every named one is a disabled placeholder.
    const links = screen.queryAllByRole("link", { name: "Failure Analysis" });
    expect(links.length).toBeGreaterThan(0);
    for (const link of links) {
      expect(link.getAttribute("href")).toBeNull();
      expect(link.getAttribute("aria-disabled")).toBe("true");
    }
    const disabled = container.querySelectorAll('[aria-disabled="true"]');
    const item = Array.from(disabled).find((el) =>
      (el.getAttribute("aria-label") ?? el.textContent)?.includes("Failure Analysis")
    );
    expect(item, "a disabled Failure Analysis item is present").toBeDefined();
    expect(item?.getAttribute("title")).toContain(
      "Open a configuration from the Leaderboard"
    );
  });

  it("the disabled Failure Analysis placeholder is a nameable link, not a named generic", () => {
    const { container } = renderShell("/");

    // The icon rail hides the icon (aria-hidden) and renders no label text, so its
    // only name sits on an attribute; ARIA forbids naming a generic element.
    const rail = container.querySelectorAll('nav[aria-label="Views"]')[1]!;
    const placeholder = rail.querySelector('[aria-disabled="true"]');
    expect(placeholder?.tagName.toLowerCase()).toBe("span");
    expect(placeholder?.getAttribute("role")).toBe("link");
    expect(placeholder?.getAttribute("aria-label")).toBe("Failure Analysis");
  });

  it("the navigation is grouped and names every section on the redesigned routes", () => {
    renderShell("/");

    const nav = screen.getAllByRole("navigation", { name: "Views" })[0]!;
    expect(nav.textContent).toContain("Decision & Assurance");
    expect(nav.textContent).toContain("Analysis & Exploration");
    expect(nav.textContent).toContain("Reliability & Trace");
    for (const label of [
      "Setup & Run",
      "Overview",
      "Release Assurance",
      "Leaderboard",
      "Outputs",
      "Trade-offs",
      "Factor Effects",
      "What-if Analysis",
      "Stress & Reliability",
      "Failure Analysis",
      "Experiments",
    ]) {
      expect(nav.textContent).toContain(label);
    }
    const analysisList = nav.querySelector("#nav-group-analysis---exploration");
    const firstAnalysisLink = analysisList?.querySelector("a");
    expect(firstAnalysisLink?.textContent).toContain("Outputs");
    expect(firstAnalysisLink?.getAttribute("href")).toBe("/evidence");
    expect(nav.querySelector('[aria-current="page"]')?.textContent).toContain("Overview");
  });

  it("the mobile drawer opens from the menu button and closes on Escape", async () => {
    renderShell("/");

    expect(screen.queryByText(/Use a wider window/)).toBeNull();

    const opener = screen.getByRole("button", { name: "Open navigation" });
    fireEvent.click(opener);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Release Assurance")).toBeDefined();
    expect(within(dialog).getByText("Stress & Reliability")).toBeDefined();

    fireEvent.keyDown(dialog, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(opener));
  });

  describe("Sidebar & SidebarFooter (real data vs missing data, no placeholders)", () => {
    it("BrandMark SVG does not have a redundant aria-hidden attribute", () => {
      const { container } = renderShell("/");
      const brandMark = container.querySelector(".brand-mark");
      expect(brandMark?.getAttribute("aria-hidden")).toBe("true");
      const svg = brandMark?.querySelector("svg");
      expect(svg).not.toBeNull();
      expect(svg?.hasAttribute("aria-hidden")).toBe(false);
    });

    it("sidebar has full-height column container with inner sticky container", () => {
      const { container } = renderShell("/");
      const aside = container.querySelector('aside[aria-label="Workspace sidebar"]');
      expect(aside).not.toBeNull();
      expect(aside?.className).toContain("self-stretch");
      expect(aside?.className).toContain("border-r");
      expect(aside?.className).toContain("bg-surface-raised");
      const inner = aside?.firstElementChild as HTMLElement;
      expect(inner).not.toBeNull();
      expect(inner.className).toContain("sticky");
      expect(inner.className).toContain("top-0");
      expect(inner.className).toContain("h-screen");
    });

    it("SidebarFooter displays real evaluation name when given in API demand", () => {
      const { container } = renderShell(
        "/",
        {},
        {
          inputs: {
            demand: { dataset: "PricingModelV2" },
          } as any,
        }
      );
      const aside = container.querySelector<HTMLElement>('aside[aria-label="Workspace sidebar"]')!;
      expect(within(aside).getByText("PricingModelV2")).toBeDefined();
      expect(screen.queryByText("Refunds")).toBeNull();
    });

    it("SidebarFooter falls back to results.json when no evaluation name in API, never fake Refunds", () => {
      const { container } = renderShell(
        "/",
        {},
        {
          inputs: {
            demand: {},
          } as any,
        }
      );
      const aside = container.querySelector<HTMLElement>('aside[aria-label="Workspace sidebar"]')!;
      expect(within(aside).getByText("results.json")).toBeDefined();
      expect(screen.queryByText("Refunds")).toBeNull();
    });

    it("SidebarFooter shows coverage bars and text count from leaderboard total and results configuration count without as any", () => {
      queryClient.setQueryData(["stored-leaderboard"], {
        total: 8,
        items: [],
        offset: 0,
        limit: 1000,
      });

      renderShell(
        "/",
        {},
        {
          counts: {
            configurations: 12,
            combinations: 12,
          },
        }
      );
      expect(screen.getByText("8 of 12 configurations ranked")).toBeDefined();
      const coverage = screen.getByRole("img", { name: /coverage/i });
      expect(coverage).toBeDefined();
      expect(coverage.children.length).toBe(12);
    });

    it("SidebarFooter hides coverage bars and count text when count data is missing", () => {
      queryClient.setQueryData(["stored-leaderboard"], null);
      renderShell(
        "/",
        {},
        {
          counts: undefined,
        }
      );
      expect(screen.queryByText(/configurations ranked/)).toBeNull();
      expect(screen.queryByText(/setups ranked/)).toBeNull();
      expect(screen.queryByRole("img", { name: /coverage/i })).toBeNull();
    });

    it("SidebarFooter displays engine version from API status", () => {
      renderShell("/", {
        fault_matrix_version: "2.4.1",
      });
      expect(screen.getByText("v2.4.1")).toBeDefined();
      expect(screen.queryByText("v0.1.0")).toBeNull();
    });

    it("SidebarFooter omits engine version when missing from API status, never shows fake v0.1.0", () => {
      renderShell("/", {
        fault_matrix_version: undefined,
      });
      expect(screen.queryByText("v0.1.0")).toBeNull();
      expect(screen.queryByText(/v\d+\.\d+/)).toBeNull();
    });
  });

  describe("Compact Navigation & Collapsible Groups", () => {
    it("nav groups render disclosure buttons with aria-expanded, collapse on click, and remember state in localStorage", () => {
      localStorage.clear();
      const { container } = renderShell("/");

      const groupButton = screen.getByRole("button", { name: /decision & assurance/i });
      expect(groupButton).toBeDefined();
      expect(groupButton.getAttribute("aria-expanded")).toBe("true");

      // Items are visible initially
      const navList = container.querySelector("#nav-group-decision---assurance");
      expect(navList).not.toBeNull();
      expect(navList?.className).not.toContain("hidden");

      // Click to collapse
      fireEvent.click(groupButton);
      expect(groupButton.getAttribute("aria-expanded")).toBe("false");
      expect(navList?.className).toContain("hidden");

      // Stored in localStorage
      const stored = JSON.parse(localStorage.getItem("fm-nav-collapsed") || "{}");
      expect(stored["Decision & Assurance"]).toBe(true);
    });

    it("sidebar is configured for 1024px (lg:flex, w-[177px]) keeping search and evaluation card visible", () => {
      const { container } = renderShell("/");
      const sidebar = container.querySelector('aside[aria-label="Workspace sidebar"]');
      expect(sidebar).not.toBeNull();
      expect(sidebar?.className).toContain("lg:flex");
      expect(sidebar?.className).toContain("w-[177px]");

      // Icon rail is hidden at lg (1024px)
      const iconRail = container.querySelector('nav[aria-label="Views"].md\\:flex, nav[aria-label="Views"].w-16');
      expect(iconRail?.className).toContain("lg:hidden");
    });
  });

  describe("Header Information Accuracy", () => {
    it("shows skeleton or nothing before results load, never fake results.json", () => {
      renderShell("/", {}, undefined);
      const banner = screen.getByRole("banner");
      expect(within(banner).queryByText("results.json")).toBeNull();
      expect(banner.querySelector("[data-testid='eval-skeleton']")).toBeDefined();
    });

    it("does not default searcher to 'racing' when unknown", () => {
      renderShell("/", {
        searcher: undefined,
      });
      const banner = screen.getByRole("banner");
      expect(within(banner).queryByText("racing")).toBeNull();
    });

    it("labels runs_started as 'runs started' when runs_race is not provided", () => {
      renderShell(
        "/",
        { searcher: { name: "smac", version: null, seed: 0, reason: null, stop_reason: null, seconds_per_trial: null } },
        {
          counts: {
            runs_started: 527,
          },
        }
      );
      const topRun = screen.getByText("527 runs started");
      expect(topRun).toBeDefined();
      expect(screen.queryByText("527 race runs")).toBeNull();
    });

    it("labels runs_race as 'race runs' and shows searcher name visibly when counts are available", () => {
      renderShell(
        "/",
        { searcher: { name: "random", version: null, seed: 0, reason: null, stop_reason: null, seconds_per_trial: null } },
        {
          counts: {
            runs_race: 526,
            runs_started: 527,
          },
        }
      );
      expect(screen.getByText("526 race runs")).toBeDefined();
      // Searcher name must be visibly rendered, not only sr-only
      const visibleSearcher = screen.getByText("random", { selector: "#top-searcher" });
      expect(visibleSearcher).toBeDefined();
      expect(visibleSearcher.className).not.toContain("sr-only");
    });
  });

  describe("Workspace Search Dialog", () => {
    it("button opens command dialog, searches pages and setup options, Enter navigates, Escape closes, focus returns", async () => {
      queryClient.setQueryData(["stored-leaderboard"], {
        items: [
          {
            config_id: "cfg-deepseek",
            rank: 1,
            tie_group: 1,
            options: { model: "DeepSeek V4.1 Flash", prompt: "p1-terse" },
          },
        ],
        total: 1,
        offset: 0,
        limit: 1000,
      });

      renderShell("/");

      const searchBtn = screen.getByRole("button", { name: /search workspace/i });
      searchBtn.focus();
      expect(document.activeElement).toBe(searchBtn);

      // Open via click
      fireEvent.click(searchBtn);

      const dialog = await screen.findByRole("dialog", { name: /search workspace/i });
      expect(dialog).toBeDefined();

      const searchInput = screen.getByPlaceholderText(/search pages/i);
      expect(searchInput).toBeDefined();

      // Search a page name
      fireEvent.change(searchInput, { target: { value: "Sweet spot" } });
      expect(within(dialog).getByText("Sweet spot")).toBeDefined();

      // Press Enter to navigate
      fireEvent.keyDown(searchInput, { key: "Enter", code: "Enter" });
      await waitFor(() => {
        expect(screen.queryByRole("dialog")).toBeNull();
      });
      expect(document.activeElement).toBe(searchBtn);

      // Open via Ctrl+K
      fireEvent.keyDown(window, { key: "k", ctrlKey: true });
      const dialog2 = await screen.findByRole("dialog", { name: /search workspace/i });

      // Search setup option name from leaderboard
      const input2 = within(dialog2).getByPlaceholderText(/search pages/i);
      fireEvent.change(input2, { target: { value: "p1-terse" } });
      expect(within(dialog2).getByText(/p1-terse/)).toBeDefined();

      // Press Escape closes
      fireEvent.keyDown(input2, { key: "Escape", code: "Escape" });
      await waitFor(() => {
        expect(screen.queryByRole("dialog")).toBeNull();
      });
      expect(document.activeElement).toBe(searchBtn);
    });

    it("encodes setup config_id containing /, # or ? when navigating from CommandSearchDialog", async () => {
      const weirdId = "cfg/1#x?y";
      queryClient.setQueryData(["stored-leaderboard"], {
        items: [
          {
            config_id: weirdId,
            rank: 1,
            tie_group: 1,
            options: { model: "WeirdModel", prompt: "p-special" },
          },
        ],
        total: 1,
        offset: 0,
        limit: 1000,
      });

      const { router } = renderShell("/");
      fireEvent.keyDown(window, { key: "k", ctrlKey: true });
      const dialog = await screen.findByRole("dialog", { name: /search workspace/i });
      const input = within(dialog).getByPlaceholderText(/search pages/i);

      fireEvent.change(input, { target: { value: "WeirdModel" } });
      expect(within(dialog).getByText(/WeirdModel/)).toBeDefined();

      fireEvent.keyDown(input, { key: "Enter", code: "Enter" });
      await waitFor(() => {
        expect(router.state.location.pathname).toBe(`/config/${encodeURIComponent(weirdId)}`);
      });
      expect(router.state.location.search).toBe("");
      expect(router.state.location.hash).toBe("");
    });

    it("encodes Failure Analysis page config_id containing /, # or ? when navigating from CommandSearchDialog", async () => {
      const weirdId = "cfg/1#x?y";
      const { router } = renderShell(
        "/",
        {},
        {
          recommendation: {
            config_id: weirdId,
            keep_incumbent: false,
            message: "recommend weird",
            options: null,
          },
        }
      );

      fireEvent.keyDown(window, { key: "k", ctrlKey: true });
      const dialog = await screen.findByRole("dialog", { name: /search workspace/i });
      const input = within(dialog).getByPlaceholderText(/search pages/i);

      fireEvent.change(input, { target: { value: "Failure Analysis" } });
      expect(within(dialog).getByText("Failure Analysis")).toBeDefined();

      fireEvent.keyDown(input, { key: "Enter", code: "Enter" });
      await waitFor(() => {
        expect(router.state.location.pathname).toBe(`/config/${encodeURIComponent(weirdId)}`);
      });
      expect(router.state.location.search).toBe("");
      expect(router.state.location.hash).toBe("");
      expect(router.state.matches.at(-1)?.params.configId).toBe(weirdId);
    });

    it("Ctrl/Cmd+K restores focus to the element focused when opened, and falls back to main content if gone or hidden", async () => {
      renderShell("/");

      const darkBtn = screen.getByRole("button", { name: /dark theme/i });
      darkBtn.focus();
      expect(document.activeElement).toBe(darkBtn);

      // Open via Ctrl+K from Dark theme button
      fireEvent.keyDown(window, { key: "k", ctrlKey: true });
      const dialog1 = await screen.findByRole("dialog", { name: /search workspace/i });
      const input1 = within(dialog1).getByPlaceholderText(/search pages/i);

      fireEvent.keyDown(input1, { key: "Escape", code: "Escape" });
      await waitFor(() => {
        expect(screen.queryByRole("dialog")).toBeNull();
      });
      expect(document.activeElement).toBe(darkBtn);

      // Open via Cmd+K from a transient element that is removed before close -> falls back to main content
      const tempBtn = document.createElement("button");
      tempBtn.textContent = "Transient";
      const mainContent = document.getElementById("content")!;
      mainContent.appendChild(tempBtn);
      tempBtn.focus();
      expect(document.activeElement).toBe(tempBtn);

      fireEvent.keyDown(window, { key: "k", metaKey: true });
      const dialog2 = await screen.findByRole("dialog", { name: /search workspace/i });
      const input2 = within(dialog2).getByPlaceholderText(/search pages/i);
      tempBtn.remove();

      fireEvent.keyDown(input2, { key: "Escape", code: "Escape" });
      await waitFor(() => {
        expect(screen.queryByRole("dialog")).toBeNull();
      });
      expect(document.activeElement).toBe(mainContent);

      // Open via sidebar search button, then hide the sidebar before close -> falls back to main content
      const searchBtn = screen.getByRole("button", { name: /search workspace/i });
      const sidebar = searchBtn.closest("aside")!;
      searchBtn.focus();
      fireEvent.click(searchBtn);
      const dialog3 = await screen.findByRole("dialog", { name: /search workspace/i });
      const input3 = within(dialog3).getByPlaceholderText(/search pages/i);
      sidebar.style.display = "none";

      fireEvent.keyDown(input3, { key: "Escape", code: "Escape" });
      await waitFor(() => {
        expect(screen.queryByRole("dialog")).toBeNull();
      });
      expect(document.activeElement).toBe(mainContent);
    });

    it("selected search result text meets >= 4.5:1 contrast in light and dark, and search input keeps focus-visible ring", async () => {
      function relativeLuminance(hex: string): number {
        const clean = hex.replace("#", "");
        const r = parseInt(clean.substring(0, 2), 16) / 255;
        const g = parseInt(clean.substring(2, 4), 16) / 255;
        const b = parseInt(clean.substring(4, 6), 16) / 255;
        const toLinear = (c: number) =>
          c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
        return 0.2126 * toLinear(r) + 0.7152 * toLinear(g) + 0.0722 * toLinear(b);
      }

      function contrastRatio(hex1: string, hex2: string): number {
        const l1 = relativeLuminance(hex1);
        const l2 = relativeLuminance(hex2);
        const lighter = Math.max(l1, l2);
        const darker = Math.min(l1, l2);
        return (lighter + 0.05) / (darker + 0.05);
      }

      function parseHexTokens(block: string): Record<string, string> {
        const tokens: Record<string, string> = {};
        for (const match of block.matchAll(/--(color-[a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)) {
          tokens[match[1]!] = match[2]!.toLowerCase();
        }
        return tokens;
      }

      const css = readFileSync(join(process.cwd(), "src", "index.css"), "utf8");
      const lightMatch = css.match(/:root\[data-theme="light"\][^\{]*\{([\s\S]*?)\n\}/);
      const darkMatch = css.match(/:root\[data-theme="dark"\][^\{]*\{([\s\S]*?)\n\}/);
      const lightTokens = parseHexTokens(lightMatch?.[1] ?? "");
      const darkTokens = parseHexTokens(darkMatch?.[1] ?? "");

      renderShell("/");
      fireEvent.keyDown(window, { key: "k", ctrlKey: true });
      const dialog = await screen.findByRole("dialog", { name: /search workspace/i });

      // Search input keeps a visible focus indicator from tokens
      const input = within(dialog).getByPlaceholderText(/search pages/i);
      expect(input.className).toContain("focus-visible:ring-2");
      expect(input.className).toContain("focus-visible:ring-focus-ring");

      // Selected search result text contrast >= 4.5:1 in light and dark
      const selectedOption = within(dialog).getByRole("option", { selected: true });
      const bgToken = Array.from(selectedOption.className.matchAll(/\bbg-([a-z0-9-]+)\b/g))
        .map((m) => m[1]!)
        .find((t) => `color-${t}` in lightTokens);
      const textToken = Array.from(selectedOption.className.matchAll(/\btext-([a-z0-9-]+)\b/g))
        .map((m) => m[1]!)
        .find((t) => `color-${t}` in lightTokens);
      expect(bgToken, `selected option bg token in "${selectedOption.className}"`).toBeDefined();
      expect(textToken, `selected option text token in "${selectedOption.className}"`).toBeDefined();

      for (const [themeName, tokens] of [
        ["light", lightTokens],
        ["dark", darkTokens],
      ] as const) {
        const bgHex = tokens[`color-${bgToken}`];
        const fgHex = tokens[`color-${textToken}`];
        expect(bgHex, `${themeName} --color-${bgToken}`).toMatch(/^#[0-9a-f]{6}$/);
        expect(fgHex, `${themeName} --color-${textToken}`).toMatch(/^#[0-9a-f]{6}$/);
        const ratio = contrastRatio(fgHex!, bgHex!);
        expect(
          ratio,
          `${themeName} selected result contrast (${fgHex} on ${bgHex}) was ${ratio.toFixed(2)}:1, must be >= 4.5:1`
        ).toBeGreaterThanOrEqual(4.5);
      }
    });
  });
});

describe("Global shell polish (Hydrogen findings 1, 3, 4, 5, 7)", () => {
  let queryClient: QueryClient;

  beforeEach(() => {
    queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
  });

  function renderShell(
    initialEntry = "/",
    status?: Partial<StatusResponse>,
    results?: any
  ) {
    queryClient.setQueryData(["status"], {
      fault_matrix_version: "0.1.0",
      schema_version: 3,
      sha256: "sha-abc",
      modified_utc: "2026-11-16T08:21:05Z",
      provisional: false,
      provisional_reason: null,
      warnings: [],
      reload_warning: null,
      searcher: {
        name: "racing",
        version: null,
        seed: 0,
        reason: null,
        stop_reason: null,
        seconds_per_trial: null,
      },
      ...status,
    });
    if (results) {
      queryClient.setQueryData(["results"], {
        ...results,
        counts: results.counts
          ? {
              combinations: 12,
              configurations: 12,
              held_out_scenarios: 0,
              incompatible_smoke: 0,
              race_scenarios: 0,
              removed_by_exclude: 0,
              removed_by_fact_must: 0,
              runs_cached: 0,
              runs_confirm: 0,
              ...results.counts,
            }
          : undefined,
      });
    }

    const router = createMemoryRouter(routes, { initialEntries: [initialEntry] });
    return render(
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    );
  }

  it("finding 1: the banner row keeps a gap, truncates the evaluation name and pins the run summary", () => {
    const { container } = renderShell("/", {}, { inputs: { demand: {} } });

    const row = container.querySelector<HTMLElement>('header[role="banner"]')!.firstElementChild as HTMLElement;
    expect(row.className).toContain("gap-3");

    const left = row.firstElementChild as HTMLElement;
    expect(left.className).toContain("min-w-0");
    const name = within(left).getByText("results.json");
    expect(name.className).toContain("min-w-0");
    expect(name.className).toContain("truncate");

    const right = row.lastElementChild as HTMLElement;
    expect(right.className).toContain("shrink-0");
    expect(within(right).getByText("Results from Nov 16, 2026, 8:21:05 AM UTC", {
      selector: ".sr-only",
    })).toBeDefined();
    expect(container.querySelector("#run-date")).not.toBeNull();
  });

  it("finding 3: the 1024px sidebar brand, shortcut badge and group titles stay on one line", () => {
    const { container } = renderShell("/");
    const aside = container.querySelector<HTMLElement>('aside[aria-label="Workspace sidebar"]')!;

    const brand = within(aside).getByText("Fault-Matrix");
    expect(brand.className).toContain("whitespace-nowrap");
    expect(brand.className).toContain("text-lg");
    expect(brand.className).toContain("xl:text-xl");

    const kbd = aside.querySelector("kbd")!;
    expect(kbd.className).toContain("whitespace-nowrap");
    expect(kbd.className).toContain("shrink-0");

    for (const name of [/decision & assurance/i, /analysis & exploration/i, /reliability & trace/i]) {
      const group = screen.getByRole("button", { name });
      expect(group.className).toContain("whitespace-nowrap");
      expect(group.className).toContain("text-[10px]");
      expect(group.className).toContain("text-left");
    }

    // Below xl the search button says "Search" so the badge has room.
    expect(within(aside).getByText("Search")).toBeDefined();
    expect(within(aside).getByText("Search workspace", { selector: ".hidden" })).toBeDefined();
  });

  it("finding 4: active nav uses solid green with white text in both themes, never the mint accent", () => {
    const { container } = renderShell("/");
    const aside = container.querySelector<HTMLElement>('aside[aria-label="Workspace sidebar"]')!;
    const active = aside.querySelector<HTMLAnchorElement>('nav a[aria-current="page"]')!;
    expect(active.className).toContain("bg-nav-active");
    expect(active.className).toContain("text-nav-active-text");

    const css = readFileSync(join(process.cwd(), "src", "index.css"), "utf8");
    const tokenValues = (name: string) =>
      [...css.matchAll(new RegExp(`--${name}:\\s*(#[0-9a-fA-F]{6})\\s*;`, "g"))].map((m) =>
        m[1]!.toLowerCase()
      );

    const bg = tokenValues("color-nav-active");
    const fg = tokenValues("color-nav-active-text");
    expect(bg.length, "the nav-active token is declared").toBeGreaterThan(0);
    expect(fg.length, "the nav-active-text token is declared").toBeGreaterThan(0);
    // One pair in every theme block: no dark-mode mint override.
    expect(new Set(bg).size, "nav-active has one colour in every theme").toBe(1);
    expect(new Set(fg).size, "nav-active text has one colour in every theme").toBe(1);
  });

  it("finding 5: demand.name wins over the results path for the evaluation name", () => {
    const { container } = renderShell(
      "/",
      { results_path: "I:/runs/refunds/.fault-matrix/results.json" } as unknown as Partial<StatusResponse>,
      { inputs: { demand: { name: "Refund triage", dataset: "RefundsV2" } } }
    );
    const aside = container.querySelector<HTMLElement>('aside[aria-label="Workspace sidebar"]')!;
    expect(within(aside).getByText("Refund triage")).toBeDefined();
    expect(within(aside).queryByText("refunds")).toBeNull();
    expect(within(aside).queryByText("results.json")).toBeNull();
  });

  it("finding 5: the run directory names the evaluation when demand has no name", () => {
    const { container } = renderShell(
      "/",
      { results_path: "I:\\fmw\\m5-e2e\\refunds\\.fault-matrix\\results.json" } as unknown as Partial<StatusResponse>,
      { inputs: { demand: {} } }
    );
    const aside = container.querySelector<HTMLElement>('aside[aria-label="Workspace sidebar"]')!;
    expect(within(aside).getByText("refunds")).toBeDefined();
    expect(within(aside).queryByText("results.json")).toBeNull();
  });

  it("finding 5: keeps the real file name when it is the only identifier", () => {
    const { container } = renderShell("/", {}, { inputs: { demand: {} } });
    const aside = container.querySelector<HTMLElement>('aside[aria-label="Workspace sidebar"]')!;
    expect(within(aside).getByText("results.json")).toBeDefined();
  });

  it("finding 7: the main content uses the 21px compact-desktop gutter at 1024", () => {
    const { container } = renderShell("/");
    const wrapper = container.querySelector<HTMLElement>("main#content > div")!;
    expect(wrapper.className).toContain("lg:px-[21px]");
    expect(wrapper.className).toContain("lg:py-6");
    expect(wrapper.className).toContain("xl:p-8");
  });

  it("the Workspace nav links to Runs and Compare while keeping Setup & Run", () => {
    renderShell("/");

    for (const [name, href] of [
      ["Setup & Run", "/setup"],
      ["Runs", "/runs"],
      ["Compare Runs", "/compare"],
    ] as const) {
      const links = screen.getAllByRole("link", { name });
      expect(links.length).toBeGreaterThan(0);
      for (const link of links) {
        expect(link.getAttribute("href")).toBe(href);
      }
    }
  });

  it("shows a live running-job pill linking to Setup when active_job_id is set", async () => {
    stubWorkspaceFetch({ workspace: { active_job_id: "job-42" } });

    renderShell("/");
    const pill = await screen.findByRole("link", { name: /Run in progress/i });
    expect(pill.getAttribute("href")).toBe("/setup");
    expect(pill.getAttribute("title")).toContain("job-42");
  });

  it("hides the running-job pill when active_job_id is null", async () => {
    stubWorkspaceFetch();

    renderShell("/");
    await waitFor(() =>
      expect(screen.queryByRole("link", { name: /Run in progress/i })).toBeNull()
    );
  });

  it("indexes workspace runs beyond the first page in Ctrl+K search", async () => {
    const runs = Array.from({ length: 501 }, (_, index) => fixtureRun(index));
    const fetchMock = stubWorkspaceFetch({ runs });

    const router = createMemoryRouter(routes, { initialEntries: ["/"] });
    render(
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    );

    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const dialog = await screen.findByRole("dialog", { name: /search workspace/i });
    const input = within(dialog).getByPlaceholderText(/search pages/i);

    fireEvent.change(input, { target: { value: "Billing policy check archive" } });
    expect(await within(dialog).findByText(/Billing policy check archive/)).toBeDefined();
    expect(within(dialog).getByText("Run")).toBeDefined();
    expect(
      fetchMock.mock.calls.some(([request]) =>
        (request instanceof Request ? request.url : String(request)).includes("offset=500")
      )
    ).toBe(true);

    fireEvent.keyDown(input, { key: "Enter", code: "Enter" });
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/runs");
    });
    expect(router.state.location.search).toBe("?run=run-500&offset=500");

    // The destination page contains and highlights the older run.
    const row = (await screen.findByText("Billing policy check archive")).closest("tr")!;
    expect(row.getAttribute("data-run-id")).toBe("run-500");
    expect(row.className).toContain("bg-accent-subtle");
  });
});
