import { useMutation, useQuery } from "@tanstack/react-query";
import { api, unwrap } from "./client";
import { fetchAllLeaderboardPages } from "./leaderboardQueries";
import type { components } from "./schema";

export type Demand = components["schemas"]["Demand"];
export type RankResponse = components["schemas"]["RankResponse"];
export type LeaderboardPage = components["schemas"]["LeaderboardPage"];
export type LeaderboardItem = components["schemas"]["LeaderboardItem"];

export function useReRank() {
  return useMutation<RankResponse, unknown, { demand: Demand; signal?: AbortSignal }>({
    mutationFn: async ({ demand, signal }) => {
      const result = await api.POST("/api/rank", {
        body: demand,
        signal,
      });
      return unwrap(result);
    },
  });
}

export function useStoredLeaderboard() {
  return useQuery<LeaderboardPage>({
    queryKey: ["stored-leaderboard"],
    queryFn: async ({ signal }) => {
      const all = await fetchAllLeaderboardPages({}, signal);
      return { items: all.items, total: all.total, offset: 0, limit: 1000 };
    },
    staleTime: 60_000,
  });
}
