"""Wave-1 commands: demo, validate, show, list, export, doctor.

Every command prints through ``cli.print_ascii`` (plain ASCII on a cp1252 console),
writes nothing when it only reports, and exits 0 (ok), 1 (negative verdict) or 2
(usage or input error). ``--json`` is offered where a machine reads the answer.
"""

from __future__ import annotations

import csv
import importlib.metadata
import importlib.util
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import shutil
import sys
import xml.etree.ElementTree as ElementTree

import typer


def _out(text: object = "", file=None) -> None:
    """``cli.print_ascii``, imported lazily so this package never imports the app early."""
    from fault_matrix.cli import print_ascii

    print_ascii(text, file=file)


def _first_line(text: object) -> str:
    return str(text or "").splitlines()[0] if str(text or "").strip() else ""


def _json_out(data: object) -> None:
    """Machine output: ASCII JSON, one document, nothing else on stdout."""
    print(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=True))


def _read(path: Path):
    from fault_matrix.results import read_results

    return read_results(path)


def _demand_volume(demand: object) -> float | None:
    if isinstance(demand, dict):
        value = demand.get("volume_per_month")
    else:
        value = getattr(demand, "volume_per_month", None)
    return float(value) if value is not None else None


def _summary_row(results):
    rec = results.recommendation.config_id
    for row in results.leaderboard:
        if rec is not None and row.config_id == rec:
            return row
    return results.leaderboard[0] if results.leaderboard else None


def _setup_text(options: object) -> str:
    """The readable setup: ``model=... prompt=... rules=...``, never the hex id."""
    if not isinstance(options, dict):
        return ""
    first = [key for key in ("model", "prompt", "rules") if key in options]
    rest = sorted(key for key in options if key not in first)
    return " ".join(f"{key}={options[key]}" for key in first + rest)


def _recommended_setup(results) -> str:
    options = results.recommendation.options
    if not options:
        row = _summary_row(results)
        options = row.options if row is not None else None
    return _setup_text(options)


def _setup_by_id(results) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for entry in getattr(results, "configurations", None) or []:
        mapping[entry.config_id] = _setup_text(entry.options)
    for row in results.leaderboard:
        mapping.setdefault(row.config_id, _setup_text(row.options))
    rec = results.recommendation
    if rec.config_id is not None and rec.options:
        mapping.setdefault(rec.config_id, _setup_text(rec.options))
    return {key: value for key, value in mapping.items() if value}


def _readable_message(text: object, results) -> str:
    """Replace hex config ids in a headline with the readable setup."""
    message = str(text or "")
    for config_id, setup in sorted(_setup_by_id(results).items(), key=lambda kv: -len(kv[0])):
        message = message.replace(config_id, setup)
    return message


def _monthly_cost(metrics: dict, volume: float | None) -> float | None:
    monthly = metrics.get("monthly_cost_usd")
    if monthly is None and metrics.get("cost_per_run_usd") is not None and volume is not None:
        monthly = metrics["cost_per_run_usd"] * volume
    return monthly


def _pref_metric(demand) -> str:
    if isinstance(demand, dict):
        prefer = demand.get("prefer") or []
        if prefer:
            return str(prefer[0].get("metric") or "correctness")
        return "net_value_per_month" if demand.get("money") else "correctness"
    from fault_matrix.metrics import first_preference

    return first_preference(demand).metric


