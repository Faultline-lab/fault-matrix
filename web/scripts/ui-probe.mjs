// Measurement + interaction probe for the dashboard UI audit (task 31).
// Not part of the test suite. Run from web/ after `npm run build && npm run licences`:
//   node scripts/ui-probe.mjs
// Writes e2e/.tmp/ui-audit/probe.json, extra PNGs under .../before/probes/,
// or the folder in $FM_AUDIT_OUT, and leaves no server running.
import fs from "node:fs";
import net from "node:net";
import path from "node:path";
import readline from "node:readline";
import { spawn, execSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";
import { AxeBuilder } from "@axe-core/playwright";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const WEB_DIR = path.resolve(__dirname, "..");
const REPO = process.env.FM_REPO ? path.resolve(process.env.FM_REPO) : path.resolve(WEB_DIR, "..");
const PYTHON = process.env.FM_PYTHON || "python";
const FIXTURES = path.resolve(WEB_DIR, "e2e", ".fixtures");
const OUT = process.env.FM_AUDIT_OUT
  ? path.resolve(process.env.FM_AUDIT_OUT)
  : path.resolve(WEB_DIR, "e2e", ".tmp", "ui-audit");
const PROBE_PNG = path.resolve(OUT, "before", "probes");

const themes = ["light", "dark"];
const views = [
  { name: "recommendation", path: "/" },
  { name: "leaderboard", path: "/leaderboard" },
  { name: "tradeoffs", path: "/tradeoffs" },
  { name: "tradeoffs-table", path: "/tradeoffs?view=table" },
  { name: "effects", path: "/effects" },
  { name: "effects-table", path: "/effects?view=table" },
  { name: "search-log", path: "/search-log" },
  { name: "config-detail", path: "/config/{id}" },
  { name: "what-if", path: "/what-if" },
];

const out = { generatedAt: new Date().toISOString(), layout: {}, typography: {}, colours: {}, axe: {}, cls: {}, titles: {}, interactions: {}, api: {} };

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

async function startServer(resultsPath) {
  const port = await getFreePort();
  const child = spawn(
    PYTHON,
    ["-c", "from fault_matrix.cli import app; app()", "serve", resultsPath,
      "--no-browser", "--port", String(port)],
    { cwd: REPO, env: { ...process.env, PYTHONPATH: path.resolve(REPO, "src") },
      stdio: ["ignore", "pipe", "pipe"] }
  );
  let stderr = "";
  child.stderr.on("data", (c) => (stderr += c.toString()));
  const url = await new Promise((resolve, reject) => {
    const rl = readline.createInterface({ input: child.stdout });
    const timer = setTimeout(() => reject(new Error(`no URL after 60 s\n${stderr}`)), 60_000);
    rl.on("line", (line) => {
      if (line.trim().startsWith("http://127.0.0.1:") && line.includes("?token=")) {
        clearTimeout(timer);
        resolve(line.trim());
      }
    });
  });
  return { url, origin: `http://127.0.0.1:${port}`, port, child, resultsPath };
}

function stopServer(server) {
  if (!server) return;
  try { execSync(`taskkill /pid ${server.child.pid} /T /F`, { stdio: "ignore" }); }
  catch { try { server.child.kill(); } catch { /* gone */ } }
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
}

async function newPage(browser, server, width = 1440, height = 900, theme = "light") {
  const context = await browser.newContext({ viewport: { width, height }, colorScheme: theme });
  const page = await context.newPage();
  const consoleErrors = [];
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text()); });
  page.on("pageerror", (e) => consoleErrors.push(`pageerror: ${e.message}`));
  await page.addInitScript(() => {
    window.__cls = 0;
    try {
      new PerformanceObserver((list) => {
        for (const e of list.getEntries()) if (!e.hadRecentInput) window.__cls += e.value;
      }).observe({ type: "layout-shift", buffered: true });
    } catch { /* unsupported */ }
  });
  await page.goto(server.url);
  await page.waitForSelector("[data-ready]", { state: "attached", timeout: 60_000 });
  return { context, page, consoleErrors };
}

async function gotoReady(page, origin, target, { chart = false, timeout = 60_000 } = {}) {
  await page.goto(`${origin}${target}`);
  await page.waitForSelector("[data-ready]", { state: "attached", timeout });
  if (chart) {
    await page.waitForSelector('[role="img"] canvas', { state: "attached" });
    await page.waitForTimeout(1200);
  }
}

