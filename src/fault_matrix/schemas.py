"""Fault-Matrix schemas and validation."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


class InputError(Exception):
    """Bad input. The CLI prints str(e) as ONE line to stderr and exits 2."""


NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,63}$")
RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")


def check_name(value: str, kind: str) -> str:
    """Validate a factor, option, or scenario name against the name trust boundary."""
    if not isinstance(value, str):
        raise InputError(f"invalid {kind} name {value!r}: must be a string")
    if value in {".", ".."} or value.endswith(".") or not NAME_RE.fullmatch(value):
        raise InputError(f"invalid {kind} name {value!r}")
    stem = value.split(".")[0].upper()
    if stem in RESERVED:
        raise InputError(f"invalid {kind} name {value!r}: reserved device name")
    return value


def _format_pydantic_error(e: ValidationError) -> tuple[str, str]:
    """Extract location and single-line message from a ValidationError, stripping 'Value error, '."""
    first_err = e.errors()[0]
    loc_parts = [
        str(p).replace("\r", "\\r").replace("\n", "\\n") for p in first_err["loc"]
    ]
    loc_str = ".".join(loc_parts)
    msg = first_err["msg"]
    prefix = "Value error, "
    if msg.startswith(prefix):
        msg = msg[len(prefix):]
    msg = msg.replace("\r", " ").replace("\n", " ")
    return loc_str, msg


class Limits(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    max_cost_usd: float | None = Field(default=None, gt=0)
    max_runs: int | None = Field(default=None, ge=1)
    parallel: int = Field(default=4, ge=1, le=64)
    timeout_s: float = Field(default=300.0, gt=0)


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    searcher: Literal["racing", "smac", "auto"] = "auto"
    seed: int = 0


class Evaluation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    policy: str | None = None
    golden: str | None = None
    outcomes: str | None = None


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    id: str
    weight: float = Field(default=1.0, gt=0)


class Matrix(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    command: list[str] = Field(min_length=1)
    factors: dict[str, dict[str, dict[str, Any]]] = Field(min_length=1)
    exclude: list[dict[str, str]] = Field(default_factory=list)
    incumbent: dict[str, str] | None = None
    scenarios: str
    evaluation: Evaluation | None = None
    search: Search = Field(default_factory=Search)
    limits: Limits = Field(default_factory=Limits)

    @field_validator("factors")
    @classmethod
    def _validate_factors(
        cls, v: dict[str, dict[str, dict[str, Any]]]
    ) -> dict[str, dict[str, dict[str, Any]]]:
        for f, options in v.items():
            if not options:
                raise ValueError(f"factor {f!r} must have at least one option")
        return v


def _detect_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    res: dict[str, Any] = {}
    for k, v in pairs:
        if k in res:
            raise InputError(f"duplicate key {k!r} in JSON object")
        res[k] = v
    return res


def _read_json(path: Path) -> Any:
    """Read a JSON file using UTF-8-SIG, rejecting duplicate keys and reporting one-line errors."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except Exception as e:
        msg = str(e).replace("\r", " ").replace("\n", " ")
        raise InputError(f"cannot read file {str(path)!r}: {msg}")

    try:
        return json.loads(text, object_pairs_hook=_detect_duplicate_keys)
    except json.JSONDecodeError as e:
        msg = str(e).replace("\r", " ").replace("\n", " ")
        raise InputError(f"{path.name}: invalid JSON: {msg}")


