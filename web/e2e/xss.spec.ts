import { test, expect, openDashboard, getFixturePath } from "./fixtures";
import { gotoView, apiGet, getViews } from "./helpers";

test.describe("XSS Prevention (acceptance 8)", () => {
  test.use({ resultsFile: getFixturePath("g16-xss.json") });

  test("untrusted values are rendered as text without executing scripts or injecting tags", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);

    // Find a configuration whose facts really carry the payload, from the API itself.
    const leaderboard = await apiGet(page, "/api/leaderboard?limit=100");
    let xssConfigId: string | null = null;
    for (const item of leaderboard.items) {
      const config = await apiGet(page, `/api/config/${encodeURIComponent(item.config_id)}`);
      if (JSON.stringify(config.facts ?? {}).includes("__xss")) {
        xssConfigId = item.config_id;
        break;
      }
    }
    expect(
      xssConfigId,
      "no configuration's facts carry the __xss payload"
    ).not.toBeNull();

    // 1. Visit all seven views
    const views = await getViews(page);
    for (const view of views) {
      await gotoView(page, served.origin, view.path);
    }

    // 2. Visit configuration detail of configuration whose facts carry the payload
    await gotoView(page, served.origin, `/config/${encodeURIComponent(xssConfigId!)}`);

    // Verify literal text is rendered as visible text on the configuration detail page
    await expect(
      page.getByText("<img src=x onerror=window.__xss=1>").first()
    ).toBeVisible();

    // Its runs table is rendered (visible, at least one row) before the __xss check
    await page.getByRole("tab", { name: "Runs" }).click();
    const runsTable = page.getByRole("table", { name: "Runs", exact: true });
    await expect(runsTable).toBeVisible();
    expect(await runsTable.locator("tbody tr").count()).toBeGreaterThan(0);

    // 3. Visit search log with reasons
    await gotoView(page, served.origin, "/search-log");
    await expect(page.locator("[data-ready]")).toBeVisible();

    // 4. Hover three points of the trade-off chart to open tooltips
    await gotoView(page, served.origin, "/tradeoffs");
    const tradeoffCanvas = page.locator("canvas").first();
    await expect(tradeoffCanvas).toBeVisible();
    const tradeoffBox = await tradeoffCanvas.boundingBox();
    expect(tradeoffBox).not.toBeNull();
    await page.mouse.move(
      tradeoffBox!.x + tradeoffBox!.width * 0.25,
      tradeoffBox!.y + tradeoffBox!.height * 0.25
    );
    await page.waitForTimeout(100);
    await page.mouse.move(
      tradeoffBox!.x + tradeoffBox!.width * 0.5,
      tradeoffBox!.y + tradeoffBox!.height * 0.5
    );
    await page.waitForTimeout(100);
    await page.mouse.move(
      tradeoffBox!.x + tradeoffBox!.width * 0.75,
      tradeoffBox!.y + tradeoffBox!.height * 0.75
    );
    await page.waitForTimeout(100);

    // 5. Factor effects renders option names as text only (no canvas, no injected element)
    await gotoView(page, served.origin, "/effects");
    const effectPanel = page.locator("[data-effect-factor]").first();
    await expect(effectPanel).toBeVisible();
    await expect(effectPanel.locator('img[src="x"]')).toHaveCount(0);

    // 6. Assert window.__xss is undefined
    const xssFlag = await page.evaluate(() => (window as any).__xss);
    expect(xssFlag).toBeUndefined();

    // 7. Assert no img[src="x"] element exists in the DOM
    const imgX = page.locator('img[src="x"]');
    await expect(imgX).toHaveCount(0);

    // 8. Assert no injected script element exists in the DOM
    const injectedScripts = await page.evaluate(() => {
      const scripts = Array.from(document.querySelectorAll("script"));
      return scripts.filter(
        (s) =>
          s.innerText.includes("__xss") ||
          (s.getAttribute("src") && s.getAttribute("src")!.includes("__xss"))
      ).length;
    });
    expect(injectedScripts).toBe(0);
  });
});