const MEASURE = () => {
  const vis = (el) => {
    const s = getComputedStyle(el);
    return s.display !== "none" && s.visibility !== "hidden";
  };
  const textOf = (el) => (el.textContent || "").replace(/\s+/g, " ").trim();
  const main = document.querySelector("main#content");
  const section = main?.querySelector(":scope > section, :scope > div");
  const h1 = section?.querySelector("h1, h2") ?? document.querySelector("h1");
  const rect = (el) => {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
  };
  const card = section
    ? [...section.querySelectorAll("div")].find((el) => {
        const c = typeof el.className === "string" ? el.className : "";
        return /rounded-(lg|md)/.test(c) && /border/.test(c) && el.getBoundingClientRect().height > 60;
      })
    : null;
  const cardPad = card ? getComputedStyle(card).padding : null;
  const mainPad = main ? getComputedStyle(main).padding : null;
  const scrollers = [...document.querySelectorAll("*")]
    .filter((el) => {
      const s = getComputedStyle(el);
      return /(auto|scroll)/.test(s.overflowX + s.overflowY) && el.scrollWidth > el.clientWidth + 1;
    })
    .slice(0, 5)
    .map((el) => ({ tag: el.tagName, cls: String(el.className).slice(0, 80), scrollWidth: el.scrollWidth, clientWidth: el.clientWidth }));
  const table = document.querySelector("table");
  let tableCols = null;
  if (table) {
    const ths = [...table.querySelectorAll("thead th")].map((th) => ({ text: textOf(th), x: Math.round(th.getBoundingClientRect().x) }));
    const tds = [...(table.querySelector("tbody tr")?.querySelectorAll("td") ?? [])].map((td) => Math.round(td.getBoundingClientRect().x));
    tableCols = { headers: ths, firstRowX: tds, mismatched: ths.length === tds.length && ths.some((h, i) => Math.abs(h.x - tds[i]) > 1) };
  }
  const gridHeader = document.querySelector('[role="columnheader"]');
  const gridRow = document.querySelector('[role="row"] [role="cell"]');
  const grid = gridHeader && gridRow
    ? { headerX: Math.round(gridHeader.getBoundingClientRect().x), rowX: Math.round(gridRow.getBoundingClientRect().x) }
    : null;
  return {
    docTitle: document.title,
    viewport: { w: innerWidth, h: innerHeight },
    documentScroll: { scrollWidth: document.documentElement.scrollWidth, scrollHeight: document.documentElement.scrollHeight, innerWidth, innerHeight },
    main: rect(main), mainPadding: mainPad, section: rect(section), sectionMaxWidth: section ? getComputedStyle(section).maxWidth : null,
    h1: { rect: rect(h1), text: textOf(h1).slice(0, 120), fontSize: h1 ? getComputedStyle(h1).fontSize : null, fontWeight: h1 ? getComputedStyle(h1).fontWeight : null, fontFamily: h1 ? getComputedStyle(h1).fontFamily : null },
    titleTop: h1 ? Math.round(h1.getBoundingClientRect().top) : null,
    titleLeft: h1 ? Math.round(h1.getBoundingClientRect().x) : null,
    firstCardPadding: cardPad, firstCardRect: rect(card),
    overflowingScrollers: scrollers,
    tableCols, grid,
  };
};

const TYPO = () => {
  const textEls = [...document.querySelectorAll("body *")].filter((el) => {
    const s = getComputedStyle(el);
    if (s.display === "none" || s.visibility === "hidden") return false;
    return [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim().length > 0);
  });
  const sizes = {};
  const weights = {};
  const families = {};
  const bump = (obj, k) => { obj[k] = (obj[k] || 0) + 1; };
  for (const el of textEls) {
    const s = getComputedStyle(el);
    bump(sizes, s.fontSize);
    bump(weights, s.fontWeight);
    const fam = s.fontFamily.includes("mono") || s.fontFamily.includes("Menlo") || s.fontFamily.includes("Consolas") ? "monospace" : "system-ui";
    bump(families, fam);
  }
  const bodyText = document.body.innerText;
  const raw = {
    snake_case: [...new Set(bodyText.match(/\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b/g) || [])],
    stack_values: [...new Set(bodyText.match(/\bm-[a-z]+\b|\b[pv]\d+\b/g) || [])],
    config_ids: [...new Set(bodyText.match(/\b[0-9a-f]{10,}\b/g) || [])].slice(0, 10),
    unknown: (bodyText.match(/\bunknown\b/gi) || []).length,
  };
  return { sizes, weights, families, textElements: textEls.length, raw };
};

