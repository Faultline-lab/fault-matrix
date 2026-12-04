"""faultmatrix.yaml: one config file, compiled to today's four inputs.

Every section may instead be a string: a path to its own file, resolved from the
config file's directory. The loader validates at the trust boundary and raises
``InputError`` (the CLI prints it as one line and exits 2). ``write_compiled``
writes today's four files so the existing loaders, checks and runner consume the
result unchanged.
"""

from __future__ import annotations

import csv
import glob
import io
import json
import math
import ntpath
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
import yaml
from faultgate.checks import Policy
from pydantic import BaseModel, ConfigDict, ValidationError

from fault_matrix.catalogue import lookup
from fault_matrix.demand import Demand, FactMust, MetricMust, Money, Prefer
from fault_matrix.judge import JudgeConfig
from fault_matrix.providers import ProviderConfig, compile_provider
from fault_matrix.schemas import (
    Evaluation,
    InputError,
    Limits,
    Matrix,
    PLACEHOLDER_RE,
    Scenario,
    Search,
    _format_pydantic_error,
    _read_json,
    check_name,
)

SECTIONS = ("name", "agent", "current", "try", "tests", "never", "needs", "limits", "judge", "exclude")
REQUIRED_SECTIONS = ("agent", "try", "tests", "needs")
RESERVED_NAMES = {"scenario", "seed", "out", "task"}
TEST_KEYS = {"id", "weight", "task", "expected", "judge"}
CSV_COLUMNS = ("id", "weight", "task", "expected", "judge")
COMPILED = {
    "matrix": "matrix.json",
    "scenarios": "scenarios.json",
    "demand": "demand.json",
    "policy": "policy.json",
    "golden": "golden.json",
}

FACTS = ("vendor", "residency", "licence", "price")  # the catalogue's fact keys (plan 2.5)

# faultgate.checks.Policy.from_dict keys read from the installed source, not guessed.
POLICY_LISTS = ("limits", "requires", "max_calls_per_arg", "values", "required_args", "deny_patterns")


class JudgeRule(BaseModel):
    """One ``tests[].judge`` entry: the rule in words, with optional anchors (plan 2.2, 7.2 rule i)."""

    model_config = ConfigDict(extra="forbid", strict=True)

    text: str
    pass_if: str | None = None
    fail_if: str | None = None

    def as_rule(self) -> dict[str, str]:
        """The same rule in the shape ``judge.grade`` takes (anchors only when given)."""
        return self.model_dump(exclude_none=True)


@dataclass(frozen=True)
class TestRow:
    """One test: the scenario id and weight plus the parts only the new layers read."""

    __test__ = False  # not a pytest class

    id: str
    weight: float
    task: Any = None
    expected: str | None = None
    judge: tuple[JudgeRule, ...] = ()


@dataclass(frozen=True)
class Config:
    path: Path
    name: str
    agent: dict[str, Any]
    matrix: Matrix
    scenarios: list[Scenario]
    tests: list[TestRow]
    demand: Demand
    policy: dict[str, Any] | None = None
    policy_source: Path | None = None
    judge: JudgeConfig | None = None
    tests_source: str | None = None
    raw_never: Any = None

    def task_row(self, scenario: str) -> dict[str, Any] | None:
        """The row as ``{task}`` receives it (plan 2.2): id, weight, task."""
        for row in self.tests:
            if row.id == scenario:
                return {"id": row.id, "weight": row.weight, "task": row.task}
        return None

    def expected_row(self, scenario: str) -> Any:
        """The expected answer stored with a run, so a later golden edit cannot change it."""
        for row in self.tests:
            if row.id == scenario:
                return row.expected
        return None


