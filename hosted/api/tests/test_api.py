"""Hosted API acceptance tests (spec M10-M11)."""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import time
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from conftest import Account, set_plan, user_headers
from fastapi.testclient import TestClient
from prune_api import db as dbmod
from prune_api.auth import hash_key
from prune_api.services.alerts import evaluate_all
from sqlalchemy import select


def _ns(d: date) -> str:
    return str(int(datetime(d.year, d.month, d.day, 12, tzinfo=UTC).timestamp() * 1e9))


def otlp(spans: list[tuple[str, str, int, int, date]], extra: dict[str, str] | None = None) -> dict[str, Any]:
    """Build an OTLP JSON payload: (workflow, agent, tokens_in, tokens_out, day)."""
    out = []
    for wf, agent, tin, tout, d in spans:
        attrs = [{"key": "prune.workflow", "value": {"stringValue": wf}},
                 {"key": "gen_ai.agent.name", "value": {"stringValue": agent}},
                 {"key": "gen_ai.request.model", "value": {"stringValue": "gpt-4o-mini"}},
                 {"key": "gen_ai.usage.input_tokens", "value": {"intValue": str(tin)}},
                 {"key": "gen_ai.usage.output_tokens", "value": {"intValue": str(tout)}}]
        for k, v in (extra or {}).items():
            attrs.append({"key": k, "value": {"stringValue": v}})
        out.append({"traceId": "ab" * 16, "spanId": "cd" * 8, "name": "chat",
                    "startTimeUnixNano": _ns(d), "endTimeUnixNano": _ns(d), "attributes": attrs})
    return {"resourceSpans": [{"resource": {"attributes": []}, "scopeSpans": [{"spans": out}]}]}


# --- auth, keys, isolation -------------------------------------------------------------------------------------------


