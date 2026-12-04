// Evidence screenshots for the dashboard UI audit (task 31).
// Writes full-page PNGs to the output folder: `node scripts/ui-audit.mjs <out-folder>`
// (default: e2e/.tmp/ui-audit/before, or $FM_AUDIT_OUT).
// Not part of the test suite. Run from web/ after `npm run build && npm run licences`:
//   node scripts/ui-audit.mjs <out-folder>
// Starts its own servers on free ports, one per fixture, and leaves none running.
import fs from "node:fs";
import net from "node:net";
import path from "node:path";
import readline from "node:readline";
import { spawn, execSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const WEB_DIR = path.resolve(__dirname, "..");
const REPO = process.env.FM_REPO ? path.resolve(process.env.FM_REPO) : path.resolve(WEB_DIR, "..");
const PYTHON = process.env.FM_PYTHON || "python";
const FIXTURES = path.resolve(WEB_DIR, "e2e", ".fixtures");
const OUT_DIR = process.argv[2]
  ? path.resolve(process.argv[2])
  : process.env.FM_AUDIT_OUT
    ? path.resolve(process.env.FM_AUDIT_OUT)
    : path.resolve(WEB_DIR, "e2e", ".tmp", "ui-audit", "before");
const TMP_DIR = path.resolve(WEB_DIR, "e2e", ".tmp", "ui-audit");

const VIEWPORTS = [
  { name: "1440x900", width: 1440, height: 900 },
  { name: "1024x768", width: 1024, height: 768 },
  { name: "390x844", width: 390, height: 844 },
];

const PAGES = [
  { name: "recommendation", path: "/" },
  { name: "release", path: "/release" },
  { name: "reliability", path: "/reliability" },
  { name: "leaderboard", path: "/leaderboard" },
  { name: "tradeoffs", path: "/tradeoffs", chart: true },
  { name: "tradeoffs-table", path: "/tradeoffs?view=table" },
  { name: "effects", path: "/effects" },
  { name: "effects-table", path: "/effects?view=table" },
  { name: "search-log", path: "/search-log" },
  { name: "config-detail", path: "/config/{id}" },
  { name: "what-if", path: "/what-if" },
  { name: "what-if-rerank", path: "/what-if", rerank: true },
  { name: "not-found", path: "/nope", notFound: true },
];

const entries = [];
let serverCount = 0;

function fixture(name) {
  return path.resolve(FIXTURES, name);
}

function getFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, "127.0.0.1", () => {
      const { port } = srv.address();
      srv.close((err) => (err ? reject(err) : resolve(port)));
    });
    srv.on("error", reject);
  });
}

async function startServer(resultsPath, port) {
  const chosen = port ?? (await getFreePort());
  const child = spawn(
    PYTHON,
    ["-c", "from fault_matrix.cli import app; app()", "serve", resultsPath,
      "--no-browser", "--port", String(chosen)],
    { cwd: REPO, env: { ...process.env, PYTHONPATH: path.resolve(REPO, "src") },
      stdio: ["ignore", "pipe", "pipe"] }
  );
  serverCount += 1;
  let stderr = "";
  child.stderr.on("data", (c) => (stderr += c.toString()));
  const url = await new Promise((resolve, reject) => {
    const rl = readline.createInterface({ input: child.stdout });
    const timer = setTimeout(() => reject(new Error(`no URL line after 60 s\n${stderr}`)), 60_000);
    rl.on("line", (line) => {
      if (line.trim().startsWith("http://127.0.0.1:") && line.includes("?token=")) {
        clearTimeout(timer);
        resolve(line.trim());
      }
    });
    child.on("exit", (code) => {
      if (code !== null && code !== 0) {
        clearTimeout(timer);
        reject(new Error(`server exited ${code}\n${stderr}`));
      }
    });
  });
  return { url, port: chosen, origin: `http://127.0.0.1:${chosen}`, child };
}

function stopServer(server) {
  if (!server) return;
  try {
    execSync(`taskkill /pid ${server.child.pid} /T /F`, { stdio: "ignore" });
  } catch {
    try { server.child.kill(); } catch { /* already gone */ }
  }
}

async function waitPortFree(port) {
  for (let i = 0; i < 60; i += 1) {
    const free = await new Promise((resolve) => {
      const srv = net.createServer();
      srv.once("error", () => resolve(false));
      srv.listen(port, "127.0.0.1", () => srv.close(() => resolve(true)));
    });
    if (free) return;
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`port ${port} did not become free`);
}

const shotDir = (viewport, theme) => path.resolve(OUT_DIR, viewport, theme);

