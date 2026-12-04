"""Task C: security middleware and error shape (M4a contract).

Drives the plain ASGI stack directly: hand-made scopes with ``raw_path`` bytes and
``path`` decoded the way uvicorn does, a counting ``receive`` and a collecting
``send``. The standard library only (no TestClient, no httpx).
"""

from __future__ import annotations

import asyncio
import json
import logging
import urllib.parse

import pytest

from fault_matrix.server import errors, security
from server_helpers import entry_script

PORT = 8765
TOKEN = "tok-abc123"
CSP = (
    "default-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data:; "
    "style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'none'"
)


class Recorder:
    """Tiny inner ASGI app: notes whether it ran and how much body it saw."""

    def __init__(self) -> None:
        self.reached = False
        self.received = 0

    async def __call__(self, scope, receive, send) -> None:
        self.reached = True
        while True:
            message = await receive()
            if message["type"] != "http.request":
                break
            self.received += len(message.get("body", b""))
            if not message.get("more_body"):
                break
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"text/plain")],
            }
        )
        await send({"type": "http.response.body", "body": b"ok"})


def make_app(inner=None, *, port: int = PORT, token: str = TOKEN, log=None):
    inner = inner if inner is not None else Recorder()
    app = security.wrap(inner, port, token, log or logging.getLogger("test.security"))
    return app, inner


def call(
    app,
    target: str = "/",
    *,
    method: str = "GET",
    headers: dict[str, str] | list[tuple[str, str]] | None = None,
    chunks: tuple[bytes, ...] = (b"",),
    port: int = PORT,
):
    """Run one request through ``app``; return (messages, receive call count).

    ``headers`` as a list of pairs keeps duplicates (a dict cannot).
    """

    async def run():
        raw_path, _, query = target.encode("latin-1").partition(b"?")
        extra = list(headers.items()) if isinstance(headers, dict) else list(headers or [])
        extra = [(name.lower(), value) for name, value in extra]
        sent_headers = (
            [] if any(name == "host" for name, _ in extra) else [("host", security.expected_host(port))]
        )
        sent_headers += extra
        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": urllib.parse.unquote(raw_path.decode("latin-1")),
            "raw_path": raw_path,
            "query_string": query,
            "headers": [(k.encode("latin-1"), v.encode("latin-1")) for k, v in sent_headers],
            "server": ("127.0.0.1", port),
            "client": ("127.0.0.1", 54321),
            "root_path": "",
        }
        messages: list[dict] = []
        receives = 0
        parts = [(body, index + 1 < len(chunks)) for index, body in enumerate(chunks)]

        async def receive():
            nonlocal receives
            receives += 1
            if not parts:
                return {"type": "http.disconnect"}
            body, more = parts.pop(0)
            return {"type": "http.request", "body": body, "more_body": more}

        async def send(message):
            messages.append(message)

        await app(scope, receive, send)
        return messages, receives

    return asyncio.run(run())


