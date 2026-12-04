import { useQuery, useQueries } from "@tanstack/react-query";
import { api, unwrap } from "./client";
import type { components, paths } from "./schema";

export type SearchLogPage = components["schemas"]["SearchLogPage"];
export type SearchLogItem = components["schemas"]["SearchLogItem"];
export type SearchLogStatus = NonNullable<SearchLogItem["status"]>;

// Keyed by the schema enum: a value added to or removed from the contract fails tsc here.
const SEARCH_LOG_STATUS_SET: Record<SearchLogStatus, true> = {
  survived: true,
  stopped: true,
  incompatible: true,
  "failed must": true,
  "lost to leader": true,
  "budget-cut": true,
  not_run: true,
  finalist: true,
  "fact must": true,
  excluded: true,
  proposed: true,
  "never proposed": true,
};

export const SEARCH_LOG_STATUSES = Object.keys(
  SEARCH_LOG_STATUS_SET
) as readonly SearchLogStatus[];

export interface UseSearchLogOptions {
  status?: SearchLogStatus | null;
  offset?: number;
  limit?: number;
}

export function useSearchLog({
  status,
  offset = 0,
  limit = 100,
}: UseSearchLogOptions = {}) {
  return useQuery<SearchLogPage>({
    queryKey: ["search-log", status ?? null, offset, limit],
    queryFn: async ({ signal }) => {
      const queryParams: paths["/api/search-log"]["get"]["parameters"]["query"] = {
        offset,
        limit,
      };
      if (status) {
        queryParams.status = status;
      }
      const result = await api.GET("/api/search-log", {
        params: { query: queryParams },
        signal,
      });
      return unwrap(result);
    },
  });
}

export function useSearchLogCounts(): Record<SearchLogStatus, number | undefined> {
  const queryResults = useQueries({
    queries: SEARCH_LOG_STATUSES.map((status) => ({
      queryKey: ["search-log-count", status],
      queryFn: async ({ signal }: { signal: AbortSignal }) => {
        const result = await api.GET("/api/search-log", {
          params: { query: { status, limit: 1 } },
          signal,
        });
        return unwrap(result);
      },
      staleTime: 30_000,
    })),
  });

  const counts: Partial<Record<SearchLogStatus, number>> = {};
  SEARCH_LOG_STATUSES.forEach((status, index) => {
    const q = queryResults[index];
    if (q && q.isSuccess && q.data && typeof q.data.total === "number") {
      counts[status] = q.data.total;
    } else {
      counts[status] = undefined;
    }
  });

  return counts as Record<SearchLogStatus, number | undefined>;
}
