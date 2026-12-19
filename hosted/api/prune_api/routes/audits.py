"""Audit upload (CLI/Action), workflows, history, diff, report and PDF."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import HTMLResponse
from prune_core.models import AuditResult
from prune_core.report import diff_results, render_diff_markdown, render_html
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from prune_api.auth import KeyCtx, UserCtx, api_key, current_user
from prune_api.db import AgentFindingRow, Audit, UsageDaily, Workflow, get_db
from prune_api.plans import check_workflow_limit, plan_for, require
from prune_api.routes.account import brand_dict
from prune_api.services.ingest import daily_shares
from prune_api.services.pdf import PdfUnavailable, audit_pdf

router = APIRouter(prefix="/v1", tags=["audits"])
REPORT_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"


class AuditIn(BaseModel):
    results: dict[str, Any]
    report_html: str | None = None
    source: str = "cli"
    commit_sha: str | None = None


def _summary(a: Audit) -> dict[str, Any]:
    return {"id": a.id, "workflow_id": a.workflow_id, "created_at": a.created_at, "source": a.source,
            "commit_sha": a.commit_sha, "quality_mean": a.quality_mean, "cost_per_task": a.cost_per_task,
            "cost_saving_pct": a.cost_saving_pct, "quality_change": a.quality_change,
            "agents_removed": a.agents_removed, "n_agents": a.n_agents, "spend_usd": a.spend_usd,
            "prune_version": a.prune_version}


@router.post("/audits", status_code=201)
def upload_audit(body: AuditIn, key: KeyCtx = Depends(api_key("audits:write")),
                 db: Session = Depends(get_db)) -> dict[str, Any]:
    """Store an audit sent by ``prune push`` or the GitHub Action."""
    try:
        result = AuditResult.model_validate(body.results)
    except ValidationError as e:
        raise HTTPException(422, f"results do not match schema v1: {e.errors()[:3]}") from e
    if body.source not in ("cli", "action", "api"):
        raise HTTPException(422, "source must be cli, action or api")
    plan = plan_for(db, key.org_id)
    if body.source == "action":
        require("ci_comments", plan)
    name = result.workflow.name
    wf = db.scalar(select(Workflow).where(Workflow.project_id == key.project.id, Workflow.name == name))
    if wf is None:
        check_workflow_limit(db, key.org_id, plan)
        wf = Workflow(org_id=key.org_id, project_id=key.project.id, name=name)
        db.add(wf)
        db.flush()
    rec = result.recommended
    a = Audit(org_id=key.org_id, workflow_id=wf.id, results_json=result.model_dump(mode="json"),
              report_html=body.report_html, source=body.source, commit_sha=body.commit_sha,
              config_hash=result.config_hash, prune_version=result.prune_version,
              quality_mean=result.baseline.quality_mean, cost_per_task=result.baseline.cost_per_task,
              cost_saving_pct=rec.cost_saving_pct if rec else 0.0,
              quality_change=rec.quality_delta.point if rec and rec.quality_delta else 0.0,
              agents_removed=len(rec.removed) if rec else 0, n_agents=len(result.workflow.agents),
              spend_usd=result.spend_usd)
    db.add(a)
    db.flush()
    for f in result.findings:
        db.add(AgentFindingRow(audit_id=a.id, workflow_id=wf.id, agent_id=f.agent_id, verdict=str(f.verdict),
                               quality_delta=f.quality_delta.point if f.quality_delta else None,
                               cost_saving_pct=-f.cost_delta.point if f.cost_delta else None,
                               cost_share=f.cost_share))
    db.flush()
    return {"id": a.id, "workflow_id": wf.id, "workflow_name": wf.name}


def workflow_of(db: Session, org_id: int, workflow_id: int) -> Workflow:
    """A workflow in ``org_id`` or 404."""
    wf = db.get(Workflow, workflow_id)
    if wf is None or wf.org_id != org_id:
        raise HTTPException(404, "workflow not found")
    return wf


def audit_of(db: Session, org_id: int, audit_id: int) -> Audit:
    """An audit in ``org_id`` or 404."""
    a = db.get(Audit, audit_id)
    if a is None or a.org_id != org_id:
        raise HTTPException(404, "audit not found")
    return a


@router.get("/workflows")
def list_workflows(ctx: UserCtx = Depends(current_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Workflows with their latest audit summary."""
    out = []
    for wf in db.scalars(select(Workflow).where(Workflow.org_id == ctx.org_id).order_by(Workflow.name)):
        last = db.scalar(select(Audit).where(Audit.workflow_id == wf.id).order_by(Audit.created_at.desc()))
        out.append({"id": wf.id, "name": wf.name, "project_id": wf.project_id,
                    "latest": _summary(last) if last else None})
    return out


