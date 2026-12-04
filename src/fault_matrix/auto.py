"""The auto searcher rule: SMAC above a measured grid size, from the M3 benchmark."""

from __future__ import annotations

from typing import Any

AUTO_SMAC_ABOVE: int | None = None  # from bench/results-2026-11-15.json: SMAC never met the auto rule (false-drop 91-100% on every grid), so auto is racing for every size (tests/test_auto.py recomputes this)

WARNING_NO_SMAC = "warning: auto chose smac but SMAC3 is not installed; using racing"


def choose(n_configs: int, smac_installed: bool) -> tuple[str, str, str | None]:
    """Return (searcher, reason, warning) for auto on n_configs configurations after smoke."""
    if AUTO_SMAC_ABOVE is None:
        return "racing", "auto: no threshold set (racing)", None
    if n_configs <= AUTO_SMAC_ABOVE:
        return "racing", f"auto: {n_configs} configurations <= threshold {AUTO_SMAC_ABOVE}", None
    reason = f"auto: {n_configs} configurations > threshold {AUTO_SMAC_ABOVE}"
    if not smac_installed:
        return "racing", reason, WARNING_NO_SMAC
    return "smac", reason, None


def _val(entry: Any, key: str) -> float | None:
    if isinstance(entry, dict):
        v = entry.get(key)
        return float(v) if v is not None else None
    if isinstance(entry, (int, float)):
        return float(entry)
    return None


def threshold_from_bench(doc: dict) -> int | None:
    """Return the configurations of the smallest benchmark grid where SMAC meets the auto criteria.

    Auto picks smac for configurations > that value. Returns None when it never holds.

    Criteria on a grid (all must hold):
      - smac median runs <= 0.80 * racing median runs
      - smac true_best rate >= racing true_best rate - 0.02
      - smac false_drop rate <= 0.05
      - smac must_breaker rate <= 0.05 (point rates)
    """
    grids = sorted(doc.get("grids", []), key=lambda g: g["configurations"])
    for g in grids:
        searchers = g.get("searchers", {})
        racing = searchers.get("racing")
        smac = searchers.get("smac")
        if not racing or not smac:
            continue

        r_runs = _val(racing.get("runs_used"), "median")
        s_runs = _val(smac.get("runs_used"), "median")
        r_tb = _val(racing.get("true_best_found") or racing.get("true_best"), "rate")
        s_tb = _val(smac.get("true_best_found") or smac.get("true_best"), "rate")
        s_fd = _val(smac.get("false_drop"), "rate")
        s_mb = _val(
            smac.get("must_breaker_recommended") or smac.get("must_breaker"), "rate"
        )

        if None in (r_runs, s_runs, r_tb, s_tb, s_fd, s_mb):
            continue

        if (
            s_runs <= 0.80 * r_runs + 1e-9
            and s_tb >= r_tb - 0.02 - 1e-9
            and s_fd <= 0.05 + 1e-9
            and s_mb <= 0.05 + 1e-9
        ):
            return g["configurations"]

    return None
