import { test, expect, openDashboard } from "./fixtures";
import { gotoView } from "./helpers";

/**
 * Task 61: two phone-width defects on Stress & Reliability.
 * A) The rate-need chart fits 320 and 390: every scope label and every x-axis
 *    label ECharts actually paints lies fully inside the canvas and the
 *    chart's box (no left clipping), and every chart paints 0%, 50% and 100%.
 * B) The scope-bounds table names the sideways gesture and every column
 *    header is reachable by scrolling at phone widths.
 */

const PHONE_WIDTHS = [320, 390] as const;

for (const width of PHONE_WIDTHS) {
  test(`rate-need chart: every label and tick inside its box at ${width}`, async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await page.setViewportSize({ width, height: 844 });
    await gotoView(page, served.origin, "/reliability");

    const charts = page.locator('[data-chart^="rate-need-"]');
    expect(await charts.count()).toBeGreaterThan(0);

    // The axis ticks are drawn on the ECharts canvas now, not as spans; wait
    // for each chart instance to have laid out its axis scale.
    await expect
      .poll(() =>
        page.evaluate(() =>
          Array.from(
            document.querySelectorAll<HTMLElement>('[data-chart^="rate-need-"]')
          ).every((chart) => {
            const instance = (
              chart.querySelector("[role='img']") as any
            )?.__fmChart;
            const pixel = instance?.convertToPixel({ xAxisIndex: 0 }, 0);
            return typeof pixel === "number" && Number.isFinite(pixel);
          })
        )
      )
      .toBe(true);

    const results = await page.evaluate(() => {
      const outside: Array<{
        chart: string;
        kind: string;
        text: string;
        left: number;
        right: number;
        top: number;
        bottom: number;
        boxLeft: number;
        boxRight: number;
        boxTop: number;
        boxBottom: number;
      }> = [];
      const paintedByChart: Array<{ chart: string; labels: string[] }> = [];
      let labelCount = 0;

      for (const chart of Array.from(
        document.querySelectorAll<HTMLElement>('[data-chart^="rate-need-"]')
      )) {
        const box = chart.getBoundingClientRect();
        const plot = chart.querySelector<HTMLElement>("[role='img']");
        if (!plot) throw new Error("rate-need chart has no ECharts canvas");
        const instance = (plot as any).__fmChart;
        if (!instance) throw new Error("rate-need chart has no ECharts instance");
        const canvas = plot.querySelector("canvas") ?? plot;
        const canvasBox = canvas.getBoundingClientRect();

        const labels = Array.from(
          chart.querySelectorAll<HTMLElement>("[data-scope]")
        );
        labelCount += labels.length;

        const record = (
          kind: string,
          text: string,
          rect: { left: number; right: number; top: number; bottom: number }
        ) => {
          outside.push({
            chart: chart.dataset.chart ?? "",
            kind,
            text,
            ...rect,
            boxLeft: box.left,
            boxRight: box.right,
            boxTop: box.top,
            boxBottom: box.bottom,
          });
        };

        const check = (kind: string, element: HTMLElement) => {
          const rect = element.getBoundingClientRect();
          if (rect.width === 0) {
            record(kind, `${(element.textContent ?? "").trim()} (zero width)`, rect);
          } else if (rect.left < box.left - 1 || rect.right > box.right + 1) {
            record(kind, (element.textContent ?? "").trim(), rect);
          }
        };

        check("canvas", plot);
        labels.forEach((label) => check("label", label));

        // Only labels ECharts actually drew count: the axis view's text
        // elements, not the scale's computed labels. axisLabel.show = false
        // and overlap hiding both leave this list shorter.
        const axisModel = instance.getModel().getComponent("xAxis", 0);
        const texts: any[] = [];
        const walk = (element: any) => {
          if (
            typeof element?.style?.text === "string" &&
            String(element.anid ?? "").startsWith("label_")
          ) {
            texts.push(element);
          }
          for (const child of element?.children?.() ?? []) walk(child);
        };
        walk(instance.getViewOfComponentModel(axisModel)?.group);

        const painted = texts.filter((element) => {
          if (!/^\d+(\.\d+)?%$/.test(element.style.text.trim())) return false;
          for (let node: any = element; node; node = node.parent) {
            if (node.ignore || node.invisible || node.style?.opacity === 0) {
              return false;
            }
          }
          return true;
        });

        // The labels the user actually sees on this chart: 0%, 50% and 100%
        // must all be among them, not just exist on the computed scale.
        paintedByChart.push({
          chart: chart.dataset.chart ?? "",
          labels: painted.map((element) => element.style.text.trim()),
        });

        for (const element of painted) {
          // The painted rect: local text bounds through the element's full
          // transform, then the canvas's page offset. A clipped glyph keeps
          // its unclipped bounds, so the canvas edge test below catches it.
          const rect = element.getBoundingRect().clone();
          const transform = element.getComputedTransform();
          if (transform) rect.applyTransform(transform);
          const left = canvasBox.left + rect.x;
          const top = canvasBox.top + rect.y;
          const right = left + rect.width;
          const bottom = top + rect.height;
          const outOf = (frame: DOMRect) =>
            left < frame.left - 1 ||
            right > frame.right + 1 ||
            top < frame.top - 1 ||
            bottom > frame.bottom + 1;
          if (
            rect.width === 0 ||
            rect.height === 0 ||
            outOf(canvasBox) ||
            outOf(box)
          ) {
            record("tick", element.style.text, { left, right, top, bottom });
          }
        }
      }

      return { outside, paintedByChart, labelCount };
    });

    // Both scopes are present, and every chart paints the readable anchors of
    // its 0..100% axis, fully inside the canvas and the chart box.
    expect(results.labelCount).toBeGreaterThanOrEqual(2);
    for (const { chart, labels } of results.paintedByChart) {
      expect(labels.length, `${chart}: painted x-axis labels`).toBeGreaterThanOrEqual(3);
      expect(labels, `${chart}: 0%, 50% and 100% are painted`).toEqual(
        expect.arrayContaining(["0%", "50%", "100%"])
      );
    }
    expect(results.outside, "labels and ticks outside the canvas or chart box").toEqual(
      []
    );
  });

  test(`scope-bounds table: hint shown and every column reachable at ${width}`, async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await page.setViewportSize({ width, height: 844 });
    await gotoView(page, served.origin, "/reliability");

    // Name the gesture, as the Leaderboard and Trade-offs tables do.
    await expect(
      page.getByText("Scroll sideways to see every column.").first()
    ).toBeVisible();

    const tables = page.locator(
      '[role="region"][aria-label$="bounds table"]'
    );
    expect(await tables.count()).toBeGreaterThan(0);

    const report = await page.evaluate(() => {
      const headers: string[] = [];
      const unreachable: string[] = [];
      let hadToScroll = 0;

      for (const region of Array.from(
        document.querySelectorAll<HTMLElement>(
          '[role="region"][aria-label$="bounds table"]'
        )
      )) {
        for (const th of Array.from(
          region.querySelectorAll<HTMLElement>("thead th")
        )) {
          const text = (th.textContent ?? "").trim();
          headers.push(text);
          th.scrollIntoView({ block: "nearest", inline: "center" });
          const rect = th.getBoundingClientRect();
          const box = region.getBoundingClientRect();
          if (
            rect.width === 0 ||
            rect.left < box.left - 1 ||
            rect.right > box.right + 1
          ) {
            unreachable.push(`${region.getAttribute("aria-label")}: ${text}`);
          }
        }
        if (region.scrollLeft > 1) hadToScroll += 1;
        region.scrollLeft = 0;
      }

      return { headers, unreachable, hadToScroll };
    });

    // Same table content as before: both scopes' columns and "Deciding" kept.
    expect(report.headers).toEqual(
      expect.arrayContaining(["Scope", "n", "k", "Limit", "Deciding"])
    );
    expect(report.unreachable, "column headers not reachable by scrolling").toEqual([]);
    // The table really overflows at this width, so the scroll checks above
    // proved reach, not a table that already fits.
    expect(report.hadToScroll).toBeGreaterThan(0);
  });
}
