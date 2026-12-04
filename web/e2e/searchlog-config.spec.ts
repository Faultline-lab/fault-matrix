import { test, expect, openDashboard } from "./fixtures";
import type { Page } from "@playwright/test";
import { apiGet, gotoView } from "./helpers";
import { AxeBuilder } from "@axe-core/playwright";

/**
 * Task 45B: the new search-log statistics charts and the four-tab
 * configuration detail. Every assertion compares the rendered numbers with the
 * API response the page itself consumed.
 */

interface MatrixCell {
  runs: number;
  successes: number;
  violations: number;
  errors: number;
  success_rate: number | null;
}

interface MatrixPage {
  scenarios: string[];
  items: Array<{
    config_id: string;
    cells: Record<string, MatrixCell>;
  }>;
  total: number;
  offset: number;
  limit: number;
}

interface RacingRound {
  round: number;
  scenarios_so_far: number;
  alive_before: number;
  alive_after: number;
  eliminated: Record<string, number>;
}

interface ScenarioSummary {
  scenario: string;
  runs: number;
  latency_s: {
    min: number;
    q1: number;
    median: number;
    q3: number;
    max: number;
  } | null;
  outliers: number[];
}

interface RunRecord {
  config_id: string;
  scenario: string;
  seed: number;
  error: string | null;
  success: number;
  violation: number;
}

interface RunsPage {
  items: RunRecord[];
  total: number;
}

async function recommendedConfigId(page: import("@playwright/test").Page): Promise<string> {
  const results = await apiGet(page, "/api/results");
  let configId = results?.recommendation?.config_id || results?.incumbent?.config_id;
  if (!configId) {
    const lb = await apiGet(page, "/api/leaderboard?limit=1");
    configId = lb?.items?.[0]?.config_id;
  }
  expect(configId).toBeTruthy();
  return configId as string;
}

/**
 * Serve one complete run page for every /api/runs request, so a test can prove
 * what the grid does with a run the results file does not have.
 */
async function serveRunPage(page: Page, runPage: RunsPage): Promise<void> {
  await page.route(/\/api\/runs\?/, (route) => route.fulfill({ json: runPage }));
}

