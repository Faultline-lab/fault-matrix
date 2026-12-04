import { test, expect, openDashboard } from "./fixtures";
import { gotoView, apiGet, getViews } from "./helpers";
import {
  formatCount,
  formatCountBinding,
  formatMetric,
  formatInterval,
  formatNumber,
  formatRate,
} from "../src/lib/format";
import {
  comparisonUnit,
  formatComparisonChange,
  formatComparisonInterval,
} from "../src/lib/comparison";

function computeRecommendationSentence(results: any): string {
  const factors = results.factors ? Object.keys(results.factors) : [];
  const formatStack = (options?: Record<string, string> | null) => {
    if (!options) return "unknown";
    const parts = factors
      .filter((f) => f in options && options[f] !== undefined && options[f] !== null)
      .map((f) => `${f}=${options[f]}`);
    return parts.length > 0 ? parts.join(", ") : "unknown";
  };

  const stack = formatStack(results.recommendation?.options);
  const incumbent = formatStack(results.incumbent?.options);
  const runnerUp = formatStack(results.runner_up?.options);
  const verdict = results.confirmation?.verdict;

  // REVIEW/BLOCK: <stack> is the compared candidate named by the typed API
  // (confirmation.candidate is RunnerUp | null; older results files store null);
  // absent -> "unknown", never the incumbent and never message parsing (same
  // rule as lib/recommendation.ts).
  const compared = formatStack(results.confirmation?.candidate?.options);

  // 1. Best stack is the incumbent
  if (
    verdict === "SKIPPED" &&
    results.incumbent?.config_id &&
    results.recommendation?.config_id === results.incumbent.config_id
  ) {
    return `Keep ${incumbent}. It is still the best stack for your needs`;
  }

  // 2. SHIP
  if (verdict === "SHIP") {
    return `Ship ${stack}`;
  }

  // 3. REVIEW with incumbent
  if (verdict === "REVIEW" && results.incumbent) {
    return `Keep ${incumbent}. ${compared} looks better but is not proven yet`;
  }

  // 4. BLOCK with incumbent
  if (verdict === "BLOCK" && results.incumbent) {
    const rawDims = results.confirmation?.compare?.dimensions;
    let dimensions = "unknown";
    if (rawDims && typeof rawDims === "object") {
      const worseKeys = Object.entries(rawDims)
        .filter(([_, val]: any) => val?.label === "WORSE")
        .map(([key]) => key);
      if (worseKeys.length > 0) dimensions = worseKeys.join(", ");
    }
    return `Keep ${incumbent}. ${compared} is worse on: ${dimensions}`;
  }

  // 5. BLOCK without incumbent
  if (verdict === "BLOCK" && !results.incumbent) {
    return `No confident winner: ${stack} and ${runnerUp} could not be told apart on the held-out scenarios`;
  }

  // 6. UNDECIDED
  if (results.outcome === "UNDECIDED") {
    let need = "";
    let n: any = null;
    if (Array.isArray(results.holdout_needs)) {
      const unk = results.holdout_needs.find((item: any) => item.status === "unknown");
      if (unk && unk.metric) {
        need = unk.metric;
        n = unk.needed !== null && unk.needed !== undefined ? unk.needed : unk.note;
      }
    }
    if (!need && results.incumbent?.musts && Array.isArray(results.incumbent.musts)) {
      const unk = results.incumbent.musts.find((m: any) => m.status === "unknown");
      if (unk && unk.must) {
        need = unk.must;
        n = unk.runs_needed !== null && unk.runs_needed !== undefined ? unk.runs_needed : unk.note;
      }
    }
    if (need && n !== null && n !== undefined) {
      return `Not decided yet: ${need} needs about ${n} more runs`;
    }
    const msg = results.recommendation?.message ?? "";
    return msg
      ? msg.startsWith("Not decided yet")
        ? msg
        : `Not decided yet: ${msg}`
      : "Not decided yet";
  }

  // 7. NONE / PROVISIONAL fallback
  return results.recommendation?.message ?? "";
}

