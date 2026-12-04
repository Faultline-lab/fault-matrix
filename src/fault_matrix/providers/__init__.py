"""Built-in providers (plan I2): OpenAI-compatible chat or a generic JSON endpoint.

``config.py`` compiles an ``agent.provider`` block to ``python -m fault_matrix.providers`` argv;
the runner substitutes the scenario, seed, out and task placeholders and starts one process per
run. The API key is read from the environment variable named by ``--api-key-env``: only that name
reaches argv, and the text of messages and traces is redacted before it is written.

``openai`` POSTs chat messages to ``base_url/chat/completions``. ``http`` POSTs
``{task, system, model, scenario, seed}`` to ``base_url`` and reads
``{answer, usage?: {input_tokens, output_tokens}, model?}``.
"""

from __future__ import annotations

import argparse
import base64
import http.client
import ipaddress
import json
import math
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fault_matrix.trace import TraceRecord, write_trace

DEFAULT_TIMEOUT_S = 60.0
_MAX_TOKENS = 1_000_000_000
# A pasted key is not an environment variable name.
_KEY_LIKE = re.compile(
    r"^(?:sk[-_]|hf_|AIza|gh[pousr]_|github_pat_|xox[a-z]?-|gsk_|"
    r"AKIA|ASIA|AIDA|AROA|SK[0-9A-F]{32}|"
    r"glpat-|npm_|pypi-|shp(?:at|ca|pa|ss)_|SG\.|xapp-|ya29\.)"
    r"|^[A-Za-z0-9_\-]{41,}\Z"
)
_ENV_NAME = re.compile(r"[A-Z_][A-Z0-9_]*\Z")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_B64_RUN = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")


def _env_name_problem(value: str) -> bool:
    """True for a pasted key or a value that is not the usual upper-case NAME."""
    return bool(
        _KEY_LIKE.search(value)
        or not _ENV_NAME.fullmatch(value)
        or ("_" not in value and len(value) >= 20)
    )


class ProviderError(Exception):
    """One provider run failed before it could write a trace."""


class Price(BaseModel):
    """USD per million tokens, both sides known or the cost is unknown."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    input_per_mtok: float = Field(ge=0)
    output_per_mtok: float = Field(ge=0)


class ProviderConfig(BaseModel):
    """The ``agent.provider`` block; strings may keep ``{factor}`` placeholders for the runner."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    type: Literal["openai", "http"]
    base_url: str
    api_key_env: str = ""
    model: str = ""
    system: str = ""
    timeout_s: float = Field(default=DEFAULT_TIMEOUT_S, gt=0)
    allow_insecure_http: bool = False
    price: Price | None = None

    @field_validator("base_url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        parts = urllib.parse.urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("base_url must be an http or https URL")
        if parts.username or parts.password:
            raise ValueError("base_url must not contain credentials; use api_key_env")
        if parts.query or parts.fragment:
            raise ValueError("base_url must not contain a query or fragment")
        return value

    @field_validator("api_key_env")
    @classmethod
    def _name_not_a_key(cls, value: str) -> str:
        if not value:
            return value
        if _env_name_problem(value):
            raise ValueError(
                "give the name of the environment variable, not the key; "
                "expected an upper-case NAME"
            )
        return value

    @model_validator(mode="after")
    def _model_required(self) -> "ProviderConfig":
        if self.type == "openai" and not self.model.strip():
            raise ValueError("model is required for type openai")
        return self


def compile_provider(config: ProviderConfig) -> list[str]:
    """The runner's argv. Every field is here, so any change changes the cache identity."""
    argv = [
        sys.executable,
        "-m",
        "fault_matrix.providers",
        f"--type={config.type}",
        f"--base-url={config.base_url}",
        f"--api-key-env={config.api_key_env}",
        f"--model={config.model}",
        f"--system={config.system}",
        f"--timeout-s={config.timeout_s}",
    ]
    if config.price is not None:
        argv += [
            f"--price-input={config.price.input_per_mtok}",
            f"--price-output={config.price.output_per_mtok}",
        ]
    if config.allow_insecure_http:
        argv.append("--allow-insecure-http")
    argv += ["--scenario={scenario}", "--seed={seed}", "--out={out}", "--task={task}"]
    return argv


# --------------------------------------------------------------------- runner


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fault_matrix.providers",
        description="Run one scenario through a built-in provider and write its trace.",
    )
    parser.add_argument("--type", required=True, choices=("openai", "http"))
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--api-key-env", default="")
    parser.add_argument("--model", default="")
    parser.add_argument("--system", default="")
    parser.add_argument("--timeout-s", type=float, default=DEFAULT_TIMEOUT_S)
    parser.add_argument("--price-input", type=float, default=None)
    parser.add_argument("--price-output", type=float, default=None)
    parser.add_argument("--allow-insecure-http", action="store_true")
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--task", default=None)
    return parser


