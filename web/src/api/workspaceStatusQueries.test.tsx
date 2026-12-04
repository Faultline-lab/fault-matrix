import React from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { renderHook, act, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  useConfirmJob,
  useJobStatus,
  useRunOfflineDemo,
  useWorkspaceStatus,
  type JobStatusResponse,
} from "./workspaceStatusQueries";

function makeJob(overrides: Partial<JobStatusResponse> = {}): JobStatusResponse {
  return {
    job_id: "job-1",
    project: "fault-matrix-demo",
    status: "awaiting_smoke_confirmation",
    stage: "pre_smoke",
    searcher: "racing",
    started_utc: "2026-12-03T12:00:00Z",
    finished_utc: null,
    round: 0,
    total_rounds: 4,
    configs_total: 12,
    configs_alive: 12,
    runs_completed: 0,
    runs_total_estimate: 120,
    runs_cached: 0,
    spent_usd: 0,
    pre_smoke: {
      smoke_runs: 12,
      worst_case_race_runs: 120,
      confirmation_runs: 20,
      agent_mode: "command",
      may_be_paid: false,
      budget_usd: null,
    },
    smoke: null,
    result_run_id: null,
    outcome: null,
    error: null,
    events: [],
    ...overrides,
  };
}

describe("workspaceStatusQueries", () => {
  let queryClient: QueryClient;

  beforeEach(() => {
    queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  function wrapper({ children }: { children: React.ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
  }

  it("useRunOfflineDemo invalidates ['workspace-status'] after creating demo and starting job", async () => {
    let workspaceFetches = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/workspace") && method === "GET") {
        workspaceFetches += 1;
        return new Response(
          JSON.stringify({
            workspace_name: "ws",
            active_run_id: null,
            active_project: null,
            has_results: false,
            write_enabled: true,
            active_job_id: workspaceFetches > 1 ? "job-1" : null,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.endsWith("/api/workspace/demo") && method === "POST") {
        return new Response(
          JSON.stringify({
            project: "fault-matrix-demo",
            yaml_text: "name: demo\n",
            valid: true,
            checks: [],
            plan: null,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.endsWith("/api/jobs") && method === "POST") {
        return new Response(JSON.stringify(makeJob({ status: "smoke", stage: "smoke" })), {
          status: 202,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const { result: wsHook } = renderHook(() => useWorkspaceStatus(), { wrapper });
    await waitFor(() => expect(wsHook.current.data?.active_job_id).toBeNull());

    const { result: demoHook } = renderHook(() => useRunOfflineDemo(), { wrapper });
    await act(async () => {
      await demoHook.current.mutateAsync({});
    });

    await waitFor(() => expect(wsHook.current.data?.active_job_id).toBe("job-1"));
    expect(workspaceFetches).toBeGreaterThanOrEqual(2);

    const postPaths = fetchMock.mock.calls
      .filter(([, init]) => (init?.method ?? "GET").toUpperCase() === "POST")
      .map(([input]) => new URL(String(input), "http://127.0.0.1").pathname);
    expect(postPaths).toEqual(["/api/workspace/demo", "/api/jobs"]);
  });

  it("useConfirmJob updates ['workspace-job', jobId] from awaiting_smoke_confirmation to smoke and awaiting_confirmation to searching", async () => {
    const initialJob = makeJob({ status: "awaiting_smoke_confirmation", stage: "pre_smoke" });
    queryClient.setQueryData(["workspace-job", "job-1"], initialJob);

    let confirmCount = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/jobs/job-1/confirm") && method === "POST") {
        confirmCount += 1;
        const nextJob =
          confirmCount === 1
            ? makeJob({ status: "smoke", stage: "smoke" })
            : makeJob({ status: "searching", stage: "race" });
        return new Response(JSON.stringify(nextJob), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.endsWith("/api/jobs/job-1") && method === "GET") {
        return new Response(JSON.stringify(initialJob), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const { result: jobHook } = renderHook(() => useJobStatus("job-1"), { wrapper });
    expect(jobHook.current.data?.status).toBe("awaiting_smoke_confirmation");

    const { result: confirmHook } = renderHook(() => useConfirmJob(), { wrapper });
    await act(async () => {
      await confirmHook.current.mutateAsync({ jobId: "job-1", confirm: true });
    });

    await waitFor(() => expect(jobHook.current.data?.status).toBe("smoke"));

    act(() => {
      queryClient.setQueryData(
        ["workspace-job", "job-1"],
        makeJob({ status: "awaiting_confirmation", stage: "awaiting_confirmation" })
      );
    });
    await waitFor(() => expect(jobHook.current.data?.status).toBe("awaiting_confirmation"));

    await act(async () => {
      await confirmHook.current.mutateAsync({ jobId: "job-1", confirm: true });
    });
    await waitFor(() => expect(jobHook.current.data?.status).toBe("searching"));
  });

  it("useJobStatus invalidates result queries once when polling transitions to completed", async () => {
    queryClient.setQueryData(["workspace-job", "job-done"], makeJob({ job_id: "job-done", status: "searching", stage: "race" }));
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");

    const fetchMock = vi.fn(async () =>
      new Response(
        JSON.stringify(makeJob({ job_id: "job-done", status: "completed", stage: "completed" })),
        { status: 200, headers: { "Content-Type": "application/json" } }
      )
    );
    vi.stubGlobal("fetch", fetchMock);

    const { result } = renderHook(() => useJobStatus("job-done"), { wrapper });
    await waitFor(() => expect(result.current.data?.status).toBe("completed"));

    const invalidatedKeys = invalidateSpy.mock.calls.map((c) => JSON.stringify(c[0]?.queryKey));
    expect(invalidatedKeys).toContain(JSON.stringify(["workspace-status"]));
    expect(invalidatedKeys).toContain(JSON.stringify(["results"]));
    expect(invalidatedKeys).toContain(JSON.stringify(["status"]));
    expect(invalidatedKeys).toContain(JSON.stringify(["stored-leaderboard"]));

    invalidateSpy.mockClear();
    await act(async () => {
      await result.current.refetch();
    });
    expect(invalidateSpy).not.toHaveBeenCalled();
  });

  it("useConfirmJob cancels in-flight job polls so a stale response cannot overwrite confirmation", async () => {
    let resolveStaleGet!: (res: Response) => void;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/jobs/job-race") && method === "GET") {
        return await new Promise<Response>((resolve) => {
          resolveStaleGet = resolve;
        });
      }
      if (url.endsWith("/api/jobs/job-race/confirm") && method === "POST") {
        return new Response(
          JSON.stringify(makeJob({ job_id: "job-race", status: "searching", stage: "race" })),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const { result: jobHook } = renderHook(() => useJobStatus("job-race"), { wrapper });
    await waitFor(() => expect(resolveStaleGet).toBeTypeOf("function"));

    const { result: confirmHook } = renderHook(() => useConfirmJob(), { wrapper });
    await act(async () => {
      await confirmHook.current.mutateAsync({ jobId: "job-race", confirm: true });
    });
    await waitFor(() => expect(jobHook.current.data?.status).toBe("searching"));

    await act(async () => {
      resolveStaleGet(
        new Response(
          JSON.stringify(
            makeJob({
              job_id: "job-race",
              status: "awaiting_confirmation",
              stage: "awaiting_confirmation",
            })
          ),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      );
      await Promise.resolve();
    });

    expect(jobHook.current.data?.status).toBe("searching");
  });
});
