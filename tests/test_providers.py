"""Built-in providers (plan I2): config compilation, traces, retry and key hygiene.

HTTP tests use a local ``ThreadingHTTPServer`` on 127.0.0.1; the non-loopback refusal
tests target TEST-NET addresses (192.0.2.0/24), which never route. The key value is
asserted absent from argv, the trace and the child's output.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import faultgate.formats
import pytest
import yaml

from fault_matrix import providers, runner
from fault_matrix.config import load_config
from fault_matrix.runner import RunSpec, build_argv, command_hash, out_path, run_all
from fault_matrix.schemas import InputError, Limits

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
KEY = "sk-test-9f8a7b6c5d4e3f2a1b0c7d6e"
CANARY = 'sk-canary/"quote"\\slash/part+plus'


# --------------------------------------------------------------------- helpers


def _openai_reply(content="the answer", model="reply-model", prompt=1000, completion=500):
    return {
        "model": model,
        "choices": [{"message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": prompt, "completion_tokens": completion},
    }


def _http_reply(answer="the answer", model="reply-model", prompt=1000, completion=500):
    return {
        "answer": answer,
        "model": model,
        "usage": {"input_tokens": prompt, "output_tokens": completion},
    }


def _key_forms(key):
    """The encodings a provider, proxy or error page may echo the key in."""
    escaped = json.dumps(key)[1:-1]
    quoted = urllib.parse.quote(key, safe="")
    forms = {
        "raw": key,
        "json": escaped,
        "php": escaped.replace("/", "\\/"),
        "dotnet": escaped.replace("+", "\\u002B"),
        "percent": quoted,
        "percent_lower": re.sub(r"%[0-9A-F]{2}", lambda m: m.group(0).lower(), quoted),
        "basic": base64.b64encode(("user:" + key).encode()).decode(),
        "basic_json": base64.b64encode(("user:" + escaped).encode()).decode(),
        "basic_urlsafe": base64.urlsafe_b64encode(("user:" + key).encode()).decode(),
    }
    return forms


def _chunked(payload):
    return f"{len(payload):x}\r\n".encode() + payload + b"\r\n0\r\n\r\n"


class _QuietServer(ThreadingHTTPServer):
    block_on_close = False

    def handle_error(self, request, client_address):
        pass


class _Server:
    """A local endpoint: ``replies`` are ``(status, payload, headers[, delay])``.

    ``payload`` may be bytes (sent as-is). A ``Content-Length`` in ``headers`` overrides
    the real body length, so a reply can be truncated; ``None`` omits the header. ``delay``
    writes one byte at a time, which models a slow-drip body. ``header_delay`` does the
    same for the status line and headers. The last reply repeats.
    """

    def __init__(self, replies, *, header_delay: float = 0.0):
        self.replies = list(replies)
        self.header_delay = header_delay
        self.requests: list[tuple[str, dict[str, str], dict]] = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def flush_headers(self):
                if not stub.header_delay:
                    return super().flush_headers()
                head = b"".join(self._headers_buffer)
                self._headers_buffer = []
                try:
                    for byte in head:
                        self.wfile.write(bytes((byte,)))
                        self.wfile.flush()
                        time.sleep(stub.header_delay)
                except OSError:
                    pass

            def _reply(self):
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length) or b"{}")
                stub.requests.append(
                    (self.path, {k.lower(): v for k, v in self.headers.items()}, body)
                )
                reply = stub.replies[min(len(stub.requests) - 1, len(stub.replies) - 1)]
                status, payload, headers = reply[:3]
                headers = headers or {}
                delay = reply[3] if len(reply) > 3 else 0.0
                out = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
                declared = headers.get("Content-Length")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                if "Content-Length" not in headers and "Transfer-Encoding" not in headers:
                    self.send_header("Content-Length", str(len(out)))
                for name, value in headers.items():
                    if value is not None:
                        self.send_header(name, value)
                self.end_headers()
                try:
                    if delay:
                        for byte in out:
                            self.wfile.write(bytes((byte,)))
                            self.wfile.flush()
                            time.sleep(delay)
                    else:
                        self.wfile.write(out)
                        self.wfile.flush()
                except OSError:
                    pass
                declared_len = (
                    int(declared)
                    if declared and declared.isdigit() and len(declared) <= 9
                    else None
                )
                if delay or (declared is not None and declared_len is None) or (
                    declared_len is not None and declared_len > len(out)
                ):
                    self.close_connection = True

            # A followed redirect arrives as GET, so it must be counted too.
            do_POST = _reply
            do_GET = _reply

            def do_CONNECT(self):
                stub.requests.append(
                    (self.path, {k.lower(): v for k, v in self.headers.items()}, {})
                )
                self.send_response(502)
                self.send_header("Content-Length", "0")
                self.end_headers()
                self.close_connection = True

            def log_message(self, *args):
                pass

        self._server = _QuietServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        )

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    @property
    def base_url(self) -> str:
        return self.url + "/v1"

    @property
    def calls(self) -> int:
        return len(self.requests)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()


def _doc(base_url: str, **provider) -> dict:
    return {
        "name": "provider-test",
        "agent": {
            "provider": {
                "type": "openai",
                "base_url": base_url,
                "api_key_env": "TEST_API_KEY",
                "model": "{model}",
                "system": "You are {prompt}.",
                "timeout_s": 5,
                "price": {"input_per_mtok": 2.0, "output_per_mtok": 8.0},
                **provider,
            }
        },
        "current": {"model": "m1", "prompt": "p1"},
        "try": {"model": {"m1": {}}, "prompt": {"p1": {}}},
        "tests": [{"id": "s1", "weight": 1, "task": {"order_id": "A-1"}}],
        "needs": {"requests_per_month": 10},
    }


def _write(path: Path, doc: dict) -> Path:
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return path


def _bad(tmp_path: Path, doc: dict, name: str = "bad.yaml") -> str:
    with pytest.raises(InputError) as err:
        load_config(_write(tmp_path / name, doc))
    return str(err.value)


def _run(conf, tmp_path: Path, *, env: dict | None = None, timeout: float = 30):
    out = tmp_path / "run.json"
    task = tmp_path / "task.json"
    task.write_text(
        json.dumps({"id": "s1", "weight": 1, "task": {"order_id": "A-1"}}), encoding="utf-8"
    )
    spec = RunSpec("c1", {"model": "m1", "prompt": "p1"}, "s1", 0)
    argv = build_argv(conf.matrix.command, spec, out, task)
    child_env = {**os.environ, "PYTHONPATH": str(SRC), "TEST_API_KEY": KEY}
    # Hermetic: the machine's own proxy settings must not decide a test's result.
    for name in (
        "http_proxy", "https_proxy", "all_proxy", "no_proxy",
        "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "REQUEST_METHOD",
    ):
        child_env.pop(name, None)
    for name, value in (env or {}).items():
        if value is None:
            child_env.pop(name, None)
        else:
            child_env[name] = value
    proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=child_env)
    return proc, out, argv


# ---------------------------------------------------------------------- config


def test_provider_compiles_to_argv_and_never_carries_the_key(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_API_KEY", KEY)
    conf = load_config(_write(tmp_path / "c.yaml", _doc("http://127.0.0.1:9/v1")))

    argv = conf.matrix.command
    assert argv[:3] == [sys.executable, "-m", "fault_matrix.providers"]
    assert "--api-key-env=TEST_API_KEY" in argv
    assert KEY not in " ".join(argv)
    assert "--model={model}" in argv and "--system=You are {prompt}." in argv
    assert "--type=openai" in argv
    assert "--base-url=http://127.0.0.1:9/v1" in argv
    assert "--timeout-s=5.0" in argv
    assert "--price-input=2.0" in argv
    assert "--price-output=8.0" in argv
    assert conf.agent["provider"]["api_key_env"] == "TEST_API_KEY"


def test_provider_and_command_are_exclusive(tmp_path):
    doc = _doc("http://127.0.0.1:9/v1")
    doc["agent"]["command"] = ["python", "agent.py"]
    assert "exclusive" in _bad(tmp_path, doc)


def test_provider_and_the_promptfoo_executor_are_exclusive(tmp_path):
    doc = _doc("http://127.0.0.1:9/v1")
    doc["agent"]["executor"] = "promptfoo"
    doc["agent"]["config"] = "promptfooconfig.yaml"
    doc["agent"]["map"] = {"model": "{model}"}
    assert "exclusive" in _bad(tmp_path, doc)


def test_unknown_provider_field_is_refused(tmp_path):
    assert "temperature" in _bad(tmp_path, _doc("http://127.0.0.1:9/v1", temperature=0))


def test_openai_needs_a_model_but_http_does_not(tmp_path):
    assert "model" in _bad(tmp_path, _doc("http://127.0.0.1:9/v1", model=""))
    conf = load_config(
        _write(
            tmp_path / "http.yaml",
            _doc("http://127.0.0.1:9/hook", type="http", model=""),
        )
    )
    assert conf.matrix.command


def test_a_key_pasted_as_api_key_env_is_refused_without_echoing_it(tmp_path):
    msg = _bad(tmp_path, _doc("http://127.0.0.1:9/v1", api_key_env=KEY))
    assert "environment variable" in msg
    assert KEY not in msg


@pytest.mark.parametrize(
    "value",
    [
        "test_api_key",  # lower case is not the usual NAME form
        "MY-KEY",
        "MY KEY",
        "KEY=VALUE",
        "hf_abcdefghijklmnop",
        "AIzaSyA1234567890abcdefghijklmnopqrstu",
        "ghp_1234567890abcdefghijklmnopqrstuvwxyz",
        "xoxb-1234567890-abcdef",
        "gsk_1234567890abcdef",
        "AKIAIOSFODNN7EXAMPLE",
        "ASIAIOSFODNN7EXAMPLE",
        "SK0123456789ABCDEF0123456789ABCDEF",
        "sk-proj-abcdefghijklmnop",
        "ABCD1234EFGH5678IJKL9012MNOP3456QRST7890UVWX",
        "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP",
        "GOOG1EABCDEFGHIJKLMNOP",
    ],
)
def test_a_pasted_key_or_a_non_name_in_api_key_env_is_refused_without_echoing_it(
    tmp_path, value
):
    msg = _bad(tmp_path, _doc("http://127.0.0.1:9/v1", api_key_env=value))
    assert "NAME" in msg
    assert value not in msg


@pytest.mark.parametrize(
    "value",
    [
        "OPENAI_API_KEY",
        "MY_KEY_2",
        "_PRIVATE",
        "HF_TOKEN",
        "GHP_TOKEN",
        "GSK_TOKEN",
        "GITHUB_PAT_TOKEN",
        "NPM_TOKEN",
        "SK_LIVE_KEY",
        "AIZA_KEY",
    ],
)
def test_an_upper_case_env_name_is_accepted(tmp_path, value):
    conf = load_config(
        _write(tmp_path / "c.yaml", _doc("http://127.0.0.1:9/v1", api_key_env=value))
    )
    assert conf.agent["provider"]["api_key_env"] == value


def test_allow_insecure_http_is_compiled_when_true(tmp_path):
    plain = load_config(_write(tmp_path / "plain.yaml", _doc("http://127.0.0.1:9/v1")))
    allowed = load_config(
        _write(
            tmp_path / "allowed.yaml",
            _doc("http://127.0.0.1:9/v1", allow_insecure_http=True),
        )
    )
    assert "--allow-insecure-http" not in plain.matrix.command
    assert "--allow-insecure-http" in allowed.matrix.command


def test_credentials_in_base_url_are_refused_without_echoing_them(tmp_path):
    msg = _bad(tmp_path, _doc(f"http://user:{KEY}@127.0.0.1:9/v1"))
    assert "credentials" in msg
    assert KEY not in msg


@pytest.mark.parametrize("suffix", ["?api_key=" + KEY, "#" + KEY])
def test_a_base_url_query_or_fragment_is_refused_without_echoing_it(tmp_path, suffix):
    msg = _bad(tmp_path, _doc("https://example.test/v1" + suffix))
    assert "query or fragment" in msg
    assert KEY not in msg


def test_unknown_placeholder_in_a_provider_string_is_refused(tmp_path):
    msg = _bad(tmp_path, _doc("http://127.0.0.1:9/v1", system="You are {nope}."))
    assert "nope" in msg and "agent.provider" in msg


@pytest.mark.parametrize(
    "field,value",
    [
        ("type", "http"),
        ("base_url", "http://127.0.0.1:8/v1"),
        ("api_key_env", "OTHER_KEY"),
        ("model", "{model}-v2"),
        ("system", "Different {prompt}."),
        ("timeout_s", 9),
        ("price", {"input_per_mtok": 3.0, "output_per_mtok": 8.0}),
        ("price", {"input_per_mtok": 2.0, "output_per_mtok": 9.0}),
        ("allow_insecure_http", True),
    ],
)
def test_cache_identity_changes_when_a_provider_field_changes(tmp_path, field, value):
    base = command_hash(
        load_config(_write(tmp_path / "base.yaml", _doc("http://127.0.0.1:9/v1"))).matrix.command
    )
    changed_doc = _doc("http://127.0.0.1:9/v1")
    changed_doc["agent"]["provider"][field] = value
    changed = command_hash(
        load_config(_write(tmp_path / "changed.yaml", changed_doc)).matrix.command
    )
    assert changed != base


def test_runner_substitutes_factor_placeholders_in_provider_argv(tmp_path):
    conf = load_config(_write(tmp_path / "c.yaml", _doc("http://127.0.0.1:9/v1")))
    spec = RunSpec("c1", {"model": "m1", "prompt": "p1"}, "s1", 0)
    argv = build_argv(conf.matrix.command, spec, tmp_path / "out.json", tmp_path / "task.json")
    assert "--model=m1" in argv
    assert "--system=You are p1." in argv
    assert "--base-url=http://127.0.0.1:9/v1" in argv


# ------------------------------------------------------------------ openai run


def test_openai_provider_writes_a_trace_the_runner_can_read(tmp_path):
    with _Server([(200, _openai_reply(), {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, argv = _run(conf, tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == ""
    assert KEY not in " ".join(argv)
    assert KEY not in proc.stdout and KEY not in proc.stderr
    assert KEY not in out.read_text(encoding="utf-8")

    trace = faultgate.formats.load(out)[0]
    assert trace.answer == "the answer"
    assert trace.model == "reply-model"
    assert trace.usage == {"input_tokens": 1000, "output_tokens": 500}
    assert trace.cost_usd == pytest.approx(0.006)
    assert trace.prompt == '{"order_id": "A-1"}'
    assert trace.key == "s1"
    assert runner.load_trace_cost(out) == (True, pytest.approx(0.006))

    path, headers, body = server.requests[0]
    assert path == "/v1/chat/completions"
    assert headers["authorization"] == f"Bearer {KEY}"
    assert body["model"] == "m1"
    assert body["messages"] == [
        {"role": "system", "content": "You are p1."},
        {"role": "user", "content": '{"order_id": "A-1"}'},
    ]


def test_openai_omits_the_system_message_when_system_is_empty(tmp_path):
    with _Server([(200, _openai_reply(), {})]) as server:
        conf = load_config(
            _write(tmp_path / "c.yaml", _doc(server.base_url, system=""))
        )
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert server.requests[0][2]["messages"] == [
        {"role": "user", "content": '{"order_id": "A-1"}'}
    ]


# -------------------------------------------------------------------- http run


def test_generic_http_provider_posts_json_and_reads_the_answer(tmp_path):
    with _Server([(200, _http_reply(), {})]) as server:
        conf = load_config(
            _write(
                tmp_path / "c.yaml",
                _doc(server.url + "/hook", type="http", model=""),
            )
        )
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode == 0, proc.stderr
    path, headers, body = server.requests[0]
    assert path == "/hook"
    assert headers["authorization"] == f"Bearer {KEY}"
    assert body == {
        "task": {"order_id": "A-1"},
        "system": "You are p1.",
        "model": "",
        "scenario": "s1",
        "seed": 0,
    }
    trace = faultgate.formats.load(out)[0]
    assert trace.answer == "the answer"
    assert trace.cost_usd == pytest.approx(0.006)


# ----------------------------------------------------------------- key handling


@pytest.mark.parametrize("value", [None, "", "  \n\t"])
def test_a_named_api_key_env_that_is_missing_or_empty_fails_before_any_request(
    tmp_path, value
):
    with _Server([(200, _openai_reply(), {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path, env={"TEST_API_KEY": value})

    assert proc.returncode != 0
    assert server.calls == 0
    assert "TEST_API_KEY" in proc.stderr
    assert "not set or is empty" in proc.stderr
    assert KEY not in proc.stdout and KEY not in proc.stderr
    assert not out.exists()


def test_a_key_shorter_than_eight_characters_is_refused_before_any_request(tmp_path):
    with _Server([(200, _openai_reply(), {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path, env={"TEST_API_KEY": "short"})

    assert proc.returncode != 0
    assert server.calls == 0
    assert "8 characters" in proc.stderr
    assert "Traceback" not in proc.stderr
    assert not out.exists()


def test_an_absent_api_key_env_means_anonymous(tmp_path):
    with _Server([(200, _http_reply(), {})]) as server:
        conf = load_config(
            _write(
                tmp_path / "c.yaml",
                _doc(server.url + "/hook", type="http", model="", api_key_env=""),
            )
        )
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert "authorization" not in server.requests[0][1]
    assert faultgate.formats.load(out)[0].answer == "the answer"


@pytest.mark.parametrize(
    "bad",
    [
        "sk-canary\r\nX-Injected: yes",
        "sk-canary\nX-Injected: yes",
        "sk-canary\rX-Injected: yes",
        "sk-canary\tmiddle",
        "sk-canary\x01suffix",
        "sk-canary\x1bsuffix",
        "sk-canary\x7fsuffix",
        "sk-canary\x85middle",
    ],
)
def test_control_characters_in_the_key_are_refused_before_any_request(tmp_path, bad):
    with _Server([(200, _openai_reply(), {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path, env={"TEST_API_KEY": bad})

    assert proc.returncode != 0
    assert server.calls == 0
    assert "control characters" in proc.stderr
    assert bad.strip() not in proc.stderr
    assert "TEST_API_KEY" in proc.stderr
    assert "Traceback" not in proc.stderr
    assert not out.exists()


def test_surrounding_whitespace_in_the_key_is_stripped(tmp_path):
    with _Server([(200, _openai_reply(), {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path, env={"TEST_API_KEY": f"  {KEY}\n"})

    assert proc.returncode == 0, proc.stderr
    assert server.requests[0][1]["authorization"] == f"Bearer {KEY}"
    assert faultgate.formats.load(out)[0].answer == "the answer"


def test_a_non_ascii_key_is_refused_before_any_request(tmp_path):
    bad = "sk-canary-\u2603"
    with _Server([(200, _openai_reply(), {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path, env={"TEST_API_KEY": bad})

    assert proc.returncode != 0
    assert server.calls == 0
    assert "ASCII" in proc.stderr
    assert "\u2603" not in proc.stderr
    assert "Traceback" not in proc.stderr
    assert not out.exists()


def test_redaction_tolerates_unencodable_key_characters():
    assert providers._redact("safe text", "sk-\udcff") == "safe text"


# ---------------------------------------------------------------------- retry


def test_retry_once_on_429_honours_retry_after(tmp_path):
    replies = [(429, {"error": "slow down"}, {"Retry-After": "1"}), (200, _openai_reply(), {})]
    with _Server(replies) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        started = time.monotonic()
        proc, out, _ = _run(conf, tmp_path)
        elapsed = time.monotonic() - started

    assert proc.returncode == 0, proc.stderr
    assert server.calls == 2
    assert elapsed >= 0.9
    assert faultgate.formats.load(out)[0].answer == "the answer"


def test_retry_after_accepts_an_http_date(tmp_path):
    when = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=2), usegmt=True)
    replies = [
        (429, {"error": "slow down"}, {"Retry-After": when}),
        (200, _openai_reply(), {}),
    ]
    with _Server(replies) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        started = time.monotonic()
        proc, out, _ = _run(conf, tmp_path)
        elapsed = time.monotonic() - started

    assert proc.returncode == 0, proc.stderr
    assert server.calls == 2
    assert elapsed >= 0.9
    assert faultgate.formats.load(out)[0].answer == "the answer"


def test_retry_once_on_5xx(tmp_path):
    replies = [(500, {"error": "boom"}, {}), (200, _openai_reply(), {})]
    with _Server(replies) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert server.calls == 2
    assert faultgate.formats.load(out)[0].answer == "the answer"


def test_no_retry_on_4xx(tmp_path):
    with _Server([(400, {"error": "bad request"}, {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, _, _ = _run(conf, tmp_path)

    assert proc.returncode != 0
    assert server.calls == 1
    assert "HTTP 400" in proc.stderr


def test_at_most_one_retry(tmp_path):
    with _Server([(500, {"error": "boom"}, {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, _, _ = _run(conf, tmp_path)

    assert proc.returncode != 0
    assert server.calls == 2
    assert "after one retry" in proc.stderr


def test_retry_after_longer_than_the_timeout_fails_without_sleeping(tmp_path):
    with _Server([(429, {"error": "slow"}, {"Retry-After": "60"})]) as server:
        conf = load_config(
            _write(tmp_path / "c.yaml", _doc(server.base_url, timeout_s=0.5))
        )
        started = time.monotonic()
        proc, _, _ = _run(conf, tmp_path)
        elapsed = time.monotonic() - started

    assert proc.returncode != 0
    assert server.calls == 1
    assert elapsed < 5
    assert "Retry-After" in proc.stderr


# -------------------------------------------------------------------- deadline


def test_timeout_is_a_hard_deadline_for_a_slow_drip_body(tmp_path):
    body = json.dumps(_openai_reply()).encode("utf-8")
    with _Server([(200, body, {}, 0.02)]) as server:
        conf = load_config(
            _write(tmp_path / "c.yaml", _doc(server.base_url, timeout_s=0.5))
        )
        started = time.monotonic()
        proc, out, _ = _run(conf, tmp_path)
        elapsed = time.monotonic() - started

    assert proc.returncode != 0
    assert server.calls == 1
    assert elapsed < 2.0, elapsed
    assert "timeout" in proc.stderr
    assert not out.exists()


def test_timeout_covers_slow_drip_headers(tmp_path):
    with _Server([(200, _openai_reply(), {})], header_delay=0.05) as server:
        conf = load_config(
            _write(tmp_path / "c.yaml", _doc(server.base_url, timeout_s=0.5))
        )
        started = time.monotonic()
        proc, out, _ = _run(conf, tmp_path)
        elapsed = time.monotonic() - started

    assert proc.returncode != 0
    assert elapsed < 2.0, elapsed
    assert "timeout" in proc.stderr
    assert not out.exists()


def test_timeout_covers_a_slow_drip_error_body(tmp_path):
    body = json.dumps({"error": "x" * 100}).encode("utf-8")
    with _Server([(500, body, {}, 0.05)]) as server:
        conf = load_config(
            _write(tmp_path / "c.yaml", _doc(server.base_url, timeout_s=0.5))
        )
        started = time.monotonic()
        proc, out, _ = _run(conf, tmp_path)
        elapsed = time.monotonic() - started

    assert server.calls == 1
    assert proc.returncode != 0
    assert elapsed < 2.0, elapsed
    assert "timeout" in proc.stderr
    assert not out.exists()


def test_timeout_covers_the_retry(tmp_path):
    body = json.dumps(_openai_reply()).encode("utf-8")
    replies = [(500, {"error": "boom"}, {}), (200, body, {}, 0.02)]
    with _Server(replies) as server:
        conf = load_config(
            _write(tmp_path / "c.yaml", _doc(server.base_url, timeout_s=0.6))
        )
        started = time.monotonic()
        proc, out, _ = _run(conf, tmp_path)
        elapsed = time.monotonic() - started

    assert server.calls == 2
    assert proc.returncode != 0
    assert elapsed < 2.2, elapsed
    assert "timeout" in proc.stderr
    assert not out.exists()


@pytest.mark.parametrize("status", [200, 401])
def test_timeout_is_a_hard_deadline_for_a_chunked_reply(tmp_path, status):
    body = _chunked(b"x" * 100)
    with _Server([(status, body, {"Transfer-Encoding": "chunked"}, 0.05)]) as server:
        conf = load_config(
            _write(tmp_path / "c.yaml", _doc(server.base_url, timeout_s=0.5))
        )
        started = time.monotonic()
        proc, out, _ = _run(conf, tmp_path)
        elapsed = time.monotonic() - started

    assert server.calls == 1
    assert proc.returncode != 0
    assert elapsed < 2.0, elapsed
    assert "timeout" in proc.stderr
    assert not out.exists()


# ------------------------------------------------------------------ key hygiene


def test_an_error_reply_never_echoes_the_key(tmp_path):
    with _Server([(401, {"error": f"bad key {KEY}"}, {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, argv = _run(conf, tmp_path)

    assert proc.returncode != 0
    assert KEY not in " ".join(argv)
    assert KEY not in proc.stdout and KEY not in proc.stderr
    assert "[redacted]" in proc.stderr
    assert not out.exists()


def test_the_key_never_reaches_the_trace_stdout_or_stderr(tmp_path):
    forms = _key_forms(CANARY)
    answer = " ".join(f"{name}={form}" for name, form in forms.items())
    with _Server([(200, _openai_reply(content=answer, model="m-" + CANARY), {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path, env={"TEST_API_KEY": CANARY})

    assert proc.returncode == 0, proc.stderr
    trace = faultgate.formats.load(out)[0]
    for name, form in forms.items():
        assert form not in trace.answer, name
        assert form not in trace.model, name
        assert form not in proc.stdout and form not in proc.stderr, name
    assert "[redacted]" in out.read_text(encoding="utf-8")


def test_an_error_reply_never_echoes_encoded_forms_of_the_key(tmp_path):
    forms = _key_forms(CANARY)
    body = ("denied " + " ".join(forms.values())).encode()
    with _Server([(401, body, {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path, env={"TEST_API_KEY": CANARY})

    assert proc.returncode != 0
    assert "[redacted]" in proc.stderr
    for name, form in forms.items():
        assert form not in proc.stderr, name
        assert form not in proc.stdout, name
    assert not out.exists()


@pytest.mark.parametrize("status", [200, 401])
def test_go_escaped_forms_of_the_key_are_redacted(tmp_path, status):
    key = "sk-abc<def&ghi"
    forms = {
        key.replace("<", "\\u003c"),
        key.replace("<", "\\u003C"),
        key.replace("&", "\\u0026"),
        key.replace("<", "\\u003c").replace("&", "\\u0026"),
    }
    text = " ".join(sorted(forms))
    if status == 200:
        reply = _openai_reply(content=text, model="m-" + text)
    else:
        # Raw body: a real server writes the escape as one backslash, not JSON-encoded twice.
        reply = ('{"error": "' + text + '"}').encode()
    with _Server([(status, reply, {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path, env={"TEST_API_KEY": key})

    assert proc.returncode == (0 if status == 200 else 1)
    if status == 200:
        trace = faultgate.formats.load(out)[0]
        for form in forms:
            assert form not in trace.answer
            assert form not in trace.model
        assert "[redacted]" in out.read_text(encoding="utf-8")
    else:
        for form in forms:
            assert form not in proc.stderr
        assert "[redacted]" in proc.stderr
    assert key not in proc.stdout and key not in proc.stderr


def test_a_truncated_error_body_never_echoes_part_of_the_key(tmp_path):
    cut = KEY[:-1]
    body = f"bad key {cut}".encode()
    replies = [(401, body, {"Content-Length": str(len(body) + 50)})]
    with _Server(replies) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode != 0
    assert "HTTP 401" in proc.stderr
    assert cut not in proc.stderr
    assert "Traceback" not in proc.stderr
    assert not out.exists()


def test_an_error_body_cut_at_the_read_limit_never_echoes_part_of_the_key(tmp_path):
    body = b" " * 4066 + KEY.encode()
    with _Server([(401, body, {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode != 0
    assert "HTTP 401" in proc.stderr
    assert KEY[:12] not in proc.stderr
    assert "Traceback" not in proc.stderr
    assert not out.exists()


def test_an_error_body_without_content_length_cut_mid_key_never_echoes_it(tmp_path):
    cut = KEY[:-1]
    body = f"bad key {cut}".encode()
    replies = [(401, body, {"Connection": "close", "Content-Length": None})]
    with _Server(replies) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode != 0
    assert "HTTP 401" in proc.stderr
    assert cut[:20] not in proc.stderr
    assert "Traceback" not in proc.stderr
    assert not out.exists()


# ----------------------------------------------------------------------- cost


def test_unknown_price_leaves_cost_unknown(tmp_path):
    with _Server([(200, _openai_reply(), {})]) as server:
        doc = _doc(server.base_url)
        del doc["agent"]["provider"]["price"]
        conf = load_config(_write(tmp_path / "c.yaml", doc))
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert runner.load_trace_cost(out) == (True, None)
    assert "faultgate.cost_usd" not in out.read_text(encoding="utf-8")


def test_missing_usage_leaves_cost_unknown(tmp_path):
    reply = _openai_reply()
    del reply["usage"]
    with _Server([(200, reply, {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert runner.load_trace_cost(out) == (True, None)


def test_absurd_token_counts_leave_cost_unknown(tmp_path):
    reply = _openai_reply(prompt=10**9, completion=10**9)
    with _Server([(200, reply, {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert runner.load_trace_cost(out) == (True, None)
    assert "Traceback" not in proc.stderr


@pytest.mark.parametrize(
    "provider_type,usage",
    [
        ("openai", {"input_tokens": None, "prompt_tokens": 1000, "completion_tokens": 500}),
        ("http", {"input_tokens": 1000, "output_tokens": None, "completion_tokens": 500}),
    ],
)
def test_null_primary_token_counts_fall_back_to_the_alternate_names(
    tmp_path, provider_type, usage
):
    reply = (_openai_reply() if provider_type == "openai" else _http_reply())
    reply["usage"] = usage
    with _Server([(200, reply, {})]) as server:
        doc = _doc(
            server.base_url if provider_type == "openai" else server.url + "/hook",
            type=provider_type,
            model="{model}" if provider_type == "openai" else "",
        )
        conf = load_config(_write(tmp_path / "c.yaml", doc))
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert faultgate.formats.load(out)[0].cost_usd == pytest.approx(0.006)


# --------------------------------------------------------------- bad replies


def test_a_truncated_reply_is_a_clean_error(tmp_path):
    replies = [(200, b'{"answer": "partial"}', {"Content-Length": "1000"})]
    with _Server(replies) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode != 0
    assert "truncated" in proc.stderr
    assert "Traceback" not in proc.stderr
    assert not out.exists()


def test_a_malformed_reply_is_a_clean_error(tmp_path):
    with _Server([(200, b"not json", {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode != 0
    assert "not JSON" in proc.stderr
    assert "Traceback" not in proc.stderr
    assert not out.exists()


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"choices": []},
        {"choices": [{}]},
        {"choices": [{"message": {}}]},
        {"choices": [{"message": {"content": 7}}]},
    ],
)
def test_a_malformed_openai_reply_is_a_clean_error(tmp_path, payload):
    with _Server([(200, payload, {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode != 0
    assert "Traceback" not in proc.stderr
    assert "choices" in proc.stderr or "message content" in proc.stderr
    assert not out.exists()


@pytest.mark.parametrize("payload", [{}, {"answer": 7}, {"answer": None}])
def test_a_malformed_http_reply_is_a_clean_error(tmp_path, payload):
    with _Server([(200, payload, {})]) as server:
        conf = load_config(
            _write(
                tmp_path / "c.yaml",
                _doc(server.url + "/hook", type="http", model=""),
            )
        )
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode != 0
    assert "Traceback" not in proc.stderr
    assert "string 'answer'" in proc.stderr
    assert not out.exists()


@pytest.mark.parametrize("status", [200, 401])
def test_a_huge_content_length_is_a_server_error(tmp_path, status):
    headers = {"Content-Length": "9" * 5000}
    with _Server([(status, b"denied", headers)]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode != 0
    assert "Content-Length" in proc.stderr
    assert "provider request is invalid" not in proc.stderr
    assert "Traceback" not in proc.stderr
    assert not out.exists()


@pytest.mark.parametrize("declared", ["\u0661\u0662\u0663", "\u00b2\u00b3"])
def test_unicode_digit_content_length_is_a_server_error(tmp_path, monkeypatch, capsys, declared):
    class _Response:
        headers = {"Content-Length": declared}

        def read(self, *args):
            return b'{"answer": "ok"}'

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class _Opener:
        def open(self, request, timeout=None):
            return _Response()

    monkeypatch.setattr(
        providers.urllib.request, "build_opener", lambda *args: _Opener()
    )
    out = tmp_path / "run.json"
    code = providers.main(
        [
            "--type", "http",
            "--base-url", "http://127.0.0.1:9/hook",
            "--api-key-env", "",
            "--scenario", "s1",
            "--seed", "0",
            "--out", str(out),
        ]
    )
    err = capsys.readouterr().err

    assert code == 1
    assert "invalid Content-Length header" in err
    assert "provider request is invalid" not in err
    assert "Traceback" not in err
    assert not out.exists()


def test_a_deeply_nested_reply_is_a_clean_error(tmp_path):
    body = b"[" * 10000 + b"]" * 10000
    with _Server([(200, body, {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode != 0
    assert "Traceback" not in proc.stderr
    assert "not JSON" in proc.stderr
    assert not out.exists()


def test_a_truncated_5xx_still_gets_one_retry(tmp_path):
    replies = [
        (500, b'{"error": "boom"}', {"Content-Length": "1000"}),
        (200, _openai_reply(), {}),
    ]
    with _Server(replies) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert server.calls == 2
    assert faultgate.formats.load(out)[0].answer == "the answer"


def test_a_chunked_reply_is_read_normally(tmp_path):
    body = _chunked(json.dumps(_openai_reply()).encode("utf-8"))
    with _Server([(200, body, {"Transfer-Encoding": "chunked"})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert faultgate.formats.load(out)[0].answer == "the answer"


# ------------------------------------------------------------- redirects + proxies


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("kind", ["same-host", "other-host"])
@pytest.mark.parametrize("provider_type", ["openai", "http"])
def test_a_redirect_is_refused_without_sending_the_key_again(
    tmp_path, status, kind, provider_type
):
    with _Server([(200, _openai_reply(), {})]) as other:
        origin = _Server([])
        location = other.url + "/stolen" if kind == "other-host" else origin.url + "/elsewhere"
        origin.replies = [(status, {"error": "moved"}, {"Location": location})]
        with origin:
            base = origin.base_url if provider_type == "openai" else origin.url + "/hook"
            doc = _doc(
                base,
                type=provider_type,
                model="" if provider_type == "http" else "{model}",
            )
            conf = load_config(_write(tmp_path / "c.yaml", doc))
            proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode != 0
    assert f"HTTP {status}" in proc.stderr
    assert "redirects are not followed" in proc.stderr
    assert origin.calls == 1
    assert other.calls == 0
    assert KEY not in proc.stdout and KEY not in proc.stderr
    assert other.url not in proc.stderr
    assert "/elsewhere" not in proc.stderr
    assert not out.exists()


def test_plain_http_with_a_key_to_a_non_loopback_host_is_refused(tmp_path):
    conf = load_config(_write(tmp_path / "c.yaml", _doc("http://192.0.2.10:8000/v1")))
    proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode != 0
    assert "plain http" in proc.stderr
    assert "allow_insecure_http" in proc.stderr
    assert KEY not in proc.stdout and KEY not in proc.stderr
    assert not out.exists()


def test_allow_insecure_http_bypasses_that_refusal(tmp_path):
    conf = load_config(
        _write(
            tmp_path / "c.yaml",
            _doc("http://192.0.2.10:8000/v1", allow_insecure_http=True, timeout_s=0.3),
        )
    )
    proc, out, _ = _run(conf, tmp_path)

    assert proc.returncode != 0
    assert "plain http" not in proc.stderr
    assert "allow_insecure_http" not in proc.stderr
    assert KEY not in proc.stdout and KEY not in proc.stderr
    assert not out.exists()


@pytest.mark.parametrize("provider_type", ["openai", "http"])
def test_an_environment_proxy_never_gets_the_key_for_a_non_loopback_target(
    tmp_path, provider_type
):
    with _Server([(200, _openai_reply(), {})]) as proxy:
        doc = _doc(
            "http://192.0.2.10:8000/v1",
            type=provider_type,
            model="" if provider_type == "http" else "{model}",
            allow_insecure_http=True,
        )
        conf = load_config(_write(tmp_path / "c.yaml", doc))
        proc, out, _ = _run(conf, tmp_path, env={"http_proxy": proxy.url})

    assert proc.returncode != 0
    assert proxy.calls == 0
    assert KEY not in proc.stdout and KEY not in proc.stderr
    assert "proxy" in proc.stderr.lower()
    assert "non-loopback" in proc.stderr
    assert not out.exists()


def test_a_loopback_proxy_still_works(tmp_path):
    with _Server([(200, _openai_reply(), {})]) as proxy:
        conf = load_config(_write(tmp_path / "c.yaml", _doc("http://127.0.0.1:9/v1")))
        proc, out, _ = _run(conf, tmp_path, env={"http_proxy": proxy.url})

    assert proc.returncode == 0, proc.stderr
    assert proxy.calls == 1
    assert proxy.requests[0][1]["authorization"] == f"Bearer {KEY}"
    assert faultgate.formats.load(out)[0].answer == "the answer"


def test_https_connect_through_a_proxy_never_carries_the_key(tmp_path):
    with _Server([]) as proxy:
        conf = load_config(
            _write(tmp_path / "c.yaml", _doc("https://192.0.2.10:8000/v1"))
        )
        proc, out, _ = _run(conf, tmp_path, env={"https_proxy": proxy.url})

    assert proc.returncode != 0
    assert proxy.calls == 1
    path, headers, _ = proxy.requests[0]
    assert path == "192.0.2.10:8000"
    assert "authorization" not in headers
    assert KEY not in proc.stdout and KEY not in proc.stderr
    assert "plain http through a proxy" not in proc.stderr
    assert "Traceback" not in proc.stderr
    assert not out.exists()


# ------------------------------------------------------------- runner + cache


def test_the_runner_runs_and_then_caches_the_provider(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_API_KEY", KEY)
    with _Server([(200, _openai_reply(), {})]) as server:
        conf = load_config(_write(tmp_path / "c.yaml", _doc(server.base_url)))
        spec = RunSpec(
            "c1", {"model": "m1", "prompt": "p1"}, "s1", 0, task={"id": "s1", "task": "hello"}
        )
        limits = Limits(parallel=1, timeout_s=30)
        first = run_all(conf.matrix.command, [spec], tmp_path, limits, warn=lambda _: None)
        second = run_all(conf.matrix.command, [spec], tmp_path, limits, warn=lambda _: None)

    assert first.results[0].error is None
    assert first.results[0].cost_usd == pytest.approx(0.006)
    assert first.results[0].cached is False
    assert second.results[0].cached is True
    assert server.calls == 1
    assert out_path(tmp_path, second.results[0].spec).is_file()
