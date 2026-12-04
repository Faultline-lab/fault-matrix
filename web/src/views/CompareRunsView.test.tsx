import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router";
import { CompareRunsView } from "./CompareRunsView";
import type { CompareRunsResponse, RunSummary } from "../api/workspaceQueries";

const RUNS: RunSummary[] = [
  {
    run_id: "run-a",
    project: "my-demo",
    name: "Refund agent v1",
    is_latest: false,
    is_active: true,
    created_utc: "2026-12-03T12:00:00+00:00",
    outcome: "RECOMMEND",
    verdict: "SHIP",
    recommended_setup: "model=lumen-3-mini prompt=careful",
    config_id: "cfg-1",
    configurations: 12,
    runs_started: 180,
    provisional: false,
    sha256: "a1b2c3d4e5f60718aaaa",
  },
  {
    run_id: "run-b",
    project: "my-demo",
    name: "Refund agent v2",
    is_latest: true,
    is_active: false,
    created_utc: "2026-12-04T12:00:00+00:00",
    outcome: "RECOMMEND",
    verdict: "REVIEW",
    recommended_setup: "model=lumen-3 prompt=strict",
    config_id: "cfg-1",
    configurations: 12,
    runs_started: 180,
    provisional: false,
    sha256: "b1b2c3d4e5f60718aaaa",
  },
  {
    run_id: "run-c",
    project: "billing",
    name: "Billing v1",
    is_latest: true,
    is_active: false,
    created_utc: "2026-12-01T08:00:00+00:00",
    outcome: "UNDECIDED",
    verdict: null,
    recommended_setup: null,
    config_id: null,
    configurations: 4,
    runs_started: 32,
    provisional: false,
    sha256: "c1b2c3d4e5f60718aaaa",
  },
];

const COMPARE: CompareRunsResponse = {
  run_a: RUNS[0]!,
  run_b: RUNS[1]!,
  summary_a: {
    config_id: "cfg-1",
    options: { model: "lumen-3-mini", prompt: "careful" },
    metrics: { correctness: 0.94 },
  },
  summary_b: {
    config_id: "cfg-1",
    options: { model: "lumen-3", prompt: "strict" },
    metrics: { correctness: 0.97 },
  },
  metric_deltas: [
    {
      metric: "correctness",
      direction: "higher",
      value_a: 0.94,
      value_b: 0.97,
      delta: 0.03,
      improved: true,
    },
    {
      metric: "violation_rate",
      direction: "lower",
      value_a: 0.02,
      value_b: 0.01,
      delta: -0.01,
      improved: true,
    },
    {
      metric: "latency_mean_s",
      direction: "lower",
      value_a: 0.42,
      value_b: 0.5,
      delta: 0.08,
      improved: false,
    },
    {
      metric: "monthly_cost_usd",
      direction: "lower",
      value_a: 12.5,
      value_b: null,
      delta: null,
      improved: null,
    },
  ],
  shared_configs: [
    {
      config_id: "cfg-1",
      options: { model: "lumen-3-mini", prompt: "careful" },
      rank_a: 1,
      rank_b: 2,
      all_met_a: true,
      all_met_b: false,
      correctness_a: 0.94,
      correctness_b: 0.91,
      violation_rate_a: 0,
      violation_rate_b: 0.01,
      monthly_cost_usd_a: 12.5,
      monthly_cost_usd_b: 12.5,
      net_value_per_month_a: 4650,
      net_value_per_month_b: 4400,
    },
  ],
  scenario_changes: {
    total_shared: 64,
    improved: 1,
    regressed: 1,
    unchanged: 62,
    items: [
      {
        scenario: "<img src=x onerror=alert(1)>",
        status_a: "pass",
        status_b: "violation",
        change: "regressed",
        checks_a: [],
        checks_b: ["<script>alert(1)</script>"],
      },
      {
        scenario: "refund-04",
        status_a: "fail",
        status_b: "pass",
        change: "improved",
        checks_a: ["expected_match"],
        checks_b: [],
      },
    ],
  },
};

function runFixture(index: number): RunSummary {
  return {
    run_id: `run-${index}`,
    project: "my-demo",
    name: index === 500 ? "Archived far run" : `Run ${index}`,
    is_latest: false,
    is_active: false,
    created_utc: "2026-12-01T08:00:00+00:00",
    outcome: "NONE",
    verdict: null,
    recommended_setup: null,
    config_id: null,
    configurations: 1,
    runs_started: 1,
    provisional: false,
    sha256: `${index}`.padStart(16, "0"),
  };
}