test.describe("Experiments (search log) charts", () => {
  test("every heatmap cell shows the success rate and counts of /api/scenario-matrix", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/search-log");

    const matrix = (await apiGet(
      page,
      "/api/scenario-matrix?phase=race&offset=0&limit=25"
    )) as MatrixPage;

    const rendered = await page.evaluate(() =>
      Array.from(document.querySelectorAll<HTMLElement>("[data-cell]")).map((cell) => ({
        key: cell.getAttribute("data-cell"),
        rate: cell.getAttribute("data-rate"),
        runs: cell.getAttribute("data-runs"),
        errors: cell.getAttribute("data-errors"),
        notRun: cell.getAttribute("data-not-run"),
      }))
    );

    expect(rendered.length).toBe(matrix.items.length * matrix.scenarios.length);

    for (const [rowIndex, row] of matrix.items.entries()) {
      for (const [colIndex, scenario] of matrix.scenarios.entries()) {
        const key = `${rowIndex}-${colIndex}`;
        const element = rendered.find((entry) => entry.key === key);
        expect(element, `heatmap cell ${key}`).toBeDefined();
        const cell = row.cells[scenario];
        if (!cell) {
          // No cell in the API's response is "no run", never an "unknown" rate.
          expect(element!.rate).toBe("");
          expect(element!.notRun, `heatmap cell ${key} says no run`).toBe("true");
          continue;
        }
        expect(element!.notRun).toBeNull();
        expect(element!.rate).toBe(
          cell.success_rate === null ? "" : String(cell.success_rate)
        );
        expect(element!.runs).toBe(String(cell.runs));
        expect(element!.errors).toBe(String(cell.errors));
      }
    }

    // Rows are the API's configuration order.
    const rowHeaders = await page.evaluate(() =>
      Array.from(document.querySelectorAll<HTMLElement>("[data-chart='scenario-heatmap'] tbody th")).map(
        (th) => th.textContent?.trim()
      )
    );
    expect(rowHeaders).toEqual(matrix.items.map((row) => row.config_id));

    // The ECharts heatmap carries the same cells and rates as the table.
    const option = await page.evaluate(() => {
      const chartEl = document.querySelector<HTMLElement>(
        '[data-chart="scenario-heatmap"] [role="img"]'
      );
      const opt = (chartEl as any)?.__fmChart?.getOption();
      return {
        types: (opt?.series ?? []).map((series: any) => series.type),
        data: (opt?.series ?? []).flatMap((series: any) =>
          (series.data ?? []).map((d: any) => ({ value: d.value, notRun: d.notRun }))
        ),
      };
    });
    expect(option.types).toContain("heatmap");
    expect(option.data.length).toBe(matrix.items.length * matrix.scenarios.length);

    for (const [rowIndex, row] of matrix.items.entries()) {
      for (const [colIndex, scenario] of matrix.scenarios.entries()) {
        const item = option.data.find(
          (entry) => entry.value[0] === colIndex && entry.value[1] === rowIndex
        );
        expect(item, `heatmap point ${rowIndex}-${colIndex}`).toBeDefined();
        const cell = row.cells[scenario];
        expect(item!.value[2]).toBe(cell ? cell.success_rate : null);
        expect(item!.notRun).toBe(!cell);
      }
    }
  });

  test("renders the heatmap with no console error or page error", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);

    const problems: string[] = [];
    page.on("console", (message) => {
      if (message.type() === "error") problems.push(message.text());
    });
    page.on("pageerror", (error) => problems.push(error.message));

    await gotoView(page, served.origin, "/search-log");
    const chart = page.locator('[data-chart="scenario-heatmap"] [role="img"]');
    await expect(chart.locator("canvas").first()).toBeVisible();
    await expect
      .poll(() =>
        chart.evaluate(
          (element: any) => element.__fmChart?.getOption()?.series?.length ?? 0
        )
      )
      .toBeGreaterThan(0);

    expect(problems).toEqual([]);
  });

  test("the racing table shows every racing_rounds row the API returns", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/search-log");

    const results = await apiGet(page, "/api/results");
    const rounds = (results.racing_rounds ?? null) as RacingRound[] | null;
    expect(rounds, "the toy results carry racing_rounds").not.toBeNull();

    const rendered = await page.evaluate(() =>
      Array.from(document.querySelectorAll<HTMLElement>("[data-round]")).map((row) => ({
        round: row.getAttribute("data-round"),
        before: row.getAttribute("data-alive-before"),
        after: row.getAttribute("data-alive-after"),
      }))
    );

    expect(rendered).toEqual(
      rounds!.map((round) => ({
        round: String(round.round),
        before: String(round.alive_before),
        after: String(round.alive_after),
      }))
    );

    const chart = page.locator('[data-chart="racing-rounds"]');
    await expect(chart.locator('[role="img"] canvas')).toBeVisible();
    const summary = chart.locator("p.sr-only").first();
    await expect(summary).toContainText("Racing rounds.");
    for (const round of rounds!) {
      await expect(summary).toContainText(
        `Round ${round.round}: ${round.alive_before} alive before, ${round.alive_after} alive after`
      );
    }
  });

  test("the status filter offers only statuses whose API total has entries (D2)", async ({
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

    const optionTexts = await page.locator("#search-log-status option").allInnerTexts();
    for (const status of statuses) {
      const res = await apiGet(
        page,
        `/api/search-log?status=${encodeURIComponent(status)}&limit=1`
      );
      const label = `${status} (${new Intl.NumberFormat("en-US").format(res.total)})`;
      if (res.total > 0) {
        expect(optionTexts).toContain(label);
      } else {
        expect(optionTexts).not.toContain(label);
      }
    }
  });
});

