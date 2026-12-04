import { QueryClient, useQuery } from "@tanstack/react-query";
import { api, unwrap, ApiError } from "./client";
import type { components } from "./schema";

export type StatusResponse = components["schemas"]["StatusResponse"];
export type ResultsResponse = components["schemas"]["ResultsResponse"];

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        refetchOnWindowFocus: false,
        retry: (failureCount, error) => {
          if (error instanceof ApiError && error.status >= 400 && error.status < 500) {
            return false;
          }
          return failureCount < 3;
        },
      },
    },
  });
}

export function useStatus() {
  return useQuery<StatusResponse>({
    queryKey: ["status"],
    queryFn: async ({ signal }) => {
      const result = await api.GET("/api/status", { signal });
      return unwrap(result);
    },
    refetchInterval: 10_000,
    refetchOnWindowFocus: true,
    refetchIntervalInBackground: false,
  });
}

export function useResults() {
  return useQuery<ResultsResponse>({
    queryKey: ["results"],
    queryFn: async ({ signal }) => {
      const result = await api.GET("/api/results", { signal });
      return unwrap(result);
    },
  });
}
