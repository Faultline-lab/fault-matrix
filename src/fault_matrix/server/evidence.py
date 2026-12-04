"""Evidence views: the scenario x setup grid and one run's trace.

Every trace is read from the runs folder beside the served results file and only
from there. A candidate whose resolved path leaves that folder is refused, so a
query value (or a link planted in the tree) cannot read another file.

Runner layout (runner.out_path): ``<results folder>/runs/<command hash>/<config>/<scenario>/<seed>.json``,
with the task row's digest appended to the command hash when the run has one. ``trace-index.json`` beside
results.json names the exact trace, task file and expected answer each stored record used, and carries the
SHA-256 of the results bytes it belongs to; an index for other bytes is ignored. Without a usable index the
old lookup runs and refuses to guess between more than one matching trace.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import faultgate.formats

from fault_matrix.results import Record, Results
from fault_matrix.server import models

MAX_TEXT = 64 * 1024


def cap_text(text: str) -> tuple[str, bool]:
    """Cut text to 64 KiB of UTF-8 without splitting a character."""
    data = text.encode("utf-8")
    if len(data) <= MAX_TEXT:
        return text, False
    return data[:MAX_TEXT].decode("utf-8", "ignore"), True


def _canon(resolved: Path) -> Path:
    if os.name != "nt":
        return resolved
    text = str(resolved)
    if text.startswith("\\\\?\\UNC\\"):
        return Path("\\\\" + text[8:])
    if text.startswith("\\\\?\\"):
        return Path(text[4:])
    return resolved


def _resolved(path: Path) -> Path | None:
    try:
        return _canon(path.resolve(strict=True))
    except (OSError, ValueError, RuntimeError):
        return None


def _fm_root(results_path: Path) -> Path:
    """The .fault-matrix folder owning an active or archived results file."""
    p = Path(results_path)
    if p.parent.name == "history" and p.parent.parent.name == ".fault-matrix":
        return p.parent.parent
    return p.parent


def runs_root(results_path: Path) -> Path:
    """The one runs folder a served results file may read traces from."""
    return _canon((_fm_root(results_path) / "runs").resolve())


def tasks_root(results_path: Path) -> Path:
    """The one tasks folder a served results file may read task rows from."""
    return _canon((_fm_root(results_path) / "tasks").resolve())


def _stored_path(results_path: Path, root: Path, relative: Any) -> Path | None:
    """Resolve an index path from the owning .fault-matrix folder, refusing anything outside root."""
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        return None
    resolved = _resolved(_fm_root(results_path) / relative)
    if resolved is None or not resolved.is_relative_to(root):
        return None
    return resolved


def _results_sha256(results_path: Path) -> str | None:
    try:
        return hashlib.sha256(Path(results_path).read_bytes()).hexdigest()
    except OSError:
        return None


def _read_index_file(
    path: Path, results_sha256: str
) -> dict[tuple[str, str, int], dict[str, Any]] | None | str:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "missing"
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    expected = data.get("results_sha256")
    if not isinstance(expected, str) or expected != results_sha256:
        return None
    entries = data.get("records")
    if not isinstance(entries, list):
        return {}
    index: dict[tuple[str, str, int], dict[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        config_id, scenario, seed = entry.get("config"), entry.get("scenario"), entry.get("seed")
        if (
            isinstance(config_id, str)
            and isinstance(scenario, str)
            and isinstance(seed, int)
            and not isinstance(seed, bool)
        ):
            key = (config_id, scenario, seed)
            if key in index and index[key].get("trace") != entry.get("trace"):
                index[key] = {}  # two candidates: no answer rather than a guess
            elif key not in index:
                index[key] = entry
    return index


def load_index(
    results_path: Path, results_sha256: str | None = None
) -> dict[tuple[str, str, int], dict[str, Any]] | None:
    """The trace index keyed by run, or None when the served file has no usable index.

    For archived runs inside ``.fault-matrix/history/``, checks the sidecar
    ``<stem>.trace-index.json`` first and falls back to ``.fault-matrix/trace-index.json``.
    """
    if results_sha256 is None:
        results_sha256 = _results_sha256(results_path) or ""
    p = Path(results_path)
    root = _fm_root(p)
    candidates = [root / "trace-index.json"]
    if p.parent != root:
        candidates.insert(0, p.parent / f"{p.stem}.trace-index.json")
    for candidate in candidates:
        res = _read_index_file(candidate, results_sha256)
        if isinstance(res, dict):
            return res
    return None


_UNSET = object()


def find_trace(
    results_path: Path,
    config_id: str,
    scenario: str,
    seed: int,
    *,
    index: Any = _UNSET,
    results_sha256: str | None = None,
) -> Path | None:
    """The run's trace, or None when missing, outside the runs folder, or ambiguous.

    Pass ``index`` when a request already loaded it; ``None`` means it had no usable
    index and the fallback lookup runs. Without ``index`` it is loaded once here.
    """
    root = runs_root(results_path)
    if not root.is_dir():
        return None
    if index is _UNSET:
        index = load_index(results_path, results_sha256)
    if index is not None:
        entry = index.get((config_id, scenario, seed))
        return _stored_path(
            results_path, root, None if entry is None else entry.get("trace")
        )
    try:
        hashes = [path for path in root.iterdir() if path.is_dir()]
    except OSError:
        return None
    found: list[Path] = []
    for hash_dir in hashes:
        try:
            candidate = hash_dir / config_id / scenario / f"{seed}.json"
        except (TypeError, ValueError):
            continue
        resolved = _resolved(candidate)
        if resolved is None or not resolved.is_relative_to(root):
            continue
        if resolved.is_file():
            found.append(resolved)
    if len(found) != 1:
        return None
    return found[0]


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _text_or_json(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def scenario_order(results: Results) -> list[str]:
    """Race scenarios then held-out scenarios, each once, in stored order."""
    seen: set[str] = set()
    out: list[str] = []
    for scenario in (*results.inputs.race, *results.inputs.held_out):
        if scenario not in seen:
            seen.add(scenario)
            out.append(scenario)
    return out


def _phase_of(results: Results, scenario: str) -> str:
    return "held_out" if scenario in set(results.inputs.held_out) else "race"


def _trace_task(
    results: Results, results_path: Path, scenario: str, index: dict | None
) -> str | None:
    """The task text in one readable trace of the scenario, capped; None without a trace."""
    records = sorted(
        (record for record in results.records if record.scenario == scenario),
        key=lambda record: (record.error is not None, record.seed),
    )
    for record in records:
        path = find_trace(
            results_path, record.config_id, scenario, record.seed, index=index
        )
        if path is None:
            continue
        try:
            traces = _load_traces(path)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
        for trace in traces:
            if trace.prompt:
                return cap_text(trace.prompt)[0]
    return None


def _scenario_entries(
    index: dict[tuple[str, str, int], dict[str, Any]], scenario: str
) -> list[dict[str, Any]]:
    return [entry for entry in index.values() if entry.get("scenario") == scenario]


def _scan_task(results_path: Path, scenario: str) -> Path | None:
    """The one digest task row for a scenario when the results file has no index."""
    root = tasks_root(results_path)
    folder = _resolved(root / scenario)
    if folder is None or not folder.is_relative_to(root) or not folder.is_dir():
        return None
    found: list[Path] = []
    try:
        paths = list(folder.iterdir())
    except OSError:
        return None
    for path in paths:
        resolved = _resolved(path)
        if resolved is None or not resolved.is_relative_to(root):
            continue
        if resolved.is_file() and resolved.suffix == ".json":
            found.append(resolved)
    return found[0] if len(found) == 1 else None


def _task_file(
    results_path: Path, scenario: str, index: dict | None
) -> Path | None:
    """The scenario's task row: its indexed path, else the one digest row when no index."""
    tasks = tasks_root(results_path)
    if index is None:
        return _scan_task(results_path, scenario)
    paths = {
        _stored_path(results_path, tasks, entry.get("task"))
        for entry in _scenario_entries(index, scenario)
    }
    paths.discard(None)
    return paths.pop() if len(paths) == 1 else None


