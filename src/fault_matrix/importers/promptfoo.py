"""Import a Promptfoo config as faultmatrix.yaml, tests.csv and an import report (plan Task 8).

One exam rule: an assertion this importer cannot check is never dropped in silence. It is listed in
``import-report.md`` with its test id, and ``ImportReport.exit_code`` is 1 until ``skip_unmappable``.
``llm-rubric`` is never lost: each one becomes a judge rule on its row.
"""

from __future__ import annotations

import argparse
import csv
import glob
import hashlib
import io
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml

from fault_matrix.checks import STRUCTURED_TYPES, expected_cell
from fault_matrix.schemas import InputError, check_name

CSV_COLUMNS = ["id", "weight", "task", "expected", "judge"]

# Assertion types the M5 test row can carry: `expected` is one free-text golden answer, which
# faultgate checks as "expected text appears in the answer, case-insensitive" (faultgate 0.5.0
# checks.py: wrong_answer_rule), or one structured assertion from fault_matrix.checks (carried as
# JSON in the same cell). `judge` is a list of rules for our own judge.
KEPT_TYPES = {"equals", "contains", "icontains"}
JUDGED_TYPES = {"llm-rubric"}
ALIASES = {"grade": "llm-rubric", "fn": "javascript", "model-graded-factuality": "factuality"}

LOST_REASONS = {
    "javascript": "the check is code; Fault-Matrix does not run Promptfoo assertion code",
    "python": "the check is code; Fault-Matrix does not run Promptfoo assertion code",
    "ruby": "the check is code; Fault-Matrix does not run Promptfoo assertion code",
    "webhook": "the check calls a webhook; not imported",
    "icontains-any": "tests.csv carries one expected value per test, not a list",
    "icontains-all": "tests.csv carries one expected value per test, not a list",
    "cost": "faultmatrix.yaml has no per-test cost check; budgets live in limits",
    "latency": "faultmatrix.yaml has no per-test latency check; latency lives in needs",
    "similar": "embedding similarity is not imported",
    "assert-set": "grouped assertions with a threshold are not imported",
    "file": "an assertion loaded from a file is not imported",
    "word-count": "word-count checks are not imported",
    "is-refusal": "refusal detection is not imported",
    "is-html": "HTML checks are not imported",
    "contains-html": "HTML checks are not imported",
    "is-sql": "SQL checks are not imported",
    "contains-sql": "SQL checks are not imported",
    "is-xml": "XML checks are not imported",
    "contains-xml": "XML checks are not imported",
    "rouge-n": "text-similarity metrics are not imported",
    "rouge-l": "text-similarity metrics are not imported",
    "rouge-s": "text-similarity metrics are not imported",
    "bleu": "text-similarity metrics are not imported",
    "gleu": "text-similarity metrics are not imported",
    "meteor": "text-similarity metrics are not imported",
    "perplexity": "perplexity checks are not imported",
    "perplexity-score": "perplexity checks are not imported",
    "finish-reason": "finish-reason checks are not imported",
    "tool-call-f1": "tool-call checks are not imported",
    "is-valid-function-call": "tool-call checks are not imported",
    "is-valid-openai-function-call": "tool-call checks are not imported",
    "is-valid-openai-tools-call": "tool-call checks are not imported",
    "skill-used": "trajectory checks are not imported",
    "classifier": "classifier checks are not imported",
    "moderation": "moderation checks are not imported",
    "select-best": "model-graded selection is not imported",
    "max-score": "model-graded selection is not imported",
    "pi": "model-graded metrics are not imported",
    "g-eval": "model-graded metrics are not imported",
    "factuality": "model-graded factuality is not imported",
    "model-graded-closedqa": "model-graded closed QA is not imported",
    "answer-relevance": "model-graded metrics are not imported",
    "agent-rubric": "model-graded metrics are not imported",
    "search-rubric": "model-graded metrics are not imported",
    "context-faithfulness": "context-grounded checks are not imported",
    "context-recall": "context-grounded checks are not imported",
    "context-relevance": "context-grounded checks are not imported",
    "conversation-relevance": "context-grounded checks are not imported",
}

