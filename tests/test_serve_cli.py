"""Task G: the serve and export-openapi commands, standard library only.

Serve is started as a real subprocess with its own process group so Ctrl+Break
can be sent the way Windows Terminal and cmd.exe do.
"""

from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time

from server_helpers import handmade_results, write_handmade
from typer.testing import CliRunner

from fault_matrix.cli import app

REPO_ROOT = Path(__file__).resolve().parents[1]
URL_RE = re.compile(r"^http://127\.0\.0\.1:(\d+)/\?token=([A-Za-z0-9_-]+)$")
OLD_VERSION = (
    "error: results.json is from an older version: run fault-matrix run again "
    "(cached runs are reused)"
)


def _env() -> dict[str, str]:
    env = os.environ.copy()
    src = str(REPO_ROOT / "src")
    env["PYTHONPATH"] = src + (";" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def _cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "fault_matrix.cli", *args],
        capture_output=True,
        text=True,
        env=_env(),
        cwd=REPO_ROOT,
        timeout=120,
    )


def _cli_in_process(*args: str) -> subprocess.CompletedProcess:
    """The same argv through typer's CliRunner: same exit code, stdout and stderr.

    Every case that uses this fails before uvicorn starts a server (bad argument,
    unreadable results, unwritable log, export), so no process state is what the test
    checks; the live-server tests below still spawn a real `serve`.
    """
    result = CliRunner().invoke(app, list(args))
    return subprocess.CompletedProcess(list(args), result.exit_code, result.stdout, result.stderr)


def _script(source: str) -> subprocess.Popen:
    """Run a python -c body in its own process group so Ctrl+Break reaches it."""
    return subprocess.Popen(
        [sys.executable, "-c", source],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=_env(),
        cwd=REPO_ROOT,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )


def _kill(proc: subprocess.Popen) -> None:
    """Last-resort cleanup: never leave a started subprocess behind."""
    try:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
    finally:
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None and not pipe.closed:
                pipe.close()


def _stop(proc: subprocess.Popen, timeout: float = 5) -> tuple[int, str, str]:
    """Wait for exit, then read the rest; kill it if it outlives the timeout."""
    try:
        code = proc.wait(timeout=timeout)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
        try:
            out = proc.stdout.read()
            err = proc.stderr.read()
        finally:
            proc.stdout.close()
            proc.stderr.close()
    return code, out, err


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _one_error_line(proc: subprocess.CompletedProcess) -> str:
    assert proc.stdout == "", proc.stdout
    lines = proc.stderr.splitlines()
    assert len(lines) == 1, lines
    return lines[0]


