# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-12

The first public release.

### Added

- `fault-matrix demo`: creates and runs the offline simulated refund-assistant project at $0 cost, with no API key or network access.
- `fault-matrix plan`: reports the number of configurations, the race and held-out scenario split, the required sample size, and the 80% power figures without calling a model.
- `fault-matrix run`: runs the smoke stage, a racing or SMAC search with early elimination, and a held-out confirmation against the current setup or runner-up, under a spending budget.
- Plain-language decision output: `SHIP`, `HOLD`, or `UNDECIDED`, with the recommended setup, monthly cost and savings, held-out confidence, and the next action.
- `fault-matrix show`: prints the five-line answer and run metadata from `results.json` without re-running anything.
- `fault-matrix list`: lists the `results.json` files under a folder with their outcome and recommended setup.
- `fault-matrix export`: exports results as CSV, JSON, Markdown, or JUnit XML.
- `fault-matrix serve`: starts the local dashboard with Setup, Overview, Runs, and Compare screens, plus Sweet Spot, Release Assurance, Leaderboard, Outputs, Trade-offs, Factor Effects, What-if Analysis, Stress & Reliability, Failure Analysis, and Experiments views.
- `fault-matrix rank`: re-ranks fully measured configurations from `results.json` against a new demand file.
- `fault-matrix validate`: checks `faultmatrix.yaml`, the agent command, and the required API key environment variables without starting an agent.
- `fault-matrix doctor`: checks the Python version, `faultgate`, the packaged dashboard build, and write access in the current folder.
- Local trace cache and run history under `.fault-matrix\`, so completed runs are never paid for twice.
