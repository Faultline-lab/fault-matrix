"""Single-active-job execution engine, confirm-before-spend gates, and SSE event streaming."""

from __future__ import annotations

import dataclasses
import json
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

import faultgate.compare

from fault_matrix import auto
from fault_matrix.cli import (
    _JudgeRun,
    _apply_budget,
    _is_cached_run,
    _judge_identity,
    _make_none_results,
    _smac_installed,
    save_results_with_history,
)
from fault_matrix.config import Config, canonical_path, is_potentially_paid, load_config, write_compiled
from fault_matrix.judge import JudgeAuthError
from fault_matrix.records import Record, compare_side, load_checks, record_from_run
from fault_matrix.results import Record as ResultRecord, Results
from fault_matrix.runner import (
    BatchReport,
    RunResult,
    RunSpec,
    check_paths,
    command_hash,
    load_trace_cost,
    out_path,
    run_all,
)
from fault_matrix.schemas import InputError
from fault_matrix.search import CONFIRM_SEEDS, search as run_search
from fault_matrix.server import errors, models, workspace
from fault_matrix.server.loading import Snapshot, SnapshotStore, load_snapshot
from fault_matrix.space import SpacePlan, build_space, split_scenarios

ACTIVE_STATUSES = frozenset(
    {
        "awaiting_smoke_confirmation",
        "smoke",
        "awaiting_confirmation",
        "searching",
        "confirming",
    }
)
TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled"})
HEARTBEAT_S = 15.0


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class _SmokeState:
    config_entries: list[dict[str, Any]]
    ok_count: int
    incomp_count: int
    not_run_count: int
    cached_count: int
    known_costs: list[float]
    report: BatchReport
    smoke_runs: tuple[tuple[tuple[str, str, int], bool], ...]
    smoke_mean_cost: float | None


@dataclass
class _JobState:
    job_id: str
    project: str
    project_dir: Path
    config: Config
    matrix_obj: Any
    demand_obj: Any
    scenarios: list[Any]
    weights: dict[str, float]
    space_plan: SpacePlan
    race: list[str]
    held_out: list[str]
    checks: list[Any]
    executor: Any
    judge: _JudgeRun | None
    sources: dict[str, Path]
    status: models.JobStatus
    stage: models.JobStage
    requested_searcher: str
    searcher: str
    started_utc: str
    finished_utc: str | None = None
    round: int = 0
    total_rounds: int = 4
    configs_total: int = 0
    configs_alive: int = 0
    runs_completed: int = 0
    runs_total_estimate: int = 0
    runs_cached: int = 0
    spent_usd: float = 0.0
    pre_smoke: models.PreSmokeEstimate | None = None
    smoke: models.SmokeEstimate | None = None
    result_run_id: str | None = None
    outcome: models.RunOutcome | None = None
    error: str | None = None
    events: list[models.JobEvent] = field(default_factory=list)
    smoke_state: _SmokeState | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)
    worker: threading.Thread | None = None
    seq: int = 0
    cond: threading.Condition = field(init=False)

    def __post_init__(self) -> None:
        self.cond = threading.Condition(self.lock)

    def append_event_locked(
        self,
        kind: models.JobEventKind,
        message: str,
        detail: dict[str, Any] | None = None,
    ) -> models.JobEvent:
        self.seq += 1
        ev = models.JobEvent(
            seq=self.seq,
            ts_utc=_utc_now(),
            kind=kind,
            status=self.status,
            stage=self.stage,
            round=self.round,
            total_rounds=self.total_rounds,
            configs_alive=self.configs_alive,
            runs_completed=self.runs_completed,
            runs_total_estimate=self.runs_total_estimate,
            runs_cached=self.runs_cached,
            spent_usd=round(self.spent_usd, 6),
            message=message,
            detail=detail or {},
        )
        self.events.append(ev)
        self.cond.notify_all()
        return ev

    def snapshot_locked(self) -> models.JobStatusResponse:
        return models.JobStatusResponse(
            job_id=self.job_id,
            project=self.project,
            status=self.status,
            stage=self.stage,
            searcher=self.searcher,  # type: ignore[arg-type]
            started_utc=self.started_utc,
            finished_utc=self.finished_utc,
            round=self.round,
            total_rounds=self.total_rounds,
            configs_total=self.configs_total,
            configs_alive=self.configs_alive,
            runs_completed=self.runs_completed,
            runs_total_estimate=self.runs_total_estimate,
            runs_cached=self.runs_cached,
            spent_usd=round(self.spent_usd, 6),
            pre_smoke=self.pre_smoke,
            smoke=self.smoke,
            result_run_id=self.result_run_id,
            outcome=self.outcome,
            error=self.error,
            events=list(self.events),
        )