def _task_value(path: str | None, scenario: str) -> Any:
    """The test row's ``task``; the scenario name when no task file was written."""
    if not path or not Path(path).is_file():
        return scenario
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ProviderError(f"cannot read task file: {exc}") from None
    task = data.get("task") if isinstance(data, dict) else None
    return task if task is not None else scenario


def _text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


class _HTTPError(Exception):
    def __init__(self, code: int, retry_after: str | None, detail: str):
        super().__init__(f"HTTP {code}")
        self.code = code
        self.retry_after = retry_after
        self.detail = detail


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Leave a 3xx to the error handler, so no second request can carry the key."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _loopback(host: str | None) -> bool:
    """True for a literal loopback IP or localhost; DNS names are never resolved."""
    if not host:
        return False
    host = host.strip("[]").lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _hostname(url: str) -> str | None:
    try:
        return urllib.parse.urlsplit(url).hostname
    except ValueError:
        return None


def _read_key(name: str) -> str:
    """The key from its environment variable, or "" only when no variable is named."""
    if not name:
        return ""
    if _env_name_problem(name):
        raise ProviderError(
            "environment variable name is invalid; expected an upper-case NAME, not the key"
        )
    try:
        raw = os.environ.get(name)
    except (TypeError, ValueError):
        raise ProviderError(
            "environment variable name is invalid; expected an upper-case NAME"
        ) from None
    if raw is None or not raw.strip():
        raise ProviderError(f"environment variable {name} is not set or is empty")
    key = raw.strip()
    if _CONTROL.search(key):
        raise ProviderError(
            f"environment variable {name} contains control characters; "
            "expected a single-line key"
        )
    if not key.isascii():
        raise ProviderError(
            f"environment variable {name} contains non-ASCII characters; "
            "expected a single-line ASCII key"
        )
    if len(key) < 8:
        raise ProviderError(
            f"environment variable {name} holds a key shorter than 8 characters; "
            "a shorter key cannot be redacted safely"
        )
    return key


def _refuse_insecure_http(url: str, key: str, allow_insecure_http: bool) -> None:
    """A key may cross plain http only to this machine, unless the config opts in."""
    if allow_insecure_http or not key:
        return
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        raise ProviderError("base URL is invalid") from None
    if parts.scheme == "http" and not _loopback(parts.hostname):
        raise ProviderError(
            "refusing to send the API key over plain http to a non-loopback host; "
            "use https or set allow_insecure_http: true"
        )


class _KeyProxyGuard(urllib.request.ProxyHandler):
    """Refuse a plain-http request whose proxy would carry the key off this machine."""

    def proxy_open(self, req, proxy, type):
        if req.type == "http" and req.has_header("Authorization"):
            target = _hostname("//" + req.host) if req.host else None
            proxy_url = proxy if "://" in proxy else "http://" + proxy
            if not urllib.request.proxy_bypass(req.host or "") and not (
                _loopback(target) and _loopback(_hostname(proxy_url))
            ):
                raise ProviderError(
                    "refusing to send the API key over plain http through a proxy "
                    "to a non-loopback host; use https or a loopback endpoint"
                )
        return super().proxy_open(req, proxy, type)


def _declared_length(headers: Any) -> int | None:
    """The Content-Length when it is a sane number; an unreadable one is a server error."""
    declared = headers.get("Content-Length") if headers else None
    if not declared:
        return None
    # 9 digits keeps int() clear of Python's 4300-digit limit; anything this
    # large is far past the 4096-byte echo cap anyway.
    if not re.fullmatch(r"[0-9]{1,9}", declared):
        raise ProviderError("provider endpoint sent an invalid Content-Length header")
    return int(declared)


