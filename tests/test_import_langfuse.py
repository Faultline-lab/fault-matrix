"""Langfuse import: real traces become an incumbent baseline and prompt tests (Task 12)."""

import csv
import json
import shutil
from pathlib import Path

import pytest
import yaml

from fault_matrix.importers.langfuse import import_langfuse, main

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "langfuse"
TRACES = FIXTURES / "traces.json"
OBSERVATIONS = FIXTURES / "observations.json"
PROMPT_A = "I was charged twice for order A-1001. Please refund the duplicate."
PROMPT_B = "Where is my order B-7710? It was due yesterday."


def csv_rows(out: Path) -> list[dict[str, str]]:
    with (out / "tests.csv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def report_text(out: Path) -> str:
    return (out / "import-report.md").read_text(encoding="utf-8")


def test_two_traces_give_two_rows_and_a_baseline(tmp_path):
    rep = import_langfuse(TRACES, tmp_path)

    assert len(rep.traces) == 2
    assert [r["task"] for r in csv_rows(tmp_path)] == [PROMPT_A, PROMPT_B]
    ids = [r["id"] for r in csv_rows(tmp_path)]
    assert len(set(ids)) == 2 and all(i.startswith("lf-") for i in ids)
    assert all(r["weight"] == "1" for r in csv_rows(tmp_path))

    text = report_text(tmp_path)
    assert "cost_usd=0.004200" in text
    assert "latency_s=2.500" in text
    assert "latency_s=1.750" in text
    assert "tool_calls=2" in text
    assert "tool_calls=1" in text


def test_trace_without_cost_is_reported(tmp_path):
    rep = import_langfuse(TRACES, tmp_path)

    assert rep.traces[0].cost_usd == pytest.approx(0.0042)
    assert rep.traces[1].cost_usd is None
    assert "no cost recorded by Langfuse" in report_text(tmp_path)
    assert any("no cost" in w for w in rep.warnings)


def test_no_expected_answers_are_invented(tmp_path):
    import_langfuse(TRACES, tmp_path)

    assert all(r["expected"] == "" for r in csv_rows(tmp_path))
    text = report_text(tmp_path)
    assert "no expected answers" in text.lower()
    assert "one sample of one setup" in text.lower()


def test_config_uses_the_plan_keys(tmp_path):
    import_langfuse(TRACES, tmp_path)

    cfg = yaml.safe_load((tmp_path / "faultmatrix.yaml").read_text(encoding="utf-8"))
    assert cfg["name"] == "langfuse-traces"
    assert cfg["agent"] == {"command": ["replace-with-your-agent-command"]}
    assert cfg["tests"] == "tests.csv"
    assert cfg["current"] == {"model": "gpt-4.1"}
    assert cfg["try"] == {"model": {"gpt-4.1": {}}}
    assert cfg["never"] == []
    assert cfg["needs"] == {"requests_per_month": 10000}


def test_observation_page_is_read(tmp_path):
    rep = import_langfuse(OBSERVATIONS, tmp_path)

    assert len(rep.traces) == 1 and len(rep.rows) == 1
    trace = rep.traces[0]
    assert trace.cost_usd == pytest.approx(0.0025)
    assert trace.latency_s == pytest.approx(1.7)
    assert trace.tool_calls == 1
    assert csv_rows(tmp_path)[0]["task"] == "Summarise ticket 5512 for the on-call engineer."


def test_export_directory_and_duplicate_traces(tmp_path):
    export = tmp_path / "export"
    export.mkdir()
    shutil.copy(TRACES, export / "one.json")
    shutil.copy(TRACES, export / "two.json")

    rep = import_langfuse(export, tmp_path / "out")

    assert len(rep.rows) == 2
    assert any("duplicate trace id" in w for w in rep.warnings)


def test_second_run_is_byte_identical(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    import_langfuse(TRACES, first)
    import_langfuse(TRACES, second)

    for name in ("faultmatrix.yaml", "tests.csv", "import-report.md"):
        assert (first / name).read_bytes() == (second / name).read_bytes()


def test_trace_without_a_prompt_or_model_invents_neither(tmp_path):
    export = tmp_path / "empty.json"
    export.write_text(json.dumps([{"id": "t-1", "name": "agent", "observations": []}]), encoding="utf-8")

    rep = import_langfuse(export, tmp_path / "out")

    assert len(rep.traces) == 1 and rep.rows == [] and csv_rows(tmp_path / "out") == []
    cfg = yaml.safe_load((tmp_path / "out" / "faultmatrix.yaml").read_text(encoding="utf-8"))
    assert cfg["try"] == {} and cfg["current"] == {}
    assert any("no prompt" in w for w in rep.warnings)
    assert any("no model found" in w for w in rep.warnings)


def test_main_writes_the_three_files(tmp_path):
    assert main([str(TRACES), "--out", str(tmp_path)]) == 0
    for name in ("faultmatrix.yaml", "tests.csv", "import-report.md"):
        assert (tmp_path / name).is_file()


def test_main_refuses_a_missing_export(tmp_path, capsys):
    assert main([str(tmp_path / "nope.json"), "--out", str(tmp_path / "out")]) == 2
    assert "nope.json" in capsys.readouterr().err


def test_unreadable_export_names_the_file(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"hello": "world"}), encoding="utf-8")

    with pytest.raises(ValueError, match="bad.json"):
        import_langfuse(bad, tmp_path / "out")
