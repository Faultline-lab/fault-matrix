"""Promptfoo's deterministic answer assertions as faultgate checks (plan Task 8, M5 W2-checks).

`tests.csv` carries one `expected` cell per test. A plain cell is the golden answer, which faultgate
checks as a case-insensitive substring. A cell holding JSON is a Promptfoo assertion this module runs
as its own `faultgate.checks.Check`, so a failing assertion fires a named check and the run fails the
way a broken golden answer does. `golden_cells` removes those cells from the golden file: a pattern is
never compared as a literal substring.

Semantics from Promptfoo's own handlers, read 2026-11-18:
  https://www.promptfoo.dev/docs/configuration/expected-outputs/deterministic/
  https://github.com/promptfoo/promptfoo/tree/main/src/assertions
  (contains.ts, startsWith.ts, regex.ts, json.ts, levenshtein.ts, util/json.ts)

Known limits, all failing closed (a check that cannot run fails, never passes):
  - a JSON-schema `value` (is-json / contains-json) needs a JSON Schema validator we do not ship;
  - `regex` is Python's dialect, not JavaScript's; the importer reports a pattern Python cannot compile
    as lost, and `\\d` matches non-ASCII digits here where JavaScript's does not;
  - `contains-json` finds strict JSON objects, like Promptfoo, but not its YAML-tolerant recovery;
  - edit distance counts characters (code points); Promptfoo counts UTF-16 code units, which differ
    only for astral characters such as emoji.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from functools import partial
from typing import Any

from faultgate.checks import Check
from faultgate.judge import Verdict
from faultgate.trace import Trace

#: Assertion types carried as JSON in an `expected` cell. `equals`, `contains` and `icontains` stay
#: plain golden cells, which is where faultgate's own check reads them.
STRUCTURED_TYPES = frozenset(
    {
        "not-contains",
        "not-icontains",
        "starts-with",
        "regex",
        "not-regex",
        "is-json",
        "contains-json",
        "contains-any",
        "contains-all",
        "levenshtein",
    }
)

_JSON_TYPES = {"is-json", "contains-json"}


def expected_cell(kind: str, value: Any = None, threshold: Any = None) -> str:
    """One assertion as the JSON an `expected` cell holds (deterministic: sorted keys)."""
    spec: dict[str, Any] = {"type": kind}
    if value is not None:
        spec["value"] = value
    if threshold is not None:
        number = float(threshold)
        spec["threshold"] = int(number) if number.is_integer() else number
    return json.dumps(spec, sort_keys=True, ensure_ascii=False)


def spec_of(cell: str | None) -> dict | None:
    """The assertion a JSON `expected` cell carries, or None for a plain golden answer."""
    text = (cell or "").strip()
    if not text.startswith("{"):
        return None
    try:
        spec = json.loads(text)
    except ValueError:
        return None
    if not isinstance(spec, dict) or spec.get("type") not in STRUCTURED_TYPES:
        return None
    return spec


def golden_cells(expected: Mapping[str, str | None] | None) -> dict[str, str]:
    """The golden answers among the `expected` cells: every plain cell, no assertion cell."""
    return {key: cell for key, cell in (expected or {}).items() if cell and spec_of(cell) is None}


# --- the checks -------------------------------------------------------------------------------


def answer_checks(expected: Mapping[str, str | None] | None) -> list[Check]:
    """One faultgate check per assertion type used by the `expected` cells, sorted by name."""
    table: dict[str, list[dict]] = {}
    for key, cell in (expected or {}).items():
        spec = spec_of(cell)
        if spec is not None:
            table.setdefault(key, []).append(spec)
    kinds = sorted({spec["type"] for specs in table.values() for spec in specs})
    return [
        Check(
            kind,
            f"Promptfoo `{kind}` assertion from tests.csv `expected`.",
            rule=partial(_rule, table=table, kind=kind),
        )
        for kind in kinds
    ]


def _rule(t: Trace, table: dict[str, list[dict]], kind: str) -> Verdict:
    """Evaluate this scenario's assertions of one type; a trace with none is not judged."""
    specs = [spec for spec in table.get(t.key, ()) if spec["type"] == kind]
    if not specs:
        return Verdict(False, 0.0, f"no {kind} assertion for this scenario")
    failures = []
    for spec in specs:
        try:
            ok, detail = _EVALUATORS[kind](spec, t.answer)
        except (KeyError, TypeError, ValueError, re.error) as exc:
            ok, detail = False, f"the assertion could not run: {exc}"
        if not ok:
            failures.append(detail)
    return Verdict(
        bool(failures),
        1.0,
        "; ".join(failures) if failures else f"{len(specs)} {kind} assertion(s) passed",
    )