test.describe("Configuration detail tabs", () => {
  test("the box plot rows equal the API's scenario_summary (race and held-out)", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const configId = await recommendedConfigId(page);
    const config = await apiGet(page, `/api/config/${encodeURIComponent(configId)}`);
    await gotoView(page, served.origin, `/config/${encodeURIComponent(configId)}?tab=failure`);

    const readRows = async (chartLabel: string) =>
      page.evaluate((label) => {
        const root = Array.from(
          document.querySelectorAll<HTMLElement>("[data-chart]")
        ).find((element) => element.getAttribute("data-chart") === `box-plots-${label}`);
        if (!root) return null;
        const chart = root.querySelector<HTMLElement>('[role="img"]');
        const option = (chart as any)?.__fmChart?.getOption();
        const series = (option?.series ?? []).find(
          (candidate: any) => candidate.type === "boxplot"
        );
        const scenarios: string[] = option?.yAxis?.[0]?.data ?? [];
        return scenarios.map((scenario, index) => {
          const value = series?.data?.[index];
          return {
            scenario,
            data: Array.isArray(value) ? value.map(Number) : null,
          };
        });
      }, chartLabel);

    const readTableRows = async (chartLabel: string) =>
      page.evaluate((label) => {
        const root = Array.from(
          document.querySelectorAll<HTMLElement>("[data-chart]")
        ).find((element) => element.getAttribute("data-chart") === `box-plots-${label}`);
        if (!root) return null;
        return Array.from(root.querySelectorAll<HTMLElement>("[data-scenario]")).map(
          (row) => ({
            scenario: row.getAttribute("data-scenario"),
            runs: row.getAttribute("data-runs"),
            min: row.getAttribute("data-min"),
            q1: row.getAttribute("data-q1"),
            median: row.getAttribute("data-median"),
            q3: row.getAttribute("data-q3"),
            max: row.getAttribute("data-max"),
          })
        );
      }, chartLabel);

    const expected = (summaries: ScenarioSummary[]) =>
      summaries.map((summary) => ({
        scenario: summary.scenario,
        data: summary.latency_s
          ? [
              summary.latency_s.min,
              summary.latency_s.q1,
              summary.latency_s.median,
              summary.latency_s.q3,
              summary.latency_s.max,
            ]
          : null,
      }));

    const expectedTable = (summaries: ScenarioSummary[]) =>
      summaries.map((summary) => ({
        scenario: summary.scenario,
        runs: String(summary.runs),
        min: summary.latency_s ? String(summary.latency_s.min) : "",
        q1: summary.latency_s ? String(summary.latency_s.q1) : "",
        median: summary.latency_s ? String(summary.latency_s.median) : "",
        q3: summary.latency_s ? String(summary.latency_s.q3) : "",
        max: summary.latency_s ? String(summary.latency_s.max) : "",
      }));

    expect(await readRows("Race scenarios")).toEqual(expected(config.scenario_summary));
    expect(await readTableRows("Race scenarios")).toEqual(
      expectedTable(config.scenario_summary)
    );

    expect(
      config.held_out_scenario_summary,
      "the toy results carry held-out confirmation runs"
    ).not.toBeNull();
    expect(await readRows("Held-out scenarios")).toEqual(
      expected(config.held_out_scenario_summary)
    );
    expect(await readTableRows("Held-out scenarios")).toEqual(
      expectedTable(config.held_out_scenario_summary)
    );
    const latencySection = page
      .getByRole("heading", { level: 2, name: "Scenario latency" })
      .locator("xpath=ancestor::section[1]");
    await expect(latencySection.getByText("held-out", { exact: true })).toBeVisible();
    await expect(
      latencySection.getByText(
        "Box: q1 to q3 with the median. Whiskers: min to max. Dots: values beyond 1.5 x IQR (Tukey)."
      )
    ).toBeVisible();
  });

  test("the outcome grid draws every run like /api/runs and says 'not run' for the rest", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const configId = await recommendedConfigId(page);
    const results = await apiGet(page, "/api/results");
    await gotoView(
      page,
      served.origin,
      `/config/${encodeURIComponent(configId)}?tab=failure`
    );

    // The complete run list of the configuration, page by page, as the view loads it.
    const runs: RunRecord[] = [];
    for (let offset = 0; ; offset += 1000) {
      const pageData = (await apiGet(
        page,
        `/api/runs?config_id=${encodeURIComponent(configId)}&offset=${offset}&limit=1000`
      )) as RunsPage;
      runs.push(...pageData.items);
      if (runs.length >= pageData.total || pageData.items.length === 0) break;
    }
    expect(runs.length).toBeGreaterThan(0);

    const grids = await page.evaluate(() =>
      Array.from(document.querySelectorAll<HTMLElement>("[data-chart='outcome-grid']")).map(
        (table) => ({
          phase: table.getAttribute("data-phase"),
          caption: table.querySelector("caption")?.textContent?.trim() ?? "",
          seeds: Array.from(table.querySelectorAll("thead th"))
            .slice(1)
            .map((th) => (th.textContent ?? "").replace("Seed ", "").trim()),
          rows: Array.from(table.querySelectorAll("tbody tr")).map((row) => ({
            scenario: row.querySelector("th")?.textContent?.trim() ?? "",
            cells: Array.from(row.querySelectorAll("td")).map((cell) => ({
              kind: cell.getAttribute("data-kind"),
              notRun: cell.getAttribute("data-not-run"),
              title: cell.getAttribute("title"),
            })),
          })),
        })
      )
    );

    const race = new Set<string>(results.inputs.race);
    const heldOut = new Set<string>(results.inputs.held_out);
    const runCells = new Set(runs.map((run) => `${run.scenario}|${run.seed}`));
    let drawn = 0;

    const phaseName: Record<string, string> = {
      race: "race scenarios",
      held_out: "held-out scenarios",
      none: "scenarios outside the inputs' lists",
    };

    for (const grid of grids) {
      const listed = grid.phase === "held_out" ? heldOut : race;
      for (const row of grid.rows) {
        // A "none" group holds exactly the runs outside both input lists.
        const inPhase =
          grid.phase === "none"
            ? !race.has(row.scenario) && !heldOut.has(row.scenario)
            : listed.has(row.scenario);
        expect(
          inPhase,
          `${grid.phase}: ${row.scenario} belongs in this group's inputs` +
            (grid.phase === "none" ? " (and in neither list)" : "")
        ).toBe(true);
        row.cells.forEach((cell, index) => {
          const key = `${row.scenario}|${Number(grid.seeds[index])}`;
          if (runCells.has(key)) {
            expect(cell.kind, `run ${key} is drawn`).toBeTruthy();
            expect(cell.notRun).toBeNull();
            drawn += 1;
          } else {
            expect(cell.notRun, `no run ${key}`).toBe("true");
            expect(cell.title).toBe("no run with this scenario and seed in the results file");
          }
        });
      }
      // Each caption names its own phase; the count is not computed in the browser.
      expect(
        grid.caption,
        `${grid.phase} caption names its own phase`
      ).toBe(
        `Scenario and seed outcomes, ${phaseName[grid.phase ?? "none"]}, from this configuration's run records`
      );
    }

    // Every run of the configuration appears exactly once, and no unloaded run is
    // reported as "not run".
    expect(drawn).toBe(runs.length);

    // Rows follow the inputs' order, and each phase has only the seeds it ran.
    const raceGrid = grids.find((grid) => grid.phase === "race");
    expect(raceGrid?.rows.map((row) => row.scenario)).toEqual(results.inputs.race);
    expect(raceGrid?.seeds).toEqual(
      [...new Set(runs.filter((run) => race.has(run.scenario)).map((run) => run.seed))]
        .sort((a, b) => a - b)
        .map(String)
    );
    const heldGrid = grids.find((grid) => grid.phase === "held_out");
    expect(heldGrid?.rows.map((row) => row.scenario)).toEqual(results.inputs.held_out);
    expect(heldGrid?.seeds).toEqual(
      [...new Set(runs.filter((run) => heldOut.has(run.scenario)).map((run) => run.seed))]
        .sort((a, b) => a - b)
        .map(String)
    );
  });

  test("the outcome grid says 'not run' for a run the complete list does not have", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const configId = await recommendedConfigId(page);
    const allRuns = (await apiGet(
      page,
      `/api/runs?config_id=${encodeURIComponent(configId)}&offset=0&limit=1000`
    )) as RunsPage;
    expect(allRuns.items.length).toBeGreaterThan(0);

    // The complete list, minus one run: the honest state of a results file that
    // never ran that cell.
    const [dropped, ...kept] = allRuns.items;
    await serveRunPage(page, { items: kept, total: allRuns.total - 1 });

    await gotoView(
      page,
      served.origin,
      `/config/${encodeURIComponent(configId)}?tab=failure`
    );

    const missing = page.locator('[data-chart="outcome-grid"] [data-not-run="true"]');
    await expect(missing).toHaveCount(1);
    await expect(missing).toHaveText("not run");
    await expect(missing).toHaveAttribute(
      "title",
      "no run with this scenario and seed in the results file"
    );
    expect(await missing.getAttribute("aria-label")).toContain(
      `${dropped!.scenario}, seed ${dropped!.seed}: not run.`
    );
  });

  test("a phase the inputs list but no run exists for is shown, labelled 'not run'", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const configId = await recommendedConfigId(page);
    const results = await apiGet(page, "/api/results");
    const heldOut = new Set<string>(results.inputs.held_out);
    expect(heldOut.size).toBeGreaterThan(0);

    const allRuns = (await apiGet(
      page,
      `/api/runs?config_id=${encodeURIComponent(configId)}&offset=0&limit=1000`
    )) as RunsPage;
    const kept = allRuns.items.filter((run) => !heldOut.has(run.scenario));
    expect(kept.length).toBeGreaterThan(0);
    expect(kept.length).toBeLessThan(allRuns.items.length);
    await serveRunPage(page, { items: kept, total: kept.length });

    await gotoView(
      page,
      served.origin,
      `/config/${encodeURIComponent(configId)}?tab=failure`
    );

    const section = page.locator("section").filter({
      has: page.getByRole("heading", { level: 2, name: "Scenario outcomes" }),
    });
    // The phase is never dropped: its heading and its own "not run" state show.
    await expect(
      section.getByRole("heading", { level: 3, name: "Held-out scenarios, by seed" })
    ).toBeVisible();
    await expect(
      section.getByText("not run: no held-out run records in the results file.")
    ).toBeVisible();
    await expect(section.getByRole("table", { name: /held-out scenarios/ })).toHaveCount(0);
  });

  test("the search funnel scales configurations and confirmation runs apart in ECharts", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/search-log");
    const results = await apiGet(page, "/api/results");

    const groups = await page.evaluate(() =>
      Array.from(document.querySelectorAll<HTMLElement>("[data-scale]")).map((group) => {
        const scale = group.getAttribute("data-scale");
        const caption =
          document
            .querySelector<HTMLElement>(`[data-scale-caption="${scale}"]`)
            ?.textContent?.trim() ?? "";
        const chartEl = group.querySelector<HTMLElement>('[role="img"]');
        const opt = (chartEl as any)?.__fmChart?.getOption();
        const seriesData = opt?.series?.[0]?.data ?? [];
        const labelFn = opt?.series?.[0]?.label?.formatter;
        const lone = group.querySelector<HTMLElement>("[data-stage]");
        return {
          scale,
          caption,
          hasCanvas: Boolean(chartEl?.querySelector("canvas")),
          stage: lone
            ? {
                key: lone.getAttribute("data-stage"),
                value: lone.getAttribute("data-value"),
              }
            : null,
          stages: seriesData.map((d: any) => ({
            key: d?.stage?.key,
            value: d?.value,
            labelText: typeof labelFn === "function" ? labelFn({ data: d }) : "",
          })),
        };
      })
    );

    const configurations = groups.find((group) => group.scale === "configurations");
    const confirmations = groups.find((group) => group.scale === "runs");
    expect(configurations, "the configurations group").toBeDefined();
    expect(confirmations, "the runs group").toBeDefined();
    expect(configurations!.hasCanvas).toBe(true);
    expect(configurations!.stages.length).toBeGreaterThan(1);

    // A lone confirmation stage draws no bar and no chart: the panel shows its
    // number as text, so a bar can never be read as the configurations' scale.
    expect(confirmations!.hasCanvas).toBe(false);
    expect(confirmations!.stages).toHaveLength(0);
    expect(confirmations!.stage).toEqual({
      key: "confirm",
      value: String(results.counts.runs_confirm),
    });

    // Zero removal counts format as "0", never "-0" or "−0".
    for (const s of configurations!.stages) {
      expect(s.labelText).not.toMatch(/^[-−]0(\s|$)/);
    }

    expect(confirmations!.caption).toContain("Counted in runs, not configurations");
    expect(confirmations!.caption).toContain("separate scale");
    expect(confirmations!.caption).toContain("single stage");
    expect(configurations!.caption).toContain("Counted in configurations");
    expect(Number(confirmations!.stage!.value)).toBe(results.counts.runs_confirm);
    expect(Number(confirmations!.stage!.value)).toBeLessThan(
      Math.max(...configurations!.stages.map((stage: any) => stage.value))
    );
  });

  test("the heatmap legend states the fill scale's end values and the null mark", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    await gotoView(page, served.origin, "/search-log");

    const legend = page.locator('[data-chart-legend="scenario-heatmap"]');
    await expect(legend).toBeVisible();
    await expect(legend.getByText("0%", { exact: true })).toBeVisible();
    await expect(legend.getByText("100%", { exact: true })).toBeVisible();
    await expect(legend.getByText("no success rate (unknown)")).toBeVisible();
    await expect(legend.getByText("no run (not in the response)")).toBeVisible();
    await expect(legend).toContainText("runner errors");
  });

  test("every detail table is reachable in a focusable scroll region at 390 px", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const configId = await recommendedConfigId(page);
    await page.setViewportSize({ width: 390, height: 844 });

    for (const tab of ["overview", "metrics", "failure", "runs"]) {
      await gotoView(page, served.origin, `/config/${encodeURIComponent(configId)}?tab=${tab}`);
      const tables = await page.evaluate(() =>
        Array.from(document.querySelectorAll<HTMLElement>("table")).map((table) => {
          const region = table.closest<HTMLElement>('[role="region"]');
          return {
            caption: table.querySelector("caption")?.textContent?.trim() ?? "",
            hasRegion: Boolean(region),
            tabIndex: region?.getAttribute("tabindex") ?? null,
            overflowX: region ? getComputedStyle(region).overflowX : null,
            nested: Boolean(region?.parentElement?.closest('[role="region"]')),
            withinParent: region?.parentElement
              ? region.clientWidth <= region.parentElement.clientWidth + 1
              : false,
          };
        })
      );

      expect(tables.length, `${tab} has tables`).toBeGreaterThan(0);
      for (const table of tables) {
        expect(table.hasRegion, `${tab}: "${table.caption}" sits in a scroll region`).toBe(true);
        expect(table.tabIndex, `${tab}: "${table.caption}" is keyboard reachable`).toBe("0");
        expect(table.overflowX, `${tab}: "${table.caption}" scrolls sideways`).toBe("auto");
        expect(table.nested, `${tab}: "${table.caption}" has exactly one scroll region`).toBe(false);
        expect(table.withinParent, `${tab}: "${table.caption}" stays inside its section`).toBe(true);
      }
    }
  });

  test("the open tab is restored from the URL and the next tab is written back", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const configId = await recommendedConfigId(page);
    const path = `/config/${encodeURIComponent(configId)}`;

    await gotoView(page, served.origin, `${path}?tab=metrics`);
    await expect(page.getByRole("tab", { name: "Metrics & musts" })).toHaveAttribute(
      "aria-selected",
      "true"
    );
    await expect(page.getByRole("heading", { level: 2, name: "Distribution" })).toBeVisible();

    await page.getByRole("tab", { name: "Failure profile" }).click();
    await expect(page).toHaveURL(/tab=failure/);
    await expect(page.getByRole("heading", { level: 2, name: "Scenario latency" })).toBeVisible();

    // A full reload keeps the tab.
    await page.reload();
    await page.waitForSelector("[data-ready]");
    await expect(page.getByRole("tab", { name: "Failure profile" })).toHaveAttribute(
      "aria-selected",
      "true"
    );

    await page.getByRole("tab", { name: "Runs" }).click();
    await expect(page).toHaveURL(/tab=runs/);
    await expect(page.getByRole("table", { name: "Runs", exact: true })).toBeVisible();
  });

  test("neither view scrolls the page sideways at 390, 1024 and 1440 px", async ({
    page,
    served,
  }) => {
    await openDashboard(page, served);
    const configId = await recommendedConfigId(page);
    const paths = [
      "/search-log",
      "/search-log?phase=held_out",
      `/config/${encodeURIComponent(configId)}?tab=overview`,
      `/config/${encodeURIComponent(configId)}?tab=metrics`,
      `/config/${encodeURIComponent(configId)}?tab=failure`,
      `/config/${encodeURIComponent(configId)}?tab=runs`,
    ];

    for (const width of [390, 1024, 1440]) {
      await page.setViewportSize({ width, height: 844 });
      for (const path of paths) {
        await gotoView(page, served.origin, path);
        const sizes = await page.evaluate(() => ({
          scroll: document.documentElement.scrollWidth,
          client: document.documentElement.clientWidth,
        }));
        expect(
          sizes.scroll,
          `${path} at ${width}px: scrollWidth ${sizes.scroll} must not exceed clientWidth ${sizes.client}`
        ).toBeLessThanOrEqual(sizes.client);
      }
    }
  });
});

test.describe("Configuration detail tab accessibility", () => {
  test("no serious axe violation on the three non-default tabs", async ({ page, served }) => {
    await openDashboard(page, served);
    const configId = await recommendedConfigId(page);

    for (const tab of ["metrics", "failure", "runs"]) {
      await gotoView(page, served.origin, `/config/${encodeURIComponent(configId)}?tab=${tab}`);
      const results = await new AxeBuilder({ page }).analyze();
      const serious = results.violations.filter(
        (violation) => violation.impact === "serious" || violation.impact === "critical"
      );
      expect(
        serious.map((violation) => `${violation.id} (${violation.nodes[0]?.target?.join(", ")})`),
        `serious/critical axe violations on the ${tab} tab`
      ).toEqual([]);
    }
  });
});
