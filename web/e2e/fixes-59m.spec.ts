import { test, expect, openDashboard } from "./fixtures";
import { apiGet, gotoView } from "./helpers";

/**
 * Task 59M: the three layout fixes outside the Leaderboard.
 * V2-12 one heading size per level, V2-3 a timestamp that fits at 390,
 * V2-11 a configuration overview that uses the page width at 1440.
 */

test.describe("59M layout fixes", () => {
  test("Stress & Reliability uses one computed heading size per level (V2-12)", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await page.setViewportSize({ width: 1440, height: 900 });
    await gotoView(page, served.origin, "/reliability");

    const sizes = await page.evaluate(() => {
      const levels: Record<string, string[]> = {};
      for (const level of [2, 3, 4]) {
        levels[level] = Array.from(
          document.querySelectorAll<HTMLElement>(`h${level}`)
        ).map((heading) => {
          const style = getComputedStyle(heading);
          return `${style.fontSize} ${style.fontWeight}`;
        });
      }
      return levels;
    });

    for (const level of ["2", "3", "4"]) {
      expect(sizes[level]!.length, `the page has h${level} headings`).toBeGreaterThan(0);
      expect(
        [...new Set(sizes[level])].length,
        `h${level} headings share one size and weight`
      ).toBe(1);
    }
  });

  test("the results timestamp is not cut at 390 and keeps the full text in title and AT (V2-3)", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await page.setViewportSize({ width: 390, height: 844 });
    await gotoView(page, served.origin, "/");

    const stamp = page.locator('header[role="banner"] span[title^="Results from"]').first();
    await expect(stamp).toBeVisible();

    const state = await stamp.evaluate((element) => {
      const children = Array.from(element.querySelectorAll("span"));
      const visible = children.find(
        (child) => child.getAttribute("aria-hidden") === "true" && child.offsetParent !== null
      );
      return {
        title: element.getAttribute("title"),
        text: element.textContent,
        clientWidth: element.clientWidth,
        scrollWidth: element.scrollWidth,
        visibleText: visible?.textContent ?? "",
        screenReaderText: children
          .filter((child) => child.className.includes("sr-only"))
          .map((child) => child.textContent),
      };
    });

    expect(state.scrollWidth, `"${state.visibleText}" fits its box`).toBeLessThanOrEqual(
      state.clientWidth
    );
    // The short visible form is a prefix-shorter copy; the tooltip and the
    // screen-reader text keep the whole sentence.
    expect(state.title).toMatch(/^Results from .+UTC$/);
    expect(state.visibleText).not.toBe(state.title);
    expect(state.title!.startsWith("Results from ")).toBe(true);
    expect(state.visibleText.length).toBeGreaterThan(0);
    expect(state.screenReaderText).toEqual([state.title]);
  });

  test("the configuration overview uses the page width at 1440 and stacks at 1024 (V2-11)", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    const configId =
      results?.recommendation?.config_id || results?.incumbent?.config_id;
    expect(configId).toBeTruthy();

    const boxesAt = async (width: number) => {
      await page.setViewportSize({ width, height: 900 });
      await gotoView(page, served.origin, `/config/${encodeURIComponent(configId)}?tab=overview`);
      return page.evaluate(() => {
        const root = document.querySelector("section[data-ready]")!;
        const box = (element: Element) => {
          const rect = element.getBoundingClientRect();
          return { x: rect.x, y: rect.y, right: rect.right, width: rect.width };
        };
        const section = (title: string) => {
          const heading = Array.from(document.querySelectorAll("h2")).find(
            (element) => element.textContent?.trim() === title
          );
          if (!heading) throw new Error(`no h2 "${title}"`);
          return heading.closest("section")!;
        };
        return {
          root: box(root),
          configuration: box(section("Configuration")),
          musts: box(section("Must statuses")),
          runs: box(section("Run counts")),
          entry: box(section("Search-log entry")),
        };
      });
    };

    const wide = await boxesAt(1440);
    // Two columns: the first two sections share a row, and the right column
    // reaches the page's content edge instead of leaving a wide empty band.
    expect(Math.abs(wide.configuration.y - wide.musts.y)).toBeLessThanOrEqual(2);
    expect(wide.musts.x).toBeGreaterThan(wide.configuration.x);
    expect(wide.entry.x).toBeGreaterThan(wide.runs.x);
    expect(Math.abs(wide.musts.right - wide.root.right)).toBeLessThanOrEqual(2);
    expect(wide.configuration.width).toBeGreaterThan(wide.root.width * 0.4);

    const narrow = await boxesAt(1024);
    // One column: each section starts below the previous one.
    expect(narrow.musts.y).toBeGreaterThan(narrow.configuration.y);
    expect(narrow.runs.y).toBeGreaterThan(narrow.musts.y);
  });
});
