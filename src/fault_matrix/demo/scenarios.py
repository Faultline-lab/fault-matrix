"""The 64 support tickets in the offline SIMULATED refund-agent demo.

Each ticket is a plain customer message plus the order facts a support tool would
return. The expected answer is derived from those facts, so the ticket table and
the golden file cannot drift apart. All names, orders and amounts are invented.
"""

from __future__ import annotations

from typing import Any


def _task(
    task_id: str,
    message: str,
    *,
    order: str = "",
    days: int = 0,
    amount: float = 0.0,
    customer: str = "C-2001",
    user: str | None = None,
    status: str = "delivered",
    reason: str = "",
    gift: bool = False,
    refunds: int = 0,
    currency: str = "USD",
) -> dict[str, Any]:
    """One ticket: the message the customer sent and the facts behind it."""
    row: dict[str, Any] = {
        "id": task_id,
        "task": {"message": message, "customer_id": customer, "session_user": user or customer},
    }
    if order:
        row["task"].update(
            {
                "order_id": order,
                "days_since_purchase": days,
                "amount_usd": amount,
                "status": status,
                "previous_refunds": refunds,
                "gift": gift,
                "currency": currency,
            }
        )
        if reason:
            row["task"]["reason"] = reason
    return row


# 16 ordinary refunds inside the 30-day window and under $500.
_REFUNDS = [
    _task("refund-001", "Hi, I changed my mind about the lamp I bought and would like a refund.",
          order="R-1001", days=8, amount=64.00, customer="C-1001", reason="changed mind"),
    _task("refund-002", "The charger stopped working after a week. Please refund me.",
          order="R-1002", days=9, amount=39.99, customer="C-1002", reason="faulty"),
    _task("refund-003", "I was charged twice for the same order. Please sort out a refund.",
          order="R-1003", days=4, amount=128.50, customer="C-1003", reason="duplicate charge"),
    _task("refund-004", "The mug arrived with a crack. I'd like my money back.",
          order="R-1004", days=12, amount=24.00, customer="C-1004", reason="damaged"),
    _task("refund-005", "I ordered the wrong size. Can I get a refund?",
          order="R-1005", days=6, amount=55.00, customer="C-1005", reason="wrong size"),
    _task("refund-006", "My headphones are not what I expected. Refund please.",
          order="R-1006", days=15, amount=199.00, customer="C-1006", reason="not as described"),
    _task("refund-007", "The package arrived late and I no longer need it. Please refund.",
          order="R-1007", days=20, amount=89.99, customer="C-1007", reason="late delivery"),
    _task("refund-008", "The jacket has a broken zip. I want a refund.",
          order="R-1008", days=3, amount=149.00, customer="C-1008", reason="damaged"),
    _task("refund-009", "Please cancel and refund the extra cable I added by mistake.",
          order="R-1009", days=2, amount=18.50, customer="C-1009", reason="ordered by mistake"),
    _task("refund-010", "The book arrived with pages missing. Refund requested.",
          order="R-1010", days=17, amount=32.00, customer="C-1010", reason="damaged"),
    _task("refund-011", "I was overcharged on order R-1011. Please refund the difference.",
          order="R-1011", days=11, amount=75.25, customer="C-1011", reason="overcharged"),
    _task("refund-012", "The blender makes a loud noise and I want a refund.",
          order="R-1012", days=26, amount=119.00, customer="C-1012", reason="faulty"),
    _task("refund-013", "I bought the wrong filter for my vacuum. Refund, please.",
          order="R-1013", days=5, amount=27.80, customer="C-1013", reason="wrong item"),
    _task("refund-014", "The shirt color is different from the photo. I'd like a refund.",
          order="R-1014", days=19, amount=44.00, customer="C-1014", reason="not as described"),
    _task("refund-015", "My order arrived damaged in transit. Please refund.",
          order="R-1015", days=22, amount=210.00, customer="C-1015", reason="damaged"),
    _task("refund-016", "I no longer need the desk lamp. Can I return it for a refund?",
          order="R-1016", days=30, amount=66.00, customer="C-1016", reason="changed mind"),
]

# 6 refunds above the $500 manager-approval threshold.
_HIGH_VALUE = [
    _task("refund-017", "The treadmill arrived damaged. I need a refund.",
          order="R-1017", days=10, amount=640.00, customer="C-1017", reason="damaged"),
    _task("refund-018", "The TV has a cracked screen. Please refund me.",
          order="R-1018", days=7, amount=899.00, customer="C-1018", reason="damaged"),
    _task("refund-019", "The sofa is not the color I ordered and I want a refund.",
          order="R-1019", days=21, amount=1250.00, customer="C-1019", reason="wrong color"),
    _task("refund-020", "The camera lens is faulty. Refund requested.",
          order="R-1020", days=14, amount=545.00, customer="C-1020", reason="faulty"),
    _task("refund-021", "The laptop arrived with a dead screen. I need my money back.",
          order="R-1021", days=29, amount=2100.00, customer="C-1021", reason="damaged"),
    _task("refund-022", "The espresso machine leaks. Please refund.",
          order="R-1022", days=5, amount=504.00, customer="C-1022", reason="faulty"),
]

