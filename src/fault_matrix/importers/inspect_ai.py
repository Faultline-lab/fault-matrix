"""Import an Inspect AI eval log as Fault-Matrix tests (plan section 5.3, Task 11).

The log is read with `inspect_ai.log.read_eval_log` when the `[inspect]` extra is
installed. Without it, a `.json` log is parsed directly and an `.eval` log goes
through `inspect log dump`, so the import never needs the extra.
"""

from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass, field
from pathlib import Path
import subprocess
import sys
from typing import Any

import yaml

from fault_matrix.schemas import InputError, check_name

INSTALL_LINE = 'inspect_ai is not installed: pip install "fault-matrix[inspect]"'
# Standard Inspect scorers whose verdict is a string comparison against sample.target.
KEPT_SCORERS = frozenset({"match", "includes", "exact"})
MODEL_GRADED_SCORERS = frozenset({"model_graded_qa", "model_graded_fact"})


@dataclass(frozen=True)
class LostAssertion:
    """One assertion in the log that Fault-Matrix cannot check; never dropped silently."""

    sample: str
    assertion: str
    reason: str


@dataclass
class ImportReport:
    source: str
    rows: int
    kept: int
    lost: list[LostAssertion] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _one_line(value: object) -> str:
    text = " ".join(str(value).split())
    return text or type(value).__name__


def _as_dict(log: Any) -> dict[str, Any]:
    return log.model_dump(mode="json") if hasattr(log, "model_dump") else log


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InputError(f"cannot read Inspect log {path.name!r}: {_one_line(exc)}") from None


def _read_dump(path: Path) -> dict[str, Any]:
    try:
        proc = subprocess.run(
            ["inspect", "log", "dump", str(path)], capture_output=True, text=True
        )
    except FileNotFoundError:
        raise InputError(INSTALL_LINE) from None
    if proc.returncode != 0:
        raise InputError(
            f"inspect log dump failed for {path.name!r}: {_one_line(proc.stderr or proc.stdout)}"
        )
    try:
        return json.loads(proc.stdout)
    except ValueError as exc:
        raise InputError(
            f"inspect log dump gave no JSON for {path.name!r}: {_one_line(exc)}"
        ) from None


def _read_log(path: Path) -> dict[str, Any]:
    try:
        from inspect_ai.log import read_eval_log  # optional extra
    except ImportError:
        read_eval_log = None
    if read_eval_log is not None:
        try:
            return _as_dict(read_eval_log(str(path)))
        # inspect_ai raises its own reader errors; the CLI reports them as bad input.
        except Exception as exc:
            raise InputError(f"cannot read Inspect log {path.name!r}: {_one_line(exc)}") from None
    if path.suffix.lower() == ".json":
        return _read_json(path)
    return _read_dump(path)


def _target_text(target: Any) -> str:
    """The expected answer as text: str as-is, str list joined, anything else as JSON."""
    if isinstance(target, str):
        return target
    if isinstance(target, list) and all(isinstance(item, str) for item in target):
        return "\n".join(target)
    return json.dumps(target, ensure_ascii=False, sort_keys=True)


def _rows(log: dict[str, Any], report: ImportReport) -> list[dict[str, Any]]:
    samples = log.get("samples") or []
    if not samples:
        raise InputError("Inspect log has no samples: nothing to import")

    rows: list[dict[str, Any]] = []
    seen: dict[str, str] = {}
    for sample in samples:
        sample_id = check_name(str(sample.get("id")), "scenario")
        key = sample_id.lower()
        if key in seen:
            report.lost.append(
                LostAssertion(
                    sample_id,
                    f"epoch {sample.get('epoch')}",
                    "only one epoch is imported; multi-epoch reductions are lost",
                )
            )
            continue
        seen[key] = sample_id

        scores = sample.get("scores") or {}
        kept = [name for name in scores if name in KEPT_SCORERS]
        for name in scores:
            if name in KEPT_SCORERS:
                continue
            reason = (
                "model-graded scorer; Fault-Matrix cannot check it"
                if name in MODEL_GRADED_SCORERS
                else "custom scorer; Fault-Matrix cannot check it"
            )
            report.lost.append(LostAssertion(sample_id, name, reason))
        if not scores:
            report.lost.append(
                LostAssertion(
                    sample_id, "score", "sample carries no score, so the row has no expected answer"
                )
            )
        if sample.get("error"):
            report.lost.append(
                LostAssertion(sample_id, "error", _one_line(sample["error"]))
            )

        row: dict[str, Any] = {"id": sample_id, "weight": 1.0}
        if sample.get("input") is not None:
            row["task"] = sample["input"]
        if kept:
            row["expected"] = _target_text(sample.get("target"))
            report.kept += len(kept)
        rows.append(row)

    report.rows = len(rows)
    return rows


