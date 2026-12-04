"""Import Langfuse traces as the incumbent baseline and as prompt tests (Task 12).

The export is read through faultgate's Langfuse reader, so it accepts exactly the shapes
``faultgate --format langfuse`` accepts: trace objects with ``observations`` (the retired
``GET /api/public/traces/{id}`` shape) and observation rows grouped by ``traceId``
(``GET /api/public/v2/observations`` pages in camelCase, blob exports in snake_case).

A trace is one sample of one setup. It supplies the incumbent's cost, latency and tool
calls, and its prompt as one test. It cannot supply an expected answer, a runner, demand
or variety, and the import report says so.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from faultgate.formats import load as load_traces

PLACEHOLDER_COMMAND = "replace-with-your-agent-command"
DEFAULT_REQUESTS_PER_MONTH = 10000
CSV_COLUMNS = ("id", "weight", "task", "expected")


@dataclass(frozen=True)
class TraceSummary:
    trace_id: str
    cost_usd: float | None
    latency_s: float | None
    tool_calls: int
    prompt_chars: int


@dataclass
class ImportReport:
    source: Path
    out_dir: Path
    traces: list[TraceSummary]
    rows: list[dict[str, Any]]
    warnings: list[str]
    written: dict[str, Path]


def _g(d: dict[str, Any], *keys: str, default: Any = None) -> Any:
    """First present key: Langfuse pages are camelCase, blob exports snake_case."""
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _items(doc: Any) -> list[Any]:
    if isinstance(doc, list):
        return doc
    if isinstance(doc, dict):
        for k in ("data", "traces", "observations", "runs", "events", "spans"):
            if isinstance(doc.get(k), list):
                return doc[k]
        return [doc]
    return []


def _observation_cost(o: dict[str, Any]) -> float | None:
    details = _g(o, "costDetails", "cost_details", default={}) or {}
    total = _num(_g(details, "total")) if isinstance(details, dict) else None
    return total if total is not None else _num(_g(o, "totalCost", "total_cost"))


def _costs(doc: Any) -> dict[str, float | None]:
    """Cost per trace id from the raw export.

    faultgate reads cost from ``costDetails`` only; v2 observation rows carry
    ``totalCost`` at the top level, so the baseline needs the raw values.
    """
    items = [x for x in _items(doc) if isinstance(x, dict)]
    if items and "observations" in items[0]:
        out: dict[str, float | None] = {}
        for trace in items:
            tid = str(_g(trace, "id", default=""))
            total = _num(_g(trace, "totalCost", "total_cost"))
            if total is None:
                parts = [_observation_cost(o) for o in trace.get("observations") or [] if isinstance(o, dict)]
                parts = [p for p in parts if p is not None]
                total = sum(parts) if parts else None
            out[tid] = total
        return out
    sums: dict[str, float] = {}
    for row in items:
        cost = _observation_cost(row)
        if cost is not None:
            tid = str(_g(row, "traceId", "trace_id", default=""))
            sums[tid] = sums.get(tid, 0.0) + cost
    return sums


def _models(doc: Any) -> set[str]:
    models: set[str] = set()
    for x in _items(doc):
        if not isinstance(x, dict):
            continue
        observations = x.get("observations") if "observations" in x else [x]
        for o in observations or []:
            if isinstance(o, dict) and isinstance(o.get("model"), str) and o["model"].strip():
                models.add(o["model"].strip())
    return models


def _files(source: Path) -> list[Path]:
    if source.is_dir():
        files = sorted(source.rglob("*.json"))
    elif source.is_file():
        files = [source]
    else:
        raise ValueError(f"{source}: no such file or directory")
    if not files:
        raise ValueError(f"{source}: no *.json export files found")
    return files


def _option_name(model: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "-", model).strip("-.")


def _config(name: str, models: set[str]) -> dict[str, Any]:
    config: dict[str, Any] = {
        "name": name,
        "agent": {"command": [PLACEHOLDER_COMMAND]},
        "current": {},
        "try": {},
        "tests": "tests.csv",
        "never": [],
        "needs": {"requests_per_month": DEFAULT_REQUESTS_PER_MONTH},
        "limits": {},
    }
    options = {_option_name(m): {} for m in sorted(models)}
    options.pop("", None)
    if options:
        config["current"] = {"model": next(iter(options))}
        config["try"] = {"model": options}
    return config


def _baseline(summaries: list[TraceSummary]) -> list[str]:
    lines = ["## Incumbent baseline", "",
             "One line per real run. Cost is Langfuse's reported cost; latency is the trace's own "
             "duration; tool calls are the executed tool steps.", ""]
    for t in summaries:
        cost = f"{t.cost_usd:.6f}" if t.cost_usd is not None else "unknown (no cost recorded by Langfuse)"
        latency = f"{t.latency_s:.3f}" if t.latency_s is not None else "unknown"
        lines.append(f"- trace `{t.trace_id}`: cost_usd={cost}, latency_s={latency}, "
                     f"tool_calls={t.tool_calls}, prompt_chars={t.prompt_chars}")
    known = [t.cost_usd for t in summaries if t.cost_usd is not None]
    if known:
        lines.append(f"- total: {len(summaries)} traces, cost_usd={sum(known):.6f} across "
                     f"{len(known)} with a cost and {len(summaries) - len(known)} without")
    else:
        lines.append(f"- total: {len(summaries)} traces, no cost recorded by Langfuse")
    return lines


def _report(source: Path, summaries: list[TraceSummary], rows: list[dict[str, Any]],
            warnings: list[str]) -> str:
    with_prompt = sum(1 for t in summaries if t.prompt_chars)
    lines = [
        "# Langfuse import report",
        "",
        f"Source: `{source}`",
        f"Traces: {len(summaries)} ({with_prompt} with a prompt, {len(summaries) - with_prompt} without)",
        f"Tests written: {len(rows)} -> `tests.csv`",
        "",
        *_baseline(summaries),
        "",
        "## What a trace cannot supply",
        "",
        "- **No expected answers.** A trace records what happened, not what should have happened, "
        "so every `expected` cell is empty. Langfuse scores are numbers, booleans or categories, "
        "not answers, and none is turned into one.",
        "- **One sample of one setup.** These traces are the incumbent setup only; they cannot "
        "supply variety. The `model` options in `try` are only the models these traces ran "
        "(absent if the export names none) - add the setups you want to compare.",
        "- **No runner.** Langfuse observes; it does not execute. `agent.command` is a placeholder "
        "to replace with your agent command (or point `agent.executor` at a Promptfoo config).",
        f"- **No demand.** `needs.requests_per_month` is the init default "
        f"({DEFAULT_REQUESTS_PER_MONTH}); a trace cannot supply your volume.",
        "- **No never rules.** Traces show behaviour, not the policy it must not break.",
        "",
        "## Notes",
        "",
        "- Read as a Langfuse export: trace objects with `observations`, or v2 observation rows "
        "grouped by `traceId`. The trace read API (`GET /api/public/traces`) was retired on "
        "2026-11-16; v2 observation rows are the current shape.",
        "- No assertion is imported, so nothing is dropped and no unmappable exit applies. "
        "`expected` and `judge` are empty by construction.",
        "",
    ]
    if warnings:
        lines += ["## Warnings", "", *(f"- {w}" for w in warnings), ""]
    return "\n".join(lines)


def import_langfuse(export_path: str | Path, out_dir: str | Path) -> ImportReport:
    """Write ``faultmatrix.yaml``, ``tests.csv`` and ``import-report.md`` from a Langfuse export."""
    source = Path(export_path)
    out = Path(out_dir)
    costs: dict[str, float | None] = {}
    models: set[str] = set()
    traces = []
    warnings: list[str] = []
    seen: set[str] = set()

    for path in _files(source):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise ValueError(f"{path.name}: could not read the export: {e}") from e
        try:
            loaded = load_traces(path, "langfuse")
        except ValueError as e:
            raise ValueError(f"{path.name}: {e}") from e
        for tid, cost in _costs(doc).items():
            if tid not in costs or (costs[tid] is None and cost is not None):
                costs[tid] = cost
        models |= _models(doc)
        for trace in loaded:
            if trace.trace_id in seen:
                warnings.append(f"duplicate trace id {trace.trace_id} in {path.name}, kept the first")
                continue
            seen.add(trace.trace_id)
            traces.append(trace)

    summaries: list[TraceSummary] = []
    for trace in traces:
        prompt = trace.prompt
        summary = TraceSummary(
            trace_id=trace.trace_id,
            cost_usd=costs.get(trace.trace_id),
            latency_s=trace.latency_ms / 1000 if trace.latency_ms is not None else None,
            tool_calls=len(trace.steps),
            prompt_chars=len(prompt),
        )
        summaries.append(summary)
        if summary.cost_usd is None:
            warnings.append(f"trace {trace.trace_id}: no cost recorded")
        if not prompt.strip():
            warnings.append(f"trace {trace.trace_id}: no prompt in the export, not written as a test")
    if not models:
        warnings.append("no model found on the traces; add a factor under try: before running")

    rows = [
        {"id": f"lf-{hashlib.sha1(t.trace_id.encode()).hexdigest()[:8]}", "weight": 1,
         "task": trace.prompt, "expected": ""}
        for t, trace in zip(summaries, traces)
        if trace.prompt.strip()
    ]

    out.mkdir(parents=True, exist_ok=True)
    config_path = out / "faultmatrix.yaml"
    tests_path = out / "tests.csv"
    report_path = out / "import-report.md"
    config_path.write_text(
        yaml.safe_dump(_config(f"langfuse-{source.stem}", models), sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    with tests_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(CSV_COLUMNS)
        for row in rows:
            writer.writerow([row[c] for c in CSV_COLUMNS])
    report_path.write_text(_report(source, summaries, rows, warnings), encoding="utf-8")

    return ImportReport(
        source=source,
        out_dir=out,
        traces=summaries,
        rows=rows,
        warnings=warnings,
        written={"config": config_path, "tests": tests_path, "report": report_path},
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m fault_matrix.importers.langfuse",
        description="Import a Langfuse trace export as an incumbent baseline and prompt tests.",
    )
    parser.add_argument("export", help="a Langfuse export JSON file, or a directory of *.json exports")
    parser.add_argument("--out", default=".", help="directory for faultmatrix.yaml, tests.csv and import-report.md")
    args = parser.parse_args(argv)
    try:
        report = import_langfuse(args.export, args.out)
    except (OSError, ValueError) as e:
        print(f"langfuse import: {e}", file=sys.stderr)
        return 2
    for warning in report.warnings:
        print(f"langfuse import: warning: {warning}", file=sys.stderr)
    print(f"langfuse import: {len(report.rows)} tests from {len(report.traces)} traces -> {report.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