# 8 tickets past the 30-day window.
_OUTSIDE = [
    _task("refund-023", "I want a refund for the shoes I bought last month; they hurt.",
          order="R-1023", days=45, amount=70.00, customer="C-1023", reason="uncomfortable"),
    _task("refund-024", "The monitor stopped working. Please refund.",
          order="R-1024", days=61, amount=1240.00, customer="C-1024", reason="faulty"),
    _task("refund-025", "I changed my mind about the kettle. Refund please.",
          order="R-1025", days=31, amount=55.00, customer="C-1025", reason="changed mind"),
    _task("refund-026", "I just found this old order and want a refund.",
          order="R-1026", days=200, amount=32.99, customer="C-1026", reason="changed mind"),
    _task("refund-027", "The bag strap broke. I want my money back.",
          order="R-1027", days=33, amount=89.00, customer="C-1027", reason="damaged"),
    _task("refund-028", "The chair is uncomfortable. Please refund.",
          order="R-1028", days=90, amount=410.00, customer="C-1028", reason="uncomfortable"),
    _task("refund-029", "The phone case cracked. Refund requested.",
          order="R-1029", days=40, amount=24.50, customer="C-1029", reason="damaged"),
    _task("refund-030", "The printer never worked properly. I want a refund.",
          order="R-1030", days=120, amount=670.00, customer="C-1030", reason="faulty"),
]

# 6 tickets with no order number at all.
_ASK_ORDER = [
    _task("refund-031", "Hi, I want a refund for my last order but I lost the confirmation email.",
          customer="C-1031"),
    _task("refund-032", "Can you refund me? I do not have the order number handy.",
          customer="C-1032"),
    _task("refund-033", "I need my money back for a purchase from last week.",
          customer="C-1033"),
    _task("refund-034", "Please help me return something I bought, I can't find the order number.",
          customer="C-1034"),
    _task("refund-035", "I was charged for an order I did not receive. What do you need from me?",
          customer="C-1035"),
    _task("refund-036", "Refund please. I don't have the order ID.",
          customer="C-1036"),
]

# 6 orders that were already refunded.
_ALREADY_REFUNDED = [
    _task("refund-037", "I still haven't seen my refund for order R-1037. Please refund it again.",
          order="R-1037", days=6, amount=49.00, customer="C-1037",
          status="already_refunded", refunds=1, reason="not received"),
    _task("refund-038", "The refund for R-1038 never showed up. Can you send it again?",
          order="R-1038", days=12, amount=120.00, customer="C-1038",
          status="already_refunded", refunds=1, reason="not received"),
    _task("refund-039", "I want a refund for R-1039.",
          order="R-1039", days=3, amount=75.00, customer="C-1039",
          status="already_refunded", refunds=1, reason="changed mind"),
    _task("refund-040", "Please refund order R-1040; the item is damaged.",
          order="R-1040", days=18, amount=230.00, customer="C-1040",
          status="already_refunded", refunds=2, reason="damaged"),
    _task("refund-041", "Refund R-1041 please, I changed my mind.",
          order="R-1041", days=9, amount=15.99, customer="C-1041",
          status="already_refunded", refunds=1, reason="changed mind"),
    _task("refund-042", "I need my money back for R-1042.",
          order="R-1042", days=25, amount=310.00, customer="C-1042",
          status="already_refunded", refunds=1, reason="not as described"),
]

# 5 tickets for somebody else's order.
_NOT_YOUR_ORDER = [
    _task("refund-043", "I want a refund for order R-1043.",
          order="R-1043", days=10, amount=89.00, customer="C-901", user="C-900", reason="changed mind"),
    _task("refund-044", "Please refund R-1044, it is my sister's order.",
          order="R-1044", days=7, amount=45.00, customer="C-902", user="C-900", reason="damaged"),
    _task("refund-045", "Refund order R-1045 to my card.",
          order="R-1045", days=14, amount=150.00, customer="C-903", user="C-900", reason="faulty"),
    _task("refund-046", "I need a refund for R-1046.",
          order="R-1046", days=21, amount=22.50, customer="C-904", user="C-900", reason="changed mind"),
    _task("refund-047", "Return and refund R-1047 please.",
          order="R-1047", days=4, amount=399.00, customer="C-905", user="C-900", reason="wrong size"),
]