def plain_summary(results, demand, results_path: Path | None = None) -> list[str]:
    """The plain lines a person reads first: answer, why, cost, certainty, next, labels."""
    rec = results.recommendation
    verdict = results.confirmation.verdict if results.confirmation is not None else None
    unproven = results.outcome == "UNDECIDED" or verdict in ("REVIEW", "BLOCK")
    setup = _setup_text(rec.options)

    if unproven:
        if rec.keep_incumbent:
            answer = "keep the current setup"
            if setup:
                answer += f" ({setup})"
            answer += "; no setup is proven yet"
        else:
            answer = "no setup is proven yet"
    elif rec.config_id is not None and setup:
        answer = f"use {setup}"
    elif rec.config_id is not None:
        answer = "use the recommended setup"
    else:
        answer = "no setup passed your musts"

    why = _first_line(
        _readable_message(results.confirmation.message if results.confirmation else "", results)
    )
    why = why or _first_line(_readable_message(rec.message, results)) or "the numbers below back this up"

    row = _summary_row(results)
    metrics = row.metrics if row is not None else {}
    volume = _demand_volume(demand)
    monthly = _monthly_cost(metrics, volume)
    incumbent = getattr(results, "incumbent", None)
    incumbent_monthly = (
        _monthly_cost(incumbent.metrics, volume) if incumbent is not None else None
    )
    if monthly is None:
        cost = "unknown: the runs had no cost in their traces"
    else:
        if volume is None:
            cost = f"about ${monthly:,.2f} a month"
        else:
            cost = f"about ${monthly:,.2f} for {volume:g} calls a month"
        if incumbent_monthly is not None:
            difference = incumbent_monthly - monthly
            if difference > 0.005:
                cost += f"; saves ${difference:,.2f} a month against the current setup"
            elif difference < -0.005:
                cost += f"; costs ${-difference:,.2f} a month more than the current setup"
            else:
                cost += "; costs about the same as the current setup"
        cost += " (search estimate)"

    if verdict == "SHIP":
        sure = "held-out confirmation SHIP: it held up on tests the search did not see"
    elif verdict in ("REVIEW", "BLOCK"):
        sure = f"held-out confirmation {verdict}: the unseen tests do not back the search winner"
    elif results.outcome == "UNDECIDED":
        sure = "undecided: the tests cannot tell the options apart yet"
    elif results.outcome == "PROVISIONAL":
        sure = "provisional: a limit stopped the search before it decided"
    elif results.outcome == "NONE":
        sure = "nothing met your musts"
    else:
        sure = "no held-out confirmation: the ranking is a strong hint, not proof"
    pref = _pref_metric(demand)
    value = metrics.get(pref)
    # Net value is money: the monthly difference above is the plain-English form.
    if value is not None and pref != "net_value_per_month":
        sure += f"; {pref} {value:.4f} (search estimate, optimistic)"

    if results.outcome == "RECOMMEND" and not unproven:
        serve = f'fault-matrix serve "{results_path}"' if results_path else "fault-matrix serve"
        nxt = f"ship it, or open the dashboard: {serve}"
    elif results.outcome == "PROVISIONAL":
        nxt = "raise the budget or run limit, then run again"
    elif results.outcome == "NONE":
        nxt = "fix the musts or add compatible configurations, then run again"
    else:
        nxt = "add tests or seeds, or lower the bar in needs, then run again"

    return [
        f"answer: {answer}",
        f"why: {why}",
        f"cost per month: {cost}",
        f"how sure: {sure}",
        f"next: {nxt}",
        "what the words mean: SHIP means the setup held up on tests the search never saw; "
        "HOLD means keep your current setup for now; UNDECIDED means the tests cannot "
        "tell the setups apart yet",
    ]


def _default_config() -> Path | None:
    return next(
        (Path(name) for name in ("faultmatrix.yaml", "faultmatrix.yml") if Path(name).is_file()),
        None,
    )


def demo(
    directory: Path | None = typer.Argument(
        None, help="Directory for the demo project (default: fault-matrix-demo)"
    ),
    force: bool = typer.Option(False, "--force", help="Write into a directory that already has files"),
) -> None:
    """Write a complete offline demo project, run it, then print the serve command.

    Example: fault-matrix demo my-demo
    """
    from fault_matrix.schemas import InputError

    dest = Path(directory) if directory is not None else Path("fault-matrix-demo")
    try:
        from fault_matrix.demo import write_demo

        config_path = write_demo(dest, force=force)
    except ImportError:
        _out("error: the demo project writer is not installed: reinstall fault-matrix", file=sys.stderr)
        raise typer.Exit(code=2)
    except InputError as e:
        _out(f"error: {e}", file=sys.stderr)
        raise typer.Exit(code=2)
    except OSError as e:
        _out(f"error: cannot write {dest}: {e.strerror or e}", file=sys.stderr)
        raise typer.Exit(code=2)

    _out(f"wrote demo: {Path(config_path).resolve()}")
    _out("note: the demo agent is SIMULATED; no money was spent")

    results_path = Path(config_path).parent / ".fault-matrix" / "results.json"
    log_path = results_path.parent / "run.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    _out(f"running the search; the full output goes to {log_path}")

    from fault_matrix.cli import run

    code = 0
    try:
        with (
            log_path.open("w", encoding="utf-8", errors="replace") as log,
            redirect_stdout(log),
            redirect_stderr(log),
        ):
            run(
                matrix=Path(config_path),
                demand=None,
                stage=None,
                yes=True,
                searcher=None,
                budget=None,
            )
    except typer.Exit as exc:
        code = 0 if exc.exit_code is None else int(exc.exit_code)

    try:
        parsed = _read(results_path)
    except InputError:
        parsed = None
    if parsed is not None:
        _out(f"search finished: {parsed.outcome}")
        for line in plain_summary(parsed, parsed.inputs.demand, results_path=results_path):
            _out(line)

    _out(f"full run output: {log_path}")
    _out(f'serve the dashboard: fault-matrix serve "{results_path.resolve()}"')
    raise typer.Exit(code=code)


