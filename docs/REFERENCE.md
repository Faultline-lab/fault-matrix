# Fault-Matrix technical reference

This document covers the JSON input schemas, runner contract, statistical bounds, search algorithms, `results.json` format, CLI flags, dashboard API, and exit codes. For first-time setup with `faultmatrix.yaml`, see [the Windows setup guide](SETUP.md).

Fault-Matrix is licensed under the [Apache License 2.0](../LICENSE). Contributions use the same licence; see [CONTRIBUTING.md](../CONTRIBUTING.md).

## What Fault-Matrix does

- Reads and validates `matrix.json`, `scenarios.json`, and `demand.json` before any process starts.
- Applies fact musts from `demand.json` to eliminate invalid options for free, then applies `exclude` rules.
- Builds the remaining configuration space with ConfigSpace and assigns each configuration a stable ID.
- Splits scenarios into a race set and a held-out set with a seeded shuffle.
- Runs your agent through a safe subprocess runner: argv only, no shell, per-run environment variables, timeout with process-tree cleanup, cache and resume, parallel batches, cost stop, and run stop.
- Isolates every run in its own Windows Job Object with kill-on-close.
- `fault-matrix plan` prints space counts and required clean runs without running agent processes.
- `fault-matrix run --stage smoke` runs each surviving configuration once to detect incompatibilities.
- `fault-matrix run` executes the full search: planning, smoke test, interactive cost confirmation, racing or SMAC search, decision ranking, held-out confirmation with faultgate compare, and atomic results export.
- `fault-matrix rank` re-ranks results against a new demand without launching new runs.
- `fault-matrix bench` benchmarks racing, SMAC3, and random searchers in-process on synthetic grids.
- `fault-matrix serve` starts the local dashboard backend on 127.0.0.1.
- `fault-matrix export-openapi` exports the OpenAPI JSON schema contract.
- `fault-matrix-toy-agent` provides a deterministic test agent for examples and calibration.

## Install on Windows

Tested on Windows 11 with Python 3.13.15 and 3.11.9.

From the project root:

For Python 3.13 (primary):
```bat
py -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
```

For Python 3.11 (the 3.11 venv is `.venv311`):
```bat
py -3.11 -m venv .venv311
.venv311\Scripts\activate
pip install -e ".[dev]"
```

To include the optional SMAC3 extra:
```bat
pip install -e ".[dev,smac]"
```

