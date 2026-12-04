import { describe, it, expect } from "vitest";
import {
  recommendationCase,
  readCompare,
  readConfirmationCandidate,
  readDemand,
  type ResultsResponse,
} from "./recommendation";
import { testDistribution } from "../test-utils";

describe("recommendationCase", () => {
  const factors = ["harness", "model"];

  const baseResults: ResultsResponse = {
    factors: { harness: ["own", "std"], model: ["m1", "m2"] },
    outcome: "RECOMMEND",
    keep_incumbent: false,
    recommendation: {
      config_id: "c-rec",
      options: { harness: "own", model: "m2" },
      keep_incumbent: false,
      message: "SHIP: recommend c-rec",
    },
    incumbent: {
      config_id: "c-inc",
      options: { harness: "own", model: "m1" },
      rank: 2,
      tie_group: 2,
      all_met: true,
      distribution: testDistribution(),
      metrics: {},
      musts: [],
    },
    leading: null,
    runner_up: {
      config_id: "c-ru",
      options: { harness: "std", model: "m1" },
    },
    confirmation: {
      verdict: "SHIP",
      baseline: "c-inc",
      message: "SHIP: recommend c-rec over c-inc",
      compare: null,
      candidate: null,
    },
    counts: {
      combinations: 4,
      configurations: 4,
      held_out_scenarios: 5,
      incompatible_smoke: 0,
      race_scenarios: 10,
      removed_by_exclude: 0,
      removed_by_fact_must: 0,
      runs_cached: 0,
      runs_confirm: 6,
      runs_race: 20,
      runs_started: 26,
    },
    diagnostics: null,
    factor_effects: null,
    headline: null,
    headline_note: null,
    holdout_needs: [],
    inputs: {
      created_utc: "2026-11-16T00:00:00Z",
      demand: { volume_per_month: 1000 },
      fault_matrix_version: "0.1.0",
      faultgate_version: "0.1.0",
      held_out: ["s1"],
      race: ["s2"],
      seed: 42,
      sha256: {},
      weights: {},
    },
    metrics: [],
    provisional_reason: null,
    safety: null,
    racing_rounds: null,
    judge: null,
    selection_note: null,
    demand: {},
  };

  const cases: Array<{
    name: string;
    override: Partial<ResultsResponse>;
    expectedType: string;
    expectedSentence: string;
  }> = [
    {
      name: "SHIP (verdict SHIP)",
      override: {
        outcome: "RECOMMEND",
        confirmation: {
          verdict: "SHIP",
          baseline: "c-inc",
          message: "SHIP: recommend c-rec",
          compare: null,
          candidate: null,
        },
        recommendation: {
          config_id: "c-rec",
          options: { harness: "own", model: "m2" },
          keep_incumbent: false,
          message: "SHIP: recommend c-rec",
        },
      },
      expectedType: "SHIP",
      expectedSentence: "Ship harness=own, model=m2",
    },
    {
      name: "REVIEW (verdict REVIEW with incumbent)",
      override: {
        outcome: "RECOMMEND",
        confirmation: {
          verdict: "REVIEW",
          baseline: "c-inc",
          message: "REVIEW: candidate looks better",
          compare: null,
          candidate: null,
        },
        incumbent: {
          config_id: "c-inc",
          options: { harness: "own", model: "m1" },
          rank: 2,
          tie_group: 2,
          all_met: true,
          distribution: testDistribution(),
          metrics: {},
          musts: [],
        },
        recommendation: {
          config_id: "c-rec",
          options: { harness: "own", model: "m2" },
          keep_incumbent: true,
          message: "REVIEW: candidate looks better",
        },
      },
      expectedType: "REVIEW",
      expectedSentence:
        "Keep harness=own, model=m1. unknown looks better but is not proven yet",
    },
    {
      name: "BLOCK with an incumbent and worse dimensions",
      override: {
        outcome: "RECOMMEND",
        confirmation: {
          verdict: "BLOCK",
          baseline: "c-inc",
          message: "BLOCK: keep incumbent",
          compare: {
            dimensions: {
              latency_p95_s: { label: "WORSE" },
              cost_per_run_usd: { label: "SAME" },
              correctness: { label: "WORSE" },
            },
          },
          candidate: null,
        },
        incumbent: {
          config_id: "c-inc",
          options: { harness: "own", model: "m1" },
          rank: 2,
          tie_group: 2,
          all_met: true,
          distribution: testDistribution(),
          metrics: {},
          musts: [],
        },
        recommendation: {
          config_id: "c-rec",
          options: { harness: "own", model: "m2" },
          keep_incumbent: true,
          message: "BLOCK: keep incumbent",
        },
      },
      expectedType: "BLOCK_INCUMBENT",
      expectedSentence:
        "Keep harness=own, model=m1. unknown is worse on: latency_p95_s, correctness",
    },
    {
      name: "BLOCK with an incumbent and no worse dimensions found -> unknown",
      override: {
        outcome: "RECOMMEND",
        confirmation: {
          verdict: "BLOCK",
          baseline: "c-inc",
          message: "BLOCK: keep incumbent",
          compare: {
            dimensions: {
              cost_per_run_usd: { label: "SAME" },
            },
          },
          candidate: null,
        },
        incumbent: {
          config_id: "c-inc",
          options: { harness: "own", model: "m1" },
          rank: 2,
          tie_group: 2,
          all_met: true,
          distribution: testDistribution(),
          metrics: {},
          musts: [],
        },
        recommendation: {
          config_id: "c-rec",
          options: { harness: "own", model: "m2" },
          keep_incumbent: true,
          message: "BLOCK: keep incumbent",
        },
      },
      expectedType: "BLOCK_INCUMBENT",
      expectedSentence:
        "Keep harness=own, model=m1. unknown is worse on: unknown",
    },
    {
      name: "No incumbent and confirmation blocked (candidate options missing from API -> unknown)",
      override: {
        outcome: "RECOMMEND",
        confirmation: {
          verdict: "BLOCK",
          baseline: "c-ru",
          message: "BLOCK: no confident winner",
          compare: null,
          candidate: null,
        },
        incumbent: null,
        recommendation: {
          config_id: null,
          options: null,
          keep_incumbent: false,
          message: "BLOCK: no confident winner",
        },
        runner_up: {
          config_id: "c-ru",
          options: { harness: "std", model: "m1" },
        },
      },
      expectedType: "BLOCK_NO_INCUMBENT",
      expectedSentence:
        "No confident winner: unknown and harness=std, model=m1 could not be told apart on the held-out scenarios",
    },
    {
      name: "Best stack is the incumbent (verdict SKIPPED and recommendation.config_id === incumbent.config_id)",
      override: {
        outcome: "RECOMMEND",
        confirmation: {
          verdict: "SKIPPED",
          baseline: null,
          message: "SKIPPED: keep the incumbent",
          compare: null,
          candidate: null,
        },
        incumbent: {
          config_id: "c-inc",
          options: { harness: "own", model: "m1" },
          rank: 1,
          tie_group: 1,
          all_met: true,
          distribution: testDistribution(),
          metrics: {},
          musts: [],
        },
        recommendation: {
          config_id: "c-inc",
          options: { harness: "own", model: "m1" },
          keep_incumbent: true,
          message: "SKIPPED: keep the incumbent",
        },
      },
      expectedType: "BEST_IS_INCUMBENT",
      expectedSentence:
        "Keep harness=own, model=m1. It is still the best stack for your needs",
    },
    {
      name: "UNDECIDED carrying need and needed runs from holdout_needs",
      override: {
        outcome: "UNDECIDED",
        confirmation: null,
        recommendation: {
          config_id: null,
          options: null,
          keep_incumbent: false,
          message: "UNDECIDED: no configuration has every must met",
        },
        holdout_needs: [
          {
            metric: "correctness",
            limit: 0.9,
            alpha: 0.05,
            scope: "scenario_set",
            scope_label: "scenario set",
            status: "unknown",
            lower: 0.8,
            upper: 0.95,
            needed: 24,
            unit: "runs",
            note: null,
          },
        ],
      },
      expectedType: "UNDECIDED",
      expectedSentence: "Not decided yet: correctness needs about 24 more runs",
    },
    {
      name: "UNDECIDED carrying need and string note from incumbent.musts",
      override: {
        outcome: "UNDECIDED",
        confirmation: null,
        recommendation: {
          config_id: null,
          options: null,
          keep_incumbent: false,
          message: "UNDECIDED: no configuration has every must met",
        },
        holdout_needs: [],
        incumbent: {
          config_id: "c-inc",
          options: { harness: "own", model: "m1" },
          rank: 1,
          tie_group: 1,
          all_met: false,
          distribution: testDistribution(),
          metrics: {},
          musts: [
            {
              must: "violation_rate",
              status: "unknown",
              bad_limit: 0.01,
              bounds: null,
              hi: null,
              lo: null,
              point: 0.02,
              note: "cannot tell at any n",
              runs_needed: null,
              scope: "population",
              scope_label: "population",
              warnings: [],
            },
          ],
        },
      },
      expectedType: "UNDECIDED",
      expectedSentence:
        "Not decided yet: violation_rate needs about cannot tell at any n more runs",
    },
    {
      name: "UNDECIDED without a structured need falls back to the API message verbatim (no message parsing)",
      override: {
        outcome: "UNDECIDED",
        confirmation: null,
        recommendation: {
          config_id: null,
          options: null,
          keep_incumbent: false,
          message:
            "UNDECIDED: no configuration has every must met; runs needed: correctness 42 (estimate)",
        },
        holdout_needs: [],
        incumbent: null,
      },
      expectedType: "UNDECIDED",
      expectedSentence:
        "Not decided yet: UNDECIDED: no configuration has every must met; runs needed: correctness 42 (estimate)",
    },
    {
      name: "UNDECIDED fallback when /api/results does not carry structured need or n",
      override: {
        outcome: "UNDECIDED",
        confirmation: null,
        recommendation: {
          config_id: null,
          options: null,
          keep_incumbent: false,
          message: "UNDECIDED: no configuration has every must met",
        },
        holdout_needs: [],
        incumbent: null,
      },
      expectedType: "UNDECIDED",
      expectedSentence:
        "Not decided yet: UNDECIDED: no configuration has every must met",
    },
    {
      name: "Outcome NONE renders recommendation.message verbatim",
      override: {
        outcome: "NONE",
        confirmation: null,
        recommendation: {
          config_id: null,
          options: null,
          keep_incumbent: false,
          message: "NONE: no configuration meets the musts",
        },
      },
      expectedType: "VERBATIM",
      expectedSentence: "NONE: no configuration meets the musts",
    },
    {
      name: "Outcome PROVISIONAL renders recommendation.message verbatim",
      override: {
        outcome: "PROVISIONAL",
        confirmation: null,
        recommendation: {
          config_id: "c-rec",
          options: { harness: "own", model: "m2" },
          keep_incumbent: false,
          message:
            "PROVISIONAL: search stopped before the race completed: confirmation does not fit the budget",
        },
      },
      expectedType: "VERBATIM",
      expectedSentence:
        "PROVISIONAL: search stopped before the race completed: confirmation does not fit the budget",
    },
  ];

  for (const c of cases) {
    it(c.name, () => {
      const res = { ...baseResults, ...c.override };
      const result = recommendationCase(res as ResultsResponse, factors);
      expect(result.type).toBe(c.expectedType);
      expect(result.sentence).toBe(c.expectedSentence);
    });
  }

  it("REVIEW uses confirmation.candidate's options as <stack> when the API names it", () => {
    const res = {
      ...baseResults,
      confirmation: {
        verdict: "REVIEW",
        baseline: "c-inc",
        message: "REVIEW",
        compare: null,
        candidate: { config_id: "c-cand", options: { harness: "std", model: "m2" } },
      },
    } as unknown as ResultsResponse;
    const result = recommendationCase(res, factors);
    expect(result.type).toBe("REVIEW");
    expect(result.sentence).toBe(
      "Keep harness=own, model=m1. harness=std, model=m2 looks better but is not proven yet"
    );
    expect(result.candidateMissing).toBe(false);
  });

  it("BLOCK with an incumbent uses confirmation.candidate's options as <stack>", () => {
    const res = {
      ...baseResults,
      confirmation: {
        verdict: "BLOCK",
        baseline: "c-inc",
        message: "BLOCK",
        compare: { dimensions: { latency_p95_s: { label: "WORSE" } } },
        candidate: { config_id: "c-cand", options: { harness: "std", model: "m2" } },
      },
    } as unknown as ResultsResponse;
    const result = recommendationCase(res, factors);
    expect(result.type).toBe("BLOCK_INCUMBENT");
    expect(result.sentence).toBe(
      "Keep harness=own, model=m1. harness=std, model=m2 is worse on: latency_p95_s"
    );
  });

  it("REVIEW without confirmation.candidate says unknown and never falls back to the incumbent", () => {
    const result = recommendationCase(
      { ...baseResults, confirmation: { ...baseResults.confirmation!, verdict: "REVIEW" } },
      factors
    );
    expect(result.candidateMissing).toBe(true);
    expect(result.sentence).toBe(
      "Keep harness=own, model=m1. unknown looks better but is not proven yet"
    );
    expect(result.sentenceBeforeUnknown).toBe("Keep harness=own, model=m1. ");
    expect(result.sentenceAfterUnknown).toBe(" looks better but is not proven yet");
  });
});

