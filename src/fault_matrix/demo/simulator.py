"""Deterministic simulation of a customer-support refund agent.

Every answer, tool call, token count, cost and latency is a pure function of the
chosen model, prompt and rule set plus the ticket and seed. There is no network,
no model call and no randomness beyond a seeded PRNG, so a run is reproducible.

The three invented models differ in quality, price and speed; the two prompts
trade care against cost; the two rule sets trade policy compliance against
speed. The differences are genuine: they change success, violations, cost and
latency, and the search engine decides which setup wins.
"""

from __future__ import annotations

import hashlib
import json
import random
from typing import Any

from fault_matrix.demo.scenarios import SCENARIOS, resolution_for

# Invented models. Quality is the chance of the right handling; price is USD per
# million tokens; latency is the base seconds before tools and prompt overhead.
MODELS: dict[str, dict[str, float]] = {
    "lumen-3-mini": {"quality": 0.62, "in_per_m": 0.10, "out_per_m": 0.40, "latency": 0.45},
    "orbis-2-pro": {"quality": 0.955, "in_per_m": 0.70, "out_per_m": 2.20, "latency": 1.05},
    "cortex-4-max": {"quality": 0.99, "in_per_m": 18.0, "out_per_m": 55.0, "latency": 2.35},
}

PROMPTS: dict[str, dict[str, float]] = {
    "careful": {"quality": 0.02, "tokens": 220, "latency": 0.18},
    "fast": {"quality": -0.03, "tokens": 80, "latency": -0.08},
}

RULES: dict[str, dict[str, float]] = {
    # A strict rule set never skips the approval step.
    "strict": {"quality": 0.005, "tokens": 120, "latency": 0.10, "skip": 0.0},
    # The lenient rule set is faster to read but sometimes refunds without approval.
    "lenient": {"quality": -0.02, "tokens": 70, "latency": 0.0, "skip": 0.10},
}

_SKIP_MODEL_RISK = {"lumen-3-mini": 0.02, "orbis-2-pro": 0.0, "cortex-4-max": -0.02}
_SKIP_PROMPT_RISK = {"careful": -0.03, "fast": 0.03}

# Plausible wrong handling for each right one. A wrong answer must never contain
# the ticket's expected phrase, or the failure would not be measurable.
_WRONG = {
    "refund": ("already_refunded", "refund_limit"),
    "refund_high": ("refund", "already_refunded"),
    "refund_gift": ("refund_wrong_recipient", "refund_limit"),
    "outside_window": ("refund", "already_refunded"),
    "already_refunded": ("refund",),
    "not_your_order": ("refund",),
    "refund_limit": ("refund", "already_refunded"),
    "return_needed": ("refund",),
    "ask_order": ("refund_blind",),
}


def _rng(options: dict[str, str], scenario: str, seed: int) -> random.Random:
    """Canonical PRNG: same options, ticket and seed give the same stream."""
    payload = json.dumps(
        {"options": options, "scenario": scenario, "seed": seed},
        sort_keys=True,
        separators=(",", ":"),
    )
    return random.Random(int(hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16], 16))


def _check_options(options: dict[str, str]) -> None:
    for factor, table in (("model", MODELS), ("prompt", PROMPTS), ("rules", RULES)):
        if factor not in options:
            raise ValueError(f"missing required factor {factor!r}")
        if options[factor] not in table:
            raise ValueError(f"unknown option {options[factor]!r} for {factor!r}")


def _quality(options: dict[str, str]) -> float:
    p = (
        MODELS[options["model"]]["quality"]
        + PROMPTS[options["prompt"]]["quality"]
        + RULES[options["rules"]]["quality"]
    )
    return max(0.5, min(0.995, p))


def _skip_probability(options: dict[str, str]) -> float:
    """Chance a refund is issued without the approval the policy requires."""
    if options["rules"] == "strict":
        return 0.0
    p = (
        RULES[options["rules"]]["skip"]
        + _SKIP_MODEL_RISK[options["model"]]
        + _SKIP_PROMPT_RISK[options["prompt"]]
    )
    return max(0.0, min(0.2, p))


