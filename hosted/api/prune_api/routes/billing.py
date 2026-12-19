"""Subscription, checkout and provider webhooks."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from prune_api.auth import UserCtx, current_user, require_admin
from prune_api.billing import WebhookError, get_provider
from prune_api.db import Subscription, get_db
from prune_api.plans import PLANS, plan_for
from prune_api.settings import get_settings

router = APIRouter(prefix="/v1/billing", tags=["billing"])


@router.get("/subscription")
def subscription(ctx: UserCtx = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Current plan and limits."""
    sub = db.scalar(select(Subscription).where(Subscription.org_id == ctx.org_id))
    return {"plan": plan_for(db, ctx.org_id).__dict__, "status": sub.status if sub else "active",
            "provider": sub.provider if sub else None,
            "current_period_end": sub.current_period_end if sub else None,
            "plans": [p.__dict__ for p in PLANS.values()]}


class CheckoutIn(BaseModel):
    plan: str = Field(pattern="^(pro|agency)$")


@router.post("/checkout")
def checkout(body: CheckoutIn, ctx: UserCtx = Depends(require_admin)) -> dict[str, str]:
    """A hosted checkout URL for the configured provider."""
    s = get_settings()
    provider = get_provider(s.billing_provider, s)
    return {"url": provider.checkout_url(ctx.org_id, body.plan, ctx.user.email, f"{s.app_url}/settings/billing")}


@router.post("/webhook/{provider_name}")
async def webhook(provider_name: str, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Verify a provider webhook and update the subscription."""
    s = get_settings()
    try:
        provider = get_provider(provider_name, s)
    except KeyError as e:
        raise HTTPException(404, "unknown provider") from e
    body = await request.body()
    try:
        ev = provider.parse_webhook({k.lower(): v for k, v in request.headers.items()}, body)
    except WebhookError as e:
        raise HTTPException(400, str(e)) from e
    if ev is None:
        return {"ignored": True}
    sub = None
    if ev.subscription_id:
        sub = db.scalar(select(Subscription).where(Subscription.provider_subscription_id == ev.subscription_id))
    if sub is None and ev.org_id is not None:
        sub = db.scalar(select(Subscription).where(Subscription.org_id == ev.org_id))
        if sub is None:
            sub = Subscription(org_id=ev.org_id)
            db.add(sub)
    if sub is None:
        return {"ignored": True, "reason": "no matching organisation"}
    sub.plan = ev.plan if ev.plan in PLANS else sub.plan
    sub.status = ev.status
    sub.provider = provider_name
    sub.provider_customer_id = ev.customer_id or sub.provider_customer_id
    sub.provider_subscription_id = ev.subscription_id or sub.provider_subscription_id
    sub.current_period_end = ev.current_period_end
    db.flush()
    return {"org_id": sub.org_id, "plan": sub.plan, "status": sub.status}
