"""Held-out confirmation: the candidate against the incumbent through faultgate compare (B10)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Literal

from faultgate.compare import compare as faultgate_compare


@dataclass
class Confirmation:
    verdict: Literal["SHIP", "REVIEW", "BLOCK", "SKIPPED"]
    recommend: str | None
    keep_incumbent: bool
    message: str
    compare: dict | None
    baseline: str | None  # baseline config id used
    candidate: str | None = None  # the candidate that was compared (or not confirmed)


def _reason_lines(result: dict) -> list[str]:
    """Policy violations and WORSE dimensions, one ASCII line each."""
    lines = []
    violations = result["safety"]["violations"]
    if violations:
        lines.append(f"policy violations: {violations}")
    for name, entry in result["dimensions"].items():
        if entry["gates"] and entry["label"] == "WORSE":
            lines.append(f"{name}: WORSE, delta {entry['delta']}, budget {entry['budget']}")
    return lines


def _inconclusive_lines(result: dict) -> list[str]:
    return [
        f"{name}: INCONCLUSIVE, scenarios needed: {entry['scenarios_needed']}"
        for name, entry in result["dimensions"].items()
        if entry["gates"] and entry["label"] == "INCONCLUSIVE"
    ]


def confirm(
    candidate: str,
    incumbent: str | None,
    runner_up: str | None,
    side_of: Callable[[str], list[tuple]],
    seed: int,
    compare: Callable[..., dict] = faultgate_compare,
    *,
    judge_gate: dict | None = None,
) -> Confirmation:
    """Compare the candidate with the baseline on held-out runs.

    ``judge_gate`` is ``judge.ship_gate(calibration)`` whenever a judge graded the run (its
    no-file form included) and is omitted when no judge was configured: a judge whose gate
    fails caps SHIP at REVIEW, and the message carries the gate's reason (rule g).
    """
    if incumbent is not None and candidate == incumbent:
        return Confirmation(
            "SKIPPED", incumbent, True, "SKIPPED: keep the incumbent", None, None, candidate
        )

    baseline = incumbent if incumbent is not None else runner_up
    if baseline is None:
        return Confirmation(
            "SKIPPED",
            candidate,
            False,
            "SKIPPED: not confirmed: no runner-up",
            None,
            None,
            candidate,
        )

    sides = {"baseline": side_of(baseline), "candidate": side_of(candidate)}
    for label, side in sides.items():
        if len(side) < 2:
            keep = incumbent if incumbent is not None else None
            return Confirmation(
                "SKIPPED",
                keep,
                incumbent is not None,
                f"SKIPPED: not confirmed: {label} has fewer than 2 complete held-out runs",
                None,
                baseline,
                candidate,
            )

    try:
        result = compare(sides["baseline"], sides["candidate"], seed=seed)
    except ValueError as exc:
        keep = incumbent if incumbent is not None else None
        return Confirmation(
            "SKIPPED",
            keep,
            incumbent is not None,
            f"SKIPPED: not confirmed: {exc}",
            None,
            baseline,
            candidate,
        )
    verdict = result["verdict"]

    if verdict == "SHIP":
        message = f"SHIP: recommend {candidate} over {baseline}"
    elif verdict == "REVIEW":
        if incumbent is None:
            message = "\n".join(
                [f"REVIEW: {candidate} leads {baseline} but the independent test could not separate them"]
                + _inconclusive_lines(result)
            )
        else:
            message = "\n".join(
                [f"REVIEW: keep the incumbent {incumbent}", f"candidate {candidate} is promising"]
                + _inconclusive_lines(result)
            )
    else:  # BLOCK
        head = f"BLOCK: keep the incumbent {incumbent}" if incumbent is not None else "BLOCK: no confident winner"
        message = "\n".join([head] + _reason_lines(result))

    if verdict == "SHIP" and judge_gate is not None and not judge_gate.get("allow_ship"):
        # Rule g: a judge we cannot prove is not evidence, so SHIP is at most REVIEW,
        # and the reason names the number.
        verdict = "REVIEW"
        message = "\n".join(
            [
                f"REVIEW: {candidate} leads {baseline} but the judge gate did not allow SHIP",
                judge_gate.get("reason") or "judge not proven",
            ]
        )

    if verdict == "SHIP":
        recommend, keep_incumbent = candidate, False
    elif verdict == "BLOCK":
        recommend, keep_incumbent = (incumbent, True) if incumbent is not None else (None, False)
    else:  # REVIEW
        recommend, keep_incumbent = (incumbent, True) if incumbent is not None else (candidate, False)

    return Confirmation(verdict, recommend, keep_incumbent, message, result, baseline, candidate)
