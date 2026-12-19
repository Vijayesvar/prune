import json

import pytest
from prune_core.config import JudgeConfig, ScorerConfig
from prune_core.datasets import DatasetError, load_jsonl, sample_tasks, write_jsonl
from prune_core.models import Task
from prune_core.scoring import build_scorer, get_field
from prune_core.scoring.judge import (
    CalibrationResult,
    JudgeClient,
    load_calibration,
    parse_judgement,
    save_calibration,
)


def S(type_, **kw):
    return build_scorer(ScorerConfig(name="s", type=type_, **kw))


def test_basic_scorers():
    t = Task(id="1", expected={"answer": "Paris", "n": 3})
    assert S("exact", field="answer").score(t, {"answer": " paris "}) == 1
    assert S("exact", field="answer", case_sensitive=True).score(t, {"answer": "paris"}) == 0
    assert S("contains", field="answer").score(t, {"answer": "It is Paris."}) == 1
    assert S("contains", value=["a", "zz"]).score(t, "abc") == 0.5
    assert S("regex", pattern=r"\d+").score(t, "x 42") == 1
    assert S("json_match", fields=["answer", "n"]).score(t, {"answer": "paris", "n": 3, "x": 1}) == 1
    assert S("json_match", fields=["answer", "n"]).score(t, json.dumps({"answer": "x", "n": 3})) == 0.5
    assert S("json_match").score(t, "not json") == 0
    assert S("numeric", field="n", tolerance=0.5).score(t, {"n": "about 3.4"}) == 1
    assert S("numeric", field="n").score(t, {"n": "none"}) == 0
    assert S("exact").score(Task(id="2"), "x") == 0
    assert S("python", path="prune_core.testing.fake_llm:violation").score(t, {"violations": {"p": 1.0}}) == 1
    with pytest.raises(ValueError):
        S("python")
    with pytest.raises(ValueError):
        S("llm_judge")


def test_get_field():
    assert get_field({"a": {"b": [1, {"c": 2}]}}, "a.b.1.c") == 2
    assert get_field({"a": 1}, "a.b") is None


def test_llm_judge_cache_retry_and_spend(tmp_path):
    replies = iter(["not json", '{"score": 0.8, "reason": "good"}'])
    judge = JudgeClient(JudgeConfig(model="gpt-4o-mini"), completion=lambda m, s, u: (next(replies), 1000, 10))
    from prune_core.cost import Pricer

    judge.pricer = Pricer()
    (tmp_path / "r.md").write_text("Be strict.")
    scorer = build_scorer(ScorerConfig(name="j", type="llm_judge", rubric="r.md"), judge, tmp_path)
    t = Task(id="1", input={"q": 1})
    assert scorer.score(t, "out") == 0.8
    assert scorer.score(t, "out") == 0.8  # cached: no further replies consumed
    assert judge.calls == 2 and judge.spend_usd > 0
    bad = JudgeClient(JudgeConfig(max_retries=2), completion=lambda m, s, u: ("{}", 1, 1))
    with pytest.raises(RuntimeError, match="bad JSON"):
        bad.judge("r", t, "o")


def test_reference_similarity_fake_judge():
    judge = JudgeClient(JudgeConfig(provider="fake"))
    s = build_scorer(ScorerConfig(name="r", type="reference_similarity"), judge)
    t = Task(id="1", reference_output="the order shipped today")
    assert s.score(t, "the order shipped today") == 1.0
    assert s.score(t, "nothing") == 0.0


def test_parse_judgement_and_calibration(tmp_path):
    assert parse_judgement('Sure: {"score": 1, "reason": "x"}')["score"] == 1.0
    with pytest.raises(ValueError):
        parse_judgement('{"score": 3}')
    with pytest.raises(ValueError):
        parse_judgement("nothing")
    p = tmp_path / "c.json"
    assert load_calibration(p) is None
    save_calibration(p, CalibrationResult(7, 10))
    assert load_calibration(p) == pytest.approx(0.7)
    assert CalibrationResult(0, 0).rate == 0


def test_jsonl_roundtrip_and_errors(tmp_path):
    tasks = [Task(id=f"t{i}", input={"q": i}, tags=("a" if i % 3 else "b",)) for i in range(30)]
    p = write_jsonl(tasks, tmp_path / "t.jsonl")
    assert load_jsonl(p) == tasks
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"id": "1"}\n{oops}\n')
    with pytest.raises(DatasetError, match=":2: invalid JSON"):
        load_jsonl(bad)
    bad.write_text('{"id": "1"}\n{"id": "1"}\n')
    with pytest.raises(DatasetError, match="duplicate"):
        load_jsonl(bad)
    bad.write_text("[1]\n")
    with pytest.raises(DatasetError, match="object"):
        load_jsonl(bad)
    bad.write_text("\n")
    with pytest.raises(DatasetError, match="no tasks"):
        load_jsonl(bad)
    with pytest.raises(DatasetError, match="not found"):
        load_jsonl(tmp_path / "missing.jsonl")


def test_stratified_sample():
    tasks = [Task(id=f"t{i}", tags=("rare",) if i == 0 else ("common",)) for i in range(40)]
    s = sample_tasks(tasks, 10, seed=1)
    assert len(s) == 10
    assert any(t.tags == ("rare",) for t in s)
    assert sample_tasks(tasks, None) == tasks
    assert sample_tasks(tasks, 10, seed=1) == s