def _agent_mode(cfg: Config) -> str:
    if "provider" in cfg.agent:
        return "provider"
    if cfg.agent.get("executor") == "promptfoo":
        return "promptfoo"
    return "command"


class JobManager:
    """Tracks background evaluation jobs, enforcing at most one active job at a time."""

    def __init__(
        self,
        workspace_root: Path | None,
        store: SnapshotStore | None,
        on_results_saved: Callable[[Path, Snapshot], None] | None = None,
    ) -> None:
        self._workspace_root = workspace_root
        self._store = store
        self._on_results_saved = on_results_saved
        self._lock = threading.Lock()
        self._jobs: dict[str, _JobState] = {}
        self._active_job_id: str | None = None

    def active_job_id(self) -> str | None:
        with self._lock:
            if self._active_job_id is None:
                return None
            job = self._jobs.get(self._active_job_id)
            if job is None:
                self._active_job_id = None
                return None
            with job.lock:
                if job.status in ACTIVE_STATUSES:
                    return job.job_id
                self._active_job_id = None
                return None

    def get_job(self, job_id: str) -> models.JobStatusResponse:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise errors.APIError(404, "not_found")
        with job.lock:
            return job.snapshot_locked()

    def start_job(self, req: models.JobStartRequest) -> models.JobStatusResponse:
        if self._workspace_root is None:
            raise errors.APIError(422, "invalid_request")
        ws_res = canonical_path(self._workspace_root, strict=True)

        with self._lock:
            if self._active_job_id is not None:
                cur = self._jobs.get(self._active_job_id)
                if cur is not None:
                    with cur.lock:
                        if cur.status in ACTIVE_STATUSES:
                            raise errors.APIError(409, "job_already_running")
                self._active_job_id = None

            try:
                project_rel, project_dir = workspace.resolve_project_dir(ws_res, req.project, must_exist=False)
            except errors.APIError:
                raise errors.APIError(422, "invalid_request") from None

            cfg_path = canonical_path(project_dir / "faultmatrix.yaml", strict=False)
            if not cfg_path.is_relative_to(ws_res) or not cfg_path.is_file():
                raise errors.APIError(422, "invalid_request")

            try:
                config = load_config(cfg_path, workspace_root=ws_res)
                fm_dir = canonical_path(project_dir / ".fault-matrix", strict=False)
                if not fm_dir.is_relative_to(project_dir) or not fm_dir.is_relative_to(ws_res):
                    raise InputError("output folder resolves outside project folder")

                checks_check = workspace.preflight_checks(config, project_dir)
                failed = next((c for c in checks_check if not c.ok), None)
                if failed is not None:
                    raise InputError(failed.detail)

                matrix_obj = config.matrix.model_copy(deep=True)
                if req.budget_usd is not None:
                    _apply_budget(matrix_obj, req.budget_usd)
                demand_obj = config.demand
                scenarios = list(config.scenarios)
                weights = {s.id: s.weight for s in scenarios}
                space_plan = build_space(matrix_obj, demand_obj)
                if space_plan.empty_factors or not space_plan.configs:
                    raise InputError("no configuration is left in the search space")

                race, held_out = split_scenarios(scenarios, matrix_obj.search.seed)
                if not race:
                    raise InputError("at least one race scenario is required")

                executor = None
                if config.agent.get("executor") == "promptfoo":
                    from fault_matrix.importers.promptfoo_exec import PromptfooExecutor

                    executor = PromptfooExecutor(
                        root=project_dir,
                        base=config.path.parent,
                        config=Path(str(config.agent["config"])),
                        mapping=config.agent["map"],
                        factors=matrix_obj.factors,
                    )

                # Dry-validate check definitions and compiled paths before starting threads.
                compiled = write_compiled(config, fm_dir)
                checks = load_checks(matrix_obj, compiled["matrix"])
                first_specs = [
                    RunSpec(c.id, c.options, race[0], 0, task=config.task_row(race[0]))
                    for c in space_plan.configs
                ]
                check_paths(project_dir, first_specs)
            except (InputError, OSError, ValueError):
                raise errors.APIError(422, "invalid_request") from None

            req_searcher = req.searcher or matrix_obj.search.searcher
            if req_searcher not in ("auto", "racing", "smac"):
                raise errors.APIError(422, "invalid_request")
            if req_searcher == "smac" and not _smac_installed():
                raise errors.APIError(422, "invalid_request")

            judge = _JudgeRun(config, matrix_obj, project_dir) if (config.judge is not None and any(r.judge for r in config.tests)) else None

            sources: dict[str, Path] = {
                "matrix": compiled["matrix"],
                "demand": compiled["demand"],
                "scenarios": compiled["scenarios"],
            }
            if matrix_obj.evaluation is not None:
                if matrix_obj.evaluation.policy is not None:
                    sources["policy"] = canonical_path(fm_dir / matrix_obj.evaluation.policy, strict=False)
                if matrix_obj.evaluation.golden is not None:
                    sources["golden"] = canonical_path(fm_dir / matrix_obj.evaluation.golden, strict=False)

            n_cfg = len(space_plan.configs)
            worst_race = n_cfg * len(race) * 2
            confirm_runs = min(n_cfg, 2 if matrix_obj.incumbent is not None else 1) * len(held_out) * 3
            paid = is_potentially_paid(config)
            mode = _agent_mode(config)
            initial_searcher = req_searcher

            pre_smoke = models.PreSmokeEstimate(
                smoke_runs=n_cfg,
                worst_case_race_runs=worst_race,
                confirmation_runs=confirm_runs,
                agent_mode=mode,  # type: ignore[arg-type]
                may_be_paid=paid,
                budget_usd=matrix_obj.limits.max_cost_usd,
            )

            job_id = secrets.token_hex(8)
            init_status: models.JobStatus = "awaiting_smoke_confirmation" if paid else "smoke"
            init_stage: models.JobStage = "pre_smoke" if paid else "smoke"

            job = _JobState(
                job_id=job_id,
                project=project_rel,
                project_dir=project_dir,
                config=config,
                matrix_obj=matrix_obj,
                demand_obj=demand_obj,
                scenarios=scenarios,
                weights=weights,
                space_plan=space_plan,
                race=race,
                held_out=held_out,
                checks=checks,
                executor=executor,
                judge=judge,
                sources=sources,
                status=init_status,
                stage=init_stage,
                requested_searcher=req_searcher,
                searcher=initial_searcher,
                started_utc=_utc_now(),
                configs_total=n_cfg,
                configs_alive=n_cfg,
                runs_total_estimate=n_cfg if paid else n_cfg + worst_race,
                pre_smoke=pre_smoke,
            )

            with job.lock:
                if paid:
                    job.append_event_locked(
                        "awaiting_confirmation",
                        f"Confirm pre-smoke on {n_cfg} configurations before starting any agent runs",
                        {"gate": "pre_smoke", "smoke_runs": n_cfg},
                    )
                else:
                    job.append_event_locked(
                        "job_started",
                        f"Started smoke on {n_cfg} configurations",
                        {"project": project_rel, "configs": n_cfg},
                    )
                    self._launch_smoke_locked(job)
                resp = job.snapshot_locked()

            self._jobs[job_id] = job
            self._active_job_id = job_id
            return resp

    def confirm_job(self, job_id: str, req: models.JobConfirmRequest) -> models.JobStatusResponse:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise errors.APIError(404, "not_found")

        with job.lock:
            if job.status not in ("awaiting_smoke_confirmation", "awaiting_confirmation"):
                raise errors.APIError(409, "invalid_job_state")
            if not req.confirm:
                job.cancel_event.set()
                job.status = "cancelled"
                job.stage = "cancelled"
                job.finished_utc = _utc_now()
                job.append_event_locked("job_cancelled", "Job cancelled at confirmation gate")
                return job.snapshot_locked()

            if req.budget_usd is not None:
                job.matrix_obj.limits = job.matrix_obj.limits.model_copy(update={"max_cost_usd": req.budget_usd})
                if job.pre_smoke is not None:
                    job.pre_smoke = job.pre_smoke.model_copy(update={"budget_usd": req.budget_usd})
                if job.judge is not None:
                    job.judge.limits = job.matrix_obj.limits
                    job.judge.budget = req.budget_usd

            if job.status == "awaiting_smoke_confirmation":
                job.status = "smoke"
                job.stage = "smoke"
                job.runs_total_estimate = job.configs_total + len(job.space_plan.configs) * len(job.race) * 2
                job.append_event_locked("confirmed", "Pre-smoke confirmed; starting smoke")
                self._launch_smoke_locked(job)
            else:
                job.status = "searching"
                job.stage = "race"
                job.append_event_locked("confirmed", "Search confirmed; starting race")
                self._launch_search_locked(job)
            return job.snapshot_locked()

    def cancel_job(self, job_id: str, req: models.JobCancelRequest | None = None) -> models.JobStatusResponse:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise errors.APIError(404, "not_found")

        worker: threading.Thread | None = None
        with job.lock:
            if job.status in ("completed", "failed", "cancelled"):
                return job.snapshot_locked()
            job.cancel_event.set()
            job.status = "cancelled"
            job.stage = "cancelled"
            job.finished_utc = _utc_now()
            note = req.reason if req and req.reason else "Job cancelled"
            job.append_event_locked("job_cancelled", note)
            worker = job.worker
            snap = job.snapshot_locked()

        # Wait briefly so terminated child subprocesses release file handles before returning.
        if worker is not None and worker.is_alive():
            worker.join(timeout=4.0)
        return snap

    def iter_sse(self, job_id: str, after: int = 0) -> Iterator[bytes]:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise errors.APIError(404, "not_found")

        def generate() -> Iterator[bytes]:
            cursor = max(0, after)
            while True:
                to_send: list[models.JobEvent] = []
                terminal_payload: str | None = None
                with job.cond:
                    while True:
                        to_send = [e for e in job.events if e.seq > cursor]
                        if to_send:
                            cursor = to_send[-1].seq
                            break
                        if job.status in TERMINAL_STATUSES:
                            terminal_payload = json.dumps(
                                {
                                    "job_id": job.job_id,
                                    "status": job.status,
                                    "stage": job.stage,
                                    "result_run_id": job.result_run_id,
                                    "outcome": job.outcome,
                                    "error": job.error,
                                },
                                separators=(",", ":"),
                            )
                            break
                        if not job.cond.wait(timeout=HEARTBEAT_S):
                            break

                if to_send:
                    for ev in to_send:
                        data = json.dumps(ev.model_dump(mode="json"), separators=(",", ":"))
                        yield f"id: {ev.seq}\nevent: progress\ndata: {data}\n\n".encode("utf-8")
                    continue

                if terminal_payload is not None:
                    yield f"id: {cursor}\nevent: done\ndata: {terminal_payload}\n\n".encode("utf-8")
                    break

                yield b": ping\n\n"

        return generate()

    def _launch_smoke_locked(self, job: _JobState) -> None:
        t = threading.Thread(
            target=self._run_smoke_worker,
            args=(job,),
            name=f"fm-smoke-{job.job_id}",
            daemon=True,
        )
        job.worker = t
        t.start()

    def _launch_search_locked(self, job: _JobState) -> None:
        t = threading.Thread(
            target=self._run_search_worker,
            args=(job,),
            name=f"fm-search-{job.job_id}",
            daemon=True,
        )
        job.worker = t
        t.start()

    def _grade_runs(self, job: _JobState, runs: list[RunResult]) -> list[Record]:
        if job.judge is not None:
            return job.judge.records(runs, job.checks)
        return [record_from_run(r, job.project_dir, job.checks) for r in runs]

    def _publish_results(self, job: _JobState, results: Results) -> None:
        if job.cancel_event.is_set():
            return
        results_path = job.project_dir / ".fault-matrix" / "results.json"
        save_results_with_history(results_path, results, job.matrix_obj, job.config, job.executor)
        snap = load_snapshot(results_path)
        if self._store is not None:
            self._store.select(results_path, snap)
        if self._on_results_saved is not None:
            self._on_results_saved(results_path, snap)
        ws_root = self._workspace_root
        run_id = (
            workspace.active_run_id_for_path(ws_root, results_path)
            if ws_root is not None
            else snap.sha256[:16]
        )
        with job.lock:
            if job.cancel_event.is_set() or job.status == "cancelled":
                return
            job.status = "completed"
            job.stage = "completed"
            job.finished_utc = _utc_now()
            job.result_run_id = run_id
            job.outcome = results.outcome
            job.append_event_locked(
                "job_completed",
                f"Completed with outcome {results.outcome}",
                {"run_id": run_id, "outcome": results.outcome},
            )

    def _mark_failed(self, job: _JobState, message: str) -> None:
        with job.lock:
            if job.cancel_event.is_set() or job.status == "cancelled":
                if job.status != "cancelled":
                    job.status = "cancelled"
                    job.stage = "cancelled"
                    job.finished_utc = _utc_now()
                    job.append_event_locked("job_cancelled", "Job cancelled")
                return
            job.status = "failed"
            job.stage = "failed"
            job.error = message
            job.finished_utc = _utc_now()
            job.append_event_locked("job_failed", message, {"error": message})

    def _run_smoke_worker(self, job: _JobState) -> None:
        try:
            specs = [
                RunSpec(c.id, c.options, job.race[0], 0, task=job.config.task_row(job.race[0]))
                for c in job.space_plan.configs
            ]
            runs_dir = job.project_dir / ".fault-matrix" / "runs"
            runs_dir.mkdir(parents=True, exist_ok=True)

            def on_smoke_progress(ev: dict[str, Any]) -> None:
                if ev.get("kind") != "run_done":
                    return
                with job.lock:
                    if job.status == "cancelled":
                        return
                    job.runs_completed += 1
                    if ev.get("cached"):
                        job.runs_cached += 1
                    job.spent_usd = float(ev.get("spent_usd") or 0.0)
                    job.append_event_locked(
                        "run_done",
                        f"Smoke {job.runs_completed}/{job.configs_total}",
                        {
                            "config_id": ev.get("config_id"),
                            "scenario": ev.get("scenario"),
                            "seed": ev.get("seed"),
                            "cached": bool(ev.get("cached")),
                            "error": ev.get("error"),
                        },
                    )

            report = run_all(
                job.matrix_obj.command,
                specs,
                job.project_dir,
                job.matrix_obj.limits,
                warn=lambda _msg: None,
                executor=job.executor,
                on_progress=on_smoke_progress,
                cancel_event=job.cancel_event,
            )

            if job.cancel_event.is_set() or report.stopped == "cancelled":
                self._mark_failed(job, "Job cancelled")
                return

            results_by_id = {r.spec.config_id: r for r in report.results}
            config_entries: list[dict[str, Any]] = []
            ok_count = incomp_count = not_run_count = cached_count = 0
            known_costs: list[float] = []
            for c in job.space_plan.configs:
                cid = c.id
                if cid in results_by_id:
                    r = results_by_id[cid]
                    if r.cached:
                        cached_count += 1
                    if r.error is None:
                        status_str = "ok"
                        ok_count += 1
                    else:
                        status_str = "incompatible"
                        incomp_count += 1
                    if r.cost_usd is not None:
                        known_costs.append(r.cost_usd)
                    config_entries.append({"id": cid, "options": c.options, "status": status_str, "error": r.error})
                else:
                    not_run_count += 1
                    config_entries.append({"id": cid, "options": c.options, "status": "not_run", "error": None})

            mean_cost = (sum(known_costs) / len(known_costs)) if known_costs else None
            worst_race_runs = ok_count * len(job.race) * 2
            confirm_runs = min(ok_count, 2 if job.matrix_obj.incumbent is not None else 1) * len(job.held_out) * 3
            projected_cost = (
                round(mean_cost * ok_count * len(job.race) * 2, 6) if mean_cost is not None else None
            )

            chosen = job.requested_searcher
            if chosen == "auto":
                chosen, _reason, _warn = auto.choose(ok_count, _smac_installed())
                if chosen == "random":
                    chosen = "racing"

            smoke_estimate = models.SmokeEstimate(
                ok=ok_count,
                incompatible=incomp_count,
                not_run=not_run_count,
                cost_usd=round(report.spent_usd, 6) if known_costs or report.spent_usd == 0.0 else None,
                mean_cost_per_run_usd=round(mean_cost, 6) if mean_cost is not None else None,
                projected_worst_case_cost_usd=projected_cost,
                worst_case_race_runs=worst_race_runs,
                confirmation_runs=confirm_runs,
            )

            smoke_runs = tuple(((r.spec.config_id, r.spec.scenario, r.spec.seed), r.cached) for r in report.results)

            if report.stopped is not None or ok_count == 0:
                records = [ResultRecord(**dataclasses.asdict(rec)) for rec in self._grade_runs(job, report.results)]
                if report.stopped is not None:
                    reason = "budget stopped smoke"
                    search_log = {
                        e["id"]: {
                            "status": (
                                "not_run" if e["status"] == "not_run" else ("incompatible" if e["status"] == "incompatible" else "stopped")
                            ),
                            "round": None,
                            "reason": e["status"],
                        }
                        for e in config_entries
                    }
                    doc = _make_none_results(
                        job.matrix_obj, job.demand_obj, job.space_plan, job.race, job.held_out, job.weights,
                        job.sources["matrix"], job.sources["demand"], job.project_dir, reason,
                        search_log=search_log, runs_started=report.started, runs_cached=cached_count,
                        incompatible_smoke=incomp_count, records=records, outcome="PROVISIONAL", provisional=True,
                    )
                else:
                    reason = "no configuration passed smoke"
                    search_log = {
                        c.id: {"status": "incompatible", "round": None, "reason": "incompatible (smoke)"}
                        for c in job.space_plan.configs
                    }
                    doc = _make_none_results(
                        job.matrix_obj, job.demand_obj, job.space_plan, job.race, job.held_out, job.weights,
                        job.sources["matrix"], job.sources["demand"], job.project_dir, reason,
                        search_log=search_log, runs_started=report.started, runs_cached=cached_count,
                        incompatible_smoke=len(job.space_plan.configs), records=records,
                    )
                with job.lock:
                    job.smoke = smoke_estimate
                    job.searcher = chosen
                    job.configs_alive = ok_count
                self._publish_results(job, doc)
                return

            with job.lock:
                if job.cancel_event.is_set() or job.status == "cancelled":
                    return
                job.smoke_state = _SmokeState(
                    config_entries=config_entries,
                    ok_count=ok_count,
                    incomp_count=incomp_count,
                    not_run_count=not_run_count,
                    cached_count=cached_count,
                    known_costs=known_costs,
                    report=report,
                    smoke_runs=smoke_runs,
                    smoke_mean_cost=mean_cost,
                )
                job.smoke = smoke_estimate
                job.searcher = chosen
                job.configs_alive = ok_count
                job.runs_total_estimate = job.runs_completed + worst_race_runs
                job.status = "awaiting_confirmation"
                job.stage = "awaiting_confirmation"
                job.append_event_locked(
                    "awaiting_confirmation",
                    f"Smoke ok on {ok_count}/{job.configs_total} setups; confirm to start {chosen}",
                    {"gate": "post_smoke", "ok": ok_count, "searcher": chosen},
                )
        except Exception as exc:
            self._mark_failed(job, str(exc))

    def _run_search_worker(self, job: _JobState) -> None:
        try:
            smoke_st = job.smoke_state
            if smoke_st is None:
                self._mark_failed(job, "Missing smoke state")
                return
            if job.judge is not None:
                job.judge.prepare()

            configs_by_id = {c.id: c.options for c in job.space_plan.configs}
            run_key = command_hash(job.matrix_obj.command, job.executor)
            smoke_ok = [e["id"] for e in smoke_st.config_entries if e["status"] == "ok"]

            def on_exec_progress(ev: dict[str, Any]) -> None:
                if ev.get("kind") != "run_done":
                    return
                with job.lock:
                    if job.status == "cancelled":
                        return
                    job.runs_completed += 1
                    if ev.get("cached"):
                        job.runs_cached += 1
                    cost = ev.get("cost_usd")
                    if cost is not None:
                        job.spent_usd += float(cost)
                    job.append_event_locked(
                        "run_done",
                        f"Round {job.round}: {job.runs_completed}/{job.runs_total_estimate} runs",
                        {
                            "config_id": ev.get("config_id"),
                            "scenario": ev.get("scenario"),
                            "seed": ev.get("seed"),
                            "cached": bool(ev.get("cached")),
                            "error": ev.get("error"),
                        },
                    )

            def on_search_progress(ev: dict[str, Any]) -> None:
                with job.lock:
                    if job.status == "cancelled":
                        return
                    kind = str(ev.get("kind") or "round_done")
                    stage = str(ev.get("stage") or job.stage)
                    if stage in ("race", "confirm"):
                        job.stage = stage  # type: ignore[assignment]
                        job.status = "confirming" if stage == "confirm" else "searching"
                    if "round" in ev and isinstance(ev["round"], int):
                        job.round = ev["round"]
                    if "total_rounds" in ev and isinstance(ev["total_rounds"], int):
                        job.total_rounds = ev["total_rounds"]
                    if "configs_alive" in ev and isinstance(ev["configs_alive"], int):
                        job.configs_alive = ev["configs_alive"]
                    if "runs_total_estimate" in ev and isinstance(ev["runs_total_estimate"], int):
                        job.runs_total_estimate = max(job.runs_completed, ev["runs_total_estimate"])
                    event_kind: models.JobEventKind = "stage_changed" if kind == "stage_changed" else "round_done"
                    msg = f"Stage: {job.stage}" if event_kind == "stage_changed" else f"Round {job.round}/{job.total_rounds}: {job.configs_alive} setups alive"
                    job.append_event_locked(event_kind, msg, {k: v for k, v in ev.items() if k != "kind"})

            def execute(asks: list[tuple[str, str, int]]) -> tuple[list[Record], BatchReport | None]:
                if not asks or job.cancel_event.is_set():
                    return [], None
                specs = [
                    RunSpec(
                        config_id,
                        configs_by_id[config_id],
                        scen,
                        seed_val,
                        task=job.config.task_row(scen),
                    )
                    for config_id, scen, seed_val in asks
                ]
                rep = run_all(
                    job.matrix_obj.command,
                    specs,
                    job.project_dir,
                    job.matrix_obj.limits,
                    warn=lambda _msg: None,
                    executor=job.executor,
                    on_progress=on_exec_progress,
                    cancel_event=job.cancel_event,
                )
                return self._grade_runs(job, rep.results), rep

            def side_of(config_id: str) -> list[tuple]:
                options = configs_by_id[config_id]
                paths_by_seed: dict[int, list[Path]] = {}
                for seed_val in CONFIRM_SEEDS:
                    for scen in job.held_out:
                        sp = RunSpec(
                            config_id,
                            options,
                            scen,
                            seed_val,
                            task=job.config.task_row(scen),
                            command_hash=run_key,
                        )
                        op = out_path(job.project_dir, sp)
                        ok, _ = load_trace_cost(op)
                        if ok:
                            paths_by_seed.setdefault(seed_val, []).append(op)
                return compare_side(paths_by_seed, job.checks)

            def is_cached(ask: tuple[str, str, int]) -> bool:
                config_id, scen, seed_val = ask
                sp = RunSpec(
                    config_id,
                    configs_by_id[config_id],
                    scen,
                    seed_val,
                    task=job.config.task_row(scen),
                    command_hash=run_key,
                )
                return _is_cached_run(out_path(job.project_dir, sp))

            searcher_factory = None
            if job.searcher == "smac":
                from fault_matrix.smac_search import SmacSearcher
                import hashlib

                smac_dir = job.project_dir / ".fault-matrix" / "smac"
                smac_name = hashlib.sha256(
                    job.sources["matrix"].read_bytes()
                    + job.sources["demand"].read_bytes()
                    + job.sources["scenarios"].read_bytes()
                ).hexdigest()[:16]
                searcher_factory = lambda ids: SmacSearcher(  # noqa: E731
                    ids,
                    job.space_plan,
                    job.matrix_obj,
                    job.race,
                    job.weights,
                    job.demand_obj,
                    job.matrix_obj.search.seed,
                    batch=job.matrix_obj.limits.parallel,
                    n_trials=job.matrix_obj.limits.max_runs,
                    output_dir=smac_dir,
                    log_file=smac_dir / "smac.log",
                    name=smac_name,
                )

            results = run_search(
                job.space_plan,
                job.race,
                job.held_out,
                job.weights,
                job.matrix_obj,
                job.demand_obj,
                execute,
                side_of,
                smoke_ok=smoke_ok,
                compare=faultgate.compare.compare,
                limits=job.matrix_obj.limits,
                is_cached=is_cached,
                sources=job.sources,
                smoke_runs=smoke_st.smoke_runs,
                smoke_mean_cost=smoke_st.smoke_mean_cost,
                smoke_spent=smoke_st.report.spent_usd,
                searcher_factory=searcher_factory,
                judge_gate=None if job.judge is None else job.judge.gate,
                on_progress=on_search_progress,
                cancel_event=job.cancel_event,
            )

            if job.cancel_event.is_set():
                self._mark_failed(job, "Job cancelled")
                return

            if job.judge is not None:
                results.inputs.sha256["judge"] = _judge_identity(job.judge.judge)
                results.judge = job.judge.block()

            self._publish_results(job, results)
        except (Exception, JudgeAuthError) as exc:
            self._mark_failed(job, str(exc))


__all__ = ["JobManager"]
