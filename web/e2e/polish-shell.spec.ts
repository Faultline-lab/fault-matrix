import { test, expect, openDashboard } from "./fixtures";
import { gotoView, getViews } from "./helpers";

/**
 * Hydrogen audit, "Global Shell & Cross-Page Chrome" items 1-7.
 * Geometry only: the unit tests cover the classes; these check what the browser
 * actually lays out at 390, 1024 and 1440.
 */

test.describe("Shell chrome at 390", () => {
  for (const colorScheme of ["light", "dark"] as const) {
    test(`breadcrumb and run timestamp keep >= 8px gap, or truncation (${colorScheme})`, async ({
      page,
      served,
    }) => {
      await page.emulateMedia({ colorScheme });
      await openDashboard(page, served);
      await page.setViewportSize({ width: 390, height: 844 });
      await gotoView(page, served.origin, "/");

      const crumb = page.locator('header[role="banner"] b').first();
      const stamp = page.locator("#run-date");
      await expect(crumb).toBeVisible();
      await expect(stamp).toBeVisible();

      const state = await page.evaluate(() => {
        const name = document.querySelector<HTMLElement>('header[role="banner"] b')!;
        const date = document.querySelector<HTMLElement>("#run-date")!;
        const header = document.querySelector<HTMLElement>('header[role="banner"]')!;
        const nameBox = name.getBoundingClientRect();
        const dateBox = date.getBoundingClientRect();
        return {
          gap: dateBox.left - nameBox.right,
          truncated:
            name.scrollWidth > name.clientWidth + 1 ||
            getComputedStyle(name).textOverflow === "ellipsis",
          headerOverflow: header.scrollWidth > header.clientWidth + 1,
          nameWidth: nameBox.width,
        };
      });

      expect(state.nameWidth).toBeGreaterThan(0);
      expect(state.headerOverflow, "the banner row stays inside 390px").toBe(false);
      expect(
        state.gap,
        `gap between "${await crumb.textContent()}" and the timestamp`
      ).toBeGreaterThanOrEqual(8);
      expect(state.truncated).toBe(true);
    });
  }
});

test.describe("Sidebar rail at 1024", () => {
  for (const colorScheme of ["light", "dark"] as const) {
    test(`brand, Cmd K badge and every group title are single-line (${colorScheme})`, async ({
      page,
      served,
    }) => {
      await page.emulateMedia({ colorScheme });
      await openDashboard(page, served);
      await page.setViewportSize({ width: 1024, height: 768 });
      await gotoView(page, served.origin, "/");

      const brand = page
        .locator('aside[aria-label="Workspace sidebar"]')
        .getByText("Fault-Matrix", { exact: true });
      await expect(brand).toBeVisible();
      const kbd = page.locator("#search-open kbd");
      await expect(kbd).toBeVisible();

      const boxes = await page.evaluate(() => {
        const measure = (element: HTMLElement) => {
          const style = getComputedStyle(element);
          const lineHeight = parseFloat(style.lineHeight);
          return {
            height: element.getBoundingClientRect().height,
            lineHeight: Number.isNaN(lineHeight) ? parseFloat(style.fontSize) * 1.5 : lineHeight,
            overflow: element.scrollWidth > element.clientWidth + 1,
            text: element.textContent?.trim() ?? "",
          };
        };
        const aside = document.querySelector<HTMLElement>(
          'aside[aria-label="Workspace sidebar"]'
        )!;
        const brand = Array.from(aside.querySelectorAll("span")).find(
          (element) => element.textContent?.trim() === "Fault-Matrix"
        )!;
        const kbd = aside.querySelector<HTMLElement>("kbd")!;
        const groups = Array.from(
          aside.querySelectorAll<HTMLElement>('nav[aria-label="Views"] button[aria-expanded]')
        );
        return {
          brand: measure(brand),
          kbd: measure(kbd),
          groups: groups.map((button) => measure(button.querySelector("span")!)),
          asideOverflow: aside.scrollWidth > aside.clientWidth + 1,
        };
      });

      expect(boxes.brand.height, "brand title is one line").toBeLessThanOrEqual(
        boxes.brand.lineHeight + 0.5
      );
      expect(boxes.brand.overflow, `brand "${boxes.brand.text}" fits`).toBe(false);

      expect(boxes.kbd.height, "the Cmd K badge is one line").toBeLessThanOrEqual(
        boxes.kbd.lineHeight + 10
      );
      expect(boxes.kbd.overflow, "the Cmd K badge fits").toBe(false);

      expect(boxes.groups.length).toBe(3);
      for (const group of boxes.groups) {
        expect(
          group.height,
          `group title "${group.text}" is one line`
        ).toBeLessThanOrEqual(group.lineHeight + 0.5);
        expect(group.overflow, `group title "${group.text}" fits the rail`).toBe(false);
      }
      expect(boxes.asideOverflow, "the sidebar does not scroll sideways at 1024").toBe(false);
    });
  }
});

