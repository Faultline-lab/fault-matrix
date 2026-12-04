import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router";
import { RunsHistoryView } from "./RunsHistoryView";
import type { RunSummary, WorkspaceResponse } from "../api/workspaceQueries";

const RUNS: RunSummary[] = [
  {
    run_id: "run-1",
    project: "my-demo",
    name: "SIMULATED refund agent demo",
    is_latest: true,
    is_active: true,
    created_utc: "2026-12-03T12:00:00+00:00",
    outcome: "RECOMMEND",
    verdict: "SHIP",
    recommended_setup: "model=lumen-3-mini prompt=careful rules=strict",
    config_id: "cfg-001",
    configurations: 12,
    runs_started: 180,
    provisional: false,
    sha256: "a1b2c3d4e5f60718aaaa",
  },
  {
    run_id: "run-2",
    project: "billing",
    name: "Billing policy check",
    is_latest: false,
    is_active: false,
    created_utc: "2026-12-02T09:30:00+00:00",
    outcome: "UNDECIDED",
    verdict: "REVIEW",
    recommended_setup: "model=lumen-3 prompt=terse",
    config_id: "cfg-002",
    configurations: 8,
    runs_started: 96,
    provisional: false,
    sha256: "b1b2c3d4e5f60718aaaa",
  },
  {
    run_id: "run-3",
    project: ".",
    name: "Root workspace run",
    is_latest: false,
    is_active: false,
    created_utc: "2026-12-01T08:00:00+00:00",
    outcome: "NONE",
    verdict: null,
    recommended_setup: null,
    config_id: null,
    configurations: 4,
    runs_started: 32,
    provisional: true,
    sha256: "c1b2c3d4e5f60718aaaa",
  },
];

function pageRun(index: number): RunSummary {
  return {
    ...RUNS[0]!,
    run_id: `page-run-${index}`,
    name: `Run ${index}`,
    sha256: `${index}`.padStart(16, "0"),
  };
}

