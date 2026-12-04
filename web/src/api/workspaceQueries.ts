import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "./client";
import type { components } from "./schema";

/**
 * Typed workspace and cross-run queries. Shapes come from schema.d.ts, which is
 * generated from the committed OpenAPI contract (`npm run gen:api`).
 */

export type WorkspaceResponse = components["schemas"]["WorkspaceResponse"];
export type WorkspaceRunsPage = components["schemas"]["WorkspaceRunsPage"];
export type RunSummary = components["schemas"]["RunSummary"];
export type CompareRunsResponse = components["schemas"]["CompareRunsResponse"];

// The runs page size the Pager and URL offset use. A page never renders more
// than this many rows at once.
export const RUNS_PAGE_SIZE = 50;

// Each request for the complete run list; the API accepts up to 1000.
const ALL_RUNS_PAGE_SIZE = 500;

export function useWorkspace() {
  return useQuery<WorkspaceResponse>({
    queryKey: ["workspace"],
    queryFn: async ({ signal }) => {
      const result = await api.GET("/api/workspace", { signal });
      return unwrap(result);
    },
    retry: false,
    staleTime: 10_000,
    // A running job finishes elsewhere; poll while one is active so the pill
    // and the run list clear themselves.
    refetchInterval: (query) =>
      query.state.data?.active_job_id ? 3_000 : false,
  });
}

export function useWorkspaceRuns(offset = 0, limit = RUNS_PAGE_SIZE) {
  return useQuery<WorkspaceRunsPage>({
    queryKey: ["workspace-runs", offset, limit],
    queryFn: async ({ signal }) => {
      const result = await api.GET("/api/workspace/runs", {
        params: { query: { offset, limit } },
        signal,
      });
      return unwrap(result);
    },
    staleTime: 10_000,
  });
}

/**
 * Every run in the workspace, paged through `/api/workspace/runs` so run
 * pickers and search reach runs beyond the first page.
 */
export function useAllWorkspaceRuns(enabled = true) {
  return useQuery<WorkspaceRunsPage>({
    queryKey: ["workspace-runs", "all"],
    enabled,
    queryFn: async ({ signal }) => {
      const items: RunSummary[] = [];
      for (;;) {
        const result = await api.GET("/api/workspace/runs", {
          params: { query: { offset: items.length, limit: ALL_RUNS_PAGE_SIZE } },
          signal,
        });
        const page = unwrap(result);
        items.push(...page.items);
        if (page.items.length === 0 || items.length >= page.total) {
          return { ...page, items, offset: 0, limit: items.length };
        }
      }
    },
    staleTime: 10_000,
  });
}

export function useSelectWorkspaceRun() {
  const queryClient = useQueryClient();
  return useMutation<WorkspaceResponse, unknown, string>({
    mutationFn: async (runId) => {
      const result = await api.POST("/api/workspace/select", {
        body: { run_id: runId },
      });
      return unwrap(result);
    },
    onSuccess: (workspace) => {
      queryClient.setQueryData(["workspace"], workspace);
      // The active snapshot changed: every workspace-scoped view is stale.
      void queryClient.invalidateQueries();
    },
  });
}

export function useCompareRuns(a: string | null, b: string | null) {
  return useQuery<CompareRunsResponse>({
    queryKey: ["compare-runs", a, b],
    queryFn: async ({ signal }) => {
      if (!a || !b) {
        throw new Error("Two run ids are required");
      }
      const result = await api.GET("/api/compare", {
        params: { query: { a, b } },
        signal,
      });
      return unwrap(result);
    },
    enabled: Boolean(a && b),
  });
}
