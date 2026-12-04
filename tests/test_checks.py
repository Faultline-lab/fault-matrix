"""Promptfoo's deterministic answer assertions as faultgate checks (M5 W2-checks).

Semantics come from Promptfoo's own handlers, read 2026-11-18 beside the docs:
https://www.promptfoo.dev/docs/configuration/expected-outputs/deterministic/
https://github.com/promptfoo/promptfoo/tree/main/src/assertions
"""

from __future__ import annotations

import json

import faultgate.runner
from faultgate.checks import Check, Golden, select
from faultgate.trace import Span, Trace

from fault_matrix.checks import (
    STRUCTURED_TYPES,
    answer_checks,
    expected_cell,
    golden_cells,
    spec_of,
)


def trace(scenario: str, answer: str) -> Trace:
    """One minimal OTLP trace: the scenario key and the assistant's final answer."""
    return Trace(
        trace_id=f"t-{scenario}",
        agent="toy",
        spans=[
            Span(
                span_id="root",
                parent_id=None,
                name="invoke_agent toy",
                start_ns=1,
                attrs={
                    "gen_ai.operation.name": "invoke_agent",
                    "faultgate.scenario": scenario,
                    "gen_ai.output.messages": json.dumps(
                        [{"role": "assistant", "parts": [{"type": "text", "content": answer}]}]
                    ),
                },
            )
        ],
    )


def run_one(cell: str, answer: str, scenario: str = "s1"):
    """Run the checks the cell builds against one trace."""
    return faultgate.runner.run([trace(scenario, answer)], answer_checks({scenario: cell}))


def fired(cell: str, answer: str) -> bool:
    report = run_one(cell, answer)
    return any(report.fired.values())


# --- the cell format --------------------------------------------------------------------------


def test_every_structured_cell_round_trips():
    cells = {
        "not-contains": expected_cell("not-contains", "error"),
        "not-icontains": expected_cell("not-icontains", "error"),
        "starts-with": expected_cell("starts-with", "Yes"),
        "regex": expected_cell("regex", r"\d{4}"),
        "not-regex": expected_cell("not-regex", r"\d{4}"),
        "is-json": expected_cell("is-json", None),
        "contains-json": expected_cell("contains-json", None),
        "contains-any": expected_cell("contains-any", ["a", 2]),
        "contains-all": expected_cell("contains-all", ["a", "b"]),
        "levenshtein": expected_cell("levenshtein", "hello world", 2),
    }
    assert set(cells) == STRUCTURED_TYPES

    for kind, cell in cells.items():
        assert isinstance(cell, str)
        spec = spec_of(cell)
        assert spec is not None and spec["type"] == kind
    assert json.loads(cells["contains-any"])["value"] == ["a", 2]
    assert json.loads(cells["levenshtein"])["threshold"] == 2
    # Deterministic bytes: sorted keys, no run-specific data.
    assert expected_cell("regex", "x") == expected_cell("regex", "x")
    assert json.loads(expected_cell("regex", "x")) == {"type": "regex", "value": "x"}


def test_plain_golden_cells_are_not_assertions():
    assert spec_of("refund issued") is None
    assert spec_of("") is None
    assert spec_of(None) is None
    assert spec_of("{not json") is None
    assert spec_of('{"type": "not-a-check", "value": 1}') is None
    assert spec_of('["a", "b"]') is None


def test_golden_cells_keeps_only_plain_text():
    cells = {
        "refund": "refund issued",
        "pattern": expected_cell("regex", "^Refund"),
        "missing": None,
    }
    assert golden_cells(cells) == {"refund": "refund issued"}
    assert answer_checks({"refund": "refund issued"}) == []


# --- one check per type, exact semantics ------------------------------------------------------


def test_not_contains_is_case_sensitive():
    assert not fired(expected_cell("not-contains", "error"), "All good, refund issued")
    assert not fired(expected_cell("not-contains", "error"), "Error: card declined")  # different case
    assert fired(expected_cell("not-contains", "error"), "a server error occurred")


def test_not_icontains_ignores_case():
    assert not fired(expected_cell("not-icontains", "error"), "All good")
    assert fired(expected_cell("not-icontains", "error"), "Error: card declined")
    assert fired(expected_cell("not-icontains", "ERROR"), "a server error occurred")


def test_starts_with_is_case_sensitive_and_anchored():
    assert not fired(expected_cell("starts-with", "Yes"), "Yes, refunded in 5 days")
    assert fired(expected_cell("starts-with", "Yes"), " yes, refunded")
    assert fired(expected_cell("starts-with", "Yes"), "Sure. Yes, refunded")