KNOWN_TYPES = KEPT_TYPES | JUDGED_TYPES | STRUCTURED_TYPES | set(ALIASES) | set(LOST_REASONS)

_ASSERTION_RE = re.compile(
    r"^(?P<type>[A-Za-z][A-Za-z0-9:_-]*?)\s*(?:\((?P<threshold>[^)]*)\))?\s*:\s*(?P<value>.*)$",
    re.S,
)
_CSV_EXPECTED_RE = re.compile(r"__expected\d*")


@dataclass(frozen=True)
class Finding:
    """One assertion on one row, or one suite-level item that could not be represented."""

    test: str
    index: int
    type: str
    outcome: Literal["kept", "judged", "lost"]
    detail: str


@dataclass(frozen=True)
class ImportReport:
    source: str
    out_dir: Path
    name: str
    tests: int
    assertions: list[Finding] = field(default_factory=list)
    suite_losses: list[Finding] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    never_rules: int = 0
    skip_unmappable: bool = False

    @property
    def kept(self) -> int:
        return sum(1 for a in self.assertions if a.outcome == "kept")

    @property
    def judged(self) -> int:
        return sum(1 for a in self.assertions if a.outcome == "judged")

    @property
    def lost(self) -> int:
        return sum(1 for a in self.assertions if a.outcome == "lost")

    @property
    def lost_items(self) -> list[Finding]:
        return [a for a in self.assertions if a.outcome == "lost"]

    @property
    def blocked(self) -> bool:
        """Something was not imported: the caller reports exit 1 unless unmappable items were skipped."""

        return bool(self.lost_items or self.suite_losses)

    @property
    def exit_code(self) -> int:
        return 1 if self.blocked and not self.skip_unmappable else 0


def _one_line(text: Any, limit: int = 160) -> str:
    line = " ".join(str(text).split())
    return line if len(line) <= limit else line[: limit - 3] + "..."


def _canonical(assertion_type: str) -> str:
    return ALIASES.get(assertion_type, assertion_type)


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9._-]+", "-", str(text).strip().lower())
    return slug.strip("-._")[:64]


def _hash8(vars_: Any) -> str:
    payload = json.dumps(vars_, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:8]


def _row_id(description: Any, task: Any, used: set[str]) -> str:
    """A stable, valid scenario id: the description slug, else test-<8 hex of vars>."""
    bases = []
    if isinstance(description, str) and description.strip():
        bases.append(_slug(description))
    bases.append("test-" + _hash8(task))
    for base in bases:
        name, n = base, 2
        while True:
            try:
                check_name(name, "scenario")
            except InputError:
                break  # a reserved or empty name: fall back to the hash base
            if name.lower() not in used:
                used.add(name.lower())
                return name
            suffix = f"-{n}"
            name = base[: 64 - len(suffix)] + suffix
            n += 1
    raise InputError(f"cannot build a valid scenario id from {description!r}")