def _since(db: Session, org_id: int) -> datetime | None:
    days = plan_for(db, org_id).history_days
    return datetime.now(UTC) - timedelta(days=days) if days else None


@router.get("/workflows/{workflow_id}")
def get_workflow(workflow_id: int, ctx: UserCtx = Depends(current_user),
                 db: Session = Depends(get_db)) -> dict[str, Any]:
    """Workflow page: audit timeline, latest verdicts and live cost share."""
    wf = workflow_of(db, ctx.org_id, workflow_id)
    q = select(Audit).where(Audit.workflow_id == wf.id).order_by(Audit.created_at)
    since = _since(db, ctx.org_id)
    if since is not None:
        q = q.where(Audit.created_at >= since)
    audits = list(db.scalars(q))
    verdicts = []
    if audits:
        verdicts = [{"agent_id": r.agent_id, "verdict": r.verdict, "quality_delta": r.quality_delta,
                     "cost_saving_pct": r.cost_saving_pct, "cost_share": r.cost_share}
                    for r in db.scalars(select(AgentFindingRow).where(AgentFindingRow.audit_id == audits[-1].id))]
    shares = daily_shares(db, wf.id, since=(datetime.now(UTC) - timedelta(days=30)).date())
    return {"id": wf.id, "name": wf.name, "project_id": wf.project_id,
            "timeline": [_summary(a) for a in audits], "verdicts": verdicts,
            "cost_share": [{"day": d.isoformat(), **s} for d, s in shares.items()]}


@router.get("/workflows/{workflow_id}/audits")
def list_audits(workflow_id: int, ctx: UserCtx = Depends(current_user),
                db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Audit history (Free keeps 30 days)."""
    wf = workflow_of(db, ctx.org_id, workflow_id)
    q = select(Audit).where(Audit.workflow_id == wf.id).order_by(Audit.created_at.desc())
    since = _since(db, ctx.org_id)
    if since is not None:
        q = q.where(Audit.created_at >= since)
    return [_summary(a) for a in db.scalars(q)]


@router.get("/workflows/{workflow_id}/usage")
def usage(workflow_id: int, days: int = 30, ctx: UserCtx = Depends(current_user),
          db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Daily per-agent usage from OTLP ingest."""
    wf = workflow_of(db, ctx.org_id, workflow_id)
    since = (datetime.now(UTC) - timedelta(days=max(1, min(days, 365)))).date()
    rows = db.scalars(select(UsageDaily).where(UsageDaily.workflow_id == wf.id, UsageDaily.day >= since)
                      .order_by(UsageDaily.day, UsageDaily.agent_id))
    return [{"day": r.day.isoformat(), "agent_id": r.agent_id, "tokens_in": r.tokens_in, "tokens_out": r.tokens_out,
             "cost_usd": r.cost_usd, "calls": r.calls} for r in rows]


@router.get("/audits/{audit_id}")
def get_audit(audit_id: int, ctx: UserCtx = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """One audit with full results."""
    a = audit_of(db, ctx.org_id, audit_id)
    return {**_summary(a), "results": a.results_json}


@router.get("/audits/{audit_id}/report", response_class=HTMLResponse)
def get_report(audit_id: int, ctx: UserCtx = Depends(current_user), db: Session = Depends(get_db)) -> HTMLResponse:
    """The HTML report (uploaded copy, or rendered from results), served under a strict CSP."""
    a = audit_of(db, ctx.org_id, audit_id)
    html = a.report_html or render_html(AuditResult.model_validate(a.results_json))
    return HTMLResponse(html, headers={"Content-Security-Policy": REPORT_CSP})


@router.get("/audits/{old_id}/diff/{new_id}")
def diff(old_id: int, new_id: int, ctx: UserCtx = Depends(current_user),
         db: Session = Depends(get_db)) -> dict[str, Any]:
    """Compare two audits of the same org."""
    old, new = audit_of(db, ctx.org_id, old_id), audit_of(db, ctx.org_id, new_id)
    d = diff_results(AuditResult.model_validate(old.results_json), AuditResult.model_validate(new.results_json))
    return {"diff": d, "markdown": render_diff_markdown(d)}


@router.get("/audits/{audit_id}/pdf")
def pdf(audit_id: int, ctx: UserCtx = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    """PDF report (Pro); white-labelled on Agency."""
    plan = plan_for(db, ctx.org_id)
    require("pdf", plan)
    a = audit_of(db, ctx.org_id, audit_id)
    branding = brand_dict(db, ctx.org_id) if plan.branded_pdf else None
    try:
        data = audit_pdf(a.results_json, branding)
    except PdfUnavailable as e:
        raise HTTPException(503, str(e)) from e
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="prune-audit-{a.id}.pdf"'})
