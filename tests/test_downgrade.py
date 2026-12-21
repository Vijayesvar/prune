"""Cheaper-model test (the ``downgrade`` section) on the fake provider."""

from __future__ import annotations

import asyncio

from prune_core.adapters.python import PythonAdapter
from prune_core.config import DowngradeConfig, PriceOverride, PricingConfig
from prune_core.engine import Audit
from prune_core.models import DowngradeVerdict, Variant, split_key, swap_key
from prune_core.store import Store
from prune_core.testing.fake_llm import FakeAgent, FakeWorld

from tests.helpers import factory, make_config, make_tasks

PRICES = PricingConfig(overrides={
    "fake-model": PriceOverride(input_per_mtok=10.0, output_per_mtok=30.0),
    "fake-mini": PriceOverride(input_per_mtok=1.0, output_per_mtok=3.0),
    "fake-premium": PriceOverride(input_per_mtok=50.0, output_per_mtok=150.0),
})


def _run(world: FakeWorld, tmp, downgrade: DowngradeConfig, **kw):
    cfg = make_config(world, tmp, **kw).model_copy(update={"downgrade": downgrade, "pricing": PRICES})
    audit = Audit(config=cfg, adapter=PythonAdapter(cfg.workflow), target=factory(world), tasks=make_tasks(150),
                  store=Store(tmp / "store.sqlite"))
    return asyncio.run(audit.run()), audit


def _world(name: str) -> FakeWorld:
    return FakeWorld(name, [
        FakeAgent("planner", 0.2, tokens_per_call=200),
        FakeAgent("writer", 0.3, tokens_per_call=400, downgrade_penalty=0.2),
        FakeAgent("critic", 0.2, tokens_per_call=300),
    ])


def test_swap_keys_round_trip():
    key = frozenset({"helper", swap_key("critic", "fake-mini")})
    removed, models = split_key(key)
    assert removed == frozenset({"helper"}) and models == {"critic": "fake-mini"}
    v = Variant.of(frozenset({swap_key("critic", "fake-mini")}))
    assert not v.is_baseline and v.removed == frozenset() and v.label == "critic\u2192fake-mini"
    assert Variant.of(frozenset({"a"})).id == Variant.of(["a"]).id  # removal ids are unchanged


def test_downgrade_finds_safe_and_unsafe_agents(tmp_path):
    result, _ = _run(_world("dg1"), tmp_path, DowngradeConfig(to="fake-mini"))
    by = {d.agent_id: d for d in result.downgrades}
    assert by["critic"].verdict is DowngradeVerdict.SAFE
    assert by["planner"].verdict is DowngradeVerdict.SAFE
    assert by["critic"].cost_delta is not None and by["critic"].cost_delta.point < 0
    assert by["critic"].from_models == ["fake-model"] and by["critic"].audit_cost_usd > 0
    w = by["writer"]
    assert w.verdict is DowngradeVerdict.KEEP and w.quality_delta.point < -0.1


def test_downgrade_respects_agents_and_price(tmp_path):
    cfg = DowngradeConfig(to={"critic": "fake-premium", "writer": "fake-mini"}, agents=["critic"])
    result, _ = _run(_world("dg2"), tmp_path, cfg)
    assert [(d.agent_id, d.verdict) for d in result.downgrades] == [("critic", DowngradeVerdict.NOT_CHEAPER)]


def test_downgrade_not_applied_is_reported(tmp_path, monkeypatch):
    """An agent whose calls never use the cheaper model is never called safe."""
    import prune_core.testing.fake_llm as fake

    monkeypatch.setattr(fake, "swapped_model", lambda agent_id=None: None)
    result, _ = _run(_world("dg3"), tmp_path, DowngradeConfig(to="fake-mini", agents=["critic"]))
    (d,) = result.downgrades
    assert d.verdict is DowngradeVerdict.NOT_APPLIED and "could not switch" in d.reason