def response(messages):
    start = next(m for m in messages if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    headers: dict[str, list[str]] = {}
    for key, value in start["headers"]:
        headers.setdefault(key.decode("latin-1").lower(), []).append(value.decode("latin-1"))
    return start["status"], headers, body


def assert_error(messages, status: int, code: str) -> None:
    actual, headers, body = response(messages)
    assert actual == status
    payload = json.loads(body.decode("utf-8"))
    assert set(payload) == {"error"}
    assert set(payload["error"]) == {"code", "message"}
    assert payload["error"]["code"] == code
    assert isinstance(payload["error"]["message"], str) and payload["error"]["message"]
    assert headers["content-type"][-1].startswith("application/json")
    assert headers["content-security-policy"] == [CSP]
    assert headers["x-content-type-options"] == ["nosniff"]
    assert headers["referrer-policy"] == ["no-referrer"]
    assert headers["cache-control"] == ["no-store"]
    for name in headers:
        assert not name.startswith("access-control-allow-")


# ------------------------------------------------------------------ Host


def test_host_exact_match_reaches_app():
    app, inner = make_app()
    messages, _ = call(app)
    assert response(messages)[0] == 200
    assert inner.reached


@pytest.mark.parametrize("host", [f"localhost:{PORT}", f"evil.example:{PORT}", "127.0.0.1"])
def test_host_mismatch_is_bad_host(host):
    app, inner = make_app()
    messages, _ = call(app, headers={"host": host})
    assert_error(messages, 400, "bad_host")
    assert not inner.reached


def test_host_port_80_form():
    app, inner = make_app(port=80)
    messages, _ = call(app, port=80)
    assert response(messages)[0] == 200
    assert inner.reached

    app, inner = make_app(port=80)
    messages, _ = call(app, headers={"host": f"127.0.0.1:80"}, port=80)
    assert_error(messages, 400, "bad_host")
    assert not inner.reached


def test_expected_host_and_origin():
    assert security.expected_host(80) == "127.0.0.1"
    assert security.expected_host(8765) == "127.0.0.1:8765"
    assert security.expected_origin(8765) == "http://127.0.0.1:8765"


# ------------------------------------------------------------------ Path


BAD_PATHS = [
    "/a\\b",
    "/a%5cb",
    "/a%5Cb",
    "/a%00b",
    "/../x",
    "/%2e%2e/x",
    "/..%5cx",
    f"{entry_script()}%5c..%5c..%5cpyproject.toml",
    "/api/config/..%5cx",
    # empty path segments hide an /api route from the Origin check
    "//api/rank",
    "/api//rank",
    "/%2fapi/rank",
    # NTFS alternate data streams
    f"{entry_script()}::$DATA",
    "/a%3Ab",
    # Windows strips trailing dots and spaces
    f"{entry_script()}.",
    f"{entry_script()}%20",
    "/a%2e/",
    # double encoding: one decode must leave nothing percent-escaped
    "/%252e%252e/x",
    "/%255c",
    "/%2500",
]


@pytest.mark.parametrize("target", BAD_PATHS)
def test_bad_path_rejected_before_inner_app(target):
    app, inner = make_app()
    messages, _ = call(app, target)
    assert_error(messages, 400, "bad_path")
    assert not inner.reached


@pytest.mark.parametrize("target", ["/", entry_script(), "/api/config/c1", "/api/status"])
def test_safe_paths_reach_inner_app(target):
    app, inner = make_app()
    messages, _ = call(app, target)
    assert response(messages)[0] == 200
    assert inner.reached


def test_empty_path_segment_never_reaches_api_routes():
    app, inner = make_app()
    messages, _ = call(app, "//api/rank", method="POST")
    assert_error(messages, 400, "bad_path")
    assert not inner.reached


# ------------------------------------------------------------- Body size


def test_content_length_over_limit_never_reads_body():
    app, inner = make_app()
    messages, receives = call(
        app,
        "/api/rank",
        method="POST",
        headers={"content-length": "70000"},
        chunks=(b"x" * 100,),
    )
    assert_error(messages, 413, "too_large")
    assert receives == 0
    assert not inner.reached


def test_chunked_body_over_limit_413_and_finite():
    app, inner = make_app()
    messages, _ = call(
        app,
        "/api/rank",
        method="POST",
        headers={
            "content-type": "application/json",
            "origin": f"http://127.0.0.1:{PORT}",
        },
        chunks=(b"a" * 10000,) * 7,
    )
    assert_error(messages, 413, "too_large")
    assert inner.received <= 65536


def test_body_limit_sends_413_once_then_disconnects():
    class Greedy:
        def __init__(self) -> None:
            self.seen: list[str] = []

        async def __call__(self, scope, receive, send) -> None:
            for _ in range(6):
                self.seen.append((await receive())["type"])
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"forged"})

    inner = Greedy()
    app = security.wrap(inner, PORT, TOKEN, logging.getLogger("test.security.greedy"))
    messages, _ = call(
        app,
        "/api/rank",
        method="POST",
        headers={"origin": f"http://127.0.0.1:{PORT}"},
        chunks=(b"a" * 35000,) * 3,
    )
    starts = [m for m in messages if m["type"] == "http.response.start"]
    assert len(starts) == 1
    assert_error(messages, 413, "too_large")
    assert inner.seen[0] == "http.request"
    assert inner.seen[2:] == ["http.disconnect"] * 4


