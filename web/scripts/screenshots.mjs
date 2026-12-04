// Screenshots of every dashboard view, light and dark, from the real server.
// Not part of the test suite. Run from web/ after `npm run build && npm run licences`:
//   node scripts/screenshots.mjs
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
const TOY = process.env.FM_TOY_RESULTS
  ? path.resolve(process.env.FM_TOY_RESULTS)
  : path.resolve(REPO, "examples", "toy", ".fault-matrix", "results.json");
const OUT_DIR = path.resolve(REPO, "docs-screenshots");
const TMP_DIR = path.resolve(WEB_DIR, "test-results", "tmp");

const VIEWS = [
  { slug: "recommendation", path: "/", chart: false },
  { slug: "release", path: "/release", chart: false },
  { slug: "reliability", path: "/reliability", chart: false },
  { slug: "leaderboard", path: "/leaderboard", chart: false },
  { slug: "tradeoffs", path: "/tradeoffs", chart: true },
  { slug: "effects", path: "/effects", chart: false },
  { slug: "search-log", path: "/search-log", chart: false },
  { slug: "config-detail", path: "/config/", chart: false }, // id appended below
  { slug: "what-if", path: "/what-if", chart: false },
  { slug: "not-found", path: "/no-such-view", chart: false, notFound: true },
];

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

// Same command, cwd and PYTHONPATH as web/e2e/server.ts.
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
    const timer = setTimeout(() => reject(new Error(`no URL line after 30 s\n${stderr}`)), 30_000);
    rl.on("line", (line) => {
      if (line.trim().startsWith("http://127.0.0.1:") && line.includes("?token=")) {
        clearTimeout(timer);
        resolve(line.trim());
      }
    });
    child.on("exit", (code) => reject(new Error(`server exited ${code}\n${stderr}`)));
  });
  return { url, origin: new URL(url).origin, child };
}

function stopServer(child) {
  try {
    execSync(`taskkill /pid ${child.pid} /T /F`, { stdio: "ignore" });
  } catch {
    child.kill();
  }
}

if (!fs.existsSync(TOY)) {
  console.error(`FM_TOY_RESULTS is not a file: ${TOY}`);
  process.exit(1);
}

fs.mkdirSync(OUT_DIR, { recursive: true });
fs.mkdirSync(TMP_DIR, { recursive: true });
const served = path.resolve(TMP_DIR, "screenshot-results.json");
fs.copyFileSync(TOY, served);

const server = await startServer(served);
const browser = await chromium.launch();
const written = [];
try {
  for (const scheme of ["light", "dark"]) {
    const context = await browser.newContext({
      viewport: { width: 1280, height: 800 },
      colorScheme: scheme,
    });
    const page = await context.newPage();
    await page.goto(server.url); // sets the session cookie, redirects to "/"

    const results = await (await page.request.get(`${server.origin}/api/results`)).json();
    const configId =
      results?.recommendation?.config_id || results?.incumbent?.config_id || null;
    if (!configId) throw new Error("no recommended or incumbent configuration id");

    for (const view of VIEWS) {
      const target = view.slug === "config-detail"
        ? `/config/${encodeURIComponent(configId)}`
        : view.path;
      await page.goto(`${server.origin}${target}`);
      if (view.notFound) {
        await page.getByRole("heading", { name: "Not found" }).waitFor();
      } else {
        await page.waitForSelector("[data-ready]");
        if (view.chart) {
          await page.waitForSelector('[role="img"] canvas', { state: "visible" });
          await page.waitForTimeout(1200); // let the chart animation finish
        }
      }
      const file = path.join(OUT_DIR, `${view.slug}-${scheme}.png`);
      await page.screenshot({ path: file, fullPage: true });
      written.push(file);
      console.log(`${scheme}  ${target}  ->  ${path.basename(file)}`);
    }
    await context.close();
  }
} finally {
  await browser.close();
  stopServer(server.child);
  fs.rmSync(served, { force: true });
}
console.log(`${written.length} screenshots in ${OUT_DIR}`);
