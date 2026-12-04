# Fault-Matrix documentation

Use this index to find setup guides, specifications, and technical references inside `docs/`.

## User guides

Start here to install Fault-Matrix on Windows, run the offline demo, and connect your own model provider.

- [Windows setup guide](SETUP.md): install from git, run the offline demo, connect an OpenAI-compatible or HTTP provider, read results, and troubleshoot Windows issues
- [Installation options](install.md): status of pip wheel installation, the planned Windows installer, and the Dockerfile

## Technical reference

Use these documents when writing custom `matrix.json` or `demand.json` files, integrating custom scripts, or inspecting the dashboard API.

- [Technical reference](REFERENCE.md): input schemas, runner contract, Windows Job Object isolation, statistical bounds, racing and SMAC search, `results.json` schema, CLI flags, dashboard API endpoints, and exit codes

## Specifications

Read the design specifications for Fault-Matrix and its trace-comparison engine.

- [Fault-Matrix product specification](fault-matrix.md): architecture, searchers, decision layer, metrics, security boundaries, and acceptance criteria
- [Faultgate compare specification](faultgate-compare.md): paired bootstrap comparison, six evaluation dimensions, budgets, and verdict rules (`SHIP`, `REVIEW`, `BLOCK`)

## Licence

Fault-Matrix is licensed under the [Apache License 2.0](../LICENSE). Contributions use the same licence; see [CONTRIBUTING.md](../CONTRIBUTING.md) for the development setup and test commands.
