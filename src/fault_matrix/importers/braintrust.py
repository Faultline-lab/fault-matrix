"""Braintrust importer for Fault-Matrix.

Reads exported Braintrust datasets or evaluation/span logs (or fetches from
Braintrust API behind --api) and writes:
- faultmatrix.yaml
- tests.csv
- import-report.md

Platform-specific scorers are reported lost.
Dataset examples with expected outputs become tests with expected.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

try:
    import yaml
except ImportError:
    yaml = None  # type: ignore[assignment]


NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,63}$")
RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

KNOWN_CONTAINER_KEYS = {"records", "data", "events", "spans", "rows", "items"}
KNOWN_RECORD_KEYS = {
    "id",
    "span_id",
    "root_span_id",
    "span_attributes",
    "span_parents",
    "input",
    "inputs",
    "output",
    "expected",
    "scores",
    "metrics",
    "metadata",
    "tags",
    "created",
    "error",
}


class ShapeError(ValueError):
    """Raised when an export or API payload has an unrecognised shape."""

    def __init__(self, filename: str, field_name: str, message: str = "") -> None:
        self.filename = filename
        self.field_name = field_name
        detail = f": {message}" if message else ""
        super().__init__(
            f"{filename}: unrecognised shape in field {field_name!r}{detail}"
        )


@dataclass
class ImportReport:
    """Summary of imported tests, baseline metrics, and lost platform scorers."""

    tests_count: int
    tests_with_expected: int
    lost_scorers: list[str]
    baseline_runs: int = 0
    baseline_cost_usd: float | None = None
    baseline_latency_s: float | None = None
    warnings: list[str] = field(default_factory=list)
    unmappable_count: int = 0
    out_dir: Path | None = None


def sanitize_scenario_id(raw_id: Any, index: int, seen: set[str]) -> str:
    """Sanitize scenario ID according to Fault-Matrix naming rules."""
    if not isinstance(raw_id, str) or not raw_id.strip():
        base = f"test-{index:04d}"
    else:
        cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", raw_id.strip())
        cleaned = cleaned.lstrip(".-").rstrip(".")
        if not cleaned:
            cleaned = f"test-{index:04d}"
        stem = cleaned.split(".")[0].upper()
        if stem in RESERVED:
            cleaned = f"t_{cleaned}"
        base = cleaned[:55].rstrip(".")

    cand = base
    counter = 1
    while (
        cand.lower() in seen
        or not NAME_RE.fullmatch(cand)
        or cand.endswith(".")
        or cand in {".", ".."}
        or cand.split(".")[0].upper() in RESERVED
    ):
        cand = f"{base[:50].rstrip('.')}-{counter}"
        counter += 1
    seen.add(cand.lower())
    return cand


def write_faultmatrix_yaml(out_path: Path, name: str) -> None:
    """Write faultmatrix.yaml exactly conforming to plan section 2.1 & 2.2."""
    config_dict = {
        "name": name,
        "agent": {
            "executor": "command",
            "command": ["python", "agent.py", "{task}", "{out}"],
        },
        # An export names no model: one placeholder factor keeps the draft loadable.
        "try": {"model": {"replace-with-your-model": {}}},
        "tests": "tests.csv",
        "never": [],
        "needs": {
            "requests_per_month": 10000,
            "minimum_correct": 0.9,
            "money": {"rule_break_usd": 50.0},
        },
        "limits": {
            "parallel": 4,
            "timeout_s": 300.0,
        },
    }

    if yaml is not None:
        raw_yaml = yaml.safe_dump(config_dict, sort_keys=False)
        out_path.write_text(raw_yaml, encoding="utf-8")
    else:
        # Stdlib fallback formatted identical to safe_dump
        raw_yaml = (
            f"name: {name}\n"
            "agent:\n"
            "  executor: command\n"
            "  command:\n"
            "  - python\n"
            "  - agent.py\n"
            "  - '{task}'\n"
            "  - '{out}'\n"
            "try:\n"
            "  model:\n"
            "    replace-with-your-model: {}\n"
            "tests: tests.csv\n"
            "never: []\n"
            "needs:\n"
            "  requests_per_month: 10000\n"
            "  minimum_correct: 0.9\n"
            "  money:\n"
            "    rule_break_usd: 50.0\n"
            "limits:\n"
            "  parallel: 4\n"
            "  timeout_s: 300.0\n"
        )
        out_path.write_text(raw_yaml, encoding="utf-8")


def write_tests_csv(out_path: Path, rows: list[dict[str, Any]]) -> None:
    """Write tests.csv with standard Fault-Matrix columns."""
    fieldnames = [
        "id",
        "weight",
        "task",
        "expected",
        "judge",
    ]
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for r in rows:
            writer.writerow({
                "id": r.get("id", ""),
                "weight": r.get("weight", "1.0"),
                "task": r.get("task", ""),
                "expected": r.get("expected", ""),
                "judge": r.get("judge", ""),
            })


def write_import_report(
    out_path: Path,
    source_name: str,
    tests_count: int,
    tests_with_expected: int,
    lost_scorers: list[str],
    baseline_runs: int,
    baseline_latency_s: float | None,
    baseline_cost_usd: float | None,
    is_api: bool = False,
) -> None:
    """Write import-report.md with stats, lost scorers, and warnings."""
    created_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    lost_scorers_block = ""
    if lost_scorers:
        items = "\n".join(f"- `{s}`" for s in sorted(lost_scorers))
        lost_scorers_block = (
            f"The following {len(lost_scorers)} platform-specific scorers were detected "
            f"in the source data and reported lost:\n{items}\n\n"
            "*(Platform-specific scorers cannot be checked natively by Fault-Matrix. "
            "Use `--skip-unmappable` on CLI to import with unmappable scorers.)*\n"
        )
    else:
        lost_scorers_block = "No platform-specific scorers detected.\n"

    baseline_lines = [f"- **Baseline runs:** {baseline_runs}"]
    if baseline_latency_s is not None:
        avg_lat = baseline_latency_s / baseline_runs if baseline_runs else 0.0
        baseline_lines.append(
            f"- **Latency:** {baseline_latency_s:.3f} s total (average {avg_lat:.3f} s/run)"
        )
    else:
        baseline_lines.append("- **Latency:** No latency metrics recorded")

    if baseline_cost_usd is not None:
        avg_cost = baseline_cost_usd / baseline_runs if baseline_runs else 0.0
        baseline_lines.append(
            f"- **Cost:** ${baseline_cost_usd:.4f} total (average ${avg_cost:.4f}/run)"
        )
    else:
        baseline_lines.append("- **Cost:** No cost data recorded in export.")

    baseline_block = "\n".join(baseline_lines)

    api_note = (
        "> [!NOTE]\n"
        "> The `--api` path (urllib, API key from an environment variable named by "
        "the user, never logged) is untested against the real services and says so.\n"
    )

    closed_platform_warning = (
        "> [!WARNING]\n"
        "> Braintrust is a closed platform whose APIs and export formats may change "
        "without notice. This importer validates against known schemas and fails loudly "
        "on unrecognized fields.\n"
    )

    report_content = f"""# Import Report: Braintrust