def test_health_and_onboarding(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/v1/me").status_code == 401
    me = client.get("/v1/me", headers=user_headers("ada@example.com")).json()
    assert me["role"] == "owner" and me["plan"]["name"] == "free" and len(me["orgs"]) == 1


def test_api_keys_are_hashed_and_shown_once(client: TestClient) -> None:
    acct = Account(client, "a@example.com")
    assert acct.key.startswith("prn_")
    listed = client.get("/v1/api-keys", headers=acct.h).json()
    assert listed[0]["prefix"] == "_".join(acct.key.split("_")[:2]) and "key" not in listed[0]
    with dbmod.session_factory()() as s:
        row = s.scalar(select(dbmod.ApiKey))
        assert row is not None and row.hash == hash_key(acct.key) and acct.key not in json.dumps(
            {"h": row.hash, "p": row.prefix})
    # API keys cannot act as user sessions, and a revoked key stops working.
    assert client.get("/v1/me", headers=acct.kh).status_code == 401
    client.delete(f"/v1/api-keys/{listed[0]['id']}", headers=acct.h)
    assert client.post("/v1/otlp/v1/traces", json={}, headers=acct.kh).status_code == 401


def test_bad_tokens_rejected(client: TestClient) -> None:
    assert client.get("/v1/me", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.post("/v1/audits", json={}, headers={"Authorization": "Bearer prn_dead_beef"}).status_code == 401


def test_key_scopes(client: TestClient, audit_results: dict[str, Any]) -> None:
    acct = Account(client, "s@example.com")
    k = client.post("/v1/api-keys", json={"project_id": acct.project_id, "scopes": ["otlp:write"]},
                    headers=acct.h).json()["key"]
    r = client.post("/v1/audits", json={"results": audit_results}, headers={"Authorization": f"Bearer {k}"})
    assert r.status_code == 403
    assert client.post("/v1/api-keys", json={"project_id": acct.project_id, "scopes": ["admin"]},
                       headers=acct.h).status_code == 422


def test_org_isolation(client: TestClient, audit_results: dict[str, Any]) -> None:
    a = Account(client, "alice@a.com", plan="pro")
    b = Account(client, "bob@b.com", plan="pro")
    up = a.upload(audit_results).json()
    wf, audit = up["workflow_id"], up["id"]
    name = audit_results["workflow"]["name"]
    client.post("/v1/otlp/v1/traces", json=otlp([(name, "writer", 10, 5, date.today())]), headers=a.kh)
    rule = client.post("/v1/alert-rules", json={"project_id": a.project_id, "kind": "new_agent",
                                                "email": "ops@a.com"}, headers=a.h).json()
    for path in (f"/v1/workflows/{wf}", f"/v1/workflows/{wf}/audits", f"/v1/workflows/{wf}/usage",
                 f"/v1/audits/{audit}", f"/v1/audits/{audit}/report", f"/v1/audits/{audit}/diff/{audit}",
                 f"/v1/audits/{audit}/pdf"):
        assert client.get(path, headers=a.h).status_code == 200, path
        assert client.get(path, headers=b.h).status_code == 404, path
    assert client.get("/v1/workflows", headers=b.h).json() == []
    assert client.get("/v1/alert-rules", headers=b.h).json() == []
    assert client.delete(f"/v1/alert-rules/{rule['id']}", headers=b.h).status_code == 404
    assert client.post("/v1/api-keys", json={"project_id": a.project_id}, headers=b.h).status_code == 404
    # Bob cannot switch into Alice's org.
    assert client.get("/v1/me", headers=user_headers("bob@b.com", a.org_id)).status_code == 403
    # Bob's key cannot write into Alice's project: his upload lands in his own org.
    bup = b.upload(audit_results).json()
    assert bup["workflow_id"] != wf
    assert [w["id"] for w in client.get("/v1/workflows", headers=a.h).json()] == [wf]


def test_members_and_roles(client: TestClient) -> None:
    owner = Account(client, "owner@x.com")
    m = client.post("/v1/members", json={"email": "Dev@x.com"}, headers=owner.h).json()
    assert m["email"] == "dev@x.com"
    dev = user_headers("dev@x.com", owner.org_id)
    assert client.get("/v1/workflows", headers=dev).status_code == 200
    assert client.post("/v1/api-keys", json={"project_id": owner.project_id}, headers=dev).status_code == 403
    assert len(client.get("/v1/members", headers=owner.h).json()) == 2
    owner_row = client.get("/v1/members", headers=owner.h).json()[0]
    assert client.delete(f"/v1/members/{owner_row['id']}", headers=owner.h).status_code == 400


# --- audits ----------------------------------------------------------------------------------------------------------


def test_upload_list_get_report_diff(client: TestClient, audit_results: dict[str, Any]) -> None:
    acct = Account(client, "u@example.com")
    first = acct.upload(audit_results, source="cli", commit_sha="abc123", report_html="<html>r</html>")
    assert first.status_code == 201, first.text
    newer = copy.deepcopy(audit_results)
    newer["baseline"]["cost_per_task"] *= 0.5
    second = acct.upload(newer).json()
    wf = first.json()["workflow_id"]
    assert second["workflow_id"] == wf
    audits = client.get(f"/v1/workflows/{wf}/audits", headers=acct.h).json()
    assert len(audits) == 2 and audits[1]["commit_sha"] == "abc123"
    page = client.get(f"/v1/workflows/{wf}", headers=acct.h).json()
    assert len(page["timeline"]) == 2
    verdicts = {v["agent_id"]: v["verdict"] for v in page["verdicts"]}
    assert set(verdicts) == {f["agent_id"] for f in audit_results["findings"]}
    full = client.get(f"/v1/audits/{first.json()['id']}", headers=acct.h).json()
    assert full["results"]["config_hash"] == audit_results["config_hash"]
    rep = client.get(f"/v1/audits/{first.json()['id']}/report", headers=acct.h)
    assert rep.text == "<html>r</html>" and "default-src 'none'" in rep.headers["content-security-policy"]
    rendered = client.get(f"/v1/audits/{second['id']}/report", headers=acct.h).text
    assert "<html" in rendered.lower()
    d = client.get(f"/v1/audits/{first.json()['id']}/diff/{second['id']}", headers=acct.h).json()
    assert "markdown" in d and d["diff"]


def test_upload_rejects_bad_results(client: TestClient, audit_results: dict[str, Any]) -> None:
    acct = Account(client, "v@example.com")
    assert acct.upload({"nope": 1}).status_code == 422
    assert acct.upload(audit_results, source="weird").status_code == 422


def test_free_plan_limits(client: TestClient, audit_results: dict[str, Any]) -> None:
    acct = Account(client, "f@example.com")
    assert acct.upload(audit_results).status_code == 201
    other = copy.deepcopy(audit_results)
    other["workflow"]["name"] = "second"
    assert acct.upload(other).status_code == 402  # Free: one workflow
    assert acct.upload(audit_results, source="action").status_code == 402  # CI comments need Pro
    audit_id = client.get("/v1/workflows", headers=acct.h).json()[0]["latest"]["id"]
    assert client.get(f"/v1/audits/{audit_id}/pdf", headers=acct.h).status_code == 402
    assert client.post("/v1/alert-rules", json={"project_id": acct.project_id, "kind": "new_agent",
                                                "email": "x@y.z"}, headers=acct.h).status_code == 402
    assert client.put("/v1/brand", json={"agency_name": "Acme"}, headers=acct.h).status_code == 402
    assert client.post("/v1/projects", json={"name": "c", "client_name": "Client"},
                       headers=acct.h).status_code == 402
    set_plan(acct.org_id, "pro")
    assert acct.upload(other).status_code == 201
    assert acct.upload(audit_results, source="action").status_code == 201


def test_free_history_is_30_days(client: TestClient, audit_results: dict[str, Any]) -> None:
    acct = Account(client, "h@example.com")
    up = acct.upload(audit_results).json()
    with dbmod.session_factory()() as s:
        a = s.get(dbmod.Audit, up["id"])
        assert a is not None
        a.created_at = datetime.now(UTC) - timedelta(days=45)
        s.commit()
    acct.upload(audit_results)
    assert len(client.get(f"/v1/workflows/{up['workflow_id']}/audits", headers=acct.h).json()) == 1
    set_plan(acct.org_id, "pro")
    assert len(client.get(f"/v1/workflows/{up['workflow_id']}/audits", headers=acct.h).json()) == 2


def test_pdf_branding(client: TestClient, audit_results: dict[str, Any]) -> None:
    acct = Account(client, "p@example.com", plan="agency")
    audit = acct.upload(audit_results).json()["id"]
    r = client.put("/v1/brand", json={"agency_name": "Acme Agency", "primary_color": "#123456",
                                      "logo_data_uri": "data:image/png;base64,AAAA"}, headers=acct.h)
    assert r.status_code == 200 and r.json()["agency_name"] == "Acme Agency"
    assert client.put("/v1/brand", json={"logo_data_uri": "https://evil"}, headers=acct.h).status_code == 422
    pdf = client.get(f"/v1/audits/{audit}/pdf", headers=acct.h)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert pdf.headers["content-type"] == "application/pdf"


def test_pdf_unavailable_is_503(client: TestClient, audit_results: dict[str, Any]) -> None:
    from prune_api.services import pdf as pdfmod

    acct = Account(client, "q@example.com", plan="pro")
    audit = acct.upload(audit_results).json()["id"]

    def broken(html: str) -> bytes:
        raise pdfmod.PdfUnavailable("no pango")

    pdfmod.set_renderer(broken)
    assert client.get(f"/v1/audits/{audit}/pdf", headers=acct.h).status_code == 503


# --- OTLP ingest -----------------------------------------------------------------------------------------------------


def test_otlp_aggregates_and_drops_text(client: TestClient) -> None:
    acct = Account(client, "o@example.com")
    today = date.today()
    payload = otlp([("wf", "writer", 100, 50, today), ("wf", "writer", 100, 50, today),
                    ("wf", "reviewer", 10, 5, today)], extra={"gen_ai.prompt": "SECRET PROMPT",
                                                               "llm.output_messages": "SECRET OUT"})
    payload["resourceSpans"][0]["scopeSpans"][0]["spans"].append(
        {"name": "tool", "startTimeUnixNano": _ns(today), "attributes": []})
    r = client.post("/v1/otlp/v1/traces", json=payload, headers=acct.kh).json()
    assert r == {"spans": 4, "llm_spans": 3, "rows": 2, "dropped_workflows": []}
    wf = client.get("/v1/workflows", headers=acct.h).json()[0]
    usage = {u["agent_id"]: u for u in client.get(f"/v1/workflows/{wf['id']}/usage", headers=acct.h).json()}
    assert usage["writer"]["tokens_in"] == 200 and usage["writer"]["calls"] == 2
    assert usage["writer"]["cost_usd"] > usage["reviewer"]["cost_usd"] > 0
    with dbmod.session_factory()() as s:
        dump = json.dumps([str(v) for row in s.execute(select(dbmod.UsageDaily)).all() for v in row])
    assert "SECRET" not in dump
    page = client.get(f"/v1/workflows/{wf['id']}", headers=acct.h).json()
    share = page["cost_share"][0]
    assert share["writer"] > 0.9 and abs(share["writer"] + share["reviewer"] - 1) < 1e-9


def test_otlp_respects_workflow_limit_and_bad_payload(client: TestClient) -> None:
    acct = Account(client, "l@example.com")
    r = client.post("/v1/otlp/v1/traces", json=otlp([("one", "a", 1, 1, date.today()),
                                                     ("two", "a", 1, 1, date.today())]), headers=acct.kh).json()
    assert r["dropped_workflows"] == ["two"]
    bad = client.post("/v1/otlp/v1/traces", content=b"{not json", headers={**acct.kh,
                                                                            "content-type": "application/json"})
    assert bad.status_code == 400


def test_otel_attributes_helper() -> None:
    from prune_api.services.ingest import attributes

    attrs = attributes([{"key": "input.value", "value": {"stringValue": "x"}},
                        {"key": "llm.token_count.prompt", "value": {"intValue": "3"}},
                        {"key": "tags", "value": {"arrayValue": {"values": [{"stringValue": "a"}]}}}])
    assert attrs == {"llm.token_count.prompt": 3, "tags": ["a"]}
    assert "input.value" in attributes([{"key": "input.value", "value": {"stringValue": "x"}}], drop_text=False)


# --- alerts ----------------------------------------------------------------------------------------------------------


def test_cost_share_alert_fires_once_and_delivers(client: TestClient, sent: list[Any]) -> None:
    acct = Account(client, "al@example.com", plan="pro")
    today = date.today()
    week_ago = today - timedelta(days=7)
    spans = [("wf", "writer", 100, 0, week_ago), ("wf", "reviewer", 100, 0, week_ago),
             ("wf", "writer", 100, 0, today), ("wf", "reviewer", 300, 0, today)]
    client.post("/v1/otlp/v1/traces", json=otlp(spans), headers=acct.kh)
    rule = client.post("/v1/alert-rules", json={
        "project_id": acct.project_id, "kind": "cost_share_rise", "threshold_pct": 20, "window_days": 7,
        "email": "ops@example.com", "slack_webhook_url": "https://hooks.slack.com/services/T/B/X"},
        headers=acct.h).json()
    fired = client.post(f"/v1/alert-rules/{rule['id']}/evaluate", headers=acct.h).json()
    assert [a["agent_id"] for a in fired] == ["reviewer"]
    assert "50%" in fired[0]["message"] and "75%" in fired[0]["message"]
    urls = [u for u, _ in sent]
    assert "https://api.resend.com/emails" in urls and any("hooks.slack.com" in u for u in urls)
    # Deduplicated: the same day does not fire twice, including from the worker path.
    assert client.post(f"/v1/alert-rules/{rule['id']}/evaluate", headers=acct.h).json() == []
    with dbmod.session_factory()() as s:
        assert evaluate_all(s) == []
    alerts = client.get("/v1/alerts", headers=acct.h).json()
    assert len(alerts) == 1 and alerts[0]["delivered"] == {"email": True, "slack": True}


def test_cost_share_alert_suppressed_by_recent_keep_audit(client: TestClient, audit_results: dict[str, Any]) -> None:
    acct = Account(client, "keep@example.com", plan="pro")
    results = copy.deepcopy(audit_results)
    results["workflow"]["name"] = "wf"
    for f in results["findings"]:
        if f["agent_id"] == "reviewer":
            f["verdict"] = "keep"
    acct.upload(results)
    today = date.today()
    spans = [("wf", "writer", 100, 0, today - timedelta(days=7)), ("wf", "reviewer", 100, 0, today - timedelta(days=7)),
             ("wf", "writer", 100, 0, today), ("wf", "reviewer", 300, 0, today)]
    client.post("/v1/otlp/v1/traces", json=otlp(spans), headers=acct.kh)
    rule = client.post("/v1/alert-rules", json={"project_id": acct.project_id, "kind": "cost_share_rise",
                                                "email": "ops@example.com"}, headers=acct.h).json()
    assert client.post(f"/v1/alert-rules/{rule['id']}/evaluate", headers=acct.h).json() == []


def test_new_agent_alert(client: TestClient, audit_results: dict[str, Any]) -> None:
    acct = Account(client, "na@example.com", plan="pro")
    results = copy.deepcopy(audit_results)
    results["workflow"]["name"] = "wf"
    acct.upload(results)
    client.post("/v1/otlp/v1/traces", json=otlp([("wf", "writer", 1, 1, date.today()),
                                                 ("wf", "summariser", 1, 1, date.today())]), headers=acct.kh)
    rule = client.post("/v1/alert-rules", json={"project_id": acct.project_id, "kind": "new_agent",
                                                "email": "ops@example.com"}, headers=acct.h).json()
    fired = client.post(f"/v1/alert-rules/{rule['id']}/evaluate", headers=acct.h).json()
    assert [a["agent_id"] for a in fired] == ["summariser"]
    assert client.post(f"/v1/alert-rules/{rule['id']}/test", headers=acct.h).json() == {"email": True, "slack": None}


def test_alert_rule_validation(client: TestClient) -> None:
    acct = Account(client, "rv@example.com", plan="pro")
    base = {"project_id": acct.project_id, "kind": "new_agent"}
    assert client.post("/v1/alert-rules", json=base, headers=acct.h).status_code == 422
    assert client.post("/v1/alert-rules", json={**base, "slack_webhook_url": "https://evil.example/x"},
                       headers=acct.h).status_code == 422
    assert client.post("/v1/alert-rules", json={**base, "kind": "bogus", "email": "a@b.c"},
                       headers=acct.h).status_code == 422


# --- billing and auth ------------------------------------------------------------------------------------------------


def _paddle(body: dict[str, Any], secret: str = "paddle-dev-secret", ts: int | None = None) -> dict[str, Any]:
    raw = json.dumps(body).encode()
    ts = ts or int(time.time())
    h1 = hmac.new(secret.encode(), f"{ts}:".encode() + raw, hashlib.sha256).hexdigest()
    return {"content": raw, "headers": {"Paddle-Signature": f"ts={ts};h1={h1}", "content-type": "application/json"}}


def _stripe(body: dict[str, Any], secret: str = "stripe-dev-secret") -> dict[str, Any]:
    raw = json.dumps(body).encode()
    t = int(time.time())
    v1 = hmac.new(secret.encode(), f"{t}.".encode() + raw, hashlib.sha256).hexdigest()
    return {"content": raw, "headers": {"Stripe-Signature": f"t={t},v1={v1}", "content-type": "application/json"}}


def test_paddle_webhook_upgrades_and_cancels(client: TestClient) -> None:
    acct = Account(client, "pay@example.com")
    ev = {"event_type": "subscription.activated", "data": {
        "id": "sub_1", "status": "active", "customer_id": "ctm_1", "custom_data": {"org_id": acct.org_id},
        "items": [{"price": {"id": "pri_pro_test"}}],
        "current_billing_period": {"ends_at": "2027-01-19T00:00:00Z"}}}
    r = client.post("/v1/billing/webhook/paddle", **_paddle(ev))
    assert r.json() == {"org_id": acct.org_id, "plan": "pro", "status": "active"}
    assert client.get("/v1/billing/subscription", headers=acct.h).json()["plan"]["name"] == "pro"
    cancel = {"event_type": "subscription.canceled", "data": {"id": "sub_1", "status": "canceled",
                                                               "items": [{"price": {"id": "pri_pro_test"}}]}}
    client.post("/v1/billing/webhook/paddle", **_paddle(cancel))
    assert client.get("/v1/me", headers=acct.h).json()["plan"]["name"] == "free"
    assert client.post("/v1/billing/webhook/paddle", **_paddle(ev, secret="wrong")).status_code == 400
    assert client.post("/v1/billing/webhook/paddle", **_paddle(ev, ts=int(time.time()) - 3600)).status_code == 400
    assert client.post("/v1/billing/webhook/paddle", **_paddle({"event_type": "transaction.paid"})).json() == {
        "ignored": True}


def test_stripe_webhook(client: TestClient) -> None:
    acct = Account(client, "stripe@example.com")
    ev = {"type": "customer.subscription.created", "data": {"object": {
        "id": "sub_s", "customer": "cus_1", "status": "active", "current_period_end": 1800000000,
        "metadata": {"org_id": str(acct.org_id), "plan": "agency"}}}}
    assert client.post("/v1/billing/webhook/stripe", **_stripe(ev)).json()["plan"] == "agency"
    assert client.post("/v1/billing/webhook/stripe", **_stripe(ev, secret="x")).status_code == 400
    assert client.post("/v1/billing/webhook/bogus", content=b"{}").status_code == 404


def test_checkout_without_provider_keys_returns_test_url(client: TestClient) -> None:
    acct = Account(client, "co@example.com")
    url = client.post("/v1/billing/checkout", json={"plan": "pro"}, headers=acct.h).json()["url"]
    assert "test_checkout=pro" in url


def test_magic_link(client: TestClient, sent: list[Any]) -> None:
    assert client.post("/v1/auth/magic-link", json={"email": "m@example.com"}).status_code == 202
    url, payload = sent[-1]
    assert url == "https://api.resend.com/emails" and payload["to"] == ["m@example.com"]
    token = payload["text"].split("token=")[1].split()[0]
    from urllib.parse import unquote

    assert client.post("/v1/auth/verify", json={"token": unquote(token)}).json() == {"email": "m@example.com"}
    # A session token is not a magic-link token and vice versa.
    from prune_api.auth import issue_user_token

    assert client.post("/v1/auth/verify", json={"token": issue_user_token("m@example.com")}).status_code == 401
    magic = unquote(token)
    assert client.get("/v1/me", headers={"Authorization": f"Bearer {magic}"}).status_code == 401


def test_agency_client_workspace(client: TestClient) -> None:
    acct = Account(client, "ag@example.com", plan="agency")
    r = client.post("/v1/projects", json={"name": "acme-bot", "client_name": "Acme"}, headers=acct.h)
    assert r.status_code == 201 and r.json()["client_name"] == "Acme"
    assert len(client.get("/v1/projects", headers=acct.h).json()) == 2


@pytest.mark.parametrize("plan,limit", [("free", 1), ("pro", 3), ("agency", 20)])
def test_plan_table(plan: str, limit: int) -> None:
    from prune_api.plans import PLANS

    assert PLANS[plan].max_workflows == limit
