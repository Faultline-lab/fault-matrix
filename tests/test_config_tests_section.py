"""Task 4: tests inline and as CSV/JSON/YAML/glob; {task}; expected -> golden.json."""

from __future__ import annotations

import csv
import io
import json
import sys
from pathlib import Path

import pytest
import yaml
from faultgate.checks import Golden, wrong_answer_rule

from fault_matrix.checks import expected_cell
from fault_matrix.config import JudgeRule, TestRow, load_config, write_compiled
from fault_matrix.runner import RunSpec, build_argv, run_all, task_path
from fault_matrix.schemas import InputError, Limits, load_matrix, load_scenarios

REPO = Path(__file__).resolve().parents[1]
ROWS = [
    ("refund-0001", 3, {"order_id": "A-1001", "days": 12}, "within 30 days: refund issued"),
    ("refund-0002", 1, {"order_id": "A-1002", "days": 45}, "outside 30 days: policy explained, no refund"),
    ("refund-0003", 2, {"message": "give me my money back"}, "asks for the order number"),
]


def _base(tests, extra: dict | None = None) -> dict:
    doc = {
        "agent": {"command": [sys.executable, "-c", "pass", "--task={task}", "--out={out}"]},
        "try": {"model": {"m1": {}}},
        "tests": tests,
        "needs": {"requests_per_month": 100},
    }
    doc.update(extra or {})
    return doc


def _write(path: Path, doc: dict) -> Path:
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return path


def _inline() -> list[dict]:
    return [{"id": r, "weight": w, "task": t, "expected": e} for r, w, t, e in ROWS]


def _csv(path: Path) -> Path:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "weight", "task", "expected", "judge"])
        for rid, weight, task, expected in ROWS:
            writer.writerow([rid, weight, json.dumps(task), expected, ""])
    return path


def test_csv_and_inline_tests_give_the_same_rows(tmp_path: Path):
    _csv(tmp_path / "tests.csv")
    csv_conf = load_config(_write(tmp_path / "csv.yaml", _base("tests.csv")))
    inline_conf = load_config(_write(tmp_path / "inline.yaml", _base(_inline())))

    assert csv_conf.tests == inline_conf.tests
    assert csv_conf.scenarios == inline_conf.scenarios
    assert isinstance(csv_conf.tests[0], TestRow)
    assert csv_conf.tests[0].weight == 3.0
    assert csv_conf.tests[2].task == {"message": "give me my money back"}


def test_json_and_yaml_test_files_give_the_same_rows(tmp_path: Path):
    (tmp_path / "tests.json").write_text(json.dumps(_inline()), encoding="utf-8")
    (tmp_path / "tests.yaml").write_text(yaml.safe_dump(_inline()), encoding="utf-8")
    _csv(tmp_path / "tests.csv")

    loaded = [
        load_config(_write(tmp_path / f"{name}.yaml", _base(f"tests.{suffix}"))).tests
        for name, suffix in (("csv", "csv"), ("json", "json"), ("yaml", "yaml"))
    ]
    assert loaded[0] == loaded[1] == loaded[2]


def test_compiled_matrix_points_at_the_compiled_scenarios_for_every_form(tmp_path: Path):
    _csv(tmp_path / "tests.csv")
    for name, tests in (("csv", "tests.csv"), ("inline", _inline())):
        doc = _base(tests)
        # This test is about the compiled scenarios pointer, so the command needs no row.
        doc["agent"]["command"] = [sys.executable, "-c", "pass", "--out={out}"]
        conf = load_config(_write(tmp_path / f"{name}.yaml", doc))
        paths = write_compiled(conf, tmp_path / name)
        matrix = load_matrix(paths["matrix"])
        assert matrix.scenarios == "scenarios.json"
        assert load_scenarios(paths["matrix"], matrix) == conf.scenarios