def _reject_constant(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")


def _json(text: str) -> Any:
    """Parse like JavaScript's JSON.parse: NaN and Infinity are not JSON."""
    return json.loads(text, parse_constant=_reject_constant)


def _contains_json(text: str) -> bool:
    decoder = json.JSONDecoder(parse_constant=_reject_constant)
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text, index)
        except ValueError:
            continue
        if isinstance(value, dict):
            return True
    return False


def _text(value: Any) -> str:
    """JavaScript's String(value) for the scalars Promptfoo accepts (string or number)."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _distance(a: str, b: str) -> int:
    """Levenshtein distance over characters; answers that differ by more than the threshold in
    length are cut before the quadratic table. shortcut: full O(len(a)*len(b)) table, band it
    when 10k-character answers must be measured."""
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, start=1):
        current = [i]
        for j, char_b in enumerate(b, start=1):
            current.append(
                min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (char_a != char_b))
            )
        previous = current
    return previous[-1]


def _not_contains(spec: dict, answer: str) -> tuple[bool, str]:
    value = _text(spec["value"])
    found = value in answer
    return not found, f"the answer {'contains' if found else 'does not contain'} {value!r}"


def _not_icontains(spec: dict, answer: str) -> tuple[bool, str]:
    value = _text(spec["value"])
    found = value.lower() in answer.lower()
    return not found, f"the answer {'contains' if found else 'does not contain'} {value!r} (ignoring case)"


def _starts_with(spec: dict, answer: str) -> tuple[bool, str]:
    value = _text(spec["value"])
    return answer.startswith(value), f"the answer {'starts' if answer.startswith(value) else 'does not start'} with {value!r}"


def _regex(spec: dict, answer: str) -> tuple[bool, str]:
    found = re.search(spec["value"], answer) is not None
    return found, f"the answer {'matches' if found else 'does not match'} {spec['value']!r}"


def _not_regex(spec: dict, answer: str) -> tuple[bool, str]:
    found = re.search(spec["value"], answer) is not None
    return not found, f"the answer {'matches' if found else 'does not match'} {spec['value']!r}"


def _is_json(spec: dict, answer: str) -> tuple[bool, str]:
    if spec.get("value") is not None:
        raise ValueError("a JSON-schema value is not supported; only the plain validity check is")
    _json(answer)
    return True, "the answer is valid JSON"


def _contains_json_check(spec: dict, answer: str) -> tuple[bool, str]:
    if spec.get("value") is not None:
        raise ValueError("a JSON-schema value is not supported; only the plain validity check is")
    found = _contains_json(answer)
    return found, f"the answer {'contains' if found else 'does not contain'} a JSON object"


def _list(spec: dict) -> list:
    values = spec["value"]
    if not isinstance(values, list) or not values:
        raise ValueError("the value must be a non-empty list")
    return values


def _contains_any(spec: dict, answer: str) -> tuple[bool, str]:
    values = [_text(value) for value in _list(spec)]
    found = [value for value in values if value in answer]
    return bool(found), f"the answer contains none of {values}"


def _contains_all(spec: dict, answer: str) -> tuple[bool, str]:
    values = [_text(value) for value in _list(spec)]
    missing = [value for value in values if value not in answer]
    return not missing, f"the answer is missing {missing}"


def _levenshtein(spec: dict, answer: str) -> tuple[bool, str]:
    value = spec["value"]
    if not isinstance(value, str):
        raise ValueError("the value must be a string")
    threshold = float(spec.get("threshold", 5))
    if abs(len(answer) - len(value)) > threshold:
        return False, f"Levenshtein distance exceeds the threshold {threshold:g} by length alone"
    distance = _distance(answer, value)
    return distance <= threshold, f"Levenshtein distance {distance} > threshold {threshold:g}"


_EVALUATORS: dict[str, Callable[[dict, str], tuple[bool, str]]] = {
    "not-contains": _not_contains,
    "not-icontains": _not_icontains,
    "starts-with": _starts_with,
    "regex": _regex,
    "not-regex": _not_regex,
    "is-json": _is_json,
    "contains-json": _contains_json_check,
    "contains-any": _contains_any,
    "contains-all": _contains_all,
    "levenshtein": _levenshtein,
}
