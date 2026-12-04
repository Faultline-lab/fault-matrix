"""`fault-matrix init`: four questions, an optional judge, and `faultmatrix.yaml`.

The written file is the plan's section 2.2 form: `agent.command` as a placeholder to
edit, the four answers under `needs`, and no `judge` block unless the fifth answer
names an endpoint. `--from <tool>` hands the work to `fault_matrix.importers.<tool>`.
"""

from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path
import sys
from typing import Any, Callable

import typer
import yaml

from fault_matrix.cli import print_ascii

DEFAULT_REQUESTS_PER_MONTH = 10000
DEFAULT_MINIMUM_CORRECT = 0.90
DEFAULT_MISTAKE_USD = 50
# The answer words the plan's third question offers, and the residency facts each one allows.
WHERE_CHOICES: dict[str, list[str]] = {
    "eu": ["eu"],
    "us": ["us"],
    "on-premise": ["onprem"],
    "anywhere": [],
}
PLACEHOLDER_COMMAND = [
    sys.executable,
    "run_agent.py",
    "--scenario={scenario}",
    "--seed={seed}",
    "--out={out}",
]
STUB_NAME = "run_agent.py"
STUB_AGENT = '''"""Starter agent written by `fault-matrix init`: answers "ok" for every test.

Replace it with your own agent. It must exit 0 and write a trace to --out; this one
uses fault_matrix.trace so the file is in the format the runner reads.
"""

import argparse

from fault_matrix.trace import TraceRecord, write_trace


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--seed", default="0")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    write_trace(
        args.out,
        TraceRecord(
            task=args.scenario, answer="ok", agent="starter", scenario=args.scenario
        ),
    )


if __name__ == "__main__":
    main()
'''
# The split refuses fewer than 10 scenarios, so the starter carries 10 tiny tests.
STARTER_TESTS = 10
PROMPTFOO_NAMES = ("promptfooconfig.yaml", "promptfooconfig.yml", "promptfooconfig.json")
IMPORTERS = ("promptfoo", "inspect", "langfuse", "braintrust", "langsmith")
# The Inspect importer's module is named after Inspect's own package.
IMPORTER_MODULES = {"inspect": "inspect_ai"}
# shortcut: the packet for this task says exit 1; plan Task 7 says exit 2. Flip here if
# the plan wins after the merge.
EXISTS_EXIT = 1


def _ask_number(
    label: str, default: float, ok: Callable[[float], bool]
) -> float | int:
    """One numeric answer, re-asked until `ok`; a whole number is written as one."""
    while True:
        raw = typer.prompt(label, default=f"{default:g}").strip()
        try:
            value: float = float(raw)
        except ValueError:
            value = float("nan")
        if ok(value):
            return int(value) if value.is_integer() else value
        print_ascii(f"enter a number: {label}", file=sys.stderr)


def _ask_where() -> list[str]:
    """Where data may go: one of the four words, mapped to `data_may_go`."""
    while True:
        answer = typer.prompt(
            "Where data may go (eu / us / on-premise / anywhere)",
            default="anywhere",
        ).strip().lower()
        if answer in WHERE_CHOICES:
            return WHERE_CHOICES[answer]
        print_ascii("choose eu, us, on-premise or anywhere", file=sys.stderr)


def _ask_judge() -> dict[str, str] | None:
    """The optional judge: none (the default), or an endpoint, a key variable and a model."""
    answer = typer.prompt(
        "Which endpoint grades rule checks (none, or an OpenAI-compatible URL)",
        default="none",
    ).strip()
    if answer.lower() in ("", "none"):
        return None
    api_key_env = typer.prompt(
        "Name of the environment variable holding the key (empty for a local server)",
        default="",
    ).strip()
    model = typer.prompt("Model").strip()
    while not model:
        print_ascii("the judge needs a model", file=sys.stderr)
        model = typer.prompt("Model").strip()
    return {"base_url": answer, "api_key_env": api_key_env, "model": model}


def _config(
    requests_per_month: float | int,
    minimum_correct: float | int,
    data_may_go: list[str],
    mistake_usd: float | int,
    judge: dict[str, str] | None,
    script: Path,
) -> dict[str, Any]:
    """The `faultmatrix.yaml` document for these answers."""
    needs: dict[str, Any] = {
        "requests_per_month": requests_per_month,
        "minimum_correct": minimum_correct,
    }
    if data_may_go:
        needs["data_may_go"] = data_may_go
    needs["money"] = {"rule_break_usd": mistake_usd}
    command = [str(script.resolve()) if item == STUB_NAME else item for item in PLACEHOLDER_COMMAND]
    tests = [
        {"id": f"example-{i:02d}", "weight": 1, "task": f"example {i}", "expected": "ok"}
        for i in range(1, STARTER_TESTS + 1)
    ]
    return {
        "agent": {"command": command},
        "current": {"model": "stub"},
        "try": {"model": {"stub": {}}},
        "tests": tests,
        "needs": needs,
        **({"judge": judge} if judge is not None else {}),
    }


