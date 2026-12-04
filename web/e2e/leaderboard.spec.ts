import { test, expect, openDashboard, getFixturePath } from "./fixtures";
import { gotoView, apiGet } from "./helpers";
import { formatCount } from "../src/lib/format";

const ROWS = '[role="rowgroup"][aria-label="Leaderboard rows"]';
const BODY_ROWS = `${ROWS} [role="row"]:not([aria-rowindex="1"])`;
// The shared ScrollRegion is the table's one scroller (horizontal and vertical).
const SCROLLER = '[role="region"][aria-label="Leaderboard table"]';

/** The first metric's point estimate (the text before " [") is fully on screen. */
async function expectPointEstimateVisible(page: import("@playwright/test").Page) {
  const scroller = page.locator(SCROLLER);
  expect(await scroller.evaluate((el) => el.scrollLeft)).toBe(0);
  const box = (await scroller.boundingBox())!;
  const value = page.locator(`${BODY_ROWS} [data-metric] [data-metric-value]`).first();
  await expect(value).toBeVisible();
  const geometry = await value.evaluate((el, right) => {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    const node = walker.nextNode();
    if (!(node instanceof Text)) {
      return { fits: false, left: 0, right: 0, width: 0, limit: Number(right), text: "no text node" };
    }
    const raw = node.textContent ?? "";
    const cut = raw.indexOf(" [");
    const range = document.createRange();
    range.setStart(node, 0);
    range.setEnd(node, cut < 0 ? raw.length : cut);
    const rect = range.getBoundingClientRect();
    return {
      fits: rect.width > 0 && rect.left >= 0 && rect.right <= Number(right),
      left: rect.left,
      right: rect.right,
      width: rect.width,
      limit: Number(right),
      text: raw.slice(0, 40),
    };
  }, box.x + box.width);
  expect(
    geometry.fits,
    `the point estimate is visible at first paint ${JSON.stringify(geometry)}`
  ).toBe(true);
}


function stackOf(
  item: { options?: Record<string, string> | null },
  factors: string[]
): string {
  const options = item.options ?? {};
  const parts = factors
    .filter((f) => f in options && options[f] !== null && options[f] !== undefined)
    .map((f) => `${f}=${options[f]}`);
  return parts.length > 0 ? parts.join(", ") : "unknown";
}

