import path from "node:path";
import { test, expect, openDashboard } from "./fixtures";
import { apiGet, gotoView } from "./helpers";
import { FM_REPO } from "./env";
import { AxeBuilder } from "@axe-core/playwright";

test.describe("Sweet Spot View E2E", () => {
  test.describe.configure({ timeout: 180_000 });

  for (const colorScheme of ["light", "dark"] as const) {
    test(`renders sweet spot view with both ECharts graphs and no range inputs in ${colorScheme} theme`, async ({
      page,
      served,
    }) => {
      await page.emulateMedia({ colorScheme });
      await openDashboard(page, served);

      const navLink = page.getByRole("link", { name: "Sweet spot", exact: true });
      await expect(navLink).toBeVisible();
      await navLink.click();

      await page.waitForSelector("[data-ready]");
      await expect(page.locator("[data-ready]")).toHaveCount(1);

      const heading = page.getByRole("heading", { name: "Sweet spot", exact: true });
      await expect(heading).toBeVisible();

      // CEO decision: zero sliders / range inputs anywhere on this page
      await expect(page.locator('input[type="range"]')).toHaveCount(0);

      // ECharts canvases for Cost of quality and Trade-off map
      const graph1 = page.getByTestId("cost-of-quality-graph");
      await expect(graph1).toBeVisible();
      await expect(graph1.locator("canvas")).toBeVisible();

      const graph2 = page.getByTestId("tradeoff-map-graph");
      await expect(graph2).toBeVisible();
      await expect(graph2.locator("canvas")).toBeVisible();

      // Top eligible setups section
      await expect(
        page.getByRole("heading", { name: "Top eligible setups" })
      ).toBeVisible();

      // Assumptions panel with typed number input
      await expect(page.getByTestId("inputs-panel")).toBeVisible();
      const volumeInput = page.getByLabel("Tasks per month");
      await expect(volumeInput).toBeVisible();
      await expect(volumeInput).toHaveAttribute("type", "number");

      // No horizontal overflow at 1440x900 and 1024x768
      for (const vp of [
        { width: 1440, height: 900 },
        { width: 1024, height: 768 },
      ]) {
        await page.setViewportSize(vp);
        await expect
          .poll(async () =>
            page.evaluate(() => ({
              scroll: document.documentElement.scrollWidth,
              client: document.documentElement.clientWidth,
            }))
          )
          .toEqual({ scroll: vp.width, client: vp.width });
      }
    });

    test(`Axe accessibility audit on /sweet-spot in ${colorScheme} mode`, async ({
      page,
      served,
    }) => {
      await page.emulateMedia({ colorScheme });
      await openDashboard(page, served);
      await gotoView(page, served.origin, "/sweet-spot");

      const results = await new AxeBuilder({ page }).analyze();
      for (const v of results.violations) {
        console.error(
          `[A11y ${colorScheme}] /sweet-spot - violation: ${v.id} (${v.impact}) at ${v.nodes[0]?.target?.join(", ")}`
        );
      }
      expect(
        results.violations,
        `Found a11y violations on /sweet-spot in ${colorScheme} mode`
      ).toEqual([]);

      await page.getByTestId("currency-inr").click();
      const factBox = page.getByRole("checkbox").first();
      if ((await factBox.count()) > 0) {
        await factBox.click();
      } else {
        await page.getByRole("switch").first().click();
      }
      const after = await new AxeBuilder({ page }).analyze();
      for (const v of after.violations) {
        console.error(
          `[A11y ${colorScheme}] /sweet-spot after interactions - violation: ${v.id} (${v.impact}) at ${v.nodes[0]?.target?.join(", ")}`
        );
      }
      expect(
        after.violations,
        `Found a11y violations on /sweet-spot after interactions in ${colorScheme} mode`
      ).toEqual([]);
    });
  }

  test("no horizontal overflow at 390x844 with a long JSON fact label", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const lb = await apiGet<{
      items: Array<{ config_id: string; facts?: Record<string, unknown[]> }>;
    }>(page, "/api/leaderboard?limit=1000");
    const longFact =
      "compliance_requirement_for_an_extremely_long_regulatory_obligation_name";
    const longValue =
      "eu_ai_act_article_1234567890_extended_conformity_assessment_evidence";
    const items = lb.items.map((item) => ({
      ...item,
      facts: { ...(item.facts ?? {}), [longFact]: [longValue] },
    }));
    await page.route("**/api/leaderboard*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items, total: items.length, offset: 0, limit: 1000 }),
      })
    );

    await page.setViewportSize({ width: 390, height: 844 });
    await gotoView(page, served.origin, "/sweet-spot");
    await expect(page.getByTestId("server-checking")).toHaveCount(0, {
      timeout: 120_000,
    });
    await expect(page.getByText(longFact, { exact: true })).toBeVisible();

    const overflow = await page.evaluate((width) => {
      const wide = Array.from(document.querySelectorAll("body *"))
        .filter((el) => {
          const rect = el.getBoundingClientRect();
          return rect.width > width + 0.5 || rect.right > width + 0.5;
        })
        .map((el) => `${el.tagName.toLowerCase()}.${String(el.className)}`)
        .slice(0, 5);
      return { scrollWidth: document.documentElement.scrollWidth, wide };
    }, 390);
    expect(overflow.scrollWidth).toBeLessThanOrEqual(390);
    expect(overflow.wide).toEqual([]);
  });

  test("keyboard navigation, Enter/blur apply, and inline validation", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet<{ demand: Record<string, unknown> }>(
      page,
      "/api/results"
    );
    const demand = results.demand as {
      volume_per_month: number;
      money: {
        value_per_success_usd: number;
        cost_per_failure_usd: number;
        cost_per_violation_usd: number;
      };
      must?: Array<{ metric?: string; min?: number; max?: number }>;
    };
    const mustVal = (metric: string, bound: "min" | "max") => {
      const m = (demand.must ?? []).find((x) => x.metric === metric);
      return m && typeof m[bound] === "number" ? m[bound] : undefined;
    };
    const expectedCap = mustVal("monthly_cost_usd", "max");
    const expectedLatency = mustVal("latency_p95_s", "max");
    const expectedMinCorr = mustVal("correctness", "min");

    const lb = await apiGet<{
      items: Array<{
        config_id: string;
        metrics: Record<string, { value: number | null }>;
      }>;
    }>(page, "/api/leaderboard?limit=1000");
    const lbById = new Map(lb.items.map((item) => [item.config_id, item]));
    const initialRankPromise = page.waitForResponse(
      (r) => r.url().includes("/api/rank") && r.request().method() === "POST"
    );
    await gotoView(page, served.origin, "/sweet-spot");
    const initialRankRes = await initialRankPromise;
    expect(initialRankRes.ok()).toBe(true);
    const initialRank = (await initialRankRes.json()) as {
      candidate: string | null;
      leaderboard: Array<{
        config_id: string;
        all_met: boolean;
        metrics: Record<string, { value: number | null }>;
      }>;
    };
    await expect(page.getByTestId("server-checking")).toHaveCount(0, {
      timeout: 120_000,
    });

    const main = page.locator("#content");
    await main.focus();
    await page.keyboard.press("Tab");

    const hasFocus = await page.evaluate(() => document.activeElement !== document.body);
    expect(hasFocus).toBe(true);

    const fmtUsd = (usd: number, digits: number) =>
      `$${usd.toLocaleString("en-US", {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      })}`;
    const computeNetFor = (
      row: (typeof initialRank.leaderboard)[number],
      V: number,
      vps: number,
      cpf: number,
      cpv: number
    ) => {
      const storedRow = lbById.get(row.config_id) ?? row;
      const corr = storedRow.metrics.correctness?.value ?? 0;
      const viol = storedRow.metrics.violation_rate?.value ?? 0;
      const cpr = storedRow.metrics.cost_per_run_usd?.value ?? 0;
      const calcNet = V * corr * vps - (cpr * V + V * (1 - corr) * cpf + V * viol * cpv);
      const apiNet = row.metrics.net_value_per_month?.value;
      if (typeof apiNet === "number") {
        expect(Math.abs(apiNet - calcNet)).toBeLessThan(1);
      }
      return calcNet;
    };

    const banner = page.getByTestId("sweet-spot-marker");
    const top1 = page.getByTestId("top3-item-1");
    const initialWinner = initialRank.leaderboard.find(
      (r) => r.config_id === initialRank.candidate
    )!;
    const initialNet = computeNetFor(
      initialWinner,
      demand.volume_per_month,
      demand.money.value_per_success_usd,
      demand.money.cost_per_failure_usd,
      demand.money.cost_per_violation_usd
    );
    await expect(banner).toContainText(fmtUsd(initialNet, 0));

    // Uncheck onprem so the top EU setup has correctness < 100%, making Failed task cost change its net
    const euRankPromise = page.waitForResponse(
      (r) => r.url().includes("/api/rank") && r.request().method() === "POST"
    );
    await page.getByRole("checkbox", { name: "residency: onprem" }).uncheck();
    const euRankRes = await euRankPromise;
    expect(euRankRes.ok()).toBe(true);
    const euRank = (await euRankRes.json()) as typeof initialRank;
    await expect(page.getByTestId("server-checking")).toHaveCount(0);

    const euWinner = euRank.leaderboard.find((r) => r.config_id === euRank.candidate)!;
    expect((euWinner.metrics.correctness?.value ?? 1)).toBeLessThan(1);

    // 1. Typing a higher Failed task cost + Enter updates the model (banner + top setup net)
    const failureInput = page.getByLabel("Failed task cost");
    await failureInput.focus();
    await failureInput.fill("12");
    const enterRankPromise = page.waitForResponse(
      (r) => r.url().includes("/api/rank") && r.request().method() === "POST"
    );
    await failureInput.press("Enter");
    const enterRankRes = await enterRankPromise;
    expect(enterRankRes.ok()).toBe(true);
    const enterRank = (await enterRankRes.json()) as typeof initialRank;
    await expect(page.getByTestId("server-checking")).toHaveCount(0);

    const enterWinner = enterRank.leaderboard.find(
      (r) => r.config_id === enterRank.candidate
    )!;
    const expectedNetAfterEnter = computeNetFor(
      enterWinner,
      demand.volume_per_month,
      demand.money.value_per_success_usd,
      12,
      demand.money.cost_per_violation_usd
    );
    expect(Math.round(expectedNetAfterEnter)).toBeLessThan(Math.round(initialNet));
    await expect(banner).toContainText(fmtUsd(expectedNetAfterEnter, 0));
    await expect(top1).toContainText(fmtUsd(expectedNetAfterEnter, 2));

    // 2. Typing another higher Failed task cost + blur (click elsewhere, NO Enter) updates the model
    await failureInput.focus();
    await failureInput.fill("22");
    const blurRankPromise = page.waitForResponse(
      (r) => r.url().includes("/api/rank") && r.request().method() === "POST"
    );
    await page.getByRole("heading", { name: "Sweet spot", exact: true }).click();
    const blurRankRes = await blurRankPromise;
    expect(blurRankRes.ok()).toBe(true);
    const blurRank = (await blurRankRes.json()) as typeof initialRank;
    await expect(page.getByTestId("server-checking")).toHaveCount(0);

    const blurWinner = blurRank.leaderboard.find(
      (r) => r.config_id === blurRank.candidate
    )!;
    const expectedNetAfterBlur = computeNetFor(
      blurWinner,
      demand.volume_per_month,
      demand.money.value_per_success_usd,
      22,
      demand.money.cost_per_violation_usd
    );
    expect(Math.round(expectedNetAfterBlur)).not.toBe(Math.round(expectedNetAfterEnter));
    await expect(banner).toContainText(fmtUsd(expectedNetAfterBlur, 0));
    await expect(top1).toContainText(fmtUsd(expectedNetAfterBlur, 2));

    // 3. Edit Spend cap too, then test invalid negative input keeps applied model
    const spendCapInput = page.getByLabel(/Spend cap/i);
    const capRankPromise = page.waitForResponse(
      (r) => r.url().includes("/api/rank") && r.request().method() === "POST"
    );
    await spendCapInput.fill("200");
    await spendCapInput.press("Enter");
    await capRankPromise;
    await expect(page.getByTestId("server-checking")).toHaveCount(0);

    const volumeInput = page.getByLabel("Tasks per month");
    await volumeInput.fill("-10");
    await volumeInput.press("Enter");
    await expect(volumeInput).toHaveAttribute("aria-invalid", "true");
    await expect(page.getByTestId("error-volume")).toBeVisible();
    await expect(banner).toContainText(fmtUsd(expectedNetAfterBlur, 0));

    // 4. Reset restores EVERY field AND the banner to the run's demand values
    const resetRankPromise = page.waitForResponse(
      (r) => r.url().includes("/api/rank") && r.request().method() === "POST"
    );
    const resetBtn = page.getByRole("button", { name: /Reset/i });
    await resetBtn.click();
    await resetRankPromise;
    await expect(page.getByTestId("server-checking")).toHaveCount(0);

    await expect(volumeInput).not.toHaveAttribute("aria-invalid", "true");
    await expect(volumeInput).toHaveValue(String(demand.volume_per_month));
    await expect(page.getByLabel("Correct task value")).toHaveValue(
      String(demand.money.value_per_success_usd)
    );
    await expect(failureInput).toHaveValue(String(demand.money.cost_per_failure_usd));
    await expect(page.getByLabel("Rule-break cost")).toHaveValue(
      String(demand.money.cost_per_violation_usd)
    );
    await expect(spendCapInput).toHaveValue(expectedCap != null ? String(expectedCap) : "");
    await expect(page.getByLabel("Max p95 latency")).toHaveValue(
      expectedLatency != null ? String(expectedLatency) : ""
    );
    await expect(page.getByLabel("Min correctness")).toHaveValue(
      expectedMinCorr != null ? String(expectedMinCorr * 100) : ""
    );
    await expect(page.getByRole("checkbox", { name: "residency: onprem" })).toBeChecked();
    await expect(page.getByRole("checkbox", { name: "residency: eu" })).toBeChecked();
    await expect(banner).toHaveAttribute("data-config-id", initialRank.candidate!);
    await expect(banner).toContainText(fmtUsd(initialNet, 0));
    await expect(top1).toContainText(fmtUsd(initialNet, 2));

    // Export JSON button is keyboard focusable
    const exportJsonBtn = page.getByRole("button", { name: "Export JSON" });
    await expect(exportJsonBtn).toBeVisible();
    await exportJsonBtn.focus();
    const isExportFocused = await page.evaluate(
      () => document.activeElement?.getAttribute("data-export-json") === "true"
    );
    expect(isExportFocused).toBe(true);
  });

  test("charts: legend toggles hide/show series, crosshair tooltip, frontier, dashed markLine, bubble size, and labelLayout", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/sweet-spot");
    await expect(page.getByTestId("server-checking")).toHaveCount(0, {
      timeout: 120_000,
    });

    const qualityChart = page.getByTestId("cost-of-quality-graph").locator('[role="img"]');
    const tradeChart = page.getByTestId("tradeoff-map-graph").locator('[role="img"]');

    const qInfo = await qualityChart.evaluate((el) => {
      const opt = (el as any).__fmChart?.getOption();
      const ml = opt?.series?.find((s: any) => s.markLine)?.markLine;
      return {
        axisPointerType: opt?.axisPointer?.[0]?.type,
        tooltipTrigger: opt?.tooltip?.[0]?.trigger,
        tooltipConfine: opt?.tooltip?.[0]?.confine,
        markLineType: ml?.lineStyle?.type,
        markLineHasData: Array.isArray(ml?.data) && ml.data.length > 0,
        markLineHideOverlap: ml?.labelLayout?.hideOverlap,
        xAxisHideOverlap: opt?.xAxis?.[0]?.axisLabel?.hideOverlap,
      };
    });
    expect(qInfo).toEqual({
      axisPointerType: "cross",
      tooltipTrigger: "item",
      tooltipConfine: true,
      markLineType: "dashed",
      markLineHasData: true,
      markLineHideOverlap: true,
      xAxisHideOverlap: true,
    });

    const tInfo = await tradeChart.evaluate((el) => {
      const opt = (el as any).__fmChart?.getOption();
      const frontier = opt?.series?.find((s: any) => s.name === "Frontier");
      const sweet = opt?.series?.find((s: any) => s.name === "Sweet spot");
      const eligible = opt?.series?.find((s: any) => s.name === "Eligible");
      const sz = eligible?.symbolSize;
      return {
        axisPointerType: opt?.axisPointer?.[0]?.type,
        tooltipTrigger: opt?.tooltip?.[0]?.trigger,
        tooltipConfine: opt?.tooltip?.[0]?.confine,
        frontierType: frontier?.lineStyle?.type,
        frontierCount: frontier?.data?.length ?? 0,
        sweetHideOverlap: sweet?.labelLayout?.hideOverlap,
        xAxisHideOverlap: opt?.xAxis?.[0]?.axisLabel?.hideOverlap,
        bubbleMonotonic:
          typeof sz === "function" &&
          sz([100, 95, 25]) > sz([100, 95, 10]) &&
          sz([100, 95, 10]) > sz([100, 95, 6]),
      };
    });
    expect(tInfo.axisPointerType).toBe("cross");
    expect(tInfo.tooltipTrigger).toBe("item");
    expect(tInfo.tooltipConfine).toBe(true);
    expect(tInfo.frontierType).toBe("dashed");
    expect(tInfo.frontierCount).toBeGreaterThan(0);
    expect(tInfo.sweetHideOverlap).toBe(true);
    expect(tInfo.xAxisHideOverlap).toBe(true);
    expect(tInfo.bubbleMonotonic).toBe(true);

    // Legend toggles hide and restore series in Cost of quality
    const qLegend = page.getByRole("group", { name: "Cost of quality legend" });
    const runningBtn = qLegend.getByRole("button", { name: "Running" });
    await runningBtn.click();
    await expect(runningBtn).toHaveAttribute("aria-pressed", "false");
    expect(
      await qualityChart.evaluate(
        (el) =>
          (el as any).__fmChart
            ?.getOption()
            ?.series?.find((s: any) => s.name === "Running")?.data?.length ?? -1
      )
    ).toBe(0);

    await runningBtn.click();
    await expect(runningBtn).toHaveAttribute("aria-pressed", "true");
    expect(
      await qualityChart.evaluate(
        (el) =>
          (el as any).__fmChart
            ?.getOption()
            ?.series?.find((s: any) => s.name === "Running")?.data?.length ?? 0
      )
    ).toBeGreaterThan(0);

    // Legend toggles hide and restore series in Trade-off map
    const tLegend = page.getByRole("group", { name: "Trade-off map legend" });
    const frontierBtn = tLegend.getByRole("button", { name: "Frontier" });
    await frontierBtn.click();
    await expect(frontierBtn).toHaveAttribute("aria-pressed", "false");
    expect(
      await tradeChart.evaluate(
        (el) =>
          (el as any).__fmChart
            ?.getOption()
            ?.series?.find((s: any) => s.name === "Frontier")?.data?.length ?? -1
      )
    ).toBe(0);

    await frontierBtn.click();
    await expect(frontierBtn).toHaveAttribute("aria-pressed", "true");
    expect(
      await tradeChart.evaluate(
        (el) =>
          (el as any).__fmChart
            ?.getOption()
            ?.series?.find((s: any) => s.name === "Frontier")?.data?.length ?? 0
      )
    ).toBeGreaterThan(0);
  });

  test("CEO test 1: the untouched run's marker is POST /api/rank's top and max net among server-eligible rows", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet<{ demand: Record<string, unknown> }>(
      page,
      "/api/results"
    );
    const reconciled = page.waitForResponse(
      (response) =>
        response.url().includes("/api/rank") &&
        response.request().method() === "POST"
    );
    await gotoView(page, served.origin, "/sweet-spot");
    const viewRankRes = await reconciled;
    expect(viewRankRes.ok()).toBe(true);
    const viewRank = (await viewRankRes.json()) as {
      candidate: string | null;
      leaderboard: Array<{
        config_id: string;
        all_met: boolean;
        metrics: Record<string, { value: number | null }>;
      }>;
    };
    expect(viewRank.candidate).toBeTruthy();

    const demand = results.demand as {
      volume_per_month: number;
      money: {
        value_per_success_usd: number;
        cost_per_failure_usd: number;
        cost_per_violation_usd: number;
      };
      must?: Array<{ metric?: string; min?: number; max?: number }>;
    };
    const mustVal = (metric: string, bound: "min" | "max") => {
      const m = (demand.must ?? []).find((x) => x.metric === metric);
      return m && typeof m[bound] === "number" ? m[bound] : undefined;
    };
    const expectedCap = mustVal("monthly_cost_usd", "max");
    const expectedLatency = mustVal("latency_p95_s", "max");
    const expectedMinCorr = mustVal("correctness", "min");
    const V = demand.volume_per_month;
    const {
      value_per_success_usd: vps,
      cost_per_failure_usd: cpf,
      cost_per_violation_usd: cpv,
    } = demand.money;
    const cents = (x: number) => Math.floor(x * 100 + 0.5);
    const eligibleNets = viewRank.leaderboard
      .filter((r) => r.all_met)
      .map((r) => {
        const corr = r.metrics.correctness?.value ?? 0;
        const viol = r.metrics.violation_rate?.value ?? 0;
        const cpr = r.metrics.cost_per_run_usd?.value ?? 0;
        const running = cpr * V;
        const total = running + V * (1 - corr) * cpf + V * viol * cpv;
        const net = V * corr * vps - total;
        return { id: r.config_id, netCents: cents(net), totalCents: cents(total) };
      })
      .sort(
        (a, b) =>
          b.netCents - a.netCents ||
          a.totalCents - b.totalCents ||
          a.id.localeCompare(b.id)
      );
    const maxNetId = eligibleNets[0]?.id;
    expect(viewRank.candidate).toBe(maxNetId);
    await expect(page.getByTestId("server-checking")).toHaveCount(0);

    await expect(page.getByTestId("sweet-spot-marker")).toHaveAttribute(
      "data-config-id",
      viewRank.candidate!
    );
    await expect(page.getByTestId("top3-item-1")).toHaveAttribute(
      "data-config-id",
      viewRank.candidate!
    );

    // Real ECharts Trade-off map marks the same winner in its Sweet spot series
    const tradeChart = page.getByTestId("tradeoff-map-graph").locator('[role="img"]');
    const sweetSpotIds = await tradeChart.evaluate((el) => {
      const opt = (el as any).__fmChart?.getOption();
      const s = opt?.series?.find((x: any) => x.name === "Sweet spot");
      return (s?.data ?? []).map((d: any) => d?.row?.configId);
    });
    expect(sweetSpotIds).toEqual([viewRank.candidate]);
  });

  test("CEO test 4: EU-only toy case never selects a non-EU setup", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const lb = await apiGet<{
      items: Array<{ config_id: string; facts?: Record<string, string[]> }>;
    }>(page, "/api/leaderboard?limit=1000");
    const factsById = new Map(lb.items.map((item) => [item.config_id, item.facts ?? {}]));

    await gotoView(page, served.origin, "/sweet-spot");
    await expect(page.getByTestId("server-checking")).toHaveCount(0, {
      timeout: 120_000,
    });

    const euBox = page.getByRole("checkbox", { name: "residency: eu" });
    const onpremBox = page.getByRole("checkbox", { name: "residency: onprem" });
    const usBox = page.getByRole("checkbox", { name: "residency: us" });

    await expect(euBox).toBeChecked();
    await expect(onpremBox).toBeChecked();
    if ((await usBox.count()) > 0) {
      await expect(usBox).not.toBeChecked();
    }

    const reconciled = page.waitForResponse(
      (response) =>
        response.url().includes("/api/rank") &&
        response.request().method() === "POST"
    );
    await onpremBox.uncheck();
    await expect(euBox).toBeChecked();
    await expect(onpremBox).not.toBeChecked();
    if ((await usBox.count()) > 0) {
      await expect(usBox).not.toBeChecked();
    }

    const res = await reconciled;
    expect(res.ok()).toBe(true);
    const rank = (await res.json()) as { candidate: string | null };
    await expect(page.getByTestId("server-checking")).toHaveCount(0);

    const tradeChart = page.getByTestId("tradeoff-map-graph").locator('[role="img"]');
    const excludedIds = await tradeChart.evaluate((el) => {
      const opt = (el as any).__fmChart?.getOption();
      const s = opt?.series?.find((x: any) => x.name === "Excluded");
      return (s?.data ?? []).map((d: any) => d?.row?.configId);
    });
    expect(excludedIds).toContain("04f9a508d0b8946c");
    expect(rank.candidate).toBeTruthy();
    expect(rank.candidate).not.toBe("04f9a508d0b8946c");
    const candidateResidency = factsById.get(rank.candidate!)?.residency ?? [];
    expect(candidateResidency.length).toBeGreaterThan(0);
    expect(candidateResidency.every((r) => r === "eu")).toBe(true);

    const marker = page.getByTestId("sweet-spot-marker");
    await expect(marker).toHaveCount(1);
    await expect(marker).not.toHaveAttribute("data-config-id", "04f9a508d0b8946c");
    await expect(marker).toHaveAttribute("data-config-id", rank.candidate!);
    await expect(page.getByTestId("top3-item-1")).toHaveAttribute(
      "data-config-id",
      rank.candidate!
    );
    expect(excludedIds).not.toContain(rank.candidate);
  });

  test("CEO test 4: $950-running vs $1,000-cap setup qualifies even when total cost is $1,050", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const baseResults = await apiGet<Record<string, unknown>>(page, "/api/results");

    const customDemand = {
      volume_per_month: 1000,
      money: {
        value_per_success_usd: 10,
        cost_per_failure_usd: 1,
        cost_per_violation_usd: 0,
      },
      must: [{ metric: "monthly_cost_usd", max: 1000, scope: "scenario_set" }],
      prefer: [{ metric: "net_value_per_month", tie: 0 }],
    };

    const makeItem = (id: string, correctness: number, costPerRun: number, tieGroup: number) => ({
      config_id: id,
      rank: tieGroup,
      tie_group: tieGroup,
      all_met: true,
      options: { model: id },
      facts: { residency: ["eu"] },
      metrics: {
        correctness: { value: correctness },
        violation_rate: { value: 0 },
        cost_per_run_usd: { value: costPerRun },
        latency_p95_s: { value: 0.8 },
        consistency: { value: 0.99 },
      },
      musts: [],
      distribution: {},
    });
    const items = [makeItem("cfg-90", 0.9, 0.95, 1), makeItem("cfg-80", 0.8, 0.7, 2)];

    await page.route("**/api/results", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ...baseResults, demand: customDemand }),
      })
    );
    await page.route("**/api/leaderboard*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items, total: items.length, offset: 0, limit: 1000 }),
      })
    );
    await page.route("**/api/rank", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          outcome: "RECOMMEND",
          candidate: "cfg-90",
          provisional: false,
          search_provisional: false,
          provisional_reason: null,
          leaderboard: items,
          runner_up: "cfg-80",
          runs_needed: {},
          race_again: [],
          newly_allowed: [],
          warnings: [],
        }),
      })
    );

    await gotoView(page, served.origin, "/sweet-spot");
    await expect(page.getByTestId("server-checking")).toHaveCount(0);
    await expect(page.getByTestId("sweet-spot-marker")).toHaveAttribute(
      "data-config-id",
      "cfg-90"
    );
    await expect(page.getByTestId("top3-item-1")).toHaveAttribute(
      "data-config-id",
      "cfg-90"
    );
  });

  test("CEO test 4: the $62 budget never marks a crossed-out setup as the sweet spot", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet<{ demand: Record<string, unknown> }>(
      page,
      "/api/results"
    );
    const storedMust = Array.isArray(results.demand.must)
      ? (results.demand.must as Record<string, unknown>[])
      : [];
    const postRes = await page.request.post(`${served.origin}/api/rank`, {
      data: {
        ...results.demand,
        must: [
          ...storedMust,
          { metric: "monthly_cost_usd", max: 62, scope: "scenario_set" },
        ],
      },
      headers: { Origin: served.origin, "Content-Type": "application/json" },
    });
    expect(postRes.ok()).toBe(true);
    const rank = (await postRes.json()) as { candidate: string | null; outcome: string };

    await gotoView(page, served.origin, "/sweet-spot");
    await expect(page.getByTestId("server-checking")).toHaveCount(0, {
      timeout: 120_000,
    });
    const reconciled = page.waitForResponse(
      (response) =>
        response.url().includes("/api/rank") &&
        response.request().method() === "POST"
    );
    const budget = page.getByLabel(/Spend cap/i);
    await budget.fill("62");
    await budget.press("Enter");
    await reconciled;
    await expect(page.getByTestId("server-checking")).toHaveCount(0);

    const tradeChart = page.getByTestId("tradeoff-map-graph").locator('[role="img"]');
    const excludedIds = await tradeChart.evaluate((el) => {
      const opt = (el as any).__fmChart?.getOption();
      const s = opt?.series?.find((x: any) => x.name === "Excluded");
      return (s?.data ?? []).map((d: any) => d?.row?.configId);
    });
    // The $62.30 setup (04f9a508d0b8946c) exceeds $62 and is always crossed out.
    expect(excludedIds).toContain("04f9a508d0b8946c");

    if (rank.candidate) {
      const marker = page.getByTestId("sweet-spot-marker");
      await expect(marker).toHaveAttribute("data-config-id", rank.candidate);
      await expect(page.getByTestId("top3-item-1")).toHaveAttribute(
        "data-config-id",
        rank.candidate
      );
      expect(excludedIds).not.toContain(rank.candidate);
    } else if (rank.outcome === "UNDECIDED") {
      // Point-estimate winner (e1fb8975de3b669f at $61.64 <= $62) leads while
      // Require proven musts is OFF, and never the crossed-out $62.30 setup.
      const marker = page.getByTestId("sweet-spot-marker");
      await expect(marker).not.toHaveAttribute("data-config-id", "04f9a508d0b8946c");
      await page.getByRole("switch", { name: "Require proven musts" }).click();
      await expect(page.getByTestId("no-winner")).toBeVisible();
      await expect(page.getByTestId("sweet-spot-marker")).toHaveCount(0);
      await expect(page.getByTestId("top3-item-1")).toHaveCount(0);
    } else {
      await expect(page.getByTestId("no-winner")).toBeVisible();
      await expect(page.getByTestId("sweet-spot-marker")).toHaveCount(0);
      await expect(page.getByTestId("top3-item-1")).toHaveCount(0);
    }
  });
});