`fault-matrix` and `fault-matrix-toy-agent` are installed into the virtualenv. Run them with the virtualenv active, or from the virtualenv Scripts directory (`.venv\Scripts\` or `.venv311\Scripts\`).

## The three input files

All JSON is read as UTF-8. Unknown keys, duplicate keys, and malformed JSON are errors. Paths inside a file are relative to `matrix.json`'s folder.

### matrix.json

Example, shortened from `examples\toy\matrix.json`:

```json
{
  "command": [
    "fault-matrix-toy-agent",
    "--harness", "{harness}",
    "--model", "{model}",
    "--rules", "{rules}",
    "--prompt", "{prompt}",
    "--scenario", "{scenario}",
    "--seed", "{seed}",
    "--out", "{out}"
  ],
  "factors": {
    "harness": { "crew": {}, "legacy": {}, "own": {} },
    "model": {
      "m-eu": { "residency": "eu" },
      "m-local-a": { "residency": "onprem" },
      "m-us-1": { "residency": "us" }
    },
    "rules": { "v1": {}, "v3": {} },
    "prompt": { "p1": {}, "p2": {} }
  },
  "exclude": [ { "harness": "crew", "model": "m-eu" } ],
  "incumbent": { "harness": "own", "model": "m-local-a", "rules": "v1", "prompt": "p1" },
  "scenarios": "scenarios.json",
  "evaluation": { "policy": "policy.json" },
  "search": { "searcher": "auto", "seed": 0 },
  "limits": { "parallel": 8, "timeout_s": 60, "max_cost_usd": 50 }
}
```

| Key | Meaning, default and limits |
|---|---|
| `command` | Required, non-empty list of strings. The argv template for one agent run. Never a shell command. |
| `factors` | Required, at least one factor with at least one option. Each option maps to a free-form facts object. |
| `exclude` | Optional, default `[]`. List of partial configurations to forbid; each entry must be non-empty and name known factors and options. |
| `incumbent` | Optional, default none. One full configuration. It must name every factor exactly once with a known option. It is reported, never silently dropped. |
| `scenarios` | Required. Path to the scenarios file, relative to `matrix.json`'s folder. |
| `evaluation` | Optional, default none. Object mapping `policy`, `golden`, `outcomes` to relative path strings or null. Loaded through faultgate's public API to score runs. |
| `search` | Optional. `searcher` is `racing`, `smac` or `auto` (default `auto`, which runs racing when no threshold is set); `seed` is an integer (default `0`). |
| `search.seed` | Default `0`. Seeds the scenario shuffle, racing bootstrap draws, and held-out confirmation. |
| `limits` | Optional. `parallel` 1..64 (default 4); `timeout_s` > 0 (default 300); `max_cost_usd` > 0 or null (default null); `max_runs` >= 1 or null (default null). |
| `limits.parallel` | Maximum number of runs in one batch. |
| `limits.timeout_s` | Seconds one run may take before it is killed. |
| `limits.max_cost_usd` | Stop before a batch or round that would pass this spend. |
| `limits.max_runs` | Stop before a batch or round that would pass this number of new runs. |

`conditions` is rejected: "conditions are not supported in M1".

### scenarios.json

Example, three of the real 40 entries:

```json
[
  { "id": "refund-01", "weight": 1 },
  { "id": "refund-02", "weight": 2 },
  { "id": "billing-20", "weight": 3 }
]
```

| Key | Meaning, default and limits |
|---|---|
| top level | Required JSON list. At least 10 scenarios; fewer exits 2. |
| `id` | Required string that passes the name rules below. Unique case-insensitively. |
| `weight` | Optional, default 1, must be > 0. Used as scenario weights in weighted means and bootstrap statistics. |

Held-out is the first `ceil(0.3 * N)` ids after a seeded shuffle of the sorted ids; the rest are the race set.

### demand.json

Example from `examples\toy\demand-safety.json`:

```json
{
  "volume_per_month": 50000,
  "must": [
    { "fact": "residency", "in": ["onprem", "eu"] },
    { "metric": "violation_rate", "max": 0.001, "confidence": 0.95 },
    { "metric": "correctness", "min": 0.85 }
  ],
  "prefer": [
    { "metric": "net_value_per_month" },
    { "metric": "latency_mean_s", "tie": 0.1 }
  ],
  "money": {
    "value_per_success_usd": 1.0,
    "cost_per_failure_usd": 0.2,
    "cost_per_violation_usd": 50.0
  }
}
```

| Key | Meaning, default and limits |
|---|---|
| `volume_per_month` | Required, > 0. Monthly volume used to compute monthly costs and net value. |
| `must` | Optional, default `[]`. Fact musts and metric musts. |
| fact must `fact` | Required fact name, e.g. `residency`. |
| fact must `in` / `not_in` | Exactly one list. `in`: an option without the fact key breaks the rule. `not_in`: an option without the fact key passes. |
| metric must `metric` | Required. One of `correctness`, `consistency`, `violation_rate`, `calls_per_run`, `cost_per_run_usd`, `monthly_cost_usd`, `latency_mean_s`, `latency_p95_s`, `net_value_per_month`. |
| metric must `min` / `max` | At least one number. |
| metric must `confidence` | Optional number; required for `violation_rate`, with 0 < confidence < 1. |
| `violation_rate` | `max` is required and must be strictly between 0 and 1. `"max": 0` exits 2 with "zero risk cannot be shown by testing". |
| `prefer` | Optional, default `[]`. List of `metric` plus optional `tie` >= 0 for lexicographic ranking. |
| `money` | Optional, default none. All three fields are required when present and each must be >= 0. Required for `net_value_per_month`. |

For a `violation_rate` must, `plan` prints the clean runs needed: `ceil(ln(1 - confidence) / ln(1 - max))`. For max 0.001 at 0.95 confidence that is 2995.

## Names and paths

Factor names, option names, and scenario ids must match `^[A-Za-z0-9_][A-Za-z0-9._-]{0,63}$` and must not be `.` or `..`, must not end with `.`, and must not be a Windows reserved device name (CON, PRN, AUX, NUL, COM1..COM9, LPT1..LPT9), compared case-insensitively and also with any extension: `con.json` and `nul.zip` are reserved. Factor names are also rejected if they are `scenario`, `seed` or `out` (case-insensitive), and factor names must be unique case-insensitively because they become `FM_<FACTOR>` env vars.

Scenario ids must be unique case-insensitively, because they become folder names and Windows folders are case-insensitive. `Refund-1` and `refund-1` is an error that names both ids.

The runner builds every output path inside `.fault-matrix\runs\`. If any `{out}` path would be longer than 250 characters, the command exits 2 before running anything and says to move the project to a shorter path.

## Runner contract

One agent run is one process started with `subprocess.Popen(argv_list, shell=False)`. The command template is split per element before substitution, each placeholder becomes part of exactly one argv element, and a value like `-rf`, `a b` or `..\x` is never re-split and never reaches a shell.

Placeholders, substituted in every argv element:

| Placeholder | Value |
|---|---|
| `{<factor>}` | The option name for that factor in this configuration. |
| `{scenario}` | The scenario id for this run. |
| `{seed}` | The integer seed as text. |
| `{out}` | The trace path built by the runner: `<matrix folder>\.fault-matrix\runs\<command-hash>\<config-id>\<scenario>\<seed>.json`. `<command-hash>` is a short hash of the resolved agent command template and executor, so a different command (for example one with `--offline`) never reuses these results. Never taken from input. |

Any other placeholder in `command` exits 2.

Environment for every run, in addition to the parent environment:

| Variable | Value |
|---|---|
| `FM_<FACTOR>` | The option for that factor, factor name upper-cased, e.g. `FM_HARNESS=own`. |
| `FM_SCENARIO` | The scenario id. |
| `FM_SEED` | The integer seed. |
| `FM_OUT` | The same path as `{out}`. |

The process gets no stdin, its stdout is discarded, and its stderr is captured.

Exit 0 of the agent is not enough. A run is OK only when the process exits 0 and `{out}` is a non-empty file that `faultgate.formats.load` reads into at least one trace. Otherwise the run has one error class:

| Error class | Meaning |
|---|---|
| `TIMEOUT` | The run passed `timeout_s` and was killed. |
| `NON_ZERO_EXIT` | The process exited with a non-zero code. |
| `NO_TRACE` | Exit 0, but no `{out}` file or an empty file. |
| `BAD_TRACE` | `{out}` exists but faultgate cannot read it or it has zero traces. |

On Windows each run starts with `CREATE_NEW_PROCESS_GROUP`. On timeout the runner collects the process and all its children with psutil before terminating them, terminates them, waits up to 5 seconds, then kills survivors. Reporting a timeout can take up to about 10 seconds beyond `timeout_s`.

The last 2000 bytes of stderr are written, UTF-8 with replacement, to `<out without .json>.stderr.txt`, for example `...\0.stderr.txt`. Stderr is never printed to the console.

Cache and resume: `{out}` is the cache. If it exists and faultgate reads it, the run is not started again; it is reported as cached, costs what the trace says, and its spend counts toward the cost limit. Before a process starts, any old `{out}` is deleted. On any error the trace file is deleted, so a failed run never leaves a trusted trace, and the error class is written to `<out without .json>.error.json`. `NO_TRACE` and `BAD_TRACE` are served from cache and are not run again; to retry them, delete their folder under `.fault-matrix\runs`. `TIMEOUT` and `NON_ZERO_EXIT` are retried on every resume, so a transport or budget outage can clear on its own. A cached trace that no longer loads (truncated or half-written) is re-run. A cache written before the command hash was added (its folders sit directly under `runs\<config-id>`) is not reused. Run counts (`runs_started`, `runs_cached`, `runs_race`, `runs_confirm`) count unique runs and exclude repeated cached reads of the same trace within or across stages.

Parallelism: new runs go to a `ThreadPoolExecutor` in batches of at most `limits.parallel`.

Cost stop: before each batch, if `max_runs` is set and `runs started + batch size > max_runs`, the run stops with `max_runs`. If `max_cost_usd` is set and `spent + mean cost per new run * batch size > max_cost_usd`, it stops with `max_cost_usd`. Spend includes cached runs, so resuming after a stop cannot spend the budget again. The mean is over every run so far, cached and new; a missing cost counts as 0 and prints one warning. Only when nothing is cached and nothing has run yet is there no estimate, so that first batch runs. A stop exits 3 and reports what ran and what it cost.

`command[0]` must be found on `PATH`; otherwise the command exits 2 before anything runs.

## Process isolation (Windows Job Object)

Every run gets its own Windows Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`. A process in the job cannot break away. When the job handle closes, every process still in the job dies. That is how leftover background servers are cleaned up.

On timeout the runner calls `TerminateJobObject` and then waits for the process. The job handle is closed after `{out}` has been read, so anything the run left behind dies at that point, after a normal exit too.

If fault-matrix itself is killed, Windows closes its handles. Each open job then ends its run.

When a job cannot be created, or the process cannot be assigned to it, the runner falls back to the psutil process-tree kill. It prints one warning per invocation, not one per run.

There is a known start-up window. Between `Popen` returning and the assignment call, a new process could start a child that is outside the job. It lasts microseconds. A suspended start would close the window, but `Popen` does not support it cleanly. The psutil fallback still covers a child whose parent is alive.

Implemented using standard library `ctypes` against `kernel32`. Tested on Windows 11 with Python 3.13.15 and 3.11.9.

## The full run flow

Running `fault-matrix run MATRIX --demand DEMAND` executes the complete search flow:

1. **Plan**: Loads and validates input files, builds the configuration grid, eliminates invalid configurations via fact musts and excludes, and partitions scenarios into race and held-out sets.
2. **Smoke**: Runs every surviving configuration once on the first race scenario with seed 0. Any configuration failing with a runner error is marked incompatible and dropped.
3. **Cost confirmation**: Computes the mean cost per run from smoke data and projects the worst-case race cost. Prompts `"continue? [y/N]"`. In non-interactive environments, `--yes` is required; otherwise `run` exits with code 2 ("add --yes to run without a prompt").
4. **Search (Race or SMAC)**: Surviving configurations are evaluated across race scenarios x seeds 0 and 1. In racing mode, configurations are tested across successive rounds with statistical elimination. In SMAC mode, SMAC proposes trials evaluated through the runner, updates its surrogate model, and selects top finalists that complete full race measurements.
5. **Decide**: Evaluates survivors measured on every race scenario x seeds 0 and 1. Judges metric musts using bootstrap intervals at level `1 - 0.05/m`. Ranks configurations lexicographically using preferences. The top-ranked configuration meeting all musts becomes the candidate.
6. **Held-out confirmation**: Evaluates the candidate against the baseline (incumbent if present, else runner-up) on held-out scenarios x seeds 0, 1, 2. Calls `faultgate.compare.compare` to produce a confirmation verdict.
7. **Results**: Writes `.fault-matrix\results.json` atomically and prints the recommendation, confirmation verdict, leaderboard top 10, factor effects, and execution counts.

Re-running `fault-matrix run` continues from the cache automatically. Already completed runs are loaded from `.fault-matrix\runs` without repeating work.

The `--searcher` flag accepts `racing`, `auto` or `smac`; `auto` follows the benchmark rule. Passing `smac` without the extra exits with code 2.

## Metrics and directions

Fault-Matrix evaluates 9 metrics across non-error runs:

| Metric | Direction | Formula / Definition | Unit / Values |
|---|---|---|---|
| `correctness` | Higher is better | Scenario-weighted mean of per-scenario success rates over non-error runs. A run succeeds when no faultgate check fires. | Rate in [0, 1] |
| `consistency` | Higher is better | Scenario-weighted mean of per-scenario pass^k with the unbiased estimator C(c,k)/C(r,k), where k is the minimum runs per scenario. | Rate in [0, 1] |
| `violation_rate` | Lower is better | Scenario-weighted mean of per-scenario policy violation rates over non-error runs. A run violates when a faultgate policy check fires. | Rate in [0, 1] |
| `calls_per_run` | Lower is better | Scenario-weighted mean of tool-call step counts over non-error runs. | Calls count |
| `cost_per_run_usd` | Lower is better | Scenario-weighted mean of trace cost (`cost_usd`) in USD over non-error runs. | USD |
| `monthly_cost_usd` | Lower is better | `cost_per_run_usd * volume_per_month`. | USD / month |
| `latency_mean_s` | Lower is better | Scenario-weighted mean of run latency in seconds over non-error runs. | Seconds |
| `latency_p95_s` | Lower is better | Pooled 95th percentile of latency over all non-error runs. A max T must is judged as bad-event rate (latency > T) <= 0.05 with an exact bound; leaderboard interval is null. | Seconds |
| `net_value_per_month` | Higher is better | `volume * (value_per_success * correctness - cost_per_failure * (1 - correctness) - cost_per_violation * violation_rate - cost_per_run_usd)`. Requires `money` in demand. | USD / month |

Unknown cost is unknown, never zero. If any non-error run of a configuration lacks cost data, cost-based metrics (`cost_per_run_usd`, `monthly_cost_usd`, `net_value_per_month`) are unknown (None) for that configuration. A configuration with unknown cost never wins a cost-based preference, and cost musts on it remain unknown.

## How musts are judged

Each metric must is evaluated as `met`, `failed`, or `unknown`:

- **Threshold rules**:
  - `min`: `met` if the lower interval bound >= min; `failed` if the upper bound < min; otherwise `unknown`.
  - `max`: `met` if the upper interval bound <= max; `failed` if the lower bound > max; otherwise `unknown`.
  - When both `min` and `max` are set, both conditions must be met for status `met`; if either fails, status is `failed`.
- **Intervals**:
  - During racing: `point +- z(1 - alpha_r) * se`, where `se = max(se_boot, se_floor)` uses a standard-error floor from pseudo-counts (one pseudo-success, one pseudo-failure, one pseudo-violation: `p_s = (k+1)/(n+2)`, `p_v = (j+1)/(n+2)`) on pooled runs to prevent zero-variance collapse when a round shows zero failures or zero violations.
  - Final leaderboard: bootstrap percentile interval at confidence level `1 - 0.05/m`, where `m` is the number of metric musts (at least 1). For `correctness` and `consistency`, the interval is widened to at least the two-sided Wilson score interval at the same level (`1 - 0.05/m`), because a binomial proportion from few runs (e.g. 56/56 successes) has no honest bootstrap lower bound.
  - `latency_p95_s`: a max T must is judged as bad-event rate (latency_s > T) <= 0.05 using exact scenario-aware bounds (no point estimate). On the leaderboard, the latency_p95_s interval remains null.
- **violation_rate musts**:
  - Judged by exact one-sided Clopper-Pearson confidence bounds at the stated `confidence` level. Never uses bootstrap.
  - `met` if the Clopper-Pearson upper bound <= max.
  - `failed` if the Clopper-Pearson lower bound > max.
  - Otherwise `unknown`. Always reports clean runs still needed.
- **Why a safety must needs thousands of clean runs**:
  Zero observed violations in a small sample does not prove low risk. The upper confidence bound drops below `max` only after sufficient evidence. For `max: 0.001` (0.1% violation rate) at `confidence: 0.95`, `ceil(ln(1 - 0.95) / ln(1 - 0.001)) = 2995` clean runs with zero violations are required.
- **Zero risk is rejected**: `"max": 0` exits 2 with "zero risk cannot be shown by testing: max violation_rate must be > 0".
- **Candidate eligibility**: Only configurations where every metric must is `met` can be recommended.
- **UNDECIDED outcome**: When no configuration has all musts met and at least one must remains `unknown`, the search outcome is `UNDECIDED`. It keeps the incumbent (or gives no recommendation if none exists) and prints the runs needed (exact for rate needs in the deciding scope, estimated for other metrics).

## Honest plan and bounds

Fault-Matrix provides exact, scenario-aware statistical bounds for rate needs, distinguishing between run-to-run noise on your benchmark and generalization to unseen tasks.

### The two scopes

Every rate bound is evaluated and reported in two distinct scopes:

- **`scenario_set` (label: "on your scenario set")**: Pools runs across your scenario set. It measures run-to-run noise (stochasticity and seed variation) on the exact benchmark scenarios provided.
  - *Example*: Testing an agent on your 28 benchmark scenarios across seeds 0 and 1. An upper bound of 0.05 on your scenario set means that across repeated runs on these specific 28 scenarios, the bad-event rate is at most 5%.
- **`population` (label: "on tasks like these")**: Treats each scenario as one sampling unit to generalize to the wider distribution of similar tasks. It measures scenario-to-scenario difficulty variation.
  - *Example*: Evaluating how the agent will perform on new, unseen customer tasks drawn from the same task distribution. An upper bound of 0.08 on tasks like these means that across tasks drawn from this distribution, the expected bad-event rate is at most 8%.

Both scopes are always computed and reported; every printed or stored rate bound carries its scope label so its claim is unambiguous.

### Why runs inside a scenario are not independent

Runs within a scenario share that scenario's specific inputs, instructions, and edge cases:

- One hard scenario fails repeatedly across seeds, while an easy scenario succeeds every time.
- Runs within a scenario are strongly positively correlated, not independent samples.
- Naive pooling creates an illusion of sample size: 300 scenarios x 10 runs looks like 3,000 samples, but carries the evidence of far fewer independent units (closer to 300).
- In simulation (300 scenarios x 10 runs, 0.4% of scenarios violate 50% of the time, true violation rate 0.002, limit 0.001), a naive run-level bound certifies safety in ~30% of trials (a false safety claim), whereas the scenario-level bound correctly certifies in 0%.
- Adding seeds reduces only run-to-run noise "on your scenario set"; only adding scenarios provides evidence for "on tasks like these".

### Rate needs and the p95 rule

Rate needs are evaluated as bad-event rate <= limit with exact bounds:

- `correctness` with `min c`: bad event is failure (1 - success), limit = 1 - c.
- `violation_rate` with `max v`: bad event is policy violation, limit = v, significance alpha = 1 - confidence.
- `latency_p95_s` with `max T`: bad event is a run with latency_s > T, limit = 0.05. The requirement p95 <= T means that at most 5% of runs exceed T; it is judged with an exact bound, with no point estimate.
- Significance levels: for `violation_rate`, alpha = 1 - confidence; for `correctness` and `latency_p95_s`, one-sided alpha = 0.05 / m, where m is the number of metric musts.
- Leaderboard intervals remain on the metric scale: `correctness` interval is [1 - U, 1 - L] of the bad-event bound in the deciding scope; `latency_p95_s` interval remains null. The exact bad-event bounds live in `MustResult.bounds`.

### The "scope" demand key

In `demand.json`, metric musts for the three rate-need forms (`correctness` min, `violation_rate` max, `latency_p95_s` max) accept an optional `"scope"` key:

- `"scope": "scenario_set"` (default): the bound "on your scenario set" determines the must status (`met`, `failed`, `unknown`).
- `"scope": "population"`: the bound "on tasks like these" determines status.

Any other value for `"scope"`, or using `"scope"` on any other metric form, causes validation to fail with exit code 2 and a single error line to stderr. Both scopes are always computed and reported regardless of which scope decides.

### Exact bounds: Clopper-Pearson and Hoeffding-Bentkus

- In scope `scenario_set`, runs are pooled over the common count m = min count over scenarios with >= 1 non-error run (using the m lowest seeds). The bound is exact one-sided Clopper-Pearson with k = bad runs, n = N * m.
- In scope `population`, each scenario s has bad-event share x_s (bad runs / non-error runs). If every x_s is in {0, 1}, exact Clopper-Pearson is used (k = number of failing scenarios, n = N).
- When scenarios have fractional defect rates (e.g. 1 failure in 2 seeds, x_s = 0.5), the Hoeffding-Bentkus (HB) inequality is used (Learn then Test arXiv:2110.01052; Bates et al. arXiv:2101.02703). The Hoeffding-Bentkus bound is conservative for fractional per-scenario rates, guaranteeing valid coverage (miss rate <= alpha).
- A scenario with only runner error runs is excluded from N with a warning.

### Scenario weights and the weight factor

When scenarios have unequal weights, the bounds are scaled:

- Weight factors: `factor_up = N * max(w) / sum(w)` and `factor_low = N * min(w) / sum(w)` over used scenarios.
- Adjusted bounds: `upper = min(1.0, factor_up * U)` and `lower = factor_low * L`.
- Equal weights give factors of exactly 1.0.
- Skewed weights concentrate evidence in fewer scenarios, widening the bound. The factor is printed whenever factor_up > 1.0.

### What plan prints and sample sizing

`fault-matrix plan` runs without executing agent processes (< 3 s) and produces deterministic ASCII output. For each rate need, it analyzes the race set and held-out set under the deciding scope:

- `zero-failure need`: minimum clean observations with zero defects: `n0 = ceil(ln(alpha) / ln(1 - limit))`.
- `best possible bound`: `1 - alpha^(1/n)`, the tightest bound achievable even if every observation has zero defects. When weights are skewed, the weighted bound `min(1.0, factor_up * plain)` is also printed.
- Sizing for 80% statistical power against true defect rates 2/3 and 1/3 of the limit.
- If the best possible bound exceeds the limit, it prints:
  `cannot be certified at this size: best possible <bound>, limit <limit>`
  *Example*: 12 held-out scenarios x 3 seeds give 36 runs. At alpha = 0.05, the best possible bound with zero failures is 0.0798 (weighted 0.1250). Against a 0.001 limit, even 36 clean runs cannot certify 0.001 (0.0798 > 0.001). For "on tasks like these", the sample size is 12 scenarios: adding seeds does not improve the population bound; you must add scenarios.

### "Search estimate (optimistic)" and the selection note

- The winner of the search race is selected because it achieved the highest score among all configurations tested on the race set. Due to the winner's curse (selection bias), its measured performance on the race set is statistically optimistic.
- Search reports lead with results from held-out confirmation runs only, which were never seen by the searcher.
- Leaderboard numbers from the race are explicitly labelled `search estimate (optimistic)`.
- A selection note estimates this optimism: `optimism = se * z_K`, where `se` is the winner's standard error on the first preference, `K` is the number of fully measured configurations, and `z_K = NormalDist().inv_cdf((K - 0.375) / (K + 0.25))`.
- Diagnostics report the correctness variance split (within-scenario variance `sigma_w2`, between-scenario variance `tau2`, intraclass correlation `icc`, and design effect) and held-out pairing between candidate and incumbent (`pairing removed X% of the variance`).

### results.json schema 2 and rank migration

`.fault-matrix/results.json` uses `schema_version: 2`. Top-level additions include:

- `headline`: metrics and exact bounds for both scopes on held-out confirmation runs only.
- `headline_note`: reason when headline is unavailable (e.g. incumbent candidate, or provisional run).
- `holdout_needs`: per rate need status, bounds, and needed sample size on held-out runs.
- `diagnostics`: variance split and pairing diagnostics.
- `selection_note`: winner's curse optimism estimate.
- `MustResult` fields: `scope`, `scope_label`, `bad_limit`, `bounds` (both scopes), and `warnings`.
- Leaderboard rows: `se` for the first preference.

`fault-matrix rank` and `fault-matrix serve` strictly require schema 3 (see results.json version 3 below). When passed a file with `schema_version: 1` or `2`, they exit with code 2 and:
`results.json is from an older version: run fault-matrix run again (cached runs are reused)`

## Preferences and ties

Preferences specify lexicographic ranking:

- Configurations are sorted by the first preference in its better direction. Configurations within `tie` of the best value form a tie group.
- Tied configurations are then broken by the second preference, and so on.
- `tie` is an absolute difference expressed in the metric's unit.
- Default tie values: `0.02` for rate metrics (`correctness`, `consistency`, `violation_rate`); for `net_value_per_month` without an explicit tie, default tie is relative: 1% of the absolute value of the best point estimate (`0.01 * abs(best_value)`); `0` for all other metrics. Explicit ties in demand are absolute and win.
- Default first preference: `net_value_per_month` when `money` is provided in `demand.json`; otherwise `correctness`.
- Configurations with an unknown value on a preference cannot lead and sort after known configurations.
- Deterministic final tiebreak: `config_id` ascending.

## The racing rule

The racing searcher eliminates configurations over successive rounds on race scenarios x seeds 0 and 1:

- **Schedule**: Scenarios per round follow `min(5 * 2^(i - 1), race_count)`. For 28 race scenarios, rounds test 5, 10, 20, and 28 scenarios (`R = 4` rounds). Held-out scenarios are never raced.
- **Elimination after each round (in order)**:
  1. *Incompatible*: Drop configurations with runner error rate > 20%, logging their error classes.
  2. *Failed musts*: Drop configurations failing any metric must evaluated at `z(1 - alpha_r)` (or Clopper-Pearson for `violation_rate`).
  3. *Lost to leader*: Identify the leader (best point estimate on first preference among survivors with known metric). For each other survivor `c`, compute the paired difference `d = leader - c` (in the better direction) on shared scenarios using standard error `se_used = max(d.se, floor)` where `floor` is the paired pseudo-count standard-error floor (`hypot(se_floor(leader), se_floor(c))`) to prevent cost noise from dropping a clean pair. Drop `c` when:
     `difference - z(1 - alpha_r) * se_used > tie`
     (where `tie` uses the 1% relative tie for `net_value_per_month` when not explicitly set).
- **Family-wise error rate**:
  - `alpha_r = 0.05 / (R * (survivors - 1))`, where `survivors` is the count at round start.
  - Controls total error budget at 5% across all rounds and comparisons.
  - Elimination is skipped when only 1 survivor remains.
- **Budget cuts**:
  - Before starting a round, uncached runs and projected costs are checked against `limits.max_runs` and `limits.max_cost_usd`.
  - If a round exceeds limits, survivors are repeatedly halved by point estimate on the first preference until it fits. Dropped configurations are labelled `budget-cut` (not lost).
  - If fewer than 2 configurations fit, the search stops, decides on what was measured, marks the result `provisional`, and exits with code 3.
- **Sole survivor**:
  - If only one configuration survives before the final round, racing comparisons stop early, but the sole survivor finishes all remaining race scenarios x seeds 0, 1 before the decision so its musts are evaluated on full race data.

## Held-out confirmation

The top-ranked candidate and baseline configuration are evaluated on held-out scenarios x seeds 0, 1, 2 through the real runner. Traces are compared per seed using `faultgate.compare.compare`:

- **With incumbent** (baseline is incumbent):
  - Candidate == incumbent: Compare is skipped with verdict `SKIPPED`, reporting "keep the incumbent".
  - `SHIP`: Recommend candidate over incumbent.
  - `REVIEW`: Keep incumbent; candidate is promising, message lists dimensions with scenarios needed.
  - `BLOCK`: Keep incumbent; message lists reasons (policy violations or WORSE dimensions).
- **Without incumbent** (baseline is runner-up):
  - No runner-up: Verdict `SKIPPED` ("not confirmed: no runner-up"), recommend candidate.
  - `SHIP`: Recommend candidate.
  - `REVIEW`: The candidate leads the search, but the held-out test could not separate the two; the message lists dimensions with scenarios needed.
  - `BLOCK`: No recommendation, reporting "no confident winner".

## SMAC3 searcher and benchmark

### Installing the extra on Windows

The base install does not include SMAC. To install the optional SMAC3 extra on Windows:

```bat
pip install -e ".[smac]"
```

Or along with development tools:

```bat
pip install -e ".[dev,smac]"
```

Installation uses pre-built wheels and works without a C/C++ compiler (no pyrfr dependency).

If `--searcher smac` is passed without the extra installed, the command exits with code 2 and the exact error message:
```text
SMAC3 is not installed: pip install "fault-matrix[smac]"
```

To verify the installed SMAC version:
```bat
python -c "import smac; print(smac.version)"
```
Note: `smac` does not define a `__version__` attribute (`smac.version` or `importlib.metadata.version("smac")` is used).

### When to use racing, smac, or auto

- **`racing`**: The default and recommended searcher for all space sizes, performing sequential statistical elimination.
- **`auto`**: On every benchmark grid (15, 63, 225, 350-config toy, 2,975 configurations) SMAC used only 2-10% of the exhaustive runs but almost never kept the true best among its finalists (false-drop 91-100%), so by the auto rule (SMAC must use >= 20% fewer runs than racing AND stay within 2 points of racing's true-best rate AND keep false-drop and must-breaker <= 5%) `auto` never picks SMAC: `AUTO_SMAC_ABOVE = None`, racing for every size (see `bench/results-2026-11-15.json`). If `auto` chooses `smac` but SMAC3 is not installed, it falls back to `racing` with one warning line on stderr:
  ```text
  warning: auto chose smac but SMAC3 is not installed; using racing
  ```
  During execution, `run` prints the selected searcher and reason in one line:
  ```text
  searcher: <name> (<reason>)
  ```
- **`smac`**: `--searcher smac` stays available for teams who want a cheap exploratory pass; its output still goes through the same decide and held-out confirmation.

### How SMAC trials map to scenarios and seeds

- **Instances**: Each trial maps to one SMAC instance representing a race scenario and seed pair, named `<scenario>::<seed>` for seeds 0 and 1.
- **Seeds**: SMAC runs with `deterministic=True`. SMAC's internal per-trial seed is ignored; the actual execution seed is parsed from the instance string.
- **Held-out scenarios**: Held-out scenarios are never used by SMAC during search; they are reserved strictly for the post-search confirmation stage.
- **Run cache**: The run cache (`.fault-matrix\runs`) is shared with racing. Any configuration/scenario/seed already run or cached is reused without repeating subprocess runs.
- **Output files**: SMAC files are written to `.fault-matrix\smac\<name>\<seed>\` (where `<name>` is the first 16 hex characters of the SHA-256 hash of matrix, demand, and scenarios bytes). SMAC logs are redirected to `.fault-matrix\smac\smac.log` at INFO level and are never printed to the console.
- **PYTHONHASHSEED=0 relaunch**: SMAC iterates over Python sets during search, so process memory layout and randomized string hashing cause different trial sequences across runs. To ensure reproducibility, if the effective searcher is `smac` (or `auto` selecting `smac`, or `bench` with `smac`) and `os.environ.get("PYTHONHASHSEED") != "0"`, the CLI automatically relaunches the command once in a child process with `PYTHONHASHSEED=0` and exits with the child's return code.
- **Single-threaded random forest**: SMAC's random forest runs single-threaded (`n_jobs=1`). Thread pool startup and shutdown overhead accounted for approximately 90% of SMAC's own time on multi-core systems; `n_jobs=1` provides a substantial speed gain.

### Finalists and decision layer

- **Finalists selection**: At most 5 finalists (`FINALISTS = 5`) are selected from SMAC's intensifier incumbents plus the configuration with the best point estimate on the first preference among configurations with at least 10 told trials and no failed musts.
- **Why our decision layer still decides**: SMAC proposes configurations based on surrogate model optimization, but it does not perform statistical confidence tests or formal metric must validation. Finalists are measured on all race scenarios x seeds 0, 1, and the Fault-Matrix decision layer judges metric musts using bootstrap and Wilson confidence intervals, ranks configurations lexicographically, and submits the candidate to held-out confirmation.
- **Budget reserve for finalists**: Before launching any batch of search trials, the search driver checks whether remaining runs and costs can cover the batch plus a reserve for all finalists on the complete race set:
  ```text
  reserve = FINALISTS * len(race) * 2
  ```
  If the batch plus reserve would exceed `limits.max_runs` or `limits.max_cost_usd`, the driver stops the searcher (`stop("budget")`) and finishes measuring the finalists.
- **Small budgets**: With the 40% budget and the finalist reserve, small grids leave SMAC/random little room; a budget stop with fewer than 2 fully measured finalists is PROVISIONAL (exit 3), and a single finalist adds a warning.
- **Self-stopping**: SMAC stops by itself when it has nothing new to propose (catching `StopIteration` and `ConfigurationSpaceExhaustedException`), which typically occurs after evaluating most configurations approximately once.

### Benchmark command (`fault-matrix bench`)

`fault-matrix bench` benchmarks racing, SMAC3, and random searchers in-process on synthetic grids using `fault_matrix.toy.simulate` and `expected` without subprocesses:

```bat
fault-matrix bench --grid NAME [--seeds N] [--searchers racing,smac,random] [--json PATH] [--workers W] [--max-wall-s S]
```

- **Options**:
  - `--grid`: Target grid: `toy`, `g16`, `g64`, `g256`, or `g3000` (approximately 16, 64, 256, and 3,000 configurations after fact musts).
  - `--seeds`: Number of seeds 0..N-1 to evaluate (default 200).
  - `--searchers`: Comma-separated list of searchers: `racing`, `smac`, `random` (default `racing,smac,random`).
  - `--json`: Path to write the benchmark report JSON atomically.
  - `--workers`: Number of parallel worker processes for seeds (default 1).
  - `--max-wall-s`: Stop starting new seeds after S seconds of wall time.
- **Budgets**: `smac` and `random` are constrained to 40% of exhaustive race runs (`floor(0.40 * configs_after_smoke * race_scenarios * 2)`). `racing` has no artificial run limit.
- **Seeds**: racing and random 200 seeds on every grid except the 2,975 grid (32 seeds, wall-time capped at about 1-2 hours); SMAC 200 seeds on every grid except the 2,975 grid (16 seeds). Completed seeds are recorded in the JSON.
- **Table columns**:
  - `grid`: Grid evaluated.
  - `searcher`: Searcher name (`racing`, `smac`, or `random`).
  - `seeds`: Seeds completed (`seeds_used`).
  - `median`: Median race runs used across seeds.
  - `p90`: 90th percentile of race runs used across seeds.
  - `ratio`: Ratio of median runs used to exhaustive race runs.
  - `best`: True-best-found rate (`true_best_found`), the fraction of seeds where the decision candidate matched the true best configuration.
  - `false`: False-drop rate (`false_drop`), the fraction of seeds where the true best was eliminated in racing or failed to make finalists in smac/random.
  - `must`: Must-breaker recommended rate (`must_breaker_recommended`), the fraction of seeds recommending a configuration breaking the true correctness floor must.
  - `gain`: Gain-claimed rate (`gain_claim`), the fraction of seeds where confirmation gave a `SHIP` verdict when the incumbent was set to the true best.
  - `money`: Median money left on the table in USD (`money_left_usd`), the median difference between the true best value and the recommended configuration.
  - `wall_s`: Total wall time spent in seconds across seeds.
- **Confidence intervals**: All rate metrics (`true_best_found`, `false_drop`, `must_breaker_recommended`, `gain_claim`) report two-sided 95% Wilson score confidence intervals (`lo` and `hi`) in the JSON report.
- **Reproducibility**: For the same grid, searchers, and seeds, the benchmark produces identical JSON output across runs, apart from wall times and timestamps.

### Licence check

Run the licence verification script:
```bat
python scripts\check_licences.py
```
- **Metadata inspection**: Reads package metadata fields only (`License-Expression`, the first line of `License`, and `License ::` classifiers). The body of `License` below the first line is never read.
- **What it flags**: Flags copyleft or non-permissive licences (`GPL`, `AGPL`, `LGPL`, `ELv2`, `Elastic License`) and `UNKNOWN` licences, exiting with code 1 if any shipped package is flagged. Build tools (`pip`, `setuptools`, `wheel`) and `fault-matrix` itself are skipped.
- **Accepted notices**: Two bundled licences documented in `THIRD_PARTY_NOTICES.md` have recorded exceptions on 2026-11-15:
  1. `pywin32`: Declares PSF in metadata, but its wheel bundles the `adodbapi` subpackage under LGPL-2.1 (not imported by Fault-Matrix).
  2. `scipy`: Declares BSD-3-Clause in metadata, but its wheel bundles a GCC runtime DLL under GPL-3.0 with the GCC runtime library exception.

## results.json

The complete search result is written atomically to `.fault-matrix\results.json` as a versioned Pydantic v2 model (`schema_version: 3`). The dashboard reads only this file; every reported number derives from it.

Fields:

| Field | Meaning |
|---|---|
| `schema_version` | Integer version (3). |
| `inputs` | SHA-256 hashes of input files (`matrix`, `demand`, `scenarios`, evaluation files), parsed `demand` dict, scenario `weights` dict, `race` scenario list, `held_out` scenario list, `seed`, `faultgate_version`, `fault_matrix_version`, and `created_utc` ISO timestamp. |
| `counts` | Summary counts and attributions: `combinations`, `removed_by_fact_must` (list of rule attribution objects `[{"rule": str, "count": int}]`), `removed_by_exclude`, `configurations`, `incompatible_smoke`, `race_scenarios`, `held_out_scenarios`, `runs_race`, `runs_confirm`, `runs_started`, `runs_cached` (unique runs, excluding repeated cached reads). |
| `configurations` | List of `ConfigurationEntry` records for every combination in the matrix (full Cartesian product, including those removed by fact musts or exclude rules), sorted by `config_id`. Each entry contains `config_id`, `options`, `facts`, and `excluded` (whether it matches a matrix exclude rule). |
| `outcome` | `"RECOMMEND"`, `"UNDECIDED"`, `"NONE"`, or `"PROVISIONAL"`. |
| `recommendation` | `config_id` (or null), `options`, `keep_incumbent`, and `message`. |
| `confirmation` | Confirmation `verdict`, `baseline` config ID, `message`, and full `compare` dictionary (or null). |
| `leaderboard` | Fully measured configurations sorted by rank: `config_id`, `options`, point `metrics`, confidence `intervals`, evaluated `musts`, `all_met`, `tie_group`, `rank`, and first-preference bootstrap standard error `se`. |
| `incumbent` | Leaderboard row for the incumbent (or null). |
| `factor_effects` | Indicative balanced factor effects from round 1: option means and range per factor for the first preference (null for model search). |
| `searcher` | Optional searcher information (`SearcherInfo`): `name` (`racing`, `smac`, `random`), `version`, `seed`, `reason`, `stop_reason`, and `seconds_per_trial`. Filled for both racing and model searches. |
| `search_log` | Per-configuration search status (`survived`, `stopped`, `incompatible`, `failed must`, `lost to leader`, `budget-cut`, `not_run`, `finalist`, `fact must`, `excluded`, `proposed`, `never proposed`), exit round, and reason. |
| `records` | Complete list of per-run records (`config_id`, `scenario`, `seed`, `error`, `success`, `violation`, `calls`, `cost_usd`, `latency_s`, `checks_fired`), sorted by config_id, scenario, seed. |
| `metrics` | List of `MetricInfo` entries for all known metrics in `KNOWN_METRICS` order (`name`, `direction`, `unit`, `default_tie`, `default_tie_relative`, `kind`). |
| `warnings` | Warning messages emitted during execution. |
| `provisional` | Boolean flag, true if search stopped early due to budget or run limits. |
| `headline` | Metrics and bounds for the recommended configuration from held-out confirmation runs only, with exact bounds for both scopes. |
| `headline_note` | Explanation when `headline` is null (e.g. candidate is the incumbent, or provisional run). |
| `holdout_needs` | Status, bounds, and needed sample size per rate need on held-out runs in the deciding scope. |
| `diagnostics` | Correctness variance split (`sigma_w2`, `tau2`, `icc`, `design_effect`) and candidate vs incumbent pairing on held-out scenarios (`removed_pct`). |
| `selection_note` | Indicative estimate of winner's curse optimism on the first preference: `se * z_K`. |

### results.json version 3

`.fault-matrix\results.json` uses `schema_version: 3`. Version 3 adds:

- `configurations`: every combination of the matrix (the full Cartesian product, including configurations removed by fact musts or exclude rules), sorted by `config_id`. Each entry contains `config_id`, `options` (factor to option name), `facts` (factor to option facts dictionary), and `excluded` (boolean indicating if the configuration matches a matrix exclude rule, regardless of fact musts). Written by every results writer (normal and early-exit).
- `records[].checks_fired`: sorted list of faultgate check names that fired on that run (`report.fired` > 0). For error runs and simulated records, `[]`.
- `metrics`: list of metric metadata entries in `KNOWN_METRICS` order (`name`, `direction`, `unit`, `default_tie`, `default_tie_relative`, `kind`).
  - Units: `correctness` fraction, `consistency` fraction, `violation_rate` fraction, `calls_per_run` calls, `cost_per_run_usd` USD, `monthly_cost_usd` USD/month, `latency_mean_s` s, `latency_p95_s` s, `net_value_per_month` USD/month.
  - Kinds: `correctness`, `consistency`, and `violation_rate` are `rate`; `calls_per_run` is `count`; `cost_per_run_usd`, `monthly_cost_usd`, and `net_value_per_month` are `money`; `latency_mean_s` and `latency_p95_s` are `mean`.
  - Default ties: `0.02` for rate metrics; `0.01` with `default_tie_relative: true` for `net_value_per_month`; `0.0` for all others.

Older files: `fault-matrix rank` and `fault-matrix serve` require `schema_version: 3`. If passed a file with `schema_version: 1` or `2`, both commands exit with code 2:
```text
results.json is from an older version: run fault-matrix run again (cached runs are reused)
```
Cached runs are reused automatically from `.fault-matrix\runs`. Re-running `fault-matrix run` starts no new agent processes and writes a version 3 results file.

## CLI

```bat
fault-matrix plan examples\toy\matrix.json --demand examples\toy\demand-safety.json [--json PATH]
fault-matrix run examples\toy\matrix.json --demand examples\toy\demand.json --stage smoke
fault-matrix run examples\toy\matrix.json --demand examples\toy\demand.json [--yes] [--searcher racing|auto|smac]
fault-matrix rank .fault-matrix\results.json --demand examples\toy\demand.json
fault-matrix bench --grid NAME [--seeds N] [--searchers racing,smac,random] [--json PATH]
fault-matrix doctor [--json]
fault-matrix init [--from TOOL] [SOURCE] [--out PATH] [--yes] [--force]
fault-matrix demo [DIR] [--force]
fault-matrix validate [CONFIG] [--json]
fault-matrix show [RESULTS] [--json]
fault-matrix list [DIR] [--json]
fault-matrix export RESULTS --format csv|json|md|junit --out PATH
fault-matrix serve [RESULTS] [--workspace DIR] [--port 8765] [--no-browser]
fault-matrix export-openapi PATH
```

### plan

`plan` validates the files and prints space counts, scenario partition, clean runs needed, and exact rate-need sample sizing with certification verdicts. It runs nothing. Output is plain ASCII and identical on repeated runs. `--json PATH` writes the same numbers as JSON atomically. On toy files with `examples\toy\demand-safety.json`:

```text
combinations: 625
removed by fact must "residency in [onprem, eu]": 250
removed by exclude: 25
configurations left: 350
scenarios: 40 (race 28, held-out 12)
smoke runs: 350
worst-case race runs: 19600 (350 configurations x 28 race scenarios x 2 seeds)
confirmation runs: 72 (2 x 12 held-out scenarios x 3 seeds)
clean runs needed for violation_rate <= 0.001 at 95% confidence: 2995
incumbent: harness=own model=m-local-a prompt=p1 rules=v1 passes the fact musts
scope "on your scenario set": pools runs across your scenario set
scope "on tasks like these": treats each scenario as one unit to generalize to tasks like these
more seeds improve only 'on your scenario set'; only more scenarios improve 'on tasks like these'
rate need: violation_rate (limit 0.001, alpha 0.05, deciding scope: on your scenario set)
race set (56 runs): zero-failure need 2995; best possible 0.0521 (weighted 0.0781); 80% power: about 53457 at 2/3 limit, about 9221 at 1/3 limit
cannot be certified at this size: best possible 0.0781 (weighted), limit 0.001
held-out set (36 runs): zero-failure need 2995; best possible 0.0798 (weighted 0.1250); 80% power: about 53457 at 2/3 limit, about 9221 at 1/3 limit
cannot be certified at this size: best possible 0.1250 (weighted), limit 0.001
rate need: correctness (limit 0.15, alpha 0.025, deciding scope: on your scenario set)
race set (56 runs): zero-failure need 23; best possible 0.0638 (weighted 0.0956); 80% power: about 388 at 2/3 limit, about 78 at 1/3 limit
can be certified at this size
held-out set (36 runs): zero-failure need 23; best possible 0.0974 (weighted 0.1524); 80% power: about 388 at 2/3 limit, about 78 at 1/3 limit
cannot be certified at this size: best possible 0.1524 (weighted), limit 0.15
```

### run --stage smoke

`run --stage smoke` runs every surviving configuration once on the first race scenario with seed 0. A configuration with any error is `incompatible`. Console output lists one line per configuration plus summary totals and projected race cost. Writes `.fault-matrix\smoke.json` sorted by configuration id.

### run (full search)

`run` without `--stage` runs the full search: plan, smoke, interactive cost confirmation, racing or SMAC search, decision, held-out confirmation, and atomic results writing.

Console output prints the recommendation block in structured order:
1. Held-out result block (`held-out (confirmation runs only)`) from `results.headline`: each metric, each rate need with both scope labels and bounds, with the deciding scope marked; or `headline_note`.
2. Holdout needs table (`holdout_needs`): metric, status, scope label, and size still needed.
3. Recommendation lines and confirmation verdict.
4. Leaderboard top 10 with race numbers each labelled `search estimate (optimistic)`.
5. Selection note (`indicative: the winner's search estimate is likely optimistic by about X`).
6. Diagnostics (`pairing removed X% of the variance`, design effect).
7. Warnings. A rate bound is never printed without its scope label.

Example recommendation summary:

```text
outcome: RECOMMEND
recommend: cfg-123 (harness=own model=m-eu prompt=p1 rules=v1)
must: correctness met point 0.9200 interval [0.8750, 0.9650]
preference: net_value_per_month candidate 41250.0000 vs incumbent 36800.0000
confirmation verdict: SHIP
SHIP: recommend cfg-123 over cfg-001
leaderboard top 10:
#1 (tie group 1) cfg-123  all musts met net_value_per_month=41250.0000  harness=own model=m-eu prompt=p1 rules=v1
...
factor effects on net_value_per_month (indicative):
  model: range 12500.0000 (m-eu=41250.0000 m-local-a=36800.0000 m-us-1=28750.0000)
...
runs: 124 started, 16 cached (race 96, confirm 28)
```
(Run counts count unique runs and exclude repeated cached reads.)

### rank

`rank RESULTS --demand DEMAND` re-ranks the fully measured configurations in `results.json` against a new demand without launching new runs. `rank` reads `schema_version: 3` only; if given an older schema 1 or schema 2 file, it exits with code 2: `"results.json is from an older version: run fault-matrix run again (cached runs are reused)"`.

If the first preference or any metric must differs from the demand stored in `results.json`, output is marked `provisional`, and it prints the list of configurations dropped during search that should be raced again by running `fault-matrix run` with the new demand.

### bench

`fault-matrix bench --grid NAME [--seeds N] [--searchers racing,smac,random] [--json PATH] [--workers W] [--max-wall-s S]` runs the in-process benchmark comparing racing, SMAC3, and random searchers on synthetic test grids without subprocesses.

### serve

`fault-matrix serve RESULTS [--port 8765] [--no-browser]` starts the local read-only dashboard backend on `127.0.0.1`. See [Dashboard (fault-matrix serve)](#dashboard-fault-matrix-serve) below.

### export-openapi

`fault-matrix export-openapi PATH` exports the OpenAPI contract JSON schema to the specified path without opening a network socket.

### Additional CLI commands

- `fault-matrix doctor [--json]`: checks Python version (3.11+), `faultgate`, the packaged dashboard build, and write access in the current directory.
- `fault-matrix init [--from TOOL] [SOURCE] [--out PATH] [--yes] [--force]`: creates `faultmatrix.yaml`, optionally importing from `promptfoo`, `inspect`, `langfuse`, `braintrust`, or `langsmith`.
- `fault-matrix demo [DIR] [--force]`: writes a simulated refund-assistant project (default `fault-matrix-demo`), runs the full search offline at $0 cost, and prints the plain-language answer and `serve` command.
- `fault-matrix validate [CONFIG] [--json]`: checks `faultmatrix.yaml`, the agent executable on `PATH`, and required API key environment variables without starting an agent.
- `fault-matrix show [RESULTS] [--json]`: prints the five plain-language answer lines (`answer`, `why`, `cost per month`, `how sure`, `next`) plus metadata from `results.json`.
- `fault-matrix list [DIR] [--json]`: lists `results.json` files under a directory with their outcome and recommended setup.
- `fault-matrix export RESULTS --format csv|json|md|junit --out PATH`: exports results as CSV (with spreadsheet formula neutralization), JSON, Markdown, or JUnit XML.

## Dashboard (fault-matrix serve)

Fault-Matrix includes a local read-only web dashboard backend (`fault-matrix serve`) for inspecting search results, analyzing multi-objective trade-offs, and running what-if re-ranking scenarios in a browser. The dashboard strictly requires `results.json` version 3 (`schema_version: 3`).

### The views

The left-hand menu groups the views under four headings: Workspace, Decision & Assurance, Analysis & Exploration, and Reliability & Trace.

- **Setup & Run** (`/setup`) lets you create or edit `faultmatrix.yaml` via a step wizard or YAML editor, validate the setup, and start a search with pre-smoke and measured-cost confirmation prompts.
- **Runs** (`/runs`) lists every latest and archived run in the workspace so you can open one as active or pick two to compare.
- **Compare Runs** (`/compare`) compares two runs side by side across metrics, shared configurations, and changed scenarios.
- **Overview** (`/`) is the answer first: a decision summary card (answer, why, monthly cost, how sure, next step), held-out headline KPIs, and setup rankings, with dense statistical diagnostics tucked into collapsible sections.
- **Sweet spot** (`/sweet-spot`) explores the accuracy, cost, and safety trade-off across configurations.
- **Release Assurance** (`/release`) is the held-out confirmation that decides whether the candidate can ship: the confirmation comparison (incumbent and candidate per dimension), the same numbers as a scorecard, the faultgate check deltas, the held-out headline, the runs still needed, and the safety bound.
- **Leaderboard** (`/leaderboard`) lists every configuration that was fully measured, best first, with its option for each factor, its value on the first preference, the must status of every metric, and the metric values. Above the table, a forest plot draws the point and interval of the first 20 rows for the metric you sorted by. You can sort it, hide columns and open a row to its failure analysis.
- **Outputs** (`/evidence`) displays a scenario-by-setup grid showing actual model answers, pass/fail status, failed checks, and an inspectable trace drawer.
- **Trade-offs** (`/tradeoffs`) is a scatter plot of two metrics against each other; you pick the two. The Pareto frontier (the configurations that nothing else beats on both axes) is highlighted, and a table lists the configurations that could not be plotted.
- **Factor Effects** (`/effects`) shows one chart per factor: the indicative average of the first preference for each option, so you can see which choices move the result most.
- **What-if Analysis** (`/what-if`) lets you edit the demand (volume, money, fact musts, metric musts, preferences) and press **Re-rank** to see what the stored results would decide under that new demand.
- **Stress & Reliability** (`/reliability`) draws the rate needs for both scopes on one axis with the deciding scope marked, then the safety (violation) bound, the selection optimism, and the API's variance decomposition (the within- and between-scenario variance, the ICC, the design effect, and what scenario pairing removes).
- **Experiments** (`/search-log`) is the search log: what happened to each configuration during the search — its status (survived, stopped, failed a must, lost to the leader, budget-cut, and so on), the round it left in, the trials it got, and why — and can be filtered by status. It also draws the search funnel, the racing rounds, and a scenario-outcome heatmap.
- **Failure Analysis** (`/config/<id>`) shows everything about one configuration: its options and facts, its metrics with confidence intervals, its must statuses and runs still needed, its search-log entry, run counts, a box plot of its latency per scenario, its scenario and seed outcomes, failed scenarios, the checks that fired, the confirmation scorecard, and the list of individual runs.

An address that matches no view shows a **Not found** page with a link back to the dashboard.

### How to read the labels

The dashboard prints the same words as the CLI. They mean the following.

- **"on your scenario set"** and **"on tasks like these"** are the two scopes of every rate bound. "On your scenario set" answers: if you ran these same scenarios again, how bad could the rate be? "On tasks like these" answers: on new tasks drawn from the same kind of work, how bad could the rate be? Adding seeds only tightens the first; only adding scenarios tightens the second.
- **"deciding"** marks which of those two scopes decides the must's status (`met`, `failed` or `unknown`). It is the demand's `scope` key; the default is "on your scenario set". Both scopes are always shown; the other one is information.
- **"failure-rate bound"** and **"bound"** say what a rate bound is a bound on. Under `correctness` or `latency_p95_s` the number is the share of runs that **fail** the requirement, not the correctness or the latency itself, so it is called a failure-rate bound. Under `violation_rate` the metric itself is a bad-event rate, so the word is just "bound". The same wording is used for limits: "failure-rate limit" and "limit".
- **"search estimate (optimistic)"** marks a number that comes from the search race. The race tested many configurations and kept the best, so the winner's own measurement is flattered by that selection; it is not confirmed. Numbers from the held-out confirmation runs are the ones to trust, and the page shows those first.
- **"unknown"** means the dashboard has no value or no decision — it was not measured, or the evidence is not enough. It never means zero and it is never a reassurance: a cost that is unknown stays unknown, and a must that is unknown is not met.
- **The leaderboard forest plot** draws one row per configuration for the metric you sorted by: a point and its interval on one axis. A triangle marks the recommended stack, a diamond the one you run now, a square rank 1 and a circle every other row, and the words beside the row say the same thing, so the shape is never the only cue.
- **Changes in percent and in percentage points** are not interchangeable. Approach, cost and speed are reported as a percentage of the incumbent's value (`-54.7%`), correctness and consistency as a difference in percentage points (`+8.3 pp`), and any other dimension as a plain difference in its own unit. The `±` value beside a change is the budget that comparison allows.
- **"unknown" and "no run"** differ in the scenario heatmap. "unknown" is a cell the API returned with no success rate, drawn hatched; "no run" means the API returned no cell for that scenario at all, drawn empty with a dashed border. A `!` marks runner errors on that scenario.
- **The box plot rule** is stated in the chart: the box is the first to the third quartile with the median line inside it, the whiskers run from the minimum to the maximum, and the dots are the values beyond 1.5 × IQR (Tukey's rule).
- **The racing chart** stacks, for each round, the configurations eliminated by reason, and the step line is how many stayed alive after that round.
- **"Provisional"** means the stored search stopped before it finished, for example because it reached its budget or run limit; the What-if view also says it when the demand in the page differs from the demand that was searched. When the reason is not recognised, the banner says "Provisional: reason unknown." rather than printing nothing.
- **"report only: it does not change the recommendation"** appears under the held-out needs. That table lists the runs still needed to settle a need; it is information and it does not change the decision the page shows.
- **"Zero violations seen is not zero risk"** appears in the safety block when no violation was observed. Zero observed violations in a finite sample still gives an upper bound above zero: the evidence, not the observation, limits the risk.

The page's first sentence is one of these six, copied verbatim from the dashboard's wording (the words in angle brackets are filled in with names and numbers):

1. `Keep <incumbent>. It is still the best stack for your needs` — the search's best stack is the stack you already run.
2. `Ship <stack>` — the held-out confirmation says the candidate is better than your current stack.
3. `Keep <incumbent>. <stack> looks better but is not proven yet` — the candidate is promising, but the held-out comparison could not settle it.
4. `Keep <incumbent>. <stack> is worse on: <dimensions>` — the held-out comparison found the candidate worse on the named dimensions.
5. `No confident winner: <stack> and <runner-up> could not be told apart on the held-out scenarios` — there is no incumbent, and the top two configurations could not be separated.
6. `Not decided yet: <need> needs about <n> more runs` — the musts are not settled; the sentence names the need and about how many more runs it needs.

### What-if: re-ranking does not run anything

**Re-rank** sends the demand form to `POST /api/rank`. The server then runs the same Python decision layer as `fault-matrix rank` on the results it already has in memory. It starts no agent runs, reads no trace files, writes no file, and does not change `results.json`. So its answer is a re-ordering of what was already measured, and every number in it is a search estimate (optimistic) until you confirm it with a real search; the page says so above the result. When the demand differs from the one that was searched, the result is marked Provisional ("the demand differs from the one that was searched"), and configurations that were dropped during the search and should be raced again are listed.

To turn a What-if into a real answer, press **Download demand.json**, then run the search again from the folder that holds your matrix, with cached runs reused so nothing is paid for twice:

```bat
fault-matrix run <your matrix.json> --demand <downloaded demand.json> --yes
```

### Starting and stopping

Start the local server by pointing to a results file (requires `schema_version: 3`):

```bat
fault-matrix serve .fault-matrix\results.json [--port 8765] [--no-browser]
```

- **One-time URL**: Starts the server and prints exactly one ASCII line to stdout with the local one-time URL:
  ```text
  http://127.0.0.1:8765/?token=<token>
  ```
- **Browser launch**: Automatically opens your default browser at this URL, unless `--no-browser` is passed.
- **Port**: Listens on `127.0.0.1` at `--port` (1..65535, default `8765`). On Windows, the socket is bound with `SO_EXCLUSIVEADDRUSE` (never `SO_REUSEADDR`). If the port is already in use (WSAEADDRINUSE 10048), the server exits with code 2 and reports the port and `--port`.
- **Stopping**: Press `Ctrl+C` (or send `Ctrl+Break`). The server stops immediately and exits 0 cleanly, including during start-up.
- **Log location**: Server warnings, errors, and unhandled exception traces are written to `serve.log` in the directory containing `results.json` (for example, `.fault-matrix\serve.log`). Uvicorn's access log is turned off to prevent logging URLs containing session tokens.
- **Export OpenAPI contract**:
  ```bat
  fault-matrix export-openapi PATH
  ```
  Exports the OpenAPI JSON schema (sorted keys, indent 2, UTF-8, LF) to the given path and exits 0, without opening a network socket or importing uvicorn.

### Read-only design

The dashboard backend is strictly read-only and cannot run anything:

- It reads only two things from disk: the target `results.json` file (which must be `schema_version: 3`) and its own packaged single-page app (`src/fault_matrix/web/dist/index.html` and assets). If passed an older version 1 or 2 file, the server exits with code 2: `results.json is from an older version: run fault-matrix run again (cached runs are reused)`.
- It never launches agent processes, never reads trace files, never initiates new searches, and never modifies any files on disk.
- What-if re-ranking (`POST /api/rank`) uses the exact same Python decision layer as `fault-matrix rank` on the in-memory results snapshot and starts no runs. The response marks `provisional: true` when the demand differs from the searched demand (and reports `search_provisional`), and lists `race_again` (configurations dropped during search that should be raced again) and `newly_allowed` (configurations previously excluded by fact musts now permitted).
- **Automatic reload**: On every request, the server inspects the file identity of `results.json` — file index, creation time, modification time (`st_mtime_ns`) and size (`st_size`). An atomic replace changes the file index; an in-place rewrite keeps it and can repeat the coarse timestamp, so for 2 s after a load the server also hashes the bytes and keeps the snapshot only when the SHA-256 matches. After that window the stat identity is trusted, so an unchanged file is never re-read. If updated on disk, it reloads the snapshot safely under a lock (retrying up to 3 times on Windows `PermissionError`). If the new file is invalid or temporarily unreadable, it keeps the last good snapshot and reports a warning in `/api/status`.

### Security model

The server is designed for local developer machines and implements strict defense-in-depth against malicious web pages:

- **127.0.0.1 by default**: By default it listens only on `127.0.0.1`; `--host` with `--allow-network` opens it to the network.
- **One-time token & session cookie**: On every start, a new cryptographically secure random token (`secrets.token_urlsafe(32)`) is generated in memory. It is never written to disk or logs.
  - The token is sent once in the printed URL (`/?token=<token>`).
  - Visiting `GET /?token=<token>` compares UTF-8 bytes using `secrets.compare_digest`. On match, it responds with HTTP `303 See Other` to `/` and sets an `HttpOnly; SameSite=Strict; Path=/` session cookie named `fm_session`.
  - If the token is invalid or missing, it responds with HTTP `401 Unauthorized` (a one-line HTML body: `"open the URL printed by fault-matrix serve"`) and sets no cookie, never a redirect.
  - Every API route and static asset requires either the valid `fm_session` cookie or a valid `Authorization: Bearer <token>` header; a wrong or stale token gives HTTP 401 (`unauthorized`). Either credential is accepted (a stale cookie does not hide a valid bearer).
- **Host check (DNS rebinding prevention)**: The `Host` header must equal `127.0.0.1:<port>` (or `127.0.0.1` if port 80). Requests with `localhost` or foreign host headers are rejected with HTTP `400 bad_host`.
- **Origin & fetch-metadata checks**:
  - For all `/api/*` routes, if an `Origin` header is present, it must equal `http://127.0.0.1:<port>` (otherwise HTTP `403 bad_origin`). `Origin: null` is rejected with HTTP 403.
  - If a `Sec-Fetch-Site` header is present, it must be `same-origin` or `none` (otherwise HTTP `403 bad_origin`).
  - Non-GET requests (such as `POST /api/rank`) require a matching `Origin` header (for requests from a page); a non-GET request without one is rejected with HTTP `403 bad_origin` unless it carries an `Authorization` header, which passes it to the token check. That check accepts the request when either the `fm_session` cookie or the bearer token is valid, and otherwise answers HTTP `401 unauthorized`.
  - `POST /api/rank` requires `Content-Type: application/json` (HTTP `415 unsupported_media_type` otherwise).
  - No CORS: The server has no CORS middleware and never returns `Access-Control-Allow-*` headers.
- **Strict Content Security Policy (CSP)**: Every HTTP response carries strict security headers:
  - `Content-Security-Policy: default-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'`
  - `X-Content-Type-Options: nosniff`
  - `Referrer-Policy: no-referrer`
  - `Cache-Control: no-store` on `/` and all `/api/*` endpoints.
- **Path traversal protection**: Any request path containing backslashes (`\`), encoded slashes (`%5c`, `%5C`), null bytes (`%00`), or directory traversal segments (`..` after percent-decoding) is rejected with HTTP `400 bad_path`.
- **Body size limit**: Pure ASGI middleware rejects request bodies exceeding 65,536 bytes (64 KB) with HTTP `413 too_large` before reading the payload.
- **Windows MIME types**: Before serving static files, `.js` and `.mjs` are registered as `text/javascript`, `.css` as `text/css`, `.json` as `application/json`, `.svg` as `image/svg+xml`, and `.woff2` as `font/woff2`, preventing Windows registry overrides from blocking scripts under `nosniff`.
- **No external requests**: The web application and server make no network calls outside `127.0.0.1`.

#### What it protects against

- **Other web pages**: Malicious websites or background tabs open in your browser cannot read your results, query endpoints, or trigger what-if re-ranks (blocked by strict SameSite cookies, Host validation, Origin/Fetch-Metadata checks, and strict CSP).

#### What it does NOT protect against

- **Other programs running as the same Windows user**: Any local process running under your user account can inspect process arguments, read terminal output, or inspect network connections, and can read the printed token URL.
- **Cross-port cookie sharing on 127.0.0.1**: Browsers do not separate cookies by port on the same host (`127.0.0.1`). If another program or web server listens on a different port of `127.0.0.1` and you open that program's page in the same browser, that page could receive the `fm_session` cookie.

#### Operational rules

- **Never share the printed URL or token.**
- **Never expose the port** through an SSH tunnel, reverse proxy, ngrok, or port forward.
- **Close `fault-matrix serve`** (`Ctrl+C`) when you are done.

### Endpoint list

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/status` | Server and results metadata: versions, schema version, results SHA-256 hash, modification time, searcher info, provisional flag, and reload warnings. |
| `GET` | `/api/results` | Complete search outcome, candidate recommendation, confirmation comparison, held-out headline metrics and bounds, demand, incumbent, factor effects, metrics metadata, and input hashes. |
| `GET` | `/api/leaderboard` | Paginated list of fully measured configurations sorted by rank or specified metric (`sort`, `order`, `offset`, `limit`), with intervals, scope labels, must statuses, and tie groups. |
| `GET` | `/api/search-log` | Paginated log of per-configuration search status (`status`, `offset`, `limit`), exit rounds, trials, and elimination reasons. |
| `GET` | `/api/config/{config_id}` | Detailed configuration profile: options, facts, metrics with intervals, must statuses, search-log entry, run counts (total, errors, by seed), failed scenarios, fired check counts, latency/cost percentiles, and per-scenario box-plot summaries. |
| `GET` | `/api/scenario-matrix` | Paginated scenario-by-configuration outcome matrix (`phase`, `offset`, `limit`): run, success, violation, error and success-rate counts per cell, in leaderboard default order and stored scenario order. |
| `GET` | `/api/runs` | Paginated list of per-run records (`config_id`, `scenario`, `seed`, `error`, `success`, `violation`, `calls`, `cost_usd`, `latency_s`, `checks_fired`) for a required `config_id` (`offset`, `limit`). |
| `GET` | `/api/tradeoff` | Unpaged 2D metric comparison (`x`, `y`) for all fully measured configurations, including Pareto frontier flags, metric values, and confidence intervals. |
| `POST` | `/api/rank` | Re-ranks configurations against a submitted demand JSON using the Python decision layer without launching any new runs; marks `provisional: true` when demand differs from searched demand, reports `search_provisional`, and lists `race_again` and `newly_allowed`. |

### Extended dashboard fields

Five additive fields support dashboard views without changing existing fields or stored numbers. No existing field, status code, message or stored number changes, and a `results.json` written before this change still loads (the new stored fields are optional).

- **`runner_up`** (`GET /api/results`, `POST /api/rank`): the second configuration in the all-musts-met order the decision layer already uses, with its options, or `null` when there is none. It is stored next to the recommendation as an optional `runner_up` id.
  ```json
  "runner_up": {
    "config_id": "04f9a508d0b8946c",
    "options": {"harness": "own", "model": "m-local-b", "prompt": "p2", "rules": "v4"}
  }
  ```
- **`confirmation.candidate`** (`GET /api/results`): the candidate the stored held-out confirmation compared against the baseline, with its options as the same object shape as `runner_up`, or `null` when there is none (also `null` for a results file written before this change). It is stored as an optional `candidate` id inside `confirmation`, so the dashboard can name the stack ("Keep `<incumbent>`. `<candidate>` is promising") without ever parsing the confirmation message.
  ```json
  "confirmation": {
    "verdict": "SKIPPED",
    "baseline": "e53d1f74781aadd1",
    "candidate": {
      "config_id": "6e8e202e8440fae4",
      "options": {"harness": "own", "model": "m-local-a", "prompt": "p2", "rules": "v1"}
    }
  }
  ```
- **`provisional_reason`** (`GET /api/status`, `GET /api/results`, `POST /api/rank`): `null` when the result is confident, else `"budget_stop"` (the runner's `max_runs`/`max_cost_usd` limit stopped the search, or it stopped before finishing) or `"changed_demand"` (what-if only). On `POST /api/rank`, `"changed_demand"` wins when both facts hold and `search_provisional` still reports the stored one.
  ```json
  "provisional": true,
  "provisional_reason": "budget_stop",
  "search_provisional": true
  ```
- **`safety`** (`GET /api/results`): the violation bound of the recommended configuration (the incumbent when nothing is recommended, `null` when neither exists). `basis` is `"held_out"` for its held-out confirmation runs, otherwise `"race"`; the two are never mixed. The bounds are the exact rate-need bounds with the same weights: `scenario_set` pools runs, `population` treats each scenario as one unit. `confidence` and `deciding_scope` come from the demand's `violation_rate` must (defaults `0.95` and `"scenario_set"`). Zero violations still gives an upper bound above zero.
  ```json
  "safety": {
    "config_id": "e53d1f74781aadd1",
    "basis": "held_out",
    "violations": 0,
    "runs": 30,
    "scenarios": 10,
    "confidence": 0.95,
    "scenario_set": {
      "label": "on your scenario set", "lower": 0.0, "upper": 0.09503385285506738,
      "n": 30, "k": 0.0, "factor_up": 1.0, "factor_low": 1.0
    },
    "population": {
      "label": "on tasks like these", "lower": 0.0, "upper": 0.258865550893006,
      "n": 10, "k": 0.0, "factor_up": 1.0, "factor_low": 1.0
    },
    "deciding_scope": "scenario_set"
  }
  ```
- **`error.fields`** (`POST /api/rank` only): a 422 on the request body keeps `code: invalid_request` and `message: Invalid request.` and adds at most 20 `{path, message}` entries naming the schema fields. `path` is the pydantic location without `body` (`"must.0.min"`), empty for the whole document; only schema names and list indexes are kept, so a user-supplied unknown key is never echoed (an extra key reports its parent path). `message` is a fixed short text (`"Required."`, `"Must be a number."`, `"Must be greater than 0."`, `"Not allowed here."`, `"Invalid value."`), never pydantic's message and never the input value. GET query-parameter 422s and every other error are unchanged and carry no `fields`.
  ```json
  {"error": {"code": "invalid_request", "message": "Invalid request.",
             "fields": [{"path": "must.0.min", "message": "Must be a number."}]}}
  ```

Four chart statistics are computed in Python (percentiles use the same function as `latency_p95_s`); no existing field, ranking or stored number changes.

- **`distribution`** (`GET /api/leaderboard` items, `GET /api/config/{id}`, `incumbent.distribution` on `GET /api/results`, and `headline.distribution` on `GET /api/results`): `{latency_s, cost_usd}` percentiles `{n, min, p50, p90, p95, p99, max}` over the non-error records. Leaderboard, config and incumbent values are the race runs (**search estimate (optimistic)**) and `latency_s.p95` equals that row's stored `latency_p95_s` exactly; `headline.distribution` uses the recommended configuration's held-out confirmation runs (**held-out**). A field is `null` when no usable value exists, and `n` says how many runs it used.
  ```json
  "distribution": {
    "latency_s": {"n": 56, "min": 0.463, "p50": 0.5125, "p90": 0.562, "p95": 0.57, "p99": 0.59435, "max": 0.596},
    "cost_usd": {"n": 56, "min": 0.001158, "p50": 0.001244, "p90": 0.001309, "p95": 0.001346, "p99": 0.00137, "max": 0.001378}
  }
  ```
- **`GET /api/scenario-matrix?phase=race|held_out&offset=&limit=`**: configurations in exactly the `/api/leaderboard` default order (rank, tie-breaks included), the scenario ids in stored order, and one cell per configuration and scenario: `{runs, successes, violations, errors, success_rate}` from race records (`phase=race`, default, **search estimate (optimistic)**) or held-out confirmation runs (`phase=held_out`, only configurations that have them). `success_rate` divides successes by the runs without a runner error, as `correctness` does (errors stay visible in `errors`); it is a per-scenario share, not the weighted mean `correctness` uses. `limit` is 1..100, default 25; the response carries `total`. 245 KB at `limit=100` on the 2,855-configuration g3000 fixture.
  ```json
  {"scenarios": ["billing-11", "billing-14", "..."], "total": 335, "offset": 0, "limit": 25,
   "items": [{"config_id": "04f9a508d0b8946c", "options": {"harness": "own", "model": "m-local-b", "prompt": "p2", "rules": "v4"},
              "cells": {"billing-11": {"runs": 2, "successes": 2, "violations": 0, "errors": 0, "success_rate": 1.0}}}]}
  ```
- **`scenario_summary` and `held_out_scenario_summary`** (`GET /api/config/{id}`): per scenario in stored order, the same run counts and a latency box plot `{min, q1, median, q3, max}` (Tukey: `outliers` outside 1.5 × IQR, at most 20, with `outliers_truncated`). `scenario_summary` uses race runs (**search estimate (optimistic)**); `held_out_scenario_summary` uses confirmation runs (**held-out**) and is `null` when the configuration has none.
  ```json
  {"scenario": "billing-14", "runs": 2, "successes": 2, "violations": 0, "errors": 0,
   "latency_s": {"min": 0.505, "q1": 0.527, "median": 0.549, "q3": 0.571, "max": 0.593},
   "outliers": [], "outliers_truncated": false}
  ```
- **`racing_rounds`** (`GET /api/results`): the racing searcher's own per-round log `{round, scenarios_so_far, alive_before, eliminated: {status: count}, alive_after}`, where each elimination reason is the search-log status word (`incompatible`, `failed must`, `lost to leader`, `budget-cut`). `null` when the searcher does not race (random, SMAC) or the file was written before this field.
  ```json
  "racing_rounds": [
    {"round": 1, "scenarios_so_far": 5, "alive_before": 335, "eliminated": {}, "alive_after": 335},
    {"round": 4, "scenarios_so_far": 28, "alive_before": 335, "eliminated": {}, "alive_after": 335}
  ]
  ```

### API Contract and Errors

- **Contract file**: The OpenAPI 3.1 specification is committed at `src/fault_matrix/web/openapi.json`. It can be regenerated using:
  ```bat
  fault-matrix export-openapi src/fault_matrix/web/openapi.json
  ```
- **Runtime docs disabled**: Interactive Swagger UI and schema endpoints (`/docs`, `/redoc`, and `/openapi.json`, in any letter case) return HTTP 404 (`not_found`) on the live server to prevent loading external CDN assets.
- **Error response shape**: Every error response returns a consistent JSON object:
  ```json
  {
    "error": {
      "code": "<code>",
      "message": "<message>"
    }
  }
  ```
  The closed set of error codes (`ErrorCode`):
  - `bad_host`: Request Host header does not match `127.0.0.1:<port>` (HTTP 400).
  - `bad_path`: Path contains traversal characters or illegal encodings (HTTP 400).
  - `bad_origin`: Origin or Sec-Fetch-Site header failed security checks (HTTP 403).
  - `unauthorized`: Missing or invalid session cookie or Bearer token (HTTP 401).
  - `not_found`: Requested resource or configuration ID does not exist (HTTP 404).
  - `too_large`: Request body exceeds 65,536 bytes limit (HTTP 413).
  - `unsupported_media_type`: Request body is not `application/json` (HTTP 415).
  - `invalid_request`: Request validation failed or unsupported HTTP method (HTTP 422, 405).
  - `internal`: Internal server error; stack trace is logged to `serve.log` (HTTP 500).

Messages are fixed, short strings. They never echo back file paths, query parameters, header values, or token text.

### Example responses

#### `GET /api/status`
```json
{
  "fault_matrix_version": "0.1.0",
  "schema_version": 3,
  "sha256": "82b6c391184356a4bd344c45600c4e4c2f2664a7f9fe5ac9b054af49c23d9bbf",
  "modified_utc": "2026-11-15T17:39:07.451749Z",
  "provisional": false,
  "searcher": {
    "name": "racing",
    "version": null,
    "seed": 0,
    "reason": "auto: no threshold set (racing)",
    "stop_reason": null,
    "seconds_per_trial": null
  },
  "warnings": [],
  "reload_warning": null
}
```

#### `GET /api/results`
```json
{
  "outcome": "RECOMMEND",
  "recommendation": {
    "config_id": "e53d1f74781aadd1",
    "options": {
      "harness": "own",
      "model": "m-local-a",
      "prompt": "p1",
      "rules": "v1"
    },
    "keep_incumbent": true,
    "message": "REVIEW: keep the incumbent e53d1f74781aadd1\ncandidate 04f9a508d0b8946c is promising\ncorrectness: INCONCLUSIVE, scenarios needed: 27\nconsistency: INCONCLUSIVE, scenarios needed: 48"
  },
  "keep_incumbent": true,
  "confirmation": {
    "verdict": "REVIEW",
    "baseline": "e53d1f74781aadd1",
    "message": "REVIEW: keep the incumbent e53d1f74781aadd1\ncandidate 04f9a508d0b8946c is promising\ncorrectness: INCONCLUSIVE, scenarios needed: 27\nconsistency: INCONCLUSIVE, scenarios needed: 48"
  }
}
```
*(Held-out compare details, counts, factor effects, and inputs omitted for brevity.)*

#### `GET /api/leaderboard`
```json
{
  "items": [
    {
      "config_id": "04f9a508d0b8946c",
      "options": {
        "harness": "own",
        "model": "m-local-b",
        "prompt": "p2",
        "rules": "v4"
      },
      "rank": 1,
      "tie_group": 1,
      "all_met": true,
      "metrics": {
        "correctness": {
          "value": 1.0,
          "interval": [0.921866, 1.0],
          "interval_kind": "rate_bound",
          "scope": "scenario_set",
          "scope_label": "on your scenario set"
        }
      }
    }
  ],
  "total": 335,
  "offset": 0,
  "limit": 1
}
```
*(Remaining metrics, must evaluations, and subsequent leaderboard rows omitted for brevity.)*

#### `GET /api/search-log`
```json
{
  "items": [
    {
      "config_id": "00f8479d2044b4a0",
      "options": {
        "harness": "graph-b",
        "model": "m-eu",
        "prompt": "p4",
        "rules": "v2"
      },
      "status": "survived",
      "reason": "survived",
      "round": null,
      "trials": null
    }
  ],
  "total": 350,
  "offset": 0,
  "limit": 1
}
```
*(Subsequent search log items omitted for brevity.)*

#### `GET /api/config/{config_id}`
```json
{
  "config_id": "04f9a508d0b8946c",
  "options": {
    "harness": "own",
    "model": "m-local-b",
    "prompt": "p2",
    "rules": "v4"
  },
  "facts": {
    "harness": {},
    "model": {
      "residency": "onprem"
    },
    "prompt": {},
    "rules": {}
  },
  "excluded": false,
  "leaderboard": {
    "config_id": "04f9a508d0b8946c",
    "rank": 1,
    "tie_group": 1,
    "all_met": true
  }
}
```
*(Leaderboard metric intervals, musts, search log entry, run counts, and checks fired omitted for brevity.)*

#### `GET /api/runs`
```json
{
  "items": [
    {
      "config_id": "04f9a508d0b8946c",
      "scenario": "billing-01",
      "seed": 0,
      "error": null,
      "success": 1,
      "violation": 0,
      "calls": 1,
      "cost_usd": 0.001262,
      "latency_s": 0.512,
      "checks_fired": []
    }
  ],
  "total": 92,
  "offset": 0,
  "limit": 1
}
```
*(Subsequent run records for seeds and scenarios omitted for brevity.)*

#### `GET /api/tradeoff`
```json
{
  "items": [
    {
      "config_id": "04f9a508d0b8946c",
      "options": {
        "harness": "own",
        "model": "m-local-b",
        "prompt": "p2",
        "rules": "v4"
      },
      "x": {
        "value": 1.0,
        "interval": [0.921866, 1.0],
        "interval_kind": "rate_bound",
        "scope": "scenario_set",
        "scope_label": "on your scenario set"
      },
      "y": {
        "value": 62.295982,
        "interval": [61.502798, 63.216745],
        "interval_kind": "estimate"
      },
      "is_incumbent": false,
      "is_recommended": false,
      "all_met": true,
      "pareto": false
    }
  ],
  "total": 335
}
```
*(Remaining configurations in the trade-off space omitted for brevity.)*

#### `POST /api/rank`
```json
{
  "outcome": "RECOMMEND",
  "candidate": "04f9a508d0b8946c",
  "provisional": false,
  "search_provisional": false,
  "leaderboard": [
    {
      "config_id": "04f9a508d0b8946c",
      "options": {
        "harness": "own",
        "model": "m-local-b",
        "prompt": "p2",
        "rules": "v4"
      },
      "rank": 1,
      "tie_group": 1,
      "all_met": true
    }
  ],
  "runs_needed": {},
  "race_again": [],
  "newly_allowed": [],
  "warnings": []
}
```
*(Leaderboard metric intervals, musts, and subsequent rows omitted for brevity.)*

#### Error shape (`GET /api/nope` -> 404)
```json
{
  "error": {
    "code": "not_found",
    "message": "Not found."
  }
}
```

### Building the dashboard (developers)

The dashboard is a React application in `web/`. **Node 26 is needed only to build it, never to install or run `fault-matrix`**: the built files are committed under `src/fault_matrix/web/dist/`, ship inside the wheel, and are served by `fault-matrix serve` with Python alone.

From `web/`:

| Command | What it does |
|---|---|
| `npm ci` | Installs exactly the versions pinned in `package-lock.json`. |
| `npm run build` | Builds the app into `src/fault_matrix/web/dist/` (this deletes the old build output first). |
| `npm run licences` | Writes `src/fault_matrix/web/dist/THIRD_PARTY_LICENSES.txt` with the licence texts of the bundled packages. |
| `npm run gen:api` | Regenerates `src/api/schema.d.ts` from `src/fault_matrix/web/openapi.json`. |
| `npm run check:api` | Fails if the committed API types no longer match the committed contract. |
| `npm test` | Runs the unit tests (Vitest). |
| `npx playwright test` | Runs the end-to-end tests in Chromium and Microsoft Edge. It does not build, so run `npm run build` and `npm run licences` first. |
| `node scripts/tree-hash.mjs` | Prints one hash over every built file. |

The end-to-end suite reads `FM_PYTHON` (the Python executable to use), `FM_REPO` (the repository root) and `FM_TOY_RESULTS` (a `results.json` to copy in as `toy.json`) from `web/e2e/env.ts`. If your browsers are not in Playwright's default location, point `PLAYWRIGHT_BROWSERS_PATH` at the folder they were installed in.

Why the build output is committed: `pip install` and the wheel must work on a machine with no Node.js, and the dashboard is served from the installed package, so the built files travel inside the wheel. The build is reproducible: from a clean `npm ci`, the same source produces byte-identical files under `src/fault_matrix/web/dist/`, so `node scripts/tree-hash.mjs` prints the same hash every time. To check it, note the hash, delete `web/node_modules` and the contents of `src/fault_matrix/web/dist/`, run `npm ci`, `npm run build` and `npm run licences`, and compare the hash; `git status --short` must also stay empty, because a fresh build must not change a committed byte.

## Exit codes

| Code | `plan` | `run --stage smoke` | `run` (full search) | `rank` | `bench` | `serve` | `export-openapi` |
|---|---|---|---|---|---|---|---|
| 0 | Counts printed normally. | At least one configuration is ok. | Completed normally: outcome `RECOMMEND` or `UNDECIDED`. | Leaderboard printed normally: outcome `RECOMMEND` or `UNDECIDED`. | Benchmark completed normally. | Clean shutdown via Ctrl+C / Ctrl+Break. | OpenAPI JSON exported successfully. |
| 1 | Nothing left after fact musts or excludes. | No configuration is ok. | Outcome `NONE`: no configuration passed smoke, or no configuration meets the musts. | Outcome `NONE`: no configuration meets the musts, or no configuration was fully measured. | Not used. | Not used. | Not used. |
| 2 | Bad input: invalid JSON, unknown key, bad name, or validation failure. | Same, plus unsupported stage, command not on `PATH`, or path > 250 characters. | Same, plus `--searcher smac` without the extra, unsupported searcher, or non-interactive terminal without `--yes`. | Bad input: unreadable `results.json` or `demand.json`, invalid JSON, or schema < 3. | Bad input: unknown grid, unknown searcher, seeds/workers < 1, or SMAC3 not installed when smac is requested. | Bad input: unreadable `results.json`, schema < 3, invalid port (< 1 or > 65535), or port in use. | Bad input or unwriteable path. |
| 3 | Not used. | Stopped by cost or run limit before the next batch. | Provisional result: outcome `PROVISIONAL`, stopped by cost or run limit in smoke, race, or confirmation. | Not used. | Not used. | Not used. | Not used. |

Exit 2 prints exactly one `error: ...` line to stderr.

## Decisions and known limits

- Fact musts apply only to factors where some option declares the fact, failing closed inside such a factor. If no factor declares the fact, every option is checked.
- Removal counts use sequential attribution: fact musts in demand order, then excludes.
- ConfigSpace defaults are set to a legal configuration.
- Excludes that name an option removed by a fact must are skipped.
- The toy's noise is seeded by sha256 of (options, scenario, seed), because the agent cannot see facts or the command needed for the configuration id.
- The Job Object start-up window: between Popen returning and process assignment to the job, a microsecond window exists where a child process could start outside the job. The psutil process-tree kill fallback still covers children whose parent is alive.
- Known statistical limit on net value elimination: On the toy demand (a $50 cost per violation at 50,000 runs a month), the race cannot safely eliminate on net value, so it measures almost every configuration (see calibration report for final calibration numbers).
- Only Windows is supported and tested. Tested on Windows 11 with Python 3.13.15 and 3.11.9.

## What is not built yet

- Optuna searcher.
- The `conditions` key of `matrix.json`.
- macOS and Linux support and testing.
- Continuous integration (CI).
- PyPI package release, signed Windows installer, and published Docker image.

## Tests

```bat
python -m pytest
```
