"""Tests for Fault-Matrix snapshot loading and safe reload (Task L)."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from fault_matrix.results import (
    Counts,
    Inputs,
    InputError,
    Recommendation,
    Results,
    write_results,
)
from fault_matrix.server import loading
from fault_matrix.server.loading import SnapshotStore, load_snapshot

OLDER_VERSION_MESSAGE = (
    "results.json is from an older version: run fault-matrix run again "
    "(cached runs are reused)"
)


def _results(seed: int = 42, warning: str | None = None) -> Results:
    """Build a minimal but complete schema_version 3 results document."""
    return Results(
        schema_version=3,
        inputs=Inputs(
            sha256={
                "matrix": "a" * 64,
                "demand": "b" * 64,
                "scenarios": "c" * 64,
                "policy": "d" * 64,
            },
            demand={"volume_per_month": 50000},
            weights={"sc-1": 1.0},
            race=["sc-1"],
            held_out=["h-1"],
            seed=seed,
            faultgate_version="0.5.0",
            fault_matrix_version="0.1.0",
            created_utc="2026-11-14T12:00:00Z",
        ),
        counts=Counts(
            combinations=1,
            removed_by_fact_must=0,
            removed_by_exclude=0,
            configurations=1,
            incompatible_smoke=0,
            race_scenarios=1,
            held_out_scenarios=1,
            runs_race=1,
            runs_confirm=1,
            runs_started=2,
            runs_cached=0,
        ),
        outcome="RECOMMEND",
        recommendation=Recommendation(config_id="cfg-1", options={"model": "m1"}),
        warnings=[warning] if warning else [],
    )


def _write(path: Path, **kwargs) -> None:
    write_results(path, _results(**kwargs))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _replace_with(path: Path, **kwargs) -> None:
    """Write a fresh valid file elsewhere, then atomically replace path with it."""
    other = path.with_name("next-results.json")
    _write(other, **kwargs)
    os.replace(other, path)


def _count_reads(
    monkeypatch: pytest.MonkeyPatch, path: Path, delay: float = 0.0
) -> dict[str, int]:
    """Count full-file opens of path; delay models a 50 MB read holding the lock."""
    real_open = loading._open
    calls = {"n": 0}

    def counting_open(file, *args, **kwargs):
        if Path(file) == path:
            calls["n"] += 1
            if delay:
                time.sleep(delay)
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(loading, "_open", counting_open)
    return calls


def test_load_ok_and_sha256(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    _write(path)
    stat = path.stat()
    expected_utc = datetime.fromtimestamp(
        stat.st_mtime_ns // 1_000_000_000, tz=timezone.utc
    ).strftime("%Y-%m-%dT%H:%M:%S.")
    expected_utc += f"{(stat.st_mtime_ns // 1000) % 1_000_000:06d}Z"

    snapshot = load_snapshot(path)

    assert snapshot.results.inputs.seed == 42
    assert snapshot.sha256 == _sha(path)
    assert snapshot.size == stat.st_size
    assert snapshot.mtime_ns == stat.st_mtime_ns
    assert snapshot.modified_utc == expected_utc


def test_load_invalid_json_raises_input_error(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    path.write_text("{", encoding="utf-8")

    with pytest.raises(InputError):
        load_snapshot(path)


def test_load_v2_raises_older_version_message(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    path.write_text(json.dumps({"schema_version": 2}), encoding="utf-8")

    with pytest.raises(InputError) as excinfo:
        load_snapshot(path)
    assert str(excinfo.value) == OLDER_VERSION_MESSAGE


def test_replace_new_valid_file_is_picked_up(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    _write(path)
    store = SnapshotStore(path, load_snapshot(path))
    first = store.current()

    _replace_with(path, seed=7)
    second = store.current()

    assert second.sha256 == _sha(path)
    assert second.sha256 != first.sha256
    assert second.results.inputs.seed == 7
    assert store.warning is None


def test_replace_invalid_json_keeps_last_good_and_warns(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    _write(path)
    store = SnapshotStore(path, load_snapshot(path))
    first = store.current()

    path.write_text("{not json", encoding="utf-8")
    second = store.current()

    assert second == first
    assert second.results.inputs.seed == 42
    assert store.warning is not None
    assert str(tmp_path) not in store.warning
    assert path.name not in store.warning


def test_next_valid_replace_clears_warning(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    _write(path)
    store = SnapshotStore(path, load_snapshot(path))

    path.write_text("{not json", encoding="utf-8")
    assert store.current().results.inputs.seed == 42
    assert store.warning is not None

    _replace_with(path, seed=9)
    fresh = store.current()

    assert fresh.sha256 == _sha(path)
    assert fresh.results.inputs.seed == 9
    assert store.warning is None


def test_permission_error_on_first_two_opens_retries(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    _write(path)
    store = SnapshotStore(path, load_snapshot(path))
    _replace_with(path, seed=3)
    expected = _sha(path)

    real_open = loading._open
    calls = {"n": 0}

    def flaky_open(file, *args, **kwargs):
        if Path(file) == path:
            calls["n"] += 1
            if calls["n"] <= 2:
                raise PermissionError(13, "denied")
        return real_open(file, *args, **kwargs)

    loading._open = flaky_open
    try:
        snapshot = store.current()
    finally:
        loading._open = real_open

    assert calls["n"] == 3
    assert snapshot.sha256 == expected
    assert store.warning is None


def test_permission_error_always_keeps_old_snapshot_quickly(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    _write(path)
    first = load_snapshot(path)
    store = SnapshotStore(path, first)
    _replace_with(path, seed=4)

    real_open = loading._open

    def denied_open(file, *args, **kwargs):
        if Path(file) == path:
            raise PermissionError(13, "denied")
        return real_open(file, *args, **kwargs)

    loading._open = denied_open
    started = time.monotonic()
    try:
        snapshot = store.current()
    finally:
        loading._open = real_open
    elapsed = time.monotonic() - started

    assert snapshot == first
    assert store.warning is not None
    assert elapsed < 1.5
    assert str(tmp_path) not in store.warning


def test_failed_reload_is_not_retried_until_the_file_changes(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    _write(path)
    store = SnapshotStore(path, load_snapshot(path))
    _replace_with(path, seed=5)

    real_open = loading._open
    calls = {"n": 0}

    def denied_open(file, *args, **kwargs):
        if Path(file) == path:
            calls["n"] += 1
            raise PermissionError(13, "denied")
        return real_open(file, *args, **kwargs)

    loading._open = denied_open
    started = time.monotonic()
    try:
        snapshots = [store.current() for _ in range(10)]
    finally:
        loading._open = real_open
    elapsed = time.monotonic() - started

    # One failed reload (1 try + 3 retries) is remembered; the other 9 calls
    # return the last good snapshot without opening the file or sleeping.
    assert calls["n"] == 4
    assert elapsed < 1.5
    assert all(snapshot.results.inputs.seed == 42 for snapshot in snapshots)
    assert store.warning is not None


def test_invalid_file_is_parsed_once_across_many_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "results.json"
    _write(path)
    store = SnapshotStore(path, load_snapshot(path))

    path.write_text("{not json", encoding="utf-8")

    real_parse = loading.parse_results
    calls = {"n": 0}

    def counting_parse(data, name):
        calls["n"] += 1
        return real_parse(data, name)

    monkeypatch.setattr(loading, "parse_results", counting_parse)
    snapshots = [store.current() for _ in range(10)]

    assert calls["n"] == 1
    assert all(snapshot.results.inputs.seed == 42 for snapshot in snapshots)
    assert store.warning is not None


def test_new_identity_after_failure_reloads_and_clears_warning(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    _write(path)
    store = SnapshotStore(path, load_snapshot(path))
    _replace_with(path, seed=6)

    real_open = loading._open

    def denied_open(file, *args, **kwargs):
        if Path(file) == path:
            raise PermissionError(13, "denied")
        return real_open(file, *args, **kwargs)

    loading._open = denied_open
    try:
        assert store.current().results.inputs.seed == 42
    finally:
        loading._open = real_open
    assert store.warning is not None

    _replace_with(path, seed=8)
    fresh = store.current()

    assert fresh.sha256 == _sha(path)
    assert fresh.results.inputs.seed == 8
    assert store.warning is None


def test_concurrent_current_during_replace_is_consistent(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    _write(path)
    seed_a = 42
    sha_a = _sha(path)

    other = tmp_path / "next-results.json"
    _write(other, seed=77)
    sha_b = _sha(other)

    store = SnapshotStore(path, load_snapshot(path))
    barrier = threading.Barrier(21)
    seen: list[tuple[str, int]] = []
    lock = threading.Lock()
    stop = threading.Event()

    def worker() -> None:
        barrier.wait()
        while not stop.is_set():
            snapshot = store.current()
            with lock:
                seen.append((snapshot.sha256, snapshot.results.inputs.seed))

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for thread in threads:
        thread.start()
    barrier.wait()
    # Windows blocks the replace while a reader has the file open, so retry
    # briefly the way a writer would.
    deadline = time.monotonic() + 5.0
    while True:
        try:
            os.replace(other, path)
            break
        except PermissionError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.005)
    time.sleep(0.05)
    stop.set()
    for thread in threads:
        thread.join()

    allowed = {(sha_a, seed_a), (sha_b, 77)}
    assert set(seen) <= allowed
    assert (sha_b, 77) in set(seen)
    assert len(seen) >= 20


def test_replace_right_after_load_snapshot_has_no_handle_held(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    _write(path)
    load_snapshot(path)

    _replace_with(path, seed=11)

    assert load_snapshot(path).results.inputs.seed == 11


def test_replaced_file_with_same_size_and_mtime_is_reloaded(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    _write(path)
    old = path.stat()
    store = SnapshotStore(path, load_snapshot(path))

    other = tmp_path / "next-results.json"
    _write(other, seed=77)
    assert other.stat().st_size == old.st_size
    # Same timestamp tick as the loaded file: (mtime_ns, size) alone cannot tell
    # the two files apart, which is what made this order flaky in M4a.
    os.utime(other, ns=(old.st_atime_ns, old.st_mtime_ns))
    os.replace(other, path)

    replaced = path.stat()
    assert replaced.st_size == old.st_size
    assert replaced.st_mtime_ns == old.st_mtime_ns

    second = store.current()

    assert second.results.inputs.seed == 77
    assert second.sha256 == _sha(path)
    assert store.warning is None


def test_in_place_rewrite_with_same_size_and_mtime_is_reloaded(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    _write(path)
    old = path.stat()
    store = SnapshotStore(path, load_snapshot(path))

    other = tmp_path / "next-results.json"
    _write(other, seed=77)
    new_bytes = other.read_bytes()
    assert len(new_bytes) == old.st_size

    with open(path, "r+b") as handle:
        handle.truncate()
        handle.write(new_bytes)
    os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))

    rewritten = path.stat()
    assert rewritten.st_ino == old.st_ino
    assert rewritten.st_size == old.st_size
    assert rewritten.st_mtime_ns == old.st_mtime_ns

    second = store.current()

    assert second.results.inputs.seed == 77
    assert second.sha256 == _sha(path)
    assert store.warning is None


def test_unchanged_file_is_not_read_again_once_identity_is_trusted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "results.json"
    _write(path)
    store = SnapshotStore(path, load_snapshot(path))
    # The margin is the only wait between load and trust; zero it instead of
    # sleeping 2 s for real.
    monkeypatch.setattr(loading, "_IDENTITY_MARGIN_S", 0.0)

    real_open = loading._open
    calls = {"n": 0}

    def counting_open(file, *args, **kwargs):
        if Path(file) == path:
            calls["n"] += 1
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(loading, "_open", counting_open)
    snapshots = [store.current() for _ in range(5)]

    assert calls["n"] == 0
    assert all(snapshot.results.inputs.seed == 42 for snapshot in snapshots)


def test_cold_file_is_trusted_by_stat_and_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "results.json"
    _write(path)
    # Written an hour ago: its timestamp cannot have been repeated by a write
    # that happened around the load, so the stat identity is enough.
    old = time.time_ns() - 3_600 * 1_000_000_000
    os.utime(path, ns=(old, old))
    store = SnapshotStore(path, load_snapshot(path))
    reads = _count_reads(monkeypatch, path)

    snapshots = [store.current() for _ in range(5)]

    assert reads["n"] == 0
    assert all(snapshot.results.inputs.seed == 42 for snapshot in snapshots)


def test_hot_file_is_read_inside_the_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "results.json"
    _write(path)
    store = SnapshotStore(path, load_snapshot(path))
    reads = _count_reads(monkeypatch, path)

    snapshots = [store.current() for _ in range(5)]

    assert reads["n"] == 5
    assert all(snapshot.results.inputs.seed == 42 for snapshot in snapshots)


def test_future_mtime_is_hot_but_the_window_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "results.json"
    _write(path)
    future = time.time_ns() + 3_600 * 1_000_000_000
    os.utime(path, ns=(future, future))
    clock = {"now": 1_000.0}
    monkeypatch.setattr(loading, "_monotonic", lambda: clock["now"])
    store = SnapshotStore(path, load_snapshot(path))
    reads = _count_reads(monkeypatch, path)

    store.current()
    assert reads["n"] == 1  # a future mtime still counts as hot

    clock["now"] += loading._IDENTITY_MARGIN_S
    store.current()
    assert reads["n"] == 1  # and the window still closes after the margin


def test_burst_inside_the_window_reads_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "results.json"
    _write(path)
    store = SnapshotStore(path, load_snapshot(path))
    # A 50 MB read takes long enough for the whole burst to queue behind it.
    reads = _count_reads(monkeypatch, path, delay=0.2)
    barrier = threading.Barrier(8)
    seen: list[int] = []
    lock = threading.Lock()

    def worker() -> None:
        barrier.wait()
        snapshot = store.current()
        with lock:
            seen.append(snapshot.results.inputs.seed)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert reads["n"] == 1
    assert seen == [42] * 8


def test_waiters_after_a_replace_do_not_read_the_whole_file_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "results.json"
    _write(path)
    old = path.stat()
    store = SnapshotStore(path, load_snapshot(path))

    other = tmp_path / "next-results.json"
    _write(other, seed=77)
    os.utime(other, ns=(old.st_atime_ns, old.st_mtime_ns))
    os.replace(other, path)
    replaced = path.stat()
    assert (replaced.st_size, replaced.st_mtime_ns) == (old.st_size, old.st_mtime_ns)

    reads = _count_reads(monkeypatch, path, delay=0.2)
    barrier = threading.Barrier(8)
    seen: list[tuple[int, str]] = []
    lock = threading.Lock()

    def worker() -> None:
        barrier.wait()
        snapshot = store.current()
        with lock:
            seen.append((snapshot.results.inputs.seed, snapshot.sha256))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    # One read reloads the new file; at most one more is a content check by a
    # thread that only arrived after that reload. Never one read per waiter.
    assert reads["n"] <= 2
    assert set(seen) == {(77, _sha(path))}
    assert len(seen) == 8
