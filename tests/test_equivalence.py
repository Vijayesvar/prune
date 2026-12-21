"""No-label scoring: equivalence rules, judge blinding and the agreement floor."""

from __future__ import annotations

import asyncio
import json

import pytest
from prune_core.config import EquivalenceConfig, JudgeConfig, PruneConfig
from prune_core.engine.screen import screen_decision
from prune_core.models import ScreenVerdict
from prune_core.scoring.equivalence import (
    EquivalenceJudge,
    EquivalenceScorer,
    normalise,
    parse_verdict,
    strip_agents,
    structured_equal,
)
from prune_core.testing.fake_llm import FakeAgent, FakeWorld

from tests.helpers import make_screen


def scorer(**kw) -> EquivalenceScorer:
    return EquivalenceScorer(EquivalenceConfig(judge=False, **kw))


# ------------------------------------------------------------------ rules


def test_exact_match_ignores_whitespace_and_case():
    eq = scorer().compare("Refund  approved\n", "refund approved")
    assert eq.same and eq.rule == "exact"


def test_json_key_order_does_not_matter():
    eq = scorer().compare('{"b": 1, "a": {"y": 2, "x": 3}}', {"a": {"x": 3, "y": 2}, "b": 1})
    assert eq.same and eq.rule == "exact"


def test_structured_compare_finds_a_changed_field():
    eq = scorer().compare({"action": "refund", "amount": 20}, {"action": "refund", "amount": 25})
    assert not eq.same and eq.rule == "structured"


def test_numeric_tolerance():
    assert scorer(numeric_tolerance=0.01).compare({"p": 0.501}, {"p": 0.505}).same
    assert not scorer().compare({"p": 0.501}, {"p": 0.505}).same
    assert structured_equal([1, 2.0], [1.0, 2], 0.0)
    assert not structured_equal([1, 2], [1, 2, 3], 0.0)
    assert not structured_equal(True, 1, 0.0)


def test_ignored_fields_and_field_selection():
    a = {"answer": "yes", "run_id": "r1", "latency_ms": 10}
    b = {"answer": "yes", "run_id": "r2", "latency_ms": 99}
    assert scorer().compare(a, b).same
    assert scorer(field="answer").compare({"answer": "Yes", "x": 1}, {"answer": "yes", "x": 2}).same


def test_text_difference_without_judge_counts_as_change():
    eq = scorer().compare("Refund approved.", "Refund denied.")
    assert not eq.same and eq.rule == "no_judge"


def test_normalise_parses_json_strings():
    assert normalise('{"A": " x  y "}') == {"a": "x y"}
    assert normalise(3.0) == 3


# ------------------------------------------------------------------ judge


def _judge(reply: str, seen: list[str] | None = None) -> EquivalenceJudge:
    def completion(model: str, system: str, user: str):
        if seen is not None:
            seen.append(user)
        return reply, 10, 5
    return EquivalenceJudge(JudgeConfig(provider="fake"), completion=completion)


def test_judge_decides_free_text():
    s = EquivalenceScorer(EquivalenceConfig(), judge=_judge('{"verdict": "same", "reason": "both refund"}'))
    eq = s.compare("We will refund you.", "A refund is on its way.", {"q": "refund?"})
    assert eq.same and eq.rule == "judge" and "both refund" in eq.reason


def test_unsure_counts_as_different():
    s = EquivalenceScorer(EquivalenceConfig(), judge=_judge('{"verdict": "unsure", "reason": "?"}'))
    assert not s.compare("a", "b").same


def test_judge_never_sees_agent_names():
    seen: list[str] = []
    agents = ["reviewer", "research_expert", "Billing Bot"]
    s = EquivalenceScorer(EquivalenceConfig(), agent_names=agents,
                          judge=_judge('{"verdict": "different", "reason": "x"}', seen))
    s.compare("The reviewer approved it; checked by billing bot.", "research_expert says no",
              {"q": "ask the reviewer", "ran": ["reviewer"]})
    s.compare('{"answer": "approved by Reviewer", "ran": ["reviewer"]}', '"research_expert says no"')
    assert seen
    for prompt in seen:
        for name in agents:
            assert name.lower() not in prompt.lower(), f"{name} reached the judge"


