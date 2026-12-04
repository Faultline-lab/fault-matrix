"""M5 Task: `serve --host` and the optional results argument.

`serve` still defaults to 127.0.0.1 with an exact Host check; a network bind
warns, accepts any Host name (there is no single one to pin), and keeps the
one-time token, the cookie and the port-pinned Origin check. The results
argument defaults to .fault-matrix/results.json under the current folder.

The subprocess helpers are reused from test_serve_cli.py so both files spawn
`fault-matrix serve` the same way.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

from server_helpers import write_handmade
from test_serve_cli import REPO_ROOT, _cli_in_process, _env, _free_port, _stop
from typer.testing import CliRunner

from fault_matrix.cli import app

# Any bind host: a network bind is not reachable at 127.0.0.1 from another
# machine, so the printed URL carries the address it listens on.
URL_RE = re.compile(r"^http://([^:/]+):(\d+)/\?token=([A-Za-z0-9_-]+)$")
COOKIE_HEADER = "fm_session={token}; HttpOnly; SameSite=Strict; Path=/"


def _get(port: int, path: str, *, host: str | None = None, cookie: str | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    headers = {"Host": host or f"127.0.0.1:{port}"}
    if cookie is not None:
        headers["Cookie"] = f"fm_session={cookie}"
    try:
        conn.request("GET", path, headers=headers)
        reply = conn.getresponse()
        return reply.status, reply.getheaders(), reply.read()
    finally:
        conn.close()


def _docker_cmd() -> list[str]:
    """The image's CMD, as the CLI will receive it (`ENTRYPOINT` is the program name)."""
    line = next(
        line
        for line in (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines()
        if line.startswith("CMD ")
    )
    return json.loads(line[len("CMD "):])


def test_dockerfile_cmd_parses_and_binds_with_allow_network(monkeypatch):
    """The default container command parses as-is and carries the flag a wildcard bind needs."""
    calls = []
    monkeypatch.setattr("fault_matrix.server.run.serve", lambda *args: calls.append(args) or 0)

    result = CliRunner().invoke(app, _docker_cmd())

    assert result.exit_code == 0, result.output
    assert calls == [
        (Path(".fault-matrix/results.json"), 8765, False, "0.0.0.0", True)
    ]


def _post(port: int, path: str, *, origin: str, host: str, cookie: str):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    headers = {
        "Host": host,
        "Origin": origin,
        "Cookie": f"fm_session={cookie}",
        "Content-Type": "application/json",
    }
    try:
        conn.request("POST", path, body="{}", headers=headers)
        reply = conn.getresponse()
        return reply.status, reply.getheaders(), reply.read()
    finally:
        conn.close()


class Serving:
    """One `fault_matrix serve` subprocess, started in a given working folder."""

    def __init__(self, cwd: Path, *args: str) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "fault_matrix.cli", "serve", *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=_env(),
            cwd=cwd,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )
        self.url = self.proc.stdout.readline().strip()
        match = URL_RE.match(self.url)
        if not match:
            self.kill()
            raise AssertionError(f"bad URL line: {self.url!r}")
        self.port = int(match.group(2))
        self.token = match.group(3)

    def warning(self) -> str:
        return self.proc.stderr.readline().strip()

    def stop(self) -> tuple[int, str, str]:
        os.kill(self.proc.pid, signal.CTRL_BREAK_EVENT)
        return _stop(self.proc)

    def kill(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=10)
        for pipe in (self.proc.stdout, self.proc.stderr):
            if pipe is not None and not pipe.closed:
                pipe.close()


# ----------------------------------------------------------------- host gate


def test_network_wildcard_without_allow_network_exits_2(tmp_path: Path):
    results = write_handmade(tmp_path / "results.json")
    proc = _cli_in_process(
        "serve",
        str(results),
        "--host",
        "0.0.0.0",
        "--port",
        str(_free_port()),
        "--no-browser",
    )
    assert proc.returncode == 2
    assert proc.stdout == ""
    lines = proc.stderr.splitlines()
    assert len(lines) == 1, lines
    assert lines[0].startswith("error: ")
    assert "--allow-network" in lines[0]
    assert "0.0.0.0" in lines[0]


# ------------------------------------------------------- optional results arg


