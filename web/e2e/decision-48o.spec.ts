import { test, expect, openDashboard, getFixturePath } from "./fixtures";
import { apiGet, gotoView } from "./helpers";
import { formatComparisonValue } from "../src/lib/comparison";

test.use({ resultsFile: getFixturePath("toy.json") });

function rateNeeds(results: any): Array<{ name: string; need: any }> {
  return Object.entries<any>(results.headline?.rate_needs ?? {}).map(([name, need]) => ({
    name,
    need,
  }));
}

test.describe("decision pages (48O)", () => {
  test("Overview 'Copy as text' names the stacks exactly as the screen does", async ({
    page,
    served,
  }) => {
    await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    await gotoView(page, served.origin, "/");

    await page.getByRole("button", { name: "Copy as text" }).click();
    const copied = await page.evaluate(() => navigator.clipboard.readText());

    const verdict = results.confirmation?.verdict;
    if ((verdict === "REVIEW" || verdict === "BLOCK") && results.keep_incumbent) {
      // Blocker REVIEW-42/43 F1: the kept incumbent and the compared candidate,
      // never the incumbent twice under "Recommended".
      expect(copied).toContain("Incumbent (kept): ");
      expect(copied).toContain(`Candidate: `);
      expect(copied).toContain(`[${verdict}]`);
      expect(copied).not.toContain("Recommended:");
    } else if (results.outcome === "RECOMMEND") {
      expect(copied).toContain("Recommended: ");
      expect(copied).toContain("Incumbent: ");
    } else {
      // CTO: an outcome that is not RECOMMEND never says "Recommended".
      expect(copied).not.toContain("Recommended");
      if (results.incumbent?.options) {
        expect(copied).toContain("Incumbent: ");
      }
    }
  });

  test("Overview and Stress & Reliability state the unequal-weights line once per bound group", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");

    const groups: any[][] = [
      ...rateNeeds(results).map(({ need }) => [need.scenario_set, need.population]),
      ...(results.safety ? [[results.safety.scenario_set, results.safety.population]] : []),
    ];
    const expected = groups.reduce((total, group) => {
      const present = group.filter(Boolean);
      const widened = present.filter((scope) => scope.factor_up > 1.0);
      if (widened.length === 0) return total;
      // One line under the group when every bound shares the factor, else per bound.
      const shared =
        present.length === 2 &&
        present.every((scope) => scope.factor_up === widened[0].factor_up);
      return total + (shared ? 1 : widened.length);
    }, 0);

    test.skip(expected === 0, "this results file has equal weights everywhere");

    for (const view of ["/", "/reliability"]) {
      await gotoView(page, served.origin, view);
      // The reviewed Overview printed the same sentence four times; a shared
      // factor is now one line per group, not one per scope.
      await expect(page.locator("[data-weights-unequal]")).toHaveCount(expected);
    }
  });

  test("Stress & Reliability scope labels sit on one line, in line with their whiskers", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    await gotoView(page, served.origin, "/reliability");

    const charts = page.locator('[data-chart^="rate-need-"]');
    expect(await charts.count()).toBeGreaterThan(0);

    for (let index = 0; index < (await charts.count()); index++) {
      const rows = charts.nth(index).locator("[data-scope]");
      for (let rowIndex = 0; rowIndex < (await rows.count()); rowIndex++) {
        const row = rows.nth(rowIndex);
        const box = await row.boundingBox();
        expect(box, "the scope row is laid out").not.toBeNull();
        // No wrapping or clipping: the label, n/k and deciding chip fit the row.
        const overflow = await row.evaluate((element) => ({
          scrollHeight: element.scrollHeight,
          clientHeight: element.clientHeight,
          scrollWidth: element.scrollWidth,
          clientWidth: element.clientWidth,
        }));
        expect(overflow.scrollHeight, "the scope row is one line").toBeLessThanOrEqual(
          overflow.clientHeight + 1
        );
        expect(overflow.scrollWidth, "the scope row is not clipped").toBeLessThanOrEqual(
          overflow.clientWidth + 1
        );
        expect(box!.height, "the row keeps its 26px slot").toBeLessThanOrEqual(27);
      }
    }

    // The deciding scope still names the API's label and both scopes are present.
    const firstNeed = rateNeeds(results)[0]?.need;
    if (firstNeed) {
      await expect(
        page.getByText(firstNeed.scenario_set.label, { exact: false }).first()
      ).toBeVisible();
      await expect(
        page.getByText(firstNeed.population.label, { exact: false }).first()
      ).toBeVisible();
    }
  });

  test("every bound chart renders via ECharts with both scopes, limit, and API values", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    await gotoView(page, served.origin, "/reliability");

    const violLimit: number | null =
      (results.demand?.must ?? []).find(
        (m: any) => m && typeof m === "object" && m.metric === "violation_rate"
      )?.max ?? null;

    const expectedBounds: Array<{
      name: string;
      limit: number | null;
      scenario_set: { lower: number; upper: number };
      population: { lower: number; upper: number };
    }> = [
      ...rateNeeds(results).map(({ name, need }) => ({
        name,
        limit: need.limit ?? null,
        scenario_set: need.scenario_set,
        population: need.population,
      })),
      ...(results.safety
        ? [
            {
              name: "violation_rate",
              limit: violLimit,
              scenario_set: results.safety.scenario_set,
              population: results.safety.population,
            },
          ]
        : []),
    ];

    expect(expectedBounds.length).toBeGreaterThan(0);
    await expect(page.locator('[data-chart^="rate-need-"]')).toHaveCount(
      expectedBounds.length
    );

    let limitsChecked = 0;
    for (const expected of expectedBounds) {
      const chart = page.locator(`[data-chart="rate-need-${expected.name}"]`);
      const img = chart.locator('[role="img"]').first();
      await expect(img.locator("canvas").first()).toBeVisible();

      for (const key of ["scenario_set", "population"] as const) {
        const scope = chart.locator(`[data-scope="${key}"]`).first();
        await expect(scope).toBeVisible();
        const lowerAttr = await scope.getAttribute("data-lower");
        const upperAttr = await scope.getAttribute("data-upper");
        expect(Number(lowerAttr)).toBeCloseTo(expected[key].lower, 6);
        expect(Number(upperAttr)).toBeCloseTo(expected[key].upper, 6);
      }

      const chartOption = await img.evaluate((el) => {
        const inst = (el as any).__fmChart;
        const opt = inst?.getOption();
        const series = opt?.series?.[0];
        return series
          ? {
              type: series.type,
              data: series.data,
              markLineData: series.markLine?.data ?? null,
            }
          : null;
      });
      expect(chartOption).not.toBeNull();
      expect(chartOption!.type).toBe("custom");
      expect(chartOption!.data).toHaveLength(2);
      expect(chartOption!.data[0][0]).toBe(0);
      expect(chartOption!.data[0][1]).toBeCloseTo(expected.scenario_set.lower * 100, 4);
      expect(chartOption!.data[0][2]).toBeCloseTo(expected.scenario_set.upper * 100, 4);
      expect(chartOption!.data[1][0]).toBe(1);
      expect(chartOption!.data[1][1]).toBeCloseTo(expected.population.lower * 100, 4);
      expect(chartOption!.data[1][2]).toBeCloseTo(expected.population.upper * 100, 4);

      if (expected.limit !== null) {
        expect(chartOption!.markLineData).toBeTruthy();
        expect(chartOption!.markLineData.length).toBeGreaterThan(0);
        expect(chartOption!.markLineData[0].xAxis).toBeCloseTo(expected.limit * 100, 4);
        limitsChecked++;
      }
    }
    expect(limitsChecked).toBeGreaterThan(0);

    // Also verify the Overview safety-bound chart matches results.safety for both scopes.
    if (results.safety) {
      await gotoView(page, served.origin, "/");
      const safetyChart = page.locator('[data-chart="rate-need-violation_rate"]').first();
      const safetyImg = safetyChart.locator('[role="img"]').first();
      await expect(safetyImg.locator("canvas").first()).toBeVisible();
      const safetyOption = await safetyImg.evaluate((el) => {
        const inst = (el as any).__fmChart;
        const series = inst?.getOption()?.series?.[0];
        return series ? { data: series.data } : null;
      });
      expect(safetyOption).not.toBeNull();
      expect(safetyOption!.data[0][1]).toBeCloseTo(results.safety.scenario_set.lower * 100, 4);
      expect(safetyOption!.data[0][2]).toBeCloseTo(results.safety.scenario_set.upper * 100, 4);
      expect(safetyOption!.data[1][1]).toBeCloseTo(results.safety.population.lower * 100, 4);
      expect(safetyOption!.data[1][2]).toBeCloseTo(results.safety.population.upper * 100, 4);
    }
  });

  test("Release Assurance dumbbell ticks are round steps, not raw domain ends", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/release");

    const charts = page.locator('[data-chart="confirmation-dumbbell"] [role="img"]');
    const chartCount = await charts.count();
    expect(chartCount).toBeGreaterThan(0);

    for (let i = 0; i < chartCount; i++) {
      const chart = charts.nth(i);
      await expect(chart.locator("canvas").first()).toBeVisible();

      const axisInfo = await chart.evaluate((el) => {
        const inst = (el as any).__fmChart;
        const opt = inst?.getOption();
        const xAxis = Array.isArray(opt?.xAxis) ? opt.xAxis[0] : opt?.xAxis;
        const axis = inst?.getModel?.().getComponent?.("xAxis", 0)?.axis;
        const viewLabels: Array<{ formattedLabel?: string; tickValue?: number }> =
          axis?.getViewLabels?.() ?? [];
        const scaleTicks: Array<{ value: number }> = axis?.scale?.getTicks?.() ?? [];
        return {
          min: xAxis?.min ?? null,
          max: xAxis?.max ?? null,
          interval: xAxis?.interval ?? null,
          labels: viewLabels.map((l) => l.formattedLabel ?? ""),
          ticks: scaleTicks.map((t) => t.value),
        };
      });

      expect(typeof axisInfo.interval).toBe("number");
      expect(axisInfo.interval).toBeGreaterThan(0);
      const intervalPct = Number(((axisInfo.interval as number) * 100).toPrecision(12));
      expect(Math.abs(intervalPct - Math.round(intervalPct))).toBeLessThan(1e-6);
      expect(Math.round(intervalPct) % 5).toBe(0);

      expect(axisInfo.labels.length).toBeGreaterThanOrEqual(3);
      for (const text of axisInfo.labels) {
        const number = Number(text.replace(/[%+\s]/g, ""));
        expect(Number.isFinite(number), `tick "${text}" is a number`).toBe(true);
        // Toy: 25% steps (relative) and 20 pp steps (absolute); unrounded ends
        // or intervals like -19.2 / +35.8 fail this check.
        expect(Math.abs(number - Math.round(number))).toBeLessThan(1e-6);
        expect(Math.round(Math.abs(number)) % 5, `tick "${text}" is a round step`).toBe(0);
      }

      for (let t = 1; t < axisInfo.ticks.length; t++) {
        expect(axisInfo.ticks[t] - axisInfo.ticks[t - 1]).toBeCloseTo(
          axisInfo.interval as number,
          6
        );
      }
    }
  });

  test("Release Assurance scorecard values carry their dimension's unit", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    const dims: Record<string, any> = results.confirmation?.compare?.dimensions ?? {};
    if (Object.keys(dims).length === 0) {
      test.skip(true, "this results file has no confirmation comparison");
    }
    await gotoView(page, served.origin, "/release");

    for (const [name, dim] of Object.entries<any>(dims)) {
      const row = page
        .getByRole("table", { name: "Confirmation scorecard" })
        .getByRole("row", { name: new RegExp(name) });
      await expect(row).toContainText(formatComparisonValue(name, dim.baseline, dim.unit));
      await expect(row).toContainText(formatComparisonValue(name, dim.candidate, dim.unit));
    }
  });
});