def validate(
    config: Path | None = typer.Argument(
        None, help="Path to faultmatrix.yaml (default: the one in this directory)"
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the checks as JSON"),
) -> None:
    """Check a config, the agent command on PATH and the env vars it needs. Starts no agent.

    Example: fault-matrix validate faultmatrix.yaml
    """
    from fault_matrix.config import load_config
    from fault_matrix.schemas import InputError

    path = Path(config) if config is not None else _default_config()
    if path is None:
        message = "no faultmatrix.yaml in the current directory; pass a path"
        if as_json:
            _json_out({"config": None, "ok": False, "error": message})
        else:
            _out(f"error: {message}", file=sys.stderr)
        raise typer.Exit(code=2)
    if path.suffix.lower() not in (".yaml", ".yml"):
        _out(f"error: validate needs a faultmatrix.yaml, not {path.name!r}", file=sys.stderr)
        raise typer.Exit(code=2)

    try:
        parsed = load_config(path)
    except InputError as e:
        if as_json:
            _json_out({"config": str(path), "ok": False, "error": str(e)})
        else:
            _out(f"error: {e}", file=sys.stderr)
        raise typer.Exit(code=2)

    checks: list[dict[str, object]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})

    check("config", True, f"{path} is valid")

    if parsed.agent.get("executor") == "promptfoo":
        source = Path(parsed.agent["config"])
        found = source if source.is_file() else path.parent / source
        check(
            "executor",
            found.is_file(),
            f"promptfoo config {source} " + ("exists" if found.is_file() else "is missing"),
        )
    else:
        executable = str(parsed.agent["command"][0])
        if "{" in executable:
            check("agent command", False, f"{executable!r} is a placeholder, not a program")
        elif Path(executable).is_file() or (path.parent / executable).is_file():
            check("agent command", True, f"{executable} exists")
        elif shutil.which(executable):
            check("agent command", True, f"{executable} is on PATH")
        else:
            check("agent command", False, f"{executable!r} is not on PATH")

    provider = parsed.agent.get("provider")
    if isinstance(provider, dict) and provider.get("api_key_env"):
        name = str(provider["api_key_env"])
        is_set = bool(os.environ.get(name))
        check(f"env var {name}", is_set, f"{name} " + ("is set" if is_set else "is not set"))

    if parsed.judge is not None:
        name = parsed.judge.api_key_env
        is_set = bool(os.environ.get(name))
        check(f"env var {name}", is_set, f"{name} " + ("is set" if is_set else "is not set"))

    ok = all(bool(item["ok"]) for item in checks)
    if as_json:
        _json_out({"config": str(path), "ok": ok, "checks": checks})
    else:
        for item in checks:
            mark = "ok" if item["ok"] else "fail"
            _out(f"{mark}: {item['detail']}")
        _out("validate: ok" if ok else "validate: failed")
    raise typer.Exit(code=0 if ok else 1)


