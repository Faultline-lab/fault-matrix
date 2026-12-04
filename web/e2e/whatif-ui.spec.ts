import { test, expect, openDashboard, getFixturePath } from "./fixtures";
import { apiGet, gotoView } from "./helpers";

const COMMAND =
  "fault-matrix run <your matrix.json> --demand <downloaded demand.json> --yes";

const VIEWPORTS = [
  { width: 1440, height: 900 },
  { width: 1024, height: 768 },
  { width: 390, height: 844 },
];

test.describe("What-if editor layout", () => {
  test.use({ resultsFile: getFixturePath("toy.json") });

  for (const theme of ["light", "dark"] as const) {
    test(`four fieldsets, one field height and no page overflow in ${theme}`, async ({
      page,
      served,
    }) => {
      await page.emulateMedia({ colorScheme: theme });
      await openDashboard(page, served);

      for (const viewport of VIEWPORTS) {
        await page.setViewportSize(viewport);
        await gotoView(page, served.origin, "/what-if");

        for (const name of ["Volume", "Money model", "Musts", "Preferences"]) {
          await expect(page.getByRole("group", { name })).toBeVisible();
        }

        // Every visible text field and select is the same 32 px high.
        const heights = await page
          .locator('form input[type="text"], form [role="combobox"]')
          .evaluateAll((elements) =>
            elements
              .filter((el) => el.getBoundingClientRect().height > 0)
              .map((el) => Math.round(el.getBoundingClientRect().height))
          );
        expect(heights.length).toBeGreaterThan(0);
        expect(heights.every((h) => h === 32)).toBe(true);

        // No horizontal page scroll.
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth - window.innerWidth
        );
        expect(overflow).toBeLessThanOrEqual(1);
      }
    });
  }

  test("the action bar follows the form and nothing is painted under it", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/what-if");

    for (const viewport of VIEWPORTS) {
      await page.setViewportSize(viewport);
      await page.evaluate(() => window.scrollTo(0, 0));
      // The bar floats only once the form's top is scrolled away; settling back to
      // first paint is a render behind the scroll event, so wait for it: at scroll
      // 0 the bar must still be after the form, below the fold.
      await expect
        .poll(
          () =>
            page.evaluate(() => {
              const bar = document.querySelector("[data-action-bar]");
              const form = document.querySelector("form");
              if (!bar || !form) return false;
              return (
                form.getBoundingClientRect().top >= 0 &&
                bar.getBoundingClientRect().top > window.innerHeight
              );
            }),
          {
            message: `the bar is an overlay at first paint at ${viewport.width}px`,
          }
        )
        .toBe(true);

      const geometry = await page.evaluate(() => {
        const form = document.querySelector("form")!;
        const bar = document.querySelector("[data-action-bar]") as HTMLElement;
        const barBox = bar.getBoundingClientRect();
        const lastFieldset = Array.from(form.querySelectorAll("fieldset")).pop()!;
        // Every visible name (label, legend, heading) and every control: none of
        // them may share a band with the bar.
        const named = Array.from(
          document.querySelectorAll(
            "form label, form legend, form caption, form h1, form h2, form h3, form h4, form h5, form h6, form input, form select, form [role=combobox], form button"
          )
        ).filter((el) => !bar.contains(el) && el.getBoundingClientRect().height > 0);
        const under = named
          .filter((el) => {
            const box = el.getBoundingClientRect();
            return box.bottom > barBox.top + 1 && box.top < barBox.bottom - 1;
          })
          .map((el) => (el.textContent || el.getAttribute("aria-label") || el.tagName).trim().slice(0, 40));
        return {
          barHeight: barBox.height,
          barTop: barBox.top,
          barBottom: barBox.bottom,
          formBottom: form.getBoundingClientRect().bottom,
          lastFieldsetBottom: lastFieldset.getBoundingClientRect().bottom,
          under,
        };
      });

      // The bar is a real band after the last fieldset: no overlap of the form's
      // content, and no empty band below it (the dead 56 px of the old reserve).
      expect(geometry.barHeight).toBeGreaterThan(0);
      expect(
        geometry.lastFieldsetBottom,
        `bar overlaps the last fieldset at ${viewport.width}px`
      ).toBeLessThanOrEqual(geometry.barTop);
      expect(
        geometry.formBottom - geometry.barBottom,
        `dead space below the bar at ${viewport.width}px`
      ).toBeLessThanOrEqual(1);

      // At first paint no label, legend, heading or control is under the bar.
      expect(
        geometry.under,
        `elements under the bar at ${viewport.width}px`
      ).toEqual([]);

      // Tabbing to any control of the form leaves it clear of the bar: buttons in
      // the rows and the Add/Move/Remove controls included, not only text fields.
      const controls = page.locator(
        'form input, form select, form [role="combobox"], form button'
      );
      const count = await controls.count();
      expect(count).toBeGreaterThan(0);
      for (let i = 0; i < count; i++) {
        const control = controls.nth(i);
        if (
          await control.evaluate((el) =>
            Boolean(el.closest("[data-action-bar]"))
          )
        )
          continue;
        await control.focus();
        // The bar's pinned state and the scroll land one paint after focus.
        await page.evaluate(
          () =>
            new Promise<void>((resolve) =>
              requestAnimationFrame(() => requestAnimationFrame(() => resolve()))
            )
        );
        const covered = await page.evaluate(() => {
          const active = document.activeElement as HTMLElement;
          const bar = document.querySelector(
            "[data-action-bar]"
          ) as HTMLElement;
          const field = active.getBoundingClientRect();
          const barBox = bar.getBoundingClientRect();
          // One pixel of tolerance: a scrolled-to control lands on the bar's top.
          return field.bottom > barBox.top + 1 && field.top < barBox.bottom - 1;
        });
        expect(
          covered,
          `control ${i} is under the action bar at ${viewport.width}px`
        ).toBe(false);
      }

      // The bar still floats over the form once the form is being scrolled: that
      // is when its scroll clearance matters.
      await page.evaluate(() => window.scrollTo(0, 300));
      await expect(page.locator("[data-action-bar]")).toHaveCSS(
        "position",
        "sticky"
      );
    }
  });

  test("Reset to stored demand restores the stored values", async ({ page, served }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/what-if");
    const results = await apiGet(page, "/api/results");
    const storedVolume = String(results.demand.volume_per_month);
    const storedPreferences = results.demand.prefer?.length ?? 0;

    await page.locator("#volume_per_month").fill("1");
    await page.getByRole("button", { name: "Add preference" }).click();
    await expect(
      page.getByRole("button", { name: /Remove preference/i })
    ).toHaveCount(storedPreferences + 1);

    await page.getByRole("button", { name: "Reset to stored demand" }).click();

    await expect(page.locator("#volume_per_month")).toHaveValue(storedVolume);
    await expect(
      page.getByRole("button", { name: /Remove preference/i })
    ).toHaveCount(storedPreferences);
  });

  test("keyboard reorder: Enter moves a preference and focus stays on its row", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/what-if");

    const rows = page.locator("li[data-prefer-id]");
    const firstId = await rows.nth(0).getAttribute("data-prefer-id");
    expect(firstId).toBeTruthy();

    const moveDown = page.getByRole("button", { name: "Move down preference 1" });
    await moveDown.focus();
    await page.keyboard.press("Enter");

    await expect(rows.nth(1)).toHaveAttribute("data-prefer-id", firstId!);
    await expect(page.locator(":focus")).toHaveAttribute(
      "aria-label",
      "Move up preference 2"
    );
  });
});

