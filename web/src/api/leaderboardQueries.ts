import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api, unwrap } from "./client";
import type { components } from "./schema";

export type LeaderboardItem = components["schemas"]["LeaderboardItem"];
export type LeaderboardPage = components["schemas"]["LeaderboardPage"];

export interface LeaderboardParams {
  sort?: string | null;
  order?: "asc" | "desc" | null;
}

export async function fetchAllLeaderboardPages(
  params: LeaderboardParams,
  signal?: AbortSignal
): Promise<{ items: LeaderboardItem[]; total: number }> {
  const limit = 1000;
  let offset = 0;
  const allItems: LeaderboardItem[] = [];
  let total = 0;

  while (true) {
    const queryParams: {
      sort?: string;
      order?: "asc" | "desc";
      offset: number;
      limit: number;
    } = {
      offset,
      limit,
    };
    if (params.sort) {
      queryParams.sort = params.sort;
    }
    if (params.order) {
      queryParams.order = params.order;
    }

    const res = await api.GET("/api/leaderboard", {
      params: { query: queryParams },
      signal,
    });

    const page = unwrap(res);
    total = page.total;
    const pageItems = page.items ?? [];
    allItems.push(...pageItems);

    if (pageItems.length === 0 || offset + pageItems.length >= total) {
      break;
    }

    offset += limit;
  }

  return {
    items: allItems,
    total,
  };
}

export function useLeaderboard(params: LeaderboardParams) {
  return useQuery({
    queryKey: [
      "leaderboard",
      { sort: params.sort ?? null, order: params.order ?? null },
    ],
    queryFn: ({ signal }) => fetchAllLeaderboardPages(params, signal),
    // Keep the old rows on screen while a new sort loads; rows are never reordered locally.
    placeholderData: keepPreviousData,
  });
}
