import { test, expect, openDashboard } from "./fixtures";
import { gotoView, getViews } from "./helpers";
import type { Page } from "@playwright/test";
import { AxeBuilder } from "@axe-core/playwright";

/** The focused element's text, without waiting (beyond the document focus stops). */
async function focusedText(page: Page): Promise<string> {
  return page.evaluate(() => (document.activeElement?.textContent ?? "").trim());
}

/** Tab forward until the predicate sees the focused element (keyboard only). */
async function tabUntil(
  page: Page,
  predicate: () => Promise<boolean>,
  maxTabs: number,
  what: string
): Promise<void> {
  for (let i = 0; i < maxTabs; i++) {
    await page.keyboard.press("Tab");
    if (await predicate()) return;
  }
  throw new Error(`Keyboard-only navigation could not reach ${what} in ${maxTabs} tabs`);
}

test.describe("Accessibility (acceptance 12)", () => {
  for (const colorScheme of ["light", "dark"] as const) {
    test(`Axe audit on all 7 views in ${colorScheme} mode`, async ({ page, served }) => {
      await page.emulateMedia({ colorScheme });
      await openDashboard(page, served);

      const views = await getViews(page);
      for (const view of views) {
        await gotoView(page, served.origin, view.path);

        const results = await new AxeBuilder({ page }).analyze();
        const seriousOrCritical = results.violations.filter(
          (v) => v.impact === "serious" || v.impact === "critical"
        );

        if (seriousOrCritical.length > 0) {
          for (const v of seriousOrCritical) {
            console.error(
              `[A11y ${colorScheme}] ${view.name} (${view.path}) - violation: ${v.id} (${v.impact}) at ${v.nodes[0]?.target?.join(", ")}`
            );
          }
        }

        expect(
          seriousOrCritical,
          `Found serious/critical a11y violations on ${view.path} in ${colorScheme} mode`
        ).toEqual([]);
      }
    });
  }

  for (const colorScheme of ["light", "dark"] as const) {
    test(`Axe audit on /leaderboard with the Columns menu open in ${colorScheme} mode`, async ({
      page,
      served,
    }) => {
      await page.emulateMedia({ colorScheme });
      await openDashboard(page, served);
      await gotoView(page, served.origin, "/leaderboard");

      const trigger = page.getByRole("button", { name: /Toggle column visibility/i });
      await trigger.click();
      await expect(page.getByRole("menu")).toBeVisible();

      const results = await new AxeBuilder({ page }).analyze();
      const seriousOrCritical = results.violations.filter(
        (v) => v.impact === "serious" || v.impact === "critical"
      );
      if (seriousOrCritical.length > 0) {
        for (const v of seriousOrCritical) {
          console.error(
            `[A11y ${colorScheme}] /leaderboard with the Columns menu open - violation: ${v.id} (${v.impact}) at ${v.nodes[0]?.target?.join(", ")}`
          );
        }
      }
      expect(
        seriousOrCritical,
        `Found serious/critical a11y violations on /leaderboard with the Columns menu open in ${colorScheme} mode`
      ).toEqual([]);

      // Keyboard focus behaviour is untouched: Escape closes, focus returns to the trigger.
      await page.keyboard.press("Escape");
      await expect(page.getByRole("menu")).toHaveCount(0);
      await expect(trigger).toBeFocused();
    });
  }

  test("keyboard-only navigation (no mouse calls)", async ({ page, served }) => {
    // 1. Initial page load
    await openDashboard(page, served);

    // 2. Tab from top reaches "Skip to content" first
    await page.keyboard.press("Tab");
    await expect(page.locator(":focus")).toHaveText("Skip to content");

    // 3. Reach each of the seven views with Tab / Enter on the navigation links
    const views = await getViews(page);
    for (const view of views) {
      await tabUntil(
        page,
        async () => (await focusedText(page)) === view.name,
        20,
        `the ${view.name} nav link`
      );
      await page.keyboard.press("Enter");
      await expect(page).toHaveURL(new RegExp(`${view.path.split("?")[0]}$`));
      await expect(page.locator("[data-ready]")).toBeVisible();
      await expect(
        page.getByRole("heading", { level: 1, name: view.h1, exact: true })
      ).toBeVisible();
    }

    // 4. On the Leaderboard, Tab to the table body, ArrowDown, Enter, land on /config/<id>
    await gotoView(page, served.origin, "/leaderboard");
    await tabUntil(
      page,
      async () =>
        (await page.evaluate(() => document.activeElement?.getAttribute("role"))) === "row",
      60,
      "a leaderboard row"
    );
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/config\//);
    await expect(page.locator("[data-ready]")).toBeVisible();

    // 5. On What-if, Tab to the volume field, type, press Enter to submit
    await gotoView(page, served.origin, "/what-if");
    await tabUntil(
      page,
      async () =>
        (await page.evaluate(() => document.activeElement?.id)) === "volume_per_month",
      60,
      "the volume field"
    );
    await page.keyboard.type("50000");
    await page.keyboard.press("Enter");

    // Verify result label appears
    await expect(
      page.getByText("search estimate (optimistic)", { exact: false }).first()
    ).toBeVisible({ timeout: 45_000 });
  });

  test("reduced motion: 0s transition-duration and zero animation frames on chart canvas", async ({
    page,
    served,
  }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await openDashboard(page, served);

    // (a) Check getComputedStyle reports transition-duration 0s on navigation links
    const duration = await page.evaluate(() => {
      const navLink = document.querySelector('nav[aria-label="Views"] a');
      if (!navLink) throw new Error("no navigation link found");
      return window.getComputedStyle(navLink).transitionDuration;
    });
    const parsedSeconds = parseFloat(duration);
    expect(
      parsedSeconds === 0 || duration === "0s" || duration === "0.00001s"
    ).toBe(true);

    // (b) Trade-offs chart canvas screenshots taken 50 ms and 600 ms after data-ready are identical
    await gotoView(page, served.origin, "/tradeoffs");
    const tradeoffsCanvas = page.locator("canvas").first();
    await expect(tradeoffsCanvas).toBeVisible();

    await page.waitForTimeout(50);
    const shot1 = await tradeoffsCanvas.screenshot();

    await page.waitForTimeout(550); // 50 + 550 = 600 ms total
    const shot2 = await tradeoffsCanvas.screenshot();

    expect(shot1).toEqual(shot2);

    // (b-2) Factor effects chart screenshots taken 50 ms and 600 ms after data-ready are identical
    await gotoView(page, served.origin, "/effects");
    const effectsPanel = page.locator("[data-effect-factor]").first();
    await expect(effectsPanel).toBeVisible();

    await page.waitForTimeout(50);
    const effShot1 = await effectsPanel.screenshot();

    await page.waitForTimeout(550);
    const effShot2 = await effectsPanel.screenshot();

    expect(effShot1).toEqual(effShot2);
  });
});
