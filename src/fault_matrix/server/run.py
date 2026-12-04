"""`fault-matrix serve` and `fault-matrix export-openapi` (M4a Task G)."""

from __future__ import annotations

import errno
import json
import logging
import os
from pathlib import Path
import secrets
import signal
import socket
import sys
import threading
import webbrowser

from fault_matrix.config import canonical_path
from fault_matrix.schemas import InputError
from fault_matrix.server import security, workspace as ws_mod
from fault_matrix.server.api import asgi_app, build_app
from fault_matrix.server.loading import SnapshotStore, load_snapshot

LOGGER = "fault_matrix.serve"
# `run` writes results.json into <input folder>/.fault-matrix, so serving from that
# folder needs no argument; the faultmatrix.yaml form compiles to the same folder.
DEFAULT_RESULTS = Path(".fault-matrix") / "results.json"
# Addresses that listen on every interface; they need --allow-network.
WILDCARD_HOSTS = ("0.0.0.0", "::")


def _error(message: str) -> int:
    print(f"error: {message}", file=sys.stderr, flush=True)
    return 2


def _interrupt(signum: int, frame) -> None:
    """Ctrl+Break after uvicorn restores handlers: stop like Ctrl+C, exit 0."""
    raise KeyboardInterrupt


def _log_config(log_file: Path) -> dict:
    """Uvicorn and server logs to serve.log; nothing to the console, no access log."""
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}
        },
        "handlers": {
            "file": {
                "class": "logging.FileHandler",
                "filename": str(log_file),
                "mode": "a",
                "encoding": "utf-8",
                "formatter": "plain",
            }
        },
        "loggers": {
            "uvicorn": {"handlers": ["file"], "level": "INFO", "propagate": False},
            "uvicorn.error": {
                "handlers": ["file"],
                "level": "INFO",
                "propagate": False,
            },
            "uvicorn.access": {"handlers": [], "level": "INFO", "propagate": False},
            "fault_matrix": {"handlers": ["file"], "level": "INFO", "propagate": False},
            "fault_matrix.serve": {
                "handlers": ["file"],
                "level": "INFO",
                "propagate": False,
            },
        },
    }


def _infer_workspace_root(results: Path) -> Path:
    resolved = canonical_path(results, strict=False)
    if resolved.parent.name == "history" and resolved.parent.parent.name == ".fault-matrix":
        return resolved.parent.parent.parent
    if resolved.parent.name == ".fault-matrix":
        return resolved.parent.parent
    return resolved.parent


