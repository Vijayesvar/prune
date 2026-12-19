"""Plans and limits (spec 16.4). Limits are enforced in the API."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from prune_api.db import Subscription, Workflow


@dataclass(frozen=True)
class Plan:
    """Limits of one plan. ``None`` means unlimited."""

    name: str
    price_usd_month: int | None
    max_workflows: int | None
    history_days: int | None
    alerts: bool
    ci_comments: bool
    pdf: bool
    branded_pdf: bool
    client_workspaces: bool


PLANS: dict[str, Plan] = {
    "free": Plan("free", 0, 1, 30, False, False, False, False, False),
    "pro": Plan("pro", 49, 3, None, True, True, True, False, False),
    "agency": Plan("agency", 299, 20, None, True, True, True, True, True),
    "enterprise": Plan("enterprise", None, None, None, True, True, True, True, True),
}
ACTIVE = {"active", "trialing", "past_due"}


def plan_for(db: Session, org_id: int) -> Plan:
    """The org's current plan (free when there is no active subscription)."""
    sub = db.scalar(select(Subscription).where(Subscription.org_id == org_id))
    if sub is None or sub.status not in ACTIVE:
        return PLANS["free"]
    return PLANS.get(sub.plan, PLANS["free"])


def require(feature: str, plan: Plan) -> None:
    """Raise 402 when ``plan`` lacks ``feature``."""
    if not getattr(plan, feature):
        what = feature.replace("_", " ")
        raise HTTPException(402, f"the {plan.name} plan does not include {what}; upgrade to use it")


def check_workflow_limit(db: Session, org_id: int, plan: Plan) -> None:
    """Raise 402 when the org cannot add another workflow."""
    if plan.max_workflows is None:
        return
    n = db.scalar(select(func.count()).select_from(Workflow).where(Workflow.org_id == org_id)) or 0
    if n >= plan.max_workflows:
        raise HTTPException(402, f"the {plan.name} plan allows {plan.max_workflows} workflow(s); upgrade for more")