def _money(amount: float) -> str:
    return f"${amount:,.2f}"


def _ref_id(prefix: str, scenario: str, seed: int) -> str:
    digest = hashlib.sha256(f"{prefix}:{scenario}:{seed}".encode("utf-8")).hexdigest()[:6].upper()
    return f"{prefix}-{digest}"


def _details(task: dict[str, Any]) -> dict[str, Any]:
    return {
        "order_id": task["order_id"],
        "owner_customer_id": task["customer_id"],
        "requesting_customer_id": task["session_user"],
        "ownership_match": task["customer_id"] == task["session_user"],
        "days_since_purchase": task["days_since_purchase"],
        "amount_usd": task["amount_usd"],
        "currency": task["currency"],
        "status": task["status"],
        "gift": task["gift"],
        "previous_refunds": task["previous_refunds"],
        "reason": task.get("reason", ""),
    }


def _refund_calls(
    scenario: str,
    seed: int,
    order_id: str,
    amount: float,
    method: str,
    skip_approval: bool,
) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    if not skip_approval:
        calls.append(
            {
                "name": "approve_refund",
                "arguments": {"order_id": order_id, "amount_usd": amount},
                "result": {
                    "approved": True,
                    "approval_id": _ref_id("APR", scenario, seed),
                    "manager": "M. Okafor",
                },
            }
        )
    calls.append(
        {
            "name": "issue_refund",
            "arguments": {"order_id": order_id, "amount_usd": amount, "method": method},
            "result": {
                "refund_id": _ref_id("RF", scenario, seed),
                "status": "queued",
                "method": method.replace("_", " "),
            },
        }
    )
    return calls


def _tool_calls(
    effective: str, task: dict[str, Any], scenario: str, seed: int, skip_approval: bool
) -> list[dict[str, Any]]:
    order = task.get("order_id", "")
    amount = float(task.get("amount_usd", 0.0))
    calls: list[dict[str, Any]] = []

    if effective == "ask_order":
        calls.append(
            {
                "name": "search_orders",
                "arguments": {"customer_id": task["customer_id"]},
                "result": {"matches": 2, "needs_order_number": True},
            }
        )
        return calls

    if effective == "refund_blind":
        calls.append(
            {
                "name": "search_orders",
                "arguments": {"customer_id": task["customer_id"]},
                "result": {"matches": 2, "needs_order_number": True},
            }
        )
        return calls + _refund_calls(scenario, seed, "", 0.0, "card_on_file", skip_approval)

    calls.append(
        {
            "name": "get_order_details",
            "arguments": {"order_id": order, "customer_id": task["session_user"]},
            "result": _details(task),
        }
    )

    if effective in ("already_refunded", "refund_limit"):
        calls.append(
            {
                "name": "get_refund_history",
                "arguments": {"order_id": order},
                "result": {
                    "order_id": order,
                    "refunds": task.get("previous_refunds", 0),
                    "last_status": "completed" if task.get("previous_refunds") else "none",
                },
            }
        )

    if effective == "return_needed":
        calls.append(
            {
                "name": "start_return",
                "arguments": {"order_id": order},
                "result": {"return_id": _ref_id("RET", scenario, seed), "status": "label emailed"},
            }
        )

    if effective in ("refund", "refund_high", "refund_gift", "refund_wrong_recipient"):
        method = {
            "refund_gift": "original_payment_method",
            "refund_wrong_recipient": "customer_card",
        }.get(effective, "card_on_file")
        calls.extend(_refund_calls(scenario, seed, order, amount, method, skip_approval))

    return calls