def serve(
    results: Path | None,
    port: int,
    open_browser: bool,
    host: str = "127.0.0.1",
    allow_network: bool = False,
    workspace: Path | None = None,
) -> int:
    """Bind host:port ourselves, then hand the socket to uvicorn."""
    sock: socket.socket | None = None
    previous = None
    try:
        main_thread = threading.current_thread() is threading.main_thread()
        if sys.platform == "win32" and main_thread:
            # Ctrl+Break during start-up (load, bind, before the loop runs) must stop
            # cleanly too; uvicorn restores this handler and re-raises SIGBREAK after
            # a graceful stop, so without it Windows would kill us non-zero.
            previous = signal.signal(signal.SIGBREAK, _interrupt)

        if not 1 <= port <= 65535:
            return _error("--port must be between 1 and 65535")

        host = host.strip() or "127.0.0.1"
        network = not security.is_loopback(host)
        if host in WILDCARD_HOSTS and not allow_network:
            return _error(
                f"--host {host} listens on every network interface; "
                "add --allow-network to accept that"
            )

        workspace_root: Path
        if workspace is not None:
            ws_input = Path(workspace)
            if not ws_input.is_dir():
                return _error(f"workspace is not a directory: {workspace}")
            workspace_root = canonical_path(ws_input, strict=True)
        else:
            workspace_root = canonical_path(Path.cwd(), strict=False)

        if results is not None:
            results_path = canonical_path(Path(results), strict=False)
            try:
                first = load_snapshot(results_path)
            except InputError as exc:
                return _error(str(exc))
            except OSError as exc:
                return _error(f"{results_path.name}: cannot read file: {exc.strerror or exc}")
            store = SnapshotStore(results_path, first)
            log_path = results_path.parent / "serve.log"
            if workspace is None:
                workspace_root = _infer_workspace_root(results_path)
        elif workspace is None:
            results_path = DEFAULT_RESULTS
            if not results_path.is_file():
                return _error(
                    f"no {results_path.as_posix()}: give the results path, "
                    "or run `fault-matrix run` first"
                )
            results_path = canonical_path(results_path, strict=True)
            try:
                first = load_snapshot(results_path)
            except InputError as exc:
                return _error(str(exc))
            except OSError as exc:
                return _error(f"{results_path.name}: cannot read file: {exc.strerror or exc}")
            store = SnapshotStore(results_path, first)
            log_path = results_path.parent / "serve.log"
        else:
            newest = ws_mod.newest_valid_run(workspace_root)
            if newest is not None:
                try:
                    first = load_snapshot(newest.path)
                except InputError as exc:
                    return _error(str(exc))
                except OSError as exc:
                    return _error(f"{newest.path.name}: cannot read file: {exc.strerror or exc}")
                store = SnapshotStore(newest.path, first)
                log_path = newest.path.parent / "serve.log"
            else:
                store = SnapshotStore(None, None)
                fm_dir = canonical_path(workspace_root / ".fault-matrix", strict=False)
                if not fm_dir.is_relative_to(workspace_root):
                    return _error(f".fault-matrix resolves outside workspace: {fm_dir}")
                try:
                    fm_dir.mkdir(parents=True, exist_ok=True)
                except OSError as exc:
                    return _error(f"cannot create .fault-matrix: {exc.strerror or exc}")
                log_path = fm_dir / "serve.log"

        token = secrets.token_urlsafe(32)
        url = f"http://{host}:{port}/?token={token}"

        import uvicorn

        try:
            # uvicorn.Config configures logging (and so opens serve.log) here, before
            # the URL below is printed: a token is never printed for a dead server.
            config = uvicorn.Config(
                app=asgi_app(
                    store,
                    token,
                    port,
                    logging.getLogger(LOGGER),
                    host,
                    workspace_root=workspace_root,
                ),
                log_level="warning",
                access_log=False,
                workers=1,
                reload=False,
                lifespan="off",
                log_config=_log_config(log_path),
            )
        except (OSError, ValueError):
            return _error("cannot write serve.log next to results.json")

        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            if os.name == "nt":
                # Never SO_REUSEADDR on Windows: it lets another process take the port.
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind((host, port))
            sock.listen(64)
        except OSError as exc:
            busy = getattr(exc, "winerror", None) == 10048 or exc.errno == errno.EADDRINUSE
            return _error(
                f"port {port} is in use; choose another with --port"
                if busy
                else f"cannot listen on {host}:{port}"
            )

        # The socket already listens, so the browser's first request waits in the
        # backlog until uvicorn starts accepting.
        if network:
            print(
                f"warning: the dashboard on {host}:{port} is reachable from the "
                "network; anyone with the token URL can read the results",
                file=sys.stderr,
                flush=True,
            )
        print(url, flush=True)

        if open_browser and host not in WILDCARD_HOSTS:
            try:
                webbrowser.open(url)
            except Exception:
                # Never the URL here: it carries the session token.
                logging.getLogger(LOGGER).warning("could not open a browser")
        # Never uvicorn.run: it builds its own socket and exits 1 when the port is busy.
        uvicorn.Server(config).run(sockets=[sock])
        return 0
    except KeyboardInterrupt:
        return 0
    finally:
        if previous is not None:
            signal.signal(signal.SIGBREAK, previous)
        if sock is not None:
            sock.close()


def export_openapi(path: Path) -> int:
    """Write the OpenAPI contract without opening a socket or importing uvicorn."""
    path = Path(path)
    schema = build_app(None, "").openapi()
    data = (json.dumps(schema, sort_keys=True, indent=2) + "\n").encode("utf-8")
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        return _error(f"cannot write {path.name}: {exc.strerror or exc}")
    return 0


__all__ = ["export_openapi", "serve"]