def load_matrix(path: Path, *, task_input: bool = False) -> Matrix:
    """Load and validate matrix.json per binding contract.

    ``task_input`` is passed in code by the caller that still holds the YAML config, whose
    rows the runner writes. A matrix.json read on its own never permits ``{task}``.
    """
    path = Path(path)
    raw = _read_json(path)

    # 1. Top-level JSON must be an object
    if not isinstance(raw, dict):
        raise InputError(f"{path.name}: top-level JSON must be an object")

    # 2. "conditions" key present -> exactly "conditions are not supported in M1"
    if "conditions" in raw:
        raise InputError("conditions are not supported in M1")

    # 3. Pydantic validation (unknown keys anywhere except inside facts)
    try:
        matrix = Matrix.model_validate(raw)
    except ValidationError as e:
        loc_str, msg = _format_pydantic_error(e)
        loc_prefix = f"{loc_str}: " if loc_str else ""
        raise InputError(f"{path.name}: {loc_prefix}{msg}")

    # 4. Factor and option names through check_name; reserved factor names and case-insensitive uniqueness
    seen_factors: dict[str, str] = {}
    for factor, options in matrix.factors.items():
        check_name(factor, "factor")
        f_lower = factor.lower()
        if f_lower in {"scenario", "seed", "out"}:
            raise InputError(f"factor name cannot be reserved name {factor!r}")
        if f_lower in seen_factors:
            raise InputError(
                f"duplicate factor name {factor!r} (case-insensitive conflict with {seen_factors[f_lower]!r})"
            )
        seen_factors[f_lower] = factor

        for opt in options.keys():
            check_name(opt, "option")

    # 5. Placeholders in command elements. A legacy matrix may only use {task} through a
    # factor of that name; the runner-owned task file is a faultmatrix.yaml caller's choice.
    allowed_placeholders = set(matrix.factors.keys()) | {"scenario", "seed", "out"}
    if task_input:
        allowed_placeholders.add("task")
    for cmd_elem in matrix.command:
        for placeholder in PLACEHOLDER_RE.findall(cmd_elem):
            if placeholder not in allowed_placeholders:
                raise InputError(f"unknown placeholder '{{{placeholder}}}' in command")

        rem = cmd_elem
        for name in allowed_placeholders:
            rem = rem.replace(f"{{{name}}}", "")
        if "{" in rem or "}" in rem:
            raise InputError(
                f"unbalanced or nested braces in command element {cmd_elem!r}"
            )

    # 6. Exclude entries non-empty, known factors/options; incumbent names every factor once with known options
    for entry in matrix.exclude:
        if not entry:
            raise InputError(f"empty exclude entry: {entry!r}")
        for f, opt in entry.items():
            if f not in matrix.factors:
                raise InputError(f"exclude names unknown factor {f!r}")
            if opt not in matrix.factors[f]:
                raise InputError(
                    f"exclude names unknown option {opt!r} for factor {f!r}"
                )

    if matrix.incumbent is not None:
        missing = set(matrix.factors.keys()) - set(matrix.incumbent.keys())
        if missing:
            missing_name = sorted(missing)[0]
            raise InputError(f"incumbent missing factor {missing_name!r}")
        extra = set(matrix.incumbent.keys()) - set(matrix.factors.keys())
        if extra:
            extra_name = sorted(extra)[0]
            raise InputError(f"incumbent names unknown factor {extra_name!r}")
        for f, opt in matrix.incumbent.items():
            if opt not in matrix.factors[f]:
                raise InputError(
                    f"incumbent names unknown option {opt!r} for factor {f!r}"
                )

    return matrix


def load_scenarios(matrix_path: Path, matrix: Matrix) -> list[Scenario]:
    """Load and validate scenarios.json relative to matrix.json's directory."""
    matrix_path = Path(matrix_path)
    scenarios_path = matrix_path.parent / matrix.scenarios
    raw = _read_json(scenarios_path)

    if not isinstance(raw, list):
        raise InputError(f"{scenarios_path.name}: top-level JSON must be a list")

    scenarios: list[Scenario] = []
    seen_ids: dict[str, str] = {}
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            raise InputError(f"{scenarios_path.name}: item {i} must be a JSON object")
        try:
            sc = Scenario.model_validate(item)
        except ValidationError as e:
            loc_str, msg = _format_pydantic_error(e)
            loc_prefix = f".{loc_str}: " if loc_str else ": "
            raise InputError(f"{scenarios_path.name}: [{i}]{loc_prefix}{msg}")

        check_name(sc.id, "scenario")

        id_lower = sc.id.lower()
        if id_lower in seen_ids:
            raise InputError(
                f"duplicate scenario id case-insensitively: {sc.id!r} and {seen_ids[id_lower]!r}"
            )
        seen_ids[id_lower] = sc.id

        scenarios.append(sc)

    return scenarios