def _expected(index: dict | None, scenario: str) -> str | None:
    """The expected answer stored with the run; None when the index has none."""
    if index is None:
        return None
    entries = [
        entry for entry in _scenario_entries(index, scenario) if "expected" in entry
    ]
    if not entries:
        return None
    values = {
        json.dumps(entry.get("expected"), sort_keys=True, ensure_ascii=False)
        for entry in entries
    }
    return _text_or_json(entries[0].get("expected")) if len(values) == 1 else None


def _scenario_meta(
    results: Results, results_path: Path, scenarios: list[str], index: dict | None
) -> dict[str, dict[str, Any]]:
    """Task, expected answer and weight per scenario from the files beside results.json."""
    meta: dict[str, dict[str, Any]] = {}
    for scenario in scenarios:
        task = expected = weight = None
        resolved = _task_file(results_path, scenario, index)
        if resolved is not None:
            row = _read_json(resolved)
            if isinstance(row, dict):
                task = _text_or_json(row.get("task"))
                if isinstance(row.get("weight"), (int, float)) and not isinstance(
                    row.get("weight"), bool
                ):
                    weight = float(row["weight"])
        if task is None:
            task = _trace_task(results, results_path, scenario, index)
        expected = _expected(index, scenario)
        meta[scenario] = {"task": task, "expected": expected, "weight": weight}
    return meta


