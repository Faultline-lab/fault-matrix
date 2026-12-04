import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "./client";
import type { components } from "./schema";

export type TradeoffResponse = components["schemas"]["TradeoffResponse"];
export type TradeoffItem = components["schemas"]["TradeoffItem"];

export function useTradeoff(x?: string | null, y?: string | null) {
  return useQuery<TradeoffResponse>({
    queryKey: ["tradeoff", x ?? null, y ?? null],
    queryFn: async ({ signal }) => {
      const query: { x?: string; y?: string } = {};
      if (x && x.trim().length > 0) {
        query.x = x.trim();
      }
      if (y && y.trim().length > 0) {
        query.y = y.trim();
      }
      const hasQuery = Object.keys(query).length > 0;

      const result = await api.GET("/api/tradeoff", {
        params: hasQuery ? { query } : undefined,
        signal,
      });
      return unwrap(result);
    },
  });
}