@pytest.mark.parametrize("value", ["abc", "-1", "1e5"])
def test_invalid_content_length_rejected(value):
    app, inner = make_app()
    messages, _ = call(
        app,
        "/api/rank",
        method="POST",
        headers={"content-length": value, "origin": f"http://127.0.0.1:{PORT}"},
    )
    assert_error(messages, 400, "invalid_request")
    assert not inner.reached


# ---------------------------------------------------------------- Origin


@pytest.mark.parametrize("origin", ["http://evil.example", "null", f"http://localhost:{PORT}"])
def test_foreign_origin_rejected_on_api(origin):
    app, inner = make_app()
    messages, _ = call(app, "/api/status", headers={"origin": origin})
    assert_error(messages, 403, "bad_origin")
    assert not inner.reached


@pytest.mark.parametrize("site", ["cross-site", "same-site"])
def test_fetch_metadata_rejected_on_api(site):
    app, inner = make_app()
    messages, _ = call(app, "/api/status", headers={"sec-fetch-site": site})
    assert_error(messages, 403, "bad_origin")
    assert not inner.reached


@pytest.mark.parametrize("site", ["same-origin", "none"])
def test_fetch_metadata_allowed_on_api(site):
    app, inner = make_app()
    messages, _ = call(app, "/api/status", headers={"sec-fetch-site": site})
    assert response(messages)[0] == 200
    assert inner.reached


def test_post_api_needs_origin_or_bearer():
    app, inner = make_app()
    messages, _ = call(app, "/api/rank", method="POST")
    assert_error(messages, 403, "bad_origin")
    assert not inner.reached

    app, inner = make_app()
    messages, _ = call(app, "/api/rank", method="POST", headers={"authorization": f"Bearer {TOKEN}"})
    assert response(messages)[0] == 200
    assert inner.reached

    app, inner = make_app()
    messages, _ = call(
        app, "/api/rank", method="POST", headers={"origin": f"http://127.0.0.1:{PORT}"}
    )
    assert response(messages)[0] == 200
    assert inner.reached


def test_post_api_wrong_bearer_reaches_the_token_check():
    app, inner = make_app()
    messages, _ = call(app, "/api/rank", method="POST", headers={"authorization": "Bearer nope"})
    assert response(messages)[0] == 200
    assert inner.reached


def test_post_api_cookie_only_without_origin_is_still_403():
    app, inner = make_app()
    messages, _ = call(
        app, "/api/rank", method="POST", headers={"cookie": f"fm_session={TOKEN}"}
    )
    assert_error(messages, 403, "bad_origin")
    assert not inner.reached


def test_foreign_origin_with_valid_bearer_is_still_403():
    app, inner = make_app()
    messages, _ = call(
        app,
        "/api/rank",
        method="POST",
        headers={"origin": "http://evil.example", "authorization": f"Bearer {TOKEN}"},
    )
    assert_error(messages, 403, "bad_origin")
    assert not inner.reached


def test_non_api_paths_skip_origin_check():
    app, inner = make_app()
    messages, _ = call(app, entry_script(), headers={"origin": "http://evil.example"})
    assert response(messages)[0] == 200
    assert inner.reached

    app, inner = make_app()
    messages, _ = call(
        app, "/submit", method="POST", headers={"sec-fetch-site": "cross-site"}
    )
    assert response(messages)[0] == 200
    assert inner.reached


def test_origin_check_is_case_insensitive_on_api_prefix():
    app, inner = make_app()
    messages, _ = call(app, "/API/status", headers={"origin": "http://evil.example"})
    assert_error(messages, 403, "bad_origin")
    assert not inner.reached

    app, inner = make_app()
    messages, _ = call(app, "/Api/status", headers={"origin": f"http://127.0.0.1:{PORT}"})
    assert response(messages)[0] == 200
    assert inner.reached


def test_no_store_is_case_insensitive_on_api_prefix():
    app, _ = make_app()
    messages, _ = call(app, "/API/status")
    _, headers, _ = response(messages)
    assert "no-store" in headers["cache-control"][0]


# ------------------------------------------------------- Duplicate headers