test.describe("D4: typed facts through the real API", () => {
  test.use({
    resultsFile: path.resolve(FM_REPO, "tests/fixtures/sweetspot/results.json"),
  });

  test("the served boolean and numeric facts stay true and 4, and the view posts them typed", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const lb = await apiGet<{
      items: Array<{ config_id: string; facts?: Record<string, unknown[]> }>;
    }>(page, "/api/leaderboard?limit=1000");
    const noCost = lb.items.find((item) => item.config_id === "cfg-no-cost");
    expect(noCost?.facts?.runs_locally).toEqual([true]);
    expect(noCost?.facts?.gpu).toEqual([4]);

    await gotoView(page, served.origin, "/sweet-spot");
    await expect(page.getByTestId("server-checking")).toHaveCount(0, {
      timeout: 120_000,
    });

    const box = page.getByRole("checkbox", { name: "runs_locally: true" });
    await expect(box).toBeVisible();
    const posted = page.waitForRequest(
      (request) =>
        request.url().includes("/api/rank") && request.method() === "POST"
    );
    await box.check();
    const body = (await posted).postDataJSON() as {
      must: Array<Record<string, unknown>>;
    };
    expect(body.must.find((must) => must.fact === "runs_locally")).toEqual({
      fact: "runs_locally",
      in: [true],
    });
  });
});
