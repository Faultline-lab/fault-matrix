<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/logo-dark.svg">
    <img alt="Fault-Matrix" src="docs/images/logo.svg" width="308" height="64">
  </picture>
</h1>

<div align="center">
  <p>Find the cheapest AI setup that still does the job, and how sure it is.</p>

  <p>
    <a href="https://github.com/Faultline-lab/fault-matrix/actions/workflows/ci.yml"><img src="https://github.com/Faultline-lab/fault-matrix/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache--2.0-007657" alt="License: Apache-2.0"></a>
    <a href="#get-started"><img src="https://img.shields.io/badge/Python-3.11%20%7C%203.13-3776AB" alt="Python 3.11 | 3.13"></a>
    <a href="docs/SETUP.md"><img src="https://img.shields.io/badge/Platform-Windows-0078D4" alt="Platform: Windows"></a>
  </p>

  <p>
    <a href="#get-started">Quick start</a> ·
    <a href="docs/SETUP.md">Setup guide</a> ·
    <a href="docs/REFERENCE.md">Reference</a> ·
    <a href="CONTRIBUTING.md">Contributing</a> ·
    <a href="CHANGELOG.md">Changelog</a>
  </p>
</div>

Find the cheapest AI setup that meets your quality and safety rules. Fault-Matrix tests combinations of models, prompts, rule sets, and runtime settings against your tasks, drops weak setups early, and confirms the winner on held-out tests. You get a plain-language answer (`SHIP`, `HOLD`, or `UNDECIDED`) showing what to ship, what it costs each month, and how sure the data is.

## The problem

Shipping an AI workflow requires choosing a model, a prompt, a rule set, and configuration settings. Most teams pick one setup by gut feel or by running a handful of manual checks.

Manual testing breaks down as soon as options multiply:

- **Combinations explode**: 3 models, 4 prompts, and 3 rule sets create 36 setups, and running 50 test tickets twice on each setup requires 3,600 runs.
- **Public leaderboards miss your rules**: a general benchmark score does not measure your domain tasks, latency caps, or internal policy rules.
- **Small checks hide expensive mistakes**: teams either overpay for a flagship model when a mid-tier setup works, or ship a cheaper setup that breaks policy on edge cases.

The built-in refund-assistant demo uses made-up sample models, prices, and tickets to show how it works. In that sample run, the flagship setup (`cortex-4-max`, fast prompt, strict rules) costs **$101.65 a month** for 5,000 tickets. A mid-tier setup (`orbis-2-pro`, careful prompt, strict rules) passes every check for **$4.48 a month**, saving **$97.17 a month** without dropping accuracy or breaking policy.

## What you get

Fault-Matrix puts a five-line plain-language decision above every chart and table, followed by run metadata and held-out confirmation.

Running `fault-matrix show` inside a completed demo folder prints example output such as:

```text
answer: use model=orbis-2-pro prompt=careful rules=strict
why: SHIP: recommend model=orbis-2-pro prompt=careful rules=strict over model=cortex-4-max prompt=fast rules=strict
cost per month: about $4.48 for 5000 calls a month; saves $97.17 a month against the current setup (search estimate)
how sure: held-out confirmation SHIP: it held up on tests the search did not see
next: ship it, or open the dashboard: fault-matrix serve ".fault-matrix\results.json"
what the words mean: SHIP means the setup held up on tests the search never saw; HOLD means keep your current setup for now; UNDECIDED means the tests cannot tell the setups apart yet
results file: .fault-matrix\results.json
runs recorded: 1004
```

Each line answers one operational question:

- **Answer**: names the winning setup to use, tells you to keep your current setup, or states that the tests cannot tell the setups apart yet
- **Why**: summarizes the held-out comparison against your current setup or the runner-up
- **Cost per month**: scales measured run cost to your monthly request volume and shows monthly savings against your current setup
- **How sure**: reports the held-out confirmation verdict so you know whether unseen tests back the search winner
- **Next**: gives the single next action, whether to ship, open the dashboard, or add more test tasks

Three verdict labels keep decisions honest:

- **`SHIP`**: the winning setup passed every requirement and held up on held-out tests the search never saw
- **`HOLD`**: keep your current setup for now because the candidate failed a check or could not beat it on held-out tests
- **`UNDECIDED`**: the test set is too small or noisy to separate close setups with statistical confidence