def test_strip_agents_keeps_other_words():
    assert strip_agents("the reviewer reviewed it", ["reviewer"]) == "the an agent reviewed it"
    assert strip_agents({"ran": ["a"], "x": 1}, []) == {"x": 1}


def test_order_is_shuffled_and_cached():
    seen: list[str] = []
    j = _judge('{"verdict": "same", "reason": ""}', seen)
    firsts = set()
    for i in range(40):
        j.compare(None, f"answer {i}", f"other {i}")
        firsts.add(json.loads(seen[-1].split("DATA:\n", 1)[1])["output_1"].split()[0])
    assert firsts == {"answer", "other"}
    calls = j.calls
    j.compare(None, "other 3", "answer 3")
    assert j.calls == calls


def test_bad_judge_reply_raises():
    with pytest.raises(ValueError):
        parse_verdict('{"verdict": "maybe"}')
    with pytest.raises(RuntimeError):
        _judge("not json").compare(None, "a", "b")


# ------------------------------------------------------------------ decision


def test_decision_rules():
    zeros = [0.0] * 30
    assert screen_decision(zeros, 0.1, 0.9, False, 20)[0] is ScreenVerdict.NO_CHANGE_SEEN
    assert screen_decision(zeros, 0.1, 0.9, True, 20)[0] is ScreenVerdict.UNCLEAR
    assert screen_decision([0.0] * 10, 0.1, 0.9, False, 20)[0] is ScreenVerdict.UNCLEAR
    assert screen_decision([-1.0] * 30, 0.1, 0.9, False, 20)[0] is ScreenVerdict.CHANGES_ANSWERS
    assert screen_decision([], 0.1, 0.9, False, 20)[0] is ScreenVerdict.UNCLEAR


# ------------------------------------------------------------------ fake provider


def _team(name: str, **world) -> FakeWorld:
    return FakeWorld(name, [
        FakeAgent("lead", 0.3, tokens_per_call=100),
        FakeAgent("idle", 0.0, tokens_per_call=300),
        FakeAgent("needed", 0.0, tokens_per_call=200, zeroes_without=0.3),
        FakeAgent("writer", 0.2, tokens_per_call=200),
    ], base_quality=0.4, **world)


def test_planted_agents_on_the_fake_provider(tmp_path):
    res = asyncio.run(make_screen(_team("eq-plant", answer_flip=0.01), tmp_path, protected=["lead"]).run())
    v = {f.agent_id: f.verdict for f in res.findings}
    assert v["idle"] is ScreenVerdict.NO_CHANGE_SEEN
    assert v["needed"] is ScreenVerdict.CHANGES_ANSWERS
    assert v["writer"] is ScreenVerdict.CHANGES_ANSWERS
    assert v["lead"] is ScreenVerdict.NOT_REMOVABLE
    assert res.agreement_floor is not None and 0.9 < res.agreement_floor <= 1.0
    assert res.rules.get("judge", 0) == 0
    assert any("prune audit" in s for s in res.next_steps)
    assert "cannot show that answers get better" in res.limits
    idle = next(f for f in res.findings if f.agent_id == "idle")
    assert idle.cost_share and idle.cost_share > 0.3


def test_team_random_by_design_stops(tmp_path):
    res = asyncio.run(make_screen(_team("eq-random", answer_choices=4), tmp_path).run())
    assert res.stopped and "agrees with itself on only" in res.stopped
    assert not res.findings


def test_judge_is_used_for_free_text_and_blind(tmp_path, monkeypatch):
    monkeypatch.setenv("PRUNE_FAKE_JUDGE", "1")
    sc = make_screen(_team("eq-judge"), tmp_path, n_inputs=20, judge=True, field="answer")
    asyncio.run(sc.run())
    assert sc.judge is not None
    for prompt in sc.judge.prompts:
        for name in ("lead", "idle", "needed", "writer"):
            assert f'"{name}"' not in prompt


def test_equivalence_mode_needs_no_quality_scorer():
    cfg = PruneConfig.model_validate({"workflow": {"adapter": "python", "target": "a:b"},
                                      "scoring": {"mode": "equivalence"}})
    assert cfg.scoring.quality == [] and cfg.screen.repeats == 3
    with pytest.raises(Exception, match="quality scorer"):
        PruneConfig.model_validate({"workflow": {"adapter": "python", "target": "a:b"}, "scoring": {}})
