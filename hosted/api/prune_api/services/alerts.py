"""Alert rules: cost share rising without a new audit showing the agent helps, or a never-audited agent."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from prune_api.db import AgentFindingRow, Alert, AlertRule, Audit, UsageDaily, Workflow
from prune_api.plans import plan_for
from prune_api.services import notify
from prune_api.services.ingest import daily_shares
from prune_api.settings import get_settings

HELPS = {"keep"}


def _fire(db: Session, rule: AlertRule, wf: Workflow, agent: str, kind: str, message: str, day: date) -> Alert | None:
    exists = db.scalar(select(Alert).where(Alert.rule_id == rule.id, Alert.workflow_id == wf.id,
                                           Alert.agent_id == agent, Alert.kind == kind, Alert.day == day))
    if exists is not None:
        return None
    link = f"{get_settings().app_url}/workflows/{wf.id}"
    text = f"{message}\nConsider re-running `prune audit`. {link}"
    delivered = {}
    if rule.email:
        delivered["email"] = notify.send_email(rule.email, f"Prune: re-audit {wf.name}", text)
    if rule.slack_webhook_url:
        delivered["slack"] = notify.send_slack(rule.slack_webhook_url, text)
    alert = Alert(org_id=rule.org_id, workflow_id=wf.id, rule_id=rule.id, kind=kind, agent_id=agent,
                  message=message, day=day, delivered=delivered)
    db.add(alert)
    db.flush()
    return alert


def _helpful_audit_since(db: Session, wf: Workflow, agent: str, since: datetime) -> bool:
    q = (select(AgentFindingRow).join(Audit, Audit.id == AgentFindingRow.audit_id)
         .where(AgentFindingRow.workflow_id == wf.id, AgentFindingRow.agent_id == agent,
                AgentFindingRow.verdict.in_(HELPS), Audit.created_at >= since))
    return db.scalar(q) is not None


def evaluate_rule(db: Session, rule: AlertRule, today: date | None = None) -> list[Alert]:
    """Evaluate one rule over the workflows of its project."""
    if not rule.enabled or not plan_for(db, rule.org_id).alerts:
        return []
    fired: list[Alert] = []
    workflows = list(db.scalars(select(Workflow).where(Workflow.project_id == rule.project_id)))
    for wf in workflows:
        latest = today or db.scalar(select(UsageDaily.day).where(UsageDaily.workflow_id == wf.id)
                                    .order_by(UsageDaily.day.desc()))
        if latest is None:
            continue
        start = latest - timedelta(days=rule.window_days)
        shares = daily_shares(db, wf.id, since=start)
        if not shares:
            continue
        if rule.kind == "cost_share_rise":
            now_share = shares.get(latest, {})
            first_day = min(shares)
            if first_day == latest:
                continue
            then = shares[first_day]
            for agent, s_now in now_share.items():
                s_then = then.get(agent, 0.0)
                if s_then <= 0:
                    continue
                rise = (s_now - s_then) / s_then * 100
                since = datetime.combine(start, datetime.min.time(), UTC)
                if rise > rule.threshold_pct and not _helpful_audit_since(db, wf, agent, since):
                    msg = (f"{agent} in {wf.name} went from {s_then:.0%} to {s_now:.0%} of cost over "
                           f"{(latest - first_day).days} days, and no audit since shows it helps.")
                    a = _fire(db, rule, wf, agent, rule.kind, msg, latest)
                    if a:
                        fired.append(a)
        elif rule.kind == "new_agent":
            audited = set(db.scalars(select(AgentFindingRow.agent_id).where(AgentFindingRow.workflow_id == wf.id)))
            seen = {a for day in shares.values() for a in day}
            for agent in sorted(seen - audited - {"unknown"}):
                msg = f"{agent} appeared in {wf.name} traces but has never been audited."
                a = _fire(db, rule, wf, agent, rule.kind, msg, latest)
                if a:
                    fired.append(a)
    return fired


def evaluate_all(db: Session, today: date | None = None) -> list[Alert]:
    """Evaluate every enabled rule (worker cron)."""
    fired: list[Alert] = []
    for rule in db.scalars(select(AlertRule).where(AlertRule.enabled.is_(True))):
        fired += evaluate_rule(db, rule, today)
    return fired
