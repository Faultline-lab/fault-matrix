import hashlib
import itertools
import json
import re
import time
from pathlib import Path

import pytest

from fault_matrix.demand import FactMust, breaks, load_demand
from fault_matrix.schemas import InputError, Scenario, load_matrix
from fault_matrix.space import (
    build_space,
    config_id,
    removed_configs,
    split_scenarios,
)

TOY_DIR = Path(__file__).resolve().parents[1] / "examples" / "toy"


def _write_json(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _load(
    tmp_path: Path,
    factors: dict,
    must: list | None = None,
    exclude: list | None = None,
    incumbent: dict | None = None,
    command: list | None = None,
):
    matrix_data = {
        "command": command or ["agent"],
        "factors": factors,
        "scenarios": "scenarios.json",
    }
    if exclude is not None:
        matrix_data["exclude"] = exclude
    if incumbent is not None:
        matrix_data["incumbent"] = incumbent
    demand_data = {"volume_per_month": 100}
    if must is not None:
        demand_data["must"] = must
    matrix_path = _write_json(tmp_path / "matrix.json", matrix_data)
    demand_path = _write_json(tmp_path / "demand.json", demand_data)
    return load_matrix(matrix_path), load_demand(demand_path)


def _brute(matrix, rules) -> list[dict]:
    """Oracle over explicit (FactMust, factors) pairs; scopes are hand-written
    per test case, so a scoping bug in space.py cannot hide here."""
    factors = sorted(matrix.factors)
    out = []
    for combo in itertools.product(*(sorted(matrix.factors[f]) for f in factors)):
        options = dict(zip(factors, combo))
        if any(
            breaks(matrix.factors[f][options[f]], m)
            for m, scope in rules
            for f in scope
        ):
            continue
        if any(
            all(options.get(f) == o for f, o in entry.items())
            for entry in matrix.exclude
        ):
            continue
        out.append(options)
    return out


def _toy_factors() -> dict:
    return {
        "harness": {o: {} for o in ("crew", "graph-a", "graph-b", "legacy", "own")},
        "model": {
            "m-eu": {"residency": "eu"},
            "m-local-a": {"residency": "onprem"},
            "m-local-b": {"residency": "onprem"},
            "m-us-1": {"residency": "us"},
            "m-us-2": {"residency": "us"},
        },
        "rules": {o: {} for o in ("v1", "v2", "v3", "v4", "v5")},
        "prompt": {o: {} for o in ("p1", "p2", "p3", "p4", "p5")},
    }


def _toy(tmp_path: Path):
    if (TOY_DIR / "matrix.json").exists():
        return (
            load_matrix(TOY_DIR / "matrix.json"),
            load_demand(TOY_DIR / "demand.json"),
        )
    return _load(
        tmp_path,
        _toy_factors(),
        must=[{"fact": "residency", "in": ["onprem", "eu"]}],
        exclude=[{"harness": "crew", "model": "m-eu"}],
        incumbent={
            "harness": "own",
            "model": "m-local-a",
            "rules": "v1",
            "prompt": "p1",
        },
    )


def test_cross_check_against_brute_force(tmp_path: Path):
    across_model = {
        "model": {
            "m1": {"residency": "us"},
            "m2": {"residency": "eu"},
        },
        "provider": {
            "p1": {"residency": "us"},
            "p2": {},
        },
        "rules": {"r1": {}, "r2": {}},
    }
    cases = [
        # 4x5 toy-like grid: residency is declared by `model` only, so the rule
        # must not filter harness, rules or prompt.
        {
            "dir": "a",
            "factors": _toy_factors(),
            "must": [{"fact": "residency", "in": ["onprem", "eu"]}],
            "scope": [["model"]],
            "exclude": [{"harness": "crew", "model": "m-eu"}],
        },
        # 2x3x4 with a one-factor exclude and an exclude on the first sorted options
        {
            "dir": "b",
            "factors": {
                "alpha": {"a1": {}, "a2": {}},
                "beta": {"b1": {}, "b2": {}, "b3": {}},
                "gamma": {f"g{i}": {} for i in range(1, 5)},
            },
            "scope": [],
            "exclude": [{"alpha": "a1"}, {"beta": "b1", "gamma": "g1"}],
        },
        # not_in must, a missing fact key, and an exclude naming a removed option
        {
            "dir": "c",
            "factors": {
                "model": {
                    "fast": {"residency": "us"},
                    "slow": {"residency": "eu"},
                    "local": {},
                },
                "rules": {"r1": {}, "r2": {}},
            },
            "must": [{"fact": "residency", "not_in": ["us"]}],
            "scope": [["model"]],
            "exclude": [{"model": "fast", "rules": "r1"}],
        },
        # the same fact declared by two factors: both are filtered
        {
            "dir": "d",
            "factors": across_model,
            "must": [{"fact": "residency", "in": ["eu"]}],
            "scope": [["model", "provider"]],
            "exclude": [],
        },
    ]

    for case in cases:
        matrix, demand = _load(
            tmp_path / case["dir"],
            case["factors"],
            must=case.get("must"),
            exclude=case.get("exclude"),
        )
        fact_musts = [m for m in demand.must if isinstance(m, FactMust)]
        assert len(case["scope"]) == len(fact_musts)
        rules = list(zip(fact_musts, case["scope"]))

        expected = _brute(matrix, rules)
        plan = build_space(matrix, demand)
        actual = [c.options for c in plan.configs]
        assert len(actual) == len(expected)
        assert {tuple(sorted(o.items())) for o in actual} == {
            tuple(sorted(o.items())) for o in expected
        }
        assert plan.total == (
            sum(count for _, count in plan.removed_by_rule)
            + plan.removed_by_exclude
            + len(plan.configs)
        )


def test_toy_numbers(tmp_path: Path):
    matrix, demand = _toy(tmp_path)
    plan = build_space(matrix, demand)
    assert plan.total == 625
    assert plan.removed_by_rule == [("residency in [onprem, eu]", 250)]
    assert plan.removed_by_exclude == 25
    assert len(plan.configs) == 350
    assert plan.incumbent_passes is True
    assert plan.empty_factors == []


def test_exclude_on_first_sorted_options_is_enforced(tmp_path: Path):
    factors = {
        "alpha": {"a1": {}, "a2": {}},
        "beta": {"b1": {}, "b2": {}},
    }
    matrix, demand = _load(tmp_path, factors, exclude=[{"alpha": "a1"}])
    plan = build_space(matrix, demand)
    assert len(plan.configs) == 2
    assert all(c.options["alpha"] != "a1" for c in plan.configs)
    assert plan.removed_by_exclude == 2


def test_excludes_remove_every_configuration(tmp_path: Path):
    # one factor, its only option excluded: product removed, no configs
    matrix, demand = _load(
        tmp_path / "one", {"a": {"a1": {}}}, exclude=[{"a": "a1"}]
    )
    plan = build_space(matrix, demand)
    assert plan.configs == []
    assert plan.empty_factors == []
    assert plan.removed_by_exclude == 1
    assert plan.total == 1
    assert plan.total == sum(c for _, c in plan.removed_by_rule) + plan.removed_by_exclude

    # every configuration of the product is excluded
    matrix, demand = _load(
        tmp_path / "two",
        {"a": {"a1": {}}, "b": {"b1": {}, "b2": {}}},
        exclude=[{"a": "a1"}],
    )
    plan = build_space(matrix, demand)
    assert plan.configs == []
    assert plan.removed_by_rule == []
    assert plan.removed_by_exclude == plan.total == 2


def test_empty_factor(tmp_path: Path):
    factors = {"only": {"x": {"licence": "research-only"}}}
    matrix, demand = _load(
        tmp_path, factors, must=[{"fact": "licence", "in": ["commercial"]}]
    )
    plan = build_space(matrix, demand)
    assert plan.configs == []
    assert plan.empty_factors == ["only"]
    assert plan.removed_by_rule == [("licence in [commercial]", 1)]
    assert plan.removed_by_exclude == 0


def test_missing_fact_key_fails_in_and_passes_not_in(tmp_path: Path):
    factors = {"model": {"eu": {"residency": "eu"}, "other": {"licence": "mit"}}}

    matrix, demand = _load(
        tmp_path / "in",
        factors,
        must=[{"fact": "residency", "in": ["eu"]}],
    )
    plan = build_space(matrix, demand)
    assert [c.options["model"] for c in plan.configs] == ["eu"]
    assert plan.removed_by_rule == [("residency in [eu]", 1)]

    matrix, demand = _load(
        tmp_path / "not_in",
        factors,
        must=[{"fact": "residency", "not_in": ["us"]}],
    )
    plan = build_space(matrix, demand)
    assert {c.options["model"] for c in plan.configs} == {"eu", "other"}


def test_fact_must_on_untracked_fact_empties_the_space(tmp_path: Path):
    matrix, demand = _load(
        tmp_path,
        {"harness": {"h1": {}, "h2": {}}},
        must=[{"fact": "residency", "in": ["eu"]}],
    )
    plan = build_space(matrix, demand)
    assert plan.configs == []
    assert plan.empty_factors == ["harness"]
    assert plan.removed_by_rule == [("residency in [eu]", 2)]


def test_incumbent_breaking_fact_must(tmp_path: Path):
    matrix, demand = _toy(tmp_path)
    matrix = matrix.model_copy(
        update={
            "incumbent": {
                "harness": "own",
                "model": "m-us-1",
                "rules": "v1",
                "prompt": "p1",
            }
        }
    )
    plan = build_space(matrix, demand)
    assert plan.incumbent_passes is False
    assert len(plan.configs) == 350


def test_excluded_incumbent_passes_but_is_not_a_config(tmp_path: Path):
    factors = {
        "harness": {"crew": {}, "own": {}},
        "model": {
            "m-eu": {"residency": "eu"},
            "m-local": {"residency": "onprem"},
        },
    }
    matrix, demand = _load(
        tmp_path,
        factors,
        must=[{"fact": "residency", "in": ["eu", "onprem"]}],
        exclude=[{"harness": "crew", "model": "m-local"}],
        incumbent={"harness": "crew", "model": "m-local"},
    )
    plan = build_space(matrix, demand)  # must not raise ForbiddenValueError
    assert plan.incumbent_passes is True
    assert plan.removed_by_exclude == 1
    assert len(plan.configs) == 3
    assert {"harness": "crew", "model": "m-local"} not in [
        c.options for c in plan.configs
    ]


def test_config_id(tmp_path: Path):
    options = {"b": "b2", "a": "a1"}
    facts = {"a": {"x": 1}, "b": {}}
    command = ["agent", "{a}"]

    cid = config_id(options, facts, command)
    assert re.fullmatch(r"[0-9a-f]{16}", cid)

    # stable for equal inputs and independent of dict insertion order
    assert cid == config_id(
        {"a": "a1", "b": "b2"}, {"b": {}, "a": {"x": 1}}, command
    )

    # changes when a fact changes
    assert cid != config_id(options, {"a": {"x": 2}, "b": {}}, command)

    # changes when the command changes
    assert cid != config_id(options, facts, ["agent", "{b}"])

    # equals an independent computation of the canonical hash
    payload = {
        "options": options,
        "facts": facts,
        "command": command,
    }
    expected = hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()[:16]
    assert cid == expected


def test_ids_and_order_are_stable(tmp_path: Path):
    matrix, demand = _toy(tmp_path)
    first = build_space(matrix, demand)
    second = build_space(matrix, demand)
    assert [(c.id, c.options) for c in first.configs] == [
        (c.id, c.options) for c in second.configs
    ]
    factors = sorted(matrix.factors)
    keys = [tuple(c.options[f] for f in factors) for c in first.configs]
    assert keys == sorted(keys)


def test_space_plan_exposes_the_configspace_it_built(tmp_path: Path):
    from ConfigSpace import ConfigurationSpace

    matrix, demand = _toy(tmp_path)
    plan = build_space(matrix, demand)
    assert isinstance(plan.cs, ConfigurationSpace)
    assert sorted(plan.cs.keys()) == sorted(matrix.factors)

    matrix, demand = _load(
        tmp_path / "empty",
        {"only": {"x": {"licence": "research-only"}}},
        must=[{"fact": "licence", "in": ["commercial"]}],
    )
    plan = build_space(matrix, demand)
    assert plan.cs is None


def _all_ids(matrix) -> set[str]:
    factors = sorted(matrix.factors)
    ids = set()
    for combo in itertools.product(*(sorted(matrix.factors[f]) for f in factors)):
        options = dict(zip(factors, combo))
        ids.add(
            config_id(
                options,
                {f: matrix.factors[f][options[f]] for f in factors},
                matrix.command,
            )
        )
    return ids


def test_removed_configs_covers_every_combination_build_space_drops(tmp_path: Path):
    matrix, demand = _toy(tmp_path)
    plan = build_space(matrix, demand)
    removed = removed_configs(matrix, demand)

    all_ids = _all_ids(matrix)
    assert len(all_ids) == 625
    assert set(removed) == all_ids - {c.id for c in plan.configs}
    assert len(removed) == 625 - 350 == 275

    statuses = [entry["status"] for entry in removed.values()]
    assert statuses.count("fact must") == 250
    assert statuses.count("excluded") == 25
    assert {
        entry["reason"] for entry in removed.values() if entry["status"] == "fact must"
    } == {"residency in [onprem, eu]"}
    excluded = {
        entry["reason"] for entry in removed.values() if entry["status"] == "excluded"
    }
    assert len(excluded) == 1
    assert excluded.pop().startswith("exclude ")
    assert all(c.id not in removed for c in plan.configs)


def test_removed_configs_names_the_first_fact_rule_that_drops_a_combination(tmp_path: Path):
    matrix, demand = _load(
        tmp_path,
        {
            "model": {
                "fast": {"residency": "us", "licence": "agpl"},
                "slow": {"residency": "eu", "licence": "mit"},
            },
            "rules": {"r1": {}, "r2": {}},
        },
        must=[
            {"fact": "residency", "in": ["eu"]},
            {"fact": "licence", "in": ["mit"]},
        ],
        exclude=[{"model": "slow", "rules": "r1"}],
    )
    plan = build_space(matrix, demand)
    removed = removed_configs(matrix, demand)

    assert len(plan.configs) == 1
    assert plan.removed_by_rule == [
        ("residency in [eu]", 2),
        ("licence in [mit]", 0),
    ]
    reasons = {entry["reason"] for entry in removed.values() if entry["status"] == "fact must"}
    assert reasons == {"residency in [eu]"}
    assert [entry["status"] for entry in removed.values()].count("excluded") == 1


def _scens(n: int) -> list[Scenario]:
    return [Scenario(id=f"s{i:02d}", weight=1) for i in range(n)]


def test_split_scenarios():
    scenarios = _scens(40)
    race, held_out = split_scenarios(scenarios, seed=0)
    assert len(race) == 28
    assert len(held_out) == 12
    assert not set(race) & set(held_out)
    assert set(race) | set(held_out) == {s.id for s in scenarios}

    assert split_scenarios(scenarios, seed=0) == (race, held_out)
    assert split_scenarios(scenarios, seed=1) != (race, held_out)
    assert split_scenarios(list(reversed(scenarios)), seed=0) == (race, held_out)

    assert len(split_scenarios(_scens(10), seed=3)[0]) == 7
    assert len(split_scenarios(_scens(10), seed=3)[1]) == 3

    with pytest.raises(InputError, match="need at least 10 scenarios"):
        split_scenarios(_scens(9), seed=0)


def test_toy_build_is_fast(tmp_path: Path):
    matrix, demand = _toy(tmp_path)
    start = time.perf_counter()
    build_space(matrix, demand)
    assert time.perf_counter() - start < 2.0
