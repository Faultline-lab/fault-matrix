"""Tests for Braintrust and LangSmith importers (Task 13).

Validates:
- Offline export parsing for datasets and evaluation runs
- Generation of faultmatrix.yaml, tests.csv, and import-report.md
- Platform-specific scorers reported lost
- Dataset examples with expected outputs becoming tests with expected
- Missing API key exiting 2 before any network call
- Unrecognised shape exiting 2 naming the field
- Mocked HTTP calls behind --api
- Deterministic file outputs
"""
from __future__ import annotations

import csv
import io
import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from fault_matrix.importers.braintrust import (
    ImportReport as BTImportReport,
    ShapeError as BTShapeError,
    import_braintrust,
    main as bt_main,
    sanitize_scenario_id as bt_sanitize,
)
from fault_matrix.importers.langsmith import (
    ImportReport as LSImportReport,
    ShapeError as LSShapeError,
    import_langsmith,
    main as ls_main,
    sanitize_scenario_id as ls_sanitize,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"
BT_FIXTURES = FIXTURES_DIR / "braintrust"
LS_FIXTURES = FIXTURES_DIR / "langsmith"

EXPECTED_CSV_COLUMNS = [
    "id",
    "weight",
    "task",
    "expected",
    "judge",
]


# ============================================================================
# Braintrust Tests
# ============================================================================

def test_import_braintrust_dataset(tmp_path: Path) -> None:
    export_file = BT_FIXTURES / "dataset.json"
    report = import_braintrust(export_file, tmp_path)

    assert isinstance(report, BTImportReport)
    assert report.tests_count == 3
    assert report.tests_with_expected == 2
    assert report.lost_scorers == []
    assert report.baseline_runs == 3

    # Check generated files
    yaml_path = tmp_path / "faultmatrix.yaml"
    csv_path = tmp_path / "tests.csv"
    md_path = tmp_path / "import-report.md"

    assert yaml_path.is_file()
    assert csv_path.is_file()
    assert md_path.is_file()

    # Verify faultmatrix.yaml contents
    yaml_content = yaml_path.read_text(encoding="utf-8")
    assert "name: dataset" in yaml_content
    assert "tests: tests.csv" in yaml_content
    assert "executor: command" in yaml_content
    assert "requests_per_month: 10000" in yaml_content

    # Verify tests.csv
    with open(csv_path, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == EXPECTED_CSV_COLUMNS
        rows = list(reader)

    assert len(rows) == 3
    assert rows[0]["id"] == "bt-d-001"
    assert rows[0]["task"] == "What is the capital of France?"
    assert rows[0]["expected"] == "Paris"
    assert rows[0]["weight"] == "1.0"

    assert rows[1]["id"] == "bt-d-002"
    assert "Translate hello to Spanish" in rows[1]["task"]
    assert rows[1]["expected"] == "Hola"

    assert rows[2]["id"] == "bt-d-003"
    assert rows[2]["expected"] == ""  # null expected in fixture

    # Verify import-report.md
    report_md = md_path.read_text(encoding="utf-8")
    assert "Braintrust is a closed platform" in report_md
    assert "The `--api` path" in report_md
    assert "Tests Imported:** 3" in report_md
    assert "Tests With Expected Output:** 2" in report_md
    assert "load_config" in report_md


def test_import_braintrust_experiment(tmp_path: Path) -> None:
    export_file = BT_FIXTURES / "experiment.json"
    report = import_braintrust(export_file, tmp_path)

    assert report.tests_count == 2
    assert report.tests_with_expected == 2
    assert report.lost_scorers == ["Factuality", "Levenshtein"]
    assert report.baseline_runs == 2
    assert report.baseline_cost_usd == pytest.approx(0.0033)
    assert report.baseline_latency_s == pytest.approx(2.7)

    # CLI behavior: without --skip-unmappable exits 1
    out_dir = tmp_path / "cli_run"
    stderr = io.StringIO()
    with patch("sys.stderr", stderr):
        ret = bt_main([str(export_file), "--out", str(out_dir)])
    assert ret == 1
    assert "unmappable platform-specific scorers detected: Factuality, Levenshtein" in stderr.getvalue()

    # CLI behavior: with --skip-unmappable exits 0
    stdout = io.StringIO()
    with patch("sys.stdout", stdout):
        ret_ok = bt_main([str(export_file), "--out", str(out_dir), "--skip-unmappable"])
    assert ret_ok == 0
    assert "Imported 2 tests" in stdout.getvalue()


def test_braintrust_missing_api_key_exits_2(tmp_path: Path) -> None:
    env_var_name = "NONEXISTENT_BT_KEY_TEST_VAR_123"
    if env_var_name in os.environ:
        del os.environ[env_var_name]

    stderr = io.StringIO()
    with patch("sys.stderr", stderr):
        ret = bt_main([
            "--api",
            "--api-key-env",
            env_var_name,
            "--dataset",
            "test-ds",
            "--out",
            str(tmp_path),
        ])
    assert ret == 2
    err_out = stderr.getvalue()
    assert f"missing API key: environment variable {env_var_name!r} is not set" in err_out


def test_braintrust_unrecognised_shape_exits_2(tmp_path: Path) -> None:
    export_file = BT_FIXTURES / "invalid_shape.json"
    stderr = io.StringIO()
    with patch("sys.stderr", stderr):
        ret = bt_main([str(export_file), "--out", str(tmp_path)])
    assert ret == 2
    err_out = stderr.getvalue()
    assert "unrecognised shape in field 'unrecognised_bt_field'" in err_out


def test_braintrust_mocked_api_fetch(tmp_path: Path) -> None:
    env_var_name = "TEST_BT_API_KEY_MOCK"
    secret_key = "sk-braintrust-secret-test-token"
    os.environ[env_var_name] = secret_key

    try:
        mock_payload = json.dumps([
            {
                "id": "rec-api-1",
                "input": "Calculate 15 * 3",
                "expected": "45",
            }
        ]).encode("utf-8")

        mock_resp = MagicMock()
        mock_resp.read.return_value = mock_payload
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.__exit__.return_value = None

        stdout = io.StringIO()
        stderr = io.StringIO()

        with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
            with patch("sys.stdout", stdout), patch("sys.stderr", stderr):
                ret = bt_main([
                    "--api",
                    "--api-key-env",
                    env_var_name,
                    "--dataset",
                    "math-dataset",
                    "--out",
                    str(tmp_path),
                ])

        assert ret == 0
        assert mock_urlopen.called
        req = mock_urlopen.call_args[0][0]
        auth_val = req.get_header("Authorization") or req.headers.get("Authorization")
        assert auth_val == f"Bearer {secret_key}"
        assert "/v1/dataset/math-dataset/fetch" in req.full_url

        # Check API key is never printed/logged in output
        assert secret_key not in stdout.getvalue()
        assert secret_key not in stderr.getvalue()

        # Check output files were written
        assert (tmp_path / "faultmatrix.yaml").is_file()
        assert (tmp_path / "tests.csv").is_file()
        assert (tmp_path / "import-report.md").is_file()
    finally:
        del os.environ[env_var_name]


# ============================================================================
# LangSmith Tests
# ============================================================================

def test_import_langsmith_dataset(tmp_path: Path) -> None:
    export_file = LS_FIXTURES / "dataset.json"
    report = import_langsmith(export_file, tmp_path)

    assert isinstance(report, LSImportReport)
    assert report.tests_count == 3
    assert report.tests_with_expected == 2
    assert report.lost_scorers == []
    assert report.baseline_runs == 3

    # Check generated files
    yaml_path = tmp_path / "faultmatrix.yaml"
    csv_path = tmp_path / "tests.csv"
    md_path = tmp_path / "import-report.md"

    assert yaml_path.is_file()
    assert csv_path.is_file()
    assert md_path.is_file()

    # Verify tests.csv
    with open(csv_path, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == EXPECTED_CSV_COLUMNS
        rows = list(reader)

    assert len(rows) == 3
    assert rows[0]["id"] == "ls-eg-001"
    assert "What is the boiling point of water at sea level?" in rows[0]["task"]
    assert rows[0]["expected"] == "100 degrees Celsius"

    assert rows[1]["id"] == "ls-eg-002"
    assert "Who wrote Hamlet?" in rows[1]["task"]
    assert rows[1]["expected"] == "William Shakespeare"

    assert rows[2]["id"] == "ls-eg-003"
    assert rows[2]["expected"] == ""  # null output in fixture

    # Verify import-report.md
    report_md = md_path.read_text(encoding="utf-8")
    assert "LangSmith is a closed platform" in report_md
    assert "The `--api` path" in report_md
    assert "Tests Imported:** 3" in report_md
    assert "Tests With Expected Output:** 2" in report_md


def test_import_langsmith_runs(tmp_path: Path) -> None:
    export_file = LS_FIXTURES / "runs.json"
    report = import_langsmith(export_file, tmp_path)

    assert report.tests_count == 2
    assert report.tests_with_expected == 2
    assert sorted(report.lost_scorers) == ["conciseness", "correctness", "cot_qa"]
    assert report.baseline_runs == 2
    assert report.baseline_cost_usd == pytest.approx(0.0019)
    assert report.baseline_latency_s == pytest.approx(3.3)

    # CLI behavior: without --skip-unmappable exits 1
    out_dir = tmp_path / "cli_ls_run"
    stderr = io.StringIO()
    with patch("sys.stderr", stderr):
        ret = ls_main([str(export_file), "--out", str(out_dir)])
    assert ret == 1
    assert "unmappable platform-specific scorers detected: conciseness, correctness, cot_qa" in stderr.getvalue()

    # CLI behavior: with --skip-unmappable exits 0
    stdout = io.StringIO()
    with patch("sys.stdout", stdout):
        ret_ok = ls_main([str(export_file), "--out", str(out_dir), "--skip-unmappable"])
    assert ret_ok == 0
    assert "Imported 2 tests" in stdout.getvalue()


def test_langsmith_missing_api_key_exits_2(tmp_path: Path) -> None:
    env_var_name = "NONEXISTENT_LS_KEY_TEST_VAR_456"
    if env_var_name in os.environ:
        del os.environ[env_var_name]

    stderr = io.StringIO()
    with patch("sys.stderr", stderr):
        ret = ls_main([
            "--api",
            "--api-key-env",
            env_var_name,
            "--dataset",
            "test-ds",
            "--out",
            str(tmp_path),
        ])
    assert ret == 2
    err_out = stderr.getvalue()
    assert f"missing API key: environment variable {env_var_name!r} is not set" in err_out


def test_langsmith_unrecognised_shape_exits_2(tmp_path: Path) -> None:
    export_file = LS_FIXTURES / "invalid_shape.json"
    stderr = io.StringIO()
    with patch("sys.stderr", stderr):
        ret = ls_main([str(export_file), "--out", str(tmp_path)])
    assert ret == 2
    err_out = stderr.getvalue()
    assert "unrecognised shape in field 'unrecognised_ls_field'" in err_out


def test_langsmith_mocked_api_fetch(tmp_path: Path) -> None:
    env_var_name = "TEST_LS_API_KEY_MOCK"
    secret_key = "lsv2-langsmith-secret-token-test"
    os.environ[env_var_name] = secret_key

    try:
        mock_payload = json.dumps([
            {
                "id": "rec-ls-api-1",
                "inputs": {"query": "Find cosine of 0"},
                "outputs": {"answer": "1"},
            }
        ]).encode("utf-8")

        mock_resp = MagicMock()
        mock_resp.read.return_value = mock_payload
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.__exit__.return_value = None

        stdout = io.StringIO()
        stderr = io.StringIO()

        with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
            with patch("sys.stdout", stdout), patch("sys.stderr", stderr):
                ret = ls_main([
                    "--api",
                    "--api-key-env",
                    env_var_name,
                    "--project",
                    "math-project",
                    "--out",
                    str(tmp_path),
                ])

        assert ret == 0
        assert mock_urlopen.called
        req = mock_urlopen.call_args[0][0]
        header_val = req.get_header("X-api-key") or req.get_header("x-api-key") or req.headers.get("X-api-key") or req.headers.get("x-api-key")
        assert header_val == secret_key
        assert "/api/v1/runs?project=math-project" in req.full_url

        # Check API key is never logged
        assert secret_key not in stdout.getvalue()
        assert secret_key not in stderr.getvalue()

        # Check output files were written
        assert (tmp_path / "faultmatrix.yaml").is_file()
        assert (tmp_path / "tests.csv").is_file()
        assert (tmp_path / "import-report.md").is_file()
    finally:
        del os.environ[env_var_name]


# ============================================================================
# Determinism and Scenario ID Sanitization Tests
# ============================================================================

def test_deterministic_output(tmp_path: Path) -> None:
    dir1 = tmp_path / "run1"
    dir2 = tmp_path / "run2"

    import_braintrust(BT_FIXTURES / "dataset.json", dir1)
    import_braintrust(BT_FIXTURES / "dataset.json", dir2)

    assert (dir1 / "faultmatrix.yaml").read_bytes() == (dir2 / "faultmatrix.yaml").read_bytes()
    assert (dir1 / "tests.csv").read_bytes() == (dir2 / "tests.csv").read_bytes()

    dir3 = tmp_path / "run3"
    dir4 = tmp_path / "run4"

    import_langsmith(LS_FIXTURES / "dataset.json", dir3)
    import_langsmith(LS_FIXTURES / "dataset.json", dir4)

    assert (dir3 / "faultmatrix.yaml").read_bytes() == (dir4 / "faultmatrix.yaml").read_bytes()
    assert (dir3 / "tests.csv").read_bytes() == (dir4 / "tests.csv").read_bytes()


def test_scenario_id_sanitization() -> None:
    seen: set[str] = set()

    # Reserved device name
    id1 = bt_sanitize("CON", 1, seen)
    assert id1.startswith("t_")

    # Name with colons, slashes, spaces
    id2 = ls_sanitize("eval:run/test case 1", 2, seen)
    assert ":" not in id2
    assert "/" not in id2
    assert " " not in id2

    # Duplicate names become unique
    id3 = bt_sanitize("my_test", 3, seen)
    id4 = bt_sanitize("my_test", 4, seen)
    assert id3 != id4
    assert id4.startswith("my_test-")

    # Trailing dot stripped
    id5 = bt_sanitize("test.name.", 5, seen)
    assert not id5.endswith(".")