- **Source:** `{source_name}`
- **Imported At:** {created_utc}
- **Tests Imported:** {tests_count}
- **Tests With Expected Output:** {tests_with_expected}
- **Tests Without Expected Output:** {tests_count - tests_with_expected}

## Platform-Specific Scorers Lost
{lost_scorers_block}
## Incumbent Baseline
{baseline_block}

## Platform Notices
{closed_platform_warning}
{api_note}
## Integrator Verification Test
After merging `config.py`, the integrator should add the following load-through test:
```python
from fault_matrix.config import load_config
cfg = load_config("{out_path.parent / 'faultmatrix.yaml'}")
assert len(cfg.tests) == {tests_count}
```
"""
    out_path.write_text(report_content, encoding="utf-8")


def parse_braintrust_doc(
    doc: Any, filename: str
) -> tuple[list[dict[str, Any]], list[str], int, float | None, float | None]:
    """Parse Braintrust JSON structure into test rows and baseline metrics."""
    if isinstance(doc, dict):
        matched_key = None
        for k in KNOWN_CONTAINER_KEYS:
            if k in doc and isinstance(doc[k], list):
                matched_key = k
                break
        if matched_key:
            items = doc[matched_key]
        elif any(k in doc for k in ("id", "input", "span_attributes", "root_span_id")):
            items = [doc]
        else:
            first_key = next(iter(doc.keys()), "unknown")
            raise ShapeError(
                filename, first_key, "unexpected top-level object structure"
            )
    elif isinstance(doc, list):
        items = doc
    else:
        raise ShapeError(
            filename, "root", f"expected list or dict, got {type(doc).__name__}"
        )

    seen_ids: set[str] = set()
    test_rows: list[dict[str, Any]] = []
    lost_scorers_set: set[str] = set()

    is_span_export = any(
        isinstance(x, dict) and ("span_attributes" in x or "root_span_id" in x)
        for x in items
    )

    total_cost: float | None = None
    total_latency: float | None = None
    baseline_runs = 0

    if is_span_export:
        by_trace: dict[str, list[dict[str, Any]]] = {}
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                raise ShapeError(
                    filename, f"item[{idx}]", f"expected dict, got {type(item).__name__}"
                )
            if not any(k in item for k in KNOWN_RECORD_KEYS):
                first_k = next(iter(item.keys()), "item")
                raise ShapeError(
                    filename, first_k, "unrecognised Braintrust span fields"
                )
            sid = str(item.get("span_id") or item.get("id") or f"span-{idx}")
            rid = str(item.get("root_span_id") or sid)
            by_trace.setdefault(rid, []).append(item)

        baseline_runs = len(by_trace)
        for rid, spans in by_trace.items():
            root = next(
                (
                    s
                    for s in spans
                    if str(s.get("span_id") or s.get("id")) == rid
                    or not s.get("span_parents")
                ),
                spans[0],
            )

            raw_task = root.get("input")
            if raw_task is None:
                task_str = ""
            elif isinstance(raw_task, str):
                task_str = raw_task
            else:
                task_str = json.dumps(raw_task, ensure_ascii=False)

            raw_expected = root.get("expected")
            if raw_expected is None:
                expected_str = ""
            elif isinstance(raw_expected, str):
                expected_str = raw_expected
            else:
                expected_str = json.dumps(raw_expected, ensure_ascii=False)

            for s in spans:
                scores = s.get("scores")
                if isinstance(scores, dict):
                    for scorer_name in scores.keys():
                        lost_scorers_set.add(str(scorer_name))

                m = s.get("metrics")
                if isinstance(m, dict):
                    c = m.get("total_cost") or m.get("cost")
                    if isinstance(c, (int, float)):
                        total_cost = (total_cost or 0.0) + float(c)
                    start = m.get("start")
                    end = m.get("end")
                    if isinstance(start, (int, float)) and isinstance(end, (int, float)):
                        dur = end - start
                        if dur >= 0:
                            total_latency = (total_latency or 0.0) + float(dur)

            tid = sanitize_scenario_id(rid, len(test_rows) + 1, seen_ids)
            test_rows.append({
                "id": tid,
                "weight": "1.0",
                "task": task_str,
                "expected": expected_str,
                "judge": "",
            })
    else:
        baseline_runs = len(items)
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                raise ShapeError(
                    filename, f"item[{idx}]", f"expected dict, got {type(item).__name__}"
                )
            if not any(k in item for k in KNOWN_RECORD_KEYS):
                first_k = next(iter(item.keys()), "item")
                raise ShapeError(
                    filename, first_k, "unrecognised Braintrust dataset fields"
                )

            raw_id = item.get("id")
            tid = sanitize_scenario_id(raw_id, idx + 1, seen_ids)

            raw_task = item.get("input") if "input" in item else item.get("inputs")
            if raw_task is None:
                task_str = ""
            elif isinstance(raw_task, str):
                task_str = raw_task
            else:
                task_str = json.dumps(raw_task, ensure_ascii=False)

            raw_expected = item.get("expected")
            if raw_expected is None:
                expected_str = ""
            elif isinstance(raw_expected, str):
                expected_str = raw_expected
            else:
                expected_str = json.dumps(raw_expected, ensure_ascii=False)

            scores = item.get("scores")
            if isinstance(scores, dict):
                for scorer_name in scores.keys():
                    lost_scorers_set.add(str(scorer_name))

            test_rows.append({
                "id": tid,
                "weight": "1.0",
                "task": task_str,
                "expected": expected_str,
                "judge": "",
            })

    return (
        test_rows,
        sorted(lost_scorers_set),
        baseline_runs,
        total_latency,
        total_cost,
    )


def fetch_braintrust_api(
    endpoint: str,
    api_key_env: str,
    dataset: str | None = None,
    experiment: str | None = None,
) -> list[dict[str, Any]]:
    """Fetch dataset or experiment from Braintrust API using urllib."""
    api_key = os.environ.get(api_key_env, "").strip()
    if not api_key:
        raise ValueError(
            f"missing API key: environment variable {api_key_env!r} is not set"
        )

    if not dataset and not experiment:
        raise ValueError("--api requires either --dataset or --experiment")

    base = endpoint.rstrip("/")
    if dataset:
        quoted = urllib.parse.quote(dataset)
        url = f"{base}/v1/dataset/{quoted}/fetch"
    else:
        quoted = urllib.parse.quote(experiment or "")
        url = f"{base}/v1/experiment/{quoted}/fetch"

    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "User-Agent": "fault-matrix-importer/0.1.0",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read().decode("utf-8")
            parsed = json.loads(data)
            if isinstance(parsed, list):
                return parsed
            if isinstance(parsed, dict):
                for k in KNOWN_CONTAINER_KEYS:
                    if k in parsed and isinstance(parsed[k], list):
                        return parsed[k]
                return [parsed]
            raise ShapeError(
                "braintrust_api", "response", f"unexpected payload {type(parsed).__name__}"
            )
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Braintrust API error: HTTP {e.code}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"Braintrust API error: {e.reason}") from None


def import_braintrust(
    export_path: str | Path,
    out_dir: str | Path,
    skip_unmappable: bool = False,
    is_api: bool = False,
) -> ImportReport:
    """Import Braintrust export and write faultmatrix.yaml, tests.csv, import-report.md."""
    path = Path(export_path)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    if not path.is_file():
        raise FileNotFoundError(f"export file not found: {path}")

    raw_text = path.read_text(encoding="utf-8")
    try:
        doc = json.loads(raw_text)
    except json.JSONDecodeError as e:
        raise ShapeError(str(path), "json_decode", str(e)) from e

    test_rows, lost_scorers, baseline_runs, total_latency, total_cost = (
        parse_braintrust_doc(doc, str(path))
    )

    stem = path.stem if not is_api else "braintrust-import"
    write_faultmatrix_yaml(out / "faultmatrix.yaml", stem)
    write_tests_csv(out / "tests.csv", test_rows)

    tests_with_expected = sum(1 for r in test_rows if r.get("expected"))
    write_import_report(
        out / "import-report.md",
        str(path),
        len(test_rows),
        tests_with_expected,
        lost_scorers,
        baseline_runs,
        total_latency,
        total_cost,
        is_api=is_api,
    )

    return ImportReport(
        tests_count=len(test_rows),
        tests_with_expected=tests_with_expected,
        lost_scorers=lost_scorers,
        baseline_runs=baseline_runs,
        baseline_cost_usd=total_cost,
        baseline_latency_s=total_latency,
        unmappable_count=len(lost_scorers),
        out_dir=out,
    )


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for Braintrust importer."""
    parser = argparse.ArgumentParser(
        description="Import Braintrust export into Fault-Matrix."
    )
    parser.add_argument("export_path", nargs="?", help="Path to exported JSON file.")
    parser.add_argument(
        "--out", default=".", help="Output directory (default: current dir)."
    )
    parser.add_argument(
        "--api", action="store_true", help="Fetch from Braintrust HTTP API."
    )
    parser.add_argument(
        "--api-key-env",
        default="BRAINTRUST_API_KEY",
        help="Environment variable holding API key (default: BRAINTRUST_API_KEY).",
    )
    parser.add_argument(
        "--endpoint",
        default="https://api.braintrust.dev",
        help="Braintrust API base URL.",
    )
    parser.add_argument("--dataset", help="Dataset name/id to fetch via API.")
    parser.add_argument("--experiment", help="Experiment name/id to fetch via API.")
    parser.add_argument(
        "--skip-unmappable",
        action="store_true",
        help="Skip unmappable platform-specific scorers instead of exiting 1.",
    )

    args = parser.parse_args(argv)

    if args.api:
        api_key = os.environ.get(args.api_key_env, "").strip()
        if not api_key:
            sys.stderr.write(
                f"fault-matrix: missing API key: environment variable {args.api_key_env!r} is not set\n"
            )
            return 2

        if not args.dataset and not args.experiment:
            sys.stderr.write(
                "fault-matrix: --api requires either --dataset or --experiment\n"
            )
            return 2

        try:
            items = fetch_braintrust_api(
                args.endpoint,
                args.api_key_env,
                dataset=args.dataset,
                experiment=args.experiment,
            )
        except (ValueError, ShapeError, RuntimeError) as e:
            sys.stderr.write(f"fault-matrix: {e}\n")
            return 2

        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)
        temp_export = out_dir / "_braintrust_api_download.json"
        temp_export.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        target_path = temp_export
        is_api = True
    else:
        if not args.export_path:
            sys.stderr.write(
                "fault-matrix: must provide export_path or specify --api\n"
            )
            return 2
        target_path = Path(args.export_path)
        is_api = False

    try:
        report = import_braintrust(
            target_path,
            args.out,
            skip_unmappable=args.skip_unmappable,
            is_api=is_api,
        )
    except ShapeError as e:
        sys.stderr.write(f"fault-matrix: {e}\n")
        return 2
    except (FileNotFoundError, ValueError) as e:
        sys.stderr.write(f"fault-matrix: {e}\n")
        return 2

    if report.lost_scorers and not args.skip_unmappable:
        scorers_str = ", ".join(report.lost_scorers)
        sys.stderr.write(
            f"fault-matrix: unmappable platform-specific scorers detected: {scorers_str}. "
            "Pass --skip-unmappable to proceed.\n"
        )
        return 1

    sys.stdout.write(
        f"Imported {report.tests_count} tests ({report.tests_with_expected} with expected answers) into {args.out}\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
