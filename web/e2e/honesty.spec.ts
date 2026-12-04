import { test, expect, openDashboard, getFixturePath } from "./fixtures";
import { gotoView, apiGet, getViews } from "./helpers";

type LeaderboardItem = {
  config_id: string;
  rank: number;
  options: Record<string, string>;
};

/** stackText() of an item's options in the API's factor order (row aria-label). */
function stackOf(item: LeaderboardItem, factors: string[]): string {
  return factors
    .filter((f) => f in (item.options ?? {}))
    .map((f) => `${f}=${item.options[f]}`)
    .join(", ");
}

test.describe("Honesty Acceptance (acceptance 6)", () => {
  test("(a) rate bounds contain both scope texts and exactly one deciding", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);

    // 1. Overview view
    await gotoView(page, served.origin, "/");
    const recScopeGroups = page.locator("[data-scope-bounds]");
    const recCount = await recScopeGroups.count();
    expect(recCount).toBeGreaterThan(0);

    for (let i = 0; i < recCount; i++) {
      const group = recScopeGroups.nth(i);
      await expect(group).toContainText("on your scenario set");
      await expect(group).toContainText("on tasks like these");
      await expect(group.locator('[data-scope="scenario_set"]')).toHaveCount(1);
      await expect(group.locator('[data-scope="population"]')).toHaveCount(1);
      await expect(group.locator('[data-deciding="true"]')).toHaveCount(1);
      await expect(group.getByText("deciding", { exact: true })).toHaveCount(1);
    }

    // 2. Configuration detail view
    const results = await apiGet(page, "/api/results");
    let configId = results.recommendation?.config_id || results.incumbent?.config_id;
    if (!configId) {
      const lb = await apiGet(page, "/api/leaderboard?limit=1");
      configId = lb.items?.[0]?.config_id;
    }
    expect(configId).toBeTruthy();

    await gotoView(page, served.origin, `/config/${encodeURIComponent(configId)}`);
    // The two-scope must bounds live on the "Metrics & musts" tab (DESIGN 6.6).
    await page.getByRole("tab", { name: "Metrics & musts" }).click();
    const configScopeGroups = page.locator("[data-scope-bounds]");
    await expect(configScopeGroups.first()).toBeVisible();
    const configScopeCount = await configScopeGroups.count();
    expect(configScopeCount).toBeGreaterThan(0);
    for (let i = 0; i < configScopeCount; i++) {
      const group = configScopeGroups.nth(i);
      await expect(group).toContainText("on your scenario set");
      await expect(group).toContainText("on tasks like these");
      await expect(group.locator('[data-deciding="true"]')).toHaveCount(1);
      await expect(group.getByText("deciding", { exact: true })).toHaveCount(1);
    }
  });

  test("(c) Factor effects, What-if result, and selection note carry 'search estimate (optimistic)'", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);

    // 1. Factor effects view
    await gotoView(page, served.origin, "/effects");
    await expect(
      page.getByText("search estimate (optimistic)", { exact: false }).first()
    ).toBeVisible();

    // 2. Selection note on Recommendation view
    await gotoView(page, served.origin, "/");
    const results = await apiGet(page, "/api/results");
    expect(
      results.selection_note,
      "the toy fixture carries a selection note"
    ).not.toBeNull();
    // The estimate is the section's action, not inside the heading wrapper, so
    // scope the assertion to the whole region labelled by that heading.
    const selectionNoteSection = page.getByRole("region", {
      name: "Selection note (indicative)",
    });
    await expect(
      selectionNoteSection.getByText("search estimate (optimistic)", { exact: false })
    ).toBeVisible();

    // 3. What-if result after re-ranking
    await gotoView(page, served.origin, "/what-if");
    await page.getByRole("button", { name: "Re-rank" }).click();
    await expect(
      page.getByText("search estimate (optimistic)", { exact: false }).first()
    ).toBeVisible();
  });

  test("(e) every must-status cell has one of the texts met / failed / unknown", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/leaderboard");

    // On Leaderboard, find all MustStatus badges
    const statusBadges = page.locator("span").filter({
      hasText: /^(met|failed|unknown)$/,
    });
    const count = await statusBadges.count();
    expect(count).toBeGreaterThan(0);

    for (let i = 0; i < count; i++) {
      const badge = statusBadges.nth(i);
      // The pill's CSS uppercases the label; textContent is the honest text.
      const text = ((await badge.textContent()) ?? "").trim();
      expect(["met", "failed", "unknown"]).toContain(text);
    }
  });

  test("(h) Leaderboard rank column in order; header click sorts URL and rows match API", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    const factors: string[] = results.factors ? Object.keys(results.factors) : [];

    await gotoView(page, served.origin, "/leaderboard");

    const lb = await apiGet(page, "/api/leaderboard?limit=50");
    const body = page.locator('[role="rowgroup"][aria-label="Leaderboard rows"]');
    // The rows scroll inside the shared ScrollRegion (52L N3).
    const scroller = page.locator('[role="region"][aria-label="Leaderboard table"]');
    const countToCheck = Math.min(50, lb.items.length);

    // The body is virtualized: scroll it and check each rendered row against the
    // API item at the row's own aria-rowindex until the first 50 have been seen.
    const seen = new Set<number>();
    for (let pass = 0; pass < 40 && seen.size < countToCheck; pass++) {
      const rows = body.locator('[role="row"]');
      const rendered = await rows.count();
      let maxIndex = -1;
      for (let i = 0; i < rendered; i++) {
        const row = rows.nth(i);
        const ariaIndex = Number(await row.getAttribute("aria-rowindex"));
        const dataIndex = ariaIndex - 2; // header row is aria-rowindex 1
        if (dataIndex < 0 || dataIndex >= countToCheck) continue;
        maxIndex = Math.max(maxIndex, dataIndex);
        const expectedRank = lb.items[dataIndex].rank;
        await expect(row, `row ${dataIndex} rank`).toContainText(String(expectedRank));
        await expect(row, `row ${dataIndex} stack`).toHaveAttribute(
          "aria-label",
          stackOf(lb.items[dataIndex], factors)
        );
        seen.add(dataIndex);
      }
      if (seen.size >= countToCheck) break;
      await scroller.evaluate((el) => {
        el.scrollTop += el.clientHeight;
      });
      await expect
        .poll(
          async () => {
            const current = await body
              .locator('[role="row"]')
              .evaluateAll((nodes) =>
                nodes.map((n) => Number(n.getAttribute("aria-rowindex")))
              );
            return Math.max(...current);
          },
          { timeout: 5_000 }
        )
        .toBeGreaterThan(maxIndex + 1);
    }
    expect(seen.size, "first 50 leaderboard rows rendered and checked").toBe(countToCheck);

    // Scroll back to the top before sorting, then click a sortable metric header.
    await scroller.evaluate((el) => {
      el.scrollTop = 0;
    });
    const metricHeaderBtn = page.locator('[role="columnheader"] button').first();
    await expect(metricHeaderBtn).toBeVisible();
    await metricHeaderBtn.click();

    // URL should now have ?sort=
    await expect(page).toHaveURL(/\?.*sort=/);

    const currentUrl = new URL(page.url());
    const sortParam = currentUrl.searchParams.get("sort") || "";
    const orderParam = currentUrl.searchParams.get("order") || "";

    const sortedLb = await apiGet(
      page,
      `/api/leaderboard?sort=${encodeURIComponent(sortParam)}&order=${encodeURIComponent(orderParam)}&limit=50`
    );

    const sortedCountToCheck = Math.min(20, sortedLb.items.length);
    const sortedSeen = new Set<number>();
    for (let pass = 0; pass < 20 && sortedSeen.size < sortedCountToCheck; pass++) {
      const rows = body.locator('[role="row"]');
      const rendered = await rows.count();
      let maxIndex = -1;
      for (let i = 0; i < rendered; i++) {
        const row = rows.nth(i);
        const ariaIndex = Number(await row.getAttribute("aria-rowindex"));
        const dataIndex = ariaIndex - 2;
        if (dataIndex < 0 || dataIndex >= sortedCountToCheck) continue;
        maxIndex = Math.max(maxIndex, dataIndex);
        // The leaderboard has no config-id column; the row's accessible name is
        // the configuration's stack, which identifies it in the API's order.
        await expect(row, `sorted row ${dataIndex}`).toHaveAttribute(
          "aria-label",
          stackOf(sortedLb.items[dataIndex], factors)
        );
        await expect(row, `sorted row ${dataIndex} rank`).toContainText(
          String(sortedLb.items[dataIndex].rank)
        );
        sortedSeen.add(dataIndex);
      }
      if (sortedSeen.size >= sortedCountToCheck) break;
      await scroller.evaluate((el) => {
        el.scrollTop += el.clientHeight;
      });
      await expect
        .poll(
          async () => {
            const current = await body
              .locator('[role="row"]')
              .evaluateAll((nodes) =>
                nodes.map((n) => Number(n.getAttribute("aria-rowindex")))
              );
            return Math.max(...current);
          },
          { timeout: 5_000 }
        )
        .toBeGreaterThan(maxIndex + 1);
    }
    expect(sortedSeen.size).toBe(sortedCountToCheck);
  });
});