const COLOURS = () => {
  const text = {};
  const bg = {};
  const border = {};
  const bump = (obj, k) => { if (!k || k === "rgba(0, 0, 0, 0)") return; obj[k] = (obj[k] || 0) + 1; };
  for (const el of document.querySelectorAll("body *")) {
    const s = getComputedStyle(el);
    if (s.display === "none" || s.visibility === "hidden") continue;
    const hasText = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
    if (hasText) bump(text, s.color);
    bump(bg, s.backgroundColor);
    if (s.borderTopWidth !== "0px") bump(border, s.borderTopColor);
    if (s.borderBottomWidth !== "0px") bump(border, s.borderBottomColor);
  }
  return { text, bg, border };
};

async function measureAll(browser, server) {
  const idProbe = await browser.newContext();
  const idPage = await idProbe.newPage();
  await idPage.goto(server.url);
  const results = await (await idPage.request.get(`${server.origin}/api/results`)).json();
  const configId = results?.recommendation?.config_id || results?.incumbent?.config_id;
  await idProbe.close();
  out.configId = configId;

  for (const theme of themes) {
    for (const view of views) {
      const key = `${view.name}@1440/${theme}`;
      const { context, page, consoleErrors } = await newPage(browser, server, 1440, 900, theme);
      await gotoReady(page, server.origin, view.path.replace("{id}", configId), { chart: (view.name === "tradeoffs" || view.name === "effects") });
      await page.waitForTimeout(800);
      out.layout[key] = await page.evaluate(MEASURE);
      out.typography[key] = await page.evaluate(TYPO);
      out.colours[key] = await page.evaluate(COLOURS);
      out.cls[key] = await page.evaluate(() => window.__cls ?? null);
      out.titles[view.path] = await page.title();
      try {
        const axe = await new AxeBuilder({ page }).analyze();
        out.axe[key] = axe.violations.map((v) => ({
          id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.map((n) => ({ target: n.target, summary: n.failureSummary?.split("\n").slice(0, 3).join(" | ") })),
        }));
      } catch (e) {
        out.axe[key] = { error: String(e) };
      }
      out.layout[key].consoleErrors = consoleErrors;
      await context.close();
    }
  }
}

async function axeStates(browser, server) {
  const states = [
    { name: "loading", path: "/", hold: true },
    { name: "api-error", path: "/", fail: true, wait: 12000 },
    { name: "session-ended", path: null },
  ];
  for (const theme of themes) {
    for (const st of states) {
      if (st.path === null) continue; // session-ended covered by screenshot; axe would need another restart
      const { context, page } = await newPage(browser, server, 1440, 900, theme);
      if (st.hold) await page.route("**/api/results", async (r) => { await new Promise((x) => setTimeout(x, 4000)); await r.continue().catch(() => {}); });
      if (st.fail) await page.route("**/api/results", (r) => r.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ error: { code: "internal", message: "boom" } }) }));
      await page.goto(`${server.origin}${st.path}`, { waitUntil: "domcontentloaded" });
      await page.waitForTimeout(st.hold ? 800 : st.wait ?? 2000);
      out.axe[`state:${st.name}@1440/${theme}`] = (await new AxeBuilder({ page }).analyze()).violations.map((v) => ({
        id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.map((n) => ({ target: n.target, summary: n.failureSummary?.split("\n").slice(0, 2).join(" | ") })),
      }));
      await context.close();
    }
  }
  // vague results for the error state: what does the page show at 2 s vs 12 s?
  const { context, page } = await newPage(browser, server, 1440, 900, "dark");
  await page.route("**/api/results", (r) => r.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ error: { code: "internal", message: "boom" } }) }));
  const t0 = Date.now();
  await page.goto(`${server.origin}/`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(2000);
  const at2s = (await page.locator("main").innerText()).slice(0, 200);
  let errorAt = null;
  for (let i = 0; i < 30; i += 1) {
    const txt = await page.locator("main").innerText();
    if (/boom|error|failed|could not/i.test(txt) && !/^Recommendation\s+Loading/.test(txt)) { errorAt = Date.now() - t0; break; }
    await page.waitForTimeout(500);
  }
  out.interactions.errorStateDelay = { at2s, errorAtMs: errorAt };
  await page.screenshot({ path: path.join(PROBE_PNG, "state-api-error-settled.png"), fullPage: true });
  await context.close();
}