def _ask(script: Path) -> dict[str, Any]:
    return _config(
        _ask_number("Requests per month", DEFAULT_REQUESTS_PER_MONTH, lambda v: v > 0),
        _ask_number(
            "Minimum share correct", DEFAULT_MINIMUM_CORRECT, lambda v: 0 < v <= 1
        ),
        _ask_where(),
        _ask_number(
            "Cost of one serious mistake, USD", DEFAULT_MISTAKE_USD, lambda v: v >= 0
        ),
        _ask_judge(),
        script,
    )


def _defaults(script: Path) -> dict[str, Any]:
    return _config(
        DEFAULT_REQUESTS_PER_MONTH,
        DEFAULT_MINIMUM_CORRECT,
        WHERE_CHOICES["anywhere"],
        DEFAULT_MISTAKE_USD,
        None,
        script,
    )


def _write(path: Path, doc: dict[str, Any], force: bool) -> None:
    """Write the document; an existing file needs --force."""
    if path.exists() and not force:
        print_ascii(
            f"error: {path} already exists: add --force to overwrite", file=sys.stderr
        )
        raise typer.Exit(code=EXISTS_EXIT)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            yaml.safe_dump(doc, sort_keys=False, default_flow_style=False, allow_unicode=True),
            encoding="utf-8",
        )
    except OSError as e:
        print_ascii(f"error: cannot write {path}: {e.strerror or e}", file=sys.stderr)
        raise typer.Exit(code=2)


def _write_stub(path: Path, force: bool) -> None:
    """Write the starter agent next to the config; keep an existing one unless --force."""
    if path.exists() and not force:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(STUB_AGENT, encoding="utf-8")
    except OSError as e:
        print_ascii(f"error: cannot write {path}: {e.strerror or e}", file=sys.stderr)
        raise typer.Exit(code=2)


def _promptfoo_hint(path: Path) -> None:
    """Offer the one-time import when an eval config already sits beside the new file."""
    for name in PROMPTFOO_NAMES:
        found = path.parent / name
        if found.is_file():
            print_ascii(
                f"found {found.name}: convert it once with "
                f"`fault-matrix init --from promptfoo {found}`"
            )
            return


def _import(tool: str, source: Path | None, out: Path | None) -> None:
    """Hand the import to the tool's own ``main(argv) -> int``."""
    if source is None:
        print_ascii(f"error: --from {tool} needs a source file or directory", file=sys.stderr)
        raise typer.Exit(code=2)
    name = f"fault_matrix.importers.{IMPORTER_MODULES.get(tool, tool)}"
    try:
        found = importlib.util.find_spec(name) is not None
    except ModuleNotFoundError:
        found = False
    if not found:
        print_ascii(
            f"error: no importer for {tool!r}: known importers are {', '.join(IMPORTERS)}",
            file=sys.stderr,
        )
        raise typer.Exit(code=2)
    # An importer always overwrites its own three files, so there is no --force to pass on.
    argv = [str(source)] + (["--out", str(out)] if out is not None else [])
    code = importlib.import_module(name).main(argv)
    raise typer.Exit(code=code if isinstance(code, int) else 0)


def run(
    out: Path | None,
    yes: bool,
    force: bool,
    tool: str | None,
    source: Path | None,
) -> None:
    """The `init` command body: the wizard, or one importer."""
    if tool is not None:
        _import(tool, source, out)
        return
    if source is not None:
        print_ascii(f"error: unexpected argument {source}: --from <tool> takes a source", file=sys.stderr)
        raise typer.Exit(code=2)

    path = Path(out) if out is not None else Path("faultmatrix.yaml")
    script = path.parent / STUB_NAME
    if path.exists() and not force:
        print_ascii(
            f"error: {path} already exists: add --force to overwrite", file=sys.stderr
        )
        raise typer.Exit(code=EXISTS_EXIT)

    doc = _defaults(script) if yes else _ask(script)
    _write(path, doc, force)
    _write_stub(script, force)
    print_ascii(
        f"wrote {path} and {script.name}: run `fault-matrix plan`, then edit "
        "agent.command and tests"
    )
    _promptfoo_hint(path)
