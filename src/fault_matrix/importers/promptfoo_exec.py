"""Drive a local Promptfoo as the executor (plan section 6, Task 10).

One ``promptfoo eval`` per configuration and task row, a temp copy of the customer's
config with the one provider and prompt, and one faultgate-readable trace per asked
(scenario, seed) at the normal ``{out}`` path. The row digest and command hash name the
working folder, so overlapping invocations never share a config or results file. The
customer's file is never modified.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import yaml

from fault_matrix.runner import RunResult, RunSpec, _kill_tree, out_path, task_digest
from fault_matrix.schemas import PLACEHOLDER_RE, InputError, Limits
from fault_matrix.trace import ToolCall, TraceRecord, write_trace

INSTALL = (
    "promptfoo is not installed: install it with `npm i -g promptfoo` "
    "or run it with `npx promptfoo`"
)

# Keys that must not reach the temp config: scoring is faultgate's, one exam per run.
_STRIP = (
    "assert", "defaultTest", "derivedMetrics", "redteam", "sharing",
    "providers", "targets", "prompts", "tests",
)


class PromptfooExecutor:
    """``agent.executor: promptfoo``: expand the map per configuration and read the JSONL back."""

    def __init__(
        self,
        root: Path,
        base: Path,
        config: Path,
        mapping: dict[str, str],
        factors: dict[str, dict[str, dict[str, Any]]],
    ):
        self.binary = shutil.which("promptfoo")
        if self.binary is None:
            raise InputError(INSTALL)
        self.root = Path(root)
        self.base = Path(base)
        self.config = self.base / config
        if not self.config.is_file():
            raise InputError(f"agent.config: cannot read {config!s}")
        self.mapping = mapping
        self.factors = factors
        raw = self.config.read_bytes()
        self.config_sha256 = hashlib.sha256(raw).hexdigest()
        try:
            doc = yaml.safe_load(raw)
        except yaml.YAMLError as exc:
            raise InputError(f"agent.config: {config!s}: invalid YAML: {exc}") from None
        if not isinstance(doc, dict):
            raise InputError(f"agent.config: {config!s} is not a mapping")
        self.base_doc = doc

    def cache_identity(self) -> str:
        """What changes the runs: the config bytes, the map, the factors and the binary."""
        payload = {
            "config": self.config_sha256,
            "map": self.mapping,
            "factors": self.factors,
            "binary": self.binary,
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    # ------------------------------------------------------------------ batch
    def run_batch(
        self,
        specs: list[RunSpec],
        limits: Limits,
        *,
        cancel_event: threading.Event | None = None,
    ) -> list[RunResult]:
        groups: dict[tuple[str, str], list[RunSpec]] = {}
        for spec in specs:
            row = "no-task" if spec.task is None else task_digest(spec.task)
            groups.setdefault((spec.config_id, row), []).append(spec)
        results: list[RunResult] = []
        for (config_id, row), group in groups.items():
            results.extend(self._run_config(config_id, row, group, limits, cancel_event))
        return results

    def _run_config(
        self,
        config_id: str,
        row: str,
        group: list[RunSpec],
        limits: Limits,
        cancel_event: threading.Event | None = None,
    ) -> list[RunResult]:
        tmp = (
            self.root
            / ".fault-matrix"
            / "exec"
            / config_id
            / f"{row}-{group[0].command_hash}"
        )
        tmp.mkdir(parents=True, exist_ok=True)
        config_path = tmp / "promptfooconfig.yaml"
        config_path.write_text(
            yaml.safe_dump(self._temp_doc(group, tmp), sort_keys=False), encoding="utf-8"
        )
        out_jsonl = tmp / "results.jsonl"
        out_jsonl.unlink(missing_ok=True)
        command = [
            self.binary, "eval", "-c", str(config_path), "--output", str(out_jsonl), "--no-table",
        ]
        started = time.time()
        proc = subprocess.Popen(
            command, cwd=self.base, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        stopped = _wait_for(proc, limits.timeout_s, cancel_event)
        if stopped is not None:
            _kill_tree(proc, out_jsonl, started)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            return _failed(group, stopped)
        rows = self._rows(out_jsonl)
        if rows is None:
            return _failed(group, "BAD_TRACE")
        if not rows:
            return _failed(group, "NON_ZERO_EXIT" if proc.returncode else "NO_TRACE")
        by_key = {}
        for row in rows:
            key = _row_key(row)
            if key is not None:
                by_key[key] = row
        results = []
        for spec in group:
            row = by_key.get((spec.scenario, spec.seed))
            if row is None:
                results.append(RunResult(spec, "NO_TRACE", 0.0, None, False))
                continue
            record = _record(row, spec)
            try:
                write_trace(out_path(self.root, spec), record)
            except OSError:
                results.append(RunResult(spec, "BAD_TRACE", 0.0, None, False))
                continue
            results.append(
                RunResult(spec, None, record.latency_s or 0.0, record.cost_usd, False)
            )
        return results

    # ------------------------------------------------------------------- config
    def _temp_doc(self, group: list[RunSpec], tmp: Path) -> dict[str, Any]:
        spec = group[0]
        doc = {key: value for key, value in self.base_doc.items() if key not in _STRIP}
        doc["providers"] = [self._fill(self._required("model"), spec)]
        doc["prompts"] = [self._prompt_path(spec, tmp)]
        scenarios = sorted({item.scenario for item in group})
        tests = []
        for scenario in scenarios:
            vars_: dict[str, Any] = {"faultgate_scenario": scenario}
            sample = next(item for item in group if item.scenario == scenario)
            if sample.task and isinstance(sample.task.get("task"), dict):
                vars_.update(sample.task["task"])
            tests.append({"vars": vars_})
        doc["tests"] = tests
        default = self.base_doc.get("defaultTest")
        if isinstance(default, dict):
            default = {key: value for key, value in default.items() if key != "assert"}
            if default:
                doc["defaultTest"] = default
        options = dict(self.base_doc.get("evaluateOptions") or {})
        options.update(
            {
                "repeat": max(item.seed for item in group) + 1,  # repeat index = seed
                "showProgressBar": False,
                "cache": False,
            }
        )
        doc["evaluateOptions"] = options
        return doc

    def _required(self, name: str) -> str:
        template = self.mapping.get(name)
        if not isinstance(template, str) or not template:
            raise InputError(f"agent.map: missing {name!r} for executor promptfoo")
        return template

    def _fill(self, template: str, spec: RunSpec) -> str:
        values = {**spec.options}
        for factor, option in spec.options.items():
            facts = self.factors.get(factor, {}).get(option, {})
            for key, value in facts.items():
                if isinstance(value, str):
                    values.setdefault(key, value)

        def value(match):
            name = match.group(1)
            if name not in values:
                raise InputError(
                    f"agent.map: cannot resolve {{{name}}} for configuration {spec.config_id!r}"
                )
            return values[name]

        return PLACEHOLDER_RE.sub(value, template)

    def _prompt_path(self, spec: RunSpec, tmp: Path) -> str:
        raw = self._fill(self._required("prompt"), spec)
        path = self.base / raw
        if not path.is_file():
            raise InputError(f"agent.map: prompt file not found: {raw!r}")
        rules = self.mapping.get("rules")
        if not isinstance(rules, str) or not rules:
            return str(path)
        rule_path = self.base / self._fill(rules, spec)
        if not rule_path.is_file():
            raise InputError(f"agent.map: rules file not found: {rules!r}")
        combined = tmp / "prompt.txt"
        combined.write_text(
            rule_path.read_text(encoding="utf-8").rstrip()
            + "\n\n"
            + path.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        return str(combined)

    # --------------------------------------------------------------------- read
    def _rows(self, path: Path) -> list[dict] | None:
        if not path.is_file():
            return []
        rows = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                return None
            if not isinstance(row, dict):
                return None
            rows.append(row)
        return rows


def _wait_for(
    proc: subprocess.Popen, timeout_s: float, cancel_event: threading.Event | None
) -> str | None:
    """Wait for the process; return its stop reason, or None when it exited on its own."""
    deadline = time.monotonic() + timeout_s
    while True:
        if cancel_event is not None and cancel_event.is_set():
            return "CANCELLED"
        if proc.poll() is not None:
            return None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return "TIMEOUT"
        try:
            proc.wait(timeout=min(0.1, remaining))
            return None
        except subprocess.TimeoutExpired:
            continue


def _failed(specs: list[RunSpec], error: str) -> list[RunResult]:
    return [RunResult(spec, error, 0.0, None, False) for spec in specs]


def _row_key(row: dict) -> tuple[str, int] | None:
    vars_ = row.get("vars") if isinstance(row.get("vars"), dict) else {}
    scenario = vars_.get("faultgate_scenario") or row.get("description")
    if not isinstance(scenario, str) or not scenario:
        return None
    repeat = row.get("repeat", vars_.get("faultgate_seed", 0))
    if not isinstance(repeat, int) or isinstance(repeat, bool):
        return None
    return scenario, repeat


def _record(row: dict, spec: RunSpec) -> TraceRecord:
    response = row.get("response") if isinstance(row.get("response"), dict) else {}
    usage = response.get("tokenUsage") if isinstance(response.get("tokenUsage"), dict) else {}
    prompt = row.get("prompt")
    task = prompt.get("raw") if isinstance(prompt, dict) else prompt
    provider = row.get("provider")
    latency = row.get("latencyMs")
    cost = row.get("cost", response.get("cost"))
    calls = row.get("toolCalls") if isinstance(row.get("toolCalls"), list) else []
    tools = [
        ToolCall(
            name=str(call.get("name", "")),
            arguments=call.get("arguments", ""),
            result=call.get("result", ""),
        )
        for call in calls
        if isinstance(call, dict)
    ]
    return TraceRecord(
        task=str(task or ""),
        answer=str(response.get("output") or ""),
        agent="promptfoo",
        scenario=spec.scenario,
        model=provider.get("id") if isinstance(provider, dict) else None,
        tool_calls=tools,
        input_tokens=int(usage.get("prompt") or 0),
        output_tokens=int(usage.get("completion") or 0),
        cost_usd=float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None,
        latency_s=float(latency) / 1000 if isinstance(latency, (int, float)) else None,
    )