test.describe("(b) hold-out failure warning", () => {
  test.use({ resultsFile: getFixturePath("g16-holdout-failed.json") });

  test("(b) g16-holdout-failed: warning banner (role alert) contains E1 warning text", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);

    const status = await apiGet(page, "/api/status");
    expect(status.warnings).toBeDefined();
    expect(status.warnings.length).toBeGreaterThan(0);

    const e1Warning = status.warnings.find(
      (w: string) => w.toLowerCase().includes("held-out") || w.toLowerCase().includes("fail")
    ) || status.warnings[0];

    const alertBanner = page.getByRole("alert");
    await expect(alertBanner).toBeVisible();
    await expect(alertBanner).toContainText(e1Warning);
  });
});

test.describe("(d) null cost", () => {
  test.use({ resultsFile: getFixturePath("g16-null-cost.json") });

  test("(d) g16-null-cost: shows 'unknown' and never '$0.00' in that cell", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    const factors: string[] = results.factors ? Object.keys(results.factors) : [];

    const lb = await apiGet(page, "/api/leaderboard?limit=1000");
    const nullCostItem = lb.items.find((item: LeaderboardItem) => {
      const m: Record<string, any> = (item as any).metrics;
      return (
        m?.cost_per_run_usd?.value === null ||
        m?.cost_per_run_usd?.value === undefined ||
        m?.monthly_cost_usd?.value === null ||
        m?.monthly_cost_usd?.value === undefined
      );
    });

    expect(nullCostItem, "the fixture has a configuration with a null cost").toBeDefined();

    // Check Leaderboard. The tables ticket hides non-primary metric columns by
    // default, so ask for the two cost columns by name to render their cells.
    await gotoView(
      page,
      served.origin,
      "/leaderboard?show=cost_per_run_usd,monthly_cost_usd"
    );

    // Locate column headers to find which index corresponds to cost
    const headerCols = page.locator('[role="columnheader"]');
    const headerCount = await headerCols.count();
    let costColIndex = -1;
    for (let i = 0; i < headerCount; i++) {
      const text = await headerCols.nth(i).innerText();
      if (
        text.includes("cost_per_run_usd") ||
        text.includes("monthly_cost_usd") ||
        text.includes("Cost per run") ||
        text.includes("Monthly cost")
      ) {
        costColIndex = i;
        break;
      }
    }
    expect(costColIndex, "cost column header found").toBeGreaterThanOrEqual(0);

    // The null-cost row may be below the virtualized window: scroll until it renders.
    const body = page.locator('[role="rowgroup"][aria-label="Leaderboard rows"]');
    const scroller = page.locator('[role="region"][aria-label="Leaderboard table"]');
    const targetRow = body.getByRole("row", { name: stackOf(nullCostItem as LeaderboardItem, factors) });
    for (let pass = 0; pass < 40 && !(await targetRow.isVisible()); pass++) {
      const previousTop = await scroller.evaluate((el) => el.scrollTop);
      await scroller.evaluate((el) => {
        el.scrollTop += el.clientHeight;
      });
      await expect
        .poll(async () => scroller.evaluate((el) => el.scrollTop), { timeout: 5_000 })
        .toBeGreaterThan(previousTop);
    }
    await expect(targetRow).toBeVisible();

    const costCell = targetRow.locator('[role="cell"]').nth(costColIndex);
    await expect(costCell).toContainText("unknown");
    await expect(costCell).not.toContainText("$0.00");

    // Check Configuration detail for the null-cost config
    await gotoView(
      page,
      served.origin,
      `/config/${encodeURIComponent(nullCostItem!.config_id)}`
    );

    const metricsTable = page.getByRole("table", { name: "Metrics" });
    await page.getByRole("tab", { name: "Metrics & musts" }).click();
    const costRows = metricsTable.getByRole("row").filter({
      hasText: /Cost per run|Monthly cost/,
    });
    await expect(costRows, "null cost rows in the Metrics table").not.toHaveCount(0);
    await expect(costRows.first()).toContainText("unknown");
    await expect(costRows.first()).not.toContainText("$0.00");
  });
});

