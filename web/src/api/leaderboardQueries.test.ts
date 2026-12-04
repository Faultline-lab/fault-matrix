import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import {
  fetchAllLeaderboardPages,
  type LeaderboardItem,
} from "./leaderboardQueries";
import { testDistribution } from "../test-utils";

function makeItem(rank: number, id: string): LeaderboardItem {
  return {
    rank,
    config_id: id,
    tie_group: 1,
    all_met: true,
    distribution: testDistribution(),
    options: { model: "m1" },
    metrics: {},
    musts: [],
  };
}

describe("leaderboardQueries", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("fetches and concatenates all pages in order when multiple pages exist (mock 2 pages)", async () => {
    const page1Items = [makeItem(1, "cfg-1"), makeItem(2, "cfg-2")];
    const page2Items = [makeItem(3, "cfg-3")];

    const requestedUrls: string[] = [];

    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((req: Request | string) => {
        const urlStr = typeof req === "string" ? req : req.url;
        requestedUrls.push(urlStr);
        const url = new URL(urlStr, "http://localhost");
        const offset = Number(url.searchParams.get("offset") ?? "0");

        if (offset === 0) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: page1Items,
                total: 3,
                offset: 0,
                limit: 1000,
              }),
              { status: 200, headers: { "Content-Type": "application/json" } }
            )
          );
        }

        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: page2Items,
              total: 3,
              offset: 1000,
              limit: 1000,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      })
    );

    const result = await fetchAllLeaderboardPages({});

    expect(result.total).toBe(3);
    expect(result.items).toHaveLength(3);
    expect(result.items.map((i) => i.config_id)).toEqual(["cfg-1", "cfg-2", "cfg-3"]);

    // Verify pagination calls
    expect(requestedUrls).toHaveLength(2);
    expect(requestedUrls[0]).toContain("offset=0");
    expect(requestedUrls[0]).toContain("limit=1000");
    expect(requestedUrls[1]).toContain("offset=1000");
    expect(requestedUrls[1]).toContain("limit=1000");
  });

  it("fetches a single page when all items fit in the first page", async () => {
    const pageItems = [makeItem(1, "cfg-1"), makeItem(2, "cfg-2")];
    const requestedUrls: string[] = [];

    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((req: Request | string) => {
        const urlStr = typeof req === "string" ? req : req.url;
        requestedUrls.push(urlStr);
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: pageItems,
              total: 2,
              offset: 0,
              limit: 1000,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      })
    );

    const result = await fetchAllLeaderboardPages({});
    expect(result.total).toBe(2);
    expect(result.items).toHaveLength(2);
    expect(requestedUrls).toHaveLength(1);
  });

  it("passes sort and order query parameters when provided", async () => {
    let capturedUrl = "";

    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((req: Request | string) => {
        capturedUrl = typeof req === "string" ? req : req.url;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [],
              total: 0,
              offset: 0,
              limit: 1000,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      })
    );

    await fetchAllLeaderboardPages({ sort: "latency_mean_s", order: "asc" });

    expect(capturedUrl).toContain("sort=latency_mean_s");
    expect(capturedUrl).toContain("order=asc");
  });

  it("throws when API returns an error response", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            error: {
              code: "internal",
              message: "Database failure",
            },
          }),
          { status: 500, headers: { "Content-Type": "application/json" } }
        )
      )
    );

    await expect(fetchAllLeaderboardPages({})).rejects.toThrow("Database failure");
  });
});
