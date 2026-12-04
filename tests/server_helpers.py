"""Standard-library helpers for the M4a server API tests.

One real uvicorn server on a pre-bound 127.0.0.1 socket in a thread, spoken to
with http.client (no httpx, no TestClient), and one hand-made version-3
results file with numbers known by hand.
"""

from __future__ import annotations

import http.client
import json
import logging
import re
import socket
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import uvicorn

import fault_matrix.web
from fault_matrix.metrics import metric_info
from fault_matrix.results import write_results
from fault_matrix.server.api import asgi_app
from fault_matrix.server.loading import SnapshotStore, load_snapshot

TEST_TOKEN = "test-token-abc123"
WEB_DIST = Path(fault_matrix.web.__file__).parent / "dist"

_SCRIPT_SRC = re.compile(r"""<script\b[^>]*\bsrc\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


def dist_files() -> list[Path]:
    """Every file the server can serve from the packaged dist folder."""
    return sorted(path for path in WEB_DIST.rglob("*") if path.is_file())


def entry_script() -> str:
    """URL path of the first <script src=...> in dist/index.html, always starting with '/'.

    Works for the placeholder ("app.js" -> "/app.js") and for a hashed build
    ("/assets/index-XXXX.js" stays as it is).
    """
    text = (WEB_DIST / "index.html").read_text(encoding="utf-8")
    match = _SCRIPT_SRC.search(text)
    assert match is not None, "dist/index.html has no <script src=...>"
    src = match.group(1)
    return src if src.startswith("/") else "/" + src


_SCENARIO_SET = {
    "label": "on your scenario set",
    "lower": 0.9,
    "upper": 1.0,
    "n": 12,
    "k": 0.0,
    "factor_up": 1.5,
    "factor_low": 0.5,
}
_POPULATION = {
    "label": "on tasks like these",
    "lower": 0.85,
    "upper": 1.0,
    "n": 24,
    "k": 0.0,
    "factor_up": 1.5,
    "factor_low": 0.5,
}


@dataclass(frozen=True)
class Reply:
    """One HTTP response read into memory."""

    status: int
    headers: list[tuple[str, str]]
    body: bytes

    def header(self, name: str) -> str | None:
        values = self.headers_named(name)
        return values[0] if values else None

    def headers_named(self, name: str) -> list[str]:
        wanted = name.lower()
        return [value for key, value in self.headers if key.lower() == wanted]

    def json(self) -> Any:
        return json.loads(self.body)

    @property
    def text(self) -> str:
        return self.body.decode("utf-8")


class LiveServer:
    """The real ASGI app served by uvicorn on a free 127.0.0.1 port."""

    def __init__(self, path: Path, token: str = TEST_TOKEN) -> None:
        self.path = Path(path)
        self.token = token
        self.store = SnapshotStore(self.path, load_snapshot(self.path))
        self.log = logging.getLogger("fault_matrix.server.test")
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(64)
        self.port = self.sock.getsockname()[1]
        app = asgi_app(self.store, token, self.port, self.log)
        config = uvicorn.Config(
            app,
            log_level="warning",
            access_log=False,
            log_config=None,
            lifespan="off",
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(
            target=self._server.run, kwargs={"sockets": [self.sock]}, daemon=True
        )
        self._thread.start()
        deadline = time.monotonic() + 10.0
        while not self._server.started and time.monotonic() < deadline:
            time.sleep(0.01)
        if not self._server.started:
            raise RuntimeError("test server did not start")

    @property
    def host(self) -> str:
        return f"127.0.0.1:{self.port}"

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=10)
        self.sock.close()

    def request(
        self,
        path: str,
        method: str = "GET",
        *,
        headers: dict[str, str] | None = None,
        body: bytes | str | None = None,
        cookie: str | None = None,
        bearer: str | None = None,
        host: str | None = None,
    ) -> Reply:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        sent = {"Host": self.host if host is None else host}
        if cookie is not None:
            sent["Cookie"] = f"fm_session={cookie}"
        if bearer is not None:
            sent["Authorization"] = f"Bearer {bearer}"
        if headers:
            sent.update(headers)
        try:
            conn.request(method, path, body=body, headers=sent)
            response = conn.getresponse()
            return Reply(response.status, response.getheaders(), response.read())
        finally:
            conn.close()


def _leaderboard_row(
    config_id: str,
    options: dict[str, str],
    rank: int,
    tie_group: int,
    all_met: bool,
    correctness: float,
    monthly_cost: float | None,
    musts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "config_id": config_id,
        "options": options,
        "rank": rank,
        "tie_group": tie_group,
        "all_met": all_met,
        "metrics": {
            "correctness": correctness,
            "consistency": 1.0,
            "violation_rate": 0.0,
            "calls_per_run": 2.0,
            "cost_per_run_usd": 0.003,
            "monthly_cost_usd": monthly_cost,
            "latency_mean_s": 0.5,
            "latency_p95_s": 0.9,
            "net_value_per_month": 1000.0,
        },
        "intervals": {
            "correctness": [0.9, 1.0],
            "consistency": [0.99, 1.0],
            "violation_rate": [0.0, 0.02],
            "calls_per_run": [2.0, 2.0],
            "cost_per_run_usd": [0.002, 0.004],
            "monthly_cost_usd": (
                None if monthly_cost is None else [monthly_cost - 1.0, monthly_cost + 1.0]
            ),
            "latency_mean_s": [0.4, 0.6],
            "latency_p95_s": None,
            "net_value_per_month": [990.0, 1010.0],
        },
        "musts": list(musts or []),
        "se": {"correctness": 0.01},
    }


def handmade_results() -> dict[str, Any]:
    """A version-3 results document whose numbers are small and known by hand.

    Leaderboard: cfg-a 0.98/$30, cfg-b 0.95/$20, cfg-c 0.93/no cost, cfg-d 0.80/$40.
    Incumbent cfg-inc (0.90/$25) is not on the leaderboard; cfg-e was never measured.
    """
    correctness_must = {
        "must": "correctness",
        "status": "met",
        "point": 0.98,
        "lo": 0.9,
        "hi": 1.0,
        "runs_needed": None,
        "note": None,
        "scope": "scenario_set",
        "scope_label": "on your scenario set",
        "bad_limit": 0.15,
        "bounds": {"scenario_set": _SCENARIO_SET, "population": _POPULATION},
        "warnings": [],
    }
    consistency_must = {
        "must": "consistency",
        "status": "met",
        "point": 1.0,
        "lo": None,
        "hi": None,
        "runs_needed": None,
        "note": None,
        "scope": None,
        "scope_label": None,
        "bad_limit": None,
        "bounds": None,
        "warnings": [],
    }
    options_a = {"harness": "own", "model": "m-a"}
    return {
        "schema_version": 3,
        "inputs": {
            "sha256": {"demand": "d0", "matrix": "m0"},
            "demand": {"volume_per_month": 10000},
            "weights": {"scn-1": 0.5, "scn-2": 0.5},
            "race": ["scn-1"],
            "held_out": ["scn-2"],
            "seed": 7,
            "faultgate_version": "0.5.0",
            "fault_matrix_version": "0.1.0",
            "created_utc": "2026-11-15T00:00:00+00:00",
        },
        "counts": {
            "combinations": 6,
            "removed_by_fact_must": [{"count": 1, "rule": "model in [m-z]"}],
            "removed_by_exclude": 1,
            "configurations": 6,
            "incompatible_smoke": 1,
            "race_scenarios": 1,
            "held_out_scenarios": 1,
            "runs_race": 5,
            "runs_confirm": 2,
            "runs_started": 0,
            "runs_cached": 5,
        },
        "outcome": "RECOMMEND",
        "recommendation": {
            "config_id": "cfg-a",
            "options": options_a,
            "keep_incumbent": False,
            "message": "RECOMMEND cfg-a",
        },
        "confirmation": {
            "verdict": "SHIP",
            "baseline": "cfg-inc",
            "message": "held-out ok",
            "compare": {"checks": {"policy": {"candidate": 0.0, "baseline": 0.0}}},
        },
        "leaderboard": [
            _leaderboard_row(
                "cfg-a", options_a, 1, 1, True, 0.98, 30.0, [correctness_must, consistency_must]
            ),
            _leaderboard_row("cfg-b", {"harness": "own", "model": "m-b"}, 2, 1, True, 0.95, 20.0),
            _leaderboard_row("cfg-c", {"harness": "own", "model": "m-c"}, 3, 2, False, 0.93, None),
            _leaderboard_row("cfg-d", {"harness": "own", "model": "m-d"}, 4, 3, True, 0.80, 40.0),
        ],
        "incumbent": _leaderboard_row(
            "cfg-inc", {"harness": "legacy", "model": "m-inc"}, 0, 0, True, 0.90, 25.0
        ),
        "factor_effects": {
            "factors": {"model": {"by_option": {"m-a": 0.98, "m-b": 0.95}, "range": 0.03}},
            "metric": "correctness",
            "note": "indicative",
        },
        "search_log": {
            "cfg-a": {"status": "survived", "round": 2, "reason": "survived"},
            "cfg-b": {"status": "stopped", "round": 1, "reason": "stopped: interval clear"},
            "cfg-c": {"status": "excluded", "round": None, "reason": "exclude {'model': 'm-c'}"},
            "cfg-d": {"status": "budget-cut", "round": None, "reason": "budget stop"},
            "cfg-e": {
                "status": "proposed",
                "round": None,
                "reason": "proposed",
                "trials": 3,
            },
            "cfg-zz": {"status": "not_run", "round": None, "reason": "not run"},
        },
        "records": [
            {
                "config_id": "cfg-a",
                "scenario": "scn-1",
                "seed": 0,
                "error": None,
                "success": 1,
                "violation": 0,
                "calls": 2,
                "cost_usd": 0.003,
                "latency_s": 0.5,
                "checks_fired": ["abstention"],
            },
            {
                "config_id": "cfg-a",
                "scenario": "scn-1",
                "seed": 1,
                "error": None,
                "success": 1,
                "violation": 0,
                "calls": 2,
                "cost_usd": 0.003,
                "latency_s": 0.5,
                "checks_fired": ["abstention", "policy"],
            },
            {
                "config_id": "cfg-a",
                "scenario": "scn-2",
                "seed": 0,
                "error": None,
                "success": 0,
                "violation": 1,
                "calls": 2,
                "cost_usd": 0.003,
                "latency_s": 0.5,
                "checks_fired": ["policy"],
            },
            {
                "config_id": "cfg-b",
                "scenario": "scn-1",
                "seed": 0,
                "error": "boom",
                "success": 0,
                "violation": 0,
                "calls": 0,
                "cost_usd": None,
                "latency_s": None,
                "checks_fired": [],
            },
            {
                "config_id": "cfg-e",
                "scenario": "scn-1",
                "seed": 0,
                "error": None,
                "success": 1,
                "violation": 0,
                "calls": 2,
                "cost_usd": 0.003,
                "latency_s": 0.5,
                "checks_fired": [],
            },
        ],
        "warnings": ["only one configuration was fully measured"],
        "provisional": True,
        "searcher": {
            "name": "racing",
            "version": None,
            "seed": 7,
            "reason": None,
            "stop_reason": "budget",
            "seconds_per_trial": None,
        },
        "headline": {
            "config_id": "cfg-a",
            "label": "held-out (confirmation runs only)",
            "scenarios": 2,
            "runs": 4,
            "metrics": {
                "correctness": 0.97,
                "consistency": 1.0,
                "violation_rate": 0.0,
                "calls_per_run": 2.0,
                "cost_per_run_usd": 0.003,
                "monthly_cost_usd": 30.0,
                "latency_mean_s": 0.5,
                "latency_p95_s": 0.9,
                "net_value_per_month": 1000.0,
            },
            "rate_needs": {
                "correctness": {
                    "limit": 0.15,
                    "alpha": 0.05,
                    "deciding_scope": "scenario_set",
                    "scope_label": "on your scenario set",
                    "status": "met",
                    "scenario_set": _SCENARIO_SET,
                    "population": _POPULATION,
                }
            },
        },
        "headline_note": None,
        "holdout_needs": [
            {
                "metric": "correctness",
                "limit": 0.15,
                "alpha": 0.05,
                "scope": "scenario_set",
                "scope_label": "on your scenario set",
                "status": "met",
                "lower": 0.9,
                "upper": 1.0,
                "needed": None,
                "unit": "runs",
                "note": None,
            }
        ],
        "diagnostics": {
            "recommended": {
                "race": {
                    "sigma_w2": 0.01,
                    "tau2": 0.02,
                    "icc": 0.667,
                    "design_effect": 1.667,
                    "scenarios": 2,
                    "seeds": 2,
                },
                "held_out": None,
            },
            "incumbent": None,
            "pairing": None,
        },
        "selection_note": {"optimism": 0.05, "z_K": 2.5, "K": 4, "label": "indicative"},
        "configurations": [
            {
                "config_id": "cfg-a",
                "options": options_a,
                "facts": {"harness": {"async": True}, "model": {"size": 7}},
                "excluded": False,
            },
            {
                "config_id": "cfg-b",
                "options": {"harness": "own", "model": "m-b"},
                "facts": {"harness": {"async": True}, "model": {"size": 3}},
                "excluded": False,
            },
            {
                "config_id": "cfg-c",
                "options": {"harness": "own", "model": "m-c"},
                "facts": {"harness": {"async": True}, "model": {"size": 3}},
                "excluded": True,
            },
            {
                "config_id": "cfg-d",
                "options": {"harness": "own", "model": "m-d"},
                "facts": {"harness": {"async": False}, "model": {"size": 1}},
                "excluded": False,
            },
            {
                "config_id": "cfg-e",
                "options": {"harness": "own", "model": "m-e"},
                "facts": {"harness": {"async": True}, "model": {"size": 1}},
                "excluded": False,
            },
            {
                "config_id": "cfg-inc",
                "options": {"harness": "legacy", "model": "m-inc"},
                "facts": {"harness": {"async": False}, "model": {"size": 3}},
                "excluded": False,
            },
        ],
        "metrics": metric_info(),
    }


def write_handmade(path: Path) -> Path:
    """Write the hand-made document through the real results writer."""
    write_results(path, handmade_results())
    return path


__all__ = [
    "LiveServer",
    "Reply",
    "TEST_TOKEN",
    "dist_files",
    "entry_script",
    "handmade_results",
    "write_handmade",
]
