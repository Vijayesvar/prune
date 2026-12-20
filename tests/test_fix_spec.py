"""Fixes from the 0.2.0 launch review: init, error text, push without a URL, summary output."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import httpx
import pytest
import yaml
from prune_cli import app as cli
from prune_cli.app import app
from prune_cli.init_scan import find_targets
from prune_core.models import AuditResult
from rich.console import Console
from typer.testing import CliRunner

ROOT = Path(__file__).resolve().parents[1]
INIT = ROOT / "tests" / "data" / "init"
runner = CliRunner()


def run(*args):
    return runner.invoke(app, list(args), catch_exceptions=False)


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    """The user modules `prune init` imports must not leak between tests."""
    monkeypatch.setattr(sys, "path", list(sys.path))
    yield
    for name, mod in list(sys.modules.items()):
        if str(getattr(mod, "__file__", "") or "").startswith(str(tmp_path)):
            sys.modules.pop(name, None)


def copy(name: str, tmp_path: Path) -> Path:
    dst = tmp_path / name
    shutil.copytree(INIT / name, dst)
    return dst


def target_line(project: Path) -> str:
    return next(line.strip() for line in (project / "prune.yaml").read_text().splitlines()
                if line.strip().startswith("target:"))


# ------------------------------------------------------------------ A1


def test_missing_adapter_message_keeps_brackets(tmp_path, monkeypatch):
    import prune_core.adapters as adapters

    monkeypatch.setitem(adapters._BUILTIN, "langgraph", "prune_missing_module_xyz:Adapter")
    monkeypatch.setattr(adapters, "entry_points", lambda group: [])
    monkeypatch.chdir(tmp_path)
    (tmp_path / "evals").mkdir()
    (tmp_path / "evals" / "tasks.jsonl").write_text('{"id": "t1", "input": {"q": "hi"}, "expected": "x"}\n')
    (tmp_path / "prune.yaml").write_text(
        'version: 1\nworkflow: {adapter: langgraph, target: "graph:build_graph"}\n'
        "dataset: {path: evals/tasks.jsonl}\nscoring: {quality: [{name: c, type: contains}]}\n")
    r = run("discover")
    assert r.exit_code == 1
    assert "pip install 'prune-agents[langgraph]'" in r.output.replace("\n", "")


def test_fail_prints_markup_literally(capsys):
    cli._fail("a [/x] b [langgraph]")
    assert "a [/x] b [langgraph]" in capsys.readouterr().err


# ------------------------------------------------------------------ A2


def test_push_and_login_without_url_send_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("PRUNE_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("PRUNE_API_URL", raising=False)
    monkeypatch.setenv("PRUNE_API_KEY", "prn_test_123")
    calls = []
    monkeypatch.setattr(httpx, "post", lambda *a, **k: calls.append(a) or httpx.Response(201, json={}))
    (tmp_path / "results.json").write_text("{}")
    r = run("push", str(tmp_path / "results.json"))
    assert r.exit_code == 1
    assert "The hosted app isn't available yet." in r.output and "issues/2" in r.output
    assert calls == []
    r = run("login", "--api-key", "prn_test_123")
    assert r.exit_code == 1 and "isn't available yet" in r.output
    assert not (tmp_path / "home" / "credentials.json").exists()


def test_action_push_needs_key_and_url():
    data = yaml.safe_load((ROOT / "action" / "action.yml").read_text())
    step = next(s for s in data["runs"]["steps"] if s.get("name") == "Push results to Prune")
    assert "env.PRUNE_API_KEY != ''" in step["if"] and "env.PRUNE_API_URL != ''" in step["if"]


def test_no_unowned_domain_left():
    for p in (ROOT / "packages").rglob("*.py"):
        assert "prune-agents.dev" not in p.read_text(encoding="utf-8"), p
    assert "prune-agents.dev" not in (ROOT / "schemas" / "results.v1.json").read_text()


# ------------------------------------------------------------------ A3 / A4


def test_find_targets_ast_only():
    assert find_targets(INIT / "langgraph_one", "langgraph") == ["graph:build_graph"]
    two = find_targets(INIT / "langgraph_two", "langgraph")
    assert two[0] == "pipelines:builder" and set(two) == {"pipelines:app", "pipelines:builder", "pipelines:make_small"}
    assert find_targets(INIT / "supervisor", "langgraph") == ["team:make_supervisor"]
    assert find_targets(INIT / "crewai_project", "crewai") == ["my_crew.crew:ResearchCrew"]
    assert find_targets(INIT / "empty", "langgraph") == []


def test_init_langgraph_one_target_then_discover_and_todo_stop(tmp_path, monkeypatch, isolated):
    project = copy("langgraph_one", tmp_path)
    r = run("init", "--dir", str(project))
    assert r.exit_code == 0, r.output
    assert target_line(project) == 'target: "graph:build_graph"   # import path to a factory'
    cfg = (project / "prune.yaml").read_text()
    assert "field: answer" in cfg and "# check:" not in cfg
    tasks = [json.loads(line) for line in (project / "evals" / "tasks.jsonl").read_text().splitlines()]
    assert len(tasks) == 3 and all(set(t["input"]) == {"question", "notes"} for t in tasks)
    assert "researcher" in r.output and "writer" in r.output  # agents listed after writing
    assert "1. Check the target" in r.output and "prune audit --dry-run" in r.output
    monkeypatch.chdir(project)
    assert run("discover").exit_code == 0
    for args in (("audit",), ("audit", "--dry-run"), ("check",)):
        r = run(*args)
        assert r.exit_code == 1 and "still has TODO placeholders" in r.output, args


def test_init_two_candidates_lists_the_rest(tmp_path, isolated):
    project = copy("langgraph_two", tmp_path)
    assert run("init", "--dir", str(project)).exit_code == 0
    text = (project / "prune.yaml").read_text()
    assert target_line(project).startswith('target: "pipelines:builder"')
    assert '#   target: "pipelines:app"' in text and '#   target: "pipelines:make_small"' in text
    assert "field: result" in text  # an answer-like output key


def test_init_supervisor_without_the_package(tmp_path, isolated):
    project = copy("supervisor", tmp_path)
    r = run("init", "--dir", str(project))
    assert r.exit_code == 0, r.output
    assert target_line(project).startswith('target: "team:make_supervisor"')
    assert "Could not import" in r.output or "researcher" in r.output
    assert "# check: the state key" in (project / "prune.yaml").read_text()


def test_init_crewai(tmp_path, isolated):
    project = copy("crewai_project", tmp_path)
    assert run("init", "--dir", str(project), "--adapter", "crewai").exit_code == 0
    assert target_line(project).startswith('target: "my_crew.crew:ResearchCrew"')
    assert "field: raw" in (project / "prune.yaml").read_text()
    assert "TODO" in (project / "evals" / "tasks.jsonl").read_text()


def test_init_empty_folder_and_explicit_target(tmp_path, isolated):
    project = copy("empty", tmp_path)
    r = run("init", "--dir", str(project), "--adapter", "langgraph")
    assert r.exit_code == 0 and "Couldn't find your workflow" in r.output
    assert target_line(project).startswith('target: "my_app.team:build"')
    r = run("init", "--dir", str(project), "--adapter", "langgraph", "--target", "mine:make", "--force")
    assert r.exit_code == 0 and target_line(project).startswith('target: "mine:make"')


def test_init_python_keeps_marked_samples(tmp_path):
    assert run("init", "--dir", str(tmp_path), "--adapter", "python").exit_code == 0
    first = (tmp_path / "evals" / "tasks.jsonl").read_text().splitlines()[0]
    assert first.startswith("//") and "Sample tasks" in first


# ------------------------------------------------------------------ A5 / A6 / A7


@pytest.fixture
def support(tmp_path, monkeypatch):
    dst = tmp_path / "support"
    shutil.copytree(ROOT / "examples" / "support_team", dst, ignore=shutil.ignore_patterns(".prune", "__pycache__"))
    monkeypatch.chdir(dst)
    cfg = (dst / "prune.yaml").read_text().replace("sample: 30", "sample: 8").replace("max_repeats: 4", "max_repeats: 2")
    (dst / "prune.yaml").write_text(cfg)
    return dst


def test_failed_baseline_prints_reason_once(support):
    (support / "broken.py").write_text(
        "def build(excluded):\n    def run(task):\n        raise RuntimeError('429: no credits')\n    return run\n")
    cfg = (support / "prune.yaml").read_text().replace('target: "team:build"', 'target: "broken:build"')
    (support / "prune.yaml").write_text(cfg)
    r = run("audit", "--out", "failed")
    assert r.exit_code == 4
    assert r.output.count("baseline runs failed") == 1
    assert "Recommended cut" not in r.output and "Prune audit:" not in r.output
    assert "Recommended cut" in (support / "failed" / "report.md").read_text(encoding="utf-8") or \
        "no agent was tested" in (support / "failed" / "report.md").read_text(encoding="utf-8")


def test_simulated_spend_and_narrow_table(support):
    r = run("audit", "--out", "o")
    assert r.exit_code == 0, r.output
    assert "Simulated spend: $" in r.output and "nothing charged" in r.output and "Audit spend: $" not in r.output
    assert "fake provider, nothing charged" in (support / "o" / "report.md").read_text(encoding="utf-8")
    assert "fake provider, nothing charged" in (support / "o" / "report.html").read_text(encoding="utf-8")
    raw = (support / "o" / "results.json").read_text(encoding="utf-8")
    assert json.loads(raw)["simulated"] is True
    result = AuditResult.model_validate_json(raw.replace('"researcher"', '"research_specialist_agent"'))
    narrow = Console(width=80, record=True, highlight=False)
    cli.print_summary(result, narrow)
    text = narrow.export_text()
    assert "research_specialist_agent" in text and "…" not in text
    assert "Share" not in text and "[1]" in text
    wide = Console(width=160, record=True, highlight=False)
    cli.print_summary(result, wide)
    assert "Share" in wide.export_text()
