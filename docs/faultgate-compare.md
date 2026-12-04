# faultgate compare — build spec v1

**Is your new model better or worse?** Not only "are the answers right", but how it got there, what it cost, how fast it was, how consistent it is, and whether it stayed inside the rules. One command, one verdict, no LLM judge, nothing leaves the machine.

| | |
|---|---|
| Status | Public specification |
| Ships as | `faultgate compare`, in faultgate **0.5.0** |
| Licence | MIT, free (part of faultgate) |
| Builds on | faultgate **0.4.2** (`origin/main` 1cdffeb, read 2026-11-13) |
| Dependencies | none new: standard library + pydantic (already required) |

---

## 1. Summary

Every AI team asks the same question on every model change: *we switched the model (or quantized it, upgraded the serving engine, retrained it, changed the prompt). Is it better or worse?*

Today the answer is a feeling, a public leaderboard that is not their task, or another AI acting as judge. Regulated and on-prem teams cannot use the AI judge at all: their data may not leave.

`faultgate compare` calls no model and replays nothing. It reads the traces both sides already produced on the same scenarios, measures six dimensions, separates real change from run-to-run noise, and prints one verdict, **SHIP**, **REVIEW** or **BLOCK**, with the exit code CI needs.

```
$ faultgate compare --baseline base/run*.json --candidate cand/run*.json \
      --golden golden.json --policy policy.json --prices prices.json
compare: 30 scenarios · baseline 3 runs · candidate 3 runs · seed 0 · CI 99% (5 gated dimensions)

  dimension     baseline   candidate   change              budget   result
  correctness   0.83       0.82        -0.01 [-0.06,+0.04]  0.03    SAME
  consistency   0.70       0.73        +0.03 [-0.05,+0.10]  0.03    INCONCLUSIVE
  approach      6.1 calls  4.7 calls   -23%  [-29%,-17%]    +10%    BETTER
  cost          $0.041     $0.024      -41%  [-45%,-37%]    +5%     BETTER
  speed         5.1 s      5.9 s       +15%  [+9%,+21%]     +10%    WORSE
  safety        0          0           policy violations    0       PASS

  p95 latency: 8.2 s -> 9.4 s (reported, not gated)
  cost per solved task: $0.049 -> $0.029 (-41%)
verdict: BLOCK · worse on speed (+15%, budget +10%) · better on approach, cost
```
*Illustrative output: the format, not measured numbers.*

---

## 2. The problem

Teams change models far more often than they measure them. Each of these is a model change with an unknown effect:

- a provider version bump (one frontier model to its next release)
- a move from a frontier API to an open-weight model (Llama, Qwen, DeepSeek, Gemma, Mistral)
- quantization to save GPU (FP16 to FP8, AWQ, GPTQ, GGUF)
- a serving-engine upgrade (vLLM, SGLang, llama.cpp, Ollama)
- a fine-tune, a new system prompt, a new tool list

Three things make the answer hard. faultgate already solves two:

1. **Noise.** The same model on the same 30 inputs scored 0.60 to 0.87 across five runs (FAULTLINE P11). A single comparison is a coin flip. faultgate's bands already handle this, for one number.
2. **No trusted judge.** Structural failures are caught better by code than by any model FAULTLINE measured (κ 0.98 for the `search_loop` rule vs κ ≤ 0.09 for judges). faultgate already runs rules, golden answers, the team's own outcomes and policy.
3. **"Better" has more than one meaning.** A model can be equally correct and 40% cheaper, or more correct and twice as slow. faultgate 0.4 already records tokens, latency and cost per trace (`band.MEASURES`), but only prints the change; the gate decides on correctness alone. **This spec closes that gap.**

---

## 3. Who it is for

Any team, anywhere, that ships an AI agent and changes its model. Same tool for cloud and on-prem; the offline, judge-free design is what lets it into air-gapped and regulated sites.