test.describe("Leaderboard rows, forest plot and pinned columns (CTO 48L)", () => {
  test("one line per row: 44 px rows, no pctl chip, no clipped metric cell", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/leaderboard");

    // CTO 48L: the bordered [pctl] chip on every rank cell is gone.
    await expect(page.getByRole("button", { name: /pctl/i })).toHaveCount(0);

    // Every rendered data row is one 44 px line high (prototype tbody td).
    const rows = page.locator(BODY_ROWS);
    const rowCount = await rows.count();
    expect(rowCount).toBeGreaterThan(0);
    const rowHeights = new Set<number>();
    for (let i = 0; i < rowCount; i++) {
      const box = await rows.nth(i).boundingBox();
      expect(box, `row ${i} has a box`).not.toBeNull();
      expect(box!.height, `row ${i} is one line high`).toBe(44);
      rowHeights.add(box!.height);
    }
    // One rhythm for the whole body: no row is taller than the others.
    expect(rowHeights.size, "every row shares the prototype height").toBe(1);

    // Each metric cell shows its whole value (point and interval) without
    // clipping, and its interval bar is at most 6 px tall.
    const cells = page.locator('[data-metric]');
    const cellCount = await cells.count();
    expect(cellCount).toBeGreaterThan(0);
    for (let i = 0; i < cellCount; i++) {
      const cell = cells.nth(i);
      const fits = await cell.evaluate(
        (el) => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight
      );
      expect(fits, `metric cell ${i} shows its whole value`).toBe(true);
      const bar = cell.locator("[data-interval-bar]");
      if ((await bar.count()) > 0) {
        const barBox = await bar.first().boundingBox();
        expect(barBox!.height).toBeLessThanOrEqual(6.5);
      }
    }

    // The setup table leads and the forest plot follows it; the parallel
    // profiles chart is gone.
    await expect(page.locator('[data-chart="leaderboard-forest"]')).toHaveCount(1);
    await expect(page.locator('[data-chart="leaderboard-parallel"]')).toHaveCount(0);
    await expect(page.getByText("Parallel profiles")).toHaveCount(0);
  });

  test("the last column is reachable in full and the scroll cue marks more to the right", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/leaderboard");

    const scroller = page.locator(SCROLLER);
    const overflow = await scroller.evaluate(
      (el) => el.scrollWidth - el.clientWidth
    );
    expect(overflow, "the table scrolls sideways").toBeGreaterThan(0);

    // At the left edge the right-edge fade says more is to the right.
    await expect(page.locator('[data-scroll-fade="right"]')).toHaveCount(1);
    await expect(page.locator('[data-scroll-fade="left"]')).toHaveCount(0);

    await scroller.evaluate((el) => {
      el.scrollLeft = el.scrollWidth;
    });
    await expect
      .poll(() => scroller.evaluate((el) => el.scrollLeft))
      .toBeGreaterThan(0);

    // The last header and the last cell end inside the scroll region: nothing
    // is cut mid-text, and the header keeps a readable label.
    const headers = page.locator('[role="columnheader"]');
    const lastHeader = headers.last();
    await expect(lastHeader).not.toBeEmpty();
    const scrollerBox = (await scroller.boundingBox())!;
    const headerBox = (await lastHeader.boundingBox())!;
    expect(headerBox.x + headerBox.width).toBeLessThanOrEqual(
      scrollerBox.x + scrollerBox.width + 1
    );
    const lastCell = page.locator(BODY_ROWS).first().locator('[role="cell"]').last();
    const cellBox = (await lastCell.boundingBox())!;
    expect(cellBox.x + cellBox.width).toBeLessThanOrEqual(
      scrollerBox.x + scrollerBox.width + 1
    );

    // Nothing more to the right: the right cue is gone and the left one shows it.
    await expect(page.locator('[data-scroll-fade="right"]')).toHaveCount(0);
    await expect(page.locator('[data-scroll-fade="left"]')).toHaveCount(1);
  });

  test("the first preference metric is visible at first paint at 1024 and 1440", async ({
    page,
    served,
  }) => {
    for (const viewport of [
      { name: "1024x768", width: 1024, height: 768 },
      { name: "1440x900", width: 1440, height: 900 },
    ]) {
      await page.setViewportSize(viewport);
      await openDashboard(page, served);
      await gotoView(page, served.origin, "/leaderboard");

      const scrollerBox = (await page.locator(SCROLLER).boundingBox())!;
      const documentOverflow = await page.evaluate(
        () =>
          document.documentElement.scrollWidth -
          document.documentElement.clientWidth
      );
      expect(
        documentOverflow,
        `the page itself does not scroll sideways at ${viewport.name}`
      ).toBeLessThanOrEqual(0);
      // Rank and the configuration (first factor, with every other option on
      // its options line) are visible beside the first metric column.
      const results = await apiGet(page, "/api/results");
      const factorKeys = Object.keys(results.factors ?? {});
      for (const column of ["rank", "configuration"]) {
        const headerBox = (await page
          .locator(`[role="columnheader"][data-column="${column}"]`)
          .first()
          .boundingBox())!;
        expect(
          headerBox.x + headerBox.width,
          `${column} is visible at first paint at ${viewport.name}`
        ).toBeLessThanOrEqual(scrollerBox.x + scrollerBox.width + 1);
      }

      // The merged cell keeps every factor value on screen: the leading factor
      // as the setup's name, the rest on its options line (prototype setup-name).
      const firstItem = (await apiGet(page, "/api/leaderboard?limit=1")).items[0];
      const configCell = page
        .locator(`${BODY_ROWS} [role="cell"][data-column="configuration"]`)
        .first();
      await expect(configCell).toBeVisible();
      if (factorKeys.length > 0) {
        await expect(configCell).toContainText(
          String((firstItem.options ?? {})[factorKeys[0]])
        );
        for (const factor of factorKeys.slice(1)) {
          await expect(configCell).toContainText(
            String((firstItem.options ?? {})[factor])
          );
        }
      }
      // No per-factor column survives the merge, so nothing is hidden by it.
      await expect(
        page.locator('[role="columnheader"][data-column="model"]')
      ).toHaveCount(0);

      // At 1440x900 all default prototype columns fit without sideways clipping.
      if (viewport.width === 1440) {
        const scrollerOverflow = await page
          .locator(SCROLLER)
          .evaluate((el) => el.scrollWidth - el.clientWidth);
        expect(scrollerOverflow, "all prototype columns fit at 1440x900").toBeLessThanOrEqual(1);
      }

      await expectPointEstimateVisible(page);
    }
  });

  test("at 1440 the table's scrollWidth never exceeds its clientWidth", async ({
    page,
    served,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/leaderboard");

    const scroller = page.locator(SCROLLER);
    const widths = await scroller.evaluate((el) => ({
      scrollWidth: el.scrollWidth,
      clientWidth: el.clientWidth,
    }));
    expect(
      widths.scrollWidth,
      `the table does not scroll sideways at 1440 (${widths.scrollWidth} <= ${widths.clientWidth})`
    ).toBeLessThanOrEqual(widths.clientWidth);

    // And the last column really is on screen, not just inside the total width.
    const scrollerBox = (await scroller.boundingBox())!;
    const lastHeaderBox = (await page.locator('[role="columnheader"]').last().boundingBox())!;
    expect(lastHeaderBox.x + lastHeaderBox.width).toBeLessThanOrEqual(
      scrollerBox.x + scrollerBox.width + 1
    );
  });

  test("the whole first metric column is on screen at 1024 and 1440, with the sideways hint", async ({
    page,
    served,
  }) => {
    for (const viewport of [
      { name: "1024x768", width: 1024, height: 768 },
      { name: "1440x900", width: 1440, height: 900 },
    ]) {
      await page.setViewportSize(viewport);
      await openDashboard(page, served);
      await gotoView(page, served.origin, "/leaderboard");

      const scrollerBox = (await page.locator(SCROLLER).boundingBox())!;
      const metricCell = page.locator(`${BODY_ROWS} [data-metric]`).first();
      const box = (await metricCell.boundingBox())!;
      expect(
        box.x + box.width,
        `the whole first metric column is visible at ${viewport.name}`
      ).toBeLessThanOrEqual(scrollerBox.x + scrollerBox.width + 1);
      const fits = await metricCell.evaluate(
        (el) =>
          el.scrollWidth <= el.clientWidth &&
          el.scrollHeight <= el.clientHeight
      );
      expect(fits, `the metric cell holds its value at ${viewport.name}`).toBe(
        true
      );

      // The rank column is a column, not the table: it is narrower than the
      // metric it precedes.
      const rankBox = (await page
        .locator(`[role="columnheader"][data-column="rank"]`)
        .first()
        .boundingBox())!;
      expect(rankBox.width).toBeLessThan(box.width);
      if (viewport.width < 1280) {
        expect(rankBox.width).toBeLessThanOrEqual(160);
      }

      // The gesture is named where the fade alone is easy to miss.
      const hint = page.getByText("Scroll sideways to see every column.");
      if (viewport.width < 1280) {
        await expect(hint).toBeVisible();
      } else {
        await expect(hint).toBeHidden();
      }
    }
  });

  test("forest marker words are never truncated, at 1024 or 1440", async ({
    page,
    served,
  }) => {
    for (const viewport of [
      { name: "1024x768", width: 1024, height: 768 },
      { name: "1440x900", width: 1440, height: 900 },
    ]) {
      await page.setViewportSize(viewport);
      await openDashboard(page, served);
      await gotoView(page, served.origin, "/leaderboard");

      const words = page.locator("[data-marker-words]").first();
      await expect(words).toBeVisible();
      await expect(words).toContainText(/rank 1/);
      // The words are a non-shrinking sibling: they render in full.
      const fits = await words.evaluate(
        (el) => el.scrollWidth <= el.clientWidth
      );
      expect(fits, `marker words fit at ${viewport.name}`).toBe(true);
    }
  });

  test("the table's scroll region is keyboard focusable and pans with the arrow keys", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/leaderboard");

    const scroller = page.locator(SCROLLER);
    await scroller.focus();
    expect(
      await scroller.evaluate((el) => el === document.activeElement),
      "the scroll region takes keyboard focus"
    ).toBe(true);

    // The card clips its content (rounded corners), so the shared focus ring
    // must be drawn inside the region or it would be invisible.
    await page.keyboard.press("Shift+Tab");
    await page.keyboard.press("Tab");
    expect(
      await scroller.evaluate((el) => el === document.activeElement),
      "Tab returns to the region"
    ).toBe(true);
    expect(
      await scroller.evaluate((el) => getComputedStyle(el).boxShadow),
      "the focus ring is drawn inside the clipped card"
    ).toContain("inset");

    await page.keyboard.press("ArrowRight");
    await expect
      .poll(() => scroller.evaluate((el) => el.scrollLeft))
      .toBeGreaterThan(0);
    await page.keyboard.press("ArrowDown");
    await expect
      .poll(() => scroller.evaluate((el) => el.scrollTop))
      .toBeGreaterThan(0);
  });

  test("the pinned rank + configuration pair sits end to end at every scroll offset", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/leaderboard?hide=harness");

    // Factors are folded into the configuration cell, so there is no per-factor
    // offset to recompute: the pinned pair is fixed at two columns.
    const rank = page.locator('[data-column="rank"]').last();
    const config = page
      .locator('[role="cell"][data-column="configuration"]')
      .last();
    await expect(rank).toBeVisible();
    await expect(config).toBeVisible();

    const contiguous = async (label: string) => {
      const rankBox = (await rank.boundingBox())!;
      const configBox = (await config.boundingBox())!;
      expect(
        Math.abs(configBox.x - (rankBox.x + rankBox.width)),
        `rank and configuration abut ${label}`
      ).toBeLessThanOrEqual(1);
    };

    // At scrollLeft 0 the configuration starts exactly where rank ends.
    await contiguous("at scrollLeft 0");

    // The pair stays contiguous (and pinned) while the rest scrolls sideways.
    const scroller = page.locator(SCROLLER);
    await scroller.evaluate((el) => {
      el.scrollLeft = Math.round((el.scrollWidth - el.clientWidth) / 2);
    });
    await expect
      .poll(() => scroller.evaluate((el) => el.scrollLeft))
      .toBeGreaterThan(0);
    const rankX = (await rank.boundingBox())!.x;
    const configX = (await config.boundingBox())!.x;
    await contiguous("after a sideways scroll");
    // Sticky, not merely adjacent: the pair has not moved with the columns.
    expect((await rank.boundingBox())!.x).toBeCloseTo(rankX, 0);
    expect((await config.boundingBox())!.x).toBeCloseTo(configX, 0);

    // Hiding a data column (a metric) leaves no gap either: the pair is still
    // adjacent in the grid.
    await gotoView(page, served.origin, "/leaderboard?hide=net_value_per_month");
    await expect(
      page.locator('[role="columnheader"][data-column="net_value_per_month"]')
    ).toHaveCount(0);
    await contiguous("with a hidden metric column");
  });

  test("forest plot renders in ECharts with stack buttons, config id hover, and round money ticks", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    const factors: string[] = results.factors ? Object.keys(results.factors) : [];

    await gotoView(page, served.origin, "/leaderboard?sort=net_value_per_month&order=desc");

    const lb = await apiGet(page, "/api/leaderboard?sort=net_value_per_month&order=desc&limit=20");
    const forest = page.locator('[data-chart="leaderboard-forest"]');
    await expect(forest).toHaveCount(1);
    const chartImg = forest.locator('[role="img"]');
    await expect(chartImg.locator("canvas").first()).toBeVisible();

    const forestRows = forest.locator("button");
    await expect(forestRows).toHaveCount(Math.min(20, lb.items.length));

    const first = lb.items[0];
    await expect(forestRows.first()).toContainText(stackOf(first, factors));
    // Rank 1 is marked by shape and words wherever it falls in the sorted page.
    await expect(forest.getByText(/rank 1/).first()).toBeVisible();
    const title = await forestRows.first().getAttribute("title");
    expect(title).toContain(first.config_id);

    // Money axis ticks in ECharts are round dollars, never odd cents.
    const axisCheck = await chartImg.evaluate((el) => {
      const opt = (el as any).__fmChart?.getOption();
      const xAxis = opt?.xAxis?.[0];
      if (!xAxis) return null;
      const fmt = xAxis.axisLabel?.formatter;
      const step = xAxis.interval;
      const min = xAxis.min;
      const max = xAxis.max;
      const labels: string[] = [];
      if (typeof fmt === "function" && typeof step === "number" && step > 0) {
        for (let v = min; v <= max + step * 1e-6; v += step) {
          labels.push(fmt(v));
        }
      }
      return { step, labels };
    });
    expect(axisCheck).not.toBeNull();
    expect(axisCheck!.labels.length).toBeGreaterThan(1);
    for (const label of axisCheck!.labels) {
      expect(label).toMatch(/^\$[\d,]+\.00$/);
    }
  });

  test("every forest interval is carried by the ECharts plot with the 12 px visibility note (V-M1)", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/leaderboard?sort=net_value_per_month&order=desc");

    const forest = page.locator('[data-chart="leaderboard-forest"]');
    const chartImg = forest.locator('[role="img"]');
    await expect(chartImg.locator("canvas").first()).toBeVisible();

    const intervalData = await chartImg.evaluate((el) => {
      const opt = (el as any).__fmChart?.getOption();
      const series = (opt?.series ?? []).find((s: any) => s.id === "intervals");
      return series?.data ?? [];
    });
    expect(intervalData.length, "the plot draws intervals for the measured rows").toBeGreaterThan(0);
    expect(intervalData.every((entry: number[]) => entry[4] === 1)).toBe(true);

    // The reader is told the drawn span is floored; exact bounds stay reachable.
    await expect(
      forest.getByText(/Intervals narrower than 12 px are drawn at 12 px/)
    ).toBeVisible();
  });

  test("the forest plot scales inside its column on a narrow phone (V2-8)", async ({
    page,
    served,
  }) => {
    for (const width of [390, 320]) {
      await page.setViewportSize({ width, height: 844 });
      await openDashboard(page, served);
      await gotoView(page, served.origin, "/leaderboard");

      const chart = page.locator('[data-chart="leaderboard-forest"]');
      const chartBox = (await chart.boundingBox())!;
      const canvas = chart.locator('[role="img"] canvas').first();
      await expect(canvas).toBeVisible();
      const canvasBox = (await canvas.boundingBox())!;
      expect(canvasBox.width).toBeLessThanOrEqual(chartBox.width + 1);
    }
  });

  test("the table's rows are owned by a rowgroup, and each row says how it opens (S-M1, S-m1, S-m4)", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/leaderboard");

    const tableChildren = await page
      .locator('[role="table"]')
      .evaluate((table) =>
        Array.from(table.children).map((child) => child.getAttribute("role"))
      );
    expect(
      tableChildren,
      "no generic wrapper sits between the table and its rowgroups"
    ).toEqual(["rowgroup", "rowgroup"]);

    const row = page.locator(BODY_ROWS).first();
    await expect(row).toHaveAttribute(
      "aria-description",
      "Press Enter to open this configuration"
    );

    // The percentile trigger may be named because it is a control, not a
    // generic element.
    const trigger = page
      .getByLabel(/search estimate percentiles/)
      .first();
    await expect(trigger).toBeVisible();
    await expect(trigger).toHaveAttribute("role", "button");
  });

  test("the accessible summary describes the rows it draws (H13)", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/leaderboard");

    const summary = page.locator('[data-chart="leaderboard-forest"] p.sr-only');
    await expect(summary).toContainText("among the first 20 rows in API order");
  });
});

