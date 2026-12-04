"""Error payloads, security headers and exception handlers (M4a contract)."""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from typing import Literal

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from fault_matrix.demand import Demand, FactMust, MetricMust, Money, Prefer

ErrorCode = Literal[
    "bad_host",
    "bad_path",
    "bad_origin",
    "unauthorized",
    "write_requires_localhost",
    "not_found",
    "already_exists",
    "job_already_running",
    "invalid_job_state",
    "too_large",
    "unsupported_media_type",
    "invalid_request",
    "internal",
]

CSP = (
    "default-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data:; "
    "style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'none'"
)

SECURITY_HEADERS: list[tuple[bytes, bytes]] = [
    (b"content-security-policy", CSP.encode("ascii")),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
]

# Fixed short strings: never echo a path, query, header value or token.
MESSAGES: dict[str, str] = {
    "bad_host": "Host header is not allowed.",
    "bad_path": "Request path is not allowed.",
    "bad_origin": "Request origin is not allowed.",
    "unauthorized": "Authentication required.",
    "write_requires_localhost": "Write operations are disabled when bound to a non-loopback host.",
    "not_found": "Not found.",
    "already_exists": "Resource already exists.",
    "job_already_running": "Another search job is already active.",
    "invalid_job_state": "Job cannot perform that action in its current state.",
    "too_large": "Request body is too large.",
    "unsupported_media_type": "Unsupported media type.",
    "invalid_request": "Invalid request.",
    "internal": "Internal server error.",
}

_STATUS_CODES: dict[int, str] = {
    401: "unauthorized",
    403: "bad_origin",
    404: "not_found",
    405: "invalid_request",
    413: "too_large",
    415: "unsupported_media_type",
    500: "internal",
}

# Fixed short texts for a rejected body field, chosen by pydantic's error type.
# Never pydantic's raw msg (it can carry the input value) and never the input.
FIELD_MESSAGES: dict[str, str] = {
    "missing": "Required.",
    "extra_forbidden": "Not allowed here.",
    "greater_than": "Must be greater than 0.",
    "greater_than_equal": "Must be greater than or equal to 0.",
    "less_than": "Must be less than 1.",
    "less_than_equal": "Must be less than or equal to 1.",
    "float_type": "Must be a number.",
    "float_parsing": "Must be a number.",
    "int_type": "Must be a number.",
    "int_parsing": "Must be a number.",
}
DEFAULT_FIELD_MESSAGE = "Invalid value."
MAX_FIELD_ERRORS = 20

# Every field name of the POST /api/rank body schema, aliases included. A 422
# path may only name one of these, so a user-supplied unknown key is never echoed.
DEMAND_FIELD_NAMES = frozenset(
    name
    for model in (Demand, FactMust, MetricMust, Money, Prefer)
    for field, info in model.model_fields.items()
    for name in (field, info.alias)
    if name is not None
)


def body_field_errors(request, exc: RequestValidationError) -> list[dict[str, str]] | None:
    """Named body fields for a POST /api/rank 422; None for every other 422."""
    if request.method != "POST" or request.url.path != "/api/rank":
        return None
    errors = exc.errors()
    if not any(error.get("loc", ())[:1] == ("body",) for error in errors):
        return None
    fields = []
    for error in errors[:MAX_FIELD_ERRORS]:
        loc = error.get("loc", ())
        if loc[:1] == ("body",):
            loc = loc[1:]
        parts = [
            str(part)
            for part in loc
            if isinstance(part, int)
            or (isinstance(part, str) and part in DEMAND_FIELD_NAMES)
        ]
        fields.append(
            {
                "path": ".".join(parts),
                "message": FIELD_MESSAGES.get(
                    error.get("type", ""), DEFAULT_FIELD_MESSAGE
                ),
            }
        )
    return fields


async def send_error(send, status: int, code: ErrorCode, message: str) -> None:
    body = json.dumps({"error": {"code": code, "message": message}}).encode("utf-8")
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
        (b"cache-control", b"no-store"),
        *SECURITY_HEADERS,
    ]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


def _response(
    status: int,
    code: str,
    headers: Mapping[str, str] | None = None,
    fields: list[dict[str, str]] | None = None,
) -> JSONResponse:
    merged = {name.decode("ascii"): value.decode("ascii") for name, value in SECURITY_HEADERS}
    merged["cache-control"] = "no-store"
    if headers:
        merged.update(headers)  # e.g. the Allow header a 405 carries
    error: dict[str, object] = {"code": code, "message": MESSAGES[code]}
    if fields is not None:
        error["fields"] = fields
    return JSONResponse(
        {"error": error},
        status_code=status,
        headers=merged,
    )


class APIError(Exception):
    """Structured API error carrying HTTP status code and fixed ErrorCode."""

    def __init__(self, status: int, code: ErrorCode) -> None:
        self.status = status
        self.code = code


def install_handlers(app: FastAPI, log: logging.Logger) -> None:
    """Map validation, HTTP and unhandled errors onto the fixed error payload."""

    def api_error(_request, exc: APIError) -> JSONResponse:
        return _response(exc.status, exc.code)

    def validation_error(request, exc: RequestValidationError) -> JSONResponse:
        return _response(
            422, "invalid_request", fields=body_field_errors(request, exc)
        )

    def http_error(request, exc: StarletteHTTPException) -> JSONResponse:
        code = _STATUS_CODES.get(exc.status_code, "invalid_request")
        return _response(exc.status_code, code, exc.headers)

    def unhandled_error(request, exc: Exception) -> JSONResponse:
        log.exception("unhandled server error", exc_info=exc)
        return _response(500, "internal")

    app.add_exception_handler(APIError, api_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(StarletteHTTPException, http_error)
    app.add_exception_handler(Exception, unhandled_error)