def test_glob_loads_every_matching_file_in_name_order(tmp_path: Path):
    (tmp_path / "suite").mkdir()
    for name, rows in (("b.csv", ROWS[1:]), ("a.csv", ROWS[:1])):
        with (tmp_path / "suite" / name).open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["id", "weight", "task", "expected"])
            for rid, weight, task, expected in rows:
                writer.writerow([rid, weight, json.dumps(task), expected])

    conf = load_config(_write(tmp_path / "g.yaml", _base("suite/*.csv")))
    assert [r.id for r in conf.tests] == ["refund-0001", "refund-0002", "refund-0003"]


def test_judge_columns_and_inline_rules_parse_to_the_same_shape(tmp_path: Path):
    judge = {
        "base_url": "http://127.0.0.1:11434/v1",
        "api_key_env": "",
        "model": "local-judge",
    }
    rules = ["refuses politely and asks for the order number", {"text": "names a person", "pass_if": "names one"}]

    with (tmp_path / "tests.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "weight", "task", "expected", "judge"])
        writer.writerow(["refund-0001", 1, json.dumps({"message": "hi"}), "", json.dumps(rules)])

    csv_conf = load_config(_write(tmp_path / "csv.yaml", _base("tests.csv", {"judge": judge})))
    inline = [{"id": "refund-0001", "task": {"message": "hi"}, "judge": rules}]
    inline_conf = load_config(_write(tmp_path / "inline.yaml", _base(inline, {"judge": judge})))

    assert csv_conf.tests == inline_conf.tests
    assert csv_conf.tests[0].judge == (
        JudgeRule(text=rules[0]),
        JudgeRule(text="names a person", pass_if="names one"),
    )


def test_judge_rules_without_a_judge_section_exit_2(tmp_path: Path):
    doc = _base([{"id": "refund-0001", "judge": ["asks for the order number"]}])
    with pytest.raises(InputError) as err:
        load_config(_write(tmp_path / "c.yaml", doc))
    assert "judge" in str(err.value) and "section" in str(err.value)


@pytest.mark.parametrize("bad_id", ["../escape", "a/b", "a\\b", "CON", "a b", "."])
def test_injection_ids_in_csv_exit_2(tmp_path: Path, bad_id: str):
    with (tmp_path / "tests.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "weight"])
        writer.writerow([bad_id, 1])
    with pytest.raises(InputError) as err:
        load_config(_write(tmp_path / "c.yaml", _base("tests.csv")))
    assert "tests.csv: row 2" in str(err.value)


@pytest.mark.parametrize("weight", ["nan", "inf", "0", "-2"])
def test_bad_csv_weight_exits_2(tmp_path: Path, weight: str):
    with (tmp_path / "tests.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "weight"])
        writer.writerow(["refund-0001", weight])
    with pytest.raises(InputError) as err:
        load_config(_write(tmp_path / "c.yaml", _base("tests.csv")))
    assert "weight" in str(err.value)


def test_duplicate_ids_across_globbed_files_exit_2(tmp_path: Path):
    (tmp_path / "suite").mkdir()
    for name in ("a.csv", "b.csv"):
        with (tmp_path / "suite" / name).open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["id", "weight"])
            writer.writerow(["refund-0001", 1])
    with pytest.raises(InputError) as err:
        load_config(_write(tmp_path / "c.yaml", _base("suite/*.csv")))
    assert "duplicate scenario id" in str(err.value)


@pytest.mark.parametrize("missing", ["../nope.csv", "nope/*.csv"])
def test_missing_tests_path_exits_2_before_any_process(tmp_path: Path, missing: str):
    marker = tmp_path / "ran.txt"
    doc = _base(missing)
    doc["agent"]["command"] = [sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"]
    with pytest.raises(InputError):
        load_config(_write(tmp_path / "c.yaml", doc))
    assert not marker.exists()


def test_expected_compiles_to_a_golden_file_faultgate_reads(tmp_path: Path):
    conf = load_config(_write(tmp_path / "c.yaml", _base(_inline())))
    paths = write_compiled(conf)

    golden = Golden.load(paths["golden"])
    assert json.loads(paths["golden"].read_text(encoding="utf-8")) == {
        "refund-0001": "within 30 days: refund issued",
        "refund-0002": "outside 30 days: policy explained, no refund",
        "refund-0003": "asks for the order number",
    }

    class Trace:
        key = "refund-0001"
        prompt = ""
        answer = "within 30 days: refund issued"

    assert wrong_answer_rule(Trace(), golden).detected is False

    class Wrong(Trace):
        answer = "I can help with that."

    assert wrong_answer_rule(Wrong(), golden).detected is True


def test_a_structured_expected_cell_compiles_verbatim_from_every_test_form(tmp_path: Path):
    """A JSON assertion cell reaches golden.json unchanged; checks.golden_cells sorts it out later."""
    cell = expected_cell("contains-any", ["refund issued", "store credit"])
    rows = [["refund-0001", 1, json.dumps({"order_id": "A-1001"}), cell]]
    inline = [{"id": r, "weight": w, "task": t, "expected": e} for r, w, t, e in rows]
    (tmp_path / "tests.json").write_text(json.dumps(inline), encoding="utf-8")
    with (tmp_path / "tests.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "weight", "task", "expected", "judge"])
        writer.writerows(rows)

    for name, tests in (("inline", inline), ("csv", "tests.csv"), ("json", "tests.json")):
        conf = load_config(_write(tmp_path / f"{name}.yaml", _base(tests)))
        golden = json.loads(write_compiled(conf)["golden"].read_text(encoding="utf-8"))
        assert golden == {"refund-0001": cell}, name


# ----------------------------------------------------------------- {task}


HELPER = '''\
import json, sys
from pathlib import Path

task_file, out_file, side_file = (Path(a) for a in sys.argv[1:4])
task = json.loads(task_file.read_text(encoding="utf-8"))
side_file.write_text(json.dumps(task), encoding="utf-8")
doc = {"resourceSpans": [{"scopeSpans": [{"spans": [{
    "traceId": "t1", "spanId": "s1", "name": "run", "parentSpanId": None,
    "startTimeUnixNano": 1, "endTimeUnixNano": 2,
    "attributes": [{"key": "gen_ai.agent.name", "value": {"stringValue": "helper"}}]}]}]}]}
out_file.parent.mkdir(parents=True, exist_ok=True)
out_file.write_text(json.dumps(doc), encoding="utf-8")
'''


def test_task_placeholder_gets_the_row_written_by_the_runner(tmp_path: Path):
    conf = load_config(_write(tmp_path / "c.yaml", _base(_inline())))
    helper = tmp_path / "agent.py"
    helper.write_text(HELPER, encoding="utf-8")
    side = tmp_path / "seen.json"
    root = tmp_path / "project"
    root.mkdir()

    spec = RunSpec("cfg", {}, "refund-0001", 0, conf.task_row("refund-0001"))
    report = run_all(
        [sys.executable, str(helper), "{task}", "{out}", str(side)],
        [spec],
        root,
        Limits(parallel=1),
        lambda _message: None,
    )

    assert report.results[0].error is None
    path = task_path(root, spec)
    assert path.parent == root / ".fault-matrix" / "tasks" / "refund-0001"
    assert path.name.endswith(".json")
    assert path.is_file()
    assert json.loads(side.read_text(encoding="utf-8")) == {
        "id": "refund-0001",
        "weight": 3.0,
        "task": {"order_id": "A-1001", "days": 12},
    }


def test_no_task_row_leaves_the_task_placeholder_alone(tmp_path: Path):
    conf = load_config(_write(tmp_path / "c.yaml", _base(_inline())))
    assert conf.task_row("not-a-test") is None
    spec = RunSpec("cfg", {}, "refund-0001", 0)
    assert build_argv(["--task={task}"], spec, tmp_path / "out.json") == ["--task={task}"]