def _get(port: int, path: str, cookie: str | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    headers = {"Host": f"127.0.0.1:{port}"}
    if cookie is not None:
        headers["Cookie"] = f"fm_session={cookie}"
    try:
        conn.request("GET", path, headers=headers)
        reply = conn.getresponse()
        return reply.status, reply.getheaders(), reply.read()
    finally:
        conn.close()


def _port_free(port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


class Serving:
    """One `fault-matrix serve` subprocess in its own process group."""

    def __init__(self, results: Path, port: int) -> None:
        self.port = port
        self.proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "fault_matrix.cli",
                "serve",
                str(results),
                "--port",
                str(port),
                "--no-browser",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=_env(),
            cwd=REPO_ROOT,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )
        self.remaining = ""
        try:
            self.url = self.proc.stdout.readline().strip()
            match = URL_RE.match(self.url)
            assert match, f"bad URL line: {self.url!r}"
            assert int(match.group(1)) == port
            self.token = match.group(2)
        except BaseException:
            self.kill()
            raise

    def stop(self) -> float:
        """Ctrl+Break, then wait for exit 0 and measure how long the port stays busy."""
        os.kill(self.proc.pid, signal.CTRL_BREAK_EVENT)
        code, self.remaining, self.stderr = _stop(self.proc)
        assert code == 0, f"exit {code}; stderr: {self.stderr!r}"
        started = time.monotonic()
        while not _port_free(self.port):
            if time.monotonic() - started > 5:
                raise AssertionError(f"port {self.port} still busy 5 s after exit")
            time.sleep(0.05)
        return time.monotonic() - started

    def kill(self) -> None:
        _kill(self.proc)


# --------------------------------------------------------------------- errors


def test_missing_results_exits_2_with_one_line(tmp_path: Path):
    proc = _cli_in_process("serve", str(tmp_path / "nope.json"), "--no-browser")
    assert proc.returncode == 2
    assert _one_error_line(proc).startswith("error: nope.json:")


def test_version_2_results_exits_2_with_rerun_message(tmp_path: Path):
    doc = handmade_results()
    doc["schema_version"] = 2
    path = tmp_path / "results.json"
    path.write_text(json.dumps(doc), encoding="utf-8")

    proc = _cli_in_process("serve", str(path), "--no-browser")
    assert proc.returncode == 2
    assert _one_error_line(proc) == OLD_VERSION


def test_port_out_of_range_exits_2_with_one_line(tmp_path: Path):
    for port in ("0", "70000"):
        proc = _cli_in_process("serve", str(tmp_path / "nope.json"), "--port", port, "--no-browser")
        assert proc.returncode == 2, port
        assert _one_error_line(proc) == "error: --port must be between 1 and 65535"


def test_port_already_bound_exits_2_with_one_line(tmp_path: Path):
    results = write_handmade(tmp_path / "results.json")
    busy = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        port = busy.getsockname()[1]
        proc = _cli("serve", str(results), "--port", str(port), "--no-browser")
    finally:
        busy.close()
    assert proc.returncode == 2
    assert (
        _one_error_line(proc)
        == f"error: port {port} is in use; choose another with --port"
    )


def test_unwritable_serve_log_exits_2_with_one_line_and_no_url(tmp_path: Path):
    """A results folder where serve.log cannot be opened fails before the URL."""
    results = write_handmade(tmp_path / "results.json")
    (tmp_path / "serve.log").mkdir()

    proc = _cli_in_process("serve", str(results), "--port", str(_free_port()), "--no-browser")
    assert proc.returncode == 2
    assert _one_error_line(proc) == "error: cannot write serve.log next to results.json"


def test_unreadable_results_exits_2_with_one_line(tmp_path: Path, monkeypatch, capsys):
    from fault_matrix.server import run as run_module

    results = write_handmade(tmp_path / "results.json")

    def locked(path):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(run_module, "load_snapshot", locked)
    code = run_module.serve(results, _free_port(), False)
    out, err = capsys.readouterr()
    assert code == 2
    assert out == ""
    lines = err.splitlines()
    assert len(lines) == 1, lines
    assert lines[0].startswith("error: results.json: cannot read file: ")
    assert str(tmp_path) not in lines[0], lines[0]


def test_socket_failure_exits_2_with_one_line(tmp_path: Path, monkeypatch, capsys):
    from fault_matrix.server import run as run_module

    results = write_handmade(tmp_path / "results.json")

    def no_socket(*args, **kwargs):
        raise OSError(10055, "no buffer space available")

    port = _free_port()
    monkeypatch.setattr(run_module.socket, "socket", no_socket)
    code = run_module.serve(results, port, False)
    out, err = capsys.readouterr()
    assert code == 2
    assert out == ""
    assert err.splitlines() == [f"error: cannot listen on 127.0.0.1:{port}"]


# ------------------------------------------------------------ live server x2


def test_serve_prints_url_serves_and_shuts_down(tmp_path: Path):
    results = write_handmade(tmp_path / "results.json")
    port = _free_port()

    first = Serving(results, port)
    try:
        status, headers, _ = _get(port, "/?token=" + first.token)
        assert status == 303
        cookie = dict(headers).get("set-cookie", "")
        assert cookie == (
            f"fm_session={first.token}; HttpOnly; SameSite=Strict; Path=/"
        )
        status, _, body = _get(port, "/api/status", cookie=first.token)
        assert status == 200
        assert json.loads(body)["schema_version"] == 3
    finally:
        free_after = first.stop()

    print(f"port {port} was bindable {free_after:.2f} s after Ctrl+Break")
    assert first.remaining == "", first.remaining

    log = (tmp_path / "serve.log").read_text(encoding="utf-8", errors="replace")
    assert first.token not in log

    second = Serving(results, port)
    try:
        assert second.token != first.token
        assert _get(port, "/api/status", cookie=first.token)[0] == 401
        assert _get(port, "/api/status", cookie=second.token)[0] == 200
    finally:
        second.stop()


def test_ctrl_break_during_startup_exits_0(tmp_path: Path):
    results = write_handmade(tmp_path / "results.json")
    port = _free_port()
    # The break is sent as soon as LOADING is read, so this sleep only has to outlast the
    # read-then-kill latency; 3 s was three times the wall time the test needs.
    script = (
        "import time\n"
        "from pathlib import Path\n"
        "import fault_matrix.server.run as run\n"
        "real = run.load_snapshot\n"
        "def slow(path):\n"
        "    print('LOADING', flush=True)\n"
        "    time.sleep(1.0)\n"
        "    return real(path)\n"
        "run.load_snapshot = slow\n"
        f"raise SystemExit(run.serve(Path({str(results)!r}), {port}, False))\n"
    )
    proc = _script(script)
    try:
        assert proc.stdout.readline().strip() == "LOADING"
        os.kill(proc.pid, signal.CTRL_BREAK_EVENT)
        started = time.monotonic()
        code, out, err = _stop(proc)
        elapsed = time.monotonic() - started
    finally:
        _kill(proc)
    assert code == 0, (code, err)
    assert err == "", err
    assert out == "", out
    assert elapsed < 5, elapsed


def test_browser_error_keeps_serving_and_never_prints_token(tmp_path: Path):
    results = write_handmade(tmp_path / "results.json")
    port = _free_port()
    script = (
        "import webbrowser\n"
        "def boom(*args, **kwargs):\n"
        "    raise webbrowser.Error('no runnable browser')\n"
        "webbrowser.open = boom\n"
        "from pathlib import Path\n"
        "from fault_matrix.server.run import serve\n"
        f"raise SystemExit(serve(Path({str(results)!r}), {port}, True))\n"
    )
    proc = _script(script)
    try:
        url = proc.stdout.readline().strip()
        match = URL_RE.match(url)
        assert match, f"bad URL line: {url!r}"
        token = match.group(2)
        assert _get(port, "/api/status", cookie=token)[0] == 200
        os.kill(proc.pid, signal.CTRL_BREAK_EVENT)
        code, out, err = _stop(proc)
    finally:
        _kill(proc)
    assert code == 0, (code, err)
    assert out == "", out
    assert token not in err, err
    log = (tmp_path / "serve.log").read_text(encoding="utf-8", errors="replace")
    assert "could not open a browser" in log
    assert token not in log


# ------------------------------------------------------------------ contract


def test_export_openapi_writes_sorted_lf_json(tmp_path: Path):
    out = tmp_path / "openapi.json"
    proc = _cli_in_process("export-openapi", str(out))
    assert proc.returncode == 0, proc.stderr
    data = out.read_bytes()
    assert b"\r" not in data
    assert data.endswith(b"\n")
    parsed = json.loads(data)
    assert data == (json.dumps(parsed, sort_keys=True, indent=2) + "\n").encode("utf-8")
    assert "/api/status" in parsed["paths"]


def test_export_openapi_does_not_import_uvicorn(tmp_path: Path):
    out = tmp_path / "openapi.json"
    script = (
        "import sys\n"
        "from pathlib import Path\n"
        "from fault_matrix.server.run import export_openapi\n"
        f"code = export_openapi(Path({str(out)!r}))\n"
        "print('RESULT', code, 'uvicorn' in sys.modules, sep='|')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=_env(),
        cwd=REPO_ROOT,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert "RESULT|0|False" in proc.stdout
    assert out.is_file()
