"""Workspace discovery, run comparison, project setup validation, and atomic config I/O."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from fault_matrix.cli_commands.commands import _setup_text
from fault_matrix.config import (
    Config,
    canonical_path,
    is_potentially_paid,
    load_config,
    load_config_text,
    validate_output_tests_path,
)
from fault_matrix.demo import TARGETS, write_demo
from fault_matrix.metrics import metric_info
from fault_matrix.results import LeaderboardRow, Record, Results, read_results
from fault_matrix.schemas import InputError, check_name
from fault_matrix.server import errors, models
from fault_matrix.space import build_space, split_scenarios

SKIP_SCAN_DIRS = frozenset({".git", ".venv", "node_modules", "__pycache__", ".fault-matrix"})
MAX_SCAN_DEPTH = 4
MAX_COMPARE_SCENARIO_CHANGES = 200
_METRIC_DIRECTION = {m["name"]: (m["direction"] == "higher") for m in metric_info()}


@dataclass(frozen=True)
class ScannedRun:
    """One active or archived results JSON discovered inside workspace_root."""

    run_id: str
    project: str
    path: Path
    fm_root: Path
    is_latest: bool
    sha256: str
    results: Results | None
    error: str | None
    name: str
    created_utc: str
    created_ts: float


def resolve_project_dir(workspace_root: Path, project: str, *, must_exist: bool = False) -> tuple[str, Path]:
    """Validate workspace-relative POSIX/segment project path strictly inside workspace_root."""
    raw = project.strip()
    if not raw or "\x00" in raw or "\\" in raw or ":" in raw or raw.startswith("/"):
        raise errors.APIError(422, "invalid_request")
    if raw == ".":
        ws_res = canonical_path(workspace_root, strict=True)
        return ".", ws_res

    parts = [p for p in raw.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        raise errors.APIError(422, "invalid_request")
    for seg in parts:
        try:
            check_name(seg, "project")
        except InputError:
            raise errors.APIError(422, "invalid_request") from None

    ws_res = canonical_path(workspace_root, strict=True)
    try:
        target = canonical_path(ws_res.joinpath(*parts), strict=must_exist)
    except OSError:
        raise errors.APIError(404, "not_found") from None
    if not target.is_relative_to(ws_res) or target == ws_res:
        raise errors.APIError(400, "bad_path")
    if must_exist and not target.is_dir():
        raise errors.APIError(404, "not_found")
    return "/".join(parts), target


def project_rel_from_results(workspace_root: Path, results_path: Path | None) -> str | None:
    """Return workspace-relative POSIX project path owning a loaded results file."""
    if results_path is None:
        return None
    ws_res = canonical_path(workspace_root, strict=False)
    p = canonical_path(results_path, strict=False)
    if p.parent.name == "history" and p.parent.parent.name == ".fault-matrix":
        proj_dir = p.parent.parent.parent
    elif p.parent.name == ".fault-matrix":
        proj_dir = p.parent.parent
    else:
        proj_dir = p.parent
    if not proj_dir.is_relative_to(ws_res):
        return None
    rel = proj_dir.relative_to(ws_res)
    return "." if not rel.parts else rel.as_posix()


def _parse_ts(created_utc: str) -> float:
    if not created_utc:
        return float("-inf")
    try:
        dt = datetime.fromisoformat(created_utc.replace("Z", "+00:00"))
    except ValueError:
        return float("-inf")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _project_display_name(project_dir: Path, project_rel: str, ws_root: Path) -> str:
    cfg = project_dir / "faultmatrix.yaml"
    cfg_res = canonical_path(cfg, strict=False)
    if cfg_res.is_relative_to(ws_root) and cfg_res.is_file():
        try:
            raw = yaml.safe_load(cfg_res.read_text(encoding="utf-8-sig"))
        except (OSError, yaml.YAMLError):
            raw = None
        if isinstance(raw, dict):
            name = raw.get("name")
            if isinstance(name, str) and name.strip():
                return name.strip()
    return ws_root.name if project_rel == "." else project_dir.name


def _is_confined_dir(path: Path, ws_res: Path) -> Path | None:
    try:
        resolved = canonical_path(path, strict=True)
    except OSError:
        return None
    if not resolved.is_relative_to(ws_res) or not resolved.is_dir():
        return None
    return resolved


def _is_confined_file(path: Path, fm_res: Path, ws_res: Path) -> Path | None:
    try:
        resolved = canonical_path(path, strict=True)
    except OSError:
        return None
    if not resolved.is_relative_to(fm_res) or not resolved.is_relative_to(ws_res) or not resolved.is_file():
        return None
    return resolved


def _outcome_verdict(res: Results) -> tuple[str | None, str | None, str | None]:
    rec = res.recommendation
    conf = res.confirmation
    verdict: str | None = None
    if conf is not None and conf.verdict is not None:
        if conf.verdict in ("SHIP", "REVIEW"):
            verdict = conf.verdict
        elif conf.verdict == "SKIPPED":
            verdict = "KEEP" if rec.keep_incumbent else None
        elif conf.verdict == "BLOCK":
            verdict = "KEEP" if rec.keep_incumbent else "STOP"
    setup = _setup_text(rec.options) if rec.config_id is not None and rec.options else ""
    return verdict, (setup or None), rec.config_id


def _run_summary_from_scan(scan: ScannedRun, active_path: Path | None) -> models.RunSummary:
    assert scan.results is not None
    res = scan.results
    verdict, setup, config_id = _outcome_verdict(res)
    is_active = active_path is not None and canonical_path(scan.path, strict=False) == active_path
    return models.RunSummary(
        run_id=scan.run_id,
        project=scan.project,
        name=scan.name,
        is_latest=scan.is_latest,
        is_active=is_active,
        created_utc=scan.created_utc,
        outcome=res.outcome,
        verdict=verdict,  # type: ignore[arg-type]
        recommended_setup=setup,
        config_id=config_id,
        configurations=res.counts.configurations if res.counts else len(res.configurations),
        runs_started=res.counts.runs_started if res.counts else len(res.records),
        provisional=res.provisional,
        sha256=scan.sha256,
    )


def scan_workspace_runs(workspace_root: Path) -> list[ScannedRun]:
    """Scan workspace_root (depth <= 4) for active and archived results files."""
    ws_res = canonical_path(workspace_root, strict=True)
    visited_dirs: set[Path] = set()
    raw_entries: list[tuple[str, Path, Path, bool, str, Results | None, str | None, str]] = []

    def inspect_project(project_dir: Path, project_rel: str) -> None:
        fm_dir = _is_confined_dir(project_dir / ".fault-matrix", ws_res)
        if fm_dir is None:
            return
        name = _project_display_name(project_dir, project_rel, ws_res)
        seen_project_hashes: set[str] = set()

        candidates: list[tuple[Path, bool]] = []
        latest_file = _is_confined_file(fm_dir / "results.json", fm_dir, ws_res)
        if latest_file is not None:
            candidates.append((latest_file, True))

        hist_dir = _is_confined_dir(fm_dir / "history", ws_res)
        if hist_dir is not None and hist_dir.is_relative_to(fm_dir):
            for child in sorted(hist_dir.iterdir()):
                if child.suffix.lower() != ".json" or child.name.endswith(".trace-index.json"):
                    continue
                hist_file = _is_confined_file(child, hist_dir, ws_res)
                if hist_file is not None:
                    candidates.append((hist_file, False))

        for path, is_latest in candidates:
            try:
                data = path.read_bytes()
            except OSError:
                continue
            sha = hashlib.sha256(data).hexdigest()
            if sha in seen_project_hashes:
                continue
            seen_project_hashes.add(sha)
            try:
                res = read_results(path)
                err = None
            except (InputError, OSError, ValueError) as exc:
                res = None
                err = str(exc)
            raw_entries.append((project_rel, path, fm_dir, is_latest, sha, res, err, name))

    def walk(directory: Path, rel: str, depth: int) -> None:
        resolved = _is_confined_dir(directory, ws_res)
        if resolved is None or resolved in visited_dirs:
            return
        visited_dirs.add(resolved)
        inspect_project(resolved, rel)
        if depth >= MAX_SCAN_DEPTH:
            return
        try:
            children = sorted(resolved.iterdir(), key=lambda p: p.name)
        except OSError:
            return
        for child in children:
            if child.name in SKIP_SCAN_DIRS or child.name.startswith("."):
                continue
            if child.is_dir():
                child_rel = child.name if rel == "." else f"{rel}/{child.name}"
                walk(child, child_rel, depth + 1)

    walk(ws_res, ".", 0)

    # Compute run_id = sha256[:16], disambiguating deterministically only when two entries collide.
    counts: dict[str, int] = {}
    for _, _, _, _, sha, _, _, _ in raw_entries:
        base = sha[:16]
        counts[base] = counts.get(base, 0) + 1

    used_ids: set[str] = set()
    scanned: list[ScannedRun] = []
    for project_rel, path, fm_dir, is_latest, sha, res, err, name in raw_entries:
        base = sha[:16]
        if counts[base] == 1:
            run_id = base
        else:
            tag = hashlib.sha256(f"{project_rel}:{path.name}".encode("utf-8")).hexdigest()[:4]
            run_id = f"{base}-{tag}"
            n = 2
            while run_id in used_ids:
                run_id = f"{base}-{tag}-{n}"
                n += 1
        used_ids.add(run_id)
        created_utc = res.inputs.created_utc if res is not None else ""
        scanned.append(
            ScannedRun(
                run_id=run_id,
                project=project_rel,
                path=path,
                fm_root=fm_dir,
                is_latest=is_latest,
                sha256=sha,
                results=res,
                error=err,
                name=name,
                created_utc=created_utc,
                created_ts=_parse_ts(created_utc),
            )
        )

    scanned.sort(key=lambda r: (-r.created_ts, 0 if r.is_latest else 1, r.run_id))
    return scanned


def active_run_id_for_path(workspace_root: Path, active_path: Path | None) -> str | None:
    if active_path is None:
        return None
    target = canonical_path(active_path, strict=False)
    for item in scan_workspace_runs(workspace_root):
        if item.results is not None and canonical_path(item.path, strict=False) == target:
            return item.run_id
    try:
        return hashlib.sha256(target.read_bytes()).hexdigest()[:16]
    except OSError:
        return None


def list_runs_page(
    workspace_root: Path, active_path: Path | None, offset: int, limit: int
) -> models.WorkspaceRunsPage:
    target = canonical_path(active_path, strict=False) if active_path is not None else None
    valid = [s for s in scan_workspace_runs(workspace_root) if s.results is not None]
    summaries = [_run_summary_from_scan(s, target) for s in valid]
    return models.WorkspaceRunsPage(
        items=summaries[offset : offset + limit],
        total=len(summaries),
        offset=offset,
        limit=limit,
    )


def find_run_by_id(workspace_root: Path, run_id: str) -> ScannedRun | None:
    for item in scan_workspace_runs(workspace_root):
        if item.run_id == run_id:
            return item
    return None


def newest_valid_run(workspace_root: Path) -> ScannedRun | None:
    for item in scan_workspace_runs(workspace_root):
        if item.results is not None:
            return item
    return None


def list_projects(workspace_root: Path) -> models.WorkspaceProjectsResponse:
    ws_res = canonical_path(workspace_root, strict=True)
    visited: set[Path] = set()
    items: list[models.WorkspaceProjectItem] = []

    def walk(directory: Path, rel: str, depth: int) -> None:
        resolved = _is_confined_dir(directory, ws_res)
        if resolved is None or resolved in visited:
            return
        visited.add(resolved)
        cfg = canonical_path(resolved / "faultmatrix.yaml", strict=False)
        has_cfg = cfg.is_relative_to(ws_res) and cfg.is_file()
        fm_dir = _is_confined_dir(resolved / ".fault-matrix", ws_res)
        res_file = _is_confined_file(fm_dir / "results.json", fm_dir, ws_res) if fm_dir else None
        has_res = res_file is not None
        if has_cfg or has_res:
            items.append(
                models.WorkspaceProjectItem(
                    project=rel,
                    name=_project_display_name(resolved, rel, ws_res),
                    has_config=has_cfg,
                    has_results=has_res,
                    config_file="faultmatrix.yaml",
                )
            )
        if depth >= MAX_SCAN_DEPTH:
            return
        try:
            children = sorted(resolved.iterdir(), key=lambda p: p.name)
        except OSError:
            return
        for child in children:
            if child.name in SKIP_SCAN_DIRS or child.name.startswith("."):
                continue
            if child.is_dir():
                child_rel = child.name if rel == "." else f"{rel}/{child.name}"
                walk(child, child_rel, depth + 1)

    walk(ws_res, ".", 0)
    items.sort(key=lambda item: (0 if item.project == "." else 1, item.project))
    return models.WorkspaceProjectsResponse(projects=items)


# ---------------------------------------------------------------------------
# I6: Run Comparison
# ---------------------------------------------------------------------------


def _focus_setup_row(res: Results) -> LeaderboardRow | None:
    by_id: dict[str, LeaderboardRow] = {row.config_id: row for row in res.leaderboard}
    if res.incumbent is not None and res.incumbent.config_id not in by_id:
        by_id[res.incumbent.config_id] = res.incumbent
    if res.recommendation.config_id is not None and res.recommendation.config_id in by_id:
        return by_id[res.recommendation.config_id]
    if res.incumbent is not None:
        return res.incumbent
    if res.leaderboard:
        return res.leaderboard[0]
    return None


def _setup_summary(row: LeaderboardRow | None) -> models.SetupSummary | None:
    if row is None:
        return None
    metrics = {k: (None if v is None else float(v)) for k, v in row.metrics.items()}
    return models.SetupSummary(config_id=row.config_id, options=dict(row.options), metrics=metrics)


def _metric_deltas(
    res_a: Results, sum_a: models.SetupSummary | None, res_b: Results, sum_b: models.SetupSummary | None
) -> list[models.MetricDelta]:
    directions: dict[str, bool] = {}
    ordered_names: list[str] = []
    for info in (*res_a.metrics, *res_b.metrics):
        if info.name not in directions:
            directions[info.name] = (info.direction == "higher")
            ordered_names.append(info.name)
    for m_map in (sum_a.metrics if sum_a else {}, sum_b.metrics if sum_b else {}):
        for name in m_map:
            if name not in directions:
                directions[name] = _METRIC_DIRECTION.get(name, True)
                ordered_names.append(name)

    deltas: list[models.MetricDelta] = []
    for name in ordered_names:
        higher = directions[name]
        direction: str = "higher" if higher else "lower"
        val_a = sum_a.metrics.get(name) if sum_a else None
        val_b = sum_b.metrics.get(name) if sum_b else None
        delta = None if (val_a is None or val_b is None) else (val_b - val_a)
        if delta is None or delta == 0.0:
            improved = None
        else:
            improved = delta > 0.0 if higher else delta < 0.0
        deltas.append(
            models.MetricDelta(
                metric=name,
                direction=direction,  # type: ignore[arg-type]
                value_a=val_a,
                value_b=val_b,
                delta=delta,
                improved=improved,
            )
        )
    return deltas


def _config_lookup(res: Results) -> tuple[dict[str, dict[str, str]], dict[str, LeaderboardRow], dict[str, LeaderboardRow]]:
    options: dict[str, dict[str, str]] = {c.config_id: dict(c.options) for c in res.configurations}
    lb: dict[str, LeaderboardRow] = {}
    for row in res.leaderboard:
        lb[row.config_id] = row
        options.setdefault(row.config_id, dict(row.options))
    all_rows = dict(lb)
    if res.incumbent is not None:
        all_rows.setdefault(res.incumbent.config_id, res.incumbent)
        options.setdefault(res.incumbent.config_id, dict(res.incumbent.options))
    return options, lb, all_rows


def _shared_configs(res_a: Results, res_b: Results) -> list[models.SharedConfigDelta]:
    opts_a, lb_a, rows_a = _config_lookup(res_a)
    opts_b, lb_b, rows_b = _config_lookup(res_b)
    shared_ids = sorted(
        set(opts_a) & set(opts_b),
        key=lambda cid: (
            lb_b[cid].rank if cid in lb_b else (lb_a[cid].rank if cid in lb_a else 10**9),
            cid,
        ),
    )
    out: list[models.SharedConfigDelta] = []
    for cid in shared_ids:
        ra = rows_a.get(cid)
        rb = rows_b.get(cid)
        lba = lb_a.get(cid)
        lbb = lb_b.get(cid)
        ma = ra.metrics if ra is not None else {}
        mb = rb.metrics if rb is not None else {}
        out.append(
            models.SharedConfigDelta(
                config_id=cid,
                options=opts_b.get(cid) or opts_a.get(cid) or {},
                rank_a=lba.rank if lba is not None else None,
                rank_b=lbb.rank if lbb is not None else None,
                all_met_a=ra.all_met if ra is not None else None,
                all_met_b=rb.all_met if rb is not None else None,
                correctness_a=ma.get("correctness"),
                correctness_b=mb.get("correctness"),
                violation_rate_a=ma.get("violation_rate"),
                violation_rate_b=mb.get("violation_rate"),
                monthly_cost_usd_a=ma.get("monthly_cost_usd"),
                monthly_cost_usd_b=mb.get("monthly_cost_usd"),
                net_value_per_month_a=ma.get("net_value_per_month"),
                net_value_per_month_b=mb.get("net_value_per_month"),
            )
        )
    return out


def _scenario_outcome(recs: list[Record]) -> tuple[models.ScenarioOutcome, list[str]]:
    if not recs:
        return "unknown", []
    checks = list(dict.fromkeys(c for r in recs for c in r.checks_fired))
    if any(r.violation == 1 for r in recs):
        return "violation", checks
    if all(r.error is not None for r in recs):
        return "error", checks
    non_error = [r for r in recs if r.error is None]
    if all(r.success == 1 for r in non_error):
        return "pass", checks
    if any(r.success == 0 for r in non_error):
        return "fail", checks
    return "unknown", checks


def _scenario_changes(
    res_a: Results, focus_a: str | None, res_b: Results, focus_b: str | None
) -> models.ScenarioChanges:
    scenarios_a = set(res_a.inputs.race) | set(res_a.inputs.held_out) | {r.scenario for r in res_a.records}
    scenarios_b = set(res_b.inputs.race) | set(res_b.inputs.held_out) | {r.scenario for r in res_b.records}
    shared = sorted(scenarios_a & scenarios_b)

    by_scen_a: dict[str, list[Record]] = {}
    if focus_a is not None:
        for r in res_a.records:
            if r.config_id == focus_a:
                by_scen_a.setdefault(r.scenario, []).append(r)
    by_scen_b: dict[str, list[Record]] = {}
    if focus_b is not None:
        for r in res_b.records:
            if r.config_id == focus_b:
                by_scen_b.setdefault(r.scenario, []).append(r)

    improved = 0
    regressed = 0
    unchanged = 0
    changed_items: list[models.ScenarioChangeItem] = []

    for scen in shared:
        status_a, checks_a = _scenario_outcome(by_scen_a.get(scen, []))
        status_b, checks_b = _scenario_outcome(by_scen_b.get(scen, []))
        if (status_a == "pass" and status_b != "pass") or (status_a != "violation" and status_b == "violation"):
            change: models.ScenarioChangeKind = "regressed"
            regressed += 1
        elif status_a != "pass" and status_b == "pass":
            change = "improved"
            improved += 1
        else:
            change = "unchanged"
            unchanged += 1
        if change != "unchanged":
            changed_items.append(
                models.ScenarioChangeItem(
                    scenario=scen,
                    status_a=status_a,
                    status_b=status_b,
                    change=change,
                    checks_a=checks_a,
                    checks_b=checks_b,
                )
            )

    changed_items.sort(key=lambda item: (0 if item.change == "regressed" else 1, item.scenario))
    return models.ScenarioChanges(
        total_shared=len(shared),
        improved=improved,
        regressed=regressed,
        unchanged=unchanged,
        items=changed_items[:MAX_COMPARE_SCENARIO_CHANGES],
    )


def compare_runs(
    workspace_root: Path, active_path: Path | None, run_id_a: str, run_id_b: str
) -> models.CompareRunsResponse:
    """Compare two runs discovered in workspace_root without mutating active state."""
    scan_a = find_run_by_id(workspace_root, run_id_a)
    scan_b = find_run_by_id(workspace_root, run_id_b)
    if scan_a is None or scan_b is None:
        raise errors.APIError(404, "not_found")
    if scan_a.results is None or scan_b.results is None:
        raise errors.APIError(422, "invalid_request")

    target = canonical_path(active_path, strict=False) if active_path is not None else None
    row_a = _focus_setup_row(scan_a.results)
    row_b = _focus_setup_row(scan_b.results)
    sum_a = _setup_summary(row_a)
    sum_b = _setup_summary(row_b)
    return models.CompareRunsResponse(
        run_a=_run_summary_from_scan(scan_a, target),
        run_b=_run_summary_from_scan(scan_b, target),
        summary_a=sum_a,
        summary_b=sum_b,
        metric_deltas=_metric_deltas(scan_a.results, sum_a, scan_b.results, sum_b),
        shared_configs=_shared_configs(scan_a.results, scan_b.results),
        scenario_changes=_scenario_changes(
            scan_a.results,
            sum_a.config_id if sum_a else None,
            scan_b.results,
            sum_b.config_id if sum_b else None,
        ),
    )


# ---------------------------------------------------------------------------
# I7: Setup Form Conversion, Validation Checks, and Atomic Writes
# ---------------------------------------------------------------------------


def spec_to_yaml(spec: models.ConfigFormSpec) -> str:
    """Render a structured ConfigFormSpec into clean faultmatrix.yaml text."""
    agent_doc: dict[str, Any] = {}
    if spec.agent.provider is not None:
        prov = spec.agent.provider.model_dump(mode="python", exclude_none=True)
        agent_doc["provider"] = prov
    else:
        assert spec.agent.command is not None
        agent_doc["command"] = list(spec.agent.command)
        if spec.agent.free:
            agent_doc["free"] = True

    tests_doc: list[dict[str, Any]] = []
    for row in spec.tests:
        item: dict[str, Any] = {"id": row.id}
        if row.weight != 1.0:
            item["weight"] = row.weight
        if row.task is not None:
            item["task"] = row.task
        if row.expected is not None:
            item["expected"] = row.expected
        if row.judge:
            item["judge"] = [r.model_dump(mode="python", exclude_none=True) for r in row.judge]
        tests_doc.append(item)

    needs_doc: dict[str, Any] = {"requests_per_month": spec.needs.requests_per_month}
    if spec.needs.minimum_correct is not None:
        needs_doc["minimum_correct"] = spec.needs.minimum_correct
    if spec.needs.data_may_go is not None:
        needs_doc["data_may_go"] = list(spec.needs.data_may_go)
    if spec.needs.max_rule_breaks is not None:
        needs_doc["max_rule_breaks"] = spec.needs.max_rule_breaks
    if spec.needs.must:
        needs_doc["must"] = [m.model_dump(mode="json", by_alias=True, exclude_none=True) for m in spec.needs.must]
    if spec.needs.prefer:
        needs_doc["prefer"] = [p.model_dump(mode="json", exclude_none=True) for p in spec.needs.prefer]
    if spec.needs.money is not None:
        needs_doc["money"] = spec.needs.money.model_dump(mode="python")

    doc: dict[str, Any] = {
        "name": spec.name,
        "agent": agent_doc,
    }
    if spec.current is not None:
        doc["current"] = dict(spec.current)
    doc["try"] = spec.try_factors
    if spec.exclude:
        doc["exclude"] = list(spec.exclude)
    doc["tests"] = tests_doc
    if spec.never is not None:
        doc["never"] = spec.never
    doc["needs"] = needs_doc
    if spec.limits is not None:
        limits_doc = spec.limits.model_dump(mode="python", exclude_none=True)
        if limits_doc:
            doc["limits"] = limits_doc
    if spec.judge is not None:
        doc["judge"] = spec.judge.model_dump(mode="python", exclude_none=True)

    return yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)


def plan_summary_for_config(cfg: Config) -> models.PlanSummary:
    plan = build_space(cfg.matrix, cfg.demand)
    race, held_out = split_scenarios(cfg.scenarios, cfg.matrix.search.seed)
    n_cfg = len(plan.configs)
    n_confirm_setups = min(n_cfg, 2 if cfg.matrix.incumbent is not None else 1)
    return models.PlanSummary(
        combinations=plan.total,
        configurations=n_cfg,
        race_scenarios=len(race),
        held_out_scenarios=len(held_out),
        smoke_runs=n_cfg,
        worst_case_race_runs=n_cfg * len(race) * 2,
        confirmation_runs=n_confirm_setups * len(held_out) * 3,
    )


def preflight_checks(cfg: Config, project_dir: Path) -> list[models.ConfigCheck]:
    """Run non-invasive config, containment, executable/env, and judge checks."""
    import shutil

    checks: list[models.ConfigCheck] = [
        models.ConfigCheck(name="config", ok=True, detail="faultmatrix.yaml is valid"),
        models.ConfigCheck(name="containment", ok=True, detail="All references are confined inside workspace"),
    ]
    if cfg.agent.get("executor") == "promptfoo":
        source = Path(str(cfg.agent["config"]))
        found = source if source.is_file() else (project_dir / source)
        checks.append(
            models.ConfigCheck(
                name="agent command",
                ok=found.is_file(),
                detail=f"promptfoo config {source} " + ("exists" if found.is_file() else "is missing"),
            )
        )
    else:
        executable = str(cfg.agent["command"][0])
        if "{" in executable:
            checks.append(
                models.ConfigCheck(
                    name="agent command", ok=False, detail=f"{executable!r} is a placeholder, not a program"
                )
            )
        elif Path(executable).is_file() or (project_dir / executable).is_file():
            checks.append(models.ConfigCheck(name="agent command", ok=True, detail=f"{executable} exists"))
        elif shutil.which(executable):
            checks.append(models.ConfigCheck(name="agent command", ok=True, detail=f"{executable} is on PATH"))
        else:
            checks.append(
                models.ConfigCheck(name="agent command", ok=False, detail=f"{executable!r} is not on PATH")
            )

    provider = cfg.agent.get("provider")
    if isinstance(provider, dict) and provider.get("api_key_env"):
        name = str(provider["api_key_env"])
        is_set = bool(os.environ.get(name))
        checks.append(
            models.ConfigCheck(
                name=f"env var {name}", ok=is_set, detail=f"{name} " + ("is set" if is_set else "is not set")
            )
        )

    if cfg.judge is not None:
        if cfg.judge.api_key_env:
            name = cfg.judge.api_key_env
            is_set = bool(os.environ.get(name))
            checks.append(
                models.ConfigCheck(
                    name=f"env var {name}", ok=is_set, detail=f"{name} " + ("is set" if is_set else "is not set")
                )
            )
        checks.append(
            models.ConfigCheck(
                name="judge",
                ok=True,
                detail=f"Judge {cfg.judge.model} configured with repeats={cfg.judge.repeats}",
            )
        )
    return checks


def _parsed_config_view(cfg: Config) -> models.ParsedConfig:
    if "provider" in cfg.agent:
        agent_mode: str = "provider"
        provider = models.ProviderView.model_validate(cfg.agent["provider"])
        command = None
        agent_free = False
    elif cfg.agent.get("executor") == "promptfoo":
        agent_mode = "promptfoo"
        provider = None
        command = None
        agent_free = bool(cfg.agent.get("free", False))
    else:
        agent_mode = "command"
        provider = None
        command = list(cfg.agent["command"])
        agent_free = bool(cfg.agent.get("free", False))

    return models.ParsedConfig(
        name=cfg.name,
        agent_mode=agent_mode,  # type: ignore[arg-type]
        agent_free=agent_free,
        provider=provider,
        command=command,
        factors=cfg.matrix.factors,
        incumbent=cfg.matrix.incumbent,
        exclude=cfg.matrix.exclude,
        tests=[
            models.TestRowView(
                id=row.id,
                weight=row.weight,
                task=row.task,
                expected=row.expected,
                judge=[
                    models.JudgeRuleView(text=j.text, pass_if=j.pass_if, fail_if=j.fail_if)
                    for j in row.judge
                ],
            )
            for row in cfg.tests
        ],
        never=cfg.raw_never,
        needs=models.DemandView.model_validate(cfg.demand),
        limits=models.LimitsView.model_validate(cfg.matrix.limits),
        judge=models.JudgeFormView.model_validate(cfg.judge) if cfg.judge is not None else None,
    )


def get_config_document(workspace_root: Path, project: str) -> models.ConfigDocumentResponse:
    project_rel, project_dir = resolve_project_dir(workspace_root, project, must_exist=True)
    cfg_path = canonical_path(project_dir / "faultmatrix.yaml", strict=False)
    ws_res = canonical_path(workspace_root, strict=True)
    if not cfg_path.is_relative_to(project_dir) or not cfg_path.is_relative_to(ws_res) or not cfg_path.is_file():
        raise errors.APIError(404, "not_found")
    yaml_text = cfg_path.read_text(encoding="utf-8-sig")

    parsed: models.ParsedConfig | None = None
    tests_file: str | None = None
    tests_yaml: str | None = None
    try:
        cfg = load_config(cfg_path, workspace_root=ws_res)
        parsed = _parsed_config_view(cfg)
        if cfg.tests_source and not any(ch in cfg.tests_source for ch in "*?["):
            try:
                t_path = canonical_path(project_dir / cfg.tests_source, strict=True)
                if t_path.is_relative_to(project_dir) and t_path.is_relative_to(ws_res) and t_path.is_file():
                    tests_file = t_path.relative_to(project_dir).as_posix()
                    tests_yaml = t_path.read_text(encoding="utf-8-sig")
            except OSError:
                pass
    except InputError:
        parsed = None

    return models.ConfigDocumentResponse(
        project=project_rel,
        yaml_text=yaml_text,
        tests_file=tests_file,
        tests_yaml=tests_yaml,
        parsed=parsed,
    )


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def save_config(workspace_root: Path, req: models.ConfigSaveRequest) -> models.ConfigSaveResponse:
    project_rel, project_dir = resolve_project_dir(workspace_root, req.project, must_exist=False)
    ws_res = canonical_path(workspace_root, strict=True)
    if project_dir.exists() and not project_dir.is_dir():
        raise errors.APIError(422, "invalid_request")
    cfg_path = canonical_path(project_dir / "faultmatrix.yaml", strict=False)
    if not cfg_path.is_relative_to(ws_res) or not cfg_path.is_relative_to(project_dir):
        raise errors.APIError(400, "bad_path")
    if cfg_path.exists() and not req.overwrite:
        raise errors.APIError(409, "already_exists")

    yaml_text = spec_to_yaml(req.spec) if req.spec is not None else req.yaml_text or ""
    try:
        cfg, tests_dest = load_config_text(
            project_dir, yaml_text, workspace_root=ws_res, tests_yaml=req.tests_yaml
        )
        plan = plan_summary_for_config(cfg)
    except InputError:
        raise errors.APIError(422, "invalid_request") from None

    if tests_dest is not None and req.tests_yaml is not None:
        validate_output_tests_path(project_dir, cfg.tests_source or "", workspace_root=ws_res)
        _atomic_write_text(tests_dest, req.tests_yaml)
    _atomic_write_text(cfg_path, yaml_text)

    checks = preflight_checks(cfg, project_dir)
    valid = all(c.ok for c in checks)
    return models.ConfigSaveResponse(
        project=project_rel,
        yaml_text=yaml_text,
        valid=valid,
        checks=checks,
        plan=plan,
    )


def validate_config(workspace_root: Path, req: models.ConfigValidateRequest) -> models.ConfigValidateResponse:
    _, project_dir = resolve_project_dir(workspace_root, req.project, must_exist=False)
    ws_res = canonical_path(workspace_root, strict=True)
    try:
        if req.spec is not None:
            yaml_text = spec_to_yaml(req.spec)
            cfg, _ = load_config_text(project_dir, yaml_text, workspace_root=ws_res)
        elif req.yaml_text is not None:
            cfg, _ = load_config_text(
                project_dir, req.yaml_text, workspace_root=ws_res, tests_yaml=req.tests_yaml
            )
        else:
            cfg_path = canonical_path(project_dir / "faultmatrix.yaml", strict=True)
            cfg = load_config(cfg_path, workspace_root=ws_res)
        plan = plan_summary_for_config(cfg)
    except (InputError, OSError) as exc:
        return models.ConfigValidateResponse(
            ok=False,
            checks=[models.ConfigCheck(name="config", ok=False, detail=str(exc))],
            plan=None,
            error=str(exc),
        )

    checks = preflight_checks(cfg, project_dir)
    ok = all(c.ok for c in checks)
    return models.ConfigValidateResponse(ok=ok, checks=checks, plan=plan, error=None)


def create_demo_project(workspace_root: Path, req: models.WorkspaceDemoRequest) -> models.ConfigSaveResponse:
    project_rel, project_dir = resolve_project_dir(workspace_root, req.project, must_exist=False)
    ws_res = canonical_path(workspace_root, strict=True)
    if project_dir.exists() and not project_dir.is_dir():
        raise errors.APIError(422, "invalid_request")
    for filename in TARGETS:
        target = canonical_path(project_dir / filename, strict=False)
        if not target.is_relative_to(project_dir) or not target.is_relative_to(ws_res):
            raise errors.APIError(400, "bad_path")
        if target.exists() and not req.force:
            raise errors.APIError(409, "already_exists")
    try:
        cfg_path = write_demo(project_dir, force=req.force)
    except InputError as exc:
        if "already exists" in str(exc):
            raise errors.APIError(409, "already_exists") from None
        raise errors.APIError(422, "invalid_request") from None

    cfg = load_config(cfg_path, workspace_root=ws_res)
    checks = preflight_checks(cfg, project_dir)
    plan = plan_summary_for_config(cfg)
    return models.ConfigSaveResponse(
        project=project_rel,
        yaml_text=cfg_path.read_text(encoding="utf-8-sig"),
        valid=all(c.ok for c in checks),
        checks=checks,
        plan=plan,
    )


__all__ = [
    "active_run_id_for_path",
    "compare_runs",
    "create_demo_project",
    "find_run_by_id",
    "get_config_document",
    "is_potentially_paid",
    "list_projects",
    "list_runs_page",
    "newest_valid_run",
    "plan_summary_for_config",
    "preflight_checks",
    "project_rel_from_results",
    "resolve_project_dir",
    "save_config",
    "scan_workspace_runs",
    "spec_to_yaml",
    "validate_config",
]