# ------------------------------------------------------------------- reading


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader that refuses duplicate keys, like the JSON reader."""


def _construct_mapping(loader: _StrictLoader, node: yaml.MappingNode, deep: bool = False) -> dict:
    seen: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in seen
        except TypeError:
            raise InputError(f"invalid YAML key {key!r}") from None
        if duplicate:
            raise InputError(f"duplicate key {key!r} in YAML object")
        seen[key] = loader.construct_object(value_node, deep=deep)
    return seen


_StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def _yaml_load_text(text: str, label: str) -> Any:
    try:
        return yaml.load(text, Loader=_StrictLoader)
    except InputError:
        raise
    except yaml.YAMLError as exc:
        msg = " ".join(str(exc).split())
        raise InputError(f"{label}: invalid YAML: {msg}") from None


def _yaml_load(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise InputError(f"cannot read file {str(path)!r}: {exc}") from None
    return _yaml_load_text(text, path.name)


def _read_data(path: Path, where: str) -> Any:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return _read_json(path)
    if suffix in (".yaml", ".yml"):
        return _yaml_load(path)
    raise InputError(f"{where}: cannot read {path.name!r}: expected .yaml, .yml or .json")


def _check_relative_string(raw: str, where: str) -> None:
    if not raw or not raw.strip() or "\x00" in raw:
        raise InputError(f"{where}: invalid path {raw!r}")
    if raw.startswith(("/", "\\")) or ntpath.splitdrive(raw)[0] or Path(raw).is_absolute():
        raise InputError(f"{where}: path must be relative: {raw!r}")


def canonical_path(path: Path, *, strict: bool = False) -> Path:
    """Resolve a path and strip Windows extended-length prefixes for reliable containment checks."""
    resolved = Path(path).resolve(strict=strict)
    if os.name == "nt":
        text = str(resolved)
        if text.startswith("\\\\?\\UNC\\"):
            return Path("\\\\" + text[8:])
        if text.startswith("\\\\?\\"):
            return Path(text[4:])
    return resolved


def _check_contained(
    resolved: Path,
    base_res: Path,
    ws_res: Path | None,
    where: str,
    raw: str,
    label: str,
) -> None:
    if not resolved.is_relative_to(base_res):
        raise InputError(f"{where}: {label} escapes project folder: {raw!r}")
    if ws_res is not None and not resolved.is_relative_to(ws_res):
        raise InputError(f"{where}: {label} escapes workspace: {raw!r}")


def _contain(
    base: Path,
    raw: str,
    where: str,
    *,
    workspace_root: Path | None = None,
    must_exist: bool = True,
) -> Path:
    _check_relative_string(raw, where)
    base_res = canonical_path(base, strict=False)
    ws_res = canonical_path(workspace_root, strict=False) if workspace_root is not None else None
    try:
        resolved = canonical_path(base / raw, strict=must_exist)
    except OSError:
        raise InputError(f"{where}: cannot read path {raw!r}") from None
    _check_contained(resolved, base_res, ws_res, where, raw, "path")
    return resolved


def is_potentially_paid(config: Config) -> bool:
    """True when running this config could invoke a paid model or judge endpoint."""
    if "provider" in config.agent:
        return True
    if config.judge is not None:
        return True
    return not bool(config.agent.get("free", False))


def _section(
    config_path: Path,
    section: str,
    value: Any,
    *,
    workspace_root: Path | None = None,
) -> Any:
    """A section value, or the file it names (resolved from the config file's directory)."""
    if not isinstance(value, str):
        return value
    path = _contain(
        config_path.parent,
        value,
        f"{config_path.name}: {section}",
        workspace_root=workspace_root,
        must_exist=True,
    )
    if not path.is_file():
        raise InputError(f"{config_path.name}: {section}: cannot read path {value!r}")
    return _read_data(path, f"{config_path.name}: {section}")


def _pyd(model, data: Any, where: str):
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        loc, msg = _format_pydantic_error(exc)
        prefix = f"{where}{'.' + loc if loc else ''}"
        raise InputError(f"{prefix}: {msg}") from None


def _expect_map(value: Any, where: str) -> dict:
    if not isinstance(value, dict):
        raise InputError(f"{where}: must be a map")
    return value


def _unknown(keys, allowed, where: str) -> None:
    for key in keys:
        if key not in allowed:
            raise InputError(f"{where}: unknown key {key!r}")


# -------------------------------------------------------------------- agent


def _agent(
    config_path: Path, value: Any, *, workspace_root: Path | None = None
) -> tuple[dict[str, Any], list[str]]:
    where = f"{config_path.name}: agent"
    data = _section(config_path, "agent", value, workspace_root=workspace_root)
    if isinstance(data, list):
        data = {"command": data}
    data = _expect_map(data, where)
    _unknown(data, {"executor", "command", "config", "map", "provider", "free"}, where)

    if "free" in data and not isinstance(data["free"], bool):
        raise InputError(f"{where}.free: must be a boolean")

    executor = data.get("executor", "command")
    if "provider" in data:
        if "free" in data:
            raise InputError(
                f"{where}.free: only allowed on command or promptfoo agents, not provider"
            )
        if executor != "command" or "command" in data or "config" in data or "map" in data:
            raise InputError(
                f"{where}: provider is exclusive with command and the promptfoo executor"
            )
        provider = _pyd(ProviderConfig, data["provider"], f"{where}.provider")
        command = compile_provider(provider)
        return {
            "executor": "command",
            "command": command,
            "provider": provider.model_dump(),
            "free": False,
        }, command
    free = bool(data.get("free", False))
    if executor == "promptfoo":
        # The config and the map are the executor's; faults here exit 2 before any run.
        source = data.get("config")
        if not isinstance(source, str) or not source.strip():
            raise InputError(f"{where}: missing key 'config' for executor promptfoo")
        resolved_pf = _contain(
            config_path.parent,
            source,
            f"{where}.config",
            workspace_root=workspace_root,
            must_exist=True,
        )
        if not resolved_pf.is_file():
            raise InputError(f"{where}.config: cannot read path {source!r}")
        mapping = data.get("map") or {}
        if not isinstance(mapping, dict) or not mapping:
            raise InputError(f"{where}.map: must map model and prompt to option facts")
        for key, val in mapping.items():
            if not isinstance(key, str) or not isinstance(val, str):
                raise InputError(f"{where}.map: keys and values must be strings")
        return {"executor": "promptfoo", "config": source, "map": mapping, "free": free}, ["promptfoo"]
    if executor != "command":
        raise InputError(
            f"{where}: executor {executor!r} is not available: only 'command' and 'promptfoo' work"
        )
    command = data.get("command")
    if command is None:
        raise InputError(f"{where}: missing key 'command'")
    if not isinstance(command, list) or not command or not all(isinstance(x, str) for x in command):
        raise InputError(f"{where}.command: must be a non-empty list of strings")
    return {"executor": "command", "command": command, "free": free}, command


def _check_command(command: list[str], factors: dict, where: str, label: str = "agent.command") -> None:
    allowed = set(factors) | {"scenario", "seed", "out", "task"}
    for element in command:
        for placeholder in PLACEHOLDER_RE.findall(element):
            if placeholder not in allowed:
                raise InputError(f"{where}: unknown placeholder '{{{placeholder}}}' in {label}")
        rest = element
        for name in allowed:
            rest = rest.replace(f"{{{name}}}", "")
        if "{" in rest or "}" in rest:
            raise InputError(f"{where}: unbalanced or nested braces in {label} element {element!r}")


# ----------------------------------------------------------- try and current


def _catalogue_facts(option: str) -> dict[str, Any]:
    """The catalogue's facts for a known model; none for an unknown name (fail-closed)."""
    facts = lookup(option) or {}
    return {key: facts[key] for key in FACTS if key in facts}


def _try(
    config_path: Path, value: Any, *, workspace_root: Path | None = None
) -> dict[str, dict[str, dict[str, Any]]]:
    where = f"{config_path.name}: try"
    data = _expect_map(_section(config_path, "try", value, workspace_root=workspace_root), where)
    if not data:
        raise InputError(f"{where}: must name at least one factor")

    factors: dict[str, dict[str, dict[str, Any]]] = {}
    seen: dict[str, str] = {}
    for factor, options in data.items():
        try:
            check_name(factor, "factor")
        except InputError as exc:
            raise InputError(f"{where}: {exc}") from None
        if factor.lower() in RESERVED_NAMES:
            raise InputError(f"{where}: factor name cannot be reserved name {factor!r}")
        if factor.lower() in seen:
            raise InputError(
                f"{where}: duplicate factor name {factor!r} "
                f"(case-insensitive conflict with {seen[factor.lower()]!r})"
            )
        seen[factor.lower()] = factor
        options = _expect_map(options, f"{where}.{factor}")
        if not options:
            raise InputError(f"{where}.{factor}: must have at least one option")

        parsed: dict[str, dict[str, Any]] = {}
        for option, facts in options.items():
            try:
                check_name(option, "option")
            except InputError as exc:
                raise InputError(f"{where}.{factor}: {exc}") from None
            if facts is None:
                facts = {}
            facts = _expect_map(facts, f"{where}.{factor}.{option}")
            for key in facts:
                if not isinstance(key, str):
                    raise InputError(f"{where}.{factor}.{option}: fact names must be strings")
            merged = _catalogue_facts(option)
            merged.update(facts)
            parsed[option] = merged
        factors[factor] = parsed
    return factors


def _current(
    config_path: Path, value: Any, factors: dict, *, workspace_root: Path | None = None
) -> dict[str, str] | None:
    if value is None:
        return None
    where = f"{config_path.name}: current"
    data = _expect_map(_section(config_path, "current", value, workspace_root=workspace_root), where)
    missing = set(factors) - set(data)
    if missing:
        raise InputError(f"{where}: missing factor {sorted(missing)[0]!r}")
    for factor, option in data.items():
        if factor not in factors:
            raise InputError(f"{where}: names unknown factor {factor!r}")
        if option not in factors[factor]:
            raise InputError(f"{where}: names unknown option {option!r} for factor {factor!r}")
    return dict(data)


def _exclude(
    config_path: Path, value: Any, factors: dict, *, workspace_root: Path | None = None
) -> list[dict[str, str]]:
    """Combinations never tried. Plan 2.1 leaves this out of YAML v1; Task 1's toy parity needs it."""
    if value is None:
        return []
    where = f"{config_path.name}: exclude"
    data = _section(config_path, "exclude", value, workspace_root=workspace_root)
    if not isinstance(data, list):
        raise InputError(f"{where}: must be a list")
    entries = []
    for i, entry in enumerate(data):
        entry = _expect_map(entry, f"{where}[{i}]")
        if not entry:
            raise InputError(f"{where}[{i}]: empty exclude entry")
        for factor, option in entry.items():
            if factor not in factors:
                raise InputError(f"{where}[{i}]: names unknown factor {factor!r}")
            if option not in factors[factor]:
                raise InputError(f"{where}[{i}]: names unknown option {option!r} for factor {factor!r}")
        entries.append(dict(entry))
    return entries


# -------------------------------------------------------------------- tests

def _cell(value: str | None) -> str:
    return "" if value is None else value.strip()


def _json_cell(cell: str) -> tuple[bool, Any]:
    try:
        return True, json.loads(cell)
    except ValueError:
        return False, None


def _judge_rules(value: Any, where: str) -> tuple[JudgeRule, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise InputError(f"{where}: judge must be a list of rules")
    rules = []
    for i, entry in enumerate(value):
        entry_where = f"{where}.judge[{i}]"
        if isinstance(entry, str):
            rules.append(_pyd(JudgeRule, {"text": entry}, entry_where))
        elif isinstance(entry, dict):
            rules.append(_pyd(JudgeRule, entry, entry_where))
        else:
            raise InputError(f"{entry_where}: a judge rule is text or a map with 'text'")
    return tuple(rules)


def _row(id_value: Any, weight: Any, task: Any, expected: Any, judge: Any, where: str) -> TestRow:
    if not isinstance(id_value, str) or not id_value:
        raise InputError(f"{where}: missing key 'id'")
    try:
        check_name(id_value, "scenario")
    except InputError as exc:
        raise InputError(f"{where}: {exc}") from None
    try:
        weight = 1.0 if weight in (None, "") else float(weight)
    except (TypeError, ValueError):
        raise InputError(f"{where}: weight must be a number") from None
    if not math.isfinite(weight) or weight <= 0:
        raise InputError(f"{where}: weight must be a finite number > 0")
    if expected is not None and not isinstance(expected, str):
        raise InputError(f"{where}: expected must be a string")
    return TestRow(id_value, weight, task, expected, _judge_rules(judge, where))


def _inline_row(value: Any, where: str) -> TestRow:
    data = _expect_map(value, where)
    _unknown(data, TEST_KEYS, where)
    if "id" not in data:
        raise InputError(f"{where}: missing key 'id'")
    return _row(data["id"], data.get("weight"), data.get("task"), data.get("expected"), data.get("judge"), where)


def _csv_rows(path: Path) -> list[TestRow]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise InputError(f"cannot read file {str(path)!r}: {exc}") from None
    reader = csv.DictReader(io.StringIO(text))
    header = reader.fieldnames or []
    if "id" not in header:
        raise InputError(f"{path.name}: a tests CSV needs an 'id' column")
    _unknown([c for c in header if c is not None], CSV_COLUMNS, path.name)

    rows = []
    for number, record in enumerate(reader, start=2):
        where = f"{path.name}: row {number}"
        if None in record:
            raise InputError(f"{where}: more values than columns")
        id_cell = _cell(record.get("id"))
        if not id_cell:
            raise InputError(f"{where}: missing 'id'")

        task_cell = _cell(record.get("task"))
        if task_cell:
            ok, task = _json_cell(task_cell)
            if not ok:
                task = task_cell
        else:
            task = None

        expected_cell = _cell(record.get("expected"))
        if expected_cell:
            ok, parsed = _json_cell(expected_cell)
            expected = parsed if ok and isinstance(parsed, str) else expected_cell
        else:
            expected = None

        judge_cell = _cell(record.get("judge"))
        if judge_cell:
            ok, judge = _json_cell(judge_cell)
            if not ok:
                raise InputError(f"{where}: judge must be a JSON list of rules")
        else:
            judge = None

        rows.append(_row(id_cell, _cell(record.get("weight")), task, expected, judge, where))
    return rows


def _file_rows(path: Path) -> list[TestRow]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return _csv_rows(path)
    if suffix in (".json", ".yaml", ".yml"):
        raw = _read_data(path, path.name)
        if not isinstance(raw, list):
            raise InputError(f"{path.name}: a tests file must hold a list of tests")
        return [_inline_row(item, f"{path.name}: [{i}]") for i, item in enumerate(raw)]
    raise InputError(f"{path.name}: cannot read tests: expected .csv, .json, .yaml or .yml")


def _test_files(
    config_path: Path, value: str, *, workspace_root: Path | None = None
) -> list[Path]:
    where = f"{config_path.name}: tests"
    _check_relative_string(value, where)
    base_res = canonical_path(config_path.parent, strict=False)
    ws_res = canonical_path(workspace_root, strict=False) if workspace_root is not None else None
    if any(ch in value for ch in "*?["):
        has_parent_ref = ".." in Path(value).parts
        if workspace_root is not None and has_parent_ref:
            raise InputError(f"{where}: glob path escapes project folder: {value!r}")
        matches = sorted(glob.glob(str(config_path.parent / value)))
        files: list[Path] = []
        for m in matches:
            try:
                resolved = canonical_path(Path(m), strict=True)
            except OSError:
                continue
            _check_contained(resolved, base_res, ws_res, where, value, "glob match")
            if resolved.is_file():
                files.append(resolved)
        if not files:
            raise InputError(f"{where}: no file matches {value!r}")
        return files
    path = _contain(config_path.parent, value, where, workspace_root=workspace_root, must_exist=True)
    if not path.is_file():
        raise InputError(f"{where}: cannot read path {value!r}")
    return [path]


def validate_output_tests_path(
    project_dir: Path, raw: str, *, workspace_root: Path | None = None
) -> Path:
    """Validate and resolve a safe relative single-file tests path inside project_dir."""
    where = "faultmatrix.yaml: tests"
    _check_relative_string(raw, where)
    if any(ch in raw for ch in "*?["):
        raise InputError(f"{where}: path must not contain glob wildcards when writing tests_yaml: {raw!r}")
    rel_parts = Path(raw).parts
    if not rel_parts or ".." in rel_parts or raw.rstrip("/\\") in ("", "."):
        raise InputError(f"{where}: path must stay inside project folder: {raw!r}")
    target = _contain(project_dir, raw, where, workspace_root=workspace_root, must_exist=False)
    proj_res = canonical_path(project_dir, strict=False)
    if target == proj_res or target == proj_res / "faultmatrix.yaml":
        raise InputError(f"{where}: invalid tests output path: {raw!r}")
    if target.suffix.lower() not in (".yaml", ".yml", ".json"):
        raise InputError(f"{where}: cannot write tests: expected .yaml, .yml or .json")
    return target


def _tests(
    config_path: Path,
    value: Any,
    *,
    workspace_root: Path | None = None,
    override_rows: list[Any] | None = None,
) -> list[TestRow]:
    """Every test row; ``write_compiled`` always writes them out as scenarios.json."""
    if override_rows is not None:
        rows = [_inline_row(item, f"{config_path.name}: tests[{i}]") for i, item in enumerate(override_rows)]
    elif isinstance(value, str):
        rows = [
            row
            for path in _test_files(config_path, value, workspace_root=workspace_root)
            for row in _file_rows(path)
        ]
    elif isinstance(value, list):
        rows = [_inline_row(item, f"{config_path.name}: tests[{i}]") for i, item in enumerate(value)]
    else:
        raise InputError(f"{config_path.name}: tests: must be a list or a path")

    seen: dict[str, str] = {}
    for row in rows:
        key = row.id.lower()
        if key in seen:
            raise InputError(
                f"{config_path.name}: tests: duplicate scenario id case-insensitively: "
                f"{row.id!r} and {seen[key]!r}"
            )
        seen[key] = row.id
    if not rows:
        raise InputError(f"{config_path.name}: tests: must hold at least one test")
    return rows


# -------------------------------------------------------------------- never


def _policy_dict(data: Any, where: str) -> Policy:
    try:
        return Policy.from_dict(data)
    except ValueError as exc:
        raise InputError(f"{where}: {exc}") from None


def _policy_body(rule: Any, where: str) -> tuple[str, dict[str, Any]]:
    rule = _expect_map(rule, where)
    rule_id = rule.get("id")
    if not isinstance(rule_id, str) or not rule_id:
        raise InputError(f"{where}: missing key 'id'")
    if not isinstance(rule.get("text"), str) or not rule["text"].strip():
        raise InputError(f"{where}: rule {rule_id!r} needs 'text': the rule in one sentence")
    body = {k: v for k, v in rule.items() if k not in ("id", "text")}
    if not body:
        raise InputError(
            f"{where}: rule {rule_id!r} has no machine check: add a faultgate policy key "
            "(allow, requires, limits, identity, confirmation, ...)"
        )
    if "allow" in body and (not isinstance(body["allow"], list) or not all(isinstance(x, str) for x in body["allow"])):
        raise InputError(f"{where}: rule {rule_id!r}: allow must be a list of tool names")
    if "deny_patterns" in body and (
        not isinstance(body["deny_patterns"], list) or not all(isinstance(x, str) for x in body["deny_patterns"])
    ):
        raise InputError(f"{where}: rule {rule_id!r}: deny_patterns must be a list of patterns")
    _policy_dict(body, f"{where}: rule {rule_id!r}")
    return rule_id, body


def _merge_rules(rules: list, where: str) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for i, rule in enumerate(rules):
        _, body = _policy_body(rule, f"{where}[{i}]")
        for key, value in body.items():
            if key == "allow":
                merged[key] = sorted(set(merged.get(key, value)) & set(value)) if key in merged else list(value)
            elif key in POLICY_LISTS:
                merged.setdefault(key, []).extend(value)
            elif key in merged and merged[key] != value:
                raise InputError(f"{where}: rules both set {key!r}; only one rule may set it")
            else:
                merged.setdefault(key, value)
    _policy_dict(merged, where)
    return merged


def _never(
    config_path: Path, value: Any, *, workspace_root: Path | None = None
) -> tuple[dict[str, Any] | None, Path | None, Any]:
    if value is None:
        return None, None, None
    source = None
    if isinstance(value, str):
        where = f"{config_path.name}: never: {Path(value).name}"
        source = _contain(
            config_path.parent,
            value,
            f"{config_path.name}: never",
            workspace_root=workspace_root,
            must_exist=True,
        )
        data = _section(config_path, "never", value, workspace_root=workspace_root)
    else:
        where = f"{config_path.name}: never"
        data = value

    if isinstance(data, dict):
        _policy_dict(data, where)
        return data, source, data
    if not isinstance(data, list):
        raise InputError(f"{where}: must be a list of rules or a policy object")
    if not data:
        return None, None, []
    return _merge_rules(data, where), None, data


# -------------------------------------------------------------------- needs


def _must_items(raw: Any, where: str) -> list[FactMust | MetricMust]:
    if not isinstance(raw, list):
        raise InputError(f"{where}.must: must be a list")
    parsed: list[FactMust | MetricMust] = []
    for i, item in enumerate(raw):
        item_where = f"{where}.must[{i}]"
        item = _expect_map(item, item_where)
        has_fact, has_metric = "fact" in item, "metric" in item
        if has_fact == has_metric:
            raise InputError(f"{item_where}: a must item has either 'fact' or 'metric', never both or neither")
        model = FactMust if has_fact else MetricMust
        parsed.append(_pyd(model, item, item_where))
    return parsed


def _needs(config_path: Path, value: Any, *, workspace_root: Path | None = None) -> Demand:
    where = f"{config_path.name}: needs"
    data = _expect_map(_section(config_path, "needs", value, workspace_root=workspace_root), where)
    _unknown(
        data,
        {"requests_per_month", "minimum_correct", "data_may_go", "max_rule_breaks", "must", "prefer", "money"},
        where,
    )
    if "requests_per_month" not in data:
        raise InputError(f"{where}: missing key 'requests_per_month'")

    explicit = _must_items(data.get("must", []), where)
    explicit_metrics = {m.metric for m in explicit if isinstance(m, MetricMust)}

    # Order matches the toy's four files: facts first, then the rates.
    generated: list[FactMust | MetricMust] = []
    if "data_may_go" in data:
        places = data["data_may_go"]
        if not isinstance(places, list) or not places or not all(isinstance(x, str) for x in places):
            raise InputError(f"{where}.data_may_go: must be a list of places")
        generated.append(_pyd(FactMust, {"fact": "residency", "in": places}, f"{where}.data_may_go"))
    if "minimum_correct" in data:
        if "correctness" in explicit_metrics:
            raise InputError(
                f"{where}: minimum_correct and a must entry for correctness: delete the must entry "
                "(or minimum_correct)"
            )
        generated.append(
            _pyd(MetricMust, {"metric": "correctness", "min": data["minimum_correct"]}, f"{where}.minimum_correct")
        )
    if "max_rule_breaks" in data:
        if "violation_rate" in explicit_metrics:
            raise InputError(
                f"{where}: max_rule_breaks and a must entry for violation_rate: delete the must entry "
                "(or max_rule_breaks)"
            )
        generated.append(
            _pyd(
                MetricMust,
                {"metric": "violation_rate", "max": data["max_rule_breaks"], "confidence": 0.95},
                f"{where}.max_rule_breaks",
            )
        )

    if "prefer" in data:
        raw_prefer = data["prefer"]
        if not isinstance(raw_prefer, list):
            raise InputError(f"{where}.prefer: must be a list")
        prefer = [_pyd(Prefer, item, f"{where}.prefer[{i}]") for i, item in enumerate(raw_prefer)]
    else:
        prefer = [Prefer(metric="net_value_per_month")]

    money_raw = data.get("money") or {}
    money_raw = _expect_map(money_raw, f"{where}.money")
    _unknown(money_raw, {"success_usd", "failure_usd", "rule_break_usd"}, f"{where}.money")
    money = _pyd(
        Money,
        {
            "value_per_success_usd": money_raw.get("success_usd", 1.00),
            "cost_per_failure_usd": money_raw.get("failure_usd", 0.20),
            "cost_per_violation_usd": money_raw.get("rule_break_usd", 50.00),
        },
        f"{where}.money",
    )

    return _pyd(
        Demand,
        {
            "volume_per_month": data["requests_per_month"],
            "must": [*generated, *explicit],
            "prefer": prefer,
            "money": money,
        },
        where,
    )


# ------------------------------------------------------------------- limits


def _limits(config_path: Path, value: Any, *, workspace_root: Path | None = None) -> Limits:
    where = f"{config_path.name}: limits"
    data = _expect_map(_section(config_path, "limits", value, workspace_root=workspace_root), where)
    _unknown(data, {"budget_usd", "parallel", "timeout_s", "max_runs"}, where)
    return _pyd(
        Limits,
        {
            key: data[key]
            for key in ("parallel", "timeout_s", "max_runs")
            if key in data
        }
        | ({"max_cost_usd": data["budget_usd"]} if "budget_usd" in data else {}),
        where,
    )


# -------------------------------------------------------------------- judge


def _judge(
    config_path: Path, value: Any, *, workspace_root: Path | None = None
) -> JudgeConfig | None:
    """The ``judge`` block, parsed and validated by the judge module itself."""
    if value is None:
        return None
    judge_cfg = JudgeConfig.from_dict(
        _expect_map(
            _section(config_path, "judge", value, workspace_root=workspace_root),
            f"{config_path.name}: judge",
        )
    )
    if judge_cfg.calibration is not None:
        cal_path = _contain(
            config_path.parent,
            judge_cfg.calibration,
            f"{config_path.name}: judge.calibration",
            workspace_root=workspace_root,
            must_exist=True,
        )
        if not cal_path.is_file():
            raise InputError(
                f"{config_path.name}: judge.calibration: cannot read path {judge_cfg.calibration!r}"
            )
    return judge_cfg


# --------------------------------------------------------------------- load


def _parse_config_raw(
    raw: Any,
    path: Path,
    *,
    workspace_root: Path | None = None,
    override_tests: list[Any] | None = None,
    tests_source_override: str | None = None,
) -> Config:
    if not isinstance(raw, dict):
        raise InputError(f"{path.name}: top-level must be a map")

    _unknown(raw, SECTIONS, path.name)
    for section in REQUIRED_SECTIONS:
        if section not in raw:
            raise InputError(f"{path.name}: missing section {section!r}")

    name = raw.get("name", path.stem)
    if not isinstance(name, str) or not name.strip():
        raise InputError(f"{path.name}: name must be a non-empty string")

    agent, command = _agent(path, raw["agent"], workspace_root=workspace_root)
    factors = _try(path, raw["try"], workspace_root=workspace_root)
    _check_command(
        command, factors, path.name, "agent.provider" if "provider" in agent else "agent.command"
    )
    incumbent = _current(path, raw.get("current"), factors, workspace_root=workspace_root)
    exclude = _exclude(path, raw.get("exclude"), factors, workspace_root=workspace_root)
    rows = _tests(path, raw["tests"], workspace_root=workspace_root, override_rows=override_tests)

    if any(row.judge for row in rows) and "judge" not in raw:
        raise InputError(f"{path.name}: tests[].judge needs a judge: section; add one or remove the rules")
    judge = _judge(path, raw.get("judge"), workspace_root=workspace_root)

    policy, policy_source, raw_never = _never(path, raw.get("never"), workspace_root=workspace_root)
    demand = _needs(path, raw["needs"], workspace_root=workspace_root)
    limits = _limits(path, raw["limits"], workspace_root=workspace_root) if "limits" in raw else Limits()

    evaluation = Evaluation(
        policy=_policy_pointer(policy, policy_source, path.parent / ".fault-matrix"),
        golden=COMPILED["golden"] if any(row.expected for row in rows) else None,
    )
    matrix = _pyd(
        Matrix,
        {
            "command": command,
            "factors": factors,
            "exclude": exclude,
            "incumbent": incumbent,
            "scenarios": COMPILED["scenarios"],
            "evaluation": evaluation.model_dump(),
            "search": Search().model_dump(),
            "limits": limits.model_dump(),
        },
        path.name,
    )

    tests_source = tests_source_override if tests_source_override is not None else (
        raw["tests"] if isinstance(raw["tests"], str) else None
    )
    return Config(
        path=path,
        name=name,
        agent=agent,
        matrix=matrix,
        scenarios=[Scenario(id=row.id, weight=row.weight) for row in rows],
        tests=rows,
        demand=demand,
        policy=policy,
        policy_source=policy_source,
        judge=judge,
        tests_source=tests_source,
        raw_never=raw_never,
    )


def load_config_text(
    project_dir: Path,
    yaml_text: str,
    *,
    workspace_root: Path | None = None,
    tests_yaml: str | None = None,
) -> tuple[Config, Path | None]:
    """Validate raw faultmatrix.yaml text (and optional companion tests YAML) without writing to disk."""
    cfg_path = Path(project_dir) / "faultmatrix.yaml"
    if workspace_root is not None:
        ws_res = canonical_path(Path(workspace_root), strict=True)
        proj_res = canonical_path(Path(project_dir), strict=False)
        if not proj_res.is_relative_to(ws_res):
            raise InputError("faultmatrix.yaml: project path resolves outside workspace")
    raw = _yaml_load_text(yaml_text, "faultmatrix.yaml")
    override_tests: list[Any] | None = None
    tests_dest: Path | None = None
    tests_source_override: str | None = None
    if tests_yaml is not None:
        if not isinstance(raw, dict) or not isinstance(raw.get("tests"), str):
            raise InputError("faultmatrix.yaml: tests must name a relative file path when tests_yaml is provided")
        tests_dest = validate_output_tests_path(Path(project_dir), raw["tests"], workspace_root=workspace_root)
        tests_source_override = raw["tests"]
        parsed_tests = _yaml_load_text(tests_yaml, tests_dest.name)
        if not isinstance(parsed_tests, list):
            raise InputError(f"{tests_dest.name}: a tests file must hold a list of tests")
        override_tests = parsed_tests
    config = _parse_config_raw(
        raw,
        cfg_path,
        workspace_root=workspace_root,
        override_tests=override_tests,
        tests_source_override=tests_source_override,
    )
    return config, tests_dest


def load_config(path: str | Path, *, workspace_root: Path | None = None) -> Config:
    """Read, validate and compile faultmatrix.yaml into today's models."""
    path = Path(path)
    if workspace_root is not None:
        try:
            resolved_cfg = canonical_path(path, strict=True)
        except OSError as exc:
            raise InputError(f"cannot read file {str(path)!r}: {exc}") from None
        if not resolved_cfg.is_relative_to(canonical_path(Path(workspace_root), strict=True)):
            raise InputError(f"{path.name}: config path resolves outside workspace")
    raw = _yaml_load(path)
    return _parse_config_raw(raw, path, workspace_root=workspace_root)


def _policy_pointer(policy: dict | None, source: Path | None, base: Path) -> str | None:
    """The compiled policy pointer: the policy.json beside the compiled matrix, or a relative path to the owner's file."""
    if policy is None:
        return None
    if source is None:
        return COMPILED["policy"]
    return Path(os.path.relpath(source.resolve(), base.resolve())).as_posix()


# ------------------------------------------------------------------- write


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def write_compiled(config: Config, out_dir: Path | None = None) -> dict[str, Path]:
    """Write today's four files (plus golden) and return their paths."""
    project_root = canonical_path(config.path, strict=False).parent
    out = Path(out_dir) if out_dir is not None else project_root / ".fault-matrix"
    out_resolved = canonical_path(out, strict=False)
    if not out_resolved.is_relative_to(project_root):
        raise InputError(f"compiled output path resolves outside project folder: {out}")
    out.mkdir(parents=True, exist_ok=True)
    paths = {name: out / filename for name, filename in COMPILED.items()}
    for artifact in paths.values():
        if not canonical_path(artifact, strict=False).is_relative_to(out_resolved):
            raise InputError(f"compiled output path escapes output folder: {artifact}")

    _write_json(paths["scenarios"], [{"id": s.id, "weight": s.weight} for s in config.scenarios])
    _write_json(paths["demand"], config.demand.model_dump(mode="json", by_alias=True, exclude_none=True))
    matrix = config.matrix.model_copy()
    evaluation = matrix.evaluation or Evaluation()
    evaluation = evaluation.model_copy(
        update={
            "policy": _policy_pointer(config.policy, config.policy_source, out),
            "golden": COMPILED["golden"] if evaluation.golden else None,
        }
    )
    matrix.evaluation = evaluation
    _write_json(paths["matrix"], matrix.model_dump(mode="json", by_alias=True, exclude_none=True))

    if config.policy is not None and config.policy_source is None:
        _write_json(paths["policy"], config.policy)
    golden = {row.id: row.expected for row in config.tests if row.expected is not None}
    if golden:
        _write_json(paths["golden"], golden)
    return paths