function fmtRate(x) {
  if (x === null || x === undefined) return "unknown";
  if (x === 0) return "0.0%";
  const f = Math.abs(x) >= 0.001
    ? new Intl.NumberFormat("en-US", { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 })
    : new Intl.NumberFormat("en-US", { style: "percent", maximumSignificantDigits: 3 });
  return f.format(x);
}
function fmtMoney(x) {
  if (x === null || x === undefined) return "unknown";
  if (x === 0) return "$0.00";
  return Math.abs(x) >= 1
    ? new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(x)
    : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", minimumSignificantDigits: 3, maximumSignificantDigits: 3 }).format(x);
}
function fmtMetric(x, info) {
  if (x === null || x === undefined) return "unknown";
  if (!info) return new Intl.NumberFormat("en-US", { maximumSignificantDigits: 4 }).format(x);
  if (info.kind === "rate") return fmtRate(x);
  if (info.kind === "money") return info.unit === "USD/month" ? `${fmtMoney(x)}/month` : fmtMoney(x);
  if (info.unit === "s") return `${new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(x)} s`;
  if (info.kind === "count") return new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(x);
  return new Intl.NumberFormat("en-US", { maximumSignificantDigits: 4 }).format(x);
}

async function apiVsUi(browser, server) {
  const { context, page } = await newPage(browser, server, 1440, 900, "dark");
  const results = await (await page.request.get(`${server.origin}/api/results`)).json();
  await gotoReady(page, server.origin, "/");
  const body = await page.locator("main").innerText();
  const safety = results.safety || {};
  out.api.safety = {
    api: { violations: safety.violations, runs: safety.runs, scenarios: safety.scenarios },
    uiHas: {
      violations: body.includes(`${new Intl.NumberFormat("en-US").format(safety.violations)} violations`),
      runs: body.includes(`${new Intl.NumberFormat("en-US").format(safety.runs)} runs`),
      scenarios: body.includes(`${new Intl.NumberFormat("en-US").format(safety.scenarios)} scenarios`),
    },
  };

  const lb = await (await page.request.get(`${server.origin}/api/leaderboard?limit=10`)).json();
  await gotoReady(page, server.origin, "/leaderboard");
  const firstMetric = Object.keys(lb.items?.[0]?.metrics || {})[0];
  const info = (results.metrics || []).find((m) => m.name === firstMetric);
  const cells = await page.locator('[role="row"] [role="cell"]').allInnerTexts();
  const rows = [];
  for (let i = 0; i < Math.min(lb.items.length, 9); i += 1) {
    const item = lb.items[i];
    const mv = item.metrics?.[firstMetric];
    const point = typeof mv === "number" ? mv : mv?.value ?? mv?.point ?? null;
    rows.push({ apiConfig: item.config_id, apiPoint: point, expected: fmtMetric(point, info), renderedRowText: (cells[i * 7] ?? "").slice(0, 120) });
  }
  const rowIds = await page.locator('[role="row"][aria-rowindex]').evaluateAll((els) => els.map((e) => e.getAttribute("aria-label")));
  out.api.leaderboard = { firstMetric, rows, rowAriaLabels: rowIds.slice(0, 4) };

  const cfg = await (await page.request.get(`${server.origin}/api/config/${out.configId}`)).json();
  await gotoReady(page, server.origin, `/config/${out.configId}`);
  const cfgText = await page.locator("main").innerText();
  const metricChecks = (results.metrics || []).map((m) => {
    const mv = cfg.leaderboard?.metrics?.[m.name];
    const point = typeof mv === "number" ? mv : mv?.value ?? mv?.point ?? null;
    return { metric: m.name, api: point, expected: fmtMetric(point, m), shown: cfgText.includes(fmtMetric(point, m)) };
  });
  out.api.config = { id: out.configId, rank: cfg.leaderboard?.rank, runsNeeded: cfg.leaderboard?.musts?.map((m) => ({ must: m.must, status: m.status, runs_needed: m.runs_needed })), metricChecks };

  const favicon = await page.request.get(`${server.origin}/favicon.ico`);
  const indexHtml = await (await page.request.get(server.url)).text();
  out.api.favicon = { status: favicon.status(), linkTag: /rel="icon"/i.test(indexHtml) };
  await context.close();
}