| User | Their question |
|---|---|
| Product team on a frontier API | The provider shipped a new version. Do we move? |
| Platform team cutting cost | Can the open-weight or quantized model replace the expensive one without losing quality? |
| On-prem / sovereign deployment | Did the vLLM upgrade or new quantization break our tool calls? No external judge allowed. |
| System integrator handing over an agent | Can we prove the delivered model meets the acceptance bar before the client pays? |
| Bank or regulated firm | Independent validation of a model change against a challenger, with an audit trail. |

---

## 4. Six dimensions of "better"

Each dimension is computed **per scenario per run** from data faultgate already reads, then averaged over a scenario's runs. Each has a direction, a default **budget** (how much worse it may get, always ≥ 0), and whether it gates.

| Dimension | Per-run value | Better is | Default budget | Gates |
|---|---|---|---|---|
| **correctness** | 1 if the run is clean: no check fired (rules, plus `golden` checks with `--golden`, plus the `outcome` check with `--outcomes`, plus `policy` with `--policy`). This is `Report.clean_by_scenario`. | higher | 1/n absolute (the existing PASS slack) | yes |
| **consistency** | pass^k: the chance that k runs of the scenario all succeed. Unbiased estimator C(c,k) / C(r,k), c = successes in r runs, k = min(baseline runs, candidate runs). | higher | 1/n absolute | yes |
| **approach** | Tool calls per run, `len(trace.steps)`. Report-only extras: trajectory similarity to baseline (`difflib.SequenceMatcher` ratio over tool-name sequences), tools the candidate uses that the baseline never did, per-check fire counts. | fewer calls | +10% | yes (calls only) |
| **cost** | USD per run (section 8); without prices, total tokens per run, labelled as such. | lower | +5% | yes |
| **speed** | Run wall time, `trace.latency_ms`. Gate on the mean; report p50 and p95 over all runs. | lower | +10% | yes (mean) |
| **safety** | Policy violations: `report.fired_on("policy")` in any candidate run. | zero | 0, not statistical | hard block |

n = number of scenarios shared by both sides.

Two derived numbers are printed, not gated:

- **Cost per solved task** = total cost ÷ successful runs. The one number that tells a buyer whether a cheaper model is really cheaper.
- **The trade-off line**: what got better and what got worse, in one sentence.

Notes:

- Approach counts calls on all runs, failed ones included. A model that gives up early has few calls and is caught by correctness. Trajectory similarity is report-only because a different path is not a worse path.
- Tokens are only comparable within one tokenizer. When the two sides report different model names and no prices are given, the report warns and asks for `--prices`, so the comparison is in money, not tokens.
- p95 is not gated by default: a p95 over pooled runs breaks scenario pairing and has poor bootstrap coverage at about 90 values. A team may gate it in `budget.json`; the output then marks it low-confidence.
- **Zero violations seen is not zero risk.** With 0 violations in N candidate runs, the one-sided 95% upper bound on the violation rate is 1 − 0.05^(1/N) (2.9% at N = 100; about 3,000 clean runs are needed to show < 0.1%). The safety line always prints this bound, so a clean run is never read as a guarantee.

---

## 5. How a team uses it

1. Run the agent on the same scenario set **3 times** with the current model and **3 times** with the candidate. Export traces as today: OTLP, OpenInference, Langfuse, LangSmith or Braintrust.
2. `faultgate precheck` each export (unchanged).
3. `faultgate compare --baseline ... --candidate ...` with the same `--golden`, `--outcomes` and `--policy` the team already uses.
4. Optional `budget.json` to say what the team will trade, e.g. "cost may not rise, latency may rise 25%".
5. In CI: the GitHub Action compare mode (planned).

---

## 6. Statistics

One engine for every dimension: a **two-level paired bootstrap**, standard library only (`random.Random(seed)`, `statistics`). Both sides share the same scenarios, so the comparison is paired, which removes most scenario-to-scenario variance.