test.describe("Leaderboard combined recommended/incumbent marker (52L F5)", () => {
  // This fixture's recommendation is the incumbent at rank 7, inside the plot.
  test.use({ resultsFile: getFixturePath("g16-null-cost.json") });

  test("a recommended incumbent reads as both, and the legend names only drawn markers", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    expect(
      results.recommendation?.config_id,
      "this fixture recommends the incumbent"
    ).toBe(results.incumbent?.config_id);

    await gotoView(page, served.origin, "/leaderboard");

    const forest = page.locator('[data-chart="leaderboard-forest"]');
    const combinedWords = forest
      .locator("[data-marker-words]")
      .filter({ hasText: "recommended, incumbent" })
      .first();
    await expect(combinedWords).toBeVisible();
    await expect(combinedWords).toHaveText("recommended, incumbent");
    const wordsFit = await combinedWords.evaluate(
      (el) => el.scrollWidth <= el.clientWidth
    );
    expect(wordsFit, "the combined marker is not truncated").toBe(true);

    const legend = page.locator("[data-forest-legend]");
    await expect(legend).toContainText("recommended, incumbent");
    const seriesIds = await forest.locator('[role="img"]').evaluate((el) =>
      ((el as any).__fmChart?.getOption()?.series ?? []).map((s: any) => s.id)
    );
    expect(seriesIds).not.toContain("incumbent");
    expect(seriesIds).toContain("recommended");

    // The rank cell says the same on one line, unclipped.
    const full = page.locator('[data-rank-combined="full"]').first();
    await expect(full).toBeVisible();
    await expect(full).toHaveText("recommended · incumbent");
    const fits = await full.evaluate(
      (el) => el.scrollWidth <= el.clientWidth
    );
    expect(fits, "the combined badge is not clipped").toBe(true);
  });

  test("the rank column keeps the phone's row and the combined badge is short, unclipped", async ({
    page,
    served,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/leaderboard");

    const rankCell = page.locator(`${BODY_ROWS} [data-column="rank"]`).first();
    await expect(rankCell).toBeVisible();
    const box = (await rankCell.boundingBox())!;
    expect(
      box.width,
      "the rank column leaves the phone most of its row"
    ).toBeLessThanOrEqual(170);

    const combined = page.locator('[data-rank-combined="short"]').first();
    await expect(combined).toBeVisible();
    await expect(combined).toHaveText("rec · inc");
    // The full words stay available as the accessible description on hover.
    await expect(combined).toHaveAttribute("title", "recommended · incumbent");
    const clipping = await page
      .locator(`${BODY_ROWS} [data-column="rank"]`)
      .evaluateAll(
        (cells) => cells.filter((cell) => cell.scrollWidth > cell.clientWidth).length
      );
    expect(clipping, "no rank cell is clipped on a phone").toBe(0);
  });
});