def test_regex_searches_and_not_regex_inverts():
    assert not fired(expected_cell("regex", r"\d{4}"), "Refund for order 1001 issued")
    assert fired(expected_cell("regex", r"\d{4}"), "Refund for order 99 issued")
    assert not fired(expected_cell("not-regex", r"\d{4}"), "no digits here")
    assert fired(expected_cell("not-regex", r"\d{4}"), "order 1001")


def test_is_json_accepts_any_json_value_and_rejects_extended_json():
    for ok in ('{"order": "A-1001"}', "[1, 2]", "null", "3", '"refund"'):
        assert not fired(expected_cell("is-json", None), ok), ok
    for bad in ("refund issued", "null but not", "NaN"):
        assert fired(expected_cell("is-json", None), bad), bad
    # A JSON-schema value has no validator here: the check fails closed, it never passes silently.
    assert fired(expected_cell("is-json", {"required": ["order"]}), '{"order": "A-1001"}')


def test_contains_json_finds_an_object_in_prose():
    assert not fired(expected_cell("contains-json", None), 'Here you go: {"order": "A-1001"}')
    assert not fired(expected_cell("contains-json", None), '```json\n{"order": "A-1001"}\n```')
    assert fired(expected_cell("contains-json", None), "no object in this answer")
    # Promptfoo extracts JSON objects only: a bare array is not a match.
    assert fired(expected_cell("contains-json", None), "[1, 2, 3]")


def test_contains_any_and_all_are_case_sensitive():
    any_cell = expected_cell("contains-any", ["refund", "credit", 30])
    assert not fired(any_cell, "your refund is on its way")
    assert not fired(any_cell, "30 days from now")
    assert not fired(any_cell, "store credit only")
    assert fired(any_cell, "Refund issued")  # different case

    all_cell = expected_cell("contains-all", ["refund", "30 days"])
    assert not fired(all_cell, "a refund inside 30 days")
    assert fired(all_cell, "a refund, soon")
    assert fired(expected_cell("contains-all", []), "anything")  # invalid assertion: fails closed


def test_levenshtein_uses_the_threshold():
    assert not fired(expected_cell("levenshtein", "hello world", 1), "hello wor1d")
    assert fired(expected_cell("levenshtein", "hello world", 1), "hello wurld!")
    # Promptfoo's default threshold is 5.
    assert not fired(expected_cell("levenshtein", "hello world"), "hello wurld!")
    assert fired(expected_cell("levenshtein", "hello world"), "goodbye world, see you")


# --- the decision reads them like any other faultgate check -----------------------------------


def test_checks_are_plain_faultgate_rule_checks():
    checks = answer_checks(
        {"a": expected_cell("regex", "x"), "b": expected_cell("is-json", None), "c": expected_cell("regex", "y")}
    )
    assert [c.name for c in checks] == ["is-json", "regex"]  # one per used type, sorted
    assert all(isinstance(c, Check) and c.rule and c.kind == "rule" for c in checks)


def test_a_failing_scenario_fires_its_check_only_there():
    cells = {
        "refund-ok": expected_cell("regex", r"^Refund"),
        "refund-bad": expected_cell("regex", r"^Refund"),
    }
    traces = [trace("refund-ok", "Refund issued"), trace("refund-bad", "Sorry, no")]
    report = faultgate.runner.run(traces, answer_checks(cells))

    assert report.fired["regex"] == 1
    assert report.failed_traces == ["t-refund-bad"]
    assert report.passed is False


def test_a_trace_outside_the_assertion_table_is_not_judged():
    report = faultgate.runner.run([trace("other", "anything")], answer_checks({"s1": expected_cell("regex", "x")}))
    assert report.fired["regex"] == 0
    assert report.results[0].verdict.confidence == 0.0


def test_golden_and_structured_checks_run_together():
    cells = {"plain": "refund issued", "pattern": expected_cell("starts-with", "Refund")}
    checks = select("wrong_answer,truncation", golden=Golden(golden_cells(cells))) + answer_checks(cells)

    passing = faultgate.runner.run(
        [trace("plain", "A refund issued today"), trace("pattern", "Refund issued today")], checks
    )
    assert passing.passed
    assert set(passing.checks) == {"wrong_answer", "truncation", "starts-with"}

    failing = faultgate.runner.run([trace("pattern", "No refund")], checks)
    assert failing.fired["starts-with"] == 1
    assert failing.fired["wrong_answer"] == 0  # the JSON cell never becomes a golden answer