### Metrics measured on every run

Fault-Matrix scores every completed trace locally using `faultgate` across nine metrics:

- **Quality and consistency**: `correctness` (scenario-weighted pass rate) and `consistency` (chance that repeated runs on a task all pass)
- **Safety**: `violation_rate` (policy breaks per run, judged by exact one-sided confidence bounds)
- **Speed and approach**: `latency_mean_s`, `latency_p95_s`, and `calls_per_run` (tool-call count)
- **Unit economics**: `cost_per_run_usd`, `monthly_cost_usd`, and `net_value_per_month` (combining task value, failure cost, policy-break cost, and token spend)

## How it works

Fault-Matrix runs locally on your machine and caches every completed trace under `.fault-matrix\runs\` so you never pay twice for the same run.

```mermaid
flowchart LR
    A["1. Describe options and needs"] --> B["2. Drop impossible setups free"]
    B --> C["3. Smoke test one task each"]
    C --> D["4. Race survivors and cut losers early"]
    D --> E["5. Confirm winner on held-out tests"]
    E --> F["6. Answer with cost and confidence"]
```

Follow the six stages from configuration to decision:

1. **Describe options and needs**: list your models, prompts, rule sets, test tasks, hard limits (such as data residency or minimum correctness), and monthly volume in `faultmatrix.yaml`.
2. **Drop impossible options for free**: before starting a single process, Fault-Matrix removes setups that break fact rules (such as a US-hosted model when data must stay in the European Union (EU)) or explicit `exclude` pairs.
3. **Smoke test and check cost**: Fault-Matrix runs each surviving setup once on one task, drops setups that error out, measures real cost per run, and asks before starting the search.
4. **Race survivors early**: the racing searcher evaluates surviving setups in doubling rounds on the race split (70% of scenarios) and drops setups that fail requirements or lose to the leader with statistical confidence.
5. **Confirm on held-out tests**: the top setup runs alongside your current setup (or runner-up) on the remaining 30% of scenarios that the search never saw, producing a paired `SHIP`, `REVIEW`, or `BLOCK` verdict.
6. **Read the decision and evidence**: inspect the plain-language answer in the terminal with `fault-matrix show` or explore traces, bounds, and trade-offs in the local dashboard.

### Check counts before spending anything

Running `fault-matrix plan` inspects your grid, scenario split, and sample size without calling any model. On the demo project, `plan` prints this output:

```text
combinations: 12
removed by fact must "residency in [eu]": 0
removed by exclude: 0
configurations left: 12
scenarios: 64 (race 44, held-out 20)
smoke runs: 12
worst-case race runs: 1056 (12 configurations x 44 race scenarios x 2 seeds)
confirmation runs: 120 (2 x 20 held-out scenarios x 3 seeds)
clean runs needed for violation_rate <= 0.05 at 95% confidence: 59
incumbent: model=cortex-4-max prompt=fast rules=strict passes the fact musts
scope "on your scenario set": pools runs across your scenario set
scope "on tasks like these": treats each scenario as one unit to generalize to tasks like these
more seeds improve only 'on your scenario set'; only more scenarios improve 'on tasks like these'
rate need: correctness (limit 0.1, alpha 0.025, deciding scope: on your scenario set)
race set (88 runs): zero-failure need 36; best possible 0.0411; 80% power: about 584 at 2/3 limit, about 115 at 1/3 limit
can be certified at this size
held-out set (60 runs): zero-failure need 36; best possible 0.0596; 80% power: about 584 at 2/3 limit, about 115 at 1/3 limit
can be certified at this size
decidable, but only a clearly better option will pass: about 292 tests give an 80% chance when it is close
rate need: violation_rate (limit 0.05, alpha 0.05, deciding scope: on your scenario set)
race set (88 runs): zero-failure need 59; best possible 0.0335; 80% power: about 900 at 2/3 limit, about 181 at 1/3 limit
can be certified at this size
held-out set (60 runs): zero-failure need 59; best possible 0.0487; 80% power: about 900 at 2/3 limit, about 181 at 1/3 limit
can be certified at this size
decidable, but only a clearly better option will pass: about 450 tests give an 80% chance when it is close
```

Every rate bound is computed in two scopes: **on your scenario set** (noise across repeated seeds on your test cases) and **on tasks like these** (generalization to unseen tasks). Adding seeds tightens the first scope; only adding more test scenarios tightens the second.

### What stays cached on disk

Fault-Matrix stores all local artifacts inside a `.fault-matrix\` folder beside `faultmatrix.yaml`:

- **`.fault-matrix\runs\`**: stores each completed trace keyed by command hash, setup ID, scenario, and seed so re-running after a stop or demand change never repeats paid calls
- **`.fault-matrix\results.json`**: holds the complete search outcome, metrics, bounds, and per-run records read by `fault-matrix show`, `fault-matrix export`, and the dashboard
- **`.fault-matrix\history\`**: archives timestamped copies of previous `results.json` and trace index files so you can open or compare past runs anytime

## Get started

Install Fault-Matrix from this repository into a Python 3.11+ virtual environment on Windows, verify the install, and run the offline demo at $0 spend. The demo needs no API key and makes no network requests.

### 1. Install into a virtual environment

Clone the repository, create a clean virtual environment, and install the package from source:

```powershell
git clone https://github.com/Faultline-lab/fault-matrix.git
cd fault-matrix
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install .
fault-matrix doctor
```

`fault-matrix doctor` checks your Python version, `faultgate`, the packaged dashboard files, and write access in the current folder. It finishes with `doctor: all checks passed`.

### 2. Run the offline demo

Create and run the built-in simulated refund-assistant project (64 support tickets across 12 setups):

```powershell
fault-matrix demo
cd fault-matrix-demo
fault-matrix show
fault-matrix serve
```

`fault-matrix demo` writes `faultmatrix.yaml`, `tests.yaml`, and a local `README.md` into `fault-matrix-demo`, runs the simulated search, and prints the five-line answer. `fault-matrix show` repeats the answer anytime without re-running anything, and `fault-matrix serve` opens the dashboard in your browser.

### 3. Connect your own model provider

Once you have tried the offline demo, point `agent.provider` in `faultmatrix.yaml` at an OpenAI-compatible or custom HTTP endpoint. Keep your API key in a PowerShell environment variable (`$env:OPENAI_API_KEY`) and pass only the variable name in `api_key_env`:

```yaml
name: refund agent
agent:
  provider:
    type: openai
    base_url: https://api.openai.com/v1
    api_key_env: OPENAI_API_KEY
    model: "{model}"
    system: Decide refunds from the ticket facts.
    price:
      input_per_mtok: 1.00
      output_per_mtok: 4.00
