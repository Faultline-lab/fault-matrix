# Fault-Matrix — full product spec v2 (OSS-first)

**You have five harnesses, five rule sets, five models and five prompts. Which combination should you ship?** Not the one that tops a benchmark: the one that best meets *your* needs, on *your* tasks, at *your* volume, within *your* rules.

| | |
|---|---|
| Status | Public specification |
| Licence | Apache-2.0 |
| Design rule | **Use proven open-source components wherever possible; build only the FAULTLINE layer on top** |
| Depends on | faultgate **0.5.0** (MIT, on PyPI): trace loading, checks, `faultgate compare` |
| Licences checked | GitHub API and PyPI, 2026-11-14 (section 17) |

---

## 1. Summary

**Input:** the options for each part of the stack (harness, model, rules, prompt, serving settings, anything else), facts about each option (where data goes, licence, price), the customer's needs (a demand file), and one command that runs their own agent once.

**Work:**
1. Drop every combination that breaks a need on facts alone. Free, nothing runs.
2. Smoke-test the rest once each.
3. **Search and race:** an open-source searcher (SMAC3 for big grids, our racing for small ones) chooses what to run next; clear losers stop early.
4. **Decide:** our layer applies the customer's musts with confidence, their priorities in order, and their money model.
5. **Confirm:** the winner is re-checked against the current production stack on scenarios the search never saw, with `faultgate compare`.

**Output:** one recommendation with its confidence and saving, the statistically tied alternatives, the trade-off chart, which part of the stack matters most, and why every other combination lost.

```
$ fault-matrix run matrix.json --demand demand.json
expand : 625 configurations · fact filter: 250 left (residency, licence) · smoke: 231 left (19 incompatible)
search : smac · 231 configs · 28 race scenarios × 2 seeds
         4,180 runs (exhaustive would be 12,936) · 5 survivors
decide : 3 meet every must with confidence · leader tied with 1 other on correctness
confirm: winner vs incumbent on 12 held-out scenarios × 3 seeds: SHIP
total  : 4,288 runs · $96.20 · 3 h 41 m

recommend: harness=graph-b model=qwen3-32b-awq rules=v3 prompt=p2
  musts : correctness 0.88 [0.84,0.91] >= 0.85 · p95 4.9 s <= 6 s · residency onprem
  safety: 0 violations in 4,288 runs · 95% upper bound 0.07%
  value : net $41,300/month vs incumbent $39,100 (+$2,200) · cost $1,140/month vs $2,480
  tied with 1 other on your first preference: see dashboard
```
*Illustrative output: the format, not measured numbers.*

---

## 2. The problem

- **The options multiply.** New models every month; several agent frameworks; prompt and rule variants; serving settings. Four parts × five options = 625 stacks; × 40 scenarios × 2 seeds = 50,000 agent runs if tried by hand.
- **"Best" is not one number.** A bank needs zero rule breaks and in-country data before it cares about cost; a startup wants the cheapest stack that is good enough. The same results give different winners.
- **Public benchmarks are not the customer's tasks.**
- **The winner's curse.** The best of hundreds, picked on noisy results, is partly luck. Teams that try a grid by hand ship the luckiest stack.
- **Zero failures seen is not zero risk.** 0 violations in 100 runs still allows a true rate up to 2.9% (one-sided 95%); showing < 0.1% takes about 3,000 clean runs.
- Teams decide today by gut feel, a vendor demo, or a spreadsheet of a few runs.

---

## 3. OSS-first: what we reuse, what we build

This is the core design decision. Every row marked **Reuse** is a maintained, permissively licensed project (section 17).