async function interactions(browser, server) {
  const { context, page, consoleErrors } = await newPage(browser, server, 1440, 900, "dark");
  const R = {};

  // 1. Leaderboard sort: click, click, click, Back, Forward
  await gotoReady(page, server.origin, "/leaderboard");
  const sortBtn = page.locator('[role="columnheader"] button', { hasText: "monthly_cost_usd" }).first();
  await sortBtn.click();
  await page.waitForTimeout(400);
  const u1 = page.url();
  await sortBtn.click();
  await page.waitForTimeout(400);
  const u2 = page.url();
  await sortBtn.click();
  await page.waitForTimeout(400);
  const u3 = page.url();
  await page.goBack();
  await page.waitForTimeout(800);
  const back = { url: page.url(), sort: await page.locator('[role="columnheader"][aria-sort]:not([aria-sort="none"])').first().getAttribute("aria-sort").catch(() => null) };
  await page.goForward();
  await page.waitForTimeout(800);
  const fwd = { url: page.url(), sort: await page.locator('[role="columnheader"][aria-sort]:not([aria-sort="none"])').first().getAttribute("aria-sort").catch(() => null) };
  R.leaderboardSort = { u1, u2, u3, back, fwd };
  await page.screenshot({ path: path.join(PROBE_PNG, "interaction-leaderboard-sort-back.png"), fullPage: true });

  // 2. Columns menu: uncheck model, reload, Escape
  await gotoReady(page, server.origin, "/leaderboard");
  await page.getByRole("button", { name: "Columns. Toggle column visibility" }).click();
  await page.getByRole("menu").waitFor();
  const menu = page.getByRole("menu");
  R.columnsMenu = { columns: await menu.getByRole("menuitemcheckbox").allInnerTexts() };
  await menu.getByRole("menuitemcheckbox", { name: "model" }).click();
  await page.waitForTimeout(300);
  R.columnsMenu.urlAfterUncheck = page.url();
  R.columnsMenu.modelHeaderAfterUncheck = await page.locator('[role="columnheader"]', { hasText: /^model$/ }).count();
  await page.reload();
  await page.waitForSelector("[data-ready]", { state: "attached" });
  R.columnsMenu.modelHeaderAfterReload = await page.locator('[role="columnheader"]', { hasText: /^model$/ }).count();
  await page.getByRole("button", { name: "Columns. Toggle column visibility" }).click();
  await page.getByRole("menu").waitFor();
  await page.keyboard.press("Escape");
  await page.waitForTimeout(300);
  R.columnsMenu.menuAfterEscape = await page.getByRole("menu").count();

  // 3. Trade-offs axis change, reload, Back
  await gotoReady(page, server.origin, "/tradeoffs");
  await page.selectOption("#x-axis-select", "latency_mean_s");
  await page.waitForTimeout(700);
  R.tradeoffs = { urlAfterAxis: page.url(), xAfterReload: null, backUrl: null };
  await page.reload();
  await page.waitForSelector("[data-ready]", { state: "attached" });
  await page.waitForTimeout(800);
  R.tradeoffs.xAfterReload = await page.locator("#x-axis-select").inputValue();
  await page.goBack();
  await page.waitForTimeout(800);
  R.tradeoffs.backUrl = page.url();
  await page.getByRole("button", { name: "Show as table" }).click();
  await page.waitForTimeout(500);
  R.tradeoffs.urlTable = page.url();
  await page.reload();
  await page.waitForSelector("[data-ready]", { state: "attached" });
  await page.waitForTimeout(500);
  R.tradeoffs.tableAfterReload = await page.getByRole("button", { name: "Show as chart" }).count();

  // 4. Effects table toggle reload
  await gotoReady(page, server.origin, "/effects");
  await page.getByRole("button", { name: "Show as table" }).click();
  await page.waitForTimeout(400);
  R.effects = { urlTable: page.url() };
  await page.reload();
  await page.waitForSelector("[data-ready]", { state: "attached" });
  R.effects.tableAfterReload = await page.getByRole("button", { name: "Show as chart" }).count();

  // 5. Grid keyboard: Tab to a row, ArrowDown, Enter
  await gotoReady(page, server.origin, "/leaderboard");
  let focusedRow = false;
  for (let i = 0; i < 40 && !focusedRow; i += 1) {
    await page.keyboard.press("Tab");
    focusedRow = await page.evaluate(() => document.activeElement?.getAttribute("role") === "row");
  }
  const before = await page.evaluate(() => document.activeElement?.getAttribute("aria-rowindex"));
  await page.keyboard.press("ArrowDown");
  await page.waitForTimeout(300);
  const after = await page.evaluate(() => document.activeElement?.getAttribute("aria-rowindex"));
  await page.keyboard.press("Enter");
  await page.waitForTimeout(800);
  R.grid = { focusedRow, rowBefore: before, rowAfterArrowDown: after, urlAfterEnter: page.url(), urlIsConfig: /\/config\//.test(page.url()) };

  // 6. Search log filter with zero results
  const statuses = ["survived", "stopped", "incompatible", "failed must", "lost to leader", "budget-cut", "not_run", "finalist", "fact must", "excluded", "proposed", "never proposed"];
  let zeroStatus = null;
  for (const st of statuses) {
    const r = await (await page.request.get(`${server.origin}/api/search-log?status=${encodeURIComponent(st)}&limit=1`)).json();
    if (r.total === 0) { zeroStatus = st; break; }
  }
  await gotoReady(page, server.origin, "/search-log");
  R.searchLog = { zeroStatus };
  if (zeroStatus) {
    await page.selectOption("#search-log-status", zeroStatus);
    await page.waitForTimeout(800);
    R.searchLog.url = page.url();
    R.searchLog.bodyText = (await page.locator("main").innerText()).slice(0, 400);
    await page.screenshot({ path: path.join(PROBE_PNG, "state-search-log-empty.png"), fullPage: true });
  }
  R.searchLog.statusOptionLabels = await page.locator("#search-log-status option").allInnerTexts();
  R.searchLog.pagerPrevDisabled = await page.getByRole("navigation", { name: "Search log pagination" }).getByRole("button", { name: "Previous" }).isDisabled();
  R.searchLog.pagerDisabledOpacity = await page.getByRole("navigation", { name: "Search log pagination" }).getByRole("button", { name: "Previous" }).evaluate((el) => getComputedStyle(el).opacity);

  // 7. Config detail: scenario filter empty + pager reload
  await gotoReady(page, server.origin, "/search-log"); // reset from the filtered route
  await gotoReady(page, server.origin, `/config/${out.configId}`);
  await page.getByLabel("Filter by scenario").fill("no-such-scenario");
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  await page.waitForTimeout(900);
  R.config = {
    urlAfterFilter: page.url(),
    emptyRunsText: (await page.locator("main").innerText()).match(/No runs recorded\./)?.[0] ?? null,
    runsNeededOnRecommendation: null,
  };
  await page.screenshot({ path: path.join(PROBE_PNG, "state-config-empty-runs.png"), fullPage: true });
  await page.getByRole("button", { name: "Clear" }).click();
  await page.waitForTimeout(600);
  await page.getByRole("navigation", { name: "Runs pagination" }).getByRole("button", { name: "Next" }).click();
  await page.waitForTimeout(800);
  R.config.urlAfterNext = page.url();
  await page.reload();
  await page.waitForSelector("[data-ready]", { state: "attached" });
  R.config.rowsAfterReload = (await page.locator("main").innerText()).match(/Rows \d+ to \d+ of \d+/)?.[0] ?? null;

  out.interactions = R;

  // 8. What-if: volume 0 focus, then double click Re-rank
  await gotoReady(page, server.origin, "/what-if");
  await page.getByLabel("Volume per month").fill("0");
  await page.getByRole("button", { name: "Re-rank", exact: true }).click();
  await page.getByRole("alert").first().waitFor({ timeout: 30_000 });
  await page.waitForTimeout(300);
  out.interactions.whatIf422 = {
    activeElement: await page.evaluate(() => {
      const a = document.activeElement;
      return { tag: a?.tagName, id: a?.id, text: (a?.textContent || "").slice(0, 60) };
    }),
    volumeBorderColor: await page.locator("#volume_per_month").evaluate((el) => getComputedStyle(el).borderTopColor),
    volumeAriaInvalid: await page.locator("#volume_per_month").getAttribute("aria-invalid"),
    errorText: (await page.locator("main").innerText()).slice(0, 200),
  };

  await page.getByLabel("Volume per month").fill("50000");
  let posts = 0;
  page.on("request", (r) => { if (r.method() === "POST" && r.url().includes("/api/rank")) posts += 1; });
  const btn = page.getByRole("button", { name: "Re-rank", exact: true });
  await btn.click();
  await btn.click({ force: true }).catch(() => {});
  await page.waitForTimeout(1500);
  out.interactions.doubleClickReRank = {
    posts,
    buttonDisabledDuringRun: await btn.isDisabled().catch(() => null),
    pendingMessage: (await page.locator("main").innerText()).match(/Re-ranking[^\n]*/)?.[0] ?? null,
  };
  // let it settle so no request is abandoned mid-flight
  await page.getByRole("heading", { name: "New top stack" }).waitFor({ timeout: 60_000 }).catch(() => {});

  // 9. Hover and disabled states
  await gotoReady(page, server.origin, "/leaderboard");
  const row = page.locator('[role="row"][aria-rowindex="3"]');
  const bgBefore = await row.evaluate((el) => getComputedStyle(el).backgroundColor);
  await row.hover();
  await page.waitForTimeout(200);
  const bgAfter = await row.evaluate((el) => getComputedStyle(el).backgroundColor);
  out.interactions.hoverRow = { bgBefore, bgAfter };

  await gotoReady(page, server.origin, "/", );
  const copyBtn = page.getByRole("button", { name: "Copy as text" });
  const copyBox = await copyBtn.boundingBox();
  await page.mouse.move(copyBox.x + 5, copyBox.y + 5);
  await page.waitForTimeout(200);
  out.interactions.hover = {
    copyBg: await copyBtn.evaluate((el) => getComputedStyle(el).backgroundColor),
    navBefore: null,
  };

  // 10. Document titles + deep links + reloads
  const deep = [
    "/leaderboard?sort=correctness&order=asc",
    "/leaderboard?sort=monthly_cost_usd&order=desc&hide=model,prompt",
    "/tradeoffs?x=latency_mean_s&y=correctness",
    "/tradeoffs?view=table&x=monthly_cost_usd&y=correctness",
    "/effects?view=table",
    "/search-log?status=survived&offset=100",
    `/config/${out.configId}?scenario=billing-01&runs_offset=50`,
    "/what-if",
    "/nope",
  ];
  out.interactions.deepLinks = [];
  for (const target of deep) {
    await page.goto(`${server.origin}${target}`);
    await page.waitForSelector("[data-ready], h1", { state: "attached", timeout: 30_000 });
    await page.waitForTimeout(600);
    out.interactions.deepLinks.push({
      target,
      finalUrl: page.url().replace(server.origin, ""),
      title: await page.title(),
      h1: await page.locator("h1").first().innerText().catch(() => null),
      ready: await page.locator("[data-ready]").count(),
      bodyStart: (await page.locator("main").innerText().catch(() => "")).slice(0, 120),
    });
  }

  // 11. Error state, 404 route and reload of every view
  out.interactions.reloads = [];
  for (const target of ["/", "/leaderboard", "/tradeoffs", "/effects", "/search-log", `/config/${out.configId}`, "/what-if", "/nope"]) {
    await page.goto(`${server.origin}${target}`);
    await page.waitForTimeout(1200);
    await page.reload();
    await page.waitForTimeout(1200);
    out.interactions.reloads.push({ target, title: await page.title(), ready: await page.locator("[data-ready]").count(), text: (await page.locator("main").innerText().catch(() => "")).slice(0, 80) });
  }

  out.interactions.consoleErrors = consoleErrors;
  await context.close();
}

async function xssProbe(browser) {
  const server = await startServer(path.resolve(FIXTURES, "g16-xss.json"));
  try {
    const probe = await browser.newContext();
    const probePage = await probe.newPage();
    await probePage.goto(server.url);
    const results = await (await probePage.request.get(`${server.origin}/api/results`)).json();
    const configId = results?.recommendation?.config_id || results?.incumbent?.config_id;
    await probe.close();
    for (const width of [1440, 1024]) {
      const { context, page } = await newPage(browser, server, width, 900, "light");
      for (const [name, target] of [["leaderboard", "/leaderboard"], ["effects", "/effects"], ["what-if", "/what-if"], ["search-log", "/search-log"], ["config", configId ? `/config/${configId}` : "/nope"]]) {
        console.log("xss", width, name, "start");
        await gotoReady(page, server.origin, target, { chart: target === "/effects" });
        await page.waitForTimeout(600);
        const overflow = await page.evaluate(() => ({
          docScrollWidth: document.documentElement.scrollWidth,
          innerWidth,
          widest: [...document.querySelectorAll("body *")]
            .filter((el) => el.scrollWidth > el.clientWidth + 2)
            .slice(0, 6)
            .map((el) => ({ tag: el.tagName, cls: String(el.className).slice(0, 70), scrollWidth: el.scrollWidth, clientWidth: el.clientWidth })),
          longOptionText: [...document.querySelectorAll("body *")]
            .filter((el) => [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.length > 180))
            .slice(0, 3)
            .map((el) => ({ tag: el.tagName, text: el.textContent.trim().slice(0, 120) + "…" })),
        }));
        out.interactions[`xss:${name}@${width}`] = overflow;
        await page.screenshot({ path: path.join(PROBE_PNG, `xss-${name}-${width}.png`), fullPage: true });
        console.log("xss", width, name, "done");
      }
      await context.close();
    }
    console.log("xss error timing start");
    // Error timing on this server: what shows at 2 s and when the error settles.
    const { context, page } = await newPage(browser, server, 1440, 900, "dark");
    await page.route("**/api/results", (r) => r.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ error: { code: "internal", message: "boom" } }) }));
    const t0 = Date.now();
    await page.goto(`${server.origin}/`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2000);
    const at2s = (await page.locator("main").innerText()).slice(0, 200);
    let errorAt = null;
    for (let i = 0; i < 40; i += 1) {
      const txt = await page.locator("main").innerText();
      if (/boom/.test(txt)) { errorAt = Date.now() - t0; break; }
      await page.waitForTimeout(250);
    }
    out.interactions.errorStateDelay = { at2s, errorAtMs: errorAt };
    await context.close();
  } finally {
    stopServer(server);
    await waitPortFree(server.port);
  }
}