async function shot(page, viewport, theme, name, desc, fixtureName) {
  const dir = shotDir(viewport, theme);
  fs.mkdirSync(dir, { recursive: true });
  const file = path.join(dir, `${name}.png`);
  await page.screenshot({ path: file, fullPage: true });
  entries.push({
    file: path.relative(OUT_DIR, file).replace(/\\/g, "/"),
    desc,
    viewport,
    theme,
    fixture: fixtureName,
  });
  console.log(`${viewport} ${theme}  ${name}`);
}

async function openContext(browser, server, viewport, theme) {
  const vp = VIEWPORTS.find((v) => v.name === viewport) ?? VIEWPORTS[0];
  const context = await browser.newContext({
    viewport: { width: vp.width, height: vp.height },
    colorScheme: theme,
  });
  const page = await context.newPage();
  await page.goto(server.url); // sets the fm_session cookie, redirects to "/"
  await page.waitForSelector("[data-ready]", { state: "attached", timeout: 60_000 });
  return { context, page };
}

async function gotoReady(page, origin, target, { chart = false, notFound = false } = {}) {
  await page.goto(`${origin}${target}`);
  if (notFound) {
    await page.locator("h1", { hasText: "Not found" }).first().waitFor({ state: "attached", timeout: 30_000 });
    return;
  }
  await page.waitForSelector("[data-ready]", { state: "attached", timeout: 60_000 });
  if (chart) {
    await page.waitForSelector('[role="img"] canvas', { state: "attached" });
    await page.waitForTimeout(1200); // chart animation
  }
}

async function recommendedId(page, origin) {
  const results = await (await page.request.get(`${origin}/api/results`)).json();
  return (
    results?.recommendation?.config_id ||
    results?.incumbent?.config_id ||
    results?.leaderboard?.items?.[0]?.config_id ||
    null
  );
}

async function capturePages(browser, server) {
  const probe = await browser.newContext();
  const probePage = await probe.newPage();
  await probePage.goto(server.url);
  const configId = await recommendedId(probePage, server.origin);
  await probe.close();
  if (!configId) throw new Error("no recommended or incumbent configuration id");

  for (const viewport of VIEWPORTS) {
    for (const theme of ["light", "dark"]) {
      const { context, page } = await openContext(browser, server, viewport.name, theme);
      for (const view of PAGES) {
        const target = view.path.replace("{id}", encodeURIComponent(configId));
        if (view.rerank) {
          await gotoReady(page, server.origin, target);
          await page.getByRole("button", { name: "Re-rank", exact: true }).click();
          await page.getByRole("heading", { name: "New top stack" }).waitFor({ timeout: 60_000 });
          await page.waitForTimeout(300);
          await shot(page, viewport.name, theme, view.name,
            "What-if after pressing Re-rank: new top stack, rank changes and must statuses",
            "toy");
          continue;
        }
        await gotoReady(page, server.origin, target, view);
        await shot(
          page, viewport.name, theme, view.name,
          view.notFound
            ? "Unknown route: the Not found page"
            : view.name === "config-detail"
              ? `Configuration detail for the recommended configuration ${configId}`
              : `${view.name.replace("-table", " (table view)")} on the toy results`,
          "toy"
        );
      }
      await context.close();
    }
  }
}

