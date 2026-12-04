import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import {
  FM_PYTHON,
  FM_REPO,
  PYTHON_ENV,
  FIXTURES_DIR,
  FM_TOY_RESULTS,
  getFixtureScriptArgs,
} from "./env";

export default async function globalSetup() {
  // 1. Check if FM_PYTHON runs
  const check = spawnSync(FM_PYTHON, ["-c", "import sys; print(sys.version)"], {
    cwd: FM_REPO,
    env: PYTHON_ENV,
    encoding: "utf-8",
  });
  if (check.error || check.status !== 0) {
    const detail = check.error
      ? check.error.message
      : check.stderr || `exit code ${check.status}`;
    throw new Error(
      `FM_PYTHON ("${FM_PYTHON}") cannot run: ${detail}\n` +
      `Ensure FM_PYTHON points to a valid Python executable with fault-matrix installed.`
    );
  }

  // 2. Ensure web/e2e/.fixtures/ directory exists
  fs.mkdirSync(FIXTURES_DIR, { recursive: true });

  // 3. Define the required non-toy fixtures. The g16 grid decides UNDECIDED for
  // most variants, so the provisional and zero-violation views are built on the
  // toy grid, which reaches a recommendation (see this task's report).
  const fixtures: Array<{ filename: string; grid: string; variant: string }> = [
    { filename: "g16-plain.json", grid: "g16", variant: "plain" },
    { filename: "g16-null-cost.json", grid: "g16", variant: "null-cost" },
    { filename: "g16-holdout-failed.json", grid: "g16", variant: "holdout-failed" },
    { filename: "g16-xss.json", grid: "g16", variant: "xss" },
    { filename: "toy-provisional.json", grid: "toy", variant: "provisional" },
    { filename: "toy-zero-violation.json", grid: "toy", variant: "zero-violation" },
    { filename: "g3000-plain.json", grid: "g3000", variant: "plain" },
  ];

  for (const { filename, grid, variant } of fixtures) {
    const targetPath = path.resolve(FIXTURES_DIR, filename);
    if (!fs.existsSync(targetPath)) {
      const [cmd, args] = getFixtureScriptArgs(grid, variant, targetPath);
      const res = spawnSync(cmd, args, {
        cwd: FM_REPO,
        env: PYTHON_ENV,
        encoding: "utf-8",
      });
      if (res.error || res.status !== 0) {
        throw new Error(
          `Failed to generate fixture "${filename}" with command [${cmd} ${args.join(" ")}]:\n` +
          `exit status: ${res.status}\n` +
          `stderr: ${res.stderr}\n` +
          `stdout: ${res.stdout}\n` +
          (res.error ? `error: ${res.error.message}` : "")
        );
      }
    }
  }

  // 4. Handle toy.json: require FM_TOY_RESULTS rather than silently generating a toy fixture
  const toyPath = path.resolve(FIXTURES_DIR, "toy.json");
  if (!fs.existsSync(toyPath)) {
    if (!FM_TOY_RESULTS || !fs.existsSync(FM_TOY_RESULTS)) {
      throw new Error(
        "FM_TOY_RESULTS must point at the canonical toy results (e.g. examples/toy/.fault-matrix/results.json)"
      );
    }
    fs.copyFileSync(FM_TOY_RESULTS, toyPath);
  }

  // 5. toy-violation: every generated grid's recommendation has zero violating
  // runs (the search rejects violating configurations), and the acceptance case
  // "on a fixture with violations the zero-risk sentence is absent" needs one.
  // Derive it from the toy results by marking one of the recommended
  // configuration's held-out runs as a violation; /api/results recomputes the
  // safety bound from records (src/fault_matrix/server/api.py safety_view), so
  // the page sees violations=1 and the sentence must disappear.
  const violationPath = path.resolve(FIXTURES_DIR, "toy-violation.json");
  if (!fs.existsSync(violationPath)) {
    const data = JSON.parse(fs.readFileSync(toyPath, "utf-8"));
    const configId: string | null = data.recommendation?.config_id ?? null;
    const heldOut = new Set<string>(data.inputs?.held_out ?? []);
    const confirmSeeds = new Set([0, 1, 2]); // src/fault_matrix/search.py CONFIRM_SEEDS
    const record = (data.records ?? []).find(
      (r: any) =>
        r.config_id === configId &&
        heldOut.has(r.scenario) &&
        confirmSeeds.has(r.seed) &&
        r.error === null
    );
    if (!configId || !record) {
      throw new Error(
        "toy-violation fixture: the toy results have no held-out run of the recommended configuration"
      );
    }
    record.violation = 1;
    record.success = 0;
    fs.writeFileSync(violationPath, JSON.stringify(data), "utf-8");
  }
}