def has_config(results: Results, config_id: str) -> bool:
    """True when the results file names this configuration anywhere."""
    if any(entry.config_id == config_id for entry in results.configurations):
        return True
    if any(row.config_id == config_id for row in results.leaderboard):
        return True
    if results.incumbent is not None and results.incumbent.config_id == config_id:
        return True
    return results.recommendation.config_id == config_id


def config_ids(results: Results, raw: str | None) -> list[str]:
    """Requested ids in order, else recommendation, incumbent and the next ranked setup.

    Raises ValueError when more than six distinct ids are requested.
    """
    if raw is not None and raw.strip():
        ids: list[str] = []
        for part in raw.split(","):
            value = part.strip()
            if value and value not in ids:
                ids.append(value)
        if len(ids) > 6:
            raise ValueError("at most 6 configurations")
        return ids
    ids = []
    for value in (
        results.recommendation.config_id,
        None if results.incumbent is None else results.incumbent.config_id,
    ):
        if value is not None and value not in ids:
            ids.append(value)
    for row in results.leaderboard:
        if row.config_id not in ids:
            ids.append(row.config_id)
        if len(ids) >= 3:
            break
    return ids[:3]


def _config_options(results: Results, config_id: str) -> dict[str, str] | None:
    for entry in results.configurations:
        if entry.config_id == config_id:
            return entry.options
    for row in results.leaderboard:
        if row.config_id == config_id:
            return row.options
    if results.incumbent is not None and results.incumbent.config_id == config_id:
        return results.incumbent.options
    if results.recommendation.config_id == config_id:
        return results.recommendation.options
    return None


def _config_rank(results: Results, config_id: str) -> int | None:
    for row in results.leaderboard:
        if row.config_id == config_id:
            return row.rank if row.rank > 0 else None
    if results.incumbent is not None and results.incumbent.config_id == config_id:
        return results.incumbent.rank if results.incumbent.rank > 0 else None
    return None


def _load_traces(path: Path) -> list:
    return faultgate.formats.load(path)


def _answer(path: Path) -> tuple[str, bool] | None:
    """The first non-empty answer in the trace file, capped; None when it cannot be read."""
    try:
        traces = _load_traces(path)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None
    for trace in traces:
        if trace.answer:
            return cap_text(trace.answer)
    return ("", False) if traces else None


def view(
    results: Results,
    results_path: Path,
    config_ids_wanted: list[str],
    offset: int,
    limit: int,
    results_sha256: str | None = None,
) -> models.EvidenceResponse:
    """The scenario page with its cells; values are null when they are unknown."""
    scenarios = scenario_order(results)
    page = scenarios[offset : offset + limit]
    index = load_index(results_path, results_sha256)
    meta = _scenario_meta(results, results_path, page, index)
    by_run: dict[tuple[str, str], list[Record]] = {}
    for record in results.records:
        if record.scenario in meta:
            by_run.setdefault((record.config_id, record.scenario), []).append(record)

    rows: list[models.EvidenceRow] = []
    for scenario in page:
        cells: dict[str, list[models.EvidenceCell]] = {}
        for config_id in config_ids_wanted:
            items = []
            for record in sorted(by_run.get((config_id, scenario), []), key=lambda r: r.seed):
                answer = None
                trace_available = False
                if record.error is None:
                    path = find_trace(
                        results_path,
                        config_id,
                        record.scenario,
                        record.seed,
                        index=index,
                    )
                    if path is not None:
                        loaded = _answer(path)
                        if loaded is not None:
                            answer, _ = loaded
                            trace_available = True
                items.append(
                    models.EvidenceCell(
                        seed=record.seed,
                        phase=_phase_of(results, record.scenario),
                        answer=answer,
                        success=bool(record.success),
                        violation=bool(record.violation),
                        checks_fired=record.checks_fired,
                        cost_usd=record.cost_usd,
                        latency_s=record.latency_s,
                        error=record.error,
                        steps=record.calls,
                        trace_available=trace_available,
                    )
                )
            cells[config_id] = items
        row = meta[scenario]
        weight = results.inputs.weights.get(scenario, row["weight"])
        rows.append(
            models.EvidenceRow(
                scenario=scenario,
                task=row["task"],
                expected=row["expected"],
                weight=weight,
                cells=cells,
            )
        )

    return models.EvidenceResponse(
        total_scenarios=len(scenarios),
        configs=[
            models.EvidenceSetup(
                config_id=config_id,
                options=_config_options(results, config_id) or {},
                rank=_config_rank(results, config_id),
            )
            for config_id in config_ids_wanted
        ],
        rows=rows,
    )