test.describe("Leaderboard on a fixture without intervals (V-M1)", () => {
  // Every row of this fixture carries a point estimate and no interval.
  test.use({ resultsFile: getFixturePath("g16-null-cost.json") });

  test("the chart section is titled for what it draws", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/leaderboard");

    const forest = page.locator('[data-chart="leaderboard-forest"]');
    await expect(forest).toHaveCount(1);
    const intervalFlags = await forest.locator('[role="img"]').evaluate((el) => {
      const opt = (el as any).__fmChart?.getOption();
      const s = (opt?.series ?? []).find((x: any) => x.id === "intervals");
      return (s?.data ?? []).map((d: number[]) => d[4]);
    });
    expect(intervalFlags.every((f: number) => f === 0)).toBe(true);
    await expect(
      page.getByRole("heading", { name: /^Point estimates: / })
    ).toBeVisible();
    await expect(
      page.getByRole("heading", { name: /^Confidence intervals: / })
    ).toHaveCount(0);
  });
});

test.describe("Leaderboard on the 3,000-row fixture", () => {
  test.use({ resultsFile: getFixturePath("g3000-plain.json") });

  test("the first preference metric is visible at first paint on a five-factor stack", async ({
    page,
    served,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/leaderboard");

    const results = await apiGet(page, "/api/results");
    expect(Object.keys(results.factors ?? {})).toHaveLength(5);
    await expectPointEstimateVisible(page);
  });

  test("the virtualiser keeps a fixed row height while scrolling", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/leaderboard");

    const total = (await apiGet(page, "/api/leaderboard?limit=1")).total;
    expect(total, "the large fixture has thousands of rows").toBeGreaterThan(1000);
    await expect(
      page.getByText(`${formatCount(total)} configurations`)
    ).toBeVisible();

    const scroller = page.locator(SCROLLER);
    const heights = async () => {
      return page.locator(BODY_ROWS).evaluateAll((nodes) =>
        nodes.map((node) => (node as HTMLElement).style.height)
      );
    };
    const atTop = await heights();
    expect(atTop.length).toBeGreaterThan(0);
    for (const height of atTop) {
      expect(height).toBe("44px");
    }

    for (let pass = 0; pass < 3; pass++) {
      await scroller.evaluate((el) => {
        el.scrollTop += el.clientHeight;
      });
      await expect
        .poll(async () => (await scroller.evaluate((el) => el.scrollTop)))
        .toBeGreaterThan(0);
      // The virtualiser keeps the one fixed row height while scrolling.
      await expect
        .poll(async () => {
          const scrolled = await heights();
          return scrolled.length > 0 && scrolled.every((h) => h === "44px");
        })
        .toBe(true);
      const rowBox = await page.locator(BODY_ROWS).first().boundingBox();
      expect(rowBox!.height, "fixed row height on the 3,000-row fixture").toBe(44);
    }
  });
});