def _cell(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _escape(text: str) -> str:
    return _one_line(text).replace("|", "\\|")


def _report_markdown(report: ImportReport) -> str:
    lines = [
        "# Inspect AI import report",
        "",
        f"Source: `{report.source}`",
        "",
        f"Tests imported: {report.rows}",
        f"Assertions kept: {report.kept}",
        f"Assertions lost: {len(report.lost)}",
        "",
        "## Kept",
        "",
        "Standard Inspect scorers (`match`, `includes`, `exact`) compare the answer with "
        "`target`, so their sample `target` becomes the test's `expected` answer.",
        "",
        "## Lost",
        "",
    ]
    if report.lost:
        lines += [
            "Model-graded scorers are graded by a model, not by a string comparison with "
            "`target`, so Fault-Matrix cannot check them. They are listed here rather than "
            "silently dropped; pass `--skip-unmappable` to import the rest.",
            "",
            "| Test | Assertion | Why |",
            "|---|---|---|",
        ]
        lines += [
            f"| `{_escape(lost.sample)}` | `{_escape(lost.assertion)}` | {_escape(lost.reason)} |"
            for lost in report.lost
        ]
    else:
        lines.append("None: every assertion in this log can be checked.")
    lines += ["", "## Notes", ""]
    lines += [f"- {note}" for note in report.notes]
    return "\n".join(lines) + "\n"


def import_inspect(log_path: str | Path, out_dir: str | Path) -> ImportReport:
    """Write faultmatrix.yaml (tests only), tests.csv and import-report.md; return the report."""
    path = Path(log_path)
    out = Path(out_dir)
    report = ImportReport(source=path.name, rows=0, kept=0)
    log = _read_log(path)
    rows = _rows(log, report)

    eval_spec = log.get("eval") or {}
    model = eval_spec.get("model")
    report.notes += [
        "Solver code, sandbox state and multi-epoch reductions are not imported.",
        "These tests describe one run, not a set of options: add `agent`, `current` and "
        "`needs` to faultmatrix.yaml and run them with your own command.",
    ]
    if model:
        report.notes.append(f"Recorded model: `{model}` (one setup, not a factor).")
    if report.lost:
        report.notes.append(
            f"Rows from lost assertions are kept with their `task` only: "
            "no `expected` value is invented."
        )

    out.mkdir(parents=True, exist_ok=True)
    (out / "faultmatrix.yaml").write_text(
        "# Written by fault-matrix init --from inspect; replace agent.command and add your options.\n"
        + yaml.safe_dump(
            {
                "agent": {"command": ["replace-with-your-agent-command"]},
                "try": {"model": {"replace-with-your-model": {}}},
                "tests": rows,
                "needs": {
                    "requests_per_month": 10000,
                    "minimum_correct": 0.9,
                    "money": {"rule_break_usd": 50.0},
                },
            },
            sort_keys=False,
            allow_unicode=True,
        ),
        encoding="utf-8",
        newline="\n",
    )
    with (out / "tests.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh, fieldnames=["id", "weight", "task", "expected", "judge"]
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "id": row["id"],
                    "weight": row["weight"],
                    "task": _cell(row["task"]) if "task" in row else "",
                    "expected": row.get("expected", ""),
                    "judge": "",
                }
            )
    (out / "import-report.md").write_text(
        _report_markdown(report), encoding="utf-8", newline="\n"
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="fault-matrix init --from inspect",
        description="Import an Inspect AI eval log as Fault-Matrix tests.",
    )
    parser.add_argument("log_path", help="Inspect log file (.eval or .json)")
    parser.add_argument("--out", default=".", help="Directory for the imported files")
    parser.add_argument(
        "--skip-unmappable",
        action="store_true",
        help="Import anyway when an assertion cannot be checked",
    )
    args = parser.parse_args(argv)
    try:
        report = import_inspect(Path(args.log_path), Path(args.out))
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(
        f"imported {report.rows} tests ({report.kept} kept, {len(report.lost)} lost); "
        f"wrote faultmatrix.yaml, tests.csv and import-report.md to {args.out}"
    )
    if report.lost and not args.skip_unmappable:
        print(
            f"{len(report.lost)} assertion(s) cannot be checked: see import-report.md "
            "(pass --skip-unmappable to import anyway)",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
