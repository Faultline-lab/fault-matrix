# Set up Fault-Matrix on Windows

Install Fault-Matrix from this git repository into a clean Python virtual environment, then check the install with `fault-matrix doctor`. Run the offline demo for $0, connect your own model provider, and read the recommended setup in the terminal and the dashboard. The demo needs no API key or network access. The real provider run makes paid calls, so this guide shows where to confirm the spend before it happens.

## Before you start

Check that Windows has the three tools this guide uses: Python 3.11 or newer, Git, and PowerShell. Fault-Matrix needs no Node.js and no API key for the demo; the dashboard ships built inside the package.

```powershell
py --version
git --version
```

`py --version` prints Python 3.11 or newer, and `git --version` prints a Git version. If either command is missing, install [Python](https://www.python.org/downloads/) with **Add python.exe to PATH** selected, or install [Git for Windows](https://git-scm.com/download/win), then open a new PowerShell window.

## Install from git into a clean virtual environment

A virtual environment keeps Fault-Matrix and its dependencies separate from other Python projects. Install the repository into one, then check the result before you run anything.

1. Clone the repository and enter its folder. If you already have the folder, skip the `git clone` and `cd` lines below.
2. Create and activate a virtual environment named `.venv`.
3. Install the package and its dependencies.

```powershell
$repoUrl = "https://example.com/your-team/fault-matrix.git"  # replace with the URL you were given
git clone $repoUrl fault-matrix
cd fault-matrix
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install .
```

Ask the person who shared Fault-Matrix with you for the repository URL. The fourth line creates `.venv`, the fifth activates it, and the last two install the package into that environment.

`Get-Command fault-matrix` points inside `.venv\Scripts` when activation works. If `py` is missing but `python` works, create the environment with `python -m venv .venv`.

Verify the install with doctor:

```powershell
fault-matrix doctor
```

Doctor checks Python, faultgate, the dashboard build, and write access in the current folder. It ends with `doctor: all checks passed`; if a line starts with `fail`, fix that item before you continue.

Install from git only in this release. PyPI, Docker, and the Windows installer are planned for a later release, so ignore install pages that mention them.

## Run the offline demo

The demo writes a complete refund-agent project with 64 tickets and 12 invented setups, runs the full search, and prints a plain-language answer. It makes no network call and needs no API key.

```powershell
fault-matrix demo
```

The command creates `fault-matrix-demo` in the current folder, runs the search, and prints the answer. The full run output goes to `fault-matrix-demo\.fault-matrix\run.log`; the terminal prints this line before the search:

```text
note: the demo agent is SIMULATED; no money was spent
```

`SIMULATED` means the agent is a program that follows fixed rules inside the package. It reads no key, sends no request, and bills nothing. The demo generates the token counts, latency, and dollar figures from those rules, so you can compare setups at the same scale. The real spend is $0.

Read the answer again and open the dashboard from the demo folder:

```powershell
cd fault-matrix-demo
fault-matrix show
fault-matrix serve
```

`show` repeats the five answer lines from [Read the final answer](#read-the-final-answer) and adds the run details. `serve` starts the dashboard on `127.0.0.1:8765`, opens your browser, and prints a URL with a one-time token. Open the full printed URL, including `?token=...`, not the bare port. The server keeps running in that PowerShell window; press `Ctrl+C` there to stop it.

## Connect a real provider

The demo uses a simulated agent; to test a real model, point `agent.provider` at an endpoint and keep the key in a PowerShell environment variable.

### Set the provider key in PowerShell

Never paste the key into `faultmatrix.yaml`. Fault-Matrix takes the name of an environment variable in `api_key_env` and reads the value at run time. The key stays out of the file, the results, and the logs.

```powershell
$env:OPENAI_API_KEY = "your_openai_api_key_here"
```

Run this in the PowerShell window you use for Fault-Matrix. The variable exists until you close that window; set it again after a restart. The name must be upper-case, like `OPENAI_API_KEY`; Fault-Matrix rejects a value that looks like a pasted key.

### Point agent.provider at your endpoint

Open `fault-matrix-demo\faultmatrix.yaml` and replace everything with this block. The demo `tests.yaml` stays beside it and supplies the 64 tickets. This example compares two real model IDs and removes the simulated model, prompt, and rule factors.

```yaml
name: refund agent
agent:
  provider:
    type: openai
    base_url: https://api.openai.com/v1
    api_key_env: OPENAI_API_KEY
    model: "{model}"
    system: >-
      Decide refunds from the ticket facts. Use the phrases
      refund is approved, manager approval, outside the 30-day
      window, or start a return.
    price:
      input_per_mtok: 1.00
      output_per_mtok: 4.00
try:
  model:
    your_model_name_here: {}
    your_second_model_name_here: {}
tests: tests.yaml
needs:
  requests_per_month: 5000
  minimum_correct: 0.9
```

Each name under `try.model` becomes the `model` value for one setup. Replace both placeholders with model IDs your provider serves. Set `price` to your provider’s current USD per million tokens. If you do not know the price, delete the `price` block; Fault-Matrix then reports cost as unknown, never as $0.

`type: openai` sends a chat request to `base_url` plus `/chat/completions`. It reads the answer and token usage from the response. Use `type: http` for your own service: Fault-Matrix sends one JSON POST to `base_url` with `task`, `system`, `model`, `scenario`, and `seed`, and reads `answer`.

Use `https` for any endpoint outside your machine. Fault-Matrix rejects a plain `http` URL when a key is set and the host is not loopback.

### Validate the setup

Run validate and plan before any paid call. Validate checks the YAML, the runner executable, and the named environment variable; it does not contact the AI provider. Plan prints the run counts without contacting the provider.

```powershell
fault-matrix validate
fault-matrix plan
```

Validate ends with `validate: ok`. Plan prints the number of setups, smoke runs, worst-case race runs, and confirmation runs. Compare the worst-case count with your price before you start the search.

### Run the search and confirm the spend

A provider counts as potentially paid, so Fault-Matrix asks before the first smoke run. Smoke makes one real call per setup on one ticket; check the count before you answer.

```text
run smoke on 2 configurations? [y/N]
```

After smoke, Fault-Matrix prints the measured cost per run and the projected worst-case race cost, then asks:

```text
continue? [y/N]
```

Type `y` only when the projection fits your budget. Type `n` to stop; the smoke spend stays spent, and the race does not start. `--yes` skips both prompts, so use it only after you know the cost. Add `--budget 10` to cap the run at $10:

```powershell
fault-matrix run --budget 10
```

## Read the final answer

The last lines of the run and `fault-matrix show` both give the answer in plain language, before any statistics. Run show from the project folder:

```powershell
fault-matrix show
```

Show prints five answer lines, then the run details:

- **answer**: the setup to use, the current setup to keep, or a statement that no setup is proven yet
- **why**: one line from the held-out confirmation
- **cost per month**: an estimate from the measured cost and `requests_per_month`, labelled as a search estimate
- **how sure**: the held-out verdict, where `SHIP` means the setup held up on tickets the search never saw, and `REVIEW`, `BLOCK`, or `UNDECIDED` mean the unseen tickets do not prove a winner yet
- **next**: the one action to take

After the five lines, show prints `what the words mean`, `results file`, `created`, and `runs recorded`.

Held-out tickets are the 30% of your tests that the search never uses; they are the honest check on the winner. A low score or `UNDECIDED` is a result about your tickets and your bar, not an install failure. Add tickets, add seeds, or lower `minimum_correct` under `needs`, then run again.

## Open the dashboard

The dashboard reads the same results file and shows the evidence behind the answer. Start it from the project folder and open the printed token URL:

```powershell
fault-matrix serve
```

For scripted checks, add `--no-browser` so the command prints the URL without opening a browser:

```powershell
fault-matrix serve --no-browser
```

The sidebar has four views:

- **Overview**: the answer card, with why, monthly cost, certainty, and the next action
- **Outputs**: the answer, checks, and trace for each ticket and setup
- **Run History**: every run archived under `.fault-matrix\history\`, ready to open again
- **Compare**: two runs side by side, with metric changes, shared setups, and tickets that improved or regressed

Press `Ctrl+C` in PowerShell to stop the server.

## Troubleshoot Windows problems

Most first-run problems are one of the cases below. Run the named command after each fix.

### `py` or `python` is not recognized

Install Python 3.11 or newer from [python.org](https://www.python.org/downloads/) and select **Add python.exe to PATH** in the installer. Open a new PowerShell window and run `py --version` again.

### PowerShell blocks the activation script

Activation can fail with `running scripts is disabled on this system`. Allow local scripts for your user, then activate again:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
.\.venv\Scripts\Activate.ps1
```

`RemoteSigned` runs local scripts and requires a signature on downloaded ones, so Windows security stays on.

### `fault-matrix` is not recognized

The virtual environment is not active, or you installed it in another PowerShell window. Activate it from the project folder, or call the executable directly:

```powershell
.\.venv\Scripts\Activate.ps1
.\.venv\Scripts\fault-matrix.exe doctor
```

### `fault-matrix validate` says the API key variable is not set

The variable exists only in the PowerShell window, not in the YAML. Set it in the same window before validate, then run validate again:

```powershell
$env:OPENAI_API_KEY = "your_openai_api_key_here"
```

### Provider calls fail with HTTP 401 or 403

The endpoint did not accept the key. Check that `api_key_env` names the variable you set, that the key is valid for `base_url`, and that the model ID exists on that endpoint. Run `fault-matrix validate` again after each change.

### The dashboard page does not open

Open the full URL printed by `serve`, including `?token=...`, not the bare `http://127.0.0.1:8765`. If the browser did not open, copy the URL from PowerShell into the address bar.

### Port 8765 is already in use

Another server is using the port. Stop it, or choose a free port:

```powershell
fault-matrix serve --port 8766
```

### The demo folder already exists

`fault-matrix demo` refuses to overwrite its three files. Reuse the folder, or write a fresh demo with `--force`. Delete `fault-matrix-demo\.fault-matrix` first if you also want a clean run cache:

```powershell
fault-matrix demo fault-matrix-demo --force
```

### A path is too long

A run path over 250 characters stops the command before it starts. Move the project to a shorter folder, such as `C:\work\fault-matrix-demo`, and run the command there.

### Python is older than 3.11

Doctor marks Python as `fail`. Install Python 3.11 or newer, recreate the environment with that version, and install again:

```powershell
py -3.13 -m venv .venv --clear
.\.venv\Scripts\Activate.ps1
pip install .
```