test.describe("Page heading scale", () => {
  for (const { width, height, size } of [
    { width: 390, height: 844, size: "34px" },
    { width: 1024, height: 768, size: "34px" },
    { width: 1440, height: 900, size: "38px" },
  ]) {
    test(`every view's h1 is ${size} at ${width}px`, async ({ page, served }) => {
      await openDashboard(page, served);
      await page.setViewportSize({ width, height });

      for (const view of await getViews(page)) {
        await gotoView(page, served.origin, view.path);
        const h1 = page.getByRole("heading", { level: 1, name: view.h1, exact: true });
        await expect(h1).toBeVisible();

        const styles = await h1.evaluate((element) => {
          const style = getComputedStyle(element);
          const header = element.closest("header");
          return {
            fontSize: style.fontSize,
            headerBorder: header ? getComputedStyle(header).borderBottomWidth : "none",
          };
        });
        expect(styles.fontSize, `${view.path} h1 size`).toBe(size);
        if (styles.headerBorder !== "none") {
          expect(styles.headerBorder, `${view.path} header has no bottom rule`).toBe("0px");
        }
      }
    });
  }

  test("the dark theme keeps the same page heading scale at 1024", async ({ page, served }) => {
    await page.emulateMedia({ colorScheme: "dark" });
    await openDashboard(page, served);
    await page.setViewportSize({ width: 1024, height: 768 });

    for (const view of await getViews(page)) {
      await gotoView(page, served.origin, view.path);
      const h1 = page.getByRole("heading", { level: 1, name: view.h1, exact: true });
      await expect(h1).toHaveCSS("font-size", "34px");
    }
  });
});

test.describe("KpiStrip at 390", () => {
  for (const path of ["/", "/tradeoffs", "/effects"]) {
    test(`${path} tiles start flush left in every wrapped row`, async ({ page, served }) => {
      await openDashboard(page, served);
      await page.setViewportSize({ width: 390, height: 844 });
      await gotoView(page, served.origin, path);

      const strip = await page.evaluate(() => {
        const isKpiGrid = (element: Element) => {
          if (!element.classList.contains("grid")) return false;
          if (!element.classList.contains("grid-cols-2")) return false;
          if (element.children.length < 2) return false;
          return Array.from(element.children).every((tile) =>
            Array.from(tile.querySelectorAll("span")).some((span) =>
              span.className.includes("uppercase")
            )
          );
        };
        const grid = Array.from(document.querySelectorAll("div")).find(isKpiGrid);
        if (!grid) throw new Error("no KpiStrip grid on this view");
        const card = grid.parentElement as HTMLElement;
        const rows = new Map<number, HTMLElement[]>();
        for (const tile of Array.from(grid.children) as HTMLElement[]) {
          const top = Math.round(tile.getBoundingClientRect().top);
          rows.set(top, [...(rows.get(top) ?? []), tile]);
        }
        return {
          cardBorder: getComputedStyle(card).borderTopWidth,
          rows: Array.from(rows.values()).map((row) => ({
            count: row.length,
            borderLeft: getComputedStyle(row[0]!).borderLeftWidth,
            paddingLeft: getComputedStyle(row[0]!).paddingLeft,
          })),
          cardOverflow: grid.scrollWidth > card.clientWidth + 1,
          pageOverflow:
            document.documentElement.scrollWidth > document.documentElement.clientWidth,
        };
      });

      expect(strip.cardBorder, "the strip is one bordered surface card").toBe("1px");
      expect(strip.rows.length, "the tiles wrap onto more than one row").toBeGreaterThan(1);
      for (const row of strip.rows) {
        expect(row.borderLeft, "no dangling left border at the row start").toBe("0px");
        expect(row.paddingLeft, "the row start is flush with the card").toBe("0px");
      }
      expect(strip.cardOverflow).toBe(false);
      expect(strip.pageOverflow).toBe(false);
    });
  }
});

test.describe("Main gutter and active nav", () => {
  test("the 1024px main gutter is 21px and expands to 32px at 1440", async ({ page, served }) => {
    await openDashboard(page, served);

    const paddingAt = async (width: number, height: number) => {
      await page.setViewportSize({ width, height });
      await gotoView(page, served.origin, "/");
      return page.evaluate(() => {
        const wrapper = document.querySelector<HTMLElement>("main#content > div")!;
        const style = getComputedStyle(wrapper);
        return { left: style.paddingLeft, right: style.paddingRight, top: style.paddingTop };
      });
    };

    const compact = await paddingAt(1024, 768);
    expect(compact.left).toBe("21px");
    expect(compact.right).toBe("21px");
    expect(compact.top).toBe("24px");

    const wide = await paddingAt(1440, 900);
    expect(wide.left).toBe("32px");
    expect(wide.right).toBe("32px");
  });

  test("dark mode active nav is solid green with white text", async ({ page, served }) => {
    await page.emulateMedia({ colorScheme: "dark" });
    await page.setViewportSize({ width: 1440, height: 900 });
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/");

    const active = page
      .locator('aside[aria-label="Workspace sidebar"] nav a[aria-current="page"]')
      .first();
    await expect(active).toBeVisible();
    const colors = await active.evaluate((element) => {
      const style = getComputedStyle(element);
      return { background: style.backgroundColor, text: style.color };
    });
    expect(colors.background).toBe("rgb(0, 118, 87)");
    expect(colors.text).toBe("rgb(255, 255, 255)");
  });
});
