import { test, expect, openDashboard } from "./fixtures";
import { gotoView, apiGet } from "./helpers";
import { formatMetric } from "../src/lib/format";

async function chartSeries(page: Parameters<typeof gotoView>[0], labelPrefix: string) {
  const chart = page.locator(`[role="img"][aria-label^="${labelPrefix}"]`);
  await expect(chart.locator("canvas").first()).toBeVisible();
  return chart;
}

function dataValues(data: any[]): Array<[number, number]> {
  return data.map((point: any) =>
    Array.isArray(point) ? point : point.value
  ) as Array<[number, number]>;
}

test.describe("Trade-offs and factor effects", () => {
  test("trade-off marks and axes equal /api/tradeoff", async ({ page, served }) => {
    await openDashboard(page, served);
    const tradeoff = await apiGet(page, "/api/tradeoff");
    const recommended = tradeoff.items.find((item: any) => item.is_recommended);
    const incumbent = tradeoff.items.find((item: any) => item.is_incumbent);
    expect(recommended, "the toy fixture has a recommended configuration").toBeDefined();
    expect(incumbent, "the toy fixture has an incumbent configuration").toBeDefined();

    await gotoView(page, served.origin, "/tradeoffs");
    const chart = await chartSeries(page, "Trade-offs");

    const series = await chart.evaluate((el) => {
      const instance = (el as any).__fmChart;
      return instance.getOption().series.map((item: any) => ({
        id: item.id,
        data: item.data,
      }));
    });

    const recommendedSeries = series.find((item: any) => item.id === "recommended");
    const incumbentSeries = series.find((item: any) => item.id === "incumbent");
    expect(dataValues(recommendedSeries.data)).toEqual([
      [recommended.x.value, recommended.y.value],
    ]);
    // When the same configuration is both, it is drawn once as a pin in the
    // recommended series; otherwise the incumbent has its own diamond series.
    const expectedIncumbent =
      incumbent.config_id === recommended.config_id
        ? []
        : [[incumbent.x.value, incumbent.y.value]];
    expect(dataValues(incumbentSeries.data)).toEqual(expectedIncumbent);

    // F2: static intervals stay off until "Show all intervals" is switched on.
    const intervalSeries = series.find((item: any) => item.id === "intervals-recommended");
    expect(intervalSeries.data).toEqual([]);
    const otherIntervals = series.find((item: any) => item.id === "intervals-other");
    expect(otherIntervals.data).toEqual([]);

    // Axis titles use the display label and unit once; a rate is shown in percent.
    const axes = await chart.evaluate((el) => {
      const instance = (el as any).__fmChart;
      return instance.getOption();
    });
    expect(axes.yAxis[0].name).toContain("Monthly cost");
    expect(axes.xAxis[0].name).toMatch(/Correctness \(%\)/);

    // Switching "Show all intervals" on draws error bars on both axes without clipping.
    await page.getByRole("switch", { name: "Show all intervals" }).click();
    await expect
      .poll(async () =>
        chart.evaluate((el) => {
          const instance = (el as any).__fmChart;
          const rec = instance
            .getOption()
            .series.find((item: any) => item.id === "intervals-recommended");
          return rec?.data?.length ?? 0;
        })
      )
      .toBeGreaterThan(0);
  });

  test("the legend toggles a series with the keyboard", async ({ page, served }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/tradeoffs");
    const chart = await chartSeries(page, "Trade-offs");

    const seriesLength = (id: string) =>
      chart.evaluate((el, seriesId) => {
        const instance = (el as any).__fmChart;
        const series = instance
          .getOption()
          .series.find((item: any) => item.id === seriesId);
        return series?.data?.length ?? 0;
      }, id);

    const toggle = page.getByRole("button", {
      name: "Recommended",
      exact: true,
    });
    await expect(toggle).toHaveAttribute("aria-pressed", "true");
    expect(await seriesLength("recommended")).toBeGreaterThan(0);

    await toggle.focus();
    await page.keyboard.press("Enter");
    await expect(toggle).toHaveAttribute("aria-pressed", "false");
    await expect.poll(() => seriesLength("recommended")).toBe(0);

    await page.keyboard.press("Space");
    await expect(toggle).toHaveAttribute("aria-pressed", "true");
    await expect.poll(() => seriesLength("recommended")).toBeGreaterThan(0);
  });

  test("trade-off table pages the /api/tradeoff array", async ({ page, served }) => {
    await openDashboard(page, served);
    const tradeoff = await apiGet(page, "/api/tradeoff");
    const leaderboardRequests: string[] = [];
    page.on("request", (request) => {
      if (request.url().includes("/api/leaderboard")) {
        leaderboardRequests.push(request.url());
      }
    });

    await gotoView(page, served.origin, "/tradeoffs?view=table");
    const rows = page.locator("table tbody tr");

    const assertPage = async (items: any[]) => {
      await expect(rows).toHaveCount(items.length);
      for (let i = 0; i < items.length; i++) {
        const row = rows.nth(i);
        await expect(
          row.getByRole("link", { name: items[i].config_id })
        ).toBeVisible();
        await expect(row.locator('td[data-column="pareto"]')).toHaveText(
          items[i].pareto ? "on the frontier" : "no"
        );
      }
    };

    await assertPage(tradeoff.items.slice(0, 25));

    await page.getByRole("button", { name: "Next" }).click();
    await expect(page).toHaveURL(/offset=25/);
    await assertPage(tradeoff.items.slice(25, 50));
    expect(leaderboardRequests, "the table no longer joins /api/leaderboard").toEqual([]);
  });

  test("F2: Show all intervals adds the ordinary intervals, keeps every point and lives in the URL", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const tradeoff = await apiGet(page, "/api/tradeoff");
    await gotoView(page, served.origin, "/tradeoffs");
    const chart = await chartSeries(page, "Trade-offs");

    const seriesData = (id: string) =>
      chart.evaluate((el, seriesId) => {
        const instance = (el as any).__fmChart;
        const series = instance
          .getOption()
          .series.find((item: any) => item.id === seriesId);
        return series?.data ?? [];
      }, id);

    expect(await seriesData("intervals-other")).toEqual([]);

    const plotted = tradeoff.items.filter(
      (item: any) => item.x.value !== null && item.y.value !== null
    );
    const drawn = await chart.evaluate((el) => {
      const instance = (el as any).__fmChart;
      return instance
        .getOption()
        .series.filter((item: any) => item.type === "scatter")
        .reduce((sum: number, item: any) => sum + item.data.length, 0);
    });
    expect(drawn).toBe(plotted.length);

    const toggle = page.getByRole("switch", { name: "Show all intervals" });
    await expect(toggle).toHaveAttribute("aria-checked", "false");
    await toggle.click();
    await expect(page).toHaveURL(/intervals=all/);
    await expect(toggle).toHaveAttribute("aria-checked", "true");
    await expect
      .poll(async () => (await seriesData("intervals-other")).length)
      .toBeGreaterThan(0);

    await page.reload();
    await page.waitForSelector("[data-ready]");
    await expect(
      page.getByRole("switch", { name: "Show all intervals" })
    ).toHaveAttribute("aria-checked", "true");
  });

  test("F3: the Highlighted points list moves the chart highlight and opens the configuration", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const tradeoff = await apiGet(page, "/api/tradeoff");
    const results = await apiGet(page, "/api/results");

    const highlighted = tradeoff.items.filter(
      (item: any) =>
        item.x.value !== null &&
        item.y.value !== null &&
        (item.is_recommended || item.is_incumbent || item.pareto)
    );
    expect(highlighted.length).toBeGreaterThan(1);

    await gotoView(page, served.origin, "/tradeoffs");
    await chartSeries(page, "Trade-offs");

    const list = page.getByRole("list", { name: "Highlighted points" });
    const buttons = list.getByRole("button");
    await expect(buttons).toHaveCount(highlighted.length);
    // One tab stop for the whole list (roving tabindex).
    expect(
      await buttons.evaluateAll(
        (els) => els.filter((el) => el.tabIndex === 0).length
      )
    ).toBe(1);

    await buttons.first().focus();
    await page.keyboard.press("ArrowDown");

    const second = highlighted[1];
    const factors: string[] = results.factors
      ? Object.keys(results.factors)
      : [];
    const stack = factors
      .filter((f) => f in second.options)
      .map((f) => `${f}=${second.options[f]}`)
      .join(", ");
    const tooltip = page.locator(".tradeoff-tooltip");
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText(stack);

    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(
      new RegExp(`/config/${second.config_id}$`)
    );
  });

  test("F4: the mobile table keeps the configuration column visible and fades at the scroll edge", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await page.setViewportSize({ width: 390, height: 844 });
    await gotoView(page, served.origin, "/tradeoffs?view=table");

    const region = page.getByRole("region", { name: "Trade-offs table" });
    const fade = page.locator('[data-scroll-fade="right"]');
    await expect(fade).toBeVisible();
    expect(
      await region.evaluate((el) => el.scrollWidth > el.clientWidth)
    ).toBe(true);

    const firstRow = page.locator("table tbody tr").first();
    const link = firstRow.getByRole("link");
    const header = page.getByRole("columnheader", { name: "Configuration" });
    await expect(header).toBeVisible();

    const regionBox = await region.boundingBox();
    await region.evaluate((el) => {
      el.scrollLeft = el.scrollWidth;
    });
    await expect.poll(() => fade.count()).toBe(0);
    await expect(page.locator('[data-scroll-fade="left"]')).toHaveCount(1);

    const linkBox = await link.boundingBox();
    expect(regionBox && linkBox).toBeTruthy();
    expect(linkBox!.x).toBeGreaterThanOrEqual(regionBox!.x - 1);
    expect(linkBox!.x).toBeLessThan(regionBox!.x + 120);

    // The identity cell itself is not clipped.
    expect(
      await firstRow
        .locator("td")
        .first()
        .evaluate((el) => el.scrollWidth <= el.clientWidth + 1)
    ).toBe(true);
  });

  test("factor effect dots and values equal /api/results.factor_effects", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    expect(results.factor_effects, "the toy fixture carries factor effects").not.toBeNull();
    const metricInfo = results.metrics.find(
      (metric: any) => metric.name === results.factor_effects.metric
    );

    await gotoView(page, served.origin, "/effects");

    for (const [factor, data] of Object.entries<any>(results.factor_effects.factors)) {
      const panel = page.locator(`[data-effect-factor="${factor}"]`).first();
      await expect(panel).toHaveAttribute("data-effect-range", String(data.range));
      await expect(panel).toContainText(formatMetric(data.range, metricInfo));

      // The drawn dots are the API's option means, in the API's key order.
      const drawn = await panel.locator('[role="img"]').evaluate((el) => {
        const instance = (el as any).__fmChart;
        const series = instance
          .getOption()
          .series.find((item: any) => item.id === "mean");
        return series.data.map((point: any) => ({
          option: point.item.option,
          value: point.value[0],
        }));
      });
      expect(drawn).toEqual(
        Object.entries<number>(data.by_option).map(([name, mean]) => ({
          option: name,
          value: mean,
        }))
      );
    }

    // One compact panel per factor, two columns at desktop width.
    const panels = page.locator("[data-effect-factor]");
    await expect(panels).toHaveCount(Object.keys(results.factor_effects.factors).length);
    const first = await panels.nth(0).boundingBox();
    const second = await panels.nth(1).boundingBox();
    expect(first && second && Math.abs(first.y - second.y) < 1).toBe(true);

    await page.setViewportSize({ width: 390, height: 844 });
    const firstMobile = await panels.nth(0).boundingBox();
    const secondMobile = await panels.nth(1).boundingBox();
    expect(firstMobile && secondMobile && secondMobile.y > firstMobile.y).toBe(true);
  });

  test("F5: the range row spans the API's option extremes and its label stays off the axis", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    const metricInfo = results.metrics.find(
      (metric: any) => metric.name === results.factor_effects.metric
    );
    await gotoView(page, served.origin, "/effects");

    const panels = page.locator("[data-effect-factor]");
    const count = await panels.count();
    expect(count).toBeGreaterThan(0);

    for (let i = 0; i < count; i++) {
      const panel = panels.nth(i);
      const factor = (await panel.getAttribute("data-effect-factor"))!;
      const data = results.factor_effects.factors[factor];
      const values: number[] = Object.values(data.by_option);
      const lo = Math.min(...values);
      const hi = Math.max(...values);

      const range = await panel.locator('[role="img"]').evaluate((el) => {
        const instance = (el as any).__fmChart;
        return instance
          .getOption()
          .series.find((series: any) => series.id === "range").data;
      });
      // A single-valued factor draws one tick, not a zero-length line.
      expect(range.map((point: any) => point[0])).toEqual(
        lo === hi ? [lo] : [lo, hi]
      );

      // The range wording is panel text above the plot, never a chart label
      // that can land on an axis tick.
      const label = panel.getByText(
        `range ${formatMetric(data.range, metricInfo)}`,
        { exact: true }
      );
      await expect(label).toBeVisible();
      const labelBox = await label.boundingBox();
      const plotBox = await panel.locator('[role="img"]').boundingBox();
      expect(
        labelBox && plotBox && labelBox.y + labelBox.height <= plotBox.y + 1
      ).toBe(true);
    }
  });

  test("all effect panels draw their shared axis with one domain", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/effects");

    const panels = page.locator("[data-effect-factor]");
    const count = await panels.count();
    expect(count).toBeGreaterThan(1);

    const domains = await panels.evaluateAll((els) =>
      els.map((el) => {
        const chart = el.querySelector('[role="img"]') as any;
        const option = chart.__fmChart.getOption();
        return {
          min: option.xAxis[0].min,
          max: option.xAxis[0].max,
          splitNumber: option.xAxis[0].splitNumber,
        };
      })
    );
    for (const domain of domains) {
      expect(domain).toEqual(domains[0]);
    }

    // Panels in one grid row share a top and a height, so their plots line up.
    const rows = new Map<number, number[]>();
    for (let i = 0; i < count; i++) {
      const panelBox = await panels.nth(i).boundingBox();
      expect(panelBox, `panel ${i} has a box`).toBeTruthy();
      const top = Math.round(panelBox!.y);
      rows.set(top, [...(rows.get(top) ?? []), panelBox!.height]);
    }
    expect(rows.size, "the grid has more than one row").toBeGreaterThan(1);
    for (const heights of rows.values()) {
      expect(Math.max(...heights) - Math.min(...heights)).toBeLessThanOrEqual(1);
    }
  });


  test("all effect panels draw their shared axis on one baseline", async ({ page, served }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/effects");

    const panels = page.locator("[data-effect-factor]");
    const count = await panels.count();
    expect(count).toBeGreaterThan(1);

    // Panels in one grid row have the same top and height, so their plots line up.
    const rows = new Map<number, number[]>();
    for (let i = 0; i < count; i++) {
      const panel = panels.nth(i);
      const panelBox = await panel.boundingBox();
      const plotBox = await panel.locator('[role="img"]').boundingBox();
      expect(panelBox, `panel ${i} has a box`).toBeTruthy();
      expect(plotBox, `panel ${i} has a visible plot`).toBeTruthy();
      // The plot sits inside its own panel: the panel padding is 12 px + 1 px border.
      expect(plotBox!.y).toBeGreaterThan(panelBox!.y);
      expect(plotBox!.y + plotBox!.height).toBeLessThanOrEqual(
        panelBox!.y + panelBox!.height
      );
      const top = Math.round(panelBox!.y);
      rows.set(top, [...(rows.get(top) ?? []), plotBox!.y]);
    }
    expect(rows.size, "the grid has more than one row").toBeGreaterThan(1);
    for (const ys of rows.values()) {
      expect(Math.max(...ys) - Math.min(...ys)).toBeLessThanOrEqual(1);
    }
  });

  test("N1: at 390 the chart comes first and the point list is a closed disclosure", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await page.setViewportSize({ width: 390, height: 844 });
    await gotoView(page, served.origin, "/tradeoffs");

    const chart = await chartSeries(page, "Trade-offs");
    const details = page.locator("details", { hasText: "Highlighted points" });
    await expect(details).toBeVisible();
    expect(await details.evaluate((el) => (el as HTMLDetailsElement).open)).toBe(false);

    const chartBox = await chart.boundingBox();
    const detailsBox = await details.boundingBox();
    expect(chartBox && detailsBox).toBeTruthy();
    expect(chartBox!.y).toBeLessThan(detailsBox!.y);
    // At 390 px the KPI strip and controls fill the first 844 px (the prototype
    // layout; see n1-390-first-viewport.png in the ticket's ui-audit folder), so
    // the plot cannot start above the fold. It still fits whole in one viewport.
    expect(chartBox!.height).toBeLessThanOrEqual(844);
    expect(chartBox!.width).toBeLessThanOrEqual(390);

    await details.locator("summary").click();
    await expect(page.getByRole("list", { name: "Highlighted points" })).toBeVisible();
  });

  test("the 390 legend wraps its keys inline", async ({ page, served }) => {
    await openDashboard(page, served);
    await page.setViewportSize({ width: 390, height: 844 });
    await gotoView(page, served.origin, "/tradeoffs");

    const group = page.getByRole("group", { name: "Chart legend" });
    await expect(group).toBeVisible();
    const children = group.locator(":scope > *");
    const count = await children.count();
    const widths = await children.evaluateAll((els) =>
      els.map((child) => (child as HTMLElement).getBoundingClientRect().width)
    );
    expect(widths.length).toBeGreaterThan(3);
    // Keys are compact chips, not one full-width key per row.
    expect(Math.min(...widths)).toBeLessThan(
      (await group.boundingBox())!.width * 0.5
    );
    // At least two keys share a row.
    const tops = await children.evaluateAll((els) =>
      els.map((el) => Math.round(el.getBoundingClientRect().top))
    );
    expect(new Set(tops).size).toBeLessThan(count);
  });

  test("N2: table view hides the chart-only switch and legend", async ({ page, served }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/tradeoffs?view=table");

    await expect(page.getByRole("table")).toBeVisible();
    await expect(
      page.getByRole("switch", { name: "Show all intervals" })
    ).toHaveCount(0);
    await expect(page.getByRole("group", { name: "Chart legend" })).toHaveCount(0);
    // The axis selects do change the table, so they stay.
    await expect(page.getByRole("combobox", { name: "X axis" })).toBeVisible();
  });

  test("N3: only the focused or highlighted point is marked selected, never a fallback", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const tradeoff = await apiGet(page, "/api/tradeoff");
    // The highest-cost ordinary point, well clear of the frontier decoration.
    const ordinary = tradeoff.items
      .filter(
        (item: any) =>
          item.x.value !== null &&
          item.y.value !== null &&
          !item.is_recommended &&
          !item.is_incumbent
      )
      .sort((a: any, b: any) => b.y.value - a.y.value)[0];
    expect(ordinary, "the toy fixture has a plotted ordinary point").toBeDefined();

    await gotoView(page, served.origin, "/tradeoffs");
    const chart = await chartSeries(page, "Trade-offs");
    const buttons = page
      .getByRole("list", { name: "Highlighted points" })
      .getByRole("button");

    await expect
      .poll(async () =>
        buttons.evaluateAll((els) =>
          els.filter((el) => el.getAttribute("aria-current") === "true").length
        )
      )
      .toBe(0);
    const tabStopBefore = await buttons.evaluateAll((els) => {
      const index = els.findIndex((el) => el.tabIndex === 0);
      return els[index]?.getAttribute("data-config-id") ?? null;
    });

    // Hovering an ordinary point highlights it on the chart, not a decision chip.
    const pixel = await chart.evaluate((el, value) => {
      const instance = (el as any).__fmChart;
      return instance.convertToPixel({ xAxisIndex: 0, yAxisIndex: 0 }, value);
    }, [ordinary.x.value, ordinary.y.value]);
    const box = await chart.boundingBox();
    await page.mouse.move(box!.x + pixel[0], box!.y + pixel[1]);
    await expect(page.locator(".tradeoff-tooltip")).toBeVisible();

    expect(
      await buttons.evaluateAll((els) =>
        els.filter((el) => el.getAttribute("aria-current") === "true").length
      )
    ).toBe(0);
    expect(
      await buttons.evaluateAll((els) => {
        const index = els.findIndex((el) => el.tabIndex === 0);
        return els[index]?.getAttribute("data-config-id") ?? null;
      })
    ).toBe(tabStopBefore);
    // The list's own live region stays silent when the hovered point is not in it.
    expect(
      await page
        .getByRole("list", { name: "Highlighted points" })
        .evaluate((el) => el.nextElementSibling?.textContent ?? "")
    ).toBe("");

    // Focus (keyboard) does select the chip.
    await buttons.nth(1).focus();
    await expect(buttons.nth(1)).toHaveAttribute("aria-current", "true");
    expect(
      await buttons.evaluateAll((els) =>
        els.filter((el) => el.getAttribute("aria-current") === "true").length
      )
    ).toBe(1);
  });

  test("N4: Escape and leaving the list dismiss the pinned tooltip and its intervals", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/tradeoffs");
    const chart = await chartSeries(page, "Trade-offs");
    const buttons = page
      .getByRole("list", { name: "Highlighted points" })
      .getByRole("button");

    const intervalCount = () =>
      chart.evaluate((el) => {
        const series = (el as any).__fmChart
          .getOption()
          .series.find((item: any) => item.id === "intervals-highlight");
        return series?.data?.length ?? 0;
      });

    await buttons.first().focus();
    await expect(page.locator(".tradeoff-tooltip")).toBeVisible();
    expect(await intervalCount()).toBeGreaterThan(0);

    await page.keyboard.press("Escape");
    await expect(page.locator(".tradeoff-tooltip")).toBeHidden();
    await expect.poll(intervalCount).toBe(0);

    // Escape left the focus on the first chip, so move it to re-highlight.
    await buttons.nth(1).focus();
    await expect(page.locator(".tradeoff-tooltip")).toBeVisible();
    await page.getByRole("combobox", { name: "X axis" }).focus();
    await expect(page.locator(".tradeoff-tooltip")).toBeHidden();
    await expect.poll(intervalCount).toBe(0);
  });

  test("N5: the Chart|Table switch is the only table affordance", async ({ page, served }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/tradeoffs");
    await chartSeries(page, "Trade-offs");

    // The duplicate "Show as table" link under the chart is gone; the switch stays.
    await expect(
      page.getByRole("button", { name: "Show as table", exact: true })
    ).toHaveCount(0);

    const tableTab = page.getByRole("tab", { name: "Table" });
    await tableTab.focus();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/view=table/);
    await expect(page.getByRole("table")).toBeVisible();
  });

  test("N6: at 390 the controls share a baseline and the plot uses the card width", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await page.setViewportSize({ width: 390, height: 844 });
    await gotoView(page, served.origin, "/tradeoffs");
    const chart = await chartSeries(page, "Trade-offs");

    const xSelect = await page
      .getByRole("combobox", { name: "X axis" })
      .boundingBox();
    const ySelect = await page
      .getByRole("combobox", { name: "Y axis" })
      .boundingBox();
    const toggle = await page
      .getByRole("switch", { name: "Show all intervals" })
      .boundingBox();
    const badge = await page
      .getByText("search estimate (optimistic)")
      .boundingBox();
    expect(xSelect && ySelect && toggle && badge).toBeTruthy();
    // The two axis selects share a row; the badge and switch share the next.
    expect(Math.abs(xSelect!.y - ySelect!.y)).toBeLessThanOrEqual(1);
    expect(
      Math.abs(badge!.y + badge!.height / 2 - (toggle!.y + toggle!.height / 2))
    ).toBeLessThanOrEqual(2);
    // Both rows start at the same left edge instead of drifting.
    expect(Math.abs(badge!.x - xSelect!.x)).toBeLessThanOrEqual(1);
    expect(
      await page
        .locator("#x-axis-select")
        .evaluate((el) => el.closest("div.flex-wrap")!.scrollWidth <=
          el.closest("div.flex-wrap")!.clientWidth + 1)
    ).toBe(true);

    // The grid, not the axis furniture, takes most of the canvas.
    const ratio = await chart.evaluate((el) => {
      const instance = (el as any).__fmChart;
      const grid = instance.getModel().getComponent("grid").coordinateSystem;
      return grid.getRect().width / el.clientWidth;
    });
    expect(ratio).toBeGreaterThan(0.7);

    // No horizontal page scroll at a phone width.
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth)
    ).toBeLessThanOrEqual(390);
  });

  test("1b/4: the table is numbered, names Status, marks its sticky edge and says it scrolls", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await page.setViewportSize({ width: 390, height: 844 });
    await gotoView(page, served.origin, "/tradeoffs?view=table&offset=2");

    const headers = page.getByRole("columnheader");
    await expect(headers).toHaveText([
      "#",
      "Configuration",
      "Stack",
      "Status",
      "Correctness",
      "Monthly cost",
      "Pareto front",
    ]);

    const firstRow = page.locator("table tbody tr").first();
    // The page starts at offset 2, so its first row is row 3 of the API array.
    await expect(firstRow.locator('td[data-column="row"]')).toHaveText("3");

    // The sticky identity cell draws its own boundary.
    const stickyCell = firstRow.locator('td[data-column="configuration"]');
    expect(
      await stickyCell.evaluate((el) => getComputedStyle(el).borderRightWidth)
    ).not.toBe("0px");
    await expect(
      page.getByText("Scroll sideways to see every column.")
    ).toBeVisible();
  });
});
