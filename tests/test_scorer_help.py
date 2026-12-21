"""Scorer suggestions in prune init and blind-pair calibration, on the fake provider."""

from __future__ import annotations

import importlib.util
import json

import pytest
import yaml
from prune_cli.app import app
from prune_cli.calibrate_pairs import judge_pick, read_labels
from prune_cli.scorer_help import fields_of, output_shape, write_suggestion
from typer.testing import CliRunner

runner = CliRunner()

TEAM = '''
from prune_core.testing.fake_llm import FakeAgent, FakeWorld

WORLD = FakeWorld("help-team", [
    FakeAgent("lead", 0.3, tokens_per_call=80),
    FakeAgent("researcher", 0.3, tokens_per_call=300),
    FakeAgent("idle", 0.0, tokens_per_call=200),
], base_quality=0.3, answer_flip=0.01)
ORDER = [a.id for a in WORLD.agents]


def build(excluded):
    def run(task):
        return WORLD.run_pipeline(ORDER, set(excluded), task if isinstance(task, dict) else {"input": task})
    return run
'''


def _config(scoring: str) -> str:
    return f'''version: 1
workflow:
  adapter: python
  target: "help_team:build"
  agents: [{{id: lead, role: plans the answer}}, {{id: researcher, role: finds facts}}, {{id: idle}}]
  protected: [lead]
dataset: {{path: tasks.jsonl}}
scoring:
{scoring}
experiment: {{concurrency: 4, bootstrap_resamples: 500, min_repeats: 2, max_repeats: 2, equivalence_margin: 0.1}}
output: {{dir: .prune/}}
'''


@pytest.fixture
def project(tmp_path, monkeypatch):
    (tmp_path / "help_team.py").write_text(TEAM)
    (tmp_path / "tasks.jsonl").write_text("".join(json.dumps({"id": f"t{i}", "input": {"q": f"question {i}"}}) + "\n"
                                                  for i in range(30)))
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    return tmp_path


def run(*args):
    return runner.invoke(app, list(args), catch_exceptions=False)


def test_output_shapes():
    assert output_shape([{"a": 1}, '{"b": 2}', {"c": 3}]) == "structured"
    assert output_shape(["def f():\n    return 1", "import os\nprint(1)"]) == "code"
    assert output_shape(["Your refund is on its way.", "We cannot refund this order."]) == "text"
    assert output_shape([None, "", {}]) == "empty"
    assert fields_of([{"answer": 1, "run_id": "x"}, {"answer": 2, "reason": "y"}]) == ["answer", "reason"]


@pytest.mark.parametrize("shape,file", [("text", "rubric.md"), ("code", "scorers/code_tests.py")])
def test_helper_files_and_config_stays_valid(tmp_path, shape, file):
    cfg = tmp_path / "prune.yaml"
    cfg.write_text("scoring:\n  mode: equivalence\n")
    written = write_suggestion(cfg, shape, ["x"], "team", [("writer", "writes replies")], {"q": "hi"})
    assert (tmp_path / file).exists() and (tmp_path / file) in written
    assert yaml.safe_load(cfg.read_text()) == {"scoring": {"mode": "equivalence"}}
    write_suggestion(cfg, shape, ["x"], "team", [], None)
    assert cfg.read_text().count("Suggested scorer") == 1
    if shape == "text":
        assert "writer: writes replies" in (tmp_path / file).read_text()
    else:
        spec = importlib.util.spec_from_file_location("stub", tmp_path / file)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert callable(mod.score)


def test_suggest_from_the_latest_screen(project):
    (project / "prune.yaml").write_text(_config("  mode: equivalence\n  equivalence: {field: said, judge: false}"))
    assert run("screen", "--n", "20").exit_code == 0
    r = run("init", "--suggest-scorer")
    assert r.exit_code == 0, r.output
    text = (project / "prune.yaml").read_text()
    assert "looks like structured" in text and "#       type: json_match" in text and "#           - said" in text
    assert "run_id" not in text.split("Suggested scorer")[1]


def test_suggest_with_sample_runs(project):
    (project / "prune.yaml").write_text(_config("  mode: equivalence"))
    r = run("init", "--suggest-scorer", "--sample", "3")
    assert r.exit_code == 0, r.output
    assert "3 sample outputs look like structured" in " ".join(r.output.split())


def test_suggest_needs_samples(project):
    (project / "prune.yaml").write_text(_config("  mode: equivalence"))
    r = runner.invoke(app, ["init", "--suggest-scorer"])
    assert r.exit_code == 1 and "--sample" in r.output


def test_judge_pick_and_labels(tmp_path):
    assert judge_pick(0.9, 0.2) == "1" and judge_pick(0.1, 0.8) == "2" and judge_pick(0.5, 0.55) == "same"
    f = tmp_path / "l.txt"
    f.write_text("1\n# note\nsame\n2\n")
    assert read_labels(f) == ["1", "same", "2"]
    f.write_text("maybe\n")
    with pytest.raises(ValueError):
        read_labels(f)


def test_interactive_calibration_from_a_file(project, monkeypatch):
    monkeypatch.setenv("PRUNE_FAKE_JUDGE", "1")
    (project / "prune.yaml").write_text(_config("  quality:\n    - {name: judge, type: llm_judge, rubric_text: ok}"))
    assert run("audit").exit_code in (0, 3)
    (project / "labels.txt").write_text("1\n" * 20)
    r = run("calibrate", "--interactive", "--labels", "labels.txt", "--pairs", "10")
    text = " ".join(r.output.split())
    assert r.exit_code == 0, r.output
    assert "The judge agreed with you on" in text
    for name in ("researcher", "idle"):
        assert f'"{name}"' not in text
    saved = json.loads((project / ".prune" / "calibration.json").read_text())
    assert saved["total"] >= 1
    assert (project / ".prune" / "calibration_labels.jsonl").exists()