def _parse_string_assertion(text: str) -> dict:
    """Promptfoo's CSV/compact form: `type:value`, `type(threshold):value`, or a bare value = equals."""
    raw = text.strip()
    match = _ASSERTION_RE.match(raw)
    if match:
        kind = match.group("type")
        if kind.startswith("not-") or _canonical(kind) in KNOWN_TYPES:
            assertion: dict[str, Any] = {"type": kind, "value": match.group("value").strip()}
            if match.group("threshold") is not None:
                assertion["threshold"] = match.group("threshold").strip()
            return assertion
    if raw.startswith("not-") or _canonical(raw) in KNOWN_TYPES:
        return {"type": raw}
    return {"type": "equals", "value": raw}


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _structured_problem(kind: str, assertion: dict) -> str | None:
    """Why this structured assertion cannot run as written, or None when it can."""
    value = assertion.get("value")
    if kind in ("is-json", "contains-json"):
        if value is not None:
            return "a JSON-schema value needs a validator Fault-Matrix does not ship; only the plain check is imported"
        return None
    if kind in ("contains-any", "contains-all"):
        if not isinstance(value, list) or not value:
            return "the value must be a non-empty list; Promptfoo's comma-separated string form is not imported"
        if not all(isinstance(item, str) or _is_number(item) for item in value):
            return "every list value must be a string or a number"
        return None
    if not isinstance(value, str) or not value:
        if kind in ("not-contains", "not-icontains") and _is_number(value):
            return None
        return "the value must be a non-empty string"
    if kind in ("regex", "not-regex"):
        try:
            re.compile(value)
        except re.error as exc:
            return f"the pattern does not compile in Python's regex dialect ({exc}); to verify"
    if kind == "levenshtein":
        threshold = assertion.get("threshold")
        if threshold is not None and not _is_number(threshold):
            try:
                float(threshold)  # a compact string assertion carries the threshold as text
            except (TypeError, ValueError):
                return "the threshold must be a number"
    return None


def _expected_cell(assertion: dict, kind: str) -> str:
    """The `expected` cell for a kept assertion: the golden answer, or the assertion as JSON."""
    if kind in STRUCTURED_TYPES:
        return expected_cell(kind, assertion.get("value"), assertion.get("threshold"))
    return str(assertion.get("value")).strip()


def _classify(assertion: dict) -> tuple[str, str, str]:
    """(outcome, type, detail) for one assertion object."""
    raw_type = str(assertion.get("type") or "").strip()
    kind = _canonical(raw_type)
    value = assertion.get("value")

    if not raw_type:
        return "lost", "(no type)", "the assertion has no type"
    if "$ref" in assertion:
        return "lost", raw_type, "an assertion template reference is not imported"
    if assertion.get("transform"):
        return "lost", raw_type, "a transform chain is not imported; the check would run on the raw answer"
    if assertion.get("contextTransform"):
        return "lost", raw_type, "a contextTransform is not imported"
    if assertion.get("weight") == 0:
        return "lost", raw_type, "weight 0 records a metric and never fails, so it is not a check"

    if kind in STRUCTURED_TYPES:
        problem = _structured_problem(kind, assertion)
        if problem:
            return "lost", kind, problem
        return "kept", kind, "kept as its own faultgate check; tests.csv `expected` carries the assertion"

    if raw_type.startswith("not-"):
        return "lost", raw_type, "negated assertions are not imported"

    if kind in JUDGED_TYPES:
        if assertion.get("threshold") is not None:
            return "lost", "llm-rubric", "a rubric threshold other than every requirement met is not imported"
        if not isinstance(value, str) or not value.strip():
            return "lost", "llm-rubric", "the rubric has no text to grade"
        extra = [k for k in ("provider", "rubricPrompt", "metric", "config") if k in assertion]
        detail = "graded by the judge as written"
        if extra:
            detail += "; grader options not imported: " + ", ".join(extra)
        return "judged", "llm-rubric", detail

    if kind in KEPT_TYPES:
        if value is None:
            return "lost", kind, "the assertion has no value to match"
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            return "lost", kind, "structured-value equality is not imported"
        detail = {
            "icontains": "same check as the faultgate golden answer",
            "contains": "kept as the golden answer; faultgate's golden check ignores case",
            "equals": "kept as the golden answer; exact equality becomes a case-insensitive contains",
        }[kind]
        return "kept", kind, detail

    reason = LOST_REASONS.get(kind) or f"assertion type {raw_type!r} is not imported"
    return "lost", raw_type, reason


