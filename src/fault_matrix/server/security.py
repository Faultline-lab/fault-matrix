"""Plain ASGI security middleware. No BaseHTTPMiddleware, no CORS."""

from __future__ import annotations

import ipaddress
import logging
import secrets
import urllib.parse
from collections.abc import Mapping

from .errors import MESSAGES, SECURITY_HEADERS, send_error

MAX_BODY = 65536
LARGE_BODY = 262144
ROUTE_LIMITS = {
    "/api/workspace/config": LARGE_BODY,
    "/api/workspace/validate": LARGE_BODY,
    "/api/jobs": LARGE_BODY,
}


def is_loopback(host: str) -> bool:
    """True for 127.0.0.0/8, ::1 and the name localhost: a bind only this machine reaches."""
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def expected_host(port: int) -> str:
    return "127.0.0.1" if port == 80 else f"127.0.0.1:{port}"


def expected_origin(port: int) -> str:
    return "http://" + expected_host(port)


def expected_hosts(host: str, port: int) -> tuple[str, ...]:
    """Host values a loopback bind accepts; the default 127.0.0.1 accepts exactly one."""
    suffix = "" if port == 80 else f":{port}"
    if host == "127.0.0.1":
        return ("127.0.0.1" + suffix,)
    return (host + suffix, "127.0.0.1" + suffix)


def token_matches(candidate: str | None, token: str) -> bool:
    if not candidate or not token:
        return False
    # Tokens are URL-safe ASCII; compare bytes so compare_digest never raises on input.
    return secrets.compare_digest(
        candidate.encode("utf-8", "surrogatepass"), token.encode("utf-8", "surrogatepass")
    )


def _headers(scope) -> dict[bytes, bytes]:
    return {name.lower(): value for name, value in scope.get("headers", [])}


def _duplicate(scope, name: bytes) -> bool:
    seen = False
    for key, _ in scope.get("headers", []):
        if key.lower() == name:
            if seen:
                return True
            seen = True
    return False


class ErrorWrapper:
    """Outermost catch-all: answer 500 if nothing was sent yet, log the trace."""

    def __init__(self, app, log: logging.Logger) -> None:
        self.app = app
        self.log = log

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def tracking_send(message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception:
            self.log.exception("unhandled server error")
            if not started:
                await send_error(send, 500, "internal", MESSAGES["internal"])


class SecurityHeaders:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        extra = list(SECURITY_HEADERS)
        if path.lower().startswith("/api") or path == "/":
            extra.append((b"cache-control", b"no-store"))

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                message = dict(message)
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                for name, value in extra:
                    if name.lower() not in present:
                        headers.append((name, value))
                        present.add(name.lower())
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


class HostCheck:
    def __init__(self, app, port: int, host: str = "127.0.0.1") -> None:
        self.app = app
        # A network bind has no single correct Host name (the browser may use any
        # address of the machine), so only a duplicated Host header is refused.
        self.allowed = (
            {name.encode("latin-1") for name in expected_hosts(host, port)}
            if is_loopback(host)
            else None
        )

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        sent = _headers(scope).get(b"host")
        if (
            _duplicate(scope, b"host")
            or sent is None
            or (self.allowed is not None and sent not in self.allowed)
        ):
            await send_error(send, 400, "bad_host", MESSAGES["bad_host"])
            return
        await self.app(scope, receive, send)


def _bad_path(scope) -> bool:
    raw = scope.get("raw_path")
    if raw is None:
        raw = scope.get("path", "").encode("latin-1")
    path = scope.get("path", "")
    if b"\\" in raw or "\\" in path:
        return True
    low = raw.lower()
    if b"%5c" in low or b"%00" in low or b"\x00" in raw:
        return True
    # After one round of decoding: a surviving "%" is double encoding, ":" is an
    # NTFS stream, a trailing dot/space is stripped by Windows, "//" is an empty
    # segment that would hide an /api route from the Origin check.
    decoded = urllib.parse.unquote(raw.decode("latin-1"))
    if "%" in decoded or ":" in decoded:
        return True
    segments = decoded.split("/")
    if ".." in segments:
        return True
    if any(segment.endswith((".", " ")) for segment in segments):
        return True
    return decoded != "/" and "//" in decoded


class PathCheck:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if _bad_path(scope):
            await send_error(send, 400, "bad_path", MESSAGES["bad_path"])
            return
        await self.app(scope, receive, send)


class BodyLimit:
    def __init__(
        self,
        app,
        limit: int = MAX_BODY,
        route_limits: Mapping[str, int] | None = None,
    ) -> None:
        self.app = app
        self.limit = limit
        self.route_limits = route_limits or {}

    def _limit_for(self, scope) -> int:
        return self.route_limits.get(scope.get("path") or "", self.limit)

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = self._limit_for(scope)
        declared = _headers(scope).get(b"content-length")
        if _duplicate(scope, b"content-length"):
            await send_error(send, 400, "invalid_request", MESSAGES["invalid_request"])
            return
        if declared is not None:
            try:
                size = int(declared)
            except ValueError:
                size = -1
            if size < 0:
                await send_error(send, 400, "invalid_request", MESSAGES["invalid_request"])
                return
            if size > limit:
                await send_error(send, 413, "too_large", MESSAGES["too_large"])
                return

        received = 0
        answered = False

        async def limited_send(message) -> None:
            if not answered:
                await send(message)

        async def limited_receive():
            nonlocal received, answered
            if answered:
                # The 413 is already on the wire: never answer it a second time.
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] != "http.request":
                return message
            body = message.get("body", b"")
            if received + len(body) > limit:
                answered = True
                await send_error(send, 413, "too_large", MESSAGES["too_large"])
                return {"type": "http.request", "body": b"", "more_body": False}
            received += len(body)
            return message

        await self.app(scope, limited_receive, limited_send)


