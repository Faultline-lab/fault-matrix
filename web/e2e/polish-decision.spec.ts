import fs from "node:fs";
import path from "node:path";
import { test as base, expect, type Page } from "@playwright/test";
import { getFixturePath, openDashboard } from "./fixtures";
import { gotoView, apiGet } from "./helpers";
import { TEMP_DIR } from "./env";
import { startServer, type ServerInstance } from "./server";
import { formatRate } from "../src/lib/format";

const VIOLATION_LIMIT = 0.05;

/**
 * The stock toy results carry no violation-rate must, so the safety chart has
 * no limit line. Add the 5% limit the refunds demand uses; the API recomputes
 * the bounds from the records, so only the demand is injected.
 */
function resultsFixture(
  suffix: string,
  mutate: (data: any) => void,
  fixture = "toy.json",
  injectLimit = true
): string {
  const data = JSON.parse(fs.readFileSync(getFixturePath(fixture), "utf8"));
  if (injectLimit) {
    const demand = (data.inputs.demand ??= {});
    const must = (demand.must ??= []);
    if (!must.some((m: any) => m?.metric === "violation_rate")) {
      must.push({
        metric: "violation_rate",
        max: VIOLATION_LIMIT,
        confidence: 0.95,
        scope: "scenario_set",
      });
    }
  }
  mutate(data);
  fs.mkdirSync(TEMP_DIR, { recursive: true });
  const target = path.resolve(TEMP_DIR, `polish-decision-${suffix}-${process.pid}.json`);
  fs.writeFileSync(target, JSON.stringify(data));
  return target;
}

async function useResults(
  suffix: string,
  mutate: (data: any) => void,
  use: (served: ServerInstance) => Promise<void>,
  fixture = "toy.json",
  injectLimit = true
): Promise<void> {
  const resultsPath = resultsFixture(suffix, mutate, fixture, injectLimit);
  const served = await startServer(resultsPath);
  try {
    await use(served);
  } finally {
    await served.stop();
    try {
      fs.unlinkSync(resultsPath);
    } catch {}
  }
}

const test = base.extend<{
  served: ServerInstance;
  servedEmpty: ServerInstance;
  servedCost: ServerInstance;
}>({
  served: async ({}, use) => {
    await useResults("limit", () => {}, use);
  },
  // No extra must, so the leaderboard stays populated and the per-run cost
  // records give the Operating cost card a focus configuration.
  servedCost: async ({}, use) => {
    await useResults("cost", () => {}, use, "toy.json", false);
  },
  servedEmpty: async ({}, use) => {
    await useResults(
      "empty",
      (data) => {
        data.headline = null;
        data.headline_note = "not enough held-out runs for a headline";
        data.confirmation = null;
        data.holdout_needs = [];
        data.selection_note = null;
        // A demand with only the volume: every other field must show "unknown"
        // with its reason, never bare italic text.
        data.inputs.demand = { volume_per_month: 50000 };
      },
      use
    );
  },
});

const PAGES = [
  { name: "Overview", path: "/" },
  { name: "Release Assurance", path: "/release" },
  { name: "Stress & Reliability", path: "/reliability" },
];

const SIZES = [
  { width: 1440, height: 900 },
  { width: 1024, height: 768 },
  { width: 390, height: 844 },
];

/** The ECharts pixel for an x-axis value, polled until the chart has laid out. */
async function xPixel(plot: ReturnType<Page["locator"]>, value: number): Promise<number> {
  let pixel: number | null = null;
  await expect
    .poll(async () => {
      pixel = await plot.evaluate((element: any, x: number) => {
        const result = element.__fmChart?.convertToPixel({ xAxisIndex: 0 }, x);
        // One axis converts to a number; a pair comes back for both axes.
        const px = Array.isArray(result) ? result[0] : result;
        return typeof px === "number" && Number.isFinite(px) ? px : null;
      }, value);
      return pixel;
    })
    .not.toBeNull();
  return pixel as unknown as number;
}

function boxesIntersect(
  a: { x: number; y: number; width: number; height: number },
  b: { x: number; y: number; width: number; height: number }
): boolean {
  return (
    a.x < b.x + b.width &&
    a.x + a.width > b.x &&
    a.y < b.y + b.height &&
    a.y + a.height > b.y
  );
}