describe("readConfirmationCandidate", () => {
  // Minimal fixture: the rest of ResultsResponse is irrelevant to this reader.
  const base = {
    confirmation: {
      verdict: "REVIEW",
      baseline: null,
      message: "",
      compare: null,
      candidate: null,
    },
  } as unknown as ResultsResponse;

  it("returns the candidate the typed API names", () => {
    const res = {
      ...base,
      confirmation: {
        ...base.confirmation!,
        candidate: { config_id: "c-cand", options: { harness: "std" } },
      },
    };
    expect(readConfirmationCandidate(res)).toEqual({
      config_id: "c-cand",
      options: { harness: "std" },
    });
  });

  it("returns null when the confirmation or the candidate is null (older results files)", () => {
    expect(readConfirmationCandidate(base)).toBeNull();
    expect(readConfirmationCandidate({ ...base, confirmation: null })).toBeNull();
  });
});

describe("readCompare", () => {
  it("parses good, fully populated compare dict", () => {
    const raw = {
      dimensions: {
        correctness: {
          name: "correctness",
          baseline: 0.85,
          candidate: 0.92,
          delta: 0.07,
          ci: [0.02, 0.12],
          budget: 0.01,
          label: "BETTER",
          unit: "%",
          scenarios_needed: 10,
          note: "self-hosted cost is an estimate",
        },
      },
      safety: {
        violations: 0,
      },
    };

    const parsed = readCompare(raw);
    expect(parsed).not.toBeNull();
    expect(parsed?.dimensions).toHaveLength(1);
    expect(parsed?.dimensions[0]).toEqual({
      name: "correctness",
      baseline: 0.85,
      candidate: 0.92,
      delta: 0.07,
      ci: [0.02, 0.12],
      budget: 0.01,
      label: "BETTER",
      unit: "%",
      scenarios_needed: 10,
      note: "self-hosted cost is an estimate",
    });
    expect(parsed?.safety?.violations).toBe(0);
  });

  it("handles partial input with missing or wrong-typed fields", () => {
    const raw = {
      dimensions: {
        latency: {
          baseline: "not-a-number",
          candidate: 1.5,
          ci: [1.2], // invalid length
          label: 12345, // invalid type
        },
      },
    };

    const parsed = readCompare(raw);
    expect(parsed).not.toBeNull();
    expect(parsed?.dimensions[0]).toEqual({
      name: "latency",
      baseline: null,
      candidate: 1.5,
      delta: null,
      ci: null,
      budget: null,
      label: null,
      unit: null,
      scenarios_needed: null,
      note: null,
    });
    expect(parsed?.safety).toBeNull();
  });

  it("safely handles garbage input without throwing", () => {
    expect(readCompare(null)).toBeNull();
    expect(readCompare(undefined)).toBeNull();
    expect(readCompare("garbage string")).toBeNull();
    expect(readCompare(12345)).toBeNull();
    expect(readCompare([])).toBeNull();
    expect(readCompare({})).toEqual({
      dimensions: [],
      safety: null,
      checkDeltas: [],
      ciLevel: null,
    });
  });
});