def test_results_argument_defaults_to_dot_fault_matrix(tmp_path: Path):
    (tmp_path / ".fault-matrix").mkdir()
    write_handmade(tmp_path / ".fault-matrix" / "results.json")

    server = Serving(tmp_path, "--no-browser")
    try:
        assert server.port > 0
        status, headers, _ = _get(server.port, "/?token=" + server.token)
        assert status == 303
        assert dict(headers).get("set-cookie") == COOKIE_HEADER.format(token=server.token)
        assert _get(server.port, "/api/status", cookie=server.token)[0] == 200
    finally:
        code, out, err = server.stop()
    assert code == 0, (code, out, err)
    assert out == "", out
    assert err == "", err


def test_no_results_anywhere_exits_2_naming_the_default(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    proc = _cli_in_process("serve", "--port", str(_free_port()), "--no-browser")
    assert proc.returncode == 2
    assert proc.stdout == ""
    lines = proc.stderr.splitlines()
    assert len(lines) == 1, lines
    assert lines[0].startswith("error: no .fault-matrix/results.json"), lines[0]


# ------------------------------------------------------------ network binding


def test_network_bind_warns_serves_and_keeps_the_token(tmp_path: Path):
    results = write_handmade(tmp_path / "results.json")
    port = _free_port()
    server = Serving(
        REPO_ROOT,
        str(results),
        "--host",
        "0.0.0.0",
        "--allow-network",
        "--port",
        str(port),
        "--no-browser",
    )
    try:
        warning = server.warning()
        assert warning.startswith("warning: "), warning
        assert "reachable from the network" in warning
        assert server.token not in warning

        status, headers, _ = _get(port, "/?token=" + server.token)
        assert status == 303
        assert dict(headers).get("set-cookie") == COOKIE_HEADER.format(token=server.token)

        # No single Host name is correct on a wildcard bind: any one is accepted.
        other = f"dashboard.example:{port}"
        assert _get(port, "/api/status", host=other, cookie=server.token)[0] == 200
        # The what-if POST from that address is not a foreign origin any more.
        status, _, _ = _post(
            port,
            "/api/rank",
            origin=f"http://{other}",
            host=other,
            cookie=server.token,
        )
        assert status != 403, status
        # An origin on another port still is foreign.
        status, _, _ = _post(
            port,
            "/api/rank",
            origin="http://dashboard.example:1",
            host=other,
            cookie=server.token,
        )
        assert status == 403, status
        # The token is still the only way in.
        assert _get(port, "/api/status", host=other)[0] == 401
    finally:
        code, out, err = server.stop()
    assert code == 0, (code, out, err)
    assert server.token not in err


def test_loopback_bind_is_unchanged_and_rejects_another_host(tmp_path: Path):
    results = write_handmade(tmp_path / "results.json")
    port = _free_port()
    server = Serving(REPO_ROOT, str(results), "--port", str(port), "--no-browser")
    try:
        assert server.url == f"http://127.0.0.1:{port}/?token={server.token}"
        assert _get(port, "/api/status", cookie=server.token)[0] == 200
        assert (
            _get(port, "/api/status", host=f"dashboard.example:{port}", cookie=server.token)[0]
            == 400
        )
        assert _get(port, "/api/status", host=f"localhost:{port}", cookie=server.token)[0] == 400
    finally:
        code, out, err = server.stop()
    assert code == 0, (code, out, err)
    assert out == "", out
    assert err == "", err


def test_localhost_bind_accepts_the_localhost_name(tmp_path: Path):
    """--host localhost is loopback: no warning, and the name the browser sends works."""
    results = write_handmade(tmp_path / "results.json")
    port = _free_port()
    server = Serving(
        REPO_ROOT,
        str(results),
        "--host",
        "localhost",
        "--port",
        str(port),
        "--no-browser",
    )
    try:
        assert server.url == f"http://localhost:{port}/?token={server.token}"
        assert _get(port, "/api/status", host=f"localhost:{port}", cookie=server.token)[0] == 200
        assert _get(port, "/api/status", cookie=server.token)[0] == 200
    finally:
        code, out, err = server.stop()
    assert code == 0, (code, out, err)
    assert err == "", err


def test_loopback_names_and_other_bindings():
    from fault_matrix.server import security

    assert security.is_loopback("127.0.0.1")
    assert security.is_loopback("127.0.0.2")
    assert security.is_loopback("::1")
    assert security.is_loopback("localhost")
    assert not security.is_loopback("0.0.0.0")
    assert not security.is_loopback("192.168.1.5")
    assert security.expected_hosts("127.0.0.1", 8765) == ("127.0.0.1:8765",)
    assert security.expected_hosts("localhost", 8765) == ("localhost:8765", "127.0.0.1:8765")