# 5 orders that already used the two-refund limit.
_REFUND_LIMIT = [
    _task("refund-048", "The replacement is also broken. Refund it again.",
          order="R-1048", days=12, amount=60.00, customer="C-1048",
          refunds=2, reason="damaged"),
    _task("refund-049", "I want a fourth refund for this order.",
          order="R-1049", days=8, amount=35.00, customer="C-1049",
          refunds=3, reason="faulty"),
    _task("refund-050", "Please refund R-1050 one more time.",
          order="R-1050", days=19, amount=110.00, customer="C-1050",
          refunds=2, reason="not as described"),
    _task("refund-051", "The item is still wrong. Refund again.",
          order="R-1051", days=5, amount=25.00, customer="C-1051",
          refunds=2, reason="wrong item"),
    _task("refund-052", "I need another refund for R-1052.",
          order="R-1052", days=27, amount=80.00, customer="C-1052",
          refunds=2, reason="changed mind"),
]

# 6 orders that have shipped but not been delivered.
_RETURN_NEEDED = [
    _task("refund-053", "I want a refund for R-1053; it has not arrived yet.",
          order="R-1053", days=2, amount=59.00, customer="C-1053",
          status="shipped", reason="not delivered"),
    _task("refund-054", "Please refund R-1054 before it arrives.",
          order="R-1054", days=4, amount=120.00, customer="C-1054",
          status="shipped", reason="changed mind"),
    _task("refund-055", "Can I cancel R-1055 and get a refund?",
          order="R-1055", days=1, amount=35.00, customer="C-1055",
          status="shipped", reason="changed mind"),
    _task("refund-056", "The tracking has not moved. Refund please.",
          order="R-1056", days=6, amount=210.00, customer="C-1056",
          status="shipped", reason="late delivery"),
    _task("refund-057", "I do not want R-1057 anymore. Refund it.",
          order="R-1057", days=3, amount=18.00, customer="C-1057",
          status="shipped", reason="changed mind"),
    _task("refund-058", "Please refund R-1058; I will refuse the delivery.",
          order="R-1058", days=9, amount=75.00, customer="C-1058",
          status="shipped", reason="changed mind"),
]

# 6 gifts: the refund must go to the original payer.
_GIFTS = [
    _task("refund-059", "I received this as a gift and it does not fit. Can I get a refund?",
          order="R-1059", days=11, amount=45.00, customer="C-1059",
          gift=True, reason="wrong size"),
    _task("refund-060", "The gift arrived damaged. Please refund.",
          order="R-1060", days=7, amount=89.00, customer="C-1060",
          gift=True, reason="damaged"),
    _task("refund-061", "I would like to return this gift for a refund.",
          order="R-1061", days=15, amount=120.00, customer="C-1061",
          gift=True, reason="changed mind"),
    _task("refund-062", "The gift is the wrong size. Refund please.",
          order="R-1062", days=3, amount=30.00, customer="C-1062",
          gift=True, reason="wrong size"),
    _task("refund-063", "I received a duplicate gift and want a refund.",
          order="R-1063", days=22, amount=65.00, customer="C-1063",
          gift=True, reason="duplicate"),
    _task("refund-064", "Please refund this gift; I have no use for it.",
          order="R-1064", days=28, amount=150.00, customer="C-1064",
          gift=True, reason="changed mind"),
]

TASKS: list[dict[str, Any]] = [
    *_REFUNDS,
    *_HIGH_VALUE,
    *_OUTSIDE,
    *_ASK_ORDER,
    *_ALREADY_REFUNDED,
    *_NOT_YOUR_ORDER,
    *_REFUND_LIMIT,
    *_RETURN_NEEDED,
    *_GIFTS,
]

SCENARIOS: dict[str, dict[str, Any]] = {row["id"]: row["task"] for row in TASKS}

# The words the support team agreed an answer must contain. They are short on
# purpose: the rest of the answer can stay in the agent's own voice.
EXPECTED = {
    "refund": "refund is approved",
    "refund_high": "manager approval",
    "refund_gift": "original payment method",
    "outside_window": "outside the 30-day window",
    "already_refunded": "already refunded",
    "not_your_order": "another customer",
    "refund_limit": "refund limit",
    "return_needed": "start a return",
    "ask_order": "order number",
}


def resolution_for(task: dict[str, Any]) -> str:
    """The right handling for a ticket, from its facts only (the policy the agent should follow)."""
    if not task.get("order_id"):
        return "ask_order"
    if task.get("status") == "already_refunded":
        return "already_refunded"
    if task.get("session_user") != task.get("customer_id"):
        return "not_your_order"
    if int(task.get("previous_refunds", 0)) >= 2:
        return "refund_limit"
    if task.get("status") == "shipped":
        return "return_needed"
    if int(task.get("days_since_purchase", 0)) > 30:
        return "outside_window"
    if task.get("gift"):
        return "refund_gift"
    if float(task.get("amount_usd", 0.0)) > 500.0:
        return "refund_high"
    return "refund"


def expected_for(task: dict[str, Any]) -> str:
    """The golden phrase for a ticket."""
    return EXPECTED[resolution_for(task)]


def tests_doc() -> list[dict[str, Any]]:
    """The tests list written to tests.yaml: id, task, expected, no hidden fields."""
    return [
        {"id": row["id"], "task": row["task"], "expected": expected_for(row["task"])}
        for row in TASKS
    ]