test.describe("Rate-bound limit line vs row labels (finding 1)", () => {
  test("the 5.0% limit line never crosses a scope label on Overview, Release or Reliability", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const results = await apiGet(page, "/api/results");
    const must = (results.demand?.must ?? []).find(
      (m: any) => m?.metric === "violation_rate"
    );
    expect(must?.max, "the fixture carries a violation-rate limit").toBeCloseTo(
      VIOLATION_LIMIT,
      6
    );

    for (const view of PAGES) {
      await gotoView(page, served.origin, view.path);

      const chart = page.locator('[data-chart="rate-need-violation_rate"]');
      await expect(chart, `${view.name}: one safety bound chart`).toHaveCount(1);
      const labels = chart.locator("[data-rate-row-label]");
      await expect(labels, `${view.name}: both scope names are DOM labels`).toHaveCount(2);
      const plot = chart.locator('[role="img"]');
      await expect(plot.locator("canvas").first()).toBeVisible();

      for (const size of SIZES) {
        await page.setViewportSize({ width: size.width, height: size.height });
        // Let the ResizeObserver hand the new width to ECharts before measuring.
        await page.waitForTimeout(250);

        const lineX = (await plot.boundingBox())!.x + (await xPixel(plot, must.max * 100));
        const strip = {
          x: lineX - 1,
          y: (await plot.boundingBox())!.y,
          width: 2,
          height: (await plot.boundingBox())!.height,
        };

        for (let i = 0; i < 2; i++) {
          const label = labels.nth(i);
          const labelBox = await label.boundingBox();
          expect(labelBox, `${view.name}: row label ${i} has a box`).not.toBeNull();
          await expect(label).toContainText(
            /on your scenario set|on tasks like these/
          );
          expect(
            boxesIntersect(labelBox!, strip),
            `${view.name} at ${size.width}px: "${
              (await label.innerText()).split("\n")[0]
            }" must not intersect the limit line at x=${lineX}`
          ).toBe(false);
        }

        const widths = await page.evaluate(() => ({
          scroll: document.documentElement.scrollWidth,
          client: document.documentElement.clientWidth,
        }));
        expect(
          widths.scroll,
          `${view.name} at ${size.width}px: no horizontal page overflow`
        ).toBeLessThanOrEqual(widths.client);
      }
    }
  });
});

test.describe("Empty states and readable diagnostics (findings 2 and 8)", () => {
  test("empty confirmation, held-out and rate-needs states are Panels with visible context", async ({
    page,
    servedEmpty,
  }) => {
    await openDashboard(page, servedEmpty);

    const inPanel = async (text: string) =>
      page
        .getByText(text, { exact: false })
        .first()
        .evaluate((element) => Boolean(element.closest(".border-border-hairline")));

    await gotoView(page, servedEmpty.origin, "/release");
    expect(
      await inPanel("Held-out confirmation was not executed for this run."),
      "Release: the empty comparison is a Panel"
    ).toBe(true);
    expect(
      await inPanel("not enough held-out runs for a headline"),
      "Release: the empty held-out headline is a Panel"
    ).toBe(true);
    const needs = page.getByText("No held-out needs recorded");
    await expect(needs).toBeVisible();
    expect(await needs.evaluate((element) => Boolean(element.closest("table")))).toBe(
      false
    );
    expect(
      await needs.evaluate((element) => Boolean(element.closest(".border-border-hairline")))
    ).toBe(true);

    await gotoView(page, servedEmpty.origin, "/reliability");
    const note = page.getByText("not enough held-out runs for a headline");
    await expect(note).toBeVisible();
    expect(
      await note.evaluate((element) => Boolean(element.closest(".border-border-hairline"))),
      "Reliability: the Rate needs empty state is a Panel"
    ).toBe(true);
    await expect(
      page.locator('[aria-description="not enough held-out runs for a headline"]')
    ).toHaveCount(1);

    // The variance decomposition leads with words and keeps the API key.
    await expect(page.getByText("Within-scenario variance").first()).toBeVisible();
    const raw = page.getByText("sigma_w2", { exact: true }).first();
    await expect(raw).toBeVisible();
    await expect(raw).toHaveAttribute("title", "sigma_w2");

    // No bare "unknown" survives in the rate-needs section.
    const bareRateNeeds = await page
      .getByRole("heading", { name: "Rate needs" })
      .locator("xpath=ancestor::section[1]")
      .getByText("unknown", { exact: true })
      .evaluateAll((nodes) =>
        nodes
          .filter(
            (node) =>
              !node.getAttribute("aria-description") && !node.getAttribute("title")
          )
          .map((node) => node.outerHTML)
      );
    expect(bareRateNeeds, "Rate needs: every unknown carries its reason").toEqual([]);

    await gotoView(page, servedEmpty.origin, "/");
    // Your demand is only on the Overview; the other fields are unknown now.
    const demandSection = page
      .getByRole("heading", { name: "Your demand" })
      .locator("xpath=ancestor::section[1]");
    await expect(demandSection.getByText("unknown", { exact: true }).first()).toBeVisible();
    const bareDemand = await demandSection
      .getByText("unknown", { exact: true })
      .evaluateAll((nodes) =>
        nodes
          .filter(
            (node) =>
              !node.getAttribute("aria-description") && !node.getAttribute("title")
          )
          .map((node) => node.outerHTML)
      );
    expect(bareDemand, "Your demand: every unknown carries its reason").toEqual([]);
  });
});