try:
  model:
    your_first_model_here: {}
    your_second_model_here: {}
tests: tests.yaml
needs:
  requests_per_month: 5000
  minimum_correct: 0.9
```

Run validation and planning before any paid call, then run the search with a hard spending cap:

```powershell
fault-matrix validate
fault-matrix plan
fault-matrix run --budget 10
```

`fault-matrix validate` checks your `faultmatrix.yaml`, runner command, and environment variable names without contacting the provider. `fault-matrix run --budget 10` asks for confirmation before smoke runs and again after measuring real per-run cost before starting the race. Follow [the Windows setup guide](docs/SETUP.md) for full provider setup and troubleshooting.

### Common command-line interface (CLI) commands

Use these commands from your project folder:

| Command | What it does |
| --- | --- |
| `fault-matrix doctor` | Check Python 3.11+, `faultgate`, dashboard build, and write access |
| `fault-matrix demo` | Create and run the offline simulated refund-assistant demo |
| `fault-matrix validate` | Validate `faultmatrix.yaml`, command path, and key variable names |
| `fault-matrix plan` | Print space size, scenario split, and required sample counts |
| `fault-matrix run` | Run smoke test, racing or Sequential Model-Based Algorithm Configuration (SMAC) search, and held-out confirmation |
| `fault-matrix show` | Print the five-line answer and run metadata from `results.json` |
| `fault-matrix list` | List `results.json` files under a folder with outcomes |
| `fault-matrix export` | Export `results.json` to comma-separated values (CSV), JSON, Markdown, or JUnit XML |
| `fault-matrix serve` | Start the local web dashboard on `127.0.0.1` by default |

See [the technical reference](docs/REFERENCE.md) for every command, flag, and exit code (`0` decided, `1` no setup met requirements, `2` input error, `3` stopped at budget or run limit).

## The dashboard

Start the local web dashboard with `fault-matrix serve` (or `fault-matrix serve --no-browser` in scripts) to inspect the evidence behind the recommendation. The server ships built inside the Python package and requires no Node.js install. By default it listens only on `127.0.0.1` and prints a one-time token URL for your browser; `--host` with `--allow-network` opens it to the network.

![Fault-Matrix Overview dashboard showing the SHIP decision summary, monthly cost, and setup rankings](docs/images/overview.png)

Four core workspace and decision screens cover the main workflow:

- **Setup & Run** (`/setup`): create or edit `faultmatrix.yaml` through a four-step wizard or YAML editor, validate the setup, create the offline demo, and watch live search progress with pre-smoke and measured-cost spend confirmations
- **Overview** (`/`): read the five-part decision summary card (`Answer`, `Why`, `Cost per month`, `How sure`, `Next`), held-out KPI strip, and setup rankings table, with dense statistical diagnostics tucked into expandable sections
- **Runs** (`/runs`): browse every latest and archived evaluation run in the workspace, switch the active run, or select any two runs to compare
- **Compare Runs** (`/compare`): compare two runs side by side across metric deltas, shared configurations, and individual scenarios that improved or regressed

Additional exploration and reliability views in the sidebar let you inspect **Sweet spot**, **Release Assurance**, **Leaderboard**, **Outputs** (per-ticket answers and tool traces), **Trade-offs**, **Factor Effects**, **What-if Analysis** (live re-ranking without re-running models), **Stress & Reliability**, **Failure Analysis**, and **Experiments**.

### Local security defaults

The local server protects your evaluation data and application programming interface (API) keys while running on your workstation:

- **Loopback by default**: by default `fault-matrix serve` listens only on `127.0.0.1` (`--host` with `--allow-network` opens it to the network) and prints a single URL containing a one-time session token
- **Keys stay out of files**: `faultmatrix.yaml` stores only environment variable names (`api_key_env`), never secret values, and writes no keys into traces or logs
- **Read-only analysis views**: inspecting results, switching runs, and running **What-if Analysis** never launch model calls or charge your provider account

## Honest limits

Fault-Matrix surfaces uncertainty instead of hiding behind point averages, and the current release has clear boundaries:

- **Sample size for close setups**: telling close setups apart requires around 30 or more real test scenarios, and tight safety limits (such as under 0.1% violation rate at 95% confidence) need thousands of clean runs. When evidence is too thin, Fault-Matrix prints `UNDECIDED` rather than guessing a winner.
- **Real API spend**: connecting a live provider or LLM judge makes real paid API calls. Fault-Matrix runs `validate` and `plan` for free, asks before potentially paid smoke runs, prints measured smoke cost and projected worst-case race cost before searching, and stops before exceeding `--budget` (returning exit code 3).
- **Windows tested platform**: Windows 11 with Python 3.11 and 3.13 is the supported and tested environment today. macOS and Linux support are not yet verified.
- **Source install only**: Fault-Matrix is not yet published on PyPI, and the Docker image and Windows installer are not released yet. Install from this repository into a virtual environment as shown in [the Windows setup guide](docs/SETUP.md).

## Documentation

Read the guides and specifications in `docs/` for setup details, input schemas, and statistical rules:

- [Windows setup guide](docs/SETUP.md): install from git, run the offline demo, connect a live provider, and troubleshoot common Windows errors
- [Technical reference](docs/REFERENCE.md): JSON input schemas (`matrix.json`, `scenarios.json`, `demand.json`), runner contract, statistical bounds, racing and SMAC rules, `results.json` schema, CLI flags, dashboard API, and exit codes
- [Fault-Matrix product specification](docs/fault-matrix.md): architecture, searchers, decision layer, and acceptance criteria
- [Faultgate compare specification](docs/faultgate-compare.md): paired bootstrap comparison and `SHIP` / `REVIEW` / `BLOCK` verdict rules
- [Installation options](docs/install.md): pip wheel, Windows installer, and Docker build status
- [Documentation index](docs/README.md): complete directory of guides and specifications

## Licence

Fault-Matrix is licensed under the [Apache License 2.0](LICENSE). You can use, change, and share it, including for commercial work, if you keep the copyright and licence notices. The licence includes a patent grant.

Copyright 2026 Faultline Labs (Samir Sawarkar).

Third-party packages keep their own licences. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [NOTICE](NOTICE).
