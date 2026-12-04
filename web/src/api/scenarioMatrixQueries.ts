import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "./client";
import type { components, paths } from "./schema";

export type ScenarioMatrixPage = components["schemas"]["ScenarioMatrixPage"];
export type ScenarioMatrixRow = components["schemas"]["ScenarioMatrixRow"];
export type ScenarioMatrixCell = components["schemas"]["ScenarioMatrixCell"];
export type MatrixPhase = NonNullable<
  paths["/api/scenario-matrix"]["get"]["parameters"]["query"]
>["phase"];

export interface UseScenarioMatrixOptions {
  phase: MatrixPhase;
  offset?: number;
  limit?: number;
}

/**
 * GET /api/scenario-matrix: outcome counts per configuration and scenario for
 * one phase. Configurations arrive in the leaderboard's default order and the
 * server pages them; the browser never groups or counts runs itself.
 */
export function useScenarioMatrix({
  phase,
  offset = 0,
  limit = 25,
}: UseScenarioMatrixOptions) {
  return useQuery<ScenarioMatrixPage>({
    queryKey: ["scenario-matrix", phase, offset, limit],
    queryFn: async ({ signal }) => {
      const result = await api.GET("/api/scenario-matrix", {
        params: { query: { phase, offset, limit } },
        signal,
      });
      return unwrap(result);
    },
  });
}
