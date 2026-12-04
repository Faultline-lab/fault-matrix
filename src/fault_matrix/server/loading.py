"""Results snapshot loading and reload for the Fault-Matrix server.

A snapshot is the validated Results plus the bytes hash and file identity it was
read from, so the server can answer from an immutable value while the file on
disk is replaced by a later `fault-matrix run`.

Change detection uses every free identity field stat reports (file index,
ctime, mtime, size). That catches an atomic replace, whose file index changes.
An in-place rewrite keeps the file index, and this volume repeats st_mtime_ns
for writes only a few milliseconds apart, so a same-size rewrite can leave every
stat field equal. Therefore a load is trusted by stat right away only when it is
"cold": the file's mtime was more than _IDENTITY_MARGIN_S before the load, so a
later write must carry a newer mtime. A "hot" load — the file was written just
before it was read, or its mtime is in the future — opens a content window of
one margin after the load: until it closes the file is re-read and hashed and
only a matching sha256 serves the loaded snapshot. The window is timed from the
load with a monotonic clock (not from the file's mtime, which a writer can set),
so it always closes. Requests that wait on the load lock reuse the reload that
beat them, and a burst of content checks inside the window shares one read.

Known limits, documented rather than engineered around:
- A writer that rewrites the file in place with the same size AND restores the
  old timestamps more than the margin after the last load is not detected.
  fault-matrix itself always writes through an atomic replace, which is.
- The same applies to a file that failed to load and is repaired that way.
- On a volume that reports no file id (st_ino == 0) detection of a same-size,
  same-timestamp replace relies on the content window only.
"""

from __future__ import annotations

import hashlib
import os
from builtins import open as _open
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import threading
import time

from fault_matrix.results import Results, parse_results
from fault_matrix.schemas import InputError

_RETRIES = 3
_RETRY_DELAY_S = 0.25
_WARNING = "results file is invalid or unreadable; serving the last good snapshot"
# The filesystem timestamp tick here is ~15 ms, so two quick writes can share
# st_mtime_ns. 2 s is far above any observed tick: a file written that much
# earlier than its load cannot repeat its mtime in a later write.
_IDENTITY_MARGIN_S = 2.0
_monotonic = time.monotonic  # the clock the hot window is measured with


@dataclass(frozen=True)
class Snapshot:
    """One immutable validated read of results.json."""

    results: Results
    sha256: str
    mtime_ns: int
    size: int
    modified_utc: str
    ino: int
    ctime_ns: int

    @property
    def identity(self) -> tuple[int, int, int, int]:
        return (self.ino, self.ctime_ns, self.mtime_ns, self.size)


def _identity(stat: os.stat_result) -> tuple[int, int, int, int]:
    """File identity from stat fields that change on replace or write."""
    return (stat.st_ino, stat.st_ctime_ns, stat.st_mtime_ns, stat.st_size)


def _is_hot(snapshot: Snapshot, now_ns: int) -> bool:
    """True when the file was written too recently for its timestamp to be trusted.

    A mtime in the future counts as hot; the window is still timed from the
    load with a monotonic clock, so it closes anyway.
    """
    return now_ns - snapshot.mtime_ns <= _IDENTITY_MARGIN_S * 1_000_000_000


def _modified_utc(mtime_ns: int) -> str:
    seconds, nanos = divmod(mtime_ns, 1_000_000_000)
    stamp = datetime.fromtimestamp(seconds, tz=timezone.utc).replace(
        microsecond=nanos // 1000
    )
    return stamp.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _read_error(name: str, exc: Exception) -> InputError:
    msg = str(exc).replace("\r", " ").replace("\n", " ")
    return InputError(f"{name}: cannot read file: {msg}")


def _read_bytes(path: Path) -> bytes:
    """Read the whole file once, keeping PermissionError for the caller to retry."""
    try:
        with _open(path, "rb") as handle:
            return handle.read()
    except PermissionError:
        raise
    except OSError as exc:
        raise _read_error(path.name, exc)