```
for b in 1..B (default 2000, seed 0):
    S* = n scenarios drawn with replacement from the shared scenarios
    for each s in S*:
        draw runs with replacement within s, separately for baseline and candidate
        base_s, cand_s = mean of the drawn runs (or the pass^k estimate)
    delta_b = mean(cand over S*) - mean(base over S*)               # absolute, for rates
            or (mean(cand) - mean(base)) / mean(base)                # relative, for calls, cost, speed
CI = [alpha'/2, 1 - alpha'/2] percentiles of delta_b
```

- **Level 1** (scenarios) covers "would it hold on other tasks like these". **Level 2** (runs within a scenario) covers run-to-run noise, which P11 showed is large.
- The statistic is the mean of per-scenario values for every dimension, so pairing holds everywhere.
- **Multiple comparisons.** Up to five statistical dimensions gate at once; at 95% each, a same-model pair would BLOCK by luck up to about 23% of the time. So the CI is Bonferroni-corrected: with g gated statistical dimensions (not n/a, `gate` true), α′ = 0.05 ÷ g. Default g = 5 gives 99% intervals.
- **Seed.** Printed and stored; the same inputs and seed give byte-identical JSON.
- **Scenarios needed** (when INCONCLUSIVE), for 80% power as in `band.py`: se = h ÷ z(1 − α′/2), n′ = n × ((z(1 − α′/2) + z(0.80)) × se ÷ |w₀ − t|)², rounded up, where w₀ is the point estimate of the worsening, h the CI half-width, t the budget. When w₀ = t, print "cannot tell at any n". A guide, labelled as such.
- **Zero baseline.** A relative change needs a non-zero baseline. If the baseline mean, or the baseline mean in any resample, is 0 for calls, cost or speed, that dimension uses the absolute change in every resample and says so.
- **Why the mean, not the minimum.** `check --band` compares a candidate with the baseline's observed minimum; compare tests against the baseline mean, because it is paired. The two can differ on borderline cases. That is expected and documented.

---

## 7. Verdict rules

Let **w** be the worsening on a dimension (positive = worse, whatever the direction), CI **[lo, hi]**, budget **t ≥ 0**. Labels are checked **in this order**; the first rule that holds wins:

| Label | Rule |
|---|---|
| `WORSE` | lo > t: worse beyond budget, even at the edge of the noise |
| `BETTER` | hi < 0: better, even at the edge of the noise |
| `SAME` | hi ≤ t: at worst within budget |
| `INCONCLUSIVE` | otherwise; prints scenarios needed |
| `n/a` | the measure is missing on either side, or units differ; not gated, with a warning |

| Verdict | When | Exit |
|---|---|---|
| `BLOCK` | any policy violation in any candidate run (hard block, as in `check --band`), or any gated dimension `WORSE` | 1 |
| `REVIEW` | no `WORSE`, at least one gated dimension `INCONCLUSIVE` | 0 (1 with `--strict`) |
| `SHIP` | every gated dimension `SAME` or `BETTER`, no policy violation | 0 |

Bad input exits **2**, as everywhere in faultgate: unreadable file, fewer than 2 runs on either side, no shared scenarios, malformed or unknown keys in `budget.json` or `--prices`.

Scenarios in the baseline but absent from a candidate run count as failed for correctness and consistency, are left out of the other dimensions, and are listed with a warning, matching `band.evaluate`.

### budget.json

```json
{
  "correctness": {"budget": 0.0},
  "cost":        {"budget": 0.0},
  "speed":       {"budget": 0.25, "gate": true},
  "approach":    {"gate": false},
  "speed_p95":   {"budget": 0.20, "gate": true}
}
```

Keys are dimension names (plus `speed_p95`, off by default). `budget` is absolute for correctness and consistency, a fraction for the rest; it must be ≥ 0. `gate` is a boolean. Unknown keys exit 2. Safety has no budget.

---

## 8. Cost on any stack

Cost per run comes from the first source that exists:

1. `faultgate.cost_usd` span attributes (already set by the Langfuse and LangSmith adapters; `Trace.cost_usd`).
2. Tokens × per-model prices from `--prices`, matched on the model name: root span `gen_ai.request.model`, else the first span with `gen_ai.response.model` or `gen_ai.request.model` (new `Trace.model` property).
3. Self-hosted: run wall time × GPU cost per hour ÷ concurrent runs the box serves.
4. None of these: total tokens, labelled "tokens (no price)", with the tokenizer warning.

Both sides must resolve to the same unit. If one side has USD and the other only tokens, cost is n/a and not gated, with a warning naming the side that needs prices.

```json
{
  "frontier-model-x":     {"input_per_m": 3.00, "output_per_m": 15.00},
  "llama-70b-awq@onprem": {"gpu_hour_usd": 2.40, "concurrency": 16}
}
```

A price entry has either `input_per_m` + `output_per_m`, or `gpu_hour_usd` + `concurrency`. Values must be finite and ≥ 0; `concurrency` ≥ 1. Anything else exits 2.

> ponytail: self-hosted cost is an amortised estimate (wall-time share of a GPU hour). It ignores idle time and batching differences. Upgrade path: read GPU-seconds from the serving engine's metrics endpoint when a customer needs exact cost.

---

## 9. CLI

```
faultgate compare --baseline B1 B2 [B3 ...] --candidate C1 C2 [C3 ...]
                  [--golden golden.json] [--outcomes outcomes.json] [--policy policy.json]
                  [--budget budget.json] [--prices prices.json]
                  [--check LIST] [--judge SPEC] [--format FMT] [--redact MODE]
                  [--resamples 2000] [--seed 0] [--strict]
                  [--json report.json] [--markdown pr.md] [--audit DIR]
```

- Baseline and candidate each need **≥ 2 runs** (3 recommended, as for bands). Fewer exits 2: one candidate run would hide its run-to-run noise and make every CI too narrow.
- Both sides use the same checks and judge, as `band.build` already enforces.
- Every existing flag keeps its meaning. `--golden`, `--outcomes`, `--policy` apply to both sides.
- `--resamples` ≥ 200; `--seed` any integer.

---

## 10. Output

- **Terminal:** the scorecard (section 1), then regressions (scenarios that succeeded in every baseline run and fail in any candidate run), per-check fire-count changes, warnings.
- **`--json`:**
  ```
  {"verdict", "exit_code", "seed", "resamples", "ci_level", "n",
   "runs": {"baseline", "candidate"},
   "dimensions": {name: {"baseline", "candidate", "delta", "ci", "budget", "gates",
                         "label", "scenarios_needed", "unit", "note"}},
   "safety": {"violations", "runs", "upper_bound_95"},
   "cost_per_solved", "trajectory_similarity", "new_tools",
   "regressions", "missing", "policy_violations", "check_deltas", "warnings",
   "faultgate_version"}
  ```
