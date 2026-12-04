import React from "react";
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import { RankResult } from "./RankResult";
import type { ResultsResponse } from "../../api/queries";
import type { RankResponse } from "../../api/whatIfQueries";
import { testDistribution } from "../../test-utils";

// jsdom has no canvas: the rank-movement chart's option has its own test.
vi.mock("../chart/EChart", () => ({
  EChart: (props: any) => (
    <div data-testid="mock-echart" aria-label={props.ariaLabel} />
  ),
}));

const results = {
  factors: { model: ["m1"] },
  metrics: [],
  recommendation: null,
} as unknown as ResultsResponse;

const result: RankResponse = {
  outcome: "RECOMMEND",
  candidate: "cfg-1",
  provisional: false,
  search_provisional: false,
  provisional_reason: null,
  leaderboard: [
    {
      config_id: "cfg-1",
      rank: 1,
      tie_group: 1,
      all_met: true,
      distribution: testDistribution(),
      options: { model: "m1" },
      metrics: {},
      musts: [],
    },
  ],
  runner_up: null,
  runs_needed: { "correctness min 0.85": 5 },
  race_again: [],
  newly_allowed: [],
  warnings: [],
};

function renderResult(storedRanks: ReadonlyMap<string, number> | null) {
  return render(
    <MemoryRouter>
      <RankResult
        result={result}
        results={results}
        storedRow={null}
        storedRanks={storedRanks}
        storedSentence=""
        factors={["model"]}
      />
    </MemoryRouter>
  );
}

describe("RankResult links and stack layout", () => {
  const linkResults = {
    factors: { model: ["m1", "m2"] },
    metrics: [],
    recommendation: {
      config_id: "cfg-stored",
      keep_incumbent: false,
      message: "",
      options: { model: "m1" },
    },
  } as unknown as ResultsResponse;

  const linkResult: RankResponse = {
    ...result,
    candidate: "cfg/1?x#y",
    leaderboard: [
      {
        ...(result.leaderboard[0] as RankResponse["leaderboard"][number]),
        config_id: "cfg/1?x#y",
        options: { model: "m2" },
      },
    ],
    runner_up: { config_id: "run 2", options: { model: "m2" } },
  };

  it("encodes the configuration id in every link", () => {
    render(
      <MemoryRouter>
        <RankResult
          result={linkResult}
          results={linkResults}
          storedRow={null}
          storedRanks={new Map()}
          storedSentence=""
          factors={["model"]}
        />
      </MemoryRouter>
    );

    for (const link of screen.getAllByRole("link", { name: "cfg/1?x#y" })) {
      expect(link.getAttribute("href")).toBe("/config/cfg%2F1%3Fx%23y");
    }
    expect(
      screen.getByRole("link", { name: "run 2" }).getAttribute("href")
    ).toBe("/config/run%202");
  });

  it("puts each stack block below its configuration id", () => {
    render(
      <MemoryRouter>
        <RankResult
          result={linkResult}
          results={linkResults}
          storedRow={null}
          storedRanks={new Map()}
          storedSentence=""
          factors={["model"]}
        />
      </MemoryRouter>
    );

    const topStack = screen
      .getByRole("heading", { name: "Top stack" })
      .closest("section")!;
    const stacks = topStack.querySelectorAll("dl");
    expect(stacks).toHaveLength(3);
    for (const dl of stacks) {
      expect(dl.className).toContain("flex");
      expect(dl.className).not.toContain("inline-flex");
    }
  });
});

describe("RankResult KPI tallies", () => {
  it("A8: every count is a tally and its caption says what it counts", () => {
    renderResult(new Map());

    const tileValue = (caption: string) =>
      screen.getByText(caption).parentElement!.querySelector("strong")!
        .textContent;
    expect(tileValue("counted from the re-rank's leaderboard")).toBe("1");
    expect(tileValue("counted from the API's runs-needed entries")).toBe("1");
    expect(tileValue("counted from the API's race-again list")).toBe("0");
    expect(tileValue("counted from the API's warning list")).toBe("0");
  });
});

describe("RankResult stored rank", () => {
  it("shows an unknown stored rank when the stored leaderboard did not load", () => {
    renderResult(null);
    expect(screen.getByRole("cell", { name: "unknown" })).toBeDefined();
    expect(screen.queryByText("not ranked before")).toBeNull();
  });

  it("names a configuration that the stored leaderboard does not list", () => {
    renderResult(new Map());
    expect(screen.getByText("not ranked before")).toBeDefined();
  });

  it("right-aligns the numeric columns with tabular numerals", () => {
    renderResult(new Map());

    for (const name of ["New rank", "Stored rank", "Runs needed"]) {
      expect(screen.getByRole("columnheader", { name }).className).toContain(
        "text-right"
      );
    }
    const newRank = screen.getByRole("cell", { name: "1" });
    expect(newRank.className).toContain("text-right");
    expect(newRank.className).toContain("tabular-nums");
    const runs = screen.getByRole("cell", { name: "5" });
    expect(runs.className).toContain("text-right");
    expect(runs.className).toContain("tabular-nums");
  });
});
