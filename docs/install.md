# Install Fault-Matrix

Three ways in. Only **pip** works today. The Windows installer and the Docker image exist
as build files in this repository but are not released yet; their sections say what is
missing.

Fault-Matrix needs Python 3.11 or newer. Nothing here needs a compiler: every dependency
ships a wheel for Windows, macOS and Linux. Node.js is never required: the dashboard is
built and shipped inside the package.

## 1. Windows installer (planned, not released)

One `.exe`: no admin prompt, no Python on the machine needed.

What it contains:

- a private Python 3.11.9 runtime (the embeddable package from python.org),
- the `fault-matrix` wheel with the dashboard already inside,
- a Start-menu shortcut **Fault-Matrix**.

It installs under `%LOCALAPPDATA%\Programs\Fault-Matrix`, adds `fault-matrix` to your user
PATH, and does not touch the machine-wide PATH. AI keys are never asked for or stored by
the installer.

The shortcut makes a config if there is none (`fault-matrix init`), runs it once
(`fault-matrix run --yes`) if nothing has been run in your home folder, then starts the
dashboard (`fault-matrix serve`) and opens your browser on `127.0.0.1`.

Status:

- **Not built.** Inno Setup is not installed on the build machine, so
  `scripts\build-installer.ps1` only stages the runtime and checks the script's structure.
- **Unsigned.** Windows SmartScreen will warn the first time. Signing needs a certificate
  (open decision).
- **Size.** The staged runtime measures about 262 MB on disk, most of it scipy and numpy
  pulled in by ConfigSpace. The plan's "under 40 MB" is not met; that is a dependency
  question, not an installer one.

To build it (`scripts\build-installer.ps1`):

1. Needs Python 3.11+ on PATH and [Inno Setup 6.3 or newer](https://jrsoftware.org/isdl.php).
2. Downloads exactly two pinned files, printing each URL and checking its SHA-256:
   - `https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip`
   - `https://bootstrap.pypa.io/get-pip.py`
3. Builds the wheel from this checkout, installs it into the embedded runtime, proves
   `fault-matrix --help` runs, writes the launcher, then compiles `installer\fault-matrix.iss`.
4. Writes `dist\fault-matrix-0.1.0-setup.exe`.

The wheel's dependencies come from PyPI at build time (TLS only, not hash-pinned). For an
air-gapped build, pre-download the wheels and use `pip install --no-index`.

## 2. pip (works today from the wheel)

Any OS with Python 3.11+:

```
python -m pip install fault-matrix
fault-matrix init            # four questions plus one optional, writes faultmatrix.yaml
fault-matrix run --yes       # runs the grid, decides, writes .fault-matrix/results.json
fault-matrix serve           # dashboard on http://127.0.0.1:8765
```

Installing works today. `init`, `run --yes` on a YAML config and `serve` with no argument
arrive with M5; until then pass the files explicitly as in the M4b docs.

A clean virtual environment is best:

```
python -m venv .venv
.venv\Scripts\pip install fault-matrix        # Windows
.venv/bin/pip install fault-matrix            # macOS / Linux
```

The package is not on PyPI yet: install the wheel file built from this repository
(`python -m pip install dist\fault_matrix-0.1.0-py3-none-any.whl`) or the name above once
it is published.

The optional search engine (SMAC) is a heavy extra and not in the base install:

```
python -m pip install "fault-matrix[smac]"
```

`fault-matrix serve` binds `127.0.0.1` only and is read-only. It prints a URL with a
one-time token; open that URL, not the bare port.

## 3. Docker (built here, not published)

The image has no model runtime, no Node and no secrets. Build it from this repository:

```
docker build -t fault-matrix .
```

Run a project folder that already has a config (results and `serve.log` are written into
it, so mount it read-write):

```
docker run --rm -v "%CD%":/work fault-matrix run --yes
docker run --rm -v "%CD%":/work -p 127.0.0.1:8765:8765 fault-matrix \
  serve --host 0.0.0.0 --allow-network --no-browser
```

A wildcard bind (`--host 0.0.0.0`) is refused unless `--allow-network` is given, so the flag
is not optional in a container; the image's default command already passes it. The container
prints a URL with a one-time token to its log: open `http://127.0.0.1:8765` on the publishing
host and paste the token (`docker logs <container>`), not the `0.0.0.0` address.

`-p 127.0.0.1:8765:8765` keeps the dashboard on your machine; do not publish `0.0.0.0` on
the host. In the container the process runs as an unprivileged user (uid 10001), so the
mounted folder must be writable by it. Keys stay in the environment, by variable name:

```
docker run --rm -e AGENT_API_KEY -v "%CD%":/work fault-matrix run --yes
```

A key value is never baked into the image and never written to the config; the config
names the environment variable, and `-e NAME` (without a value) passes it through.

Status:

- **The image is not built in this worktree.** The Docker CLI is installed but no engine
  (Docker Desktop or service) is present, so `docker build` fails at connect.
- **`serve --host` is in the code now** (default `127.0.0.1` unchanged). The Dockerfile's
  default command binds `0.0.0.0` with `--allow-network` and is covered by a test that parses
  that command through the CLI; the image itself is still not built here.

## What is not bundled

- **Node.js / Promptfoo.** The Promptfoo importer and executor need Node and Promptfoo
  installed on the machine that runs them. The installer does not add them.
- **An AI model runtime.** Fault-Matrix calls your agent; it does not host a model.
- **A judge endpoint.** A judge is optional and is an OpenAI-compatible URL you supply.