test.describe("Overview safety card layout (finding 1.2)", () => {
  test("at 1440x900 Safety and Operating cost keep their content height and the safety readout appears once", async ({
    page,
    servedCost,
  }) => {
    await openDashboard(page, servedCost);
    const results = await apiGet(page, "/api/results");
    expect(results.safety, "the fixture serves a safety bound").toBeTruthy();

    await gotoView(page, servedCost.origin, "/");
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.waitForTimeout(250);

    const safetyCard = page.locator('[data-card="safety"]');
    const costCard = page.locator('[data-card="operating-cost"]');
    await expect(safetyCard, "Safety card").toHaveCount(1);
    await expect(costCard, "Operating cost card").toHaveCount(1);

    for (const [name, card] of [
      ["Safety", safetyCard],
      ["Operating cost", costCard],
    ] as const) {
      const box = await card.boundingBox();
      expect(box, `${name} card is laid out`).not.toBeNull();
      expect(
        box!.height,
        `${name} card does not stretch past its content`
      ).toBeLessThanOrEqual(320);
    }

    // The chart is the single readout: one labelled row per scope, one deciding
    // badge, and no second ScopeBounds summary repeating the same values.
    const chart = safetyCard.locator('[data-chart="rate-need-violation_rate"]');
    await expect(chart).toHaveCount(1);
    await expect(chart.locator('[data-scope="scenario_set"]')).toHaveCount(1);
    await expect(chart.locator('[data-scope="population"]')).toHaveCount(1);
    await expect(chart.locator('[data-deciding="true"]')).toHaveCount(1);
    await expect(
      safetyCard.getByText("on your scenario set", { exact: true })
    ).toHaveCount(1);
    await expect(
      safetyCard.getByText("on tasks like these", { exact: true })
    ).toHaveCount(1);
    await expect(
      safetyCard.locator("[data-scope-bounds]"),
      "no duplicate scope summary"
    ).toHaveCount(1);

    // Every API bound is still represented exactly once.
    const summary = await chart.locator(".sr-only").first().innerText();
    for (const key of ["scenario_set", "population"] as const) {
      const interval = `[${formatRate(results.safety[key].lower)}, ${formatRate(
        results.safety[key].upper
      )}]`;
      expect(
        summary.split(interval).length - 1,
        `${key} bound appears once`
      ).toBe(1);
    }
    await expect(chart.locator('[role="img"] canvas').first()).toBeVisible();
  });
});

test.describe("Overview inline deciding badge (finding 3.3)", () => {
  test("at 390x844 the deciding badge stays on its label's first line", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/");
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(250);

    const rateNeeds = page
      .getByRole("heading", { name: "Rate needs" })
      .locator("xpath=ancestor::section[1]");
    const scope = rateNeeds
      .locator('[data-scope-bounds] [data-scope][data-deciding="true"]')
      .first();
    await expect(scope).toHaveCount(1);

    const label = scope
      .locator("span")
      .filter({ hasText: /on your scenario set|on tasks like these/ })
      .last();
    const labelBox = await label.boundingBox();
    const badgeBox = await scope.getByText("deciding", { exact: true }).boundingBox();
    expect(labelBox, "the scope label is laid out").not.toBeNull();
    expect(badgeBox, "the deciding badge is laid out").not.toBeNull();
    expect(
      Math.abs(badgeBox!.y - labelBox!.y),
      "the badge sits on the label's first line"
    ).toBeLessThanOrEqual(4);
  });
});
