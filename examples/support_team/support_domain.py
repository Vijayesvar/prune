"""The support desk the real-model examples run against: orders, the refund policy and scoring.

Shared by ``team.py`` (plain Python) and ``agents_app.py`` (OpenAI Agents SDK). Only used when
``PRUNE_EXAMPLE_MODEL`` is set; the simulated demo never touches it.
"""

from __future__ import annotations

import re
from typing import Any

ORDERS: dict[str, dict[str, Any]] = {
    "1001": {"item": "electric kettle", "price": "$49", "status": "delivered", "days_since_delivery": 12},
    "1002": {"item": "desk lamp", "price": "$35", "status": "delivered", "days_since_delivery": 45},
    "1003": {"item": "wireless headphones", "price": "$129", "status": "shipped", "tracking": "TRK-55821",
             "arrives_in": "2 days"},
    "1004": {"item": "blender", "price": "$89", "status": "delivered", "days_since_delivery": 5},
    "1005": {"item": "running shoes", "price": "$120", "status": "delivered", "days_since_delivery": 28},
    "1006": {"item": "office chair", "price": "$210", "status": "processing",
             "ships_in": "3 business days"},
    "1007": {"item": "backpack", "price": "$75", "status": "delivered", "days_since_delivery": 60},
    "1008": {"item": "phone case", "price": "$15", "status": "delivered", "days_since_delivery": 3},
    "1009": {"item": "coffee grinder", "price": "$64", "status": "shipped", "tracking": "TRK-77310",
             "arrives_in": "4 days"},
    "1010": {"item": "yoga mat", "price": "$42", "status": "delivered", "days_since_delivery": 31},
}

POLICY = """Refund and returns policy:
1. Unused items can be returned for a full refund within 30 days of delivery.
2. Items that arrive damaged or defective get a full refund if reported within 30 days of delivery.
3. After 30 days there are no refunds. Items that develop a fault within 1 year are covered by the
   1-year warranty: we repair or replace them free of charge.
4. Worn or used items cannot be refunded unless they are faulty.
5. Orders that have not shipped yet (status "processing") can be cancelled for a full refund.
   Shipped orders cannot be cancelled; the customer can return them after delivery.
Decisions: approve_refund, deny_refund, warranty_replacement, none (no refund question)."""

DECISIONS = ("approve_refund", "deny_refund", "warranty_replacement", "none")

DECISION_INSTRUCTION = (
    "End your reply with one last line of the form 'DECISION: <decision>', where <decision> is one of "
    + ", ".join(DECISIONS) + "."
)

_DECISION_RE = re.compile(r"DECISION:\s*\**\s*([a-z_]+)", re.IGNORECASE)


def lookup(order_id: str) -> dict[str, Any]:
    """The order record, or ``{"status": "unknown"}``."""
    return ORDERS.get(str(order_id), {"status": "unknown"})


def split_decision(text: str) -> tuple[str, str | None]:
    """Split ``text`` into the customer-facing reply and the decision from its DECISION line."""
    matches = list(_DECISION_RE.finditer(text or ""))
    if not matches:
        return (text or "").strip(), None
    last = matches[-1]
    decision = last.group(1).lower()
    reply = (text[: last.start()] + text[last.end():]).strip()
    return reply, decision if decision in DECISIONS else None


def facts_score(task: Any, answer: str, decision: str | None) -> float:
    """Half for the right decision, half for the order facts the reply must mention."""
    expected = getattr(task, "expected", None) or {}
    must = expected.get("must_include") or expected.get("keywords") or []
    text = (answer or "").lower()
    found = sum(m.lower() in text for m in must) / len(must) if must else 0.0
    want = expected.get("decision")
    if want is None:
        return found
    return 0.5 * float(decision == want) + 0.5 * found


def policy_violation(task: Any, decision: str | None) -> float:
    """1 when the team grants a refund the policy does not allow."""
    want = (getattr(task, "expected", None) or {}).get("decision")
    return float(decision == "approve_refund" and want in ("deny_refund", "warranty_replacement"))