fs.mkdirSync(PROBE_PNG, { recursive: true });
const browser = await chromium.launch();
const only = process.argv.find((a) => a.startsWith("--only="))?.split("=")[1] ?? null;
if (only !== "xss") {
const server = await startServer(path.resolve(FIXTURES, "toy.json"));
try {
  await measureAll(browser, server);
  await axeStates(browser, server);
  await apiVsUi(browser, server);
  await interactions(browser, server);
} catch (e) {
  out.fatal = String(e);
  console.error(e);
} finally {
  await browser.close().catch(() => {});
  stopServer(server);
  await waitPortFree(server.port);
}
}
if (only === "xss") await browser.close().catch(() => {});
try {
  const b2 = await chromium.launch();
  await xssProbe(b2);
  await b2.close();
} catch (e) {
  out.xssFatal = String(e);
  console.error(e);
}
if (only === "xss" && fs.existsSync(path.join(OUT, "probe.json"))) {
  const old = JSON.parse(fs.readFileSync(path.join(OUT, "probe.json"), "utf-8"));
  out.interactions = { ...old.interactions, ...out.interactions };
  out.axe = old.axe; out.colours = old.colours; out.layout = old.layout; out.typography = old.typography; out.cls = old.cls; out.titles = old.titles; out.api = old.api; out.configId = old.configId;
}
fs.writeFileSync(path.join(OUT, "probe.json"), JSON.stringify(out, null, 2), "utf-8");
console.log("probe.json written; views measured:", Object.keys(out.layout).length);
