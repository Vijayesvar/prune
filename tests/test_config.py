import pytest
from prune_core.config import ConfigError, load_config, parse_config

GOOD = """
version: 1
workflow:
  adapter: python
  target: "app:build"
  agents: [a, {id: b, role: writer}]
scoring:
  quality:
    - {name: correct, type: json_match, field: answer}
  constraints:
    - {metric: failure_rate, rule: max_increase, threshold: 0.02}
    - {metric: policy, type: llm_judge, rubric: rubrics/policy.md}
pricing:
  overrides:
    "my-finetune": {input_per_mtok: 1.0, output_per_mtok: 3.0}
"""


def test_good_config():
    cfg = parse_config(GOOD)
    assert [a.id for a in cfg.workflow.agents] == ["a", "b"]
    assert cfg.experiment.min_repeats == 2
    assert cfg.scoring.constraints[1].as_scorer().options()["rubric"] == "rubrics/policy.md"
    assert cfg.run_hash() == parse_config(GOOD.replace("version: 1", "version: 1\n")).run_hash()
    changed = parse_config(GOOD + "experiment: {budget_usd: 3}\n")
    assert changed.run_hash() == cfg.run_hash()  # budget does not invalidate resume
    assert parse_config(GOOD + "experiment: {seed: 3}\n").run_hash() != cfg.run_hash()


def test_errors_have_line_numbers():
    bad = GOOD.replace("threshold: 0.02", "threshold: lots").replace("adapter: python", "adapter: pythn")
    with pytest.raises(ConfigError) as e:
        parse_config(bad, "prune.yaml")
    text = str(e.value)
    assert "prune.yaml:4: workflow.adapter" in text
    assert "prune.yaml:11: scoring.constraints.0.threshold" in text


def test_unknown_key_and_yaml_error():
    with pytest.raises(ConfigError, match=r"prune.yaml:6: workflow.targett: unknown key"):
        parse_config(GOOD.replace('  agents:', '  targett: x\n  agents:'), "prune.yaml")
    with pytest.raises(ConfigError, match="invalid YAML"):
        parse_config("workflow: [unclosed")
    with pytest.raises(ConfigError, match="mapping"):
        parse_config("- 1")


def test_semantic_errors():
    with pytest.raises(ConfigError, match="give it a scorer 'type'"):
        parse_config(GOOD.replace("- {metric: policy, type: llm_judge, rubric: rubrics/policy.md}", "- {metric: policy}"))
    with pytest.raises(ConfigError, match="max_repeats"):
        parse_config(GOOD + "experiment: {min_repeats: 4, max_repeats: 2}\n")
    with pytest.raises(ConfigError, match="module:factory"):
        parse_config(GOOD.replace('"app:build"', '"app"'))
    with pytest.raises(ConfigError, match="duplicate"):
        parse_config(GOOD.replace("name: correct", "name: policy"))


def test_load_config(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.yaml")
    p = tmp_path / "prune.yaml"
    p.write_text(GOOD)
    cfg = load_config(p)
    assert cfg.base_dir == tmp_path.resolve()
    assert cfg.resolve("x.jsonl") == tmp_path.resolve() / "x.jsonl"
