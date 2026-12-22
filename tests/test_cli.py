"""CLI commands and exit codes, run against a copy of the support example."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import httpx
import pytest
from prune_cli.app import app
from typer.testing import CliRunner

ROOT = Path(__file__).resolve().parents[1]
runner = CliRunner()


@pytest.fixture
def project(tmp_path, monkeypatch):
    dst = tmp_path / "support"
    shutil.copytree(ROOT / "examples" / "support_team", dst, ignore=shutil.ignore_patterns(".prune", "__pycache__"))
    monkeypatch.chdir(dst)
    monkeypatch.setenv("PRUNE_HOME", str(tmp_path / "home"))
    # Keep the test quick.
    cfg = (dst / "prune.yaml").read_text().replace("sample: 30", "sample: 12").replace("max_repeats: 4", "max_repeats: 3")
    (dst / "prune.yaml").write_text(cfg)
    return dst


def run(*args):
    return runner.invoke(app, list(args), catch_exceptions=False)


def test_help_and_version():
    assert run("--help").exit_code == 0
    r = run("--version")
    assert r.exit_code == 0 and f"prune {__import__('prune_core').__version__}" in r.output


def test_init(tmp_path):
    (tmp_path / "app.py").write_text("from langgraph.graph import StateGraph\n")
    r = run("init", "--dir", str(tmp_path))
    assert r.exit_code == 0 and "langgraph" in r.output
    assert "adapter: langgraph" in (tmp_path / "prune.yaml").read_text()
    assert (tmp_path / "evals" / "tasks.jsonl").exists()
    assert run("init", "--dir", str(tmp_path)).exit_code == 1
    r = run("init", "--dir", str(tmp_path / "x"), "--adapter", "python")
    assert r.exit_code == 0 and (tmp_path / "x" / "prune.yaml").exists()
    r = run("init", "--dir", str(tmp_path / "c"), "--adapter", "crewai")
    text = (tmp_path / "c" / "prune.yaml").read_text()
    assert "field: raw" in text and "prune-agents.dev" not in text


def test_init_python_config_validates(tmp_path):
    from prune_core.config import load_config

    tmp_path.mkdir(exist_ok=True)
    assert run("init", "--dir", str(tmp_path), "--adapter", "python").exit_code == 0
    cfg = load_config(tmp_path / "prune.yaml")
    assert [a.id for a in cfg.workflow.agents] == ["manager", "researcher", "writer"]


def test_config_error_exit_1(project):
    (project / "prune.yaml").write_text("version: 1\nworkflow: {adapter: nope, target: 'a:b'}\nscoring: {}\n")
    r = run("discover")
    assert r.exit_code == 1 and "prune.yaml:2" in r.output


def test_discover_audit_report_diff(project):
    r = run("discover")
    assert r.exit_code == 0 and "writer" in r.output and "side effects" in r.output
    r = run("audit", "--dry-run")
    assert r.exit_code == 0 and "Planned runs" in r.output and "Estimated cost" in r.output
    r = run("audit", "--out", "out1")
    assert r.exit_code == 0, r.output
    assert "reviewer" in r.output and "Recommended cut" in r.output
    res = json.loads((project / "out1" / "results.json").read_text())
    assert res["recommended"]["removed"] == ["reviewer"]
    assert (project / "out1" / "prune.lock.yaml").exists()
    r = run("audit", "--resume", "--out", "out2")
    assert r.exit_code == 0
    r = run("report", "out1/results.json", "--out", "rerendered")
    assert r.exit_code == 0 and (project / "rerendered" / "report.html").exists()
    r = run("diff", "out1/results.json", "out2/results.json")
    assert r.exit_code == 0 and "audit diff" in r.output
    assert run("diff", "out1/results.json", "out2/results.json", "--json").exit_code == 0
    assert run("report", "missing.json").exit_code == 1


def test_budget_stop_exit_2_with_partial_report(project):
    r = run("audit", "--budget", "0.02", "--out", "partial")
    assert r.exit_code == 2
    data = json.loads((project / "partial" / "results.json").read_text())
    assert data["stopped_by_budget"] is True
    assert (project / "partial" / "report.md").exists()



def test_failing_baseline_exit_4(project):
    (project / "broken.py").write_text(
        "def build(excluded):\n"
        "    def run(task):\n"
        "        raise RuntimeError('429: no credits remaining')\n"
        "    return run\n")
    cfg = (project / "prune.yaml").read_text().replace('target: "team:build"', 'target: "broken:build"')
    (project / "prune.yaml").write_text(cfg)
    r = run("audit", "--out", "failed")
    assert r.exit_code == 4, r.output
    data = json.loads((project / "failed" / "results.json").read_text())
    assert data["baseline_failed"] is True and data["recommended"]["removed"] == []
    assert "no agent was tested" in (project / "failed" / "report.md").read_text()

def test_check_exit_3_and_summary(project):
    r = run("check", "--summary", "summary.md", "--out", "chk")
    assert r.exit_code == 3
    md = (project / "summary.md").read_text(encoding="utf-8")
    assert "<!-- prune-check -->" in md and "`reviewer`" in md
    r = run("check", "--min-saving", "99%", "--baseline", "chk/results.json", "--out", "chk2")
    assert r.exit_code == 0
    # Cost rose: fake a cheaper old baseline.
    old = json.loads((project / "chk" / "results.json").read_text())
    old["baseline"]["cost_per_task"] /= 2
    (project / "old.json").write_text(json.dumps(old))
    r = run("check", "--min-saving", "99%", "--baseline", "old.json", "--max-cost-increase", "10%", "--out", "c3")
    assert r.exit_code == 3 and "cost per task rose" in r.output


def test_dataset_import_and_build(project):
    r = run("dataset", "import", "--from", "langsmith", str(ROOT / "tests" / "data" / "langsmith_runs.json"))
    assert r.exit_code == 0 and "2 tasks" in r.output and "3 tool fixtures" in r.output
    r = run("dataset", "build", "--size", "1", "--out", "evals/built.jsonl", "--by", "agent")
    assert r.exit_code == 0
    assert len((project / "evals" / "built.jsonl").read_text().splitlines()) == 1
    assert run("dataset", "import", "--from", "bogus", "x").exit_code == 1


def test_calibrate_with_fake_judge(project, monkeypatch):
    monkeypatch.setenv("PRUNE_FAKE_JUDGE", "1")
    cfg = (project / "prune.yaml").read_text().replace(
        '    - name: helpful\n      type: python\n      path: "team:score"',
        '    - name: helpful\n      type: llm_judge\n      rubric_text: "Is the reply helpful?"')
    (project / "prune.yaml").write_text(cfg)
    r = runner.invoke(app, ["calibrate", "--samples", "3"], input="y\ny\nn\n")
    assert r.exit_code == 0, r.output
    assert "Agreement:" in r.output and "67%" in r.output
    saved = json.loads((project / ".prune" / "calibration.json").read_text())
    assert saved["total"] == 3


def test_calibrate_without_judge(project):
    assert run("calibrate").exit_code == 1


def test_login_and_push(project, monkeypatch, tmp_path):
    assert run("audit", "--out", "o").exit_code == 0
    assert run("push", "o/results.json").exit_code == 1  # not logged in
    assert run("login", "--api-key", "bad").exit_code == 1
    assert run("login", "--api-key", "prn_test_123", "--api-url", "http://api.test").exit_code == 0
    sent = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        sent.update(url=url, json=json, headers=headers)
        return httpx.Response(201, json={"id": 7, "workflow_name": "team"})

    monkeypatch.setattr(httpx, "post", fake_post)
    r = run("push", "o/results.json")
    assert r.exit_code == 0 and "Uploaded audit 7" in r.output
    assert sent["url"] == "http://api.test/v1/audits"
    assert sent["headers"]["Authorization"] == "Bearer prn_test_123"
    worst = [w for f in sent["json"]["results"]["findings"] for w in f["worst_tasks"]]
    assert worst and all(str(w["input"]).startswith("sha256:") for w in worst)
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(403, text="plan limit"))
    assert run("push", "o/results.json").exit_code == 1


def test_push_screen(project, monkeypatch, tmp_path):
    from datetime import UTC, datetime

    from prune_core.models import ScreenFinding, ScreenResult, ScreenVerdict

    now = datetime.now(UTC)
    screen = ScreenResult(prune_version="0.5.0", workflow="team", input_source="tasks", started_at=now,
                          finished_at=now, n_inputs=3, repeats=2, variant_repeats=2, margin=0.1, confidence=0.9,
                          findings=[ScreenFinding(agent_id="reviewer", verdict=ScreenVerdict.NO_CHANGE_SEEN)])
    path = tmp_path / "screen.json"
    path.write_text(screen.model_dump_json(), encoding="utf-8")
    assert run("login", "--api-key", "prn_test_123", "--api-url", "http://api.test").exit_code == 0
    sent = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        sent.update(url=url, json=json)
        return httpx.Response(201, json={"id": 3, "workflow_name": "team"})

    monkeypatch.setattr(httpx, "post", fake_post)
    r = run("push", str(path), "--commit", "abc")
    assert r.exit_code == 0 and "Uploaded screen 3" in r.output
    assert sent["url"] == "http://api.test/v1/screens"
    assert sent["json"]["results"]["findings"][0]["verdict"] == "no_change_seen"
    assert sent["json"]["commit_sha"] == "abc"


def test_pricing_commands(monkeypatch):
    assert run("pricing", "show", "gpt-4o").exit_code == 0

    def boom(*a, **k):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "get", boom)
    assert run("pricing", "update").exit_code == 1


def test_imported_traces_run_with_replayed_fixtures(project, monkeypatch):
    """M8 acceptance: imported LangSmith runs become runnable tasks with fixtures."""
    monkeypatch.setenv("PRUNE_FAKE_JUDGE", "1")
    r = run("dataset", "import", "--from", "langsmith", str(ROOT / "tests" / "data" / "langsmith_runs.json"),
            "--out", "evals/imported.jsonl")
    assert r.exit_code == 0
    cfg = (project / "prune.yaml").read_text()
    cfg = cfg.replace("path: tasks.jsonl", "path: evals/imported.jsonl")
    cfg = cfg.replace('    - name: helpful\n      type: python\n      path: "team:score"',
                      '    - name: as_good\n      type: reference_similarity')
    (project / "prune.yaml").write_text(cfg)
    r = run("audit", "--out", "imp")
    assert r.exit_code == 0, r.output
    data = json.loads((project / "imp" / "results.json").read_text())
    assert data["baseline"]["n_tasks"] == 2
    assert all(rate == 0 for rate in data["fixture_miss_rates"].values())
    from prune_core.store import Store

    store = Store(project / ".prune" / "store.sqlite")
    trials = store.trials(data["config_hash"])
    store.close()
    assert trials and all(t.tool_calls >= 1 and not t.fixture_miss for t in trials if t.error is None)


def test_otel_import_cli(project):
    r = run("dataset", "import", "--from", "otel", str(ROOT / "tests" / "data" / "phoenix_spans.json"),
            "--out", "evals/otel.jsonl")
    assert r.exit_code == 0 and "2 tasks and 1 tool fixtures" in r.output


def test_audit_mirrors_latest_and_push_defaults_to_it(project, monkeypatch):
    r = run("audit")
    assert r.exit_code == 0, r.output
    latest = project / ".prune" / "latest"
    assert (latest / "results.json").exists() and (latest / "report.html").exists()
    stamped = [p for p in (project / ".prune").iterdir() if p.is_dir() and p.name not in ("latest",)]
    assert len(stamped) == 1 and (stamped[0] / "results.json").exists()
    assert run("login", "--api-key", "prn_test_123", "--api-url", "http://api.test").exit_code == 0
    sent = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        sent.update(json=json)
        return httpx.Response(201, json={"id": 1, "workflow_name": "team"})

    monkeypatch.setattr(httpx, "post", fake_post)
    assert run("push").exit_code == 0
    assert sent["json"]["results"]["config_hash"] == json.loads((latest / "results.json").read_text())["config_hash"]
