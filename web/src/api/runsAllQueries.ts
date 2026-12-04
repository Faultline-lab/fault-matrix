import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "./client";
import type { components } from "./schema";

export type RecordView = components["schemas"]["RecordView"];

/**
 * Every run of one configuration: the API's pages fetched in order until its
 * total. A configuration has at most scenarios x seeds runs, so this is a
 * handful of pages; the outcome grid must never read an unloaded run as an
 * absent one.
 */
export async function fetchAllRuns(
  configId: string,
  signal?: AbortSignal
): Promise<{ items: RecordView[]; total: number }> {
  const limit = 1000;
  const items: RecordView[] = [];
  let total = 0;

  for (let offset = 0; ; offset += limit) {
    const result = await api.GET("/api/runs", {
      params: { query: { config_id: configId, offset, limit } },
      signal,
    });
    const page = unwrap(result);
    total = page.total;
    items.push(...page.items);
    if (items.length >= total || page.items.length === 0) break;
  }

  // A short list must never pass for a complete one: the grid would read the
  // missing runs as "not run".
  if (items.length < total) {
    throw new Error(
      `The API returned ${items.length} of ${total} runs for this configuration.`
    );
  }

  return { items, total };
}

export function useAllRuns(configId: string | undefined | null) {
  return useQuery({
    queryKey: ["runs-all", configId ?? null],
    queryFn: ({ signal }) => {
      if (!configId) {
        throw new Error("configId is required");
      }
      return fetchAllRuns(configId, signal);
    },
    enabled: Boolean(configId),
  });
}
