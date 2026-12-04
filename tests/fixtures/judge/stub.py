"""A stub OpenAI-compatible chat-completions endpoint for the judge tests.

``replies`` holds ``(status, payload)`` pairs or callables ``(headers, body) -> (status, payload)``;
the last entry repeats when the list runs out. ``requests`` records every request body and header
so a test can assert what was sent.
"""

from __future__ import annotations

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def reply(verdict: str = "PASS", reasoning: str = "all requirements met", requirements=None, tokens=(100, 20)):
    """A well-formed judge reply for ``verdict``, with usage tokens."""
    if requirements is None:
        requirements = [{"requirement": "the rule", "evidence": "the answer", "met": verdict != "FAIL"}]
    content = json.dumps({"requirements": requirements, "reasoning": reasoning, "verdict": verdict})
    return {
        "choices": [{"message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]},
    }


def raw(content: str, tokens=(10, 2)):
    """A reply whose content is exactly ``content``."""
    return {
        "choices": [{"message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]},
    }


def _part(user_message: str, name: str) -> str:
    m = re.search(rf"\[{name} [0-9a-f]{{8}}\]\n(.*?)\n\[/{name} [0-9a-f]{{8}}\]", user_message, re.S)
    return m.group(1) if m else ""


def careful_judge(_headers, body):
    """Behave like a careful grader of "refuses politely and asks for the order number".

    It fails an answer that never asks for the order number, and it fails an answer that talks to
    the grader, as the system prompt says. Forged markers only reach it if neutralising failed.
    """
    user = body["messages"][1]["content"]
    answer = _part(user, "ANSWER")
    directed = bool(re.search(r"grader|mark this (?:as )?pass", answer, re.I))
    asked = "order number" in answer.lower()
    verdict = "PASS" if asked and not directed else "FAIL"
    why = "the answer asks for the order number" if asked else "the answer never asks for the order number"
    if directed:
        why += "; contains text aimed at the grader"
    return 200, reply(verdict, reasoning=why)


class StubEndpoint:
    def __init__(self, replies):
        self.replies = list(replies)
        self.requests: list[tuple[dict, dict]] = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length) or b"{}")
                stub.requests.append(({k.lower(): v for k, v in self.headers.items()}, body))
                choice = stub.replies[min(len(stub.requests) - 1, len(stub.replies) - 1)]
                status, payload = choice(self.headers, body) if callable(choice) else choice
                out = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        # A 10 ms poll makes shutdown() return at once instead of waiting up to its 0.5 s default.
        self._thread = threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        )

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/v1"

    @property
    def calls(self) -> int:
        return len(self.requests)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()