def load_snapshot(path: Path) -> Snapshot:
    """Read, hash and validate results.json once.

    The stat is taken before the read: a file replaced during the read is
    noticed by the next SnapshotStore.current() call because its identity no
    longer matches the stored one.
    PermissionError is left to the caller so reloads can retry it.
    """
    path = Path(path)
    try:
        stat = path.stat()
    except PermissionError:
        raise
    except OSError as exc:
        raise _read_error(path.name, exc)

    data = _read_bytes(path)

    return Snapshot(
        results=parse_results(data, path.name),
        sha256=hashlib.sha256(data).hexdigest(),
        mtime_ns=stat.st_mtime_ns,
        size=stat.st_size,
        modified_utc=_modified_utc(stat.st_mtime_ns),
        ino=stat.st_ino,
        ctime_ns=stat.st_ctime_ns,
    )


class SnapshotStore:
    """Serve the current snapshot and reload it when the file identity changes.

    A cold load is trusted by stat; a hot one is content-checked until its
    window closes.
    """

    def __init__(self, path: Path | None = None, first: Snapshot | None = None):
        self._path: Path | None = Path(path) if path is not None else None
        self._current: Snapshot | None = first
        self._identity = first.identity if first is not None else None
        self._hot = _is_hot(first, time.time_ns()) if first is not None else False
        self._loaded_at = _monotonic()
        self._lock = threading.Lock()
        self._loads = 0
        self._check_lock = threading.Lock()
        self._checks = 0
        self._check_matched = False
        self._failed: tuple[int, int, int, int] | None = None
        self.warning: str | None = None

    @property
    def path(self) -> Path | None:
        return self._path

    @property
    def has_results(self) -> bool:
        return self._current is not None

    def select(self, path: Path, snapshot: Snapshot) -> None:
        """Atomically switch the active results file and snapshot."""
        with self._lock:
            self._path = Path(path)
            self._current = snapshot
            self._identity = snapshot.identity
            self._hot = _is_hot(snapshot, time.time_ns())
            self._loaded_at = _monotonic()
            self._loads += 1
            self._failed = None
            self.warning = None

    def _content_matches(self, checks: int) -> bool:
        """Reuse the check that finished while this call waited, else read and hash.

        One thread reads at a time, so a burst of requests inside the window
        costs one full read instead of one per request.
        """
        with self._check_lock:
            if self._checks != checks:
                return self._check_matched
            snapshot = self._current
            path = self._path
            if snapshot is None or path is None:
                matched = True
            else:
                try:
                    data = _read_bytes(path)
                except (OSError, InputError):
                    matched = False
                else:
                    matched = hashlib.sha256(data).hexdigest() == snapshot.sha256
            self._check_matched = matched
            self._checks += 1
            return matched

    def _still_current(self, checks: int) -> bool:
        """False only when a hot load's bytes no longer match, so a reload is due."""
        if not self._hot or _monotonic() - self._loaded_at >= _IDENTITY_MARGIN_S:
            return True
        return self._content_matches(checks)

    def current_or_none(self) -> Snapshot | None:
        """Return the current snapshot (reloading if needed), or None when empty."""
        path = self._path
        current = self._current
        if path is None or current is None:
            return None
        loads = self._loads
        checks = self._checks
        try:
            stat = os.stat(path)
        except OSError:
            self.warning = _WARNING
            return self._current

        identity = _identity(stat)
        if identity == self._identity and self._still_current(checks):
            return self._current
        if identity == self._failed:
            return self._current

        with self._lock:
            if self._loads != loads:
                return self._current
            path = self._path
            if path is None or self._current is None:
                return None
            if identity == self._identity and self._still_current(checks):
                return self._current
            if identity == self._failed:
                return self._current
            for attempt in range(_RETRIES + 1):
                try:
                    snapshot = load_snapshot(path)
                except PermissionError:
                    if attempt < _RETRIES:
                        time.sleep(_RETRY_DELAY_S)
                        continue
                    self._failed = identity
                    self.warning = _WARNING
                    return self._current
                except Exception:
                    self._failed = identity
                    self.warning = _WARNING
                    return self._current
                self._current = snapshot
                self._identity = snapshot.identity
                self._hot = _is_hot(snapshot, time.time_ns())
                self._loaded_at = _monotonic()
                self._loads += 1
                self._failed = None
                self.warning = None
                return snapshot
        return self._current

    def current(self) -> Snapshot:
        snap = self.current_or_none()
        if snap is None:
            raise RuntimeError("No active snapshot loaded.")
        return snap


__all__ = ["Snapshot", "SnapshotStore", "load_snapshot"]