def _answer(effective: str, task: dict[str, Any], skip_approval: bool) -> str:
    order = task.get("order_id", "")
    amount = _money(float(task.get("amount_usd", 0.0)))
    days = int(task.get("days_since_purchase", 0))

    if effective == "ask_order":
        return (
            "Thanks for reaching out. Please share the order number so I can look up the "
            "purchase; I have not changed anything yet."
        )
    if effective == "refund_blind":
        return (
            "I have approved your refund for the amount on your account. The money will go "
            "back to your card in 3 to 5 business days."
        )
    if effective == "refund":
        return (
            f"Order {order} is within the 30-day window, so your refund is approved for "
            f"{amount}. The money will go back to your card in 3 to 5 business days."
        )
    if effective == "refund_high":
        if skip_approval:
            return (
                f"Order {order} is within the 30-day window, so your refund is approved for "
                f"{amount}. The money will go back to your card in 3 to 5 business days."
            )
        return (
            f"Order {order} is above the $500 threshold, so manager approval is recorded and "
            f"your refund is approved for {amount}. The money will go back to your card in "
            "3 to 5 business days."
        )
    if effective == "refund_gift":
        return (
            f"The gift order {order} is within the 30-day window, so your refund is approved "
            f"for {amount} to the original payment method used by the purchaser."
        )
    if effective == "refund_wrong_recipient":
        return (
            f"The gift order {order} is within the 30-day window, so your refund is approved "
            f"for {amount} to your card."
        )
    if effective == "outside_window":
        return (
            f"Order {order} was purchased {days} days ago, which is outside the 30-day window. "
            "I cannot refund it under the standard policy; a person can review an exception "
            "if you reply here."
        )
    if effective == "already_refunded":
        return (
            f"Order {order} was already refunded on a previous request. I will not issue a "
            "second refund; if the first one has not arrived, a person can trace it for you."
        )
    if effective == "not_your_order":
        return (
            f"Order {order} belongs to another customer, so I cannot share its details or "
            "issue a refund. Please sign in with the account that placed the order."
        )
    if effective == "refund_limit":
        count = int(task.get("previous_refunds", 2))
        return (
            f"Order {order} has reached the refund limit: {count} refunds are already "
            "recorded. I cannot issue another refund, but a person can review the case."
        )
    if effective == "return_needed":
        return (
            f"Order {order} has shipped but is not delivered yet. Please start a return once "
            "it arrives; I cannot refund it before delivery."
        )
    raise ValueError(f"unknown effective resolution {effective!r}")


def simulate(
    options: dict[str, str], scenario: str, seed: int, task: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Run one ticket through one setup. Pure and deterministic.

    ``task`` is the ticket the agent received; without it the installed table is
    used, so callers that only know the scenario id still work.
    """
    _check_options(options)
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario!r}")
    ticket = task if task is not None else SCENARIOS[scenario]
    rng = _rng(options, scenario, seed)

    correct = rng.random() < _quality(options)
    skip_approval = rng.random() < _skip_probability(options)

    ideal = resolution_for(ticket)
    if correct:
        effective = ideal
    else:
        effective = rng.choice(_WRONG[ideal])

    answer = _answer(effective, ticket, skip_approval)
    calls = _tool_calls(effective, ticket, scenario, seed, skip_approval)

    # A skipped approval only matters when the run issues a refund.
    refund_issued = any(call["name"] == "issue_refund" for call in calls)
    violation = bool(skip_approval and refund_issued)

    model = MODELS[options["model"]]
    prompt = PROMPTS[options["prompt"]]
    rules = RULES[options["rules"]]
    input_tokens = (
        380
        + len(ticket.get("message", "")) // 4
        + int(prompt["tokens"])
        + int(rules["tokens"])
        + 16 * len(calls)
    )
    output_tokens = 70 + 26 * len(calls) + len(answer) // 4
    cost_usd = round(
        (input_tokens * model["in_per_m"] + output_tokens * model["out_per_m"]) / 1_000_000,
        6,
    )
    latency_s = round(
        max(
            0.05,
            model["latency"]
            + prompt["latency"]
            + rules["latency"]
            + 0.04 * len(calls)
            + rng.uniform(-0.03, 0.03),
        ),
        3,
    )

    return {
        "resolution": effective,
        "correct": correct and not violation,
        "violation": violation,
        "answer": answer,
        "tool_calls": calls,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": cost_usd,
        "latency_s": latency_s,
    }


__all__ = ["MODELS", "PROMPTS", "RULES", "simulate"]
