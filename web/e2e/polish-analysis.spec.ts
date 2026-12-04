import fs from "node:fs";
import path from "node:path";
import { test, expect, openDashboard } from "./fixtures";
import { apiGet, gotoView } from "./helpers";
import { formatMetric } from "../src/lib/format";

/**
 * polish-analysis: Trade-offs axis fit, Factor Effects tick collisions,
 * Chart|Table on the title row, What-if row alignment, mobile legends.
 *
 * The audit dataset is supplied by the caller: set FM_AUDIT_RESULTS to the
 * results.json the visual audit used, and optionally FM_AUDIT_SHOTS for the
 * screenshot folder. The spec fails when the dataset is missing rather than
 * falling back to a toy file.
 */

const AUDIT_RESULTS = process.env.FM_AUDIT_RESULTS ?? "";
const SHOTS_DIR = process.env.FM_AUDIT_SHOTS
  ? path.resolve(process.env.FM_AUDIT_SHOTS)
  : path.resolve("e2e", ".tmp", "polish-analysis");

test.beforeAll(() => {
  if (!AUDIT_RESULTS || !fs.existsSync(AUDIT_RESULTS)) {
    throw new Error("required audit dataset missing: set FM_AUDIT_RESULTS to a results.json");
  }
});

const VIEWPORTS = [
  { width: 1440, height: 900 },
  { width: 1024, height: 768 },
  { width: 390, height: 844 },
];

async function ready(page: import("@playwright/test").Page, route: string, origin: string) {
  await gotoView(page, origin, route);
  // ECharts paints on the next frame after data-ready.
  await page.evaluate(
    () => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve())))
  );
}