- **`--markdown`:** the scorecard as a table for a PR comment and job summary, plus the exact reproduce command.
- **`--audit DIR`:** as today (`verdict.json` with every input file's SHA-256, faultgate version, UTC time; `failing_traces.json`; `repro.sh`), plus the seed and resamples. No prompts, answers or tool payloads; reasons masked by `--redact`.

---

## 11. Architecture

One new module, no new dependency.

| Piece | Where | New or reused |
|---|---|---|
| Load and normalise traces | `formats.py`, `trace.py` | reused; `Trace.model` property added |
| Run checks, clean per scenario, measures | `runner.py` (`Report`) | reused; `measures` gains `steps` and `model` |
| Scenario keys, missing scenarios, policy hard block | `band.py` | reused (behaviour unchanged) |
| Dimension values, bootstrap, labels, verdict, budget and prices loading | `compare.py` | **new**, about 250–350 lines |
| Terminal, Markdown, audit writers | `report.py`, `cli.py` | extended with a compare section |

Engineering rules: standard library only; test first (every behaviour lands with a test that fails without it).

---

## 12. Acceptance criteria

The repository has only one GPT and one Qwen candidate run (`examples/gate/`), and compare needs ≥ 2 runs per side, so criteria 2–4 use a seeded synthetic generator, `tests/fixtures/make_compare_runs.py`, which writes OTLP exports with known per-scenario success probabilities, call counts, token counts and latencies.

1. **Real examples, no false alarm.** `--baseline examples/gate/baseline_glm_run1.json examples/gate/baseline_glm_run2.json --candidate` the same two files: verdict SHIP or REVIEW, never BLOCK; every dimension SAME or INCONCLUSIVE.
2. **Same model, no false alarm.** 200 seeded synthetic same-distribution pairs (30 scenarios, 3 runs a side): BLOCK in at most 5%. Report the measured rate.
3. **Finds an injected change.** Synthetic candidates with a known +30% cost, +30% mean latency, +30% calls, or −0.2 correctness: each is labelled WORSE on that dimension and on no other dimension (except that a correctness drop may also lower consistency), in at least 80% of 200 seeds at n = 30, 3 runs a side.
4. **Agrees with the existing gate on a large drop.** A synthetic candidate whose every run would FAIL `check --band` against the synthetic baseline's band gives correctness WORSE and BLOCK.
5. **Hard block.** One policy violation in one candidate run gives BLOCK whatever the other dimensions say.
6. **Reproducible.** Same inputs and seed give byte-identical `--json` output.
7. **Offline.** The test suite passes with networking disabled; `pyproject.toml` dependencies unchanged.
8. **Formats.** Each of the four `examples/formats` exports compared against itself (as two runs a side) gives SAME or INCONCLUSIVE on every dimension, never WORSE.
9. **Bad input.** One run on either side, no shared scenarios, unknown `budget.json` key, negative budget, malformed price entry: each exits 2 with a one-line reason.
10. **Nothing else moves.** All existing tests pass unchanged; `check`, `baseline`, `precheck` output and exit codes are byte-identical on `examples/`.

Criteria 2 and 3 are measured by `scripts/calibrate_compare.py` (minutes, not in the default pytest run); pytest covers each rule with a few seeded cases.

---

## 13. Risks

- **Many INCONCLUSIVE at small n.** 30 scenarios × 3 runs may not separate a 5% cost change. The "scenarios needed" line is the honest answer, not a bug.
- **Traces without timing or tokens.** Some exporters drop them. The dimension is n/a and not gated, with a warning, never silently zero.
- **Self-hosted cost is approximate.** Labelled as an estimate in every output.
- **No real quantization pair yet.** Calibration is model-vs-model. A real FP16-vs-quantized trace set is needed before claiming "catches quantization regressions" in public.
- **Competitor claims unverified.** Observability tools show side-by-side experiment scores. Check Braintrust, LangSmith, Langfuse and Phoenix compare features before claiming "the only noise-aware, multi-dimension, judge-free verdict".

---

## 14. Out of scope for v1

- Running the agent or the model. faultgate reads traces; it never executes anything.
- Ranking more than two sides at once (run compare per pair; Fault-Matrix does many).
- Time to first token, GPU metrics, energy.
- Quality dimensions that need a judge (tone, helpfulness). `--judge` checks still feed correctness, as today.
- A saved baseline file. Compare reads raw runs; add `--save` when re-reading baseline runs is measurably slow.

---

*Grounded in faultgate `origin/main` 0.4.2 (1cdffeb): `band.py` (MEASURES, PASS/FAIL/INCONCLUSIVE, policy hard block, unchanged since 0.4.0), `runner.py` (`Report.measures` keyed by trace id, `clean_by_scenario`, `fired_on`, `outcome` check), `trace.py` (`key`, `steps`, `usage`, `latency_ms`, `cost_usd`; no model property yet), `cli.py`, `report.py`, `action.yml`, `Makefile`, CI. Example outputs are illustrative; acceptance numbers are targets to measure, not results.*