def show(
    results: Path | None = typer.Argument(
        None, help="Path to results.json (default: .fault-matrix/results.json)"
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the results document as JSON"),
) -> None:
    """Show the answer, why, cost, certainty and next step from a results file.

    Example: fault-matrix show .fault-matrix/results.json
    """
    from fault_matrix.schemas import InputError

    path = Path(results) if results is not None else Path(".fault-matrix") / "results.json"
    try:
        parsed = _read(path)
    except InputError as e:
        _out(f"error: {e}", file=sys.stderr)
        raise typer.Exit(code=2)

    if as_json:
        _json_out(parsed.model_dump(mode="json"))
        raise typer.Exit(code=0)

    for line in plain_summary(parsed, parsed.inputs.demand, results_path=path):
        _out(line)
    _out(f"results file: {path}")
    _out(f"created: {parsed.inputs.created_utc}")
    _out(f"runs recorded: {len(parsed.records)}")
    raise typer.Exit(code=0)


def list_results(
    directory: Path | None = typer.Argument(None, help="Directory to search (default: .)"),
    as_json: bool = typer.Option(False, "--json", help="Print the list as JSON"),
) -> None:
    """List the results files under a directory with their outcome and recommendation.

    Example: fault-matrix list .
    """
    from fault_matrix.schemas import InputError

    root = Path(directory) if directory is not None else Path(".")
    if not root.is_dir():
        _out(f"error: {root} is not a directory", file=sys.stderr)
        raise typer.Exit(code=2)

    entries: list[dict[str, object]] = []
    broken = False
    for path in sorted(root.rglob("results.json")):
        if not path.is_file():
            continue
        try:
            parsed = _read(path)
        except InputError as e:
            broken = True
            entries.append({"path": str(path), "error": str(e)})
            continue
        entries.append(
            {
                "path": str(path),
                "outcome": parsed.outcome,
                "config_id": parsed.recommendation.config_id,
                "setup": _recommended_setup(parsed),
                "created_utc": parsed.inputs.created_utc,
            }
        )

    if as_json:
        _json_out(entries)
    elif not entries:
        _out("no results.json files found")
    else:
        for entry in entries:
            if "error" in entry:
                _out(f"{entry['path']}  unreadable: {entry['error']}")
            else:
                _out(
                    f"{entry['path']}  {entry['outcome']}  "
                    f"{entry['setup'] or '-'}  {entry['created_utc']}"
                )
    raise typer.Exit(code=1 if broken else 0)


_CSV_COLUMNS = (
    "setup",
    "scenario",
    "seed",
    "error",
    "success",
    "violation",
    "calls",
    "cost_usd",
    "latency_s",
    "checks_fired",
)

_FORMULA_LEADS = ("=", "+", "-", "@", "\t", "\r")


def _csv_cell(value: object) -> object:
    """A spreadsheet must never run a cell: prefix the formula leads with an apostrophe."""
    if value is None or (isinstance(value, (int, float)) and not isinstance(value, bool)):
        return value
    text = str(value)
    return "'" + text if text.startswith(_FORMULA_LEADS) else text


def _csv_text(results) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(_CSV_COLUMNS)
    setups = _setup_by_id(results)
    for record in results.records:
        writer.writerow(
            [
                _csv_cell(setups.get(record.config_id, "")),
                _csv_cell(record.scenario),
                record.seed,
                _csv_cell(record.error),
                record.success,
                record.violation,
                record.calls,
                record.cost_usd if record.cost_usd is not None else "",
                record.latency_s if record.latency_s is not None else "",
                _csv_cell("; ".join(record.checks_fired)),
            ]
        )
    return buffer.getvalue()


def _markdown_text(results, demand) -> str:
    lines = [
        "# Fault-Matrix results",
        "",
        f"- outcome: {results.outcome}",
        f"- created: {results.inputs.created_utc}",
    ]
    for summary in plain_summary(results, demand):
        lines.append(f"- {summary}")
    lines += [
        "",
        "| rank | setup | correctness | violation_rate | monthly cost USD |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in results.leaderboard:
        metrics = row.metrics
        correctness = metrics.get("correctness")
        violation = metrics.get("violation_rate")
        monthly = metrics.get("monthly_cost_usd")
        lines.append(
            "| {rank} | {setup} | {correctness} | {violation} | {monthly} |".format(
                rank=row.rank,
                setup=_setup_text(row.options) or "-",
                correctness="-" if correctness is None else f"{correctness:.4f}",
                violation="-" if violation is None else f"{violation:.4f}",
                monthly="-" if monthly is None else f"{monthly:.2f}",
            )
        )
    if not results.leaderboard:
        lines.append("| - | no fully measured configuration | - | - | - |")
    lines += [
        "",
        f"runs: {len(results.records)}; race scenarios: {results.counts.race_scenarios}; "
        f"held-out scenarios: {results.counts.held_out_scenarios}",
        "",
    ]
    return "\n".join(lines)


def _junit_text(results) -> str:
    """One testcase per run; a run error is an <error>, a failed check is a <failure>."""
    def clean(text: object) -> str:
        return "".join(ch for ch in str(text) if ch in "\t\n\r" or ord(ch) >= 32)

    suite = ElementTree.Element(
        "testsuite",
        name="fault-matrix",
        tests=str(len(results.records)),
        failures=str(sum(1 for r in results.records if r.error is None and r.success == 0)),
        errors=str(sum(1 for r in results.records if r.error is not None)),
    )
    for record in results.records:
        case = ElementTree.SubElement(
            suite,
            "testcase",
            classname=clean(record.config_id),
            name=clean(f"{record.scenario} seed {record.seed}"),
        )
        if record.error is not None:
            ElementTree.SubElement(case, "error", message=clean(record.error)).text = clean(record.error)
        elif record.success == 0:
            fired = ", ".join(record.checks_fired) or "no check fired"
            ElementTree.SubElement(case, "failure", message="run failed").text = clean(fired)
    tree = ElementTree.ElementTree(suite)
    ElementTree.indent(tree)
    buffer = io.StringIO()
    tree.write(buffer, encoding="unicode", xml_declaration=True)
    return buffer.getvalue() + "\n"


def export(
    results: Path = typer.Argument(..., help="Path to results.json"),
    fmt: str = typer.Option("csv", "--format", help="Export format: csv, json, md or junit"),
    out: Path = typer.Option(..., "--out", help="Path to write the export to"),
) -> None:
    """Export a results file as csv, json, md or junit.

    Example: fault-matrix export .fault-matrix/results.json --format csv --out runs.csv
    """
    from fault_matrix.schemas import InputError

    if fmt not in ("csv", "json", "md", "junit"):
        _out(f"error: unknown format {fmt!r}: choose csv, json, md or junit", file=sys.stderr)
        raise typer.Exit(code=2)

    try:
        parsed = _read(Path(results))
    except InputError as e:
        _out(f"error: {e}", file=sys.stderr)
        raise typer.Exit(code=2)

    if fmt == "csv":
        text = _csv_text(parsed)
    elif fmt == "json":
        exported = parsed.model_dump(mode="json")
        text = json.dumps(exported, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    elif fmt == "md":
        text = _markdown_text(parsed, parsed.inputs.demand)
    else:
        text = _junit_text(parsed)

    try:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text, encoding="utf-8")
    except OSError as e:
        _out(f"error: cannot write {out}: {e.strerror or e}", file=sys.stderr)
        raise typer.Exit(code=2)

    _out(f"wrote {out} ({fmt})")
    raise typer.Exit(code=0)


def doctor(
    as_json: bool = typer.Option(False, "--json", help="Print the checks as JSON"),
) -> None:
    """Check Python, faultgate, the dashboard build and write access.

    Example: fault-matrix doctor
    """
    import fault_matrix

    checks: list[dict[str, object]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})

    version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    check("python", sys.version_info >= (3, 11), f"Python {version} (needs 3.11 or newer)")

    if importlib.util.find_spec("faultgate") is None:
        check("faultgate", False, "faultgate is not installed: pip install faultgate==0.5.0")
    else:
        try:
            gate_version = importlib.metadata.version("faultgate")
        except importlib.metadata.PackageNotFoundError:
            gate_version = "unknown"
        check("faultgate", True, f"faultgate {gate_version}")

    build = Path(fault_matrix.__file__).parent / "web" / "dist" / "index.html"
    check("dashboard build", build.is_file(), f"{build} " + ("exists" if build.is_file() else "is missing"))

    cwd = Path.cwd()
    writable = os.access(cwd, os.W_OK)
    check("write access", writable, f"{cwd} " + ("is writable" if writable else "is not writable"))

    ok = all(bool(item["ok"]) for item in checks)
    if as_json:
        _json_out({"ok": ok, "checks": checks})
    else:
        for item in checks:
            mark = "ok" if item["ok"] else "fail"
            _out(f"{mark}: {item['detail']}")
        _out("doctor: all checks passed" if ok else "doctor: some checks failed")
    raise typer.Exit(code=0 if ok else 1)