def test_cut_agents_are_not_downgraded_and_no_section_without_config(tmp_path):
    world = FakeWorld("dg4", [FakeAgent("lead", 0.4), FakeAgent("helper", 0.0, tokens_per_call=300)])
    result, _ = _run(world, tmp_path / "a", DowngradeConfig(to="fake-mini"))
    assert "helper" in result.recommended.removed
    assert [d.agent_id for d in result.downgrades] == ["lead"]
    plain, _ = _run(world, tmp_path / "b", None)
    assert plain.downgrades == []


def test_dry_run_counts_downgrade_runs(tmp_path):
    cfg = make_config(_world("dg5"), tmp_path).model_copy(
        update={"downgrade": DowngradeConfig(to="fake-mini", agents=["critic"]), "pricing": PRICES})
    audit = Audit(config=cfg, adapter=PythonAdapter(cfg.workflow), target=factory(_world("dg5")),
                  tasks=make_tasks(10), store=Store(tmp_path / "s.sqlite"))
    plan = asyncio.run(audit.plan())
    assert plan.downgrade_runs == 10 * 2 and plan.max_runs > plan.min_runs + plan.downgrade_runs


def test_reports_show_cheaper_models(tmp_path):
    from prune_core.models import AuditResult
    from prune_core.report import context, render_html, render_markdown, results_json

    result, _ = _run(_world("dg6"), tmp_path, DowngradeConfig(to="fake-mini"))
    md = render_markdown(result)
    assert "## Cheaper models" in md and "safe to downgrade" in md and "keep current model" in md
    assert "critic on fake-mini" in context(result)["summary"]
    assert 'id="downgrades"' in render_html(result)
    again = AuditResult.model_validate_json(results_json(result))
    assert [d.verdict for d in again.downgrades] == [d.verdict for d in result.downgrades]


def test_client_wrapper_switches_model_for_the_swapped_agent_only():
    from types import SimpleNamespace

    from prune_core.adapters.base import RunContext, UsageCollector, register_agent_resolver, track
    from prune_core.adapters.instrument import wrap
    from prune_core.mocking import FixtureStore, ToolRegistry

    seen: list[str] = []

    def create(**kw):
        seen.append(kw["model"])
        return SimpleNamespace(model=kw["model"], usage=SimpleNamespace(prompt_tokens=3, completion_tokens=2))

    wrapped = wrap(create, "openai")
    ctx = RunContext(tools=ToolRegistry("t", FixtureStore()), usage=UsageCollector(), models={"critic": "small"})
    with ctx.activate():
        with track("critic"):
            wrapped(model="big", messages=[])
        with track("writer"):
            wrapped(model="big", messages=[])
        def resolver() -> str:
            return "critic"

        register_agent_resolver(resolver)  # e.g. LangGraph naming the running node
        try:
            wrapped(model="big", messages=[])
        finally:
            from prune_core.adapters import base

            base._agent_resolvers.remove(resolver)
    wrapped(model="big", messages=[])  # outside an audit nothing changes
    assert seen == ["small", "big", "small", "big"]
    assert [(c.agent_id, c.model) for c in ctx.usage.calls][:2] == [("critic", "small"), ("writer", "big")]


def test_downgrade_reports_the_error_when_every_run_fails(tmp_path, monkeypatch):
    """A retired or unavailable model makes every run fail: say so, with the error."""
    import prune_core.testing.fake_llm as fake

    real = fake.FakeWorld.complete

    def complete(self, agent_id, prompt):
        if fake.swapped_model(agent_id or fake.current_agent()):
            raise RuntimeError("NotFoundError: The model `fake-mini` has been deprecated")
        return real(self, agent_id, prompt)

    monkeypatch.setattr(fake.FakeWorld, "complete", complete)
    result, _ = _run(_world("dg7"), tmp_path, DowngradeConfig(to="fake-mini", agents=["critic"]))
    (d,) = result.downgrades
    assert d.verdict is DowngradeVerdict.NOT_APPLIED
    assert "every run" in d.reason and "has been deprecated" in d.reason