class OriginCheck:
    def __init__(self, app, port: int, token: str, host: str = "127.0.0.1") -> None:
        self.app = app
        self.origins = (
            {"http://" + name for name in expected_hosts(host, port)}
            if is_loopback(host)
            else None
        )
        self.port = port
        self.token = token

    def _origin_ok(self, origin: str) -> bool:
        if self.origins is not None:
            return origin in self.origins
        # Network bind: any http name on our port, because the browser's name for
        # the machine is not known here. The token still gates every /api route.
        parts = urllib.parse.urlsplit(origin)
        try:
            port = parts.port if parts.port is not None else 80
        except ValueError:
            return False
        return parts.scheme == "http" and bool(parts.hostname) and port == self.port

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or not scope.get("path", "").lower().startswith("/api"):
            await self.app(scope, receive, send)
            return
        if any(
            _duplicate(scope, name)
            for name in (b"origin", b"sec-fetch-site", b"authorization")
        ):
            await send_error(send, 400, "invalid_request", MESSAGES["invalid_request"])
            return
        headers = _headers(scope)
        origin = headers.get(b"origin")
        good_origin = origin is not None and self._origin_ok(origin.decode("latin-1"))
        if origin is not None and not good_origin:
            await send_error(send, 403, "bad_origin", MESSAGES["bad_origin"])
            return
        site = headers.get(b"sec-fetch-site")
        if site is not None and site.decode("latin-1").strip().lower() not in (
            "same-origin",
            "none",
        ):
            await send_error(send, 403, "bad_origin", MESSAGES["bad_origin"])
            return
        if scope.get("method", "GET").upper() not in ("GET", "HEAD") and not good_origin:
            # Browsers cannot set Authorization cross-site without a CORS preflight (never
            # allowed here) and HTML forms cannot either, so let the token check decide.
            if headers.get(b"authorization") is None:
                await send_error(send, 403, "bad_origin", MESSAGES["bad_origin"])
                return
        await self.app(scope, receive, send)


def wrap(app, port: int, token: str, log: logging.Logger, host: str = "127.0.0.1"):
    """Outermost first: error wrapper, headers, Host, path, size, Origin."""
    return ErrorWrapper(
        SecurityHeaders(
            HostCheck(
                PathCheck(
                    BodyLimit(
                        OriginCheck(app, port, token, host),
                        limit=MAX_BODY,
                        route_limits=ROUTE_LIMITS,
                    )
                ),
                port,
                host,
            )
        ),
        log,
    )