describe("CompareRunsView", () => {
  let queryClient: QueryClient;

  beforeEach(() => {
    queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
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

  function stubFetch() {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const raw =
        typeof input === "string"
          ? input
          : input instanceof URL
            ? input.toString()
            : input.url;
      const url = new URL(raw, "http://127.0.0.1");
      if (url.pathname === "/api/workspace/runs") {
        return json({ items: RUNS, total: RUNS.length, offset: 0, limit: 500 });
      }
      if (url.pathname === "/api/compare") {
        return json(COMPARE);
      }
      return json({ error: { code: "not_found", message: "Not found." } }, 404);
    });
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }

  function renderView(initialEntry: string) {
    const router = createMemoryRouter(
      [{ path: "/compare", element: <CompareRunsView /> }],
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

  it("shows metric deltas, shared configurations and plain-text scenario changes", async () => {
    stubFetch();
    const { container } = renderView("/compare?a=run-a&b=run-b");

    expect(
      await screen.findByRole("heading", { level: 1, name: "Compare runs" })
    ).toBeDefined();
    expect(document.title).toBe("Compare runs - Fault-Matrix");

    // Metric delta cards with formatted values and improvement direction.
    expect(await screen.findByText("Correctness")).toBeDefined();
    expect(screen.getAllByText("94.0%").length).toBeGreaterThan(0);
    expect(screen.getAllByText("97.0%").length).toBeGreaterThan(0);
    expect(screen.getAllByText(/^\+3\.0 pp$/).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Improved").length).toBeGreaterThan(0);

    const latencyCard = screen.getByText("Mean latency").closest("li")!;
    expect(within(latencyCard).getByText("Regressed")).toBeDefined();

    const unknownCard = screen.getByText("Monthly cost").closest("li")!;
    expect(within(unknownCard).getAllByText("unknown").length).toBeGreaterThan(0);

    // Shared configurations table: one row per shared config.
    const table = screen.getByRole("table", { name: "Shared configurations" });
    const row = within(table).getByText(/lumen-3-mini/).closest("tr")!;
    expect(within(row).getByText("1")).toBeDefined();
    expect(within(row).getByText("2")).toBeDefined();
    expect(within(row).getByText("91.0%")).toBeDefined();
    expect(within(row).getByText("$4,650.00")).toBeDefined();
    expect(within(row).getByText("$4,400.00")).toBeDefined();

    // Changed scenarios: counts, order (regressed first), plain text only.
    expect(screen.getByText("64 shared scenarios")).toBeDefined();
    const items = screen.getAllByRole("listitem");
    const scenarioTexts = items.map((item) => item.textContent ?? "");
    const regressedIndex = scenarioTexts.findIndex((text) =>
      text.includes("pass to violation")
    );
    const improvedIndex = scenarioTexts.findIndex((text) =>
      text.includes("fail to pass")
    );
    expect(regressedIndex).toBeGreaterThanOrEqual(0);
    expect(improvedIndex).toBeGreaterThan(regressedIndex);

    expect(screen.getByText("<img src=x onerror=alert(1)>")).toBeDefined();
    expect(screen.getByText("<script>alert(1)</script>")).toBeDefined();
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
  });

  it("changes the compared runs through the selectors and the URL", async () => {
    stubFetch();
    const { router } = renderView("/compare?a=run-a&b=run-b");

    await screen.findByText("Correctness");
    fireEvent.change(screen.getByLabelText("Run A (baseline)"), {
      target: { value: "run-c" },
    });

    await waitFor(() =>
      expect(router.state.location.search).toBe("?a=run-c&b=run-b")
    );
  });

  it("asks for two runs when the address has no selection", async () => {
    stubFetch();
    renderView("/compare");

    expect(await screen.findByText("Select two runs to compare.")).toBeDefined();
    expect(await screen.findByLabelText("Run A (baseline)")).toBeDefined();
    expect(screen.getByLabelText("Run B (comparison)")).toBeDefined();
  });

  it("keeps a deep-linked run that falls beyond the rendered option cap", async () => {
    const runs = Array.from({ length: 120 }, (_, index) => runFixture(index));
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const raw =
          typeof input === "string"
            ? input
            : input instanceof URL
              ? input.toString()
              : input.url;
        const url = new URL(raw, "http://127.0.0.1");
        if (url.pathname === "/api/workspace/runs") {
          return json({ items: runs, total: runs.length, offset: 0, limit: 500 });
        }
        return json({ error: { code: "not_found", message: "Not found." } }, 404);
      })
    );

    renderView("/compare?a=run-100");
    const select = (await screen.findByLabelText(
      "Run A (baseline)"
    )) as HTMLSelectElement;

    await waitFor(() => expect(select.value).toBe("run-100"));
    expect(
      within(select).getByRole("option", { name: /Run 100/ })
    ).toBeDefined();
    // The cap still applies to the rest of the list.
    expect(select.options.length).toBeLessThanOrEqual(51);
  });

  it("finds and selects a run beyond the first page", async () => {
    const runs = Array.from({ length: 501 }, (_, index) => runFixture(index));
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const raw =
        typeof input === "string"
          ? input
          : input instanceof URL
            ? input.toString()
            : input.url;
      const url = new URL(raw, "http://127.0.0.1");
      if (url.pathname === "/api/workspace/runs") {
        const offset = Number(url.searchParams.get("offset") ?? "0");
        const limit = Number(url.searchParams.get("limit") ?? "500");
        return json({
          items: runs.slice(offset, offset + limit),
          total: runs.length,
          offset,
          limit,
        });
      }
      return json({ error: { code: "not_found", message: "Not found." } }, 404);
    });
    vi.stubGlobal("fetch", fetchMock);
    const { router } = renderView("/compare");

    fireEvent.change(await screen.findByLabelText("Filter runs A"), {
      target: { value: "Archived far run" },
    });
    fireEvent.change(screen.getByLabelText("Run A (baseline)"), {
      target: { value: "run-500" },
    });

    await waitFor(() => expect(router.state.location.search).toBe("?a=run-500"));
    expect(
      fetchMock.mock.calls.some(([input]) =>
        (input instanceof Request ? input.url : String(input)).includes("offset=500")
      )
    ).toBe(true);
  });
});
