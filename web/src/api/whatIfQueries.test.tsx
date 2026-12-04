import React from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useReRank, useStoredLeaderboard } from "./whatIfQueries";
import type { Demand } from "./whatIfQueries";
import { at } from "../test-utils";

describe("whatIfQueries", () => {
  let queryClient: QueryClient;

  beforeEach(() => {
    queryClient = new QueryClient({
      defaultOptions: {
        queries: { retry: false },
        mutations: { retry: false },
      },
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  function wrapper({ children }: { children: React.ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>
        {children}
      </QueryClientProvider>
    );
  }

  it("useStoredLeaderboard fetches /api/leaderboard with limit 1000", async () => {
    const mockLeaderboardResponse = {
      items: [
        {
          config_id: "cfg-1",
          distribution: { latency_s: null, cost_usd: null },
          rank: 1,
          tie_group: 1,
          all_met: true,
          options: {},
          metrics: {},
          musts: [],
        },
      ],
      total: 1,
      offset: 0,
      limit: 1000,
    };

    const fetchStub = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(mockLeaderboardResponse), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    vi.stubGlobal("fetch", fetchStub);

    const { result } = renderHook(() => useStoredLeaderboard(), { wrapper });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data?.items).toHaveLength(1);
    expect(at(result.current.data?.items ?? [], 0).config_id).toBe("cfg-1");

    const calledUrl = at(at(fetchStub.mock.calls, 0), 0).url;
    expect(calledUrl).toContain("/api/leaderboard");
    expect(calledUrl).toContain("limit=1000");
  });

  it("useReRank posts demand to /api/rank and unwraps result", async () => {
    const mockRankResponse = {
      outcome: "RECOMMEND",
      candidate: "cfg-new",
      provisional: false,
      search_provisional: false,
      provisional_reason: null,
      leaderboard: [],
      runner_up: null,
      runs_needed: {},
      race_again: [],
      newly_allowed: [],
      warnings: [],
    };

    const fetchStub = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(mockRankResponse), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    vi.stubGlobal("fetch", fetchStub);

    const { result } = renderHook(() => useReRank(), { wrapper });

    const demand: Demand = { volume_per_month: 10000 };
    result.current.mutate({ demand });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data?.candidate).toBe("cfg-new");
    expect(fetchStub).toHaveBeenCalled();
    const request = at(at(fetchStub.mock.calls, 0), 0);
    expect(request.url).toContain("/api/rank");
    expect(request.method).toBe("POST");
  });
});