async function captureToyStates(browser, server) {
  const { context, page } = await openContext(browser, server, "1440x900", "dark");

  // Columns menu open
  await gotoReady(page, server.origin, "/leaderboard");
  await page.getByRole("button", { name: "Columns. Toggle column visibility" }).click();
  await page.getByRole("menu").waitFor({ timeout: 10_000 });
  await shot(page, "1440x900", "dark", "state-columns-menu",
    "Leaderboard with the Columns dropdown menu open", "toy");
  await page.keyboard.press("Escape");

  // Chart tooltip
  for (const [name, target, desc] of [
    ["state-tooltip-tradeoffs", "/tradeoffs", "Trade-offs scatter with a chart tooltip open"],
  ]) {
    await gotoReady(page, server.origin, target, { chart: true });
    const shown = await page.evaluate(() => {
      const el = document.querySelector('[role="img"]');
      const chart = el && el.__fmChart;
      if (!chart) return false;
      const seriesIndex = chart
        .getOption()
        .series.findIndex((series) => series.id === "recommended");
      chart.dispatchAction({
        type: "showTip",
        seriesIndex: seriesIndex >= 0 ? seriesIndex : 0,
        dataIndex: 0,
      });
      return true;
    });
    await page.waitForTimeout(500);
    await shot(page, "1440x900", "dark", name, `${desc} (${shown ? "showTip" : "NOT SHOWN"})`, "toy");
  }

  // Keyboard focus: nav link and a leaderboard row
  await gotoReady(page, server.origin, "/");
  await page.keyboard.press("Tab"); // skip link
  await page.keyboard.press("Tab"); // first nav link
  const navFocus = await page.evaluate(() => document.activeElement?.textContent ?? null);
  await shot(page, "1440x900", "dark", "state-focus-nav",
    `Keyboard focus on the nav link "${navFocus}" (focus ring)`, "toy");

  await gotoReady(page, server.origin, "/leaderboard");
  let rowFocused = false;
  for (let i = 0; i < 40 && !rowFocused; i += 1) {
    await page.keyboard.press("Tab");
    rowFocused = await page.evaluate(
      () => document.activeElement?.getAttribute("role") === "row"
    );
  }
  await shot(page, "1440x900", "dark", "state-focus-row",
    `Keyboard-focused leaderboard row (focus ring; found=${rowFocused})`, "toy");

  // Loading states: hold the API for 1.5 s and capture during the hold
  for (const [name, target, pattern, desc] of [
    ["state-loading-recommendation", "/", "**/api/results", "Loading state of the Recommendation view (API held 1.5 s)"],
    ["state-loading-leaderboard", "/leaderboard", "**/api/leaderboard*", "Loading state of the Leaderboard view (API held 1.5 s)"],
  ]) {
    const held = await page.route(pattern, async (route) => {
      await new Promise((r) => setTimeout(r, 1500));
      await route.continue().catch(() => {});
    });
    await page.goto(`${server.origin}${target}`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(600);
    await shot(page, "1440x900", "dark", name, desc, "toy");
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }

  // API 500 on /api/results and on /api/leaderboard
  for (const [name, target, pattern, desc] of [
    ["state-api-error-results", "/", "**/api/results", "API error state: /api/results answers 500"],
    ["state-api-error-leaderboard", "/leaderboard", "**/api/leaderboard*", "API error state: /api/leaderboard answers 500"],
  ]) {
    await page.route(pattern, (route) =>
      route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ error: { code: "internal", message: "boom" } }),
      })
    );
    await page.goto(`${server.origin}${target}`, { waitUntil: "domcontentloaded" });
    // The app retries a 500 three times with backoff: wait for the settled error,
    // not for the "Loading" screen that is shown during the retries.
    await page.waitForFunction(() => /boom/.test(document.body.innerText), null, { timeout: 30_000 }).catch(() => {});
    await page.waitForTimeout(500);
    await shot(page, "1440x900", "dark", name, `${desc} (settled error, after the retries)`, "toy");
    await page.unrouteAll({ behavior: "ignoreErrors" });
    await page.reload({ waitUntil: "domcontentloaded" });
  }

  // What-if 422 field error: volume 0
  await gotoReady(page, server.origin, "/what-if");
  await page.getByLabel("Volume per month").fill("0");
  await page.getByRole("button", { name: "Re-rank", exact: true }).click();
  await page.getByRole("alert").first().waitFor({ timeout: 30_000 });
  await page.waitForTimeout(300);
  await shot(page, "1440x900", "dark", "state-what-if-422",
    "What-if 422 field error after submitting volume 0", "toy");

  await context.close();

  // Session ended: kill the server, restart on the same port (new token), reload.
  const { context: sessionContext, page: sessionPage } = await openContext(
    browser, server, "1440x900", "dark"
  );
  const port = server.port;
  stopServer(server);
  await waitPortFree(port);
  const restarted = await startServer(server.resultsPath, port);
  try {
    // The SPA stays in the tab; a client-side navigation then gets 401 from the
    // restarted server, which is what a user with an open tab really sees.
    await sessionPage
      .getByRole("navigation", { name: "Views" })
      .getByRole("link", { name: "Leaderboard" })
      .first()
      .click();
    await sessionPage.getByRole("heading", { name: "Session ended" }).waitFor({ timeout: 30_000 });
    await shot(sessionPage, "1440x900", "dark", "state-session-ended",
      "Session ended page: open tab navigates after the server restarted with a new token", "toy");
    // A hard reload at that point never reaches the SPA: the server answers 401 itself.
    await sessionPage.goto(`${restarted.origin}/`, { waitUntil: "domcontentloaded" });
    await sessionPage.waitForTimeout(800);
    await shot(sessionPage, "1440x900", "dark", "state-session-ended-refresh",
      "Hard reload of the old URL after the restart: the server answers 401 instead of the SPA", "toy");
  } finally {
    await sessionContext.close();
    stopServer(restarted);
    await waitPortFree(port);
  }
}

async function withServer(resultsPath, fixtureName, fn) {
  const server = await startServer(resultsPath);
  server.resultsPath = resultsPath;
  try {
    await fn(server, fixtureName);
  } finally {
    stopServer(server);
    await waitPortFree(server.port);
  }
}

