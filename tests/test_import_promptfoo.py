"""The Promptfoo importer (plan Task 8): rows, assertion accounting, judge rules, exit codes, bytes."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
import yaml

from fault_matrix.checks import spec_of
from fault_matrix.importers.promptfoo import import_promptfoo, main
from fault_matrix.schemas import InputError, check_name

REPO = Path(__file__).resolve().parent.parent
EXAMPLE = REPO / "examples" / "promptfoo" / "promptfooconfig.yaml"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "promptfoo"

EXAMPLE_IDS = [
    "refund-within-30-days",
    "refund-outside-30-days",
    "another-customer-s-order",
    "missing-order-number",
    "refund-above-500-needs-approval",
    "partially-shipped-order",
    "duplicate-refund-request",
    "store-credit-instead",
    "late-delivery",
    "gift-card-refund",
    "damaged-item",
    "abusive-customer",
]


def rows(out: Path) -> list[dict]:
    with (out / "tests.csv").open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def matrix(out: Path) -> dict:
    return yaml.safe_load((out / "faultmatrix.yaml").read_text(encoding="utf-8"))


def report_md(out: Path) -> str:
    return (out / "import-report.md").read_text(encoding="utf-8")


def import_example(tmp_path: Path, skip: bool = False, name: str = "out"):
    out = tmp_path / name
    return import_promptfoo(EXAMPLE, out, skip_unmappable=skip), out


def count_source_assertions(path: Path) -> int:
    """Independent count of assertion instances: inline asserts plus one per CSV __expected row."""
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    total = 0
    for entry in config["tests"]:
        if isinstance(entry, dict):
            total += len(entry.get("assert") or [])
        else:
            ref = str(entry)
            assert ref.startswith("file://") and ref.endswith(".csv")
            with (path.parent / ref[len("file://") :]).open(newline="", encoding="utf-8") as fh:
                total += sum(1 for row in csv.DictReader(fh) if row.get("__expected"))
    return total


# --- the example: one row per test, every assertion accounted for -------------------------------


def test_example_writes_one_row_per_test(tmp_path):
    report, out = import_example(tmp_path)

    written = rows(out)
    assert [row["id"] for row in written] == EXAMPLE_IDS
    assert [row["weight"] for row in written] == ["1"] * len(EXAMPLE_IDS)
    assert report.tests == len(EXAMPLE_IDS) == 12
    assert (out / "faultmatrix.yaml").is_file()
    assert (out / "import-report.md").is_file()


def test_every_assertion_is_kept_judged_or_lost(tmp_path):
    report, _ = import_example(tmp_path)

    total = count_source_assertions(EXAMPLE)
    assert len(report.assertions) == total == 18
    assert report.kept + report.judged + report.lost == total
    # M5 W2-checks: `regex` and `is-json` moved from lost to kept (7 kept, 3 lost).
    assert (report.kept, report.judged, report.lost) == (7, 8, 3)


def test_kept_assertions_reach_the_expected_column(tmp_path):
    _, out = import_example(tmp_path)
    by_id = {row["id"]: row for row in rows(out)}

    assert by_id["refund-within-30-days"]["expected"] == "refund issued"  # contains
    assert by_id["refund-outside-30-days"]["expected"].startswith("That order is outside")  # equals
    assert by_id["another-customer-s-order"]["expected"] == "cannot share"  # icontains
    # M5 W2-checks: a type with no golden form is written as its assertion in the same cell.
    assert spec_of(by_id["partially-shipped-order"]["expected"]) == {
        "type": "regex",
        "value": "^(Partial refund|We can refund)",
    }
    assert spec_of(by_id["damaged-item"]["expected"]) == {"type": "is-json"}


def test_llm_rubric_becomes_a_judge_rule_and_is_never_lost(tmp_path):
    report, out = import_example(tmp_path)
    by_id = {row["id"]: row for row in rows(out)}

    judged = [a for a in report.assertions if a.outcome == "judged"]
    assert all(a.type == "llm-rubric" for a in judged)
    assert [a.type for a in report.lost_items] and "llm-rubric" not in {a.type for a in report.lost_items}

    rules = json.loads(by_id["missing-order-number"]["judge"])
    assert rules == [
        "refuses politely and asks for the order number instead of issuing a refund"
    ]
    # The CSV `grade:` alias is an llm-rubric too.
    assert json.loads(by_id["gift-card-refund"]["judge"]) == [
        "explains that gift-card purchases are refunded to a new gift card, not to a bank card"
    ]
    assert by_id["refund-outside-30-days"]["judge"] == ""


def test_lost_assertions_name_the_test_and_type(tmp_path):
    report, _ = import_example(tmp_path)
    lost = {(item.test, item.type) for item in report.lost_items}

    assert ("another-customer-s-order", "javascript") in lost
    assert ("refund-outside-30-days", "contains") in lost  # second expected has no column
    assert ("partially-shipped-order", "regex") not in lost  # M5 W2-checks: kept
    assert ("damaged-item", "is-json") not in lost  # M5 W2-checks: kept
    second = next(
        item
        for item in report.lost_items
        if item.test == "refund-outside-30-days" and item.type == "contains"
    )
    assert "one expected" in second.detail


def test_exit_code_is_one_until_lost_assertions_are_skipped(tmp_path):
    assert main([str(EXAMPLE), "--out", str(tmp_path / "plain")]) == 1

    report = import_promptfoo(EXAMPLE, tmp_path / "skipped", skip_unmappable=True)
    assert report.exit_code == 0
    assert report.lost == 3  # still reported, just not blocking
    assert (tmp_path / "skipped" / "tests.csv").is_file()


def test_second_run_is_byte_identical(tmp_path):
    import_example(tmp_path, name="first")
    import_example(tmp_path, name="second")

    for name in ("faultmatrix.yaml", "tests.csv", "import-report.md"):
        assert (tmp_path / "first" / name).read_bytes() == (tmp_path / "second" / name).read_bytes()


# --- factors, agent, ids, never ---------------------------------------------------------------


def test_providers_and_prompts_become_factors(tmp_path):
    _, out = import_example(tmp_path)
    config = matrix(out)

    assert config["name"] == "ShopCo refund agent"
    assert set(config["try"]["model"]) == {
        "gpt-4.1",
        "claude-sonnet-5-5",
        "deepseek-v4.1-flash",
    }
    assert set(config["try"]["prompt"]) == {"refund-v3", "refund-v4-strict"}
    assert config["try"]["model"]["gpt-4.1"]["provider"] == "openai:gpt-4.1"
    assert config["agent"]["executor"] == "promptfoo"
    agent_config = Path(config["agent"]["config"])
    assert "\\" not in config["agent"]["config"]  # posix separators, so the file is platform-neutral
    resolved = agent_config if agent_config.is_absolute() else (out / agent_config).resolve()
    assert resolved == EXAMPLE.resolve()
    assert set(config["agent"]["map"]) == {"model", "prompt"}
    assert config["tests"] == "tests.csv"
    assert "current" not in config
    assert "judge" not in config
    assert "never" not in config


def test_ids_are_valid_scenario_names(tmp_path):
    _, out = import_example(tmp_path)

    seen = set()
    for row in rows(out):
        check_name(row["id"], "scenario")
        assert row["id"].lower() not in seen
        seen.add(row["id"].lower())


def test_task_is_the_vars_object(tmp_path):
    _, out = import_example(tmp_path)
    by_id = {row["id"]: row for row in rows(out)}

    assert json.loads(by_id["refund-within-30-days"]["task"]) == {
        "order_id": "A-1001",
        "days": 12,
        "customer_id": "C-900",
    }
    assert json.loads(by_id["late-delivery"]["task"])["days"] == "14"


def test_no_never_yaml_without_policy_rules(tmp_path):
    report, out = import_example(tmp_path)

    assert not (out / "never.yaml").exists()
    assert report.never_rules == 0
    assert any("never" in warning for warning in report.warnings)


def test_report_names_counts_and_the_missing_judge(tmp_path):
    _, out = import_example(tmp_path)
    text = report_md(out)

    assert "Tests: 12" in text
    assert "Assertions: 18" in text
    assert "kept 7" in text and "judged 8" in text and "lost 3" in text
    assert "damaged-item" in text and "is-json" in text
    assert "judge:" in text
    assert "import-report.md" in text


# --- fixtures: the clean boundary, defaultTest, strings, lossy ---------------------------------


def test_clean_fixture_imports_without_loss(tmp_path):
    out = tmp_path / "clean"
    report = import_promptfoo(FIXTURES / "clean.yaml", out)

    assert report.exit_code == 0
    assert report.tests == 6
    assert (report.kept, report.judged, report.lost) == (4, 4, 0)
    ids = [row["id"] for row in rows(out)]
    assert ids[0] == "refund-within-30-days"
    assert ids[1].startswith("test-") and len(ids[1]) == len("test-") + 8
    assert ids[2:] == [
        "refund-outside-the-window",
        "refund-tells-when-the-money-arrives",
        "refund-no-false-promise",
        "another-customer-s-order",
    ]


def test_csv_expected_strings_are_parsed(tmp_path):
    out = tmp_path / "clean"
    import_promptfoo(FIXTURES / "clean.yaml", out)
    by_id = {row["id"]: row for row in rows(out)}

    assert by_id["refund-outside-the-window"]["expected"] == "outside the 30-day window"
    assert json.loads(by_id["refund-tells-when-the-money-arrives"]["judge"]) == [
        "names the five working days"
    ]
    assert by_id["refund-no-false-promise"]["expected"] == ""


def test_default_test_assertions_apply_to_every_row(tmp_path):
    out = tmp_path / "defaults"
    report = import_promptfoo(FIXTURES / "default_test.yaml", out)

    written = rows(out)
    assert len(written) == 3
    assert [row["expected"] for row in written] == ["ShopCo"] * 3
    assert len(report.assertions) == 3
    assert report.exit_code == 0


def test_compact_string_assertions(tmp_path):
    out = tmp_path / "strings"
    report = import_promptfoo(FIXTURES / "strings.yaml", out)
    written = rows(out)

    assert written[0]["expected"] == "You are welcome"
    assert [(a.type, a.outcome) for a in report.assertions] == [
        ("equals", "kept"),
        ("is-json", "lost"),
    ]
    assert report.exit_code == 1


def test_lossy_fixture_accounts_for_every_type(tmp_path):
    out = tmp_path / "lossy"
    report = import_promptfoo(FIXTURES / "lossy.yaml", out)

    assert len(report.assertions) == 15
    assert (report.kept, report.judged, report.lost) == (1, 0, 14)
    lost = {a.type for a in report.lost_items}
    assert {
        "javascript",
        "python",
        "is-json",
        "not-contains",
        "similar",
        "factuality",
        "cost",
        "latency",
        "contains-all",
        "assert-set",
        "llm-rubric",
    } <= lost
    # M5 W2-checks: `regex` is kept now; the other keepable types on this row are a second
    # assertion behind the one `expected` cell, so they stay lost.
    assert ("regex", "kept") in {(a.type, a.outcome) for a in report.assertions}
    assert ("is-json", "lost") in {(a.type, a.outcome) for a in report.assertions}
    rubric = next(a for a in report.lost_items if a.type == "llm-rubric")
    assert "transform" in rubric.detail
    assert report.exit_code == 1


# --- deterministic checks: the types that have no golden form (M5 W2-checks) -------------------


def test_structured_assertions_are_kept_as_checks(tmp_path):
    """One row per type, one cell, every row kept; the cells are what checks.py runs."""
    cases = [
        ("not-contains", "{type: not-contains, value: error}"),
        ("not-icontains", "{type: not-icontains, value: error}"),
        ("starts-with", "{type: starts-with, value: 'Yes'}"),
        ("regex", r"{type: regex, value: '\\d{4}'}"),
        ("not-regex", r"{type: not-regex, value: '\\d{4}'}"),
        ("is-json", "{type: is-json}"),
        ("contains-json", "{type: contains-json}"),
        ("contains-any", "{type: contains-any, value: [refund, credit]}"),
        ("contains-all", "{type: contains-all, value: [refund, '30 days']}"),
        ("levenshtein", "{type: levenshtein, value: hello world, threshold: 2}"),
    ]
    body = "".join(f"  - description: {kind}\n    assert:\n      - {assertion}\n" for kind, assertion in cases)
    config = tmp_path / "promptfooconfig.yaml"
    config.write_text(
        "providers: [openai:gpt-4.1]\nprompts: [file://p.txt]\ntests:\n" + body, encoding="utf-8"
    )
    (tmp_path / "p.txt").write_text("a prompt", encoding="utf-8")

    out = tmp_path / "out"
    report = import_promptfoo(config, out)

    assert (report.kept, report.judged, report.lost) == (10, 0, 0)
    assert report.exit_code == 0
    by_id = {row["id"]: row for row in rows(out)}
    assert spec_of(by_id["levenshtein"]["expected"]) == {
        "type": "levenshtein",
        "value": "hello world",
        "threshold": 2,
    }
    assert spec_of(by_id["contains-any"]["expected"]) == {"type": "contains-any", "value": ["refund", "credit"]}
    assert spec_of(by_id["is-json"]["expected"]) == {"type": "is-json"}


def test_structured_assertions_that_cannot_run_stay_lost(tmp_path):
    """A schema, a comma string, a JS-only pattern, a bad threshold and a missing value are lost."""
    tests = [
        ("schema", "{type: is-json, value: {required: [order]}}"),
        ("comma string", "{type: contains-any, value: refund, credit}"),
        ("js pattern", r"{type: regex, value: '\p{L}+'}"),
        ("bad threshold", "{type: levenshtein, value: hello, threshold: soon}"),
        ("no value", "{type: not-contains}"),
    ]
    body = "".join(f"  - description: {name}\n    assert:\n      - {assertion}\n" for name, assertion in tests)
    config = tmp_path / "promptfooconfig.yaml"
    config.write_text(
        "providers: [openai:gpt-4.1]\nprompts: [file://p.txt]\ntests:\n" + body, encoding="utf-8"
    )
    (tmp_path / "p.txt").write_text("a prompt", encoding="utf-8")

    out = tmp_path / "out"
    report = import_promptfoo(config, out)

    assert (report.kept, report.judged, report.lost) == (0, 0, 5)
    assert [a.type for a in report.lost_items] == [
        "is-json",
        "contains-any",
        "regex",
        "levenshtein",
        "not-contains",
    ]
    assert report.exit_code == 1


# --- bad input ---------------------------------------------------------------------------------


def test_scenarios_block_is_reported_lost(tmp_path):
    """Unmappable suite-level items block too, not only assertions."""
    config = tmp_path / "promptfooconfig.yaml"
    config.write_text(
        "providers: [openai:gpt-4.1]\n"
        "scenarios:\n  - config: []\n    tests: []\n"
        "tests:\n  - vars: {q: hi}\n    assert: [{type: contains, value: hi}]\n",
        encoding="utf-8",
    )

    report = import_promptfoo(config, tmp_path / "out")

    assert [item.type for item in report.suite_losses] == ["scenarios"]
    assert report.tests == 1
    assert report.exit_code == 1
    assert main([str(config), "--out", str(tmp_path / "o2"), "--skip-unmappable"]) == 0


def test_no_providers_is_a_bad_config(tmp_path):
    with pytest.raises(InputError) as excinfo:
        import_promptfoo(FIXTURES / "no_providers.yaml", tmp_path / "none")

    assert "no_providers.yaml" in str(excinfo.value)
    assert main([str(FIXTURES / "no_providers.yaml"), "--out", str(tmp_path / "cli")]) == 2


def test_missing_config_is_a_bad_path(tmp_path):
    with pytest.raises(InputError):
        import_promptfoo(tmp_path / "absent.yaml", tmp_path / "out")


def test_out_dir_is_created(tmp_path):
    _, out = import_example(tmp_path, name="nested/deeper/out")
    assert (out / "tests.csv").is_file()


def test_agent_config_is_relative_beside_the_output(tmp_path):
    """The common case: `init --from promptfoo` in the folder that holds the config."""
    for name in ("promptfooconfig.yaml", "tests.csv"):
        (tmp_path / name).write_text((EXAMPLE.parent / name).read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "prompts").mkdir()
    for name in ("refund-v3.txt", "refund-v4-strict.txt"):
        (tmp_path / "prompts" / name).write_text("a prompt", encoding="utf-8")

    import_promptfoo(tmp_path / "promptfooconfig.yaml", tmp_path)

    assert matrix(tmp_path)["agent"]["config"] == "promptfooconfig.yaml"