| Layer | Reuse (OSS) | Build (FAULTLINE layer) |
|---|---|---|
| Trace reading, 5 formats | **faultgate** (MIT) `formats.load` | — |
| Checks, golden, outcomes, policy | **faultgate** (MIT) `checks`, `runner.run` | — |
| Pairwise statistics, scorecards | **faultgate compare** (MIT) | — |
| File schemas and validation | **pydantic** (MIT); JSON Schema export via pydantic | The schema definitions |
| Search space (categorical, conditional, forbidden combos) | **ConfigSpace** (BSD-3) | Mapping matrix.json → ConfigSpace |
| Search for big grids, racing across scenarios | **SMAC3** (BSD-3), ask-and-tell, scenarios as instances | Objective from the demand; must-failure handling |
| Alternative searcher | **Optuna** (MIT), later | Adapter |
| Racing for small grids, with confidence | — | **Our racing** (SMAC3's intensifier compares means, not confidence intervals) |
| Musts with confidence, lexicographic ties, money model | — | **Our decision layer** |
| Zero-violation upper bound | — (one formula) | **Ours** |
| Held-out confirmation | **faultgate compare** | Orchestration |
| Running the customer's agent safely | Python stdlib `subprocess`, `concurrent.futures` | **Our runner** (argv only, cache, resume, process-group kill, cost stop) |
| CLI | **Typer** (MIT) | Commands |
| Local results store | **SQLAlchemy** (MIT) on SQLite | Tables |
| Web server | **FastAPI** (MIT) + **Uvicorn** (BSD-3) | API endpoints |
| Dashboard UI | **React + Vite** (MIT), **shadcn/ui + Tailwind** (MIT), **TanStack Table + Query** (MIT), **Apache ECharts** (Apache-2.0) via **echarts-for-react** (MIT) | Fault-Matrix screens |
| Tracing helper for customers without tracing | **opentelemetry-python** (Apache-2.0) | Thin GenAI span helper |
| Scenario sources | **inspect_ai** (MIT) tasks; **promptfoo** (MIT) configs | Importers |
| Optimizer benchmark (internal only) | **CARP-S** (BSD-3) ideas; **irace** (GPL) run internally, never shipped | Benchmark script on the toy agent |

**UI patterns to copy (ideas, not code):** promptfoo's configs × test-cases grid; optuna-dashboard's Pareto and importance plots; Opik's side-by-side compare drawers; inspect_ai's run drill-down; Evidently's traffic-light scorecards; MLflow's parallel coordinates.

**The FAULTLINE layer is the differentiator:** whole-stack selection under hard constraints, ordered priorities and a money objective; noise-aware elimination with confidence; held-out certification; an honest safety bound; and an auditable record that the chosen stack won under stated error guarantees. No OSS or commercial project we found does this (GitHub check of every candidate repository, 2026-11-13).

---

## 4. Architecture

```
 matrix.json + demand.json + scenarios.json
          │
 ┌────────▼─────────┐   pydantic validation, ConfigSpace space
 │ 1 Constraint     │   fact musts remove options; exclude → forbidden clauses
 └────────┬─────────┘
 ┌────────▼─────────┐   one run per configuration (our runner)
 │ 2 Smoke          │   incompatible configurations dropped
 └────────┬─────────┘
 ┌────────▼─────────┐   searcher plug-in:  racing (ours) │ smac (SMAC3) │ optuna (later)
 │ 3 Search         │   asks "which config on which scenario+seed next"
 └────────┬─────────┘
 ┌────────▼─────────┐   our runner: argv, cache, resume, timeouts, cost stop
 │ 4 Run            │   the CUSTOMER's command runs THEIR agent
 └────────┬─────────┘
 ┌────────▼─────────┐   faultgate: load traces, checks, policy, golden, outcomes
 │ 5 Score          │   → per-run metric rows
 └────────┬─────────┘
 ┌────────▼─────────┐   our decision layer: musts with confidence, safety bound,
 │ 6 Decide         │   lexicographic ties, money model, factor effects
 └────────┬─────────┘
 ┌────────▼─────────┐   faultgate compare: winner vs incumbent, held-out × 3 seeds
 │ 7 Confirm        │
 └────────┬─────────┘
 ┌────────▼─────────┐   results.json + SQLite (local)
 │ 8 Store          │
 └────────┬─────────┘
 ┌────────▼─────────┐   FastAPI + prebuilt React SPA; /api/rank runs step 6 in Python
 │ 9 Dashboard      │   offline
 └──────────────────┘
```

One ranking implementation, in Python, used by the CLI and the local dashboard. Never a second one in JavaScript.

---

## 5. Words we use

| Word | Meaning |
|---|---|
| factor | One part of the stack: `harness`, `model`, `rules`, `prompt`, `quant`, ... any name |
| option | One choice for a factor, with optional facts (residency, licence, vendor, price) |
| configuration | One option per factor. Id = first 16 hex of sha256 over canonical JSON of its option names, their facts and the command template |
| scenario | One task the agent runs on, with a weight from traffic share or business value |
| run | One configuration on one scenario with one seed → one trace |
| incumbent | The configuration in production today (optional, strongly recommended) |
| demand | The customer's needs: musts, ordered preferences, volume, money model |
| searcher | The plug-in that decides what to run next (racing, smac, optuna) |

**Two kinds of rules, never mixed.** The `rules` *factor* is how the agent is told to behave; it varies. The *evaluation policy* (faultgate `policy.json`) is what counts as a violation; it is one file for every configuration. Otherwise configurations would be graded by different exams.

---

## 6. Input files

### matrix.json

```json
{
  "command": ["./run_agent.sh", "--harness", "{harness}", "--model", "{model}", "--rules", "{rules}",
              "--prompt", "{prompt}", "--scenario", "{scenario}", "--seed", "{seed}", "--out", "{out}"],
  "factors": {
    "harness": {"graph-a": {}, "graph-b": {}, "crew": {}, "own": {}, "sdk": {}},
    "model": {
      "qwen3-32b-awq": {"residency": "onprem", "licence": "apache-2.0", "price": {"gpu_hour_usd": 2.40, "concurrency": 16}},
      "frontier-x":    {"residency": "us", "licence": "proprietary", "price": {"input_per_m": 3.00, "output_per_m": 15.00}}
    },
    "rules":  {"v1": {}, "v2": {}, "v3": {}},
    "prompt": {"p1": {}, "p2": {}},
    "quant":  {"fp16": {}, "awq": {}}
  },
  "conditions": [{"factor": "quant", "only_if": {"model": ["qwen3-32b-awq"]}}],
  "exclude":    [{"harness": "crew", "model": "frontier-x"}],
  "incumbent":  {"harness": "own", "model": "frontier-x", "rules": "v1", "prompt": "p1"},
  "scenarios":  "scenarios.json",
  "evaluation": {"policy": "policy.json", "golden": "golden.json", "outcomes": null},
  "search":     {"searcher": "auto", "seed": 0},
  "limits":     {"max_cost_usd": 200, "max_runs": 10000, "parallel": 8, "timeout_s": 300}
}
```

- **Validation:** pydantic models; unknown keys, unknown placeholders, an incumbent or exclude naming unknown factors or options exit 2.
- **Names are a trust boundary:** factor names, option names and scenario ids must match `^[A-Za-z0-9_][A-Za-z0-9._-]{0,63}$` and must not be `.` or `..`. They become argv elements and directory names.
- **ConfigSpace mapping:** each factor → `CategoricalHyperparameter`; `conditions` → `InCondition` (a factor that only applies to some options of another, e.g. quantization only for open-weight models); `exclude` → `ForbiddenAndConjunction` of `ForbiddenEqualsClause`. ConfigSpace then enumerates and samples only legal configurations.
- **scenarios.json:** `[{"id": "refund-0042", "weight": 3}, ...]`, weight > 0, default 1. Trace-to-Fixture or the inspect_ai/promptfoo importers can write it.
- **searcher:** `auto` (racing up to 64 configurations after smoke, smac above), `racing`, `smac`.

### demand.json

```json
{
  "volume_per_month": 50000,
  "must": [
    {"fact": "residency", "in": ["onprem", "india"]},
    {"fact": "licence", "not_in": ["research-only"]},
    {"metric": "violation_rate", "max": 0.001, "confidence": 0.95},
    {"metric": "correctness", "min": 0.85},
    {"metric": "latency_p95_s", "max": 6},
    {"metric": "monthly_cost_usd", "max": 2000}
  ],
  "prefer": [
    {"metric": "net_value_per_month"},
    {"metric": "latency_mean_s", "tie": 0.10}
  ],
  "money": {"value_per_success_usd": 1.00, "cost_per_failure_usd": 0.20, "cost_per_violation_usd": 50.00}
}
```

**Metrics** (all weighted by scenario weight; all from faultgate measures and compare dimensions):

| Metric | Meaning |
|---|---|
| `correctness` | Weighted success rate (faultgate clean: rules + golden + outcomes + policy) |
| `consistency` | Weighted pass^k |
| `violation_rate` | Policy violations per run, with the one-sided upper bound (section 9) |
| `calls_per_run` | Mean tool calls |
| `cost_per_run_usd`, `monthly_cost_usd` | faultgate compare cost sources; monthly = per run × volume |
| `latency_mean_s`, `latency_p95_s` | Run wall time |
| `net_value_per_month` | volume × (value × success − failure cost × failure rate − violation cost × violation rate − cost per run). Only with `money` |

**How needs apply:**
- **Fact musts** remove options before anything runs. An option without the fact fails an `in` rule and passes a `not_in` rule (fail closed).
- **Metric musts** are checked with confidence: *met* when the whole CI is on the right side, *failed* when it is entirely on the wrong side, *unknown* otherwise. Only *met* configurations can be recommended; *unknown* ones show the runs needed.
- **`violation_rate` must** uses the exact one-sided bound, not the bootstrap: met when the upper bound at the stated confidence is ≤ the max. With zero violations this needs n ≥ ln(1 − confidence) / ln(1 − max) runs (≈ 2,995 for 0.1% at 95%); `plan` prints this up front. A must of `"max": 0` is rejected (exit 2) with that explanation: zero risk cannot be shown by testing.
- **Preferences** are lexicographic: rank by the first; configurations within its `tie` of the best are tied; only those are separated by the second. Default tie: 0 for money, 0.02 absolute for rates.
- **Why not weights?** Customers cannot say what 1% of accuracy is worth in latency. They can say what a solved task is worth in money, and what comes first.

---

## 7. The search

1. **Expand** with ConfigSpace (legal configurations only).
2. **Fact filter**, no runs.
3. **Split scenarios:** 30% held out for confirmation (`random.Random(seed)` shuffle, `ceil(0.3 × N)`; N < 10 exits 2). The search never sees them.
4. **Plan and confirm cost:** `fault-matrix plan` prints configurations, worst-case runs, runs needed for the violation must, and (after smoke) a measured cost estimate. `run` asks before the search (`--yes` in CI).
5. **Smoke:** one run per configuration; runner errors mark it incompatible.
6. **Search** with the chosen searcher (section 8) until the budget, the scenario set, or one survivor.
7. **Decide** among configurations measured on every race scenario (section 9).
8. **Confirm:** top configuration vs incumbent on held-out scenarios × 3 seeds with `faultgate compare`. SHIP → recommend. REVIEW → recommend keeping the incumbent, show the candidate as promising, with runs needed. BLOCK → keep the incumbent, with the reason. No incumbent → top vs runner-up; BLOCK there reports "no confident winner". All exit 0; only "no configuration meets the musts" exits 1.

---

## 8. Searchers (plug-in)

One interface: `ask() -> list[(configuration, scenario, seed)]` and `tell(results)`. The runner, scoring and decision layer are the same for every searcher, so the customer always gets the same kind of answer.

### racing (ours; default for small grids)

- Round *i*: every survivor runs on the first nᵢ race scenarios × 2 seeds, nᵢ = 5 × 2^(i−1). The scenario order is the same for every configuration, so comparisons are paired.
- After each round: drop configurations that *failed* a metric must; pick the leader by point estimate on the first preference; drop configurations the leader beats by more than the tie, with confidence: mean − z(1 − αᵣ) × se > tie, se = bootstrap standard error of the paired difference (faultgate compare's bootstrap, 2,000 resamples). A normal quantile, because αᵣ is too small for percentiles.
- **Error budget across the whole race:** αᵣ = 0.05 ÷ (R × (survivors − 1)), R = planned rounds. Repeated looks cannot add up past 5%.
- **Leader bias:** the leader is somewhat lucky. Acceptance criterion 3 measures the false-drop rate; if it is above 5%, switch to non-overlap (drop c only when c's upper bound < leader's lower bound − tie).
- **Budget cut:** if the next round would pass `max_runs` or `max_cost_usd`, keep the better half by point estimate and label the rest *budget-cut*, not *lost*.

### smac (SMAC3 + ConfigSpace; default for big grids)

- `AlgorithmConfigurationFacade` with the ConfigSpace space, race scenarios as **instances**, seeds as SMAC seeds, ask-and-tell so **our runner** executes every trial (SMAC's own Dask runner is not used).
- **Objective:** the first preference (or `net_value_per_month` when money is given), sign-flipped to a cost.
- **Musts during search:** a configuration whose metric must is *failed* with confidence gets the worst observed cost, so SMAC stops proposing near it; fact musts are already removed from the space.
- **Why we still need our layer:** SMAC's intensifier compares mean cost on shared instances against the incumbent. It has no confidence-based elimination, no lexicographic ties, no held-out certification. Its survivors go through our decide and confirm steps unchanged.
- **Installation:** optional extra `fault-matrix[smac]`. SMAC 2.4.1 pulls numpy, scipy, scikit-learn, Dask, emcee and others: fine on a workstation or server, heavy for an air-gapped laptop, so not in the base install.
- *Verify against SMAC 2.4.1 docs before building: the facade name, ask/tell signatures, and how instances and seeds are passed.*

### optuna (later)

TPE or NSGA-II sampler over the same space, for teams already using Optuna. Same adapter shape.

### Choosing the default with evidence

Before `auto` is fixed, benchmark on the toy agent (section 8): racing vs SMAC3 vs random search (and irace, run internally only, never shipped), measuring runs used, true-best found, false drops, and held-out quality. The `auto` threshold (64 configurations) is a placeholder until then.

---

## 9. Decision layer (ours)

- **Metric musts** with the same test and αᵣ during the search, and faultgate compare's percentile CI on the final ranking.
- **Violation bound:** upper = 1 − (1 − confidence)^(1/n) at zero violations; with k > 0 violations use the exact Clopper-Pearson upper bound (one-sided). Shown for every configuration, always.
- **Lexicographic ties** as in section 6.
- **Money model** as in section 6.
- **Factor effects** (indicative): from the first balanced stage, the mean of the first preference per option and the best-to-worst range per factor: "switching the model moves correctness by up to 0.21; the harness by 0.07". No variance shares: exclusions and smoke drops make the grid unbalanced.
- **Re-ranking for a changed demand:** `fault-matrix rank` re-ranks with no new runs among fully measured configurations. Configurations dropped during the search were dropped under the old first preference, so if the first preference or a metric must changed, the result is marked **provisional** and lists configurations to re-race with `run --resume`.

---

## 10. Runner contract (ours)

The customer's command does one run and writes one trace to `{out}`, in any format faultgate reads.

- **Placeholders:** `{<factor>}`, `{scenario}`, `{seed}`, `{out}`, substituted per argv element; `shell=False` always. Also exported as `FM_<FACTOR>`, `FM_SCENARIO`, `FM_SEED`, `FM_OUT`.
- **`{out}`** is always `.fault-matrix/runs/<command-hash>/<config-id>/<scenario>/<seed>.json` under the matrix file's directory, created by the runner, never from input. `<command-hash>` hashes the resolved command template and executor, so another command never reuses these results; folders without it (older caches) are not reused.
- **Exit 0** = the run finished (success or failure is faultgate's call). Otherwise error class `TIMEOUT`, `NON_ZERO_EXIT`, `NO_TRACE` or `BAD_TRACE`. Last 2,000 bytes of stderr kept in the local log only.
- **Incompatible:** more than 20% runner errors for a configuration.
- **Timeout:** each run in its own session; kill the process group (SIGTERM, SIGKILL after 5 s).
- **Cache and resume:** a run whose trace exists and loads is never repeated; a half-written trace is `BAD_TRACE` and re-run. `TIMEOUT` and `NON_ZERO_EXIT` are retried on resume; `NO_TRACE` and `BAD_TRACE` stay cached.
- **Parallel:** `concurrent.futures`, up to `limits.parallel`. Rate limits are the customer harness's job.
- **Cost stop:** after each batch add measured cost; stop before a batch that would pass `max_cost_usd`, exit 3 with a provisional answer.
- **Toy agent:** `examples/toy/toy_agent.py` (subprocess) and `fault_matrix.toy.simulate(options, scenario, seed)` (in-process, for calibration): success, calls, tokens, cost and latency are fixed functions of the configuration plus seeded noise; one combination deliberately exits non-zero.
- **Tracing helper** (`fault_matrix.trace`, on opentelemetry-python): a few lines for customers whose agent emits no traces yet, writing GenAI-convention spans to `{out}`.

---

## 11. Outputs

- **Recommendation:** configuration, musts with CIs, safety bound, first preference vs incumbent, confirmation verdict.
- **Leaderboard:** survivors ranked, tie groups, must status (met / unknown / failed).
- **Trade-off chart:** two metrics the customer picks (default correctness vs monthly cost), Pareto front highlighted, incumbent marked.
- **Factor effects** (section 9).
- **Search log:** where each configuration stopped and why: fact must, incompatible, failed must, lost to leader (with the CI), budget-cut, never proposed (smac).
- **Per configuration:** the faultgate compare scorecard against the incumbent, failed scenarios, checks that fired.
- **`results.json`** (pydantic schema, versioned): everything above plus per-run metric rows. The dashboard reads only this.
- **Exit codes:** 0 recommendation made (or incumbent kept), 1 no configuration meets the musts, 2 bad input, 3 stopped at a budget limit with a provisional answer.

---

## 12. CLI (Typer)

```
fault-matrix plan   matrix.json --demand demand.json [--json PATH]   # counts, runs needed, cost estimate; runs nothing
fault-matrix run    matrix.json --demand demand.json [--resume] [--yes] [--searcher racing|smac|auto]
fault-matrix rank   results.json --demand demand.json                # re-rank, no runs
fault-matrix serve  results.json [--port 8765]                       # local dashboard on 127.0.0.1
fault-matrix import inspect|promptfoo SOURCE --out scenarios.json    # scenario importers
fault-matrix bench  --grid toy --seeds 50                            # searcher benchmark (internal)
```

---

## 13. Local dashboard

- **Server:** FastAPI + Uvicorn on 127.0.0.1, serving a **prebuilt React SPA shipped inside the wheel**. The customer needs no Node.js; everything works offline. This is the inspect_ai and optuna-dashboard pattern.
- **Frontend:** React + Vite + TypeScript, Tailwind + shadcn/ui, TanStack Query for API state, TanStack Table (virtualized) for the leaderboard with tie groups, Apache ECharts for the Pareto scatter, factor effects and the race chart.
- **API:** `GET /api/results`, `GET /api/config/{id}`, `POST /api/rank` (body: a demand; runs the Python decision layer), `GET /api/search-log`. Read-only on the results file; cannot start runs.
- **Views:** Recommendation · Leaderboard · Trade-offs · Factor effects · Search log · Configuration detail · What-if (edit musts, preferences, money, volume → `/api/rank`).
- **Assets vendored**, no CDN.

---

## 14. Adapters

- **inspect_ai** (MIT, 0.3.289 on PyPI): import an inspect task's samples as `scenarios.json`; a runner template that runs one sample per call. *Verify how inspect_ai logs map to traces faultgate reads before promising direct log import.*
- **promptfoo** (MIT): import a promptfoo config's providers and prompts as factors and its tests as scenarios.
- **OpenTelemetry helper** (section 10).

---

## 15. Security and privacy

- Runner: argv only, names validated, `{out}` built by us, process-group kill, stderr kept local.
- Scoring is faultgate: local; redaction on by default for anything printed.
- Local dashboard binds 127.0.0.1 only.

---

## 16. Acceptance criteria

Measured on the toy agent (625 configurations, 40 scenarios, 200 seeds) unless stated. Statistical criteria use `simulate()` in-process; criterion 8 tests the real subprocess runner.

1. **Finds the best:** the recommendation is the true best under the demand, or truly tied with it on the first preference, in ≥ 90% of seeds (each searcher).
2. **Cheaper than trying everything:** median runs ≤ 40% of exhaustive (all configurations × race scenarios × 2 seeds).
3. **Never drops the best by luck:** the true best is eliminated in ≤ 5% of seeds.
4. **Respects musts:** a configuration breaking a fact must never runs; one whose true value breaks a metric must (correctness floor, p95 ceiling, cost cap) is recommended in ≤ 5% of seeds, each tested.
5. **Honest safety:** with a true violation rate of 0.5% and a must of ≤ 0.1% at 95%, the configuration is never recommended; with zero violations, the bound printed equals 1 − 0.05^(1/n) to 4 places; `"max": 0` exits 2.
6. **No overclaiming:** when the best configuration truly equals the incumbent, the output says keep the incumbent or REVIEW, never SHIP with a gain, in ≥ 90% of seeds.
7. **Re-rank matches exhaustive** among fully measured configurations; a changed first preference marks the result provisional.
8. **Runner:** crash, timeout (no surviving grandchild), missing trace, half-written trace re-run, > 20% errors, kill and resume (nothing reruns), injection names (`-rf`, `../x`, `a/b`, `..`) exit 2 before any process starts, cost stop exits 3 within one batch.
9. **Offline:** the package and dashboard work with networking disabled; no CDN requests.
10. **Licences:** a CI step lists every shipped dependency's licence; none is GPL, AGPL, LGPL or ELv2.
11. **SMAC parity:** with `--searcher smac`, criteria 1, 3, 4 and 6 hold (the decide and confirm layers are shared).

---

## 17. Dependencies and licences (checked 2026-11-14)

| Component | Licence | Stars | Last push | Use |
|---|---|---|---|---|
| faultgate | MIT | — | 2026-11-13 (0.5.0) | Core: traces, checks, compare |
| pydantic/pydantic | MIT | 29.5k | 2026-11-14 | Schemas |
| automl/ConfigSpace | BSD-3 (licence file; GitHub shows NOASSERTION) | 227 | 2026-11-05 | Search space |
| automl/SMAC3 | BSD-3 (licence file) | 1.3k | 2026-11-12 | `[smac]` searcher |
| optuna/optuna | MIT | 15.0k | 2026-11-13 | Later searcher |
| fastapi/typer | MIT | 20.4k | 2026-11-11 | CLI |
| fastapi/fastapi | MIT | 104.7k | 2026-11-13 | API |
| Kludex/uvicorn | BSD-3 | 11.1k | 2026-11-01 | Server |
| sqlalchemy/sqlalchemy | MIT | 12.3k | 2026-11-11 | Store |
| open-telemetry/opentelemetry-python | Apache-2.0 | 2.7k | 2026-11-13 | Tracing helper |
| vitejs/vite | MIT | 83.9k | 2026-11-13 | Frontend build |
| React | MIT | — | active | UI |
| shadcn-ui/ui | MIT | 128.1k | 2026-11-13 | Components |
| TanStack/table, TanStack/query | MIT | 28.6k / 50.6k | 2026-11 | Tables, API state |
| apache/echarts, hustcc/echarts-for-react | Apache-2.0, MIT | 67.7k / 5.0k | 2026-10/11 | Charts |
| UKGovernmentBEIS/inspect_ai | MIT | 3.2k | 2026-11-14 | Importer |
| promptfoo/promptfoo | MIT | 27.2k | 2026-11-14 | Importer, UI ideas |
| automl/CARP-S | BSD-3 (licence file) | 23 | 2026-09-22 | Benchmark ideas (internal) |

**Rejected or restricted:** irace (GPL: internal benchmark only, never shipped), Arize Phoenix (Elastic License 2.0), Grafana (AGPL-3.0), pynisher (MIT but last push 2023-12: the runner uses stdlib), DuckDB-WASM what-if (would duplicate the ranking in JavaScript), Ray Tune (cluster execution not needed: the customer's runner executes), Nevergrad, MABWiser, Vowpal Wabbit (different problem).

**Compliance:** ship a `THIRD_PARTY_NOTICES` file (Apache-2.0 NOTICE requirements, BSD attribution). Fault-Matrix is Apache-2.0; all shipped dependencies are permissive.

---

## 18. Risks

- **Compute cost.** Even with racing or SMAC3, a 625-configuration grid on a frontier model costs real money. Mitigation: fact filter, plan, cost stop, measured estimate after smoke.
- **Scenarios that do not look like production.** The answer is only as good as the scenario set and weights. Mitigation: Trace-to-Fixture and importers from real traces.
- **SMAC3 weight and API drift.** Heavy dependencies, API changes between 2.x versions. Mitigation: optional extra, pinned range, adapter tests.
- **Safety musts need many runs.** "≤ 0.1% at 95%" needs about 3,000 clean runs per configuration. Mitigation: `plan` shows it before anything runs; apply it to the finalists only, not to every configuration in the search.
- **Interactions between factors.** The search tests whole configurations, so it handles them; the factor-effects view may mislead and is labelled indicative.
- **Integration effort.** The customer writes the runner command. Mitigation: examples for common frameworks and the tracing helper.
- **Competitor claims unverified.** Hands-on check of promptfoo, Braintrust, LangSmith, Langfuse and Opik comparison features before any "only" claim in public.

---

## 19. Out of scope

- Running agents on Faultline servers, or holding customer keys. Never.
- Generating options (writing prompts or rules). The customer brings options; Fault-Matrix chooses.
- Per-query routing at runtime.
- Judge-based quality dimensions (faultgate `--judge` checks still feed correctness).

---

*Sources: faultgate 0.5.0 (`origin/main` 9a0fb4c, verified 2026-11-14: 409 tests pass); GitHub API and PyPI licence checks of 2026-11-14. Example outputs are illustrative; acceptance numbers are targets to measure, not results.*