async function captureFixtureStates(browser) {
  // Provisional banner on the toy-provisional fixture
  await withServer(fixture("toy-provisional.json"), "toy-provisional", async (server) => {
    const { context, page } = await openContext(browser, server, "1440x900", "dark");
    await gotoReady(page, server.origin, "/");
    await shot(page, "1440x900", "dark", "state-provisional-banner",
      "Provisional-results banner above the Recommendation view", "toy-provisional");
    await context.close();
  });

  // Null cost on the g16-null-cost fixture
  await withServer(fixture("g16-null-cost.json"), "g16-null-cost", async (server) => {
    const { context, page } = await openContext(browser, server, "1440x900", "dark");
    await gotoReady(page, server.origin, "/leaderboard");
    await shot(page, "1440x900", "dark", "state-null-cost-leaderboard",
      "Leaderboard where some monetary values are null", "g16-null-cost");
    // This fixture's null costs belong to a non-recommended configuration: 17 of
    // its metrics are null (records of fd2c187e806078d5 have cost_usd null).
    const nullCostId = "fd2c187e806078d5";
    await gotoReady(page, server.origin, `/config/${nullCostId}`);
    await shot(page, "1440x900", "dark", "state-null-cost-config",
      `Configuration detail where monetary values are null (${nullCostId})`, "g16-null-cost");
    await context.close();
  });

  // Holdout-failed warning banner on the g16-holdout-failed fixture
  await withServer(fixture("g16-holdout-failed.json"), "g16-holdout-failed", async (server) => {
    const { context, page } = await openContext(browser, server, "1440x900", "dark");
    await gotoReady(page, server.origin, "/");
    await shot(page, "1440x900", "dark", "state-holdout-failed-banner",
      "Holdout-failed warning banner above the Recommendation view", "g16-holdout-failed");
    await context.close();
  });

  // UNDECIDED outcome on the g16-plain fixture
  await withServer(fixture("g16-plain.json"), "g16-plain", async (server) => {
    const { context, page } = await openContext(browser, server, "1440x900", "dark");
    await gotoReady(page, server.origin, "/");
    const sentence = await page.locator("section[data-ready] p").first().innerText().catch(() => "");
    await shot(page, "1440x900", "dark", "state-undecided-recommendation",
      `UNDECIDED outcome on the Recommendation view (sentence: ${JSON.stringify(sentence.slice(0, 160))})`,
      "g16-plain");
    await gotoReady(page, server.origin, "/what-if");
    await shot(page, "1440x900", "dark", "state-undecided-what-if",
      "What-if view on the UNDECIDED fixture", "g16-plain");
    await context.close();
  });

  // The 3,000-row leaderboard fixture (task 43 performance target view).
  await withServer(fixture("g3000-plain.json"), "g3000-plain", async (server) => {
    for (const theme of ["light", "dark"]) {
      const { context, page } = await openContext(browser, server, "1440x900", theme);
      await gotoReady(page, server.origin, "/leaderboard");
      await shot(page, "1440x900", theme, "leaderboard-3000",
        "Leaderboard on the 3,000-row fixture: toolbar, forest plot, parallel profiles and the virtualized table",
        "g3000-plain");
      await context.close();
    }
  });
}

function writeIndex() {
  const lines = [
    "# UI audit screenshots",
    "",
    "All PNGs are full-page captures of the real server (toy results unless the fixture column says otherwise).",
    "Generated by `web/scripts/ui-audit.mjs <out-folder>`.",
    "",
    "| file | what it shows | viewport | theme | fixture |",
    "| --- | --- | --- | --- | --- |",
  ];
  for (const e of entries) {
    lines.push(`| ${e.file} | ${e.desc.replace(/\|/g, "\\|")} | ${e.viewport} | ${e.theme} | ${e.fixture} |`);
  }
  lines.push("", `${entries.length} screenshots.`, "");
  fs.writeFileSync(path.resolve(OUT_DIR, "INDEX.md"), lines.join("\n"), "utf-8");
}

if (!fs.existsSync(fixture("toy.json"))) {
  console.error("web/e2e/.fixtures/toy.json is missing: run npx playwright test e2e/session.spec.ts --project=chromium once");
  process.exit(1);
}

fs.mkdirSync(OUT_DIR, { recursive: true });
fs.mkdirSync(TMP_DIR, { recursive: true });
const served = path.resolve(TMP_DIR, `ui-audit-toy-${process.pid}.json`);
fs.copyFileSync(fixture("toy.json"), served);

const browser = await chromium.launch();
try {
  await withServer(served, "toy", async (server) => {
    await capturePages(browser, server);
    await captureToyStates(browser, server);
  });
  await captureFixtureStates(browser);
  writeIndex();
} finally {
  await browser.close();
  fs.rmSync(served, { force: true });
}
console.log(`${entries.length} screenshots in ${OUT_DIR}`);