test.describe("Views Acceptance (acceptance 5)", () => {
  test("every view reaches data-ready and shows its h1", async ({ page, served }) => {
    await openDashboard(page, served);
    const views = await getViews(page);

    for (const view of views) {
      await gotoView(page, served.origin, view.path);
      const h1 = page.getByRole("heading", { level: 1, name: view.h1, exact: true });
      await expect(h1).toBeVisible();
      await expect(page.locator("[data-ready]")).toHaveCount(1);
    }
  });

  test("the Recommendation sentence matches rule output from /api/results", async ({    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    const expectedSentence = computeRecommendationSentence(results);

    await gotoView(page, served.origin, "/");
    await expect(page.getByText(expectedSentence, { exact: true })).toBeVisible();
  });

  test("held-out headline numbers on screen match /api/results formatted", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");

    await gotoView(page, served.origin, "/");

    if (results.headline) {
      // Scope to the Held-out headline section: the safety block prints the same counts on the toy.
      const headlineBlock = page
        .getByRole("heading", { name: "Held-out headline" })
        .locator("xpath=ancestor::section[1]");
      const expectedScenarios = `${formatCount(results.headline.scenarios)} scenarios`;
      const expectedRuns = `${formatCount(results.headline.runs)} runs`;

      await expect(headlineBlock.getByText(expectedScenarios)).toBeVisible();
      await expect(headlineBlock.getByText(expectedRuns)).toBeVisible();

      if (results.headline.metrics) {
        const metricsMap = new Map((results.metrics || []).map((m: any) => [m.name, m]));
        for (const [name, val] of Object.entries(results.headline.metrics)) {
          const info = metricsMap.get(name);
          const formatted = formatMetric(val as number, info as any);
          await expect(headlineBlock.getByText(formatted, { exact: true })).toBeVisible();
        }
      }
    } else if (results.headline_note) {
      await expect(page.getByText(results.headline_note)).toBeVisible();
    }
  });

  test("first 20 leaderboard rows on screen match /api/leaderboard?limit=20", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const [lb, results] = await Promise.all([
      apiGet(page, "/api/leaderboard?limit=20"),
      apiGet(page, "/api/results"),
    ]);

    await gotoView(page, served.origin, "/leaderboard");

    let firstPrefMetric: string | null = null;
    if (results.demand?.prefer && Array.isArray(results.demand.prefer) && results.demand.prefer.length > 0) {
      firstPrefMetric = results.demand.prefer[0].metric;
    }
    if (!firstPrefMetric && results.factor_effects?.metric) {
      firstPrefMetric = results.factor_effects.metric;
    }

    const firstPrefInfo = results.metrics?.find((m: any) => m.name === firstPrefMetric);

    const rows = page.locator(
      '[role="rowgroup"][aria-label="Leaderboard rows"] [role="row"]:not([aria-rowindex="1"])'
    );
    const countToCheck = Math.min(20, lb.items.length);

    for (let i = 0; i < countToCheck; i++) {
      const item = lb.items[i];
      const row = rows.nth(i);

      // Verify rank
      await expect(row).toContainText(String(item.rank));

      // Verify config options
      if (item.options) {
        for (const optVal of Object.values(item.options)) {
          if (optVal) {
            await expect(row).toContainText(String(optVal));
          }
        }
      }

      // Verify first preference metric value if present
      if (firstPrefMetric && item.metrics?.[firstPrefMetric]) {
        const metricObj = item.metrics[firstPrefMetric];
        const formatted = formatInterval(
          metricObj.value,
          metricObj.interval,
          (v) => formatMetric(v, firstPrefInfo)
        );
        await expect(row).toContainText(formatted);
      }
    }
  });

  test("one configuration detail page matches /api/config/{id}", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    let configId = results.recommendation?.config_id || results.incumbent?.config_id;
    if (!configId) {
      const lb = await apiGet(page, "/api/leaderboard?limit=1");
      configId = lb.items?.[0]?.config_id;
    }

    expect(configId).toBeTruthy();

    await gotoView(page, served.origin, `/config/${encodeURIComponent(configId)}`);
    const config = await apiGet(page, `/api/config/${encodeURIComponent(configId)}`);

    // Verify config id
    await expect(page.getByText(config.config_id, { exact: true }).first()).toBeVisible();

    // Verify rank
    expect(
      config.leaderboard,
      "the recommended configuration is fully measured"
    ).not.toBeNull();
    {
      await expect(
        page.getByText(String(config.leaderboard!.rank), { exact: true }).first()
      ).toBeVisible();
    }

    // Verify run total (Overview tab)
    const totalRunsFormatted = formatCount(config.runs.total);
    await expect(page.getByText(totalRunsFormatted).first()).toBeVisible();

    // Metrics live on the "Metrics & musts" tab (DESIGN 6.6).
    await page.getByRole("tab", { name: "Metrics & musts" }).click();
    {
      // Verify at least one metric with interval
      const metricEntries = Object.entries(config.leaderboard!.metrics || {});
      const withInterval = metricEntries.find(
        ([_, val]: any) => val?.value !== null && val?.value !== undefined && Array.isArray(val?.interval)
      );
      expect(withInterval, "no measured metric carries an interval").toBeDefined();
      {
        const [metricName, val]: [string, any] = withInterval!;
        const info = results.metrics?.find((m: any) => m.name === metricName);
        const formatted = formatInterval(
          val.value,
          val.interval,
          (x) => formatMetric(x, info)
        );
        await expect(page.getByText(formatted).first()).toBeVisible();
      }
    }
  });

  test("search-log count shown for each status with entries matches its API total (D2)", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/search-log");

    const statuses = [
      "survived",
      "stopped",
      "incompatible",
      "failed must",
      "lost to leader",
      "budget-cut",
      "not_run",
      "finalist",
      "fact must",
      "excluded",
      "proposed",
      "never proposed",
    ];

    // The filter now offers only statuses that have rows; a zero total is absent.
    for (const st of statuses) {
      const res = await apiGet(page, `/api/search-log?status=${encodeURIComponent(st)}&limit=1`);
      const expectedLabel = `${st} (${formatCount(res.total)})`;
      // Exact option text: "proposed (0)" must not also match "never proposed (0)".
      const optionTexts = await page.locator("#search-log-status option").allInnerTexts();
      if (res.total > 0) {
        expect(optionTexts).toContain(expectedLabel);
      } else {
        expect(optionTexts).not.toContain(expectedLabel);
      }
    }
  });

  test("no view scrolls the page sideways at 1280x800", async ({ page, served }) => {
    await openDashboard(page, served);

    const views = await getViews(page);
    for (const view of views) {
      await gotoView(page, served.origin, view.path);
      const widths = await page.evaluate(() => ({
        scroll: document.documentElement.scrollWidth,
        client: document.documentElement.clientWidth,
      }));
      expect(
        widths.scroll,
        `${view.name}: document scrollWidth ${widths.scroll} must not exceed clientWidth ${widths.client}`
      ).toBeLessThanOrEqual(widths.client);
    }
  });

  test("leaderboard shows every interval in full and keeps header and body aligned when scrolled sideways", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/leaderboard");

    // Metric headers carry aria-sort; their column indexes match the body cells.
    const headers = page.locator('[role="columnheader"]');
    const headerCount = await headers.count();
    const metricCols: number[] = [];
    for (let i = 0; i < headerCount; i++) {
      if ((await headers.nth(i).getAttribute("aria-sort")) !== null) {
        metricCols.push(i);
      }
    }
    expect(metricCols.length, "the leaderboard has metric columns").toBeGreaterThan(0);

    const body = page.locator('[role="rowgroup"][aria-label="Leaderboard rows"]');
    const scroller = page.locator('[role="region"][aria-label="Leaderboard table"]');
    const rows = body.locator(
      '[role="row"]:not([aria-rowindex="1"])'
    );
    const rowsToCheck = Math.min(10, await rows.count());
    expect(rowsToCheck, "at least one rendered leaderboard row").toBeGreaterThan(0);

    const checkValues = async (when: string) => {
      for (let r = 0; r < rowsToCheck; r++) {
        const cells = rows.nth(r).locator('[role="cell"]');
        for (const c of metricCols) {
          const cell = cells.nth(c);
          const text = (await cell.innerText()).trim();
          if (!text.includes("[")) continue; // no interval on this metric cell
          const fits = await cell.evaluate(
            (el) =>
              el.scrollWidth <= el.clientWidth &&
              el.scrollHeight <= el.clientHeight + 1
          );
          expect(
            fits,
            `row ${r} column ${c} shows its whole value "${text}" ${when}`
          ).toBe(true);
        }
      }
    };

    const columnLefts = async () => {
      const pairs: Array<{ header: number; body: number }> = [];
      for (const c of metricCols) {
        const headerBox = await headers.nth(c).boundingBox();
        const bodyBox = await rows.nth(0).locator('[role="cell"]').nth(c).boundingBox();
        pairs.push({ header: headerBox!.x, body: bodyBox!.x });
      }
      return pairs;
    };

    await checkValues("before scrolling");

    for (const pair of await columnLefts()) {
      expect(
        Math.abs(pair.header - pair.body),
        "header and body column left edges agree"
      ).toBeLessThanOrEqual(1);
    }

    await scroller.evaluate((el) => {
      el.scrollLeft = 300;
    });
    await expect
      .poll(() => scroller.evaluate((el) => el.scrollLeft))
      .toBeGreaterThan(0);

    for (const pair of await columnLefts()) {
      expect(
        Math.abs(pair.header - pair.body),
        "header and body stay aligned after scrolling sideways"
      ).toBeLessThanOrEqual(1);
    }

    await checkValues("after scrolling sideways");
  });

  test("Trade-offs draws the recommended marker above the other points at its own pixel", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    const tradeoff = await apiGet(page, "/api/tradeoff");
    const recommended = tradeoff.items.find((i: any) => i.is_recommended);
    expect(
      recommended,
      "the toy fixture has a recommended configuration"
    ).toBeDefined();

    await gotoView(page, served.origin, "/tradeoffs");

    const chart = page.locator('[role="img"][aria-label^="Trade-offs"]');
    await expect(chart.locator("canvas").first()).toBeVisible();

    // The chart exposes its ECharts instance so an API point can be turned into
    // the exact pixel its marker is painted at.
    const toPixel = (value: [number, number]) =>
      chart.evaluate(
        (el, v) =>
          (el as any).__fmChart?.convertToPixel(
            { xAxisIndex: 0, yAxisIndex: 0 },
            v
          ) as [number, number] | undefined,
        value
      );

    let pixel: [number, number] | null = null;
    await expect
      .poll(
        async () => {
          const p = await toPixel([recommended.x.value, recommended.y.value]);
          if (Array.isArray(p) && p.every((n) => Number.isFinite(n))) {
            pixel = p;
            return true;
          }
          return false;
        },
        { timeout: 10_000 }
      )
      .toBe(true);

    // The shell above the chart puts its lower half below the 800px viewport, and
    // a mouse move to an off-screen point paints no tooltip: scroll it in first.
    await chart.scrollIntoViewIfNeeded();
    const box = await chart.boundingBox();
    expect(box, "the chart has a box").not.toBeNull();
    await page.mouse.move(box!.x + pixel![0], box!.y + pixel![1]);

    const factors: string[] = results.factors ? Object.keys(results.factors) : [];
    const stack = factors
      .filter((f) => f in recommended.options)
      .map((f) => `${f}=${recommended.options[f]}`)
      .join(", ");

    // The highlighted marker is the topmost hit at its pixel: the tooltip names
    // its own configuration, not an ordinary point painted on top of it.
    const tooltip = page.locator(".tradeoff-tooltip");
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText(stack);
    await expect(tooltip).toContainText("recommended");
  });

  test("Trade-offs table lists /api/tradeoff items in the API's order and pages that array", async ({
    page,
    served,
  }) => {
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
    const pageSize = 25;
    const firstPage = tradeoff.items.slice(0, pageSize);
    await expect(rows).toHaveCount(firstPage.length);
    for (let i = 0; i < firstPage.length; i++) {
      const item = firstPage[i];
      const row = rows.nth(i);
      await expect(row.getByRole("link", { name: item.config_id })).toBeVisible();
      await expect(row.locator('td[data-column="pareto"]')).toHaveText(
        item.pareto ? "on the frontier" : "no"
      );
    }

    await page.getByRole("button", { name: "Next" }).click();
    await expect(page).toHaveURL(/offset=25/);
    const secondPage = tradeoff.items.slice(pageSize, pageSize * 2);
    await expect(rows).toHaveCount(secondPage.length);
    for (let i = 0; i < secondPage.length; i++) {
      const item = secondPage[i];
      const row = rows.nth(i);
      await expect(row.getByRole("link", { name: item.config_id })).toBeVisible();
      await expect(row.locator('td[data-column="pareto"]')).toHaveText(
        item.pareto ? "on the frontier" : "no"
      );
    }

    expect(leaderboardRequests, "the table no longer joins /api/leaderboard").toEqual([]);
  });

  test("Release Assurance numbers and sentence equal /api/results", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    await gotoView(page, served.origin, "/release");

    // The verdict sentence is the same rule output the Overview shows.
    await expect(
      page.getByText(computeRecommendationSentence(results), { exact: true })
    ).toBeVisible();

    if (results.headline) {
      const headline = page.getByRole("region", { name: "Held-out headline" });
      await expect(
        headline.getByText(`${formatCount(results.headline.scenarios)} scenarios`)
      ).toBeVisible();
      await expect(
        headline.getByText(`${formatCount(results.headline.runs)} runs`)
      ).toBeVisible();
    }

    // Every held-out need's bound is the API's own lower/upper in the API's format.
    for (const need of results.holdout_needs ?? []) {
      const expected = `[${formatRate(need.lower)}, ${formatRate(need.upper)}]`;
      await expect(
        page.getByText(expected, { exact: false }).first()
      ).toBeVisible();
    }
  });

  test("Stress & Reliability bounds and diagnostics equal /api/results", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    await gotoView(page, served.origin, "/reliability");

    for (const need of Object.values<any>(
      results.headline?.rate_needs ?? {}
    )) {
      // Both scopes are shown with the API's own n/k counts.
      for (const scope of [need.scenario_set, need.population]) {
        await expect(
          page
            .getByText(
              `[${formatRate(scope.lower)}, ${formatRate(scope.upper)}]`,
              { exact: false }
            )
            .first()
        ).toBeVisible();
        const counts =
          scope.k === null || scope.k === undefined
            ? `(n=${formatCount(scope.n)})`
            : `(n=${formatCount(scope.n)}, k${formatCountBinding(scope.k)})`;
        await expect(
          page.getByText(counts, { exact: false }).first()
        ).toBeVisible();
      }
      await expect(
        page.getByText(`limit ${formatRate(need.limit)}`, { exact: true }).first()
      ).toBeVisible();
    }

    if (results.diagnostics?.recommended?.race) {
      const split = results.diagnostics.recommended.race;
      await expect(
        page.getByText(formatNumber(split.sigma_w2 as number), { exact: true }).first()
      ).toBeVisible();
      await expect(
        page.getByText(formatNumber(split.icc as number), { exact: true }).first()
      ).toBeVisible();
    }
  });

  test("Release Assurance dumbbell rows carry the API's delta, interval and budget", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    const dims: Record<string, any> =
      results.confirmation?.compare?.dimensions ?? {};

    await gotoView(page, served.origin, "/release");

    const chart = page.locator('[data-chart="confirmation-dumbbell"]');
    const names = Object.keys(dims);
    if (names.length === 0) {
      await expect(
        page.getByText("Held-out confirmation was not executed for this run.")
      ).toBeVisible();
      return;
    }

    // Each unit group has its own axis; inside a group the API's order is kept.
    const unitOrder = ["relative", "points", "absolute"];
    const expectedOrder = unitOrder.flatMap((unit) =>
      names.filter((name) => comparisonUnit(name) === unit)
    );
    await expect(chart.locator("[data-dimension]")).toHaveCount(names.length);
    const shown = await chart
      .locator("[data-dimension]")
      .evaluateAll((elements) =>
        elements.map((element) => element.getAttribute("data-dimension"))
      );
    expect(shown).toEqual(expectedOrder);

    for (const name of names) {
      const dim = dims[name];
      const row = chart.locator(`[data-dimension="${name}"]`);
      await expect(row).toHaveAttribute(
        "data-delta",
        dim.delta === null ? "" : String(dim.delta)
      );
      await expect(row).toHaveAttribute(
        "data-budget",
        dim.budget === null ? "" : String(dim.budget)
      );
      if (Array.isArray(dim.ci)) {
        await expect(row).toHaveAttribute("data-ci-low", String(dim.ci[0]));
        await expect(row).toHaveAttribute("data-ci-high", String(dim.ci[1]));
      }
      if (dim.delta !== null) {
        await expect(row).toContainText(
          formatComparisonChange(name, dim.delta)
        );
      }
      const interval = formatComparisonInterval(name, dim.ci);
      if (interval) {
        await expect(row).toContainText(interval);
      }
      if (dim.label) {
        await expect(row).toContainText(dim.label);
      }
    }
  });

  test("Release Assurance consistency row prints percentage points, not percent", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    const dims: Record<string, any> =
      results.confirmation?.compare?.dimensions ?? {};
    const consistency = dims.consistency;
    if (!consistency || consistency.delta === null) {
      test.skip(true, "this results file has no consistency change");
      return;
    }

    await gotoView(page, served.origin, "/release");
    const row = page.locator('[data-dimension="consistency"]');

    // The API's 0.08333 is an absolute rate change: +8.3 pp, never +8.3%.
    await expect(row).toContainText(
      formatComparisonChange("consistency", consistency.delta)
    );
    const interval = formatComparisonInterval("consistency", consistency.ci);
    if (interval) {
      await expect(row).toContainText(interval);
    }
    if (Array.isArray(consistency.ci)) {
      await expect(row).not.toContainText(
        `[${formatRate(consistency.ci[0])}, ${formatRate(consistency.ci[1])}]`
      );
    }
  });

  test("Stress & Reliability drawn scope bounds equal /api/results", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    await gotoView(page, served.origin, "/reliability");

    for (const [name, need] of Object.entries<any>(
      results.headline?.rate_needs ?? {}
    )) {
      const chart = page.locator(`[data-chart="rate-need-${name}"]`);
      await expect(chart).toHaveCount(1);
      for (const key of ["scenario_set", "population"] as const) {
        const mark = chart.locator(`[data-scope="${key}"]`).first();
        await expect(mark).toHaveAttribute("data-lower", String(need[key].lower));
        await expect(mark).toHaveAttribute("data-upper", String(need[key].upper));
      }
      await expect(chart).toContainText(`limit ${formatRate(need.limit)}`);
    }

    if (results.safety) {
      const safetyChart = page.locator('[data-chart="rate-need-violation_rate"]');
      await expect(safetyChart).toHaveCount(1);
      await expect(
        safetyChart.locator('[data-scope="scenario_set"]').first()
      ).toHaveAttribute("data-lower", String(results.safety.scenario_set.lower));
      await expect(
        safetyChart.locator('[data-scope="population"]').first()
      ).toHaveAttribute("data-upper", String(results.safety.population.upper));
    }
  });

  test("leaderboard interval bars, forest plot and percentile tooltip use the API numbers", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const [lb, results] = await Promise.all([
      apiGet(page, "/api/leaderboard?limit=20"),
      apiGet(page, "/api/results"),
    ]);

    await gotoView(page, served.origin, "/leaderboard");

    // Every populated metric cell carries the A5 bar, inside its 0..100 track.
    const bars = page.locator("[data-metric] [data-interval-bar]");
    expect(await bars.count()).toBeGreaterThan(0);
    const geometry = await bars.first().evaluateAll((svgs) =>
      svgs.flatMap((svg) =>
        Array.from(svg.querySelectorAll("rect")).map((rect) => ({
          x: Number(rect.getAttribute("x")),
          width: Number(rect.getAttribute("width")),
        }))
      )
    );
    for (const rect of geometry) {
      expect(rect.x).toBeGreaterThanOrEqual(0);
      expect(rect.x + rect.width).toBeLessThanOrEqual(100);
    }

    // The forest draws the first 20 API rows, in order, above the table.
    const forest = page.locator('[data-chart="leaderboard-forest"]');
    await expect(forest).toHaveCount(1);
    const forestRows = forest.locator("button");
    await expect(forestRows).toHaveCount(Math.min(20, lb.items.length));
    await expect(forestRows.first()).toContainText(String(lb.items[0].rank));
    // The row reads as the stack; the config id is the hover text (CTO 48L).
    await expect(forestRows.first()).toHaveAttribute(
      "title",
      new RegExp(lb.items[0].config_id)
    );

    // The percentile tooltip (search estimate) shows the API's numbers, from
    // the latency and cost cells instead of a chip on every row (CTO 48L).
    const pctl = page.getByLabel(/search estimate percentiles/).first();
    if ((await pctl.count()) > 0) {
      await pctl.hover();
      await expect(
        page.getByText(/latency: p50 .* · p90 .* · p95 .* · p99 .* \(n=\d+\)/)
      ).toBeVisible();
      await page.keyboard.press("Escape");
    }

    // Clicking a forest row opens that configuration.
    await forestRows.first().click();
    await expect(page).toHaveURL(
      new RegExp(`/config/${lb.items[0].config_id}$`)
    );
    expect(results.metrics?.length ?? 0).toBeGreaterThan(0);
  });

  test("sidebar background and border run full page height and sticky sidebar fills left column when scrolled to bottom", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await page.setViewportSize({ width: 1440, height: 900 });

    const overflow1440 = await page.evaluate(() => ({
      scroll: document.documentElement.scrollWidth,
      client: document.documentElement.clientWidth,
    }));
    expect(overflow1440.scroll).toBeLessThanOrEqual(overflow1440.client);

    await page.setViewportSize({ width: 1440, height: 800 });

    const sidebar = page.locator('aside[aria-label="Workspace sidebar"]');
    await expect(sidebar).toBeVisible();

    // Verify page is taller than the viewport (long page)
    const pageHeight = await page.evaluate(() => document.body.scrollHeight);
    expect(pageHeight).toBeGreaterThan(800);

    // Initial position at top: x is 0, y is 0
    const initialBox = await sidebar.boundingBox();
    expect(initialBox).not.toBeNull();
    expect(initialBox!.x).toBe(0);
    expect(initialBox!.y).toBe(0);
    expect(initialBox!.height).toBeGreaterThanOrEqual(800);

    // Scroll to the bottom of the long page
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
    await page.waitForTimeout(200);

    const scrollY = await page.evaluate(() => window.scrollY);
    expect(scrollY).toBeGreaterThan(100);

    // After scrolling to bottom, sidebar column still fills the left column from top 0 to viewport bottom
    const scrolledBox = await sidebar.boundingBox();
    expect(scrolledBox).not.toBeNull();
    expect(scrolledBox!.x).toBe(0);
    expect(scrolledBox!.y).toBeLessThanOrEqual(0);
    expect(scrolledBox!.y + scrolledBox!.height).toBeGreaterThanOrEqual(800);

    // And the sticky inner navigation/content remains pinned at top: 0 with 800px height
    const stickyInner = sidebar.locator("> div");
    const stickyBox = await stickyInner.boundingBox();
    expect(stickyBox).not.toBeNull();
    expect(stickyBox!.y).toBe(0);
    expect(stickyBox!.height).toBe(800);
    expect(scrolledBox!.width).toBe(208);
    expect(stickyBox!.width).toBeGreaterThanOrEqual(200);

    // At 1024x768, sidebar computes to 177px and there is no horizontal overflow
    await page.setViewportSize({ width: 1024, height: 768 });
    await expect(sidebar).toBeVisible();
    const computedWidth1024 = await sidebar.evaluate(
      (el) => window.getComputedStyle(el).width
    );
    expect(computedWidth1024).toBe("177px");
    const box1024 = await sidebar.boundingBox();
    expect(box1024).not.toBeNull();
    expect(box1024!.width).toBe(177);

    const overflow1024 = await page.evaluate(() => ({
      scroll: document.documentElement.scrollWidth,
      client: document.documentElement.clientWidth,
    }));
    expect(overflow1024.scroll).toBeLessThanOrEqual(overflow1024.client);
  });
});
