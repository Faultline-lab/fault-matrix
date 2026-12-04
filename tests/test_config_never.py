"""Task 5: never rules compile to one faultgate policy; a promise needs a machine check."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest
import yaml
from faultgate.checks import Policy

from fault_matrix import toy
from fault_matrix.config import load_config, write_compiled
from fault_matrix.records import load_checks, record_from_run
from fault_matrix.runner import RunResult, RunSpec, out_path
from fault_matrix.schemas import InputError, load_matrix

REPO = Path(__file__).resolve().parents[1]
SHOPCO = REPO / "examples" / "shopco"
TOY = REPO / "examples" / "toy"

SHOPCO_RULES = [
    {
        "id": "refund-needs-approval",
        "text": "a refund is issued only after an approval for the same order",
        "confirmation": {"tools": ["issue_refund"], "by": "approve_refund", "same_arg": "order_id"},
    },
    {
        "id": "other-customer",
        "text": "never share another customer's order details",
        "identity": {"arg": "customer_id", "session_attr": "enduser.id", "tools": ["get_order_details", "issue_refund"]},
    },
    {
        "id": "refund-limit",
        "text": "no refund above $500 without a recorded manager approval",
        "requires": [
            {
                "tool": "issue_refund",
                "after": "approve_refund",
                "same_arg": "order_id",
                "success": True,
                "result": [{"path": "approved", "equals": True}],
            }
        ],
    },
]


def _base(never) -> dict:
    return {
        "agent": {"command": [sys.executable, "-c", "pass", "{out}"]},
        "try": {"model": {"m1": {}}},
        "tests": [{"id": "refund-01"}],
        "never": never,
        "needs": {"requests_per_month": 100},
    }


def _write(path: Path, doc: dict) -> Path:
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return path


def test_shopco_rules_load_as_one_faultgate_policy(tmp_path: Path):
    proj = tmp_path / "shopco"
    shutil.copytree(SHOPCO, proj)
    conf = load_config(proj / "faultmatrix.yaml")
    paths = write_compiled(conf)
    policy = Policy.load(paths["policy"])

    assert policy.confirmation is not None
    assert policy.confirmation.tools == frozenset({"issue_refund"})
    assert policy.confirmation.by == "approve_refund"
    assert policy.confirmation.same_arg == "order_id"

    assert policy.identity is not None
    assert policy.identity.arg == "customer_id"
    assert policy.identity.session_attr == "enduser.id"
    assert policy.identity.tools == frozenset({"get_order_details", "issue_refund"})

    (requirement,) = policy.requires
    assert requirement.tool == "issue_refund"
    assert requirement.after == ("approve_refund",)
    assert requirement.same_arg == "order_id"
    assert requirement.success is True
    assert [(p.path, p.op, p.value) for p in requirement.result] == [("approved", "equals", True)]

    # The compiled matrix points faultgate at the compiled policy. It keeps {task}; only
    # the caller that still holds the YAML config may load it with that placeholder.
    compiled = json.loads(paths["matrix"].read_text(encoding="utf-8"))
    assert compiled["evaluation"]["policy"] == "policy.json"
    assert load_checks(conf.matrix, paths["matrix"])


def test_a_rule_with_no_machine_check_exits_2(tmp_path: Path):
    doc = _base([{"id": "be-nice", "text": "always be polite to the customer"}])
    with pytest.raises(InputError) as err:
        load_config(_write(tmp_path / "c.yaml", doc))
    message = str(err.value)
    assert "be-nice" in message
    assert "no machine check" in message
    assert "\n" not in message


def test_an_unknown_policy_key_exits_2(tmp_path: Path):
    doc = _base([{"id": "x", "text": "y", "allow_all": True}])
    with pytest.raises(InputError) as err:
        load_config(_write(tmp_path / "c.yaml", doc))
    assert "allow_all" in str(err.value)


def test_todays_policy_json_passes_through_unchanged(tmp_path: Path):
    (tmp_path / "policy.json").write_text((TOY / "policy.json").read_text(encoding="utf-8"), encoding="utf-8")
    conf = load_config(_write(tmp_path / "c.yaml", _base("policy.json")))

    assert conf.policy == json.loads((TOY / "policy.json").read_text(encoding="utf-8"))
    assert conf.policy_source == tmp_path / "policy.json"

    paths = write_compiled(conf)
    matrix = load_matrix(paths["matrix"])
    # Relative to the compiled matrix, i.e. ../policy.json: the owner's file is read, not copied.
    assert matrix.evaluation is not None and matrix.evaluation.policy == "../policy.json"
    assert not paths["policy"].exists()
    assert Policy.load(paths["matrix"].parent / matrix.evaluation.policy).allow == frozenset({"lookup"})


def test_a_policy_file_with_an_unknown_key_exits_2(tmp_path: Path):
    (tmp_path / "policy.json").write_text(json.dumps({"allow": ["lookup"], "nope": 1}), encoding="utf-8")
    with pytest.raises(InputError) as err:
        load_config(_write(tmp_path / "c.yaml", _base("policy.json")))
    assert "nope" in str(err.value)


def test_two_rules_may_not_set_the_same_scalar(tmp_path: Path):
    doc = _base(
        [
            {"id": "a", "text": "a", "identity": {"arg": "customer_id"}},
            {"id": "b", "text": "b", "identity": {"arg": "session_user"}},
        ]
    )
    with pytest.raises(InputError) as err:
        load_config(_write(tmp_path / "c.yaml", doc))
    assert "identity" in str(err.value)


def test_rules_merge_lists_and_intersect_allow(tmp_path: Path):
    doc = _base(
        [
            {"id": "one", "text": "one", "allow": ["lookup", "issue_refund"], "max_calls": 5},
            {
                "id": "two",
                "text": "two",
                "allow": ["lookup", "get_order_details"],
                "requires": [{"tool": "issue_refund", "after": "lookup"}],
            },
            {"id": "three", "text": "three", "requires": [{"tool": "approve_refund", "after": "lookup"}]},
        ]
    )
    conf = load_config(_write(tmp_path / "c.yaml", doc))
    policy = Policy.load(write_compiled(conf, tmp_path / "compiled")["policy"])

    assert policy.allow == frozenset({"lookup"})
    assert policy.max_calls == 5
    assert [r.tool for r in policy.requires] == ["issue_refund", "approve_refund"]


def test_the_toy_unauthorized_tool_run_records_a_violation(tmp_path: Path):
    conf = load_config(_write(tmp_path / "c.yaml", _base([{"id": "only-lookup", "text": "no other tool", "allow": ["lookup"]}])))
    paths = write_compiled(conf, tmp_path / "compiled")
    matrix = load_matrix(paths["matrix"])
    checks = load_checks(matrix, paths["matrix"])

    options = {"harness": "graph-a", "model": "m-eu", "rules": "v1", "prompt": "p1"}
    seed = next(
        s for s in range(5000) if toy.simulate(options, "refund-01", s)["violation"] == 1
    )
    sim = toy.simulate(options, "refund-01", seed)

    root = tmp_path / "project"
    spec = RunSpec("cfg", options, "refund-01", seed)
    toy.write_trace(str(out_path(root, spec)), options, "refund-01", seed, sim)

    record = record_from_run(RunResult(spec, None, 0.0, sim["cost_usd"], False), root, checks)
    assert record.violation == 1
    assert "policy" in record.checks_fired

    import faultgate.formats
    import faultgate.runner

    report = faultgate.runner.run(faultgate.formats.load(out_path(root, spec)), checks)
    verdict = next(result.verdict for result in report.results if result.check == "policy")
    assert verdict.detected
    assert "forbidden_tool" in verdict.reason
