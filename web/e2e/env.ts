import path from "node:path";
import { fileURLToPath } from "node:url";

const currentDir = path.dirname(fileURLToPath(import.meta.url));
export const WEB_DIR = path.resolve(currentDir, "..");
export const FM_REPO = process.env.FM_REPO
  ? path.resolve(process.env.FM_REPO)
  : path.resolve(WEB_DIR, "..");

export const FM_PYTHON = process.env.FM_PYTHON || "python";
export const FM_TOY_RESULTS = process.env.FM_TOY_RESULTS
  ? path.resolve(process.env.FM_TOY_RESULTS)
  : undefined;

export const FIXTURES_DIR = path.resolve(currentDir, ".fixtures");
// Kept outside test-results: Playwright clears its outputDir, which deletes the
// per-test results copies while another worker's server is still reading them.
export const TEMP_DIR = path.resolve(currentDir, ".tmp");
export const PERF_JSON_PATH = path.resolve(WEB_DIR, "test-results", "perf.json");

export const PYTHON_ENV: NodeJS.ProcessEnv = {
  ...process.env,
  PYTHONPATH: path.resolve(FM_REPO, "src"),
};

export function getServerSpawnArgs(resultsPath: string, port: number): [string, string[]] {
  return [
    FM_PYTHON,
    [
      "-c",
      "from fault_matrix.cli import app; app()",
      "serve",
      resultsPath,
      "--no-browser",
      "--port",
      String(port),
    ],
  ];
}

export function getRankSpawnArgs(resultsPath: string, demandPath: string): [string, string[]] {
  return [
    FM_PYTHON,
    [
      "-c",
      "from fault_matrix.cli import app; app()",
      "rank",
      resultsPath,
      "--demand",
      demandPath,
    ],
  ];
}

export function getFixtureScriptArgs(
  grid: string,
  variant: string,
  outPath: string,
  seed?: number
): [string, string[]] {
  const scriptPath = path.resolve(FM_REPO, "scripts", "make_results_fixture.py");
  const args = [
    scriptPath,
    "--grid",
    grid,
    "--variant",
    variant,
    "--out",
    outPath,
  ];
  if (seed !== undefined) {
    args.push("--seed", String(seed));
  }
  return [FM_PYTHON, args];
}