describe("RunsHistoryView", () => {
  let queryClient: QueryClient;
  let activeId: string | null;

  beforeEach(() => {
    queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    activeId = "run-1";
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  function json(data: unknown, status = 200): Response {
    return new Response(JSON.stringify(data), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  }

  function workspace(): WorkspaceResponse {
    return {
      workspace_name: "launch",
      active_run_id: activeId,
      active_project: "my-demo",
      has_results: activeId !== null,
      write_enabled: true,
      active_job_id: null,
    };
  }

  function stubFetch(writeEnabled = true, runs: RunSummary[] = RUNS) {
    const calls: Array<{ path: string; method: string; body: string | null; search: string }> = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request = input instanceof Request ? input : null;
      const raw = request
        ? request.url
        : typeof input === "string"
          ? input
          : input.toString();
      const url = new URL(raw, "http://127.0.0.1");
      const method = (request?.method ?? init?.method ?? "GET").toUpperCase();
      const body = request
        ? await request.clone().text()
        : typeof init?.body === "string"
          ? init.body
          : null;
      calls.push({ path: url.pathname, method, body, search: url.search });
      if (url.pathname === "/api/workspace") {
        return json({ ...workspace(), write_enabled: writeEnabled });
      }
      if (url.pathname === "/api/workspace/runs") {
        const offset = Number(url.searchParams.get("offset") ?? "0");
        const limit = Number(url.searchParams.get("limit") ?? "50");
        return json({
          items: runs
            .slice(offset, offset + limit)
            .map((run) => ({ ...run, is_active: run.run_id === activeId })),
          total: runs.length,
          offset,
          limit,
        });
      }
      if (url.pathname === "/api/workspace/select" && method === "POST") {
        const parsed = JSON.parse(body ?? "{}") as { run_id?: string };
        activeId = parsed.run_id ?? null;
        return json(workspace());
      }
      return json({ error: { code: "not_found", message: "Not found." } }, 404);
    });
    vi.stubGlobal("fetch", fetchMock);
    return calls;
  }

  function renderView(initialEntry = "/runs") {
    const router = createMemoryRouter(
      [{ path: "/runs", element: <RunsHistoryView /> }],
      { initialEntries: [initialEntry] }
    );
    return {
      router,
      ...render(
        <QueryClientProvider client={queryClient}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      ),
    };
  }

  it("lists every workspace run with project, timestamp, outcome, verdict, setup and the active badge", async () => {
    stubFetch();
    renderView();

    expect(
      await screen.findByRole("heading", { level: 1, name: "Runs" })
    ).toBeDefined();
    expect(document.title).toBe("Runs - Fault-Matrix");

    const rows = await screen.findAllByRole("row");
    // Header row plus one per run.
    expect(rows.length).toBe(RUNS.length + 1);

    const activeRow = screen.getByText("SIMULATED refund agent demo").closest("tr")!;
    expect(within(activeRow).getByText("my-demo")).toBeDefined();
    expect(within(activeRow).getByText("Dec 3, 2026, 12:00:00 PM UTC")).toBeDefined();
    expect(within(activeRow).getByText("RECOMMEND")).toBeDefined();
    expect(within(activeRow).getByText("SHIP")).toBeDefined();
    expect(
      within(activeRow).getByText("model=lumen-3-mini prompt=careful rules=strict")
    ).toBeDefined();
    expect(within(activeRow).getByText("Active")).toBeDefined();

    const billingRow = screen.getByText("Billing policy check").closest("tr")!;
    expect(within(billingRow).getByText("billing")).toBeDefined();
    expect(within(billingRow).getByText("UNDECIDED")).toBeDefined();
    expect(within(billingRow).getByText("REVIEW")).toBeDefined();
    expect(within(billingRow).queryByText("Active")).toBeNull();

    const rootRow = screen.getByText("Root workspace run").closest("tr")!;
    expect(within(rootRow).getAllByText("unknown").length).toBeGreaterThan(0);
  });

  it("opens a run with POST /api/workspace/select and refreshes the workspace queries", async () => {
    const calls = stubFetch();
    renderView();

    const billingRow = (await screen.findByText("Billing policy check")).closest("tr")!;
    fireEvent.click(
      within(billingRow).getByRole("button", {
        name: "Open Billing policy check",
      })
    );

    await waitFor(() =>
      expect(within(billingRow).getByText("Active")).toBeDefined()
    );

    const select = calls.filter(
      (call) => call.path === "/api/workspace/select" && call.method === "POST"
    );
    expect(select.length).toBe(1);
    expect(JSON.parse(select[0]!.body ?? "{}")).toEqual({ run_id: "run-2" });

    // The list is refetched, not just the button state changed locally.
    await waitFor(() =>
      expect(calls.filter((call) => call.path === "/api/workspace/runs").length).toBeGreaterThan(1)
    );
  });

  it("links two selected runs to /compare?a=&b=", async () => {
    stubFetch();
    const { router } = renderView();

    await screen.findByText("SIMULATED refund agent demo");
    const checkboxes = screen.getAllByRole("checkbox");
    expect(checkboxes.length).toBe(RUNS.length);

    fireEvent.click(checkboxes[0]!);
    fireEvent.click(checkboxes[2]!);

    const link = screen.getByRole("link", { name: "Compare selected" });
    expect(link.getAttribute("href")).toBe("/compare?a=run-1&b=run-3");

    fireEvent.click(link);
    await waitFor(() =>
      expect(router.state.location.pathname).toBe("/compare")
    );
    expect(router.state.location.search).toBe("?a=run-1&b=run-3");
  });

  it("disables Open when the server rejects writes", async () => {
    stubFetch(false);
    renderView();

    const billingRow = (await screen.findByText("Billing policy check")).closest("tr")!;
    const button = within(billingRow).getByRole("button", {
      name: "Open Billing policy check",
    }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    expect(button.getAttribute("title")).toContain("disabled on this host");
  });

  it("reads the page offset from the URL", async () => {
    const runs = Array.from({ length: 60 }, (_, index) => pageRun(index));
    const calls = stubFetch(true, runs);
    renderView("/runs?offset=50");

    expect(await screen.findByText("Run 50")).toBeDefined();
    const runCall = calls.find((call) => call.path === "/api/workspace/runs");
    expect(runCall?.search).toContain("offset=50");
    expect(runCall?.search).toContain("limit=50");
  });

  it("renders 50 rows per page instead of every run", async () => {
    const runs = Array.from({ length: 51 }, (_, index) => pageRun(index));
    const calls = stubFetch(true, runs);
    renderView();

    expect(await screen.findByText("Run 0")).toBeDefined();
    expect(screen.getAllByRole("row")).toHaveLength(51);
    expect(screen.getByText("Rows 1 to 50 of 51")).toBeDefined();
    expect(screen.queryByText("Run 50")).toBeNull();
    const runCall = calls.find((call) => call.path === "/api/workspace/runs");
    expect(runCall?.search).toContain("limit=50");
  });

  it("clamps an out-of-range offset to the last page", async () => {
    const runs = Array.from({ length: 60 }, (_, index) => pageRun(index));
    const calls = stubFetch(true, runs);
    const { router } = renderView("/runs?offset=500");

    expect(await screen.findByText("Run 50")).toBeDefined();
    await waitFor(() => expect(router.state.location.search).toBe("?offset=50"));
    expect(screen.queryByText("No runs in this workspace yet.")).toBeNull();
    expect(
      calls.some(
        (call) =>
          call.path === "/api/workspace/runs" && call.search.includes("offset=50")
      )
    ).toBe(true);
  });

  it("jumps to the page containing a linked run and highlights it", async () => {
    const runs = Array.from({ length: 120 }, (_, index) => pageRun(index));
    const calls = stubFetch(true, runs);
    const { router } = renderView("/runs?run=page-run-75");

    expect(await screen.findByText("Run 75")).toBeDefined();
    await waitFor(() =>
      expect(router.state.location.search).toBe("?run=page-run-75&offset=50")
    );
    const row = screen.getByText("Run 75").closest("tr")!;
    expect(row.className).toContain("bg-accent-subtle");
    expect(
      calls.some(
        (call) =>
          call.path === "/api/workspace/runs" && call.search.includes("limit=500")
      )
    ).toBe(true);
  });

  it("renders an empty state when the workspace has no runs", async () => {    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const raw =
          typeof input === "string"
            ? input
            : input instanceof URL
              ? input.toString()
              : input.url;
        const path = new URL(raw, "http://127.0.0.1").pathname;
        if (path === "/api/workspace") return json(workspace());
        if (path === "/api/workspace/runs") {
          return json({ items: [], total: 0, offset: 0, limit: 500 });
        }
        return json({ error: { code: "not_found", message: "Not found." } }, 404);
      })
    );

    renderView();
    expect(await screen.findByText("No runs in this workspace yet.")).toBeDefined();
  });
});
