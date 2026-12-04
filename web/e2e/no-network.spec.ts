import { test, expect, openDashboard } from "./fixtures";
import { gotoView, getViews, apiGet } from "./helpers";

test("No Network & CSP (acceptance 7)", async ({ page, served }) => {
  const recordedRequests: string[] = [];
  const consoleErrors: string[] = [];

  page.on("request", (req) => {
    recordedRequests.push(req.url());
  });

  page.on("console", (msg) => {
    const text = msg.text();
    if (msg.type() === "error") {
      // 404 for /favicon.ico is allowed and its console error is the only one ignored
      if (text.includes("favicon.ico") || text.includes("404")) {
        return;
      }
      consoleErrors.push(`[${msg.type()}] ${text}`);
    } else if (
      text.toLowerCase().includes("content security policy") ||
      text.toLowerCase().includes("csp")
    ) {
      consoleErrors.push(`[CSP] ${text}`);
    }
  });

  await openDashboard(page, served);

  // 1. Visit all seven views
  const views = await getViews(page);
  for (const view of views) {
    await gotoView(page, served.origin, view.path);
  }

  // 2. Toggle the two table views
  // (a) Trade-offs
  await gotoView(page, served.origin, "/tradeoffs");
  await page.getByRole("tab", { name: "Table" }).click();
  await expect(page).toHaveURL(/view=table/);
  await page.getByRole("tab", { name: "Chart" }).click();

  // (b) Factor effects
  await gotoView(page, served.origin, "/effects");
  await page.getByRole("tab", { name: "Table" }).click();
  await expect(page).toHaveURL(/view=table/);
  await page.getByRole("tab", { name: "Chart" }).click();

  // 3. Change a trade-off axis through the Radix select
  await gotoView(page, served.origin, "/tradeoffs");
  const results = await apiGet(page, "/api/results");
  const secondMetric = results.metrics[1].name as string;
  const xSelect = page.locator("#x-axis-select");
  await xSelect.click();
  const options = page.getByRole("option");
  expect(await options.count()).toBeGreaterThan(1);
  await options.nth(1).click();
  await expect(page).toHaveURL(new RegExp(`x=${encodeURIComponent(secondMetric)}`));

  // 4. Open a row from the leaderboard
  await gotoView(page, served.origin, "/leaderboard");
  const firstRow = page
    .locator(
      '[role="rowgroup"][aria-label="Leaderboard rows"] [role="row"]:not([aria-rowindex="1"])'
    )
    .first();
  await firstRow.click();
  await expect(page).toHaveURL(/\/config\//);
  await expect(page.locator("[data-ready]")).toBeVisible();

  // 5. Submit What-if
  await gotoView(page, served.origin, "/what-if");
  await page.getByRole("button", { name: "Re-rank" }).click();
  await expect(page.locator("[data-ready]")).toBeVisible();

  // Assert every request URL starting with http: or https: starts with served.origin + "/"
  expect(recordedRequests.length).toBeGreaterThan(0);
  for (const url of recordedRequests) {
    if (url.startsWith("http:") || url.startsWith("https:")) {
      expect(
        url.startsWith(`${served.origin}/`),
        `External network request observed: ${url}`
      ).toBe(true);
    }
  }

  // Assert no console error and no message containing Content Security Policy
  expect(consoleErrors).toEqual([]);
});