test.describe("Leaderboard setup dialogs are native modals (TABLES fix 3)", () => {
  /** Focus enters the modal, Tab cycles inside it, Escape closes it and focus returns. */
  async function expectNativeModal(
    page: import("@playwright/test").Page,
    opener: import("@playwright/test").Locator
  ) {
    await opener.focus();
    await opener.click();

    const dialog = page.locator("dialog[open]");
    await expect(dialog).toBeVisible();
    expect(
      await dialog.evaluate((el) => el.contains(document.activeElement)),
      "focus moves into the dialog on open"
    ).toBe(true);

    const focusables = dialog.locator(
      'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'
    );
    const count = await focusables.count();
    expect(count, "the dialog has focusable controls").toBeGreaterThan(0);

    const readFocus = () =>
      page.evaluate(() => {
        const dialogEl = document.querySelector("dialog[open]");
        const el = document.activeElement as HTMLElement | null;
        const selector =
          'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])';
        const controls = dialogEl
          ? Array.from(dialogEl.querySelectorAll<HTMLElement>(selector))
          : [];
        return {
          inside: !!dialogEl && !!el && dialogEl.contains(el),
          tag: el?.tagName ?? "",
          isFirst: controls.length > 0 && el === controls[0],
          isLast: controls.length > 0 && el === controls[controls.length - 1],
        };
      });

    /**
     * The native dialog may park focus on <body> for the one step of a wrap.
     * Any other non-control stop, or a second body step, is a focus leak.
     */
    const wrapStep = async (key: "Tab" | "Shift+Tab") => {
      await page.keyboard.press(key);
      let focus = await readFocus();
      if (focus.tag === "BODY") {
        await page.keyboard.press(key);
        focus = await readFocus();
      }
      expect(focus.tag, `${key} wrap lands on a control, not <body>`).not.toBe("BODY");
      expect(focus.inside, `${key} wrap lands inside the dialog`).toBe(true);
      return focus;
    };

    expect((await readFocus()).isFirst, "focus lands on the first control").toBe(true);

    const backwards = await wrapStep("Shift+Tab");
    expect(
      backwards.isLast,
      "Shift+Tab from the first control wraps to the last control in the dialog"
    ).toBe(true);

    // Forward from the last control wraps back to the first, inside only.
    const forwards = await wrapStep("Tab");
    expect(
      forwards.isFirst,
      "the wrap returns to the first control in the dialog"
    ).toBe(true);

    // The rest of the cycle, last control included, never leaves the dialog.
    for (let step = 1; step < count; step++) {
      await page.keyboard.press("Tab");
      const focus = await readFocus();
      expect(
        focus.inside,
        `Tab ${step + 1} of the cycle stays inside the dialog`
      ).toBe(true);
    }

    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(opener, "focus returns to the opener").toBeFocused();
  }

  test("Inspect: native focus containment, Escape close and focus restore", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/leaderboard");

    await expectNativeModal(
      page,
      page.getByRole("button", { name: "Inspect rank 1 details", exact: true }).first()
    );
  });

  test("Compare: native focus containment, Escape close and focus restore", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/leaderboard");

    await page.getByLabel("Select rank 1 for comparison").check();
    await page.getByLabel("Select rank 2 for comparison").check();
    await expectNativeModal(
      page,
      page.getByRole("button", { name: "Compare 2", exact: true })
    );
  });
});

