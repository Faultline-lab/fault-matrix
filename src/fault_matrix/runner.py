"""Safe subprocess runner: placeholder substitution, cache, resume, timeout, cost stop."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable

import faultgate.formats
import psutil

from fault_matrix.schemas import InputError, Limits, PLACEHOLDER_RE

ERROR_CLASSES = ("TIMEOUT", "NON_ZERO_EXIT", "NO_TRACE", "BAD_TRACE")
# Transport/budget failures can go away on their own, so a resume retries them; a missing or
# unreadable trace is the agent's own answer and stays cached.
RETRYABLE_ERRORS = ("TIMEOUT", "NON_ZERO_EXIT")
_STDERR_TAIL = 2000
_MAX_PATH = 250

_jobs_enabled = True  # tests: False forces the M1 psutil-only path
_job_create_error: int | None = None  # tests: force job creation to fail with this Windows error
_job_warned = False  # one warning per invocation (process); tests reset it
_job_warn_lock = threading.Lock()
_warn: Callable[[str], None] = lambda message: None


def _winjob():
    """The winjob module on Windows, otherwise None."""
    if sys.platform != "win32":
        return None
    from fault_matrix import winjob

    return winjob


def _job_warning(message: str) -> None:
    global _job_warned
    with _job_warn_lock:
        if _job_warned:
            return
        _job_warned = True
    _warn(message)


def _create_job(winjob):
    if winjob is None or not _jobs_enabled:
        return None
    try:
        if _job_create_error is not None:
            raise OSError(_job_create_error, f"forced failure (Windows error {_job_create_error})")
        return winjob.create_kill_job()
    except OSError as exc:
        _job_warning(
            f"Windows Job Object unavailable ({exc}); "
            "runs fall back to psutil and may leave processes behind"
        )
        return None


@dataclass(frozen=True)
class RunSpec:
    config_id: str
    options: dict[str, str]
    scenario: str
    seed: int
    task: dict[str, Any] | None = None  # the test row {id, weight, task}, written for {task}
    # What actually runs (command + executor), so another command never reuses this run's cache.
    # run_all sets it on a copy; the caller's spec is never mutated.
    command_hash: str = ""


@dataclass
class RunResult:
    spec: RunSpec
    error: str | None
    duration_s: float
    cost_usd: float | None
    cached: bool


def command_hash(command: list[str], executor: Any = None) -> str:
    """Short hash of everything that decides what a run executes.

    The command template covers flags such as ``--offline``; the executor's
    ``cache_identity`` covers a Promptfoo config, its map and the factors.
    """
    identity = getattr(executor, "cache_identity", None)
    payload = {
        "command": list(command),
        "executor": identity() if callable(identity) else "command",
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:8]


def task_digest(task: dict[str, Any]) -> str:
    """The digest a run is bound to: the exact bytes write_task writes."""
    text = json.dumps(task, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def out_path(root: Path, spec: RunSpec) -> Path:
    """The trace path; a task row adds its digest, so two questions never share one."""
    run_key = spec.command_hash
    if spec.task is not None:
        run_key = f"{run_key}-{task_digest(spec.task)}"
    return (
        root
        / ".fault-matrix"
        / "runs"
        / run_key
        / spec.config_id
        / spec.scenario
        / f"{spec.seed}.json"
    )


def task_path(root: Path, spec: RunSpec) -> Path:
    """Where {task} points: the test row as JSON, written by the runner, never from the command line."""
    base = root / ".fault-matrix" / "tasks"
    if spec.task is not None:
        return base / spec.scenario / f"{task_digest(spec.task)}.json"
    return base / f"{spec.scenario}.json"


def _write_once(path: Path, text: str) -> None:
    """Create the file with its full contents, or leave the existing one alone.

    A hard link publishes complete bytes without ever opening the target, so an
    agent that still holds the file open cannot block a concurrent run on Windows.
    """
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    try:
        os.link(tmp, path)
    except FileExistsError:
        pass
    except OSError:
        # shortcut: no hard links on this volume, fall back to exclusive create;
        # upgrade to atomic publish if agents must read before the writer closes.
        try:
            with path.open("x", encoding="utf-8") as fh:
                fh.write(text)
        except FileExistsError:
            pass
    finally:
        tmp.unlink(missing_ok=True)


def _canonical_resolve(path: Path, *, strict: bool = False) -> Path:
    resolved = Path(path).resolve(strict=strict)
    if os.name == "nt":
        text = str(resolved)
        if text.startswith("\\\\?\\UNC\\"):
            return Path("\\\\" + text[8:])
        if text.startswith("\\\\?\\"):
            return Path(text[4:])
    return resolved


def _contain_root(root: Path, target: Path, kind: str) -> Path:
    root_res = _canonical_resolve(Path(root), strict=False)
    fm_res = _canonical_resolve(Path(root) / ".fault-matrix", strict=False)
    if not fm_res.is_relative_to(root_res):
        raise InputError(f"{kind} path resolves outside project folder: {fm_res}")
    resolved = _canonical_resolve(target, strict=False)
    if not resolved.is_relative_to(fm_res):
        raise InputError(f"{kind} path resolves outside .fault-matrix: {resolved}")
    return resolved


def write_task(root: Path, spec: RunSpec) -> Path | None:
    """Write the row once per digest; never replaces a file another agent may hold open."""
    if spec.task is None:
        return None
    path = task_path(root, spec)
    _contain_root(root, path, "task")
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(spec.task, sort_keys=True, ensure_ascii=False)
    _write_once(path, text)
    return path


def build_argv(command: list[str], spec: RunSpec, out: Path, task: Path | None = None) -> list[str]:
    values = {**spec.options, "scenario": spec.scenario, "seed": str(spec.seed), "out": str(out)}
    if task is not None:
        values["task"] = str(task)
    return [PLACEHOLDER_RE.sub(lambda m: values.get(m.group(1), m.group(0)), element) for element in command]


def check_paths(root: Path, specs: list[RunSpec]) -> None:
    for spec in specs:
        for kind, path in (("output", out_path(root, spec)), ("task", task_path(root, spec))):
            _contain_root(root, path, kind)
            absolute = path.absolute()
            if len(str(absolute)) > _MAX_PATH:
                raise InputError(
                    f"{kind} path is {len(str(absolute))} characters (limit {_MAX_PATH}): "
                    f"{absolute}; move the project to a shorter path"
                )


def load_trace_cost(out: Path) -> tuple[bool, float | None]:
    if not out.is_file() or out.stat().st_size == 0:
        return False, None
    try:
        traces = faultgate.formats.load(out)
    except Exception:
        return False, None
    if not traces:
        return False, None
    costs = [t.cost_usd for t in traces if t.cost_usd is not None]
    return True, float(sum(costs)) if costs else None


def _write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    # Windows raises PermissionError while a reader has the target open; retry briefly.
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 4:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.05 * (attempt + 1))


def write_trace_index(
    results_path: Path,
    results: Any,
    run_key: str,
    task_row: Callable[[str], dict[str, Any] | None],
    expected_row: Callable[[str], Any] | None = None,
    *,
    results_sha256: str,
) -> Path:
    """Write the trace index beside results.json: one exact path per stored record.

    The index carries the SHA-256 of the exact results bytes it belongs to, so a served
    results file never uses another run's index. Paths are relative to results.json's
    folder, so a served results file reads only the answers it was written with.
    """
    results_path = Path(results_path)
    base = results_path.parent
    root = base.parent
    base_res = _canonical_resolve(base, strict=False)
    if not base_res.is_relative_to(_canonical_resolve(root, strict=False)):
        raise InputError(f"results folder resolves outside project folder: {base}")
    entries = []
    for record in results.records:
        task = task_row(record.scenario)
        spec = RunSpec(
            record.config_id,
            {},
            record.scenario,
            record.seed,
            task=task,
            command_hash=run_key,
        )
        trace = out_path(root, spec)
        task_file = task_path(root, spec) if task is not None else None
        entry = {
            "config": record.config_id,
            "scenario": record.scenario,
            "seed": record.seed,
            "trace": trace.relative_to(base).as_posix(),
            "task": (
                task_file.relative_to(base).as_posix() if task_file is not None else None
            ),
        }
        if expected_row is not None:
            entry["expected"] = expected_row(record.scenario)
        entries.append(entry)
    path = base / "trace-index.json"
    if not _canonical_resolve(path, strict=False).is_relative_to(base_res):
        raise InputError(f"trace-index path resolves outside .fault-matrix: {path}")
    data = {"results_sha256": results_sha256, "records": entries}
    _write_atomic(path, json.dumps(data, indent=2, sort_keys=True))
    return path


def _error_cache(out: Path) -> Path:
    return out.with_suffix(".error.json")


def _write_error(out: Path, error: str) -> None:
    _write_atomic(_error_cache(out), json.dumps({"error": error}))


def cached_error(out: Path) -> str | None:
    """The cached error class for this run's out path, or None (mirrors run_all's rule)."""
    try:
        data = json.loads(_error_cache(out).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and len(data) == 1 and data.get("error") in ERROR_CLASSES:
        return data["error"]
    return None


def _read_stderr(pipe, holder: dict[str, bytes]) -> None:
    """Blocking reads; republish the tail after every chunk so the main thread can take it anytime."""
    try:
        while True:
            chunk = pipe.read1(65536)
            if not chunk:
                break
            holder["tail"] = (holder["tail"] + chunk)[-_STDERR_TAIL:]
    except (OSError, ValueError):
        pass
    finally:
        try:
            pipe.close()
        except OSError:
            pass


def _run_processes(proc: subprocess.Popen, out: Path, start_wall: float) -> list[psutil.Process]:
    procs: dict[int, psutil.Process] = {}
    try:
        parent = psutil.Process(proc.pid)
        procs[proc.pid] = parent
        for child in parent.children(recursive=True):
            procs[child.pid] = child
    except psutil.Error:
        pass
    snap = list(psutil.process_iter(["pid", "ppid", "create_time"]))
    info = {p.info["pid"]: p.info for p in snap}

    def in_run(pid: int) -> bool:
        seen: set[int] = set()
        cur = info.get(pid)
        while cur is not None and cur["pid"] not in seen:
            seen.add(cur["pid"])
            if cur["ppid"] == proc.pid:
                return True
            cur = info.get(cur["ppid"])
        return False

    marker = str(out)
    for p in snap:
        if p.pid in procs:
            continue
        created = p.info["create_time"]
        if not created or created < start_wall - 1:
            continue
        if in_run(p.pid):
            procs[p.pid] = p
            continue
        # A dead middle parent cannot be walked: its child carries this run's FM_OUT.
        try:
            if p.environ().get("FM_OUT") == marker:
                procs[p.pid] = p
        except psutil.Error:
            pass
    return list(procs.values())


def _kill_tree(proc: subprocess.Popen, out: Path, start_wall: float) -> None:
    # Fallback when no job could be used: kill the ppid tree plus anything that carries this run's FM_OUT.
    procs = _run_processes(proc, out, start_wall)
    for p in procs:
        try:
            p.terminate()
        except psutil.Error:
            pass
    alive = psutil.wait_procs(procs, timeout=5)[1]
    for p in alive:
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(alive, timeout=5)


def run_one(
    command: list[str],
    spec: RunSpec,
    root: Path,
    timeout_s: float,
    cancel_event: threading.Event | None = None,
) -> RunResult:
    if cancel_event is not None and cancel_event.is_set():
        return RunResult(spec, "CANCELLED", 0.0, None, False)
    out = out_path(root, spec)
    _contain_root(root, out, "output")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    _error_cache(out).unlink(missing_ok=True)
    err_log = out.with_suffix(".stderr.txt")
    err_log.unlink(missing_ok=True)
    task = write_task(root, spec)
    env = dict(os.environ)
    for name, value in spec.options.items():
        env[f"FM_{name.upper()}"] = value
    env["FM_SCENARIO"] = spec.scenario
    env["FM_SEED"] = str(spec.seed)
    env["FM_OUT"] = str(out)
    winjob = _winjob()
    job = _create_job(winjob)
    try:
        start_wall = time.time()
        t0 = time.perf_counter()
        try:
            proc = subprocess.Popen(
                build_argv(command, spec, out, task),
                shell=False,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                env=env,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0,
            )
        except OSError as exc:
            _write_atomic(err_log, str(exc))
            _write_error(out, "NON_ZERO_EXIT")
            return RunResult(spec, "NON_ZERO_EXIT", time.perf_counter() - t0, None, False)
        if job is not None:
            try:
                assigned = winjob.assign(job, proc.pid)
            except OSError as exc:
                _job_warning(
                    f"Windows Job Object not assigned ({exc}); "
                    "runs fall back to psutil and may leave processes behind"
                )
                assigned = False
            if not assigned:
                winjob.close(job)
                job = None
        holder: dict[str, bytes] = {"tail": b""}
        reader = threading.Thread(target=_read_stderr, args=(proc.stderr, holder), daemon=True)
        reader.start()
        error = None
        cancelled = False
        if cancel_event is None:
            try:
                proc.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                error = "TIMEOUT"
        else:
            deadline = time.perf_counter() + timeout_s
            while True:
                if cancel_event.is_set():
                    cancelled = True
                    error = "CANCELLED"
                    break
                remaining = deadline - time.perf_counter()
                if remaining <= 0:
                    error = "TIMEOUT"
                    break
                try:
                    proc.wait(timeout=min(0.1, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
        if error in ("TIMEOUT", "CANCELLED"):
            if job is not None:
                try:
                    winjob.terminate(job)
                except OSError:
                    _kill_tree(proc, out, start_wall)
            else:
                _kill_tree(proc, out, start_wall)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
        # A leftover holding the pipe unblocks when the job closes below.
        reader.join(2)
        tail = holder["tail"]
        if tail and not cancelled:
            _write_atomic(err_log, tail.decode("utf-8", errors="replace"))
        duration = time.perf_counter() - t0
        cost = None
        if cancelled:
            out.unlink(missing_ok=True)
            return RunResult(spec, "CANCELLED", duration, None, False)
        if error is None:
            if proc.returncode != 0:
                error = "NON_ZERO_EXIT"
            else:
                ok, cost = load_trace_cost(out)
                if not ok:
                    error = "NO_TRACE" if not out.is_file() or out.stat().st_size == 0 else "BAD_TRACE"
        if error is not None:
            out.unlink(missing_ok=True)
            _write_error(out, error)
        return RunResult(spec, error, duration, cost, False)
    finally:
        if job is not None:
            winjob.close(job)



@dataclass
class BatchReport:
    results: list[RunResult]
    started: int
    spent_usd: float  # includes cost of cached runs
    stopped: str | None


def run_all(
    command: list[str],
    specs: list[RunSpec],
    root: Path,
    limits: Limits,
    warn: Callable[[str], None],
    *,
    executor: Any = None,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> BatchReport:
    """Run every spec that has no cached outcome.

    ``executor`` (an object with ``run_batch(specs, limits, cancel_event=...)``) replaces the per-spec subprocess
    for a batch; the cache, the cost stop and the counting stay here.

    TIMEOUT and NON_ZERO_EXIT are retried on every resume; to retry a NO_TRACE or BAD_TRACE
    run, delete its folder under .fault-matrix\\runs.
    """
    global _warn
    _warn = warn
    if executor is None and shutil.which(command[0]) is None:
        raise InputError(f"command not found on PATH: {command[0]!r}")
    # A new frozen spec per run: the caller's spec (and every earlier result that keeps it)
    # stays bound to its own cache path.
    key = command_hash(command, executor)
    specs = [replace(spec, command_hash=key) for spec in specs]
    check_paths(root, specs)
    results: list[RunResult | None] = [None] * len(specs)
    pending: list[int] = []
    spent = 0.0
    known = 0
    started = 0
    warned = False

    def warn_unknown(cost: float | None) -> None:
        nonlocal warned
        if cost is None and not warned:
            warn("cost is unknown for some runs; counted as 0")
            warned = True

    def emit(result: RunResult) -> None:
        if on_progress is None:
            return
        on_progress(
            {
                "kind": "run_done",
                "config_id": result.spec.config_id,
                "scenario": result.spec.scenario,
                "seed": result.spec.seed,
                "cached": result.cached,
                "error": result.error,
                "cost_usd": result.cost_usd,
                "spent_usd": spent,
            }
        )

    for i, spec in enumerate(specs):
        out = out_path(root, spec)
        ok, cost = load_trace_cost(out)
        if ok:
            res = RunResult(spec, None, 0.0, cost, True)
            results[i] = res
            spent += cost or 0.0
            known += 1
            warn_unknown(cost)
            emit(res)
        elif (
            (cached := cached_error(out)) is not None
            and cached not in RETRYABLE_ERRORS
        ):
            res = RunResult(spec, cached, 0.0, None, True)
            results[i] = res
            known += 1
            emit(res)
        else:
            pending.append(i)

    stopped = None
    with ThreadPoolExecutor(max_workers=limits.parallel) as pool:
        for start in range(0, len(pending), limits.parallel):
            if cancel_event is not None and cancel_event.is_set():
                stopped = "cancelled"
                break
            batch = pending[start : start + limits.parallel]
            if limits.max_runs is not None and started + len(batch) > limits.max_runs:
                stopped = "max_runs"
                break
            if limits.max_cost_usd is not None and known:
                mean = spent / known
                if spent + mean * len(batch) > limits.max_cost_usd:
                    stopped = "max_cost_usd"
                    break
            if executor is None:
                future_to_idx = {
                    pool.submit(run_one, command, specs[i], root, limits.timeout_s, cancel_event): i
                    for i in batch
                }
                batch_results: dict[int, RunResult] = {}
                for future in as_completed(future_to_idx):
                    idx = future_to_idx[future]
                    res = future.result()
                    batch_results[idx] = res
                    if res.error != "CANCELLED":
                        results[idx] = res
                        started += 1
                        spent += res.cost_usd or 0.0
                        known += 1
                        if res.error is None:
                            warn_unknown(res.cost_usd)
                        emit(res)
                if cancel_event is not None and cancel_event.is_set():
                    stopped = "cancelled"
                    break
            else:
                # The executor writes traces directly: drop the stale answer here,
                # before it starts, as run_one does.
                for i in batch:
                    out = out_path(root, specs[i])
                    out.unlink(missing_ok=True)
                    _error_cache(out).unlink(missing_ok=True)
                    write_task(root, specs[i])
                produced = executor.run_batch(
                    [specs[i] for i in batch], limits, cancel_event=cancel_event
                )
                by_key = {
                    (r.spec.config_id, r.spec.scenario, r.spec.seed): r for r in produced
                }
                produced = [
                    by_key.get(
                        (specs[i].config_id, specs[i].scenario, specs[i].seed),
                        RunResult(specs[i], "NO_TRACE", 0.0, None, False),
                    )
                    for i in batch
                ]
                for i, result in zip(batch, produced):
                    if result.error == "CANCELLED":
                        continue
                    results[i] = result
                    started += 1
                    spent += result.cost_usd or 0.0
                    known += 1
                    if result.error is None:
                        warn_unknown(result.cost_usd)
                    emit(result)
                if cancel_event is not None and cancel_event.is_set():
                    stopped = "cancelled"
                    break

    return BatchReport([r for r in results if r is not None], started, spent, stopped)
