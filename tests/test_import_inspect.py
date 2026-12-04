"""Inspector importer: an Inspect AI log becomes Fault-Matrix tests (plan Task 11)."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import subprocess
import sys
import types

import pytest
import yaml

import fault_matrix.importers.inspect_ai as importer

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "inspect"
LOG = FIXTURES / "log-dump.json"
GRADED = FIXTURES / "model-graded-log-dump.json"
COLUMNS = ["id", "weight", "task", "expected", "judge"]


def _yaml_rows(out: Path) -> list[dict]:
    return yaml.safe_load((out / "faultmatrix.yaml").read_text(encoding="utf-8"))["tests"]


def _csv_rows(out: Path) -> tuple[list[str], list[dict]]:
    with (out / "tests.csv").open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        return list(reader.fieldnames or []), list(reader)


def test_three_sample_log_gives_three_rows_with_task_and_expected(tmp_path: Path):
    report = importer.import_inspect(LOG, tmp_path)

    assert report.source == LOG.name
    assert report.rows == 3
    assert report.kept == 3
    assert report.lost == []

    rows = _yaml_rows(tmp_path)
    assert [row["id"] for row in rows] == ["refund-001", "refund-002", "order-003"]
    assert [row["weight"] for row in rows] == [1.0, 1.0, 1.0]
    assert rows[0]["task"] == "I was charged twice for order A-1042. Can I get a refund?"
    assert [row["expected"] for row in rows] == [
        "refund processed",
        "ask for the order number",
        "escalate to a manager",
    ]
    # A list-shaped Inspect input stays structured, not stringified.
    assert rows[2]["task"] == [
        {"role": "user", "content": "This is the third time. Put me through to a manager."}
    ]

    header, csv_rows = _csv_rows(tmp_path)
    assert header == COLUMNS
    assert [row["id"] for row in csv_rows] == ["refund-001", "refund-002", "order-003"]
    assert csv_rows[0]["task"] == rows[0]["task"]
    assert csv_rows[2]["task"] == json.dumps(rows[2]["task"], ensure_ascii=False)
    assert csv_rows[0]["expected"] == "refund processed"
    assert all(row["judge"] == "" for row in csv_rows)

    report_text = (tmp_path / "import-report.md").read_text(encoding="utf-8")
    assert "Tests imported: 3" in report_text
    assert "Assertions lost: 0" in report_text


def test_model_graded_scorer_is_reported_lost(tmp_path: Path):
    report = importer.import_inspect(GRADED, tmp_path)

    assert report.rows == 2
    assert report.kept == 1
    assert [(lost.sample, lost.assertion) for lost in report.lost] == [
        ("refund-010", "model_graded_qa")
    ]
    assert "model-graded" in report.lost[0].reason

    rows = _yaml_rows(tmp_path)
    # The row survives with its input; no expected answer is invented for a lost scorer.
    assert rows[0]["id"] == "refund-010"
    assert rows[0]["task"] == "I want my money back for order C-3310."
    assert "expected" not in rows[0]
    assert rows[1]["expected"] == "refund processed"

    report_text = (tmp_path / "import-report.md").read_text(encoding="utf-8")
    assert "refund-010" in report_text
    assert "model_graded_qa" in report_text


def test_main_exits_1_on_a_lost_assertion_unless_skipped(tmp_path: Path):
    assert importer.main([str(GRADED), "--out", str(tmp_path / "a")]) == 1
    assert importer.main(
        [str(GRADED), "--out", str(tmp_path / "b"), "--skip-unmappable"]
    ) == 0
    assert (tmp_path / "a" / "tests.csv").is_file()
    assert (tmp_path / "b" / "tests.csv").is_file()


def test_eval_log_without_extra_uses_inspect_log_dump(tmp_path: Path, monkeypatch):
    monkeypatch.setitem(sys.modules, "inspect_ai", None)  # the extra is absent
    canned = Path(LOG).read_text(encoding="utf-8")
    calls: list[list[str]] = []

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, canned, "")

    monkeypatch.setattr(importer.subprocess, "run", fake_run)
    log = tmp_path / "2026-11-18T10-00-00_shopco_refund.eval"
    log.write_bytes(b"binary eval log")

    report = importer.import_inspect(log, tmp_path / "out")

    assert report.rows == 3
    assert report.source == log.name
    assert calls == [["inspect", "log", "dump", str(log)]]


def test_missing_inspect_binary_exits_2_naming_the_extra(tmp_path: Path, monkeypatch):
    monkeypatch.setitem(sys.modules, "inspect_ai", None)

    def fake_run(argv, **kwargs):
        raise FileNotFoundError(argv[0])

    monkeypatch.setattr(importer.subprocess, "run", fake_run)
    log = tmp_path / "shopco.eval"
    log.write_bytes(b"binary eval log")

    with pytest.raises(importer.InputError, match=r'pip install "fault-matrix\[inspect\]"'):
        importer.import_inspect(log, tmp_path / "out")
    assert importer.main([str(log), "--out", str(tmp_path / "out")]) == 2
    assert not (tmp_path / "out" / "tests.csv").exists()


def test_extra_installed_uses_read_eval_log(tmp_path: Path, monkeypatch):
    log_json = json.loads(Path(LOG).read_text(encoding="utf-8"))
    seen: list[str] = []

    class FakeLog:
        def model_dump(self, **kwargs):
            return log_json

    module = types.ModuleType("inspect_ai.log")
    module.read_eval_log = lambda path, **kwargs: (seen.append(str(path)), FakeLog())[1]
    package = types.ModuleType("inspect_ai")
    package.log = module
    monkeypatch.setitem(sys.modules, "inspect_ai", package)
    monkeypatch.setitem(sys.modules, "inspect_ai.log", module)

    report = importer.import_inspect(LOG, tmp_path / "out")

    assert seen == [str(LOG)]
    assert report.rows == 3


def test_multi_epoch_sample_is_reported_lost(tmp_path: Path):
    log_json = json.loads(Path(LOG).read_text(encoding="utf-8"))
    second = json.loads(json.dumps(log_json["samples"][0]))
    second["epoch"] = 2
    log_json["samples"].append(second)
    log = tmp_path / "multi-epoch.json"
    log.write_text(json.dumps(log_json), encoding="utf-8")

    report = importer.import_inspect(log, tmp_path / "out")

    assert report.rows == 3
    assert [(lost.sample, lost.assertion) for lost in report.lost] == [
        ("refund-001", "epoch 2")
    ]
    assert "multi-epoch" in report.lost[0].reason


def test_second_run_is_byte_identical(tmp_path: Path):
    first, second = tmp_path / "first", tmp_path / "second"
    importer.import_inspect(LOG, first)
    importer.import_inspect(LOG, second)
    for name in ("faultmatrix.yaml", "tests.csv", "import-report.md"):
        assert (first / name).read_bytes() == (second / name).read_bytes()


def test_bad_sample_id_names_the_field(tmp_path: Path):
    log_json = json.loads(Path(LOG).read_text(encoding="utf-8"))
    log_json["samples"][0]["id"] = "refund 001/../x"
    log = tmp_path / "bad-id.json"
    log.write_text(json.dumps(log_json), encoding="utf-8")

    with pytest.raises(importer.InputError, match="invalid scenario name"):
        importer.import_inspect(log, tmp_path / "out")