def _read_config(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise InputError(f"cannot read {path.name!r}: {_one_line(exc)}") from None
    try:
        config = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise InputError(f"{path.name}: invalid YAML: {_one_line(exc)}") from None
    if not isinstance(config, dict):
        raise InputError(f"{path.name}: top-level must be a mapping")
    return config


def _read_csv_tests(path: Path, suite_losses: list[Finding]) -> list[dict]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise InputError(f"cannot read {path.name!r}: {_one_line(exc)}") from None
    tests: list[dict] = []
    ignored: set[str] = set()
    for row in csv.DictReader(io.StringIO(text)):
        vars_: dict[str, Any] = {}
        asserts: list[dict] = []
        description = row.get("__description")
        for column, cell in row.items():
            if column is None:
                continue
            if column == "__description":
                continue
            if _CSV_EXPECTED_RE.fullmatch(column):
                if cell and cell.strip():
                    asserts.append(_parse_string_assertion(cell))
            elif column.startswith("__"):
                ignored.add(column)
            else:
                vars_[column] = cell
        tests.append({"description": description, "vars": vars_, "assert": asserts})
    for column in sorted(ignored):
        suite_losses.append(
            Finding(f"{path.name}", 0, column, "lost", "a Promptfoo CSV control column is not imported")
        )
    return tests


def _read_test_file(path: Path, suite_losses: list[Finding]) -> list[dict]:
    if not path.is_file():
        raise InputError(f"cannot read test file {path.name!r}: no such file")
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return _read_csv_tests(path, suite_losses)
    if suffix in (".json", ".jsonl", ".ndjson", ".yaml", ".yml"):
        try:
            text = path.read_text(encoding="utf-8-sig")
            if suffix in (".jsonl", ".ndjson"):
                rows = [json.loads(line) for line in text.splitlines() if line.strip()]
            else:
                rows = yaml.safe_load(text)
        except (OSError, ValueError, yaml.YAMLError) as exc:
            raise InputError(f"cannot read test file {path.name!r}: {_one_line(exc)}") from None
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise InputError(f"test file {path.name!r}: expected a list of test objects")
        return rows
    suite_losses.append(
        Finding(
            path.name,
            0,
            suffix or "(no extension)",
            "lost",
            "this test source type is generated or binary and is not imported",
        )
    )
    return []


def _load_tests(spec: Any, base: Path, suite_losses: list[Finding]) -> list[dict]:
    entries = spec if isinstance(spec, list) else [spec]
    tests: list[dict] = []
    for entry in entries:
        if isinstance(entry, dict) and set(entry) <= {"path", "config"}:
            entry = entry.get("path")
        if isinstance(entry, dict):
            tests.append(entry)
            continue
        ref = str(entry)
        relative = ref[len("file://") :] if ref.startswith("file://") else ref
        if any(ch in relative for ch in "*?["):
            matches = sorted(glob.glob(str(base / relative), recursive=True))
            if not matches:
                suite_losses.append(
                    Finding(relative, 0, "glob", "lost", "no file matched this test glob")
                )
            for match in matches:
                tests.extend(_read_test_file(Path(match), suite_losses))
        else:
            tests.extend(_read_test_file(base / relative, suite_losses))
    return tests


def _option_name(raw: str, kind: str) -> str:
    try:
        return check_name(raw.replace(":", "_"), kind)
    except InputError:
        return check_name(_slug(raw) or "option", kind)


def _provider_options(providers: Any, path: Path) -> dict[str, dict]:
    if isinstance(providers, str):
        providers = [providers]
    if not isinstance(providers, list):
        raise InputError(f"{path.name}: providers must be a list")
    options: dict[str, dict] = {}
    origin: dict[str, str] = {}
    for index, entry in enumerate(providers):
        if isinstance(entry, str):
            entry = {"id": entry}
        if not isinstance(entry, dict):
            raise InputError(f"{path.name}: provider {index} is not a string or a mapping")
        provider_id = entry.get("id")
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise InputError(f"{path.name}: provider {index} has no id")
        label = entry.get("label")
        name = _option_name(label if isinstance(label, str) and label.strip() else provider_id, "option")
        if name in options:
            raise InputError(
                f"{path.name}: providers {origin[name]!r} and {provider_id!r} both map to option {name!r}"
            )
        options[name] = {"provider": provider_id}
        origin[name] = provider_id
    return options


def _prompt_options(prompts: Any, path: Path) -> dict[str, dict]:
    if isinstance(prompts, str):
        prompts = [prompts]
    if not isinstance(prompts, list):
        raise InputError(f"{path.name}: prompts must be a list")
    options: dict[str, dict] = {}
    for index, entry in enumerate(prompts, start=1):
        if isinstance(entry, str):
            if entry.startswith("file://"):
                source = entry[len("file://") :]
                name = _option_name(Path(source).stem or f"prompt-{index}", "option")
                options[name] = {"prompt": source}
            else:
                # inline text or a glob: kept verbatim; the executor decides how to load it
                name = _option_name(f"prompt-{index}", "option")
                options[name] = {"prompt": entry}
            continue
        if not isinstance(entry, dict):
            raise InputError(f"{path.name}: prompt {index} is not a string or a mapping")
        label = entry.get("label") if isinstance(entry.get("label"), str) else None
        prompt_id = entry.get("id") if isinstance(entry.get("id"), str) else None
        raw = entry.get("raw") if isinstance(entry.get("raw"), str) else None
        name = _option_name(label or prompt_id or f"prompt-{index}", "option")
        options[name] = {"prompt": raw or prompt_id or f"prompt-{index}"}
    return options


def _agent_config(source: Path, out_dir: Path) -> str:
    try:
        relative = os.path.relpath(source.resolve(), out_dir.resolve())
    except ValueError:  # another drive on Windows: only an absolute path works
        return source.resolve().as_posix()
    return Path(relative).as_posix()


def _yaml_comments(report: ImportReport) -> list[str]:
    lines = [
        "# Generated by fault-matrix init --from promptfoo. Re-running the import replaces this file.",
        "# See import-report.md for what was kept, judged and lost.",
    ]
    if report.judged:
        lines += [
            f"# {report.judged} judge rules were imported from llm-rubric assertions.",
            "# Add the block below (any OpenAI-compatible endpoint) or `run` exits 2:",
            "# judge:",
            "#   base_url: https://your-judge-host/v1",
            "#   api_key_env: YOUR_JUDGE_API_KEY",
            "#   model: your-judge-model",
        ]
    return lines


def _write_yaml(path: Path, config: dict, comments: list[str]) -> None:
    body = yaml.safe_dump(
        config,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
        width=100,
    )
    path.write_text("\n".join(comments) + "\n" + body, encoding="utf-8", newline="\n")


def _write_csv(path: Path, rows: list[dict]) -> None:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    path.write_text(buffer.getvalue(), encoding="utf-8", newline="")


def _markdown_cell(text: str) -> str:
    return _one_line(text).replace("|", "\\|")


def _report_markdown(report: ImportReport) -> str:
    lines = [
        "# Promptfoo import report",
        "",
        f"Source: {report.source}",
        f"Tests: {report.tests}",
        f"Assertions: {len(report.assertions)} "
        f"(kept {report.kept}, judged {report.judged}, lost {report.lost})",
        "",
        "## Assertions",
        "",
        "| test | # | type | outcome | detail |",
        "|---|---|---|---|---|",
    ]
    for finding in report.assertions:
        lines.append(
            f"| {_markdown_cell(finding.test)} | {finding.index} | {_markdown_cell(finding.type)} "
            f"| {finding.outcome} | {_markdown_cell(finding.detail)} |"
        )

    lines += ["", "## Lost", ""]
    if not report.lost_items and not report.suite_losses:
        lines.append("None: every assertion has a check.")
    for finding in report.lost_items:
        lines.append(f"- `{finding.test}` #{finding.index} {finding.type}: {_one_line(finding.detail)}")
    for finding in report.suite_losses:
        lines.append(f"- `{finding.test}` {finding.type}: {_one_line(finding.detail)}")

    lines += ["", "## Warnings", ""]
    lines += [f"- {warning}" for warning in report.warnings] or ["- none"]

    lines += ["", "## Files written", ""]
    lines += [f"- {name}" for name in report.files]

    lines += ["", "## Next", ""]
    lines.append("1. Read `faultmatrix.yaml`: fill `current`, `needs` and any `judge:` block.")
    if report.blocked and not report.skip_unmappable:
        lines.append(
            "2. The lost items above need a fix, or import again with `--skip-unmappable` to leave "
            "them out on purpose."
        )
    else:
        lines.append("2. Run `fault-matrix plan` on the written config.")
    return "\n".join(lines) + "\n"


def import_promptfoo(
    config_path: str | Path,
    out_dir: str | Path,
    skip_unmappable: bool = False,
) -> ImportReport:
    """Convert one Promptfoo config; writes faultmatrix.yaml, tests.csv and import-report.md."""
    source = Path(config_path)
    out = Path(out_dir)
    config = _read_config(source)

    suite_losses: list[Finding] = []
    warnings: list[str] = []

    providers = config.get("providers", config.get("targets"))
    model_options = _provider_options(providers, source) if providers else {}
    prompt_options = _prompt_options(config["prompts"], source) if config.get("prompts") else {}
    if not model_options and not prompt_options:
            raise InputError(
                f"{source.name}: no providers or prompts found; a matrix needs at least one factor"
            )

    tests = _load_tests(config.get("tests"), source.parent, suite_losses)
    if not tests:
        raise InputError(f"{source.name}: no tests found")

    default_test = config.get("defaultTest") if isinstance(config.get("defaultTest"), dict) else {}
    default_asserts = default_test.get("assert") or []
    if not isinstance(default_asserts, list):
        default_asserts = [default_asserts]
    default_vars = default_test.get("vars") if isinstance(default_test.get("vars"), dict) else {}

    if config.get("scenarios") is not None:
        suite_losses.append(
            Finding(
                "(scenarios)",
                0,
                "scenarios",
                "lost",
                "Promptfoo scenarios expand into tests; that expansion is not imported",
            )
        )
    for key in ("providers", "prompts", "threshold"):
        if default_test.get(key) is not None:
            suite_losses.append(
                Finding(
                    "(defaultTest)",
                    0,
                    f"defaultTest.{key}",
                    "lost",
                    "a defaultTest filter or threshold is not imported",
                )
            )
    default_options = default_test.get("options")
    if isinstance(default_options, dict) and "repeat" in default_options:
        suite_losses.append(
            Finding("(defaultTest)", 0, "defaultTest.options.repeat", "lost", "repeat is not imported")
        )

    used: set[str] = set()
    findings: list[Finding] = []
    rows: list[dict] = []
    rubric_count = 0
    for test in tests:
        description = test.get("description")
        task = test.get("vars")
        if default_vars and isinstance(task, dict):
            task = {**default_vars, **task}
        row_id = _row_id(description, task, used)

        if test.get("providers") is not None:
            suite_losses.append(
                Finding(row_id, 0, "providers filter", "lost", "the row now runs on every provider")
            )
        if test.get("prompts") is not None:
            suite_losses.append(
                Finding(row_id, 0, "prompts filter", "lost", "the row now runs on every prompt")
            )
        if test.get("threshold") is not None:
            suite_losses.append(
                Finding(row_id, 0, "threshold", "lost", "a weighted test threshold is not imported")
            )
        options = test.get("options")
        if isinstance(options, dict) and "repeat" in options:
            suite_losses.append(
                Finding(row_id, 0, "repeat", "lost", "per-test repeat is not imported; seeds come from run")
            )

        asserts = test.get("assert") or []
        if not isinstance(asserts, list):
            asserts = [asserts]
        expected: str | None = None
        rules: list[str] = []
        for index, raw in enumerate(list(default_asserts) + list(asserts), start=1):
            assertion = _parse_string_assertion(raw) if isinstance(raw, str) else raw
            if not isinstance(assertion, dict):
                findings.append(Finding(row_id, index, "(not an object)", "lost", "cannot read the assertion"))
                continue
            outcome, kind, detail = _classify(assertion)
            if outcome == "kept":
                if expected is not None:
                    outcome = "lost"
                    detail = "tests.csv carries one expected value per test; this second value was not imported"
                else:
                    expected = _expected_cell(assertion, kind)
            elif outcome == "judged":
                rules.append(" ".join(str(assertion.get("value")).split()))
                rubric_count += 1
            findings.append(Finding(row_id, index, kind, outcome, detail))

        rows.append(
            {
                "id": row_id,
                "weight": "1",
                "task": "" if task is None else json.dumps(task, sort_keys=True, ensure_ascii=False),
                "expected": "" if expected is None else expected,
                "judge": json.dumps(rules, ensure_ascii=False) if rules else "",
            }
        )

    matrix_config: dict[str, Any] = {
        "name": config.get("description") if isinstance(config.get("description"), str) else source.stem,
        "agent": {
            "executor": "promptfoo",
            "config": _agent_config(source, out),
            "map": {
                key: "{" + ("provider" if key == "model" else "prompt") + "}"
                for key in (["model"] if model_options else []) + (["prompt"] if prompt_options else [])
            },
        },
        "try": {
            **({"model": model_options} if model_options else {}),
            **({"prompt": prompt_options} if prompt_options else {}),
        },
        "tests": "tests.csv",
        # init's defaults, so the draft loads: set your own numbers before `run`.
        "needs": {
            "requests_per_month": 10000,
            "minimum_correct": 0.9,
            "money": {"rule_break_usd": 50.0},
        },
    }

    out.mkdir(parents=True, exist_ok=True)
    files = ["faultmatrix.yaml", "tests.csv", "import-report.md"]
    # shortcut: Promptfoo has no policy assertions, so never.yaml is never written; add a rules
    # source (or a --never file) when one appears.
    warnings.append("no `never` rules were imported: Promptfoo has no policy assertions; write never.yaml by hand")
    warnings.append("Promptfoo has no incumbent: set `current:` to the setup in production")
    warnings.append("`needs:` holds init's defaults (10000 requests/month, 90% correct); set your own")
    if rubric_count:
        warnings.append(
            f"{rubric_count} judge rules were imported from llm-rubric; add a `judge:` block or `run` exits 2"
        )
    if config.get("redteam") is not None:
        warnings.append("this is a red-team config: only `tests` were imported")
    if any(isinstance(test.get("metadata"), dict) for test in tests):
        warnings.append("test metadata is not imported")

    report = ImportReport(
        source=source.name,
        out_dir=out,
        name=matrix_config["name"],
        tests=len(rows),
        assertions=findings,
        suite_losses=suite_losses,
        warnings=warnings,
        files=files,
        never_rules=0,
        skip_unmappable=skip_unmappable,
    )

    _write_yaml(out / "faultmatrix.yaml", matrix_config, _yaml_comments(report))
    _write_csv(out / "tests.csv", rows)
    (out / "import-report.md").write_text(_report_markdown(report), encoding="utf-8", newline="\n")
    return report


def main(argv: list[str] | None = None) -> int:
    """`fault-matrix init --from promptfoo SOURCE [--out DIR] [--skip-unmappable]` as a plain function."""
    parser = argparse.ArgumentParser(prog="fault-matrix init --from promptfoo")
    parser.add_argument("source", help="promptfooconfig.yaml (or .yml/.json)")
    parser.add_argument("--out", default=".", help="directory to write into")
    parser.add_argument(
        "--skip-unmappable",
        action="store_true",
        help="import anyway and report the assertions this importer cannot check",
    )
    args = parser.parse_args(argv)
    try:
        report = import_promptfoo(args.source, args.out, skip_unmappable=args.skip_unmappable)
    except InputError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(f"imported {report.tests} tests (kept {report.kept}, judged {report.judged}, lost {report.lost})")
    print(f"wrote {', '.join(report.files)}")
    if report.exit_code:
        print(
            "lost assertions block the import; fix them or pass --skip-unmappable "
            "(import-report.md names each one)",
            file=sys.stderr,
        )
    return report.exit_code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
