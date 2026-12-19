"""OTLP span ingest: aggregate per workflow/agent/day, then drop the spans (spec 16.1, 16.2, 17)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from prune_core.cost import Pricer
from sqlalchemy import select
from sqlalchemy.orm import Session

from prune_api.db import UsageDaily, Workflow
from prune_api.plans import plan_for

WORKFLOW_KEYS = ("prune.workflow", "gen_ai.workflow.name", "workflow.name")
AGENT_KEYS = ("prune.agent", "gen_ai.agent.name", "agent.name", "graph.node.id", "langgraph.node")
IN_KEYS = ("gen_ai.usage.input_tokens", "gen_ai.usage.prompt_tokens", "llm.token_count.prompt")
OUT_KEYS = ("gen_ai.usage.output_tokens", "gen_ai.usage.completion_tokens", "llm.token_count.completion")
MODEL_KEYS = ("gen_ai.response.model", "gen_ai.request.model", "llm.model_name")
TEXT_MARKERS = ("prompt", "completion", "input.value", "output.value", "gen_ai.input.messages",
                "gen_ai.output.messages", "llm.input_messages", "llm.output_messages", "message.content")


def _value(v: Any) -> Any:
    if isinstance(v, dict):
        for k in ("stringValue", "intValue", "doubleValue", "boolValue"):
            if k in v:
                return int(v[k]) if k == "intValue" else v[k]
        if "arrayValue" in v:
            return [_value(x) for x in v["arrayValue"].get("values", [])]
        return None
    return v


def attributes(items: list[dict[str, Any]] | None, drop_text: bool = True) -> dict[str, Any]:
    """OTLP key/value list to a dict, dropping prompt and completion text by default."""
    out: dict[str, Any] = {}
    for kv in items or []:
        key = kv.get("key", "")
        if drop_text and any(m in key for m in TEXT_MARKERS) and "token" not in key:
            continue
        out[key] = _value(kv.get("value"))
    return out


def _first(attrs: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for k in keys:
        if attrs.get(k) not in (None, ""):
            return attrs[k]
    return None


@dataclass
class IngestStats:
    """What one request contributed."""

    spans: int = 0
    llm_spans: int = 0
    dropped_workflows: set[str] = field(default_factory=set)
    rows: int = 0


def protobuf_to_json(body: bytes) -> dict[str, Any]:
    """Decode an OTLP protobuf ``ExportTraceServiceRequest`` to the OTLP JSON shape."""
    from google.protobuf.json_format import MessageToDict
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

    msg = ExportTraceServiceRequest()
    msg.ParseFromString(body)
    return MessageToDict(msg)


def aggregate(db: Session, org_id: int, project_id: int, payload: dict[str, Any], pricer: Pricer | None = None,
              drop_text: bool = True) -> IngestStats:
    """Fold LLM spans into ``usage_daily``. Raw spans are never stored."""
    pricer = pricer or Pricer()
    stats = IngestStats()
    acc: dict[tuple[str, str, date], list[float]] = defaultdict(lambda: [0, 0, 0.0, 0])
    for rs in payload.get("resourceSpans", []):
        res_attrs = attributes((rs.get("resource") or {}).get("attributes"), drop_text)
        for ss in rs.get("scopeSpans", []) or rs.get("instrumentationLibrarySpans", []):
            for span in ss.get("spans", []):
                stats.spans += 1
                a = {**res_attrs, **attributes(span.get("attributes"), drop_text)}
                tin, tout = _first(a, IN_KEYS), _first(a, OUT_KEYS)
                if tin is None and tout is None:
                    continue
                wf = str(_first(a, WORKFLOW_KEYS) or res_attrs.get("service.name") or "default")
                agent = str(_first(a, AGENT_KEYS) or "unknown")
                ns = int(span.get("startTimeUnixNano") or 0)
                day = datetime.fromtimestamp(ns / 1e9, UTC).date() if ns else datetime.now(UTC).date()
                cost = a.get("prune.cost_usd")
                if cost is None:
                    cost = pricer.cost(_first(a, MODEL_KEYS), int(tin or 0), int(tout or 0)) or 0.0
                row = acc[(wf, agent, day)]
                row[0] += int(tin or 0)
                row[1] += int(tout or 0)
                row[2] += float(cost)
                row[3] += 1
                stats.llm_spans += 1
    plan = plan_for(db, org_id)
    workflows: dict[str, Workflow | None] = {}
    for (wf_name, agent, day), (tin, tout, cost, calls) in acc.items():
        if wf_name not in workflows:
            w = db.scalar(select(Workflow).where(Workflow.project_id == project_id, Workflow.name == wf_name))
            if w is None:
                from sqlalchemy import func

                n = db.scalar(select(func.count()).select_from(Workflow).where(Workflow.org_id == org_id)) or 0
                if plan.max_workflows is not None and n >= plan.max_workflows:
                    workflows[wf_name] = None
                else:
                    w = Workflow(org_id=org_id, project_id=project_id, name=wf_name)
                    db.add(w)
                    db.flush()
            workflows[wf_name] = w
        w = workflows[wf_name]
        if w is None:
            stats.dropped_workflows.add(wf_name)
            continue
        row = db.scalar(select(UsageDaily).where(UsageDaily.workflow_id == w.id, UsageDaily.agent_id == agent,
                                                 UsageDaily.day == day))
        if row is None:
            row = UsageDaily(workflow_id=w.id, agent_id=agent, day=day, tokens_in=0, tokens_out=0, cost_usd=0.0,
                             calls=0)
            db.add(row)
        row.tokens_in += int(tin)
        row.tokens_out += int(tout)
        row.cost_usd += float(cost)
        row.calls += int(calls)
        stats.rows += 1
    db.flush()
    return stats


def daily_shares(db: Session, workflow_id: int, since: date | None = None) -> dict[date, dict[str, float]]:
    """Each agent's share of cost (tokens when cost is 0) per day."""
    q = select(UsageDaily).where(UsageDaily.workflow_id == workflow_id)
    if since is not None:
        q = q.where(UsageDaily.day >= since)
    by_day: dict[date, dict[str, float]] = defaultdict(dict)
    rows = list(db.scalars(q))
    use_cost = sum(r.cost_usd for r in rows) > 0
    for r in rows:
        by_day[r.day][r.agent_id] = r.cost_usd if use_cost else float(r.tokens_in + r.tokens_out)
    out: dict[date, dict[str, float]] = {}
    for d, vals in sorted(by_day.items()):
        total = sum(vals.values())
        out[d] = {k: (v / total if total else 0.0) for k, v in sorted(vals.items())}
    return out
