import fs from "node:fs";
import path from "node:path";
import { test, expect, openDashboard, getFixturePath } from "./fixtures";
import { gotoView, getViews } from "./helpers";
import { PERF_JSON_PATH } from "./env";

test.describe("Performance Suite @chromium-only", () => {
  test(
    "toy fixture load time to data-ready <= 1500ms on all views @chromium-only",
    { tag: "@chromium-only" },
    async ({ page, served }) => {
      await openDashboard(page, served);

      const views = await getViews(page);
      const viewTimes: Record<string, number> = {};

      for (const view of views) {
        const start = performance.now();
        await page.goto(`${served.origin}${view.path}`);
        await page.waitForSelector("[data-ready]");
        const elapsed = Math.round(performance.now() - start);

        viewTimes[view.name] = elapsed;
        expect(
          elapsed,
          `View ${view.name} (${view.path}) took ${elapsed} ms to reach [data-ready] (max allowed 1500 ms)`
        ).toBeLessThanOrEqual(1500);
      }

      console.log("\n--- View Load Times (toy fixture) ---");
      console.table(
        Object.entries(viewTimes).map(([view, ms]) => ({
          view,
          "load time": `${ms} ms`,
        }))
      );

      // Record load times
      fs.mkdirSync(path.dirname(PERF_JSON_PATH), { recursive: true });
      let existingPerf: Record<string, any> = {};
      if (fs.existsSync(PERF_JSON_PATH)) {
        existingPerf = JSON.parse(fs.readFileSync(PERF_JSON_PATH, "utf-8"));
      }

      existingPerf.viewTimes = viewTimes;
      fs.writeFileSync(
        PERF_JSON_PATH,
        JSON.stringify(existingPerf, null, 2),
        "utf-8"
      );
    }
  );
});

test.describe("g3000 Performance & Scrolling @chromium-only", () => {
  test.use({ resultsFile: getFixturePath("g3000-plain.json") });

  test(
    "g3000-plain: Leaderboard <= 3000ms and longest scroll frame gap <= 200ms @chromium-only",
    { tag: "@chromium-only" },
    async ({ page, served }) => {
      // 1. Measure Leaderboard load time to data-ready
      // First hit served.url to establish session cookie
      await page.goto(served.url);
      await page.waitForSelector("[data-ready]");

      const start = performance.now();
      await page.goto(`${served.origin}/leaderboard`);
      await page.waitForSelector("[data-ready]");
      const leaderboardMs = Math.round(performance.now() - start);

      expect(
        leaderboardMs,
        `Leaderboard with 3,000 rows took ${leaderboardMs} ms to reach data-ready (max allowed 3000 ms)`
      ).toBeLessThanOrEqual(3000);

      // 2. Open CDP session for frame tracing
      const cdp = await page.context().newCDPSession(page);
      const traceEvents: any[] = [];

      cdp.on("Tracing.dataCollected", (data: { value: any[] }) => {
        if (data && Array.isArray(data.value)) {
          traceEvents.push(...data.value);
        }
      });

      await cdp.send("Tracing.start", {
        traceConfig: {
          includedCategories: [
            "devtools.timeline",
            "benchmark",
            "disabled-by-default-devtools.timeline",
            "disabled-by-default-devtools.timeline.frame",
          ],
        },
      });

      // Position mouse in the center of the virtual table body. The table sits
      // below the fold at 1280x800, so bring it into view first: a wheel outside
      // the viewport scrolls the page, not the table. The region (not the
      // rowgroup) is the scrollport and the only box small enough to have a
      // point inside the viewport.
      const scrollContainer = page.locator(
        '[role="region"][aria-label="Leaderboard table"]'
      );
      await scrollContainer.scrollIntoViewIfNeeded();
      const box = await scrollContainer.boundingBox();
      expect(box, "the leaderboard scroll container has a box").not.toBeNull();
      await page.mouse.move(box!.x + box!.width / 2, box!.y + box!.height / 2);

      // Mark the start of the scroll in the trace, so only frames produced while
      // the table is actually scrolling are measured. An idle page emits no frame
      // events at all: counting from an earlier paint would measure the idle time
      // between load and the first wheel, not a scroll stall.
      await page.evaluate(() => console.timeStamp("scroll-start"));

      // Scroll the table body from top to bottom in steps with mouse wheel over ~3 seconds
      const scrollSteps = 30;
      for (let i = 0; i < scrollSteps; i++) {
        await page.mouse.wheel(0, 400);
        await page.waitForTimeout(100);
      }

      // Stop tracing and wait for all events to be collected
      const tracingCompletePromise = new Promise<void>((resolve) => {
        cdp.once("Tracing.tracingComplete", () => resolve());
      });
      await cdp.send("Tracing.end");
      await tracingCompletePromise;
      await cdp.detach();

      // Collect frame events:
      // Chrome timeline frame events include "DrawFrame", "BeginFrame", "Screenshot", and "Commit".
      // Timestamps (ts) in Chromium CDP tracing are in microseconds.
      const scrollStart = traceEvents.find(
        (e) => e.name === "TimeStamp" && e.args?.data?.message === "scroll-start"
      );
      expect(
        scrollStart,
        "the trace contains the scroll-start marker"
      ).toBeDefined();

      const frameEvents = traceEvents
        .filter(
          (e) =>
            (e.name === "DrawFrame" ||
              e.name === "BeginFrame" ||
              e.name === "Screenshot" ||
              e.name === "Commit") &&
            e.ts >= scrollStart!.ts
        )
        .sort((a, b) => a.ts - b.ts);

      // A trace that lost the scroll frames must not pass as "smooth": 30 wheel
      // steps over ~3 s at any sane frame rate produce far more than 30 frames.
      expect(
        frameEvents.length,
        `The trace recorded ${frameEvents.length} frame events during the scroll`
      ).toBeGreaterThan(30);

      let longestGapMs = 0;
      for (let i = 1; i < frameEvents.length; i++) {
        const gap = (frameEvents[i].ts - frameEvents[i - 1].ts) / 1000;
        if (gap > longestGapMs) {
          longestGapMs = gap;
        }
      }

      longestGapMs = Math.round(longestGapMs);

      console.log(`\n--- g3000-plain Performance Results ---`);
      console.log(`Leaderboard time to data-ready: ${leaderboardMs} ms`);
      console.log(`Longest frame gap while scrolling: ${longestGapMs} ms`);

      expect(
        longestGapMs,
        `Longest gap between frames was ${longestGapMs} ms (max allowed 200 ms)`
      ).toBeLessThanOrEqual(200);

      // Write results to web/test-results/perf.json
      fs.mkdirSync(path.dirname(PERF_JSON_PATH), { recursive: true });
      let existingPerf: Record<string, any> = {};
      if (fs.existsSync(PERF_JSON_PATH)) {
        existingPerf = JSON.parse(fs.readFileSync(PERF_JSON_PATH, "utf-8"));
      }

      existingPerf.g3000LeaderboardReadyMs = leaderboardMs;
      existingPerf.longestScrollFrameGapMs = longestGapMs;

      fs.writeFileSync(
        PERF_JSON_PATH,
        JSON.stringify(existingPerf, null, 2),
        "utf-8"
      );
    }
  );
});