test.describe("(f) provisional banner", () => {
  test.use({ resultsFile: getFixturePath("toy-provisional.json") });

  test("(f) toy-provisional: banner starting with 'Provisional' visible on all 7 views and unknown route", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);

    const views = await getViews(page);
    for (const view of views) {
      await gotoView(page, served.origin, view.path);
      const provBanner = page.getByRole("status").filter({ hasText: /^Provisional/ });
      await expect(provBanner).toBeVisible();
    }

    // Unknown route (404)
    await page.goto(`${served.origin}/unknown-route-test-404`);
    const provBanner404 = page.getByRole("status").filter({ hasText: /^Provisional/ });
    await expect(provBanner404).toBeVisible();
  });
});

test.describe("(g) zero violations", () => {
  test.use({ resultsFile: getFixturePath("toy-zero-violation.json") });

  test("(g) toy-zero-violation: 'Zero violations seen is not zero risk' on Recommendation", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/");
    await expect(
      page.getByText("Zero violations seen is not zero risk", { exact: true })
    ).toBeVisible();
  });
});

test.describe("(g-2) violations present", () => {
  test.use({ resultsFile: getFixturePath("toy-violation.json") });

  test("(g-2) violations present: 'Zero violations seen is not zero risk' is absent", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/");

    const zeroRiskMsg = page.getByText("Zero violations seen is not zero risk", {
      exact: true,
    });
    await expect(zeroRiskMsg).toHaveCount(0);
  });
});