test.describe("Leaderboard configuration column pinning (TABLES fix 3)", () => {
  test("the configuration cell stays pinned at 1024 and 390 while the table scrolls sideways", async ({
    page,
    served,
  }) => {
    for (const viewport of [
      { name: "1024x768", width: 1024, height: 768 },
      { name: "390x844", width: 390, height: 844 },
    ]) {
      await page.setViewportSize(viewport);
      await openDashboard(page, served);
      await gotoView(page, served.origin, "/leaderboard");

      const scroller = page.locator(SCROLLER);
      const config = page
        .locator(`${BODY_ROWS} [role="cell"][data-column="configuration"]`)
        .first();
      const scrollerBox = (await scroller.boundingBox())!;
      const before = (await config.boundingBox())!;
      expect(
        before.x,
        `the configuration starts at the pinned left edge at ${viewport.name}`
      ).toBeGreaterThanOrEqual(scrollerBox.x - 1);
      expect(before.x).toBeLessThanOrEqual(scrollerBox.x + 100);

      const overflow = await scroller.evaluate(
        (el) => el.scrollWidth - el.clientWidth
      );
      expect(overflow, `the table scrolls sideways at ${viewport.name}`).toBeGreaterThan(0);
      await scroller.evaluate((el) => {
        el.scrollLeft = el.scrollWidth;
      });
      await expect
        .poll(() => scroller.evaluate((el) => el.scrollLeft))
        .toBeGreaterThan(0);

      const after = (await config.boundingBox())!;
      expect(
        after.x,
        `the configuration cell stays pinned after scrolling at ${viewport.name}`
      ).toBeCloseTo(before.x, 0);
      expect(after.x).toBeLessThanOrEqual(scrollerBox.x + 100);
    }
  });
});