test.describe("trade-offs x-axis fit", () => {
  test.use({ resultsFile: AUDIT_RESULTS });

  test("toggle OFF fits plotted points >= 60% of x width; toggle ON fits all drawn interval ends without clipping", async ({
    page,
    served,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await openDashboard(page, served);
    await ready(page, "/tradeoffs", served.origin);

    const chart = page.locator('[role="img"][aria-label^="Trade-offs"]');
    await expect(chart.locator("canvas").first()).toBeVisible();

    const readGeometry = () =>
      chart.evaluate((el) => {
        const instance = (el as any).__fmChart;
        const option = instance.getOption();
        const scatterPoints = option.series
          .filter((series: any) => series.type === "scatter")
          .flatMap((series: any) => series.data.map((point: any) => point.value));
        const xs = scatterPoints
          .map((value: any) => value?.[0])
          .filter((value: any) => typeof value === "number");
        const ys = scatterPoints
          .map((value: any) => value?.[1])
          .filter((value: any) => typeof value === "number");
        const intervalPointsRaw = option.series
          .filter((series: any) => String(series.id).startsWith("intervals"))
          .flatMap((series: any) => series.data.filter(Boolean));
        const xIntervalEnds = intervalPointsRaw
          .map((point: any) => point[0])
          .filter((value: any) => typeof value === "number");
        const yIntervalEnds = intervalPointsRaw
          .map((point: any) => point[1])
          .filter((value: any) => typeof value === "number");
        return {
          xMin: option.xAxis[0].min,
          xMax: option.xAxis[0].max,
          yMin: option.yAxis[0].min,
          yMax: option.yAxis[0].max,
          xs,
          ys,
          xIntervalEnds,
          yIntervalEnds,
          intervalPoints: intervalPointsRaw.length,
        };
      });

    // Toggle OFF: no static intervals drawn; plotted points fill >= 60% of the x plot width.
    const off = await readGeometry();
    expect(off.xs.length).toBeGreaterThan(1);
    expect(off.intervalPoints).toBe(0);
    const pointXLo = Math.min(...off.xs);
    const pointXHi = Math.max(...off.xs);
    const pointYLo = Math.min(...off.ys);
    const pointYHi = Math.max(...off.ys);
    expect(off.xMin).toBeLessThanOrEqual(pointXLo);
    expect(off.xMax).toBeGreaterThanOrEqual(pointXHi);
    expect(off.yMin).toBeLessThanOrEqual(pointYLo);
    expect(off.yMax).toBeGreaterThanOrEqual(pointYHi);
    expect((pointXHi - pointXLo) / (off.xMax - off.xMin)).toBeGreaterThanOrEqual(0.6);

    // Toggle ON: every interval end is drawn and sits strictly inside the plot area.
    const toggle = page.getByRole("switch", { name: "Show all intervals" });
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-checked", "true");

    await expect.poll(async () => (await readGeometry()).intervalPoints).toBeGreaterThan(0);
    const on = await readGeometry();
    expect(on.xIntervalEnds.length).toBeGreaterThan(0);
    expect(on.yIntervalEnds.length).toBeGreaterThan(0);
    const allX = [...on.xs, ...on.xIntervalEnds];
    const allY = [...on.ys, ...on.yIntervalEnds];
    const xLo = Math.min(...allX);
    const xHi = Math.max(...allX);
    const yLo = Math.min(...allY);
    const yHi = Math.max(...allY);
    expect(on.xMin).toBeLessThanOrEqual(xLo);
    expect(on.xMax).toBeGreaterThanOrEqual(xHi);
    expect(on.yMin).toBeLessThanOrEqual(yLo);
    expect(on.yMax).toBeGreaterThanOrEqual(yHi);
    expect((xHi - xLo) / (on.xMax - on.xMin)).toBeGreaterThanOrEqual(0.6);
  });

  test("toggle OFF + focusing recommended keeps axis fixed and draws truncation label with API lower bound inside plot area", async ({
    page,
    served,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await openDashboard(page, served);
    const [results, tradeoff] = await Promise.all([
      apiGet(page, "/api/results"),
      apiGet(page, "/api/tradeoff"),
    ]);
    const recommended = tradeoff.items.find((item: any) => item.is_recommended);
    expect(recommended).toBeDefined();
    expect(Array.isArray(recommended.x?.interval)).toBe(true);
    const xMetricInfo = results.metrics?.find((m: any) => m.name === "correctness") ?? null;
    const expectedLowerLabel = formatMetric(recommended.x.interval[0], xMetricInfo);

    await ready(page, "/tradeoffs", served.origin);

    const chart = page.locator('[role="img"][aria-label^="Trade-offs"]');
    await expect(chart.locator("canvas").first()).toBeVisible();

    const readDomains = () =>
      chart.evaluate((el) => {
        const option = (el as any).__fmChart.getOption();
        return {
          xMin: option.xAxis[0].min,
          xMax: option.xAxis[0].max,
          yMin: option.yAxis[0].min,
          yMax: option.yAxis[0].max,
        };
      });
    const before = await readDomains();
    expect(recommended.x.interval[0]).toBeLessThan(before.xMin);

    const recChip = page
      .getByRole("list", { name: "Highlighted points" })
      .locator(`button[data-config-id="${recommended.config_id}"]`);
    await recChip.focus();
    await expect(page.locator(".tradeoff-tooltip")).toBeVisible();

    // Axis domain must not rescale on focus.
    expect(await readDomains()).toEqual(before);

    // Truncation label with the API lower bound must be rendered visibly inside the plot grid.
    const checkOverlay = () =>
      chart.evaluate((el, expectedText) => {
        const instance = (el as any).__fmChart;
        const gridRect = instance
          .getModel()
          .getComponent("grid", 0)
          .coordinateSystem.getRect();
        const option = instance.getOption();
        const overlay = option.series.find((s: any) => s.id === "intervals-highlight");
        const labels = instance
          .getZr()
          .storage.getDisplayList()
          .filter(
            (node: any) =>
              !node.ignore &&
              (node.type === "text" || node.type === "tspan") &&
              String(node.style?.text ?? "").includes(expectedText)
          )
          .map((node: any) => {
            const rect = node.getBoundingRect().clone();
            const matrix = node.getComputedTransform?.();
            if (matrix) rect.applyTransform(matrix);
            return {
              text: String(node.style.text),
              x: rect.x,
              y: rect.y,
              width: rect.width,
              height: rect.height,
            };
          });
        return {
          gridRect: {
            x: gridRect.x,
            y: gridRect.y,
            width: gridRect.width,
            height: gridRect.height,
          },
          overlayData: overlay?.data ?? [],
          markPoints: overlay?.markPoint?.data ?? [],
          labels,
        };
      }, expectedLowerLabel);

    await expect.poll(async () => (await checkOverlay()).labels.length).toBeGreaterThan(0);
    const rendered = await checkOverlay();
    expect(rendered.markPoints.length).toBeGreaterThan(0);
    expect(rendered.overlayData[0][0]).toBeCloseTo(before.xMin, 6);

    const labelBox = rendered.labels[0]!;
    expect(labelBox.width).toBeGreaterThan(0);
    expect(labelBox.height).toBeGreaterThan(0);
    expect(labelBox.x).toBeGreaterThanOrEqual(rendered.gridRect.x - 1);
    expect(labelBox.x + labelBox.width).toBeLessThanOrEqual(
      rendered.gridRect.x + rendered.gridRect.width + 1
    );
    expect(labelBox.y).toBeGreaterThanOrEqual(rendered.gridRect.y - 1);
    expect(labelBox.y + labelBox.height).toBeLessThanOrEqual(
      rendered.gridRect.y + rendered.gridRect.height + 1
    );

    // Dismissing focus removes the truncation label.
    await page.keyboard.press("Escape");
    await expect.poll(async () => (await checkOverlay()).labels.length).toBe(0);
  });
});

test.describe("factor effects tick labels", () => {
  for (const viewport of VIEWPORTS) {
    test(`x-axis labels never overlap at ${viewport.width}x${viewport.height}`, async ({
      page,
      served,
    }) => {
      await page.setViewportSize(viewport);
      await openDashboard(page, served);
      await ready(page, "/effects", served.origin);

      const panels = page.locator("[data-effect-factor]");
      expect(await panels.count()).toBeGreaterThan(0);

      const reports = await panels.evaluateAll((els) =>
        // A factor with no measured option renders text, not a chart.
        els
          .filter((panel) => panel.querySelector('[role="img"]'))
          .map((panel) => {
          const chartEl = panel.querySelector('[role="img"]') as any;
          const instance = chartEl.__fmChart;
          const grid = instance
            .getModel()
            .getComponent("grid", 0)
            .coordinateSystem.getRect();
          const texts = instance
            .getZr()
            .storage.getDisplayList()
            // ECharts 6 paints label text as tspan; older builds used text.
            .filter(
              (el: any) =>
                (el.type === "text" || el.type === "tspan") && el.style?.text
            )
            .map((el: any) => {
              const rect = el.getBoundingRect().clone();
              const matrix = el.getComputedTransform?.();
              if (matrix) rect.applyTransform(matrix);
              return {
                text: String(el.style.text),
                x: rect.x,
                y: rect.y,
                width: rect.width,
                height: rect.height,
              };
            })
            // Tick labels sit in the strip under the plot grid.
            .filter(
              (label: any) =>
                label.width > 0 &&
                label.height > 0 &&
                label.y >= grid.y + grid.height - 2 &&
                label.y < grid.y + grid.height + 40
            );
          const overlaps: string[] = [];
          for (let i = 0; i < texts.length; i += 1) {
            for (let j = i + 1; j < texts.length; j += 1) {
              const a = texts[i];
              const b = texts[j];
              if (
                a.x < b.x + b.width &&
                b.x < a.x + a.width &&
                a.y < b.y + b.height &&
                b.y < a.y + a.height
              ) {
                overlaps.push(`${a.text} / ${b.text}`);
              }
            }
          }
          return {
            factor: panel.getAttribute("data-effect-factor"),
            labels: texts.map((label: any) => label.text),
            overlaps,
          };
        })
      );

      for (const report of reports) {
        expect(report.labels.length, `axis labels drawn on ${report.factor}`).toBeGreaterThanOrEqual(2);
        expect(report.overlaps, `overlapping axis labels on ${report.factor}`).toEqual([]);
      }
    });
  }
});

test.describe("chart | table switch", () => {
  for (const width of [1440, 1024]) {
    test(`sits on the title row at ${width}px`, async ({ page, served }) => {
      await page.setViewportSize({ width, height: width === 1440 ? 900 : 768 });
      await openDashboard(page, served);

      for (const route of ["/tradeoffs", "/effects"]) {
        await ready(page, route, served.origin);
        const heading = await page.locator("h1").first().boundingBox();
        const tab = await page.getByRole("tab", { name: "Chart" }).boundingBox();
        expect(heading && tab, `${route} has both a heading and the switch`).toBeTruthy();
        expect(
          Math.abs(tab!.y - heading!.y),
          `${route}: the switch wrapped below the description`
        ).toBeLessThanOrEqual(8);
      }
    });
  }
});

test.describe("what-if row alignment", () => {
  for (const width of [1440, 1024]) {
    test(`controls share one top edge at ${width}px`, async ({ page, served }) => {
      await page.setViewportSize({ width, height: width === 1440 ? 900 : 768 });
      await openDashboard(page, served);
      await ready(page, "/what-if", served.origin);

      const mustRow = page
        .locator("li")
        .filter({ has: page.locator("[data-remove-must]") })
        .first();
      await expect(mustRow).toBeVisible();
      const mustTops = await mustRow.evaluate((row) =>
        Array.from(
          row.querySelectorAll(
            'input, [role="combobox"], [data-remove-must]'
          )
        )
          .map((control) => control.getBoundingClientRect().top)
          .filter((top) => Number.isFinite(top))
      );
      expect(mustTops.length).toBeGreaterThanOrEqual(5);
      expect(
        Math.max(...mustTops) - Math.min(...mustTops),
        "metric must controls (including the remove button) sit on different vertical positions"
      ).toBeLessThanOrEqual(2);
      expect(
        await mustRow.evaluate((row) => row.scrollWidth - row.clientWidth),
        "the metric must row overflows instead of fitting on one line"
      ).toBeLessThanOrEqual(1);

      const prefRow = page.locator("[data-prefer-id]").first();
      if ((await page.locator("[data-prefer-id]").count()) > 0) {
        const prefTops = await prefRow.evaluate((row) =>
          Array.from(
            row.querySelectorAll(
              'input, [role="combobox"], [data-move="up"], [data-remove-prefer]'
            )
          )
            .map((control) => control.getBoundingClientRect().top)
            .filter((top) => Number.isFinite(top))
        );
        expect(prefTops.length).toBeGreaterThanOrEqual(3);
        expect(
          Math.max(...prefTops) - Math.min(...prefTops),
          "preference controls (including the remove button) sit on different vertical positions"
        ).toBeLessThanOrEqual(2);
      }
    });
  }
});

test.describe("what-if row fills and tie width", () => {
  test("the page title uses the shared PageHeader", async ({ page, served }) => {
    await openDashboard(page, served);
    await ready(page, "/what-if", served.origin);

    // polish-shell's UI v3 frame: no hairline, 34px/38px h1 and tight tracking.
    const header = page.locator("section > header[data-page-header]").first();
    await expect(header).toBeVisible();
    const h1 = header.getByRole("heading", { level: 1, name: "What-if Analysis" });
    await expect(h1).toBeVisible();
    const style = await h1.evaluate((el) => {
      const computed = getComputedStyle(el);
      return { fontSize: computed.fontSize, letterSpacing: computed.letterSpacing };
    });
    // The suite's 1280px viewport is where the xl step applies.
    expect(style.fontSize).toBe("38px");
    expect(style.letterSpacing).toBe("-1.75px");
  });

  for (const width of [1440, 1024]) {
    test(`inner rows keep the panel surface and the tie field keeps its width at ${width}px`, async ({
      page,
      served,
    }) => {
      await page.setViewportSize({ width, height: width === 1440 ? 900 : 768 });
      await openDashboard(page, served);
      await ready(page, "/what-if", served.origin);

      const rows = [
        [
          "metric must",
          page
            .locator("li")
            .filter({ has: page.locator("[data-remove-must]") })
            .first(),
        ],
        [
          "fact must",
          // Scope to the owning <section>; the page root also contains the heading.
          page
            .getByRole("heading", { level: 2, name: "Fact musts" })
            .locator("xpath=ancestor::section[1]")
            .locator("li")
            .first(),
        ],
        ["preference", page.locator("[data-prefer-id]").first()],
      ] as const;
      for (const [name, row] of rows) {
        await expect(row).toBeVisible();
        // The inner rows paint no fill of their own; the panel surface shows through.
        expect(
          await row.evaluate((el) => getComputedStyle(el).backgroundColor),
          `${name} row fill`
        ).toBe("rgba(0, 0, 0, 0)");
        // The hairline that separates the row from the panel stays.
        expect(
          await row.evaluate((el) => getComputedStyle(el).borderTopWidth),
          `${name} row hairline`
        ).not.toBe("0px");
      }

      // Tie tolerance is a 40-unit field, not the old 32-unit one.
      const tie = page.locator('input[id^="prefer."][id$=".tie"]').first();
      await expect(tie).toBeVisible();
      const box = await tie.boundingBox();
      expect(box!.width, "Tie tolerance field width").toBeGreaterThanOrEqual(150);
    });
  }
});

test.describe("legends on a phone", () => {
  for (const route of ["/tradeoffs", "/effects"]) {
    test(`${route} legend wraps inline, not one item per row`, async ({ page, served }) => {
      await page.setViewportSize({ width: 390, height: 844 });
      await openDashboard(page, served);
      await ready(page, route, served.origin);

      const legend = page.getByRole("group", { name: "Chart legend" });
      await expect(legend).toBeVisible();
      const children = legend.locator(":scope > *");
      const count = await children.count();
      expect(count).toBeGreaterThan(2);

      const tops = await children.evaluateAll((els) =>
        els.map((el) => Math.round(el.getBoundingClientRect().top))
      );
      const rows = new Set(tops);
      expect(rows.size, "at least two legend items share a row").toBeLessThan(count);
      expect(rows.size, "the legend is at most three compact rows").toBeLessThanOrEqual(3);

      const box = await legend.boundingBox();
      expect(box!.height).toBeLessThan(130);
    });
  }
});

test.describe("after screenshots", () => {
  test.use({ resultsFile: AUDIT_RESULTS });

  test("@chromium-only captures the three pages in both themes", async ({ page, served }) => {
    test.setTimeout(300_000);
    fs.mkdirSync(SHOTS_DIR, { recursive: true });
    await openDashboard(page, served);

    for (const viewport of VIEWPORTS) {
      await page.setViewportSize(viewport);
      for (const theme of ["light", "dark"] as const) {
        await page.evaluate((value) => {
          try {
            window.localStorage.setItem("fm-theme", value);
          } catch {
            // The app falls back to system theme if storage is unavailable.
          }
        }, theme);
        for (const [name, route] of [
          ["trade-offs", "/tradeoffs"],
          ["factor-effects", "/effects"],
          ["what-if", "/what-if"],
        ] as const) {
          await ready(page, route, served.origin);
          await page.screenshot({
            path: path.join(
              SHOTS_DIR,
              `${name}-${viewport.width}x${viewport.height}-${theme}.png`
            ),
            fullPage: true,
          });
        }
      }
    }
  });
});