test.describe("What-if re-rank states @chromium-only", () => {
  test.use({ resultsFile: getFixturePath("toy.json") });

  for (const theme of ["light", "dark"] as const) {
    test(`a 422 moves focus to the first invalid field and marks it in ${theme}`, { tag: "@chromium-only" }, async ({
      page,
      served,
    }) => {
      test.setTimeout(120_000);
      await page.emulateMedia({ colorScheme: theme });
      await openDashboard(page, served);
      await gotoView(page, served.origin, "/what-if");

      await page.locator("#volume_per_month").fill("0");
      await page.getByRole("button", { name: "Re-rank", exact: true }).click();

      const volume = page.locator("#volume_per_month");
      await expect(volume).toBeFocused({ timeout: 90_000 });
      await expect(volume).toHaveAttribute("aria-invalid", "true");
      await expect(volume).toHaveAttribute(
        "aria-describedby",
        "volume_per_month-error"
      );
      await expect(page.locator("#volume_per_month-error")).toHaveText(/.+/);

      // The invalid border is the theme's failure token, not a hardcoded colour.
      // The 150 ms colour transition needs to settle before reading it.
      const failureBorder = await page.evaluate(() => {
        const hex = getComputedStyle(document.documentElement)
          .getPropertyValue("--color-status-failed-border")
          .trim();
        const match = /^#([0-9a-f]{6})$/i.exec(hex);
        if (!match) throw new Error(`unexpected token value: ${hex}`);
        const value = parseInt(match[1], 16);
        return `rgb(${(value >> 16) & 255}, ${(value >> 8) & 255}, ${value & 255})`;
      });
      await expect
        .poll(() =>
          volume.evaluate((el) => window.getComputedStyle(el).borderTopColor)
        )
        .toBe(failureBorder);
    });
  }

  test("the result shows both labelled stacks and copies the exact CLI command", { tag: "@chromium-only" }, async ({
    page,
    served,
  }) => {
    test.setTimeout(120_000);
    await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/what-if");

    await page.getByRole("button", { name: "Re-rank", exact: true }).click();

    await expect(
      page.getByRole("heading", { name: "Stored top stack" })
    ).toBeVisible({ timeout: 90_000 });
    await expect(
      page.getByRole("heading", { name: "New top stack" })
    ).toBeVisible();

    await expect(page.getByText(COMMAND)).toBeVisible();
    await page.getByRole("button", { name: "Copy" }).click();
    const copied = await page.evaluate(() => navigator.clipboard.readText());
    expect(copied).toBe(COMMAND);

    // Numeric columns are right-aligned tabular numerals, as the design requires.
    const rankTable = page.locator("table").filter({
      has: page.getByRole("columnheader", { name: "New rank" }),
    });
    await expect(
      rankTable.getByRole("columnheader", { name: "Stored rank" })
    ).toHaveCSS("text-align", "right");
    const newRankCell = rankTable.locator("tbody tr").first().locator("td").nth(2);
    await expect(newRankCell).toHaveCSS("text-align", "right");
    await expect(newRankCell).toHaveCSS("font-variant-numeric", "tabular-nums");

    // The populated result stays within the page and its cells never clip;
    // ECharts resizes asynchronously via ResizeObserver after setViewportSize.
    for (const viewport of VIEWPORTS) {
      await page.setViewportSize(viewport);
      await expect
        .poll(
          () =>
            page.evaluate(
              () => document.documentElement.scrollWidth - window.innerWidth
            ),
          {
            message: `page overflow at ${viewport.width}px`,
            timeout: 5000,
          }
        )
        .toBeLessThanOrEqual(1);
      await expect
        .poll(
          () =>
            page.evaluate(() =>
              Array.from(document.querySelectorAll("table th, table td"))
                .filter((cell) => cell.scrollWidth > cell.clientWidth + 1)
                .map((cell) => (cell.textContent ?? "").trim().slice(0, 40))
            ),
          {
            message: `clipped cells at ${viewport.width}px`,
            timeout: 5000,
          }
        )
        .toEqual([]);
    }
  });
});