describe("readDemand", () => {
  it("parses good, fully populated demand", () => {
    const raw = {
      volume_per_month: 50000,
      money: {
        value_per_success_usd: 1.5,
        cost_per_failure_usd: 5.0,
        cost_per_violation_usd: 100.0,
      },
      must: [
        { fact: "provider", in: ["openai", "anthropic"] },
        { metric: "correctness", min: 0.9, confidence: 0.95, scope: "population" },
      ],
      prefer: [{ metric: "latency_mean_s", tie: 0.1 }],
    };

    const parsed = readDemand(raw);
    expect(parsed.volume_per_month).toBe(50000);
    expect(parsed.money).toEqual({
      value_per_success_usd: 1.5,
      cost_per_failure_usd: 5.0,
      cost_per_violation_usd: 100.0,
    });
    expect(parsed.must).toEqual([
      {
        kind: "fact",
        fact: "provider",
        in: ["openai", "anthropic"],
        not_in: null,
      },
      {
        kind: "metric",
        metric: "correctness",
        min: 0.9,
        max: null,
        confidence: 0.95,
        scope: "population",
      },
    ]);
    expect(parsed.prefer).toEqual([{ metric: "latency_mean_s", tie: 0.1 }]);
  });

  it("handles partial input with missing fields", () => {
    const raw = {
      volume_per_month: 1000,
      must: [{ fact: "region", not_in: ["us-east-1"] }],
    };

    const parsed = readDemand(raw);
    expect(parsed.volume_per_month).toBe(1000);
    expect(parsed.money).toBeNull();
    expect(parsed.must).toEqual([
      {
        kind: "fact",
        fact: "region",
        in: null,
        not_in: ["us-east-1"],
      },
    ]);
    expect(parsed.prefer).toEqual([]);
  });

  it("safely handles garbage input without throwing", () => {
    const expectedEmpty = {
      volume_per_month: null,
      money: null,
      must: [],
      prefer: [],
    };
    expect(readDemand(null)).toEqual(expectedEmpty);
    expect(readDemand(undefined)).toEqual(expectedEmpty);
    expect(readDemand("not an object")).toEqual(expectedEmpty);
    expect(readDemand(42)).toEqual(expectedEmpty);
    expect(readDemand([])).toEqual(expectedEmpty);
    expect(readDemand({})).toEqual(expectedEmpty);
  });
});
