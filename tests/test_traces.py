"""`prune traces`: dead agents from exported traces, with no model calls."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from prune_cli.app import app
from prune_core.traces import TraceStatus, traces_schema
from typer.testing import CliRunner

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "data" / "traces"
runner = CliRunner()


def run(*args):
    return runner.invoke(app, list(args), catch_exceptions=False)


@pytest.fixture
def project(tmp_path, monkeypatch):
    dst = tmp_path / "proj"
    shutil.copytree(DATA, dst)
    monkeypatch.chdir(dst)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return dst


def stats(project: Path) -> dict[str, dict]:
    data = json.loads((project / ".prune" / "latest" / "traces.json").read_text(encoding="utf-8"))
    return {a["agent_id"]: a for a in data["agents"]}


def test_langsmith_dead_agent_and_errors(project):
    r = run("traces", "langsmith_dead_reviewer.json", "--from", "langsmith")
    assert r.exit_code == 0, r.output
    s = stats(project)
    assert s["reviewer"]["status"] == "dead" and s["reviewer"]["runs_called"] == 0
    assert s["triage"]["status"] == "ok" and s["triage"]["runs_called"] == 24
    assert s["researcher"]["status"] == "ok" and s["researcher"]["runs_called"] == 24  # half via langgraph_node
    assert s["writer"]["status"] == "errors" and s["writer"]["runs_errored"] == 6
    assert s["researcher"]["token_share"] == pytest.approx(0.5)
    text = " ".join(r.output.split()).lower()
    assert "reviewer is in your team definition but made no call in 24 of 24 runs" in text
    assert "check the routing before deleting" in text and "no model calls, nothing charged." in text
    assert "channelwrite" not in text  # LangGraph internals are not reported as unknown agents
    md = (project / ".prune" / "latest" / "traces.md").read_text(encoding="utf-8")
    assert "Never routed" in md and "not a saving" in md
    stamped = list((project / ".prune" / "traces").iterdir())
    assert len(stamped) == 1 and (stamped[0] / "traces.json").exists()


def test_otel_handoff_without_agent_span_is_routed_never_ran(project):
    r = run("traces", "otel_routed_reviewer.json", "--from", "otel")
    assert r.exit_code == 0, r.output
    s = stats(project)
    assert s["reviewer"]["status"] == "dead" and s["reviewer"]["runs_routed_not_run"] == 24
    assert "routed in 24 of 24 runs but never ran" in s["reviewer"]["note"]
    assert "a handoff targeted it in 24 runs" in " ".join(r.output.split())
    # Without an alias the triage spans ("Customer Triage") match no agent.
    assert s["triage"]["status"] == "dead" and "Customer Triage" in r.output


def test_alias_maps_trace_name_onto_agent(project):
    cfg = (project / "prune.yaml").read_text() + 'traces:\n  agent_aliases: {"Customer Triage": triage}\n'
    (project / "prune.yaml").write_text(cfg)
    assert run("traces", "otel_routed_reviewer.json", "--from", "otel").exit_code == 0
    s = stats(project)
    assert s["triage"]["status"] == "ok" and s["triage"]["runs_called"] == 24
    assert s["triage"]["token_share"] == pytest.approx(100 / 600)


def test_opik_empty_and_rare(project):
    assert run("traces", "opik_traces.json", "--from", "opik").exit_code == 0
    s = stats(project)
    assert s["writer"]["status"] == "empty" and s["writer"]["runs_empty"] == 12
    assert s["reviewer"]["status"] == "rare" and s["reviewer"]["runs_called"] == 1
    assert s["triage"]["status"] == "ok"


def test_too_few_runs_is_unknown(project):
    r = run("traces", "langsmith_five_runs.json", "--from", "langsmith", "--min-runs", "20", "--fail-on-idle")
    assert r.exit_code == 0
    assert {a["status"] for a in stats(project).values()} == {"unknown"}
    assert "Only 5 runs" in r.output


def test_fail_on_idle_exits_3(project):
    assert run("traces", "langsmith_dead_reviewer.json", "--from", "langsmith", "--fail-on-idle").exit_code == 3
    assert run("traces", "langsmith_dead_reviewer.json", "--from", "langsmith").exit_code == 0


def test_bad_input(project):
    assert run("traces", "missing.json", "--from", "langsmith").exit_code == 1
    assert run("traces", "opik_traces.json", "--from", "phoenix").exit_code == 1


def test_no_model_client_is_built(project, monkeypatch):
    import openai
    import prune_core.scoring.judge as judge

    built = []

    def boom(*a, **k):
        built.append(a)
        raise AssertionError("a model client was constructed")

    monkeypatch.setattr(openai.OpenAI, "__init__", boom)
    monkeypatch.setattr(openai.AsyncOpenAI, "__init__", boom)
    monkeypatch.setattr(judge.JudgeClient, "__init__", boom)
    r = run("traces", "langsmith_dead_reviewer.json", "--from", "langsmith")
    assert r.exit_code == 0, r.output
    assert built == []


def test_schema_is_current():
    schema = json.loads((ROOT / "schemas" / "traces.v1.json").read_text())
    assert schema == json.loads(json.dumps(traces_schema()))
    assert TraceStatus.DEAD.value == "dead"


def test_audit_skips_agents_traces_show_dead(tmp_path, monkeypatch):
    dst = tmp_path / "support"
    shutil.copytree(ROOT / "examples" / "support_team", dst, ignore=shutil.ignore_patterns(".prune", "__pycache__"))
    monkeypatch.chdir(dst)
    cfg = (dst / "prune.yaml").read_text().replace("sample: 30", "sample: 8").replace("max_repeats: 4", "max_repeats: 2")
    (dst / "prune.yaml").write_text(cfg)
    runs = json.loads((DATA / "langsmith_dead_reviewer.json").read_text())
    for r in runs:  # the support team's agents, with the reviewer still missing
        for c, name in zip(r["child_runs"], ("manager", "researcher", "writer"), strict=False):
            c["name"] = name
            c["extra"]["metadata"]["langgraph_node"] = name
        r["child_runs"].append({"id": r["id"] + "-pc", "name": "policy_checker", "run_type": "chain"})
    (dst / "traces.json").write_text(json.dumps(runs))
    r = run("audit", "--out", "o", "--traces", "traces.json", "--from", "langsmith")
    assert r.exit_code == 0, r.output
    result = json.loads((dst / "o" / "results.json").read_text())
    rev = next(f for f in result["findings"] if f["agent_id"] == "reviewer")
    assert rev["verdict"] == "never_ran" and "24 of 24 runs in traces.json" in rev["reason"]
    assert "reviewer" not in result["recommended"]["removed"]
    assert (dst / "o" / "traces.json").exists()
    assert run("audit", "--traces", "traces.json").exit_code == 1  # needs --from
