import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "./client";
import type { components, paths } from "./schema";

export type ConfigDetail = components["schemas"]["ConfigDetail"];
export type RunsPage = components["schemas"]["RunsPage"];
export type RecordView = components["schemas"]["RecordView"];

export function useConfigDetail(configId: string | undefined | null) {
  return useQuery<ConfigDetail>({
    queryKey: ["config", configId],
    queryFn: async ({ signal }) => {
      if (!configId) {
        throw new Error("configId is required");
      }
      const result = await api.GET("/api/config/{config_id}", {
        params: { path: { config_id: configId } },
        signal,
      });
      return unwrap(result);
    },
    enabled: Boolean(configId),
  });
}

export interface UseRunsOptions {
  configId: string | undefined | null;
  scenario?: string | null;
  offset?: number;
  limit?: number;
}

export function useRuns({
  configId,
  scenario,
  offset = 0,
  limit = 50,
}: UseRunsOptions) {
  return useQuery<RunsPage>({
    queryKey: ["runs", configId, scenario ?? null, offset, limit],
    queryFn: async ({ signal }) => {
      if (!configId) {
        throw new Error("configId is required");
      }
      const queryParams: paths["/api/runs"]["get"]["parameters"]["query"] = {
        config_id: configId,
        offset,
        limit,
      };
      if (scenario && scenario.trim().length > 0) {
        queryParams.scenario = scenario.trim();
      }
      const result = await api.GET("/api/runs", {
        params: { query: queryParams },
        signal,
      });
      return unwrap(result);
    },
    enabled: Boolean(configId),
  });
}
