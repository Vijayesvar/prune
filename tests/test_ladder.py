"""prune screen, promote and quick on the fake provider, with no API key."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import typer
from prune_cli import ladder
from prune_cli.app import _check_drafts, app
from prune_core.models import Task
from typer.testing import CliRunner

DATA = Path(__file__).resolve().parent / "data" / "traces"
runner = CliRunner()

TEAM = '''
from prune_core.testing.fake_llm import FakeAgent, FakeWorld

WORLD = FakeWorld("ladder-team", [
    FakeAgent("triage", 0.0, tokens_per_call=80),
    FakeAgent("researcher", 0.3, tokens_per_call=300),
    FakeAgent("writer", 0.2, tokens_per_call=200),
    FakeAgent("reviewer", 0.0, tokens_per_call=250, never_runs=True),
], base_quality=0.4, answer_flip=0.01)
ORDER = [a.id for a in WORLD.agents]


def build(excluded):
    def run(task):
        return WORLD.run_pipeline(ORDER, set(excluded), task if isinstance(task, dict) else {"input": task})
    return run
'''

CONFIG = '''version: 1
workflow:
  adapter: python
  target: "ladder_team:build"
  agents: [{id: triage}, {id: researcher}, {id: writer}, {id: reviewer}]
dataset: {path: evals/tasks.jsonl}
scoring:
  mode: equivalence
  equivalence: {field: said, judge: false}
experiment: {concurrency: 4, bootstrap_resamples: 1000}
output: {dir: .prune/}
'''


@pytest.fixture
def project(tmp_path, monkeypatch):
    dst = tmp_path / "proj"
    dst.mkdir()
    shutil.copy(DATA / "langsmith_dead_reviewer.json", dst)
    (dst / "ladder_team.py").write_text(TEAM)
    (dst / "prune.yaml").write_text(CONFIG)
    monkeypatch.chdir(dst)
    monkeypatch.syspath_prepend(str(dst))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return dst


def run(*args, **kw):
    return runner.invoke(app, list(args), catch_exceptions=False, **kw)


def test_quick_flags_the_dead_reviewer_and_screens_the_rest(project):
    r = run("quick", "--traces", "langsmith_dead_reviewer.json", "--from", "langsmith", "--yes")
    text = " ".join(r.output.split())
    assert r.exit_code == 0, r.output
    assert "dead:" in text and "reviewer" in text
    assert "Dead in traces: reviewer" in text
    assert "No change seen: triage" in text
    data = json.loads((project / ".prune" / "latest" / "screen.json").read_text())
    verdicts = {f["agent_id"]: f["verdict"] for f in data["findings"]}
    assert verdicts == {"triage": "no_change_seen", "researcher": "changes_answers",
                        "writer": "changes_answers", "reviewer": "never_ran"}
    assert not list(project.rglob("prune.lock.yaml"))
    assert "cannot show that answers get better" in data["limits"]


def test_quick_asks_before_spending(project):
    r = run("quick", "--traces", "langsmith_dead_reviewer.json", "--from", "langsmith", input="n\n")
    assert r.exit_code == 0
    assert not (project / ".prune" / "latest" / "screen.json").exists()


def test_quick_refuses_a_large_spend_without_a_budget(project, monkeypatch):
    monkeypatch.setattr(ladder, "QUICK_UNSET_BUDGET_LIMIT", -1.0)
    monkeypatch.setattr(ladder, "_budget_set", lambda cfg, budget: False)

    async def estimate(self):
        return 100, 1.0

    monkeypatch.setattr("prune_core.engine.screen.Screen.estimate", estimate)
    r = runner.invoke(app, ["quick", "--traces", "langsmith_dead_reviewer.json", "--from", "langsmith"])
    assert r.exit_code == 1
    assert "budget_usd" in " ".join(r.output.split())


def test_screen_from_an_inputs_file_then_promote(project):
    (project / "inputs.txt").write_text("\n".join(f"question {i}" for i in range(25)) + "\n")
    r = run("screen", "--inputs", "inputs.txt")
    assert r.exit_code == 0, r.output
    assert "agrees with itself" in r.output
    r = run("promote")
    assert r.exit_code == 0, r.output
    rows = [json.loads(x) for x in (project / "evals" / "tasks.promoted.jsonl").read_text().splitlines() if x.strip()]
    assert len(rows) == 25 and all(x["expected_source"] == "full_team_draft" for x in rows)
    assert rows[0]["expected"]["said"]


def test_screen_needs_enough_inputs(project):
    (project / "inputs.txt").write_text("a\nb\nc\n")
    r = runner.invoke(app, ["screen", "--inputs", "inputs.txt"])
    assert r.exit_code == 1 and "at least 20 inputs" in r.output


def test_promote_without_a_screen(project):
    r = runner.invoke(app, ["promote"])
    assert r.exit_code == 1 and "prune screen" in r.output


def test_audit_refuses_unchecked_drafts():
    drafts = [Task(id=f"t{i}", expected="x", expected_source="full_team_draft") for i in range(3)]
    with pytest.raises(typer.Exit):
        _check_drafts(drafts, accept=False)
    assert "--accept-drafts" in (_check_drafts(drafts, accept=True) or "")
    mixed = [*drafts, Task(id="t9", expected="y")]
    assert "3 of 4" in (_check_drafts(mixed, accept=False) or "")
    assert _check_drafts([Task(id="a")], accept=False) is None
