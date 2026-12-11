# Contributing to Fault-Matrix

Fault-Matrix is licensed under the Apache License 2.0. By opening a pull request, you agree that your contribution is licensed under the same terms. See [LICENSE](LICENSE).

All participation follows the [Code of Conduct](CODE_OF_CONDUCT.md); report security problems privately as described in [SECURITY.md](SECURITY.md).

## Set up the development environment

Follow the [Windows setup guide](docs/SETUP.md) to install Python 3.11 or newer and create a virtual environment. For development, install the package in editable mode with the test extra:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

The dashboard lives in `web/` and needs Node.js 26 to run the frontend tests and build. The package ships a prebuilt dashboard, so Python-only changes do not need Node.js.

## Run the tests

Run the Python suite from the repository root:

```powershell
python -m pytest -q -m "not slow"
```

Run the frontend tests from `web/`:

```powershell
cd web
npm ci
npm test
```

## Report a problem or propose a change

Open an issue on the repository's GitHub page for a bug or a design question. Search the open issues first.

For a code change, fork the repository, create a branch, add or update tests, and open a pull request against `main`. Describe what changed and why, and link the issue it fixes. Keep each pull request focused on one change.

Do not include API keys, customer data, or internal build notes in issues or pull requests.