def trace_path(
    results: Results,
    results_path: Path,
    config_id: str,
    scenario: str,
    seed: int,
    phase: str,
    results_sha256: str | None = None,
) -> Path | None:
    """The trace file for one run, when the scenario belongs to the asked phase."""
    allowed = results.inputs.held_out if phase == "held_out" else results.inputs.race
    if scenario not in allowed:
        return None
    return find_trace(
        results_path, config_id, scenario, seed, results_sha256=results_sha256
    )


def _message_text(raw: Any, role: str) -> str:
    """Text parts for one role out of a gen_ai.*.messages attribute."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return raw
    if not isinstance(raw, list):
        return ""
    texts: list[str] = []
    for message in raw:
        if not isinstance(message, dict) or message.get("role") != role:
            continue
        parts = message.get("parts")
        if isinstance(parts, list):
            for part in parts:
                if isinstance(part, dict) and part.get("type") == "text":
                    texts.append(str(part.get("content", part.get("text", ""))))
        elif isinstance(message.get("content"), str):
            texts.append(message["content"])
    return "\n".join(texts)


def _step(span) -> tuple[models.EvidenceTraceStep, bool]:
    attrs = span.attrs
    kind = str(attrs.get("gen_ai.operation.name") or "")
    if not kind:
        kind = "execute_tool" if span.name.startswith("execute_tool") else "span"
    if kind == "execute_tool":
        input_text = str(attrs.get("gen_ai.tool.call.arguments", ""))
        output_text = str(attrs.get("gen_ai.tool.call.result", ""))
    else:
        input_text = _message_text(attrs.get("gen_ai.input.messages"), "user")
        if not input_text:
            input_text = str(attrs.get("gen_ai.prompt", ""))
        output_text = _message_text(attrs.get("gen_ai.output.messages"), "assistant")
        if not output_text:
            output_text = str(attrs.get("gen_ai.completion", ""))
    name, cut_name = cap_text(span.name)
    input_text, cut_in = cap_text(input_text)
    output_text, cut_out = cap_text(output_text)
    error = None
    if span.status_code == 2 and span.status_message:
        error, cut_err = cap_text(span.status_message)
    else:
        cut_err = False
    return (
        models.EvidenceTraceStep(
            name=name or kind,
            kind=kind,
            input=input_text,
            output=output_text,
            error=error,
        ),
        cut_name or cut_in or cut_out or cut_err,
    )


def trace_view(path: Path) -> models.EvidenceTraceResponse:
    """Every span as one step, plus the run's answer; text is capped at 64 KiB."""
    traces = _load_traces(path)
    if not traces:
        raise ValueError("no traces in file")
    steps: list[models.EvidenceTraceStep] = []
    truncated = False
    for trace in traces:
        for span in trace.spans:
            step, cut = _step(span)
            steps.append(step)
            truncated = truncated or cut
    answer = next((trace.answer for trace in traces if trace.answer), "")
    answer, cut_answer = cap_text(answer)
    return models.EvidenceTraceResponse(
        steps=steps, answer=answer, truncated=truncated or cut_answer
    )


__all__ = [
    "MAX_TEXT",
    "cap_text",
    "config_ids",
    "find_trace",
    "has_config",
    "load_index",
    "runs_root",
    "scenario_order",
    "tasks_root",
    "trace_path",
    "trace_view",
    "view",
]
