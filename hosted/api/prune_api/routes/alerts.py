"""Alert rules and fired alerts."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from prune_api.auth import UserCtx, current_user, require_admin
from prune_api.db import Alert, AlertRule, get_db
from prune_api.plans import plan_for, require
from prune_api.routes.account import project_of
from prune_api.services import notify
from prune_api.services.alerts import evaluate_rule

router = APIRouter(prefix="/v1", tags=["alerts"])


class RuleIn(BaseModel):
    project_id: int
    kind: str = Field(pattern="^(cost_share_rise|new_agent)$")
    threshold_pct: float = Field(default=20.0, gt=0, le=1000)
    window_days: int = Field(default=7, ge=1, le=90)
    email: str | None = Field(default=None, pattern=r"^[^@\s]+@[^@\s]+$")
    slack_webhook_url: str | None = Field(default=None, pattern=r"^https://hooks\.slack\.com/")
    enabled: bool = True


def _out(r: AlertRule) -> dict[str, Any]:
    return {"id": r.id, "project_id": r.project_id, "kind": r.kind, "threshold_pct": r.threshold_pct,
            "window_days": r.window_days, "email": r.email, "slack_webhook_url": r.slack_webhook_url,
            "enabled": r.enabled}


def _rule(db: Session, ctx: UserCtx, rule_id: int) -> AlertRule:
    r = db.get(AlertRule, rule_id)
    if r is None or r.org_id != ctx.org_id:
        raise HTTPException(404, "rule not found")
    return r


@router.get("/alert-rules")
def list_rules(ctx: UserCtx = Depends(current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Alert rules of the current org."""
    rows = db.scalars(select(AlertRule).where(AlertRule.org_id == ctx.org_id).order_by(AlertRule.id))
    return [_out(r) for r in rows]


@router.post("/alert-rules", status_code=201)
def create_rule(body: RuleIn, ctx: UserCtx = Depends(require_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Create a rule (Pro and up)."""
    require("alerts", plan_for(db, ctx.org_id))
    project_of(db, ctx, body.project_id)
    if not body.email and not body.slack_webhook_url:
        raise HTTPException(422, "give an email or a Slack webhook URL")
    r = AlertRule(org_id=ctx.org_id, **body.model_dump())
    db.add(r)
    db.flush()
    return _out(r)


@router.delete("/alert-rules/{rule_id}", status_code=204)
def delete_rule(rule_id: int, ctx: UserCtx = Depends(require_admin), db: Session = Depends(get_db)) -> None:
    """Delete a rule."""
    db.delete(_rule(db, ctx, rule_id))


@router.post("/alert-rules/{rule_id}/test")
def test_rule(rule_id: int, ctx: UserCtx = Depends(require_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Send a test notification."""
    r = _rule(db, ctx, rule_id)
    text = "Prune test alert: this channel will receive re-audit notices."
    return {"email": notify.send_email(r.email, "Prune test alert", text) if r.email else None,
            "slack": notify.send_slack(r.slack_webhook_url, text) if r.slack_webhook_url else None}


@router.post("/alert-rules/{rule_id}/evaluate")
def evaluate(rule_id: int, ctx: UserCtx = Depends(require_admin),
             db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Evaluate a rule now (normally the worker does this hourly)."""
    return [{"id": a.id, "kind": a.kind, "agent_id": a.agent_id, "message": a.message}
            for a in evaluate_rule(db, _rule(db, ctx, rule_id))]


@router.get("/alerts")
def list_alerts(ctx: UserCtx = Depends(current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Fired alerts, newest first."""
    rows = db.scalars(select(Alert).where(Alert.org_id == ctx.org_id).order_by(Alert.created_at.desc()).limit(200))
    return [{"id": a.id, "workflow_id": a.workflow_id, "kind": a.kind, "agent_id": a.agent_id, "message": a.message,
             "day": a.day.isoformat(), "delivered": a.delivered, "created_at": a.created_at} for a in rows]
