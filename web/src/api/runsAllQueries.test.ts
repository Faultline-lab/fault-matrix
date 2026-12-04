import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { fetchAllRuns, type RecordView } from "./runsAllQueries";

function makeRun(scenario: string, seed: number): RecordView {
  return {
    config_id: "cfg-1",
    scenario,
    seed,
    error: null,
    success: 1,
    violation: 0,
    calls: 1,
    cost_usd: null,
    latency_s: 0.5,
    checks_fired: [],
    judge: null,
  };
}

describe("runsAllQueries", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("fetches every page in order and stops at the API's total", async () => {
    const page1 = [makeRun("billing-01", 0), makeRun("billing-01", 1)];
    const page2 = [makeRun("billing-02", 0)];
    const requested: string[] = [];

    vi.stubGlobal(
      "fetch",
      vi.fn(async (req: Request | string) => {
        const url = typeof req === "string" ? req : req.url;
        requested.push(url);
        const offset = Number(new URL(url, "http://localhost").searchParams.get("offset") ?? "0");
        const items = offset === 0 ? page1 : page2;
        return new Response(
          JSON.stringify({ items, total: 3, offset, limit: 1000 }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      })
    );

    const result = await fetchAllRuns("cfg-1");

    expect(result.total).toBe(3);
    expect(result.items.map((run) => `${run.scenario}:${run.seed}`)).toEqual([
      "billing-01:0",
      "billing-01:1",
      "billing-02:0",
    ]);
    expect(requested).toHaveLength(2);
    expect(requested[0]).toContain("config_id=cfg-1");
    expect(requested[0]).toContain("offset=0");
    expect(requested[1]).toContain("offset=1000");
  });

  it("fetches one page when the configuration's runs fit in it", async () => {
    const requested: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (req: Request | string) => {
        const url = typeof req === "string" ? req : req.url;
        requested.push(url);
        return new Response(
          JSON.stringify({ items: [makeRun("billing-01", 0)], total: 1, offset: 0, limit: 1000 }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      })
    );

    const result = await fetchAllRuns("cfg-1");

    expect(result.items).toHaveLength(1);
    expect(requested).toHaveLength(1);
  });

  it("throws the API's message instead of returning a partial list", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({ error: { code: "internal", message: "Runs unavailable" } }),
          { status: 500, headers: { "Content-Type": "application/json" } }
        )
      )
    );

    await expect(fetchAllRuns("cfg-1")).rejects.toThrow("Runs unavailable");
  });

  it("refuses to return fewer runs than the API's total", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (req: Request | string) => {
        const url = typeof req === "string" ? req : req.url;
        const offset = Number(new URL(url, "http://localhost").searchParams.get("offset") ?? "0");
        return new Response(
          JSON.stringify({
            items: offset === 0 ? [makeRun("billing-01", 0)] : [],
            total: 2,
            offset,
            limit: 1000,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      })
    );

    await expect(fetchAllRuns("cfg-1")).rejects.toThrow(
      "The API returned 1 of 2 runs for this configuration."
    );
  });
});
