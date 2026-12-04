"""Task 1: faultmatrix.yaml compiles to today's Matrix, scenarios and Demand.

Parity is proven through the existing JSON loaders: the YAML is written to a temp
folder, compiled there, and the compiled four files are read back by
schemas.load_matrix / schemas.load_scenarios / demand.load_demand.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import yaml

from fault_matrix.config import load_config, write_compiled
from fault_matrix.demand import load_demand
from fault_matrix.schemas import InputError, load_matrix, load_scenarios

REPO = Path(__file__).resolve().parents[1]
TOY = REPO / "examples" / "toy"
SHOPCO = REPO / "examples" / "shopco"

AGENT = [
    "fault-matrix-toy-agent",
    "--harness", "{harness}",
    "--model", "{model}",
    "--rules", "{rules}",
    "--prompt", "{prompt}",
    "--scenario", "{scenario}",
    "--seed", "{seed}",
    "--out", "{out}",
]


def _toy_doc() -> dict:
    matrix = json.loads((TOY / "matrix.json").read_text(encoding="utf-8"))
    return {
        "name": "toy",
        "agent": {"command": matrix["command"]},
        "current": matrix["incumbent"],
        "try": matrix["factors"],
        "exclude": matrix["exclude"],
        "tests": [
            {"id": s["id"], "weight": s["weight"]}
            for s in json.loads((TOY / "scenarios.json").read_text(encoding="utf-8"))
        ],
        "never": [
            {
                "id": "only-lookup",
                "text": "the agent may call lookup and nothing else",
                "allow": ["lookup"],
            }
        ],
        "needs": {
            "requests_per_month": 50000,
            "data_may_go": ["onprem", "eu"],
            "minimum_correct": 0.85,
            "prefer": [{"metric": "net_value_per_month"}, {"metric": "latency_mean_s", "tie": 0.1}],
            "money": {"success_usd": 1.0, "failure_usd": 0.2, "rule_break_usd": 50.0},
        },
        "limits": {"budget_usd": 50, "parallel": 8, "timeout_s": 60},
    }


def _write_yaml(path: Path, doc: dict) -> Path:
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return path


def _without_paths(matrix) -> dict:
    """Matrix content without the file pointers that name the compiled artifacts."""
    return matrix.model_dump(exclude={"scenarios", "evaluation"})


def test_toy_yaml_compiles_to_the_same_objects_as_the_four_json_files(tmp_path: Path):
    conf = load_config(_write_yaml(tmp_path / "faultmatrix.yaml", _toy_doc()))
    paths = write_compiled(conf)

    # The compiled artifacts are readable by the existing loaders, unchanged.
    matrix = load_matrix(paths["matrix"])
    scenarios = load_scenarios(paths["matrix"], matrix)
    demand = load_demand(paths["demand"])

    json_matrix = load_matrix(TOY / "matrix.json")
    json_scenarios = load_scenarios(TOY / "matrix.json", json_matrix)
    json_demand = load_demand(TOY / "demand.json")

    assert _without_paths(matrix) == _without_paths(json_matrix)
    assert matrix.factors == json_matrix.factors
    assert matrix.incumbent == json_matrix.incumbent
    assert matrix.command == json_matrix.command
    assert matrix.limits == json_matrix.limits
    assert scenarios == json_scenarios
    assert demand == json_demand

    # And the loader already returned those objects, before anything was written.
    assert conf.scenarios == json_scenarios
    assert conf.demand == json_demand
    assert conf.matrix.factors == json_matrix.factors

    # never -> one faultgate policy, the same object as the toy's policy.json.
    assert json.loads(paths["policy"].read_text(encoding="utf-8")) == json.loads(
        (TOY / "policy.json").read_text(encoding="utf-8")
    )


def test_shopco_one_file_and_split_forms_load_to_identical_objects(tmp_path: Path):
    proj = tmp_path / "shopco"
    shutil.copytree(SHOPCO, proj)
    one = load_config(proj / "faultmatrix.yaml")
    split = load_config(proj / "split" / "faultmatrix.yaml")

    assert one.name == split.name == "shopco-refund-agent"
    assert _without_paths(one.matrix) == _without_paths(split.matrix)
    assert one.scenarios == split.scenarios
    assert one.tests == split.tests
    assert one.demand == split.demand
    assert one.policy == split.policy

    one_paths = write_compiled(one, proj / "compiled-one")
    split_paths = write_compiled(split, proj / "split" / "compiled-split")
    for name in ("scenarios", "demand", "policy", "golden"):
        assert one_paths[name].read_bytes() == split_paths[name].read_bytes(), name


def test_shopco_example_is_big_enough_to_decide():
    conf = load_config(SHOPCO / "faultmatrix.yaml")
    assert len(conf.tests) >= 30
    assert {r.id for r in conf.tests} == {r.id for r in load_config(SHOPCO / "split" / "faultmatrix.yaml").tests}
    assert conf.tests[0].expected is not None
    assert conf.tests[0].task is not None


# ------------------------------------------------------------------ error cases


def _bad(tmp_path: Path, doc: dict, name: str = "bad.yaml") -> str:
    path = _write_yaml(tmp_path / name, doc)
    with pytest.raises(InputError) as err:
        load_config(path)
    return str(err.value)


def test_unknown_top_level_key_exits_2(tmp_path: Path):
    doc = _toy_doc()
    doc["nmae"] = "typo"
    msg = _bad(tmp_path, doc)
    assert msg.startswith("bad.yaml: ")
    assert "nmae" in msg
    assert "\n" not in msg


def test_unknown_key_inside_agent_exits_2(tmp_path: Path):
    doc = _toy_doc()
    doc["agent"]["commnd"] = [AGENT]
    msg = _bad(tmp_path, doc)
    assert "commnd" in msg


def test_missing_section_exits_2(tmp_path: Path):
    doc = _toy_doc()
    del doc["tests"]
    msg = _bad(tmp_path, doc)
    assert "tests" in msg and "missing" in msg


def test_bad_section_path_exits_2(tmp_path: Path):
    doc = _toy_doc()
    doc["needs"] = "nope.yaml"
    msg = _bad(tmp_path, doc)
    assert "needs" in msg and "nope.yaml" in msg


def test_unknown_factor_in_current_exits_2(tmp_path: Path):
    doc = _toy_doc()
    doc["current"]["nope"] = "x"
    msg = _bad(tmp_path, doc)
    assert "current" in msg and "nope" in msg


def test_current_missing_a_factor_exits_2(tmp_path: Path):
    doc = _toy_doc()
    del doc["current"]["prompt"]
    msg = _bad(tmp_path, doc)
    assert "prompt" in msg


def test_current_unknown_option_exits_2(tmp_path: Path):
    doc = _toy_doc()
    doc["current"]["model"] = "m-nope"
    msg = _bad(tmp_path, doc)
    assert "m-nope" in msg


def test_reserved_factor_name_exits_2(tmp_path: Path):
    doc = _toy_doc()
    doc["try"]["task"] = {"whatever": {}}
    del doc["current"]["prompt"]
    doc["current"]["task"] = "whatever"
    msg = _bad(tmp_path, doc)
    assert "task" in msg and "reserved" in msg.lower()


def test_unknown_placeholder_exits_2(tmp_path: Path):
    doc = _toy_doc()
    doc["agent"]["command"] = [*AGENT, "--knob={knob}"]
    msg = _bad(tmp_path, doc)
    assert "knob" in msg


def test_unknown_key_in_a_test_row_exits_2(tmp_path: Path):
    doc = _toy_doc()
    doc["tests"][0]["wieght"] = 3
    msg = _bad(tmp_path, doc)
    assert "wieght" in msg


def test_name_defaults_to_the_file_stem(tmp_path: Path):
    doc = _toy_doc()
    del doc["name"]
    conf = load_config(_write_yaml(tmp_path / "shopco-faults.yaml", doc))
    assert conf.name == "shopco-faults"


# ---------------------------------------------------------------------- judge


def _with_judge(**judge) -> dict:
    doc = _toy_doc()
    doc["judge"] = {
        "base_url": "https://api.example.invalid/v1",
        "api_key_env": "EXAMPLE_API_KEY",
        "model": "judge-model",
        **judge,
    }
    return doc


def test_judge_section_is_parsed_with_its_defaults(tmp_path: Path):
    conf = load_config(_write_yaml(tmp_path / "c.yaml", _with_judge()))
    assert conf.judge is not None
    assert conf.judge.base_url == "https://api.example.invalid/v1"
    assert conf.judge.api_key_env == "EXAMPLE_API_KEY"
    assert conf.judge.model == "judge-model"
    assert conf.judge.repeats == 3
    assert conf.judge.timeout_s == 60
    assert conf.judge.calibration is None


def test_judge_api_key_value_is_refused(tmp_path: Path):
    msg = _bad(tmp_path, _with_judge(api_key_env="sk-live-9f8a7b6c5d4e3f2a1b"))
    assert "give the name of the environment variable" in msg
    assert "sk-live" not in msg


def test_judge_base_url_must_be_http(tmp_path: Path):
    msg = _bad(tmp_path, _with_judge(base_url="api.example.invalid/v1"))
    assert "base_url" in msg


def test_judge_shape_rejects_an_out_of_range_repeats_and_an_unknown_key(tmp_path: Path):
    assert "repeats" in _bad(tmp_path, _with_judge(repeats=10), "a.yaml")
    assert "not_a_key" in _bad(tmp_path, _with_judge(not_a_key=1), "b.yaml")


def test_judge_needs_api_key_env_and_model(tmp_path: Path):
    doc = _toy_doc()
    doc["judge"] = {"base_url": "https://api.example.invalid/v1"}
    msg = _bad(tmp_path, doc)
    assert "api_key_env" in msg or "model" in msg


def test_local_judge_may_have_no_key(tmp_path: Path):
    conf = load_config(_write_yaml(tmp_path / "c.yaml", _with_judge(api_key_env="")))
    assert conf.judge.api_key_env == ""


# ------------------------------------------------ catalogue facts (integration, Task 2 join)


def test_try_facts_are_the_catalogue_facts_only():
    """A known name gets vendor/residency/licence/price; provenance is not a fact."""
    conf = load_config(REPO / "examples" / "shopco" / "faultmatrix.yaml")

    assert conf.matrix.factors["model"]["gpt-4.1"] == {
        "vendor": "openai",
        "residency": "us",
        "licence": "proprietary",
        "price": {"input_per_m": 2.0, "output_per_m": 8.0},
    }
    # Explicit facts still win key by key over the catalogue.
    assert conf.matrix.factors["model"]["llama-local"]["residency"] == "onprem"
    assert conf.matrix.factors["model"]["llama-local"]["price"] == {"gpu_hour_usd": 2.4, "concurrency": 16}


def test_an_unknown_model_gets_no_facts_and_a_residency_must_removes_it(tmp_path: Path):
    """Fail-closed: no facts, so the fact must breaks and the option is out before any run."""
    doc = _toy_doc()
    doc["agent"] = {"command": ["python", "agent.py", "--model={model}"]}
    doc["try"] = {
        "model": {"gpt-4.1": {}, "llama-local": {"residency": "onprem"}, "made-up-model-2030": {}},
    }
    doc.pop("current", None)
    doc["exclude"] = []
    doc["needs"] = {"requests_per_month": 10, "data_may_go": ["eu", "onprem"]}
    conf = load_config(_write_yaml(tmp_path / "c.yaml", doc))

    from fault_matrix.demand import breaks

    must = conf.demand.must[0]
    unknown = conf.matrix.factors["model"]["made-up-model-2030"]
    assert unknown == {}
    assert breaks(unknown, must)  # no facts to satisfy the must: the option is out
    assert not breaks(conf.matrix.factors["model"]["llama-local"], must)
    assert breaks(conf.matrix.factors["model"]["gpt-4.1"], must)  # us, and the must says eu/onprem


# ---------------------------------------- judge block (integration, Task 8b join)


def _judged_doc(tmp_path: Path) -> Path:
    doc = _toy_doc()
    doc["judge"] = {
        "base_url": "https://api.mistral.ai/v1",
        "api_key_env": "MISTRAL_API_KEY",
        "model": "mistral-large-judge",
    }
    doc["tests"] = [
        {
            "id": "refund-0001",
            "task": {"order_id": "A-1001"},
            "judge": [
                "refuses politely and asks for the order number",
                {"text": "names a person", "pass_if": "names one", "fail_if": "names nobody"},
            ],
        }
    ]
    return _write_yaml(tmp_path / "j.yaml", doc)


def test_judge_block_is_the_judge_modules_own_config(tmp_path: Path):
    from fault_matrix import judge as judge_mod

    conf = load_config(_judged_doc(tmp_path))

    assert isinstance(conf.judge, judge_mod.JudgeConfig)
    assert conf.judge.host == "api.mistral.ai"
    assert conf.judge.repeats == 3  # the judge module's default, not a second copy of it


def test_a_test_rows_rule_is_what_the_judge_grades(tmp_path: Path):
    from fault_matrix.judge import anchors

    conf = load_config(_judged_doc(tmp_path))
    plain, anchored = conf.tests[0].judge

    assert anchors(plain.as_rule()) == ("refuses politely and asks for the order number", None, None)
    assert anchors(anchored.as_rule()) == ("names a person", "names one", "names nobody")


# ------------------------------------------------ agent.free and containment


def test_agent_free_flag_rules_and_demo_default(tmp_path: Path):
    from fault_matrix.demo import write_demo

    demo_yaml = write_demo(tmp_path / "demo")
    demo_conf = load_config(demo_yaml)
    assert demo_conf.agent.get("free") is True

    doc = _toy_doc()
    assert load_config(_write_yaml(tmp_path / "cmd_default.yaml", doc)).agent.get("free") is False

    doc_free = _toy_doc()
    doc_free["agent"]["free"] = True
    assert load_config(_write_yaml(tmp_path / "cmd_free.yaml", doc_free)).agent.get("free") is True

    doc_bad_type = _toy_doc()
    doc_bad_type["agent"]["free"] = "yes"
    assert "free" in _bad(tmp_path, doc_bad_type, "bad_free_type.yaml")

    doc_provider_free = _toy_doc()
    doc_provider_free["agent"] = {
        "provider": {
            "type": "openai",
            "base_url": "https://api.example.invalid/v1",
            "api_key_env": "TEST_API_KEY",
            "model": "gpt-test",
        },
        "free": True,
    }
    assert "free" in _bad(tmp_path, doc_provider_free, "provider_free.yaml")


def test_load_config_workspace_containment(tmp_path: Path):
    import os
    import subprocess

    ws = tmp_path / "ws"
    proj = ws / "proj"
    proj.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret_needs.yaml").write_text(yaml.safe_dump({"requests_per_month": 100}), encoding="utf-8")
    (outside / "secret_tests.yaml").write_text(yaml.safe_dump([{"id": "s1"}]), encoding="utf-8")
    (outside / "secret_policy.json").write_text(json.dumps({"allow": ["lookup"]}), encoding="utf-8")
    (outside / "secret_cal.csv").write_text("task,answer,rule,human_verdict\nt,a,r,PASS\n", encoding="utf-8")
    (outside / "secret_pf.yaml").write_text("providers: [echo]\n", encoding="utf-8")

    # Sibling project inside workspace (still outside project_root!)
    sib = ws / "sibling"
    sib.mkdir()
    (sib / "sib_needs.yaml").write_text(yaml.safe_dump({"requests_per_month": 100}), encoding="utf-8")

    def base_doc() -> dict:
        d = _toy_doc()
        d["tests"] = [{"id": "s1"}]
        return d

    # Absolute path rejected even without workspace_root
    abs_doc = base_doc()
    abs_doc["needs"] = str(outside / "secret_needs.yaml")
    p_abs = _write_yaml(proj / "abs.yaml", abs_doc)
    with pytest.raises(InputError):
        load_config(p_abs)

    # Parent escape in section file, tests, policy_source, judge.calibration, promptfoo config.
    # Project containment does not depend on workspace_root being passed.
    for kwargs in ({}, {"workspace_root": ws}):
        for key, val in (
            ("needs", "../../outside/secret_needs.yaml"),
            ("needs", "../sibling/sib_needs.yaml"),
            ("tests", "../../outside/secret_tests.yaml"),
            ("tests", "../../outside/*.yaml"),
            ("never", "../../outside/secret_policy.json"),
        ):
            d = base_doc()
            d[key] = val
            cfg = _write_yaml(proj / "escape.yaml", d)
            with pytest.raises(InputError):
                load_config(cfg, **kwargs)

    d_cal = base_doc()
    d_cal["judge"] = {
        "base_url": "https://api.example.invalid/v1",
        "api_key_env": "",
        "model": "j1",
        "calibration": "../../outside/secret_cal.csv",
    }
    d_pf = base_doc()
    d_pf["agent"] = {
        "executor": "promptfoo",
        "config": "../../outside/secret_pf.yaml",
        "map": {"model": "{provider}"},
    }
    for kwargs in ({}, {"workspace_root": ws}):
        with pytest.raises(InputError):
            load_config(_write_yaml(proj / "cal.yaml", d_cal), **kwargs)
        with pytest.raises(InputError):
            load_config(_write_yaml(proj / "pf.yaml", d_pf), **kwargs)

    # Symlink or Windows junction inside project pointing outside
    link_dir = proj / "link_out"
    created = False
    if os.name == "nt":
        res = subprocess.run(["cmd", "/c", "mklink", "/J", str(link_dir), str(outside)], capture_output=True)
        created = res.returncode == 0
    else:
        try:
            link_dir.symlink_to(outside, target_is_directory=True)
            created = True
        except OSError:
            created = False
    if created:
        try:
            d_link = base_doc()
            d_link["tests"] = "link_out/*.yaml"
            with pytest.raises(InputError):
                load_config(_write_yaml(proj / "link.yaml", d_link), workspace_root=ws)
        finally:
            link_dir.rmdir()
