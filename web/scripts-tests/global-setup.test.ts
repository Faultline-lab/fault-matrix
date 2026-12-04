// @vitest-environment node
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";

const EXPECTED_ERROR =
  "FM_TOY_RESULTS must point at the canonical toy results (e.g. examples/toy/.fault-matrix/results.json)";

interface SetupHarnessOptions {
  fmToyResults?: string;
  existingPaths: (p: string) => boolean;
}

async function runGlobalSetupWithMocks({
  fmToyResults,
  existingPaths,
}: SetupHarnessOptions) {
  vi.resetModules();

  const fixturesDir = path.resolve("I:/mock-repo/web/e2e/.fixtures");
  const mkdirSync = vi.fn();
  const existsSync = vi.fn((p: string) => existingPaths(p));
  const copyFileSync = vi.fn();
  const readFileSync = vi.fn(() => "{}");
  const writeFileSync = vi.fn();
  const spawnSync = vi.fn(() => ({
    status: 0,
    stdout: "3.13",
    stderr: "",
    error: undefined,
  }));

  vi.doMock("node:fs", () => ({
    default: {
      mkdirSync,
      existsSync,
      copyFileSync,
      readFileSync,
      writeFileSync,
    },
  }));

  vi.doMock("node:child_process", () => ({
    default: { spawnSync },
    spawnSync,
  }));

  vi.doMock("../e2e/env", () => ({
    FM_PYTHON: "python",
    FM_REPO: "I:/mock-repo",
    PYTHON_ENV: {},
    FIXTURES_DIR: fixturesDir,
    FM_TOY_RESULTS: fmToyResults,
    getFixtureScriptArgs: (grid: string, variant: string, outPath: string) => [
      "python",
      [
        "I:/mock-repo/scripts/make_results_fixture.py",
        "--grid",
        grid,
        "--variant",
        variant,
        "--out",
        outPath,
      ],
    ],
  }));

  const { default: globalSetup } = await import("../e2e/global-setup");
  return {
    globalSetup,
    fixturesDir,
    copyFileSync,
    spawnSync,
  };
}

describe("e2e globalSetup toy fixture guard", () => {
  afterEach(() => {
    vi.doUnmock("node:fs");
    vi.doUnmock("node:child_process");
    vi.doUnmock("../e2e/env");
    vi.resetModules();
  });

  it("throws when toy.json is missing and FM_TOY_RESULTS is unset", async () => {
    const { globalSetup, spawnSync } = await runGlobalSetupWithMocks({
      fmToyResults: undefined,
      existingPaths: (p) => !p.endsWith(`${path.sep}toy.json`),
    });

    await expect(globalSetup()).rejects.toThrow(EXPECTED_ERROR);

    const fixtureCalls = spawnSync.mock.calls.filter((call) =>
      String((call as unknown[])[1]).includes("make_results_fixture.py")
    );
    expect(fixtureCalls).toHaveLength(0);
  });

  it("throws when toy.json is missing and FM_TOY_RESULTS points to a missing file", async () => {
    const missingSource = path.resolve("I:/missing/results.json");
    const { globalSetup, spawnSync, copyFileSync } = await runGlobalSetupWithMocks({
      fmToyResults: missingSource,
      existingPaths: (p) =>
        p !== missingSource && !p.endsWith(`${path.sep}toy.json`),
    });

    await expect(globalSetup()).rejects.toThrow(EXPECTED_ERROR);
    expect(copyFileSync).not.toHaveBeenCalled();

    const fixtureCalls = spawnSync.mock.calls.filter((call) =>
      String((call as unknown[])[1]).includes("make_results_fixture.py")
    );
    expect(fixtureCalls).toHaveLength(0);
  });

  it("copies FM_TOY_RESULTS to toy.json when FM_TOY_RESULTS exists", async () => {
    const source = path.resolve("I:/canonical/results.json");
    const { globalSetup, fixturesDir, copyFileSync, spawnSync } =
      await runGlobalSetupWithMocks({
        fmToyResults: source,
        existingPaths: (p) => !p.endsWith(`${path.sep}toy.json`),
      });

    await globalSetup();

    expect(copyFileSync).toHaveBeenCalledWith(
      source,
      path.resolve(fixturesDir, "toy.json")
    );
    const fixtureCalls = spawnSync.mock.calls.filter((call) =>
      String((call as unknown[])[1]).includes("make_results_fixture.py")
    );
    expect(fixtureCalls).toHaveLength(0);
  });

  it("still generates g16 and g3000 fixtures when missing", async () => {
    const { globalSetup, fixturesDir, spawnSync } = await runGlobalSetupWithMocks({
      fmToyResults: undefined,
      existingPaths: (p) =>
        p === path.resolve(fixturesDir, "toy.json") ||
        p === path.resolve(fixturesDir, "toy-violation.json"),
    });

    await globalSetup();

    const generatedGrids = spawnSync.mock.calls
      .filter((call) =>
        String((call as unknown[])[1]).includes("make_results_fixture.py")
      )
      .map((call) => {
        const args = (call as unknown[])[1] as string[];
        return `${args[args.indexOf("--grid") + 1]}:${args[args.indexOf("--variant") + 1]}`;
      });

    expect(generatedGrids).toContain("g16:plain");
    expect(generatedGrids).toContain("g3000:plain");
  });
});