def test_duplicate_host_is_bad_host():
    host = security.expected_host(PORT)
    app, inner = make_app()
    messages, _ = call(app, headers=[("host", host), ("host", host)])
    assert_error(messages, 400, "bad_host")
    assert not inner.reached


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("content-length", "4"),
        ("origin", f"http://127.0.0.1:{PORT}"),
        ("sec-fetch-site", "same-origin"),
        ("authorization", f"Bearer {TOKEN}"),
    ],
)
def test_duplicate_header_is_invalid_request(name, value):
    app, inner = make_app()
    messages, _ = call(app, "/api/rank", method="POST", headers=[(name, value), (name, value)])
    assert_error(messages, 400, "invalid_request")
    assert not inner.reached


# --------------------------------------------------------------- Headers


def test_security_headers_on_every_response_including_errors():
    cases = [
        (entry_script(), {}, 200),
        ("/api/status", {}, 200),
        ("/", {}, 200),
        (entry_script(), {"host": "evil.example"}, 400),
        ("/api/status", {"origin": "http://evil.example"}, 403),
        ("/api/rank", {"content-length": "70000"}, 413),
    ]
    app, _ = make_app()
    for target, headers, expected in cases:
        messages, _ = call(app, target, headers=headers)
        status, got, _ = response(messages)
        assert status == expected
        assert got["content-security-policy"] == [CSP]
        assert got["x-content-type-options"] == ["nosniff"]
        assert got["referrer-policy"] == ["no-referrer"]
        for name in got:
            assert not name.startswith("access-control-allow-")


def test_no_store_only_on_api_and_root():
    app, _ = make_app()
    for target, expected in (("/", True), ("/api/status", True), (entry_script(), False)):
        messages, _ = call(app, target)
        _, headers, _ = response(messages)
        assert ("cache-control" in headers) is expected
        if expected:
            assert "no-store" in headers["cache-control"][0]


# ---------------------------------------------------------- Error wrapper


def test_error_wrapper_turns_exception_into_500(caplog):
    class Boom:
        async def __call__(self, scope, receive, send):
            raise RuntimeError("secret detail that must not leak")

    log = logging.getLogger("test.security.boom")
    app = security.wrap(Boom(), PORT, TOKEN, log)
    with caplog.at_level(logging.ERROR, logger=log.name):
        messages, _ = call(app)

    assert_error(messages, 500, "internal")
    body = response(messages)[2].decode("utf-8")
    assert "secret detail" not in body
    assert "RuntimeError" not in body
    assert any(record.exc_info for record in caplog.records)


# ------------------------------------------------------------------ Token


def test_token_matches():
    assert security.token_matches(TOKEN, TOKEN)
    assert not security.token_matches("nope", TOKEN)
    assert not security.token_matches(None, TOKEN)
    assert not security.token_matches("", TOKEN)
    assert not security.token_matches("t\u00f6k\u00e9n", TOKEN)
    assert not security.token_matches(TOKEN + "\u20ac", TOKEN)


# -------------------------------------------------- FastAPI error handlers


def test_install_handlers_returns_error_shape(caplog):
    from fastapi import FastAPI
    from starlette.exceptions import HTTPException

    log = logging.getLogger("test.security.handlers")
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)

    @app.get("/ok")
    def ok():
        return {"ok": True}

    @app.get("/needs")
    def needs(q: int):
        return {"q": q}

    @app.get("/boom")
    def boom():
        raise RuntimeError("boom-secret")

    @app.get("/server-error")
    def server_error():
        raise HTTPException(status_code=500, detail="boom-secret")

    errors.install_handlers(app, log)
    stack = security.wrap(app, PORT, TOKEN, log)

    messages, _ = call(stack, "/missing")
    assert_error(messages, 404, "not_found")

    messages, _ = call(stack, "/ok", method="POST")
    assert_error(messages, 405, "invalid_request")
    assert "GET" in response(messages)[1]["allow"][0]

    messages, _ = call(stack, "/needs?q=abc")
    assert_error(messages, 422, "invalid_request")

    messages, _ = call(stack, "/server-error")
    assert_error(messages, 500, "internal")
    assert b"boom-secret" not in response(messages)[2]

    with caplog.at_level(logging.ERROR, logger=log.name):
        messages, _ = call(stack, "/boom")
    assert_error(messages, 500, "internal")
    assert b"boom-secret" not in response(messages)[2]