def _exchange(
    opener: Any, request: urllib.request.Request, deadline: float, timeout_s: float
) -> bytes | _HTTPError:
    """Open, send, and read the whole reply in one worker bounded by the deadline."""
    box: dict[str, Any] = {}

    def run() -> None:
        try:
            response = opener.open(
                request, timeout=max(0.001, deadline - time.monotonic())
            )
            with response:
                _declared_length(response.headers)
                box["body"] = response.read()
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                expected = _declared_length(exc.headers)
                raw = exc.read(4097)
                # A body cut at EOF may hold part of the key: echo only a body
                # whose declared length was read in full and fits the read cap.
                if expected is not None and len(raw) == expected and len(raw) <= 4096:
                    detail = raw.decode("utf-8", "replace")
            except ProviderError as bad:
                box["error"] = bad
                return
            except Exception:
                pass
            finally:
                try:
                    exc.close()
                except Exception:
                    pass
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            box["http"] = _HTTPError(exc.code, retry_after, detail)
        except Exception as exc:
            box["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(max(0.0, deadline - time.monotonic()))
    if thread.is_alive():
        raise ProviderError(f"provider timeout after {timeout_s:g}s")
    if "http" in box:
        return box["http"]
    if "error" in box:
        raise box["error"]
    return box["body"]


def _attempt(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    deadline: float,
    timeout_s: float,
) -> bytes:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    opener = urllib.request.build_opener(_NoRedirect(), _KeyProxyGuard())
    try:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ProviderError(f"provider timeout after {timeout_s:g}s")
        result = _exchange(opener, request, deadline, timeout_s)
        if isinstance(result, _HTTPError):
            raise result
        return result
    except (TimeoutError, socket.timeout):
        raise ProviderError(f"provider timeout after {timeout_s:g}s") from None
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise ProviderError(f"provider timeout after {timeout_s:g}s") from None
        raise ProviderError(f"provider endpoint unreachable: {exc.reason}") from None
    except http.client.IncompleteRead:
        raise ProviderError("provider reply was truncated") from None
    except (OSError, http.client.HTTPException) as exc:
        raise ProviderError(f"provider endpoint unreachable: {exc}") from None
    except ValueError as exc:
        raise ProviderError(f"provider request is invalid: {exc}") from None


def _retry_delay(value: str | None) -> float:
    """Seconds from Retry-After (a number or an HTTP date); 0 when absent or unreadable."""
    if not value:
        return 0.0
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return 0.0
    if when is None:
        return 0.0
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def _redact_forms(key: str) -> set[str]:
    """The key in raw, JSON, percent and base64 echo forms."""
    escaped = json.dumps(key)[1:-1]
    forms = {key, escaped}
    for quote in (
        urllib.parse.quote,
        lambda value: urllib.parse.quote(value, safe=""),
        urllib.parse.quote_plus,
    ):
        try:
            forms.add(quote(key))
        except UnicodeError:
            pass
    for form in list(forms):
        forms.add(re.sub(r"%[0-9A-F]{2}", lambda m: m.group(0).lower(), form))
        for plus in ("+", "\\u002B", "\\u002b"):
            escaped_plus = form.replace("+", plus)
            forms.update({escaped_plus, escaped_plus.replace("/", "\\/")})
    return {form for form in forms if form}


_JSON_ESCAPE = {"\\": "\\\\", '"': '\\"', "/": "\\/"}


def _key_pattern(key: str) -> re.Pattern[str]:
    """The key with each character raw or in a JSON/HTML escape, in any mix."""
    parts = []
    for ch in key:
        code = ord(ch)
        alternatives = [f"\\\\u{code:04X}", f"\\\\u{code:04x}", re.escape(ch)]
        if ch in _JSON_ESCAPE:
            alternatives.append(re.escape(_JSON_ESCAPE[ch]))
        parts.append("(?:" + "|".join(alternatives) + ")")
    return re.compile("".join(parts))


def _redact(text: str, key: str) -> str:
    """Remove the key in its raw, JSON/HTML-escaped, percent and base64 echo forms."""
    if not key:
        return text
    for form in sorted(_redact_forms(key), key=len, reverse=True):
        text = text.replace(form, "[redacted]")
    text = _key_pattern(key).sub("[redacted]", text)
    escaped = json.dumps(key)[1:-1]
    needles = {
        key.encode("utf-8", "surrogatepass"),
        escaped.encode("utf-8", "surrogatepass"),
    }

    def basic(match: re.Match[str]) -> str:
        token = match.group(0)
        try:
            decoded = base64.b64decode(
                token + "=" * (-len(token) % 4), altchars=b"-_", validate=True
            )
        except (TypeError, ValueError):
            return token
        return "[redacted]" if any(needle in decoded for needle in needles) else token

    return _B64_RUN.sub(basic, text)


def _call(
    url: str, payload: dict[str, Any], headers: dict[str, str], timeout_s: float, key: str
) -> bytes:
    """POST once, retry a 429/5xx once, and keep the whole call inside ``timeout_s``."""
    deadline = time.monotonic() + timeout_s
    retried = False
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ProviderError(f"provider timeout after {timeout_s:g}s")
        try:
            return _attempt(url, payload, headers, deadline, timeout_s)
        except _HTTPError as exc:
            if 300 <= exc.code < 400:
                raise ProviderError(
                    f"provider endpoint returned HTTP {exc.code}; redirects are not followed"
                ) from None
            message = f"provider endpoint returned HTTP {exc.code}"
            detail = " ".join(_redact(exc.detail, key).split())
            if detail:
                message += f": {detail[:300]}"
            if exc.code != 429 and not 500 <= exc.code < 600:
                raise ProviderError(message) from None
            if retried:
                raise ProviderError(message + " (after one retry)") from None
            delay = _retry_delay(exc.retry_after)
            if delay >= deadline - time.monotonic():
                raise ProviderError(message + " (Retry-After is longer than the timeout)") from None
            if delay > 0:
                time.sleep(delay)
            retried = True


# --------------------------------------------------------------------- replies


def _count(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value if value < _MAX_TOKENS else None


def _generic_tokens(usage: Any) -> tuple[int, int, bool]:
    """Token counts from either OpenAI (prompt/completion) or generic (input/output) names."""
    if not isinstance(usage, dict):
        return 0, 0, False
    prompt = _count(usage.get("input_tokens"))
    if prompt is None:
        prompt = _count(usage.get("prompt_tokens"))
    completion = _count(usage.get("output_tokens"))
    if completion is None:
        completion = _count(usage.get("completion_tokens"))
    return prompt or 0, completion or 0, prompt is not None and completion is not None


def _reply_tail(
    data: dict[str, Any], answer: str, configured_model: str
) -> tuple[str, str | None, int, int, bool]:
    model = data.get("model") if isinstance(data.get("model"), str) else configured_model or None
    prompt, completion, known = _generic_tokens(data.get("usage"))
    return answer, model, prompt, completion, known


def _openai_reply(data: Any, configured_model: str) -> tuple[str, str | None, int, int, bool]:
    if not isinstance(data, dict):
        raise ProviderError("provider reply is not a JSON object")
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ProviderError("provider reply has no choices")
    message = choices[0].get("message")
    answer = message.get("content") if isinstance(message, dict) else None
    if not isinstance(answer, str):
        raise ProviderError("provider reply has no message content")
    return _reply_tail(data, answer, configured_model)


def _http_reply(data: Any, configured_model: str) -> tuple[str, str | None, int, int, bool]:
    if not isinstance(data, dict):
        raise ProviderError("provider reply is not a JSON object")
    answer = data.get("answer")
    if not isinstance(answer, str):
        raise ProviderError("provider reply has no string 'answer'")
    return _reply_tail(data, answer, configured_model)


def _cost(
    price_input: float | None,
    price_output: float | None,
    prompt: int,
    completion: int,
    known: bool,
) -> float | None:
    """USD from token counts; None when the price or the usage is unknown (never 0)."""
    if not known or price_input is None or price_output is None:
        return None
    return (prompt * price_input + completion * price_output) / 1_000_000


# ------------------------------------------------------------------------ main


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if not math.isfinite(args.timeout_s) or args.timeout_s <= 0:
        parser.error("--timeout-s must be > 0")
    for price in (args.price_input, args.price_output):
        if price is not None and (not math.isfinite(price) or price < 0):
            parser.error("price must be >= 0")

    key = ""
    try:
        key = _read_key(args.api_key_env)
        _refuse_insecure_http(args.base_url, key, args.allow_insecure_http)
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        task = _task_value(args.task, args.scenario)
        task_text = _text(task)
        if args.type == "openai":
            messages = []
            if args.system:
                messages.append({"role": "system", "content": args.system})
            messages.append({"role": "user", "content": task_text})
            payload: dict[str, Any] = {"model": args.model, "messages": messages}
            url = args.base_url.rstrip("/") + "/chat/completions"
        else:
            payload = {
                "task": task,
                "system": args.system,
                "model": args.model,
                "scenario": args.scenario,
                "seed": args.seed,
            }
            url = args.base_url

        started = time.perf_counter()
        raw = _call(url, payload, headers, args.timeout_s, key)
        latency = time.perf_counter() - started
        try:
            data = json.loads(raw)
        except (ValueError, RecursionError):
            raise ProviderError("provider reply is not JSON") from None

        if args.type == "openai":
            answer, model, prompt, completion, known = _openai_reply(data, args.model)
        else:
            answer, model, prompt, completion, known = _http_reply(data, args.model)

        write_trace(
            args.out,
            TraceRecord(
                task=_redact(task_text, key),
                answer=_redact(answer, key),
                agent=f"provider:{args.type}",
                scenario=_redact(args.scenario, key),
                model=_redact(model, key) if model else model,
                input_tokens=prompt,
                output_tokens=completion,
                cost_usd=_cost(args.price_input, args.price_output, prompt, completion, known),
                latency_s=latency,
            ),
        )
    except (ProviderError, OSError) as exc:
        sys.stderr.write(f"fault-matrix provider: {_redact(str(exc), key)}\n")
        return 1
    return 0
