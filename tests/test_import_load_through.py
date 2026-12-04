"""Every importer's draft config loads through config.py and holds the rows it counted.

The importers were written against plan 2.2 before ``config.py`` existed; this is the join the
wave-1 packets deferred to integration: the file an importer writes is the file the loader reads.
"""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest
import yaml

from fault_matrix.config import load_config
from fault_matrix.importers.inspect_ai import import_inspect
from fault_matrix.importers.langfuse import import_langfuse
from fault_matrix.importers.promptfoo import import_promptfoo

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "tests" / "fixtures"
PF_EXAMPLE = REPO / "examples" / "promptfoo" / "promptfooconfig.yaml"


def test_promptfoo_output_loads_through_config(tmp_path: Path):
    """Acceptance 3 end to end: the importer writes what config.py reads."""
    report = import_promptfoo(PF_EXAMPLE, tmp_path, skip_unmappable=True)
    path = tmp_path / "faultmatrix.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))

    # The two blocks the import report tells the user to add: the promptfoo executor is Task
    # 10's, and a judged rule needs a judge block (plan 2.2).
    doc["agent"] = {"command": ["python", "agent.py", "--model={model}", "--prompt={prompt}", "--task={task}"]}
    doc["judge"] = {
        "base_url": "https://api.example.invalid/v1",
        "api_key_env": "EXAMPLE_API_KEY",
        "model": "judge-model",
    }
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")

    conf = load_config(path)
    assert len(conf.tests) == report.tests == 12
    assert set(conf.matrix.factors) == {"model", "prompt"}
    assert "gpt-4.1" in conf.matrix.factors["model"]  # providers became a factor
    assert conf.tests[0].expected == "refund issued"
    assert conf.tests[0].judge  # the llm-rubric reached the row's judge list
    assert conf.judge is not None


def test_inspect_output_loads_through_config(tmp_path: Path):
    report = import_inspect(FIXTURES / "inspect" / "log-dump.json", tmp_path)
    conf = load_config(tmp_path / "faultmatrix.yaml")

    assert len(conf.tests) == report.rows == 3
    assert [row.id for row in conf.tests] == ["refund-001", "refund-002", "order-003"]
    assert conf.tests[0].expected == "refund processed"
    assert conf.tests[2].task == [{"role": "user", "content": "This is the third time. Put me through to a manager."}]


def test_langfuse_output_loads_through_config(tmp_path: Path):
    report = import_langfuse(FIXTURES / "langfuse" / "traces.json", tmp_path)
    conf = load_config(tmp_path / "faultmatrix.yaml")

    assert len(conf.tests) == len(report.rows) == 2
    assert all(row.expected is None for row in conf.tests)  # a trace carries no expected answer
    assert [row.id for row in conf.tests] == [row_["id"] for row_ in report.rows]


@pytest.mark.parametrize(
    "module_name, fixture, first_expected",
    [
        ("braintrust", "braintrust/dataset.json", "Paris"),
        ("langsmith", "langsmith/dataset.json", "100 degrees Celsius"),
    ],
)
def test_closed_platform_output_loads_through_config(tmp_path: Path, module_name, fixture, first_expected):
    importer = importlib.import_module(f"fault_matrix.importers.{module_name}")
    report = getattr(importer, f"import_{module_name}")(FIXTURES / fixture, tmp_path)
    conf = load_config(tmp_path / "faultmatrix.yaml")

    assert len(conf.tests) == report.tests_count == 3
    assert conf.tests[0].expected == first_expected
    # The draft names no real model; it says so instead of inventing one.
    assert conf.matrix.factors == {"model": {"replace-with-your-model": {}}}
