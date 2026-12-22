"""Early stopping toward keep and skipping tasks an agent never ran on."""

from __future__ import annotations

import asyncio

from prune_core.adapters.python import PythonAdapter
from prune_core.engine import Audit
from prune_core.models import Variant, Verdict
from prune_core.store import Store
from prune_core.testing.fake_llm import FakeAgent, FakeWorld

from tests.helpers import factory, make_config, make_tasks, run_audit


def test_agent_that_clearly_matters_stops_early(tmp_path):
    world = FakeWorld("few-early", [FakeAgent("lead", 0.2, noise=0.05), FakeAgent("expert", 0.5),
                                    FakeAgent("idle", 0.0)], base_quality=0.2)
    res, _ = run_audit(world, tmp_path, n_tasks=150, protected=["lead"])
    expert, idle = res.finding("expert"), res.finding("idle")
    assert expert.verdict is Verdict.KEEP
    assert expert.stopped_early_after is not None and expert.stopped_early_after < expert.n_tasks + 1
    assert idle.stopped_early_after is None
    assert res.runs_saved > 0
    # Quality without it is measured on the tasks actually run, so it stays a real score.
    assert expert.quality_without is not None and 0.0 <= expert.quality_without <= 1.0


def test_tasks_the_agent_never_ran_on_are_skipped_and_verdicts_hold(tmp_path):
    def world(name):
        return FakeWorld(name, [FakeAgent("lead", 0.3), FakeAgent("rare", 0.0, routed_share=0.3),
                                FakeAgent("writer", 0.3)], base_quality=0.3)
    res, audit = run_audit(world("few-skip"), tmp_path / "a", n_tasks=150, protected=["lead"])
    rare = res.finding("rare")
    assert rare.unchanged_tasks > 50
    assert rare.verdict is Verdict.SAFE_TO_CUT
    copied = [t for t in audit._trials(Variant.of(frozenset({"rare"}))) if t.copied_from_baseline]
    assert copied and all(t.cost_usd >= 0 for t in copied)
    assert res.runs_saved >= rare.unchanged_tasks


def test_no_skip_when_outputs_are_not_identical(tmp_path):
    """Removing an agent can change the output even where it never ran (a router that lists the
    agents it may call). The check runs first and the skip is not trusted."""
    world = FakeWorld("few-lists", [FakeAgent("lead", 0.3), FakeAgent("rare", 0.0, routed_share=0.3),
                                    FakeAgent("writer", 0.3)], base_quality=0.3)
    base = factory(world)

    def listing(excluded):
        run = base(excluded)

        def go(inp):
            return {**run(inp), "available": sorted({"lead", "rare", "writer"} - set(excluded))}
        return go

    cfg = make_config(world, tmp_path, protected=["lead"])
    audit = Audit(config=cfg, adapter=PythonAdapter(cfg.workflow), target=listing, tasks=make_tasks(150),
                  store=Store(tmp_path / "s.sqlite"))
    res = asyncio.run(audit.run())
    assert res.finding("rare").unchanged_tasks == 0
    assert not any(t.copied_from_baseline for t in audit._trials(Variant.of(frozenset({"rare"}))))


def test_noisy_outputs_are_never_skipped(tmp_path):
    world = FakeWorld("few-noisy", [FakeAgent("lead", 0.3, noise=0.1), FakeAgent("rare", 0.0, routed_share=0.3)],
                      base_quality=0.4)
    res, _ = run_audit(world, tmp_path, n_tasks=100, protected=["lead"])
    assert res.finding("rare").unchanged_tasks == 0


def test_dry_run_shows_possible_saving(tmp_path):
    world = FakeWorld("few-plan", [FakeAgent("lead", 0.3), FakeAgent("a", 0.1), FakeAgent("b", 0.1)])
    cfg = make_config(world, tmp_path, protected=["lead"])
    audit = Audit(config=cfg, adapter=PythonAdapter(cfg.workflow), target=factory(world), tasks=make_tasks(150),
                  store=Store(tmp_path / "p.sqlite"))
    plan = asyncio.run(audit.plan())
    assert plan.max_early_saved_runs > 0


def test_screen_skips_inputs_the_agent_never_ran_on(tmp_path):
    from prune_core.models import ScreenVerdict

    from tests.helpers import make_screen

    world = FakeWorld("few-screen", [FakeAgent("lead", 0.3), FakeAgent("rare", 0.0, routed_share=0.3),
                                     FakeAgent("writer", 0.3)], base_quality=0.3)
    sc = make_screen(world, tmp_path, n_inputs=30, protected=["lead"])
    res = asyncio.run(sc.run())
    rare = next(f for f in res.findings if f.agent_id == "rare")
    assert rare.verdict is ScreenVerdict.NO_CHANGE_SEEN
    assert any("counted as unchanged" in r for r in rare.reasons)
    assert rare.runs < 30 * 3
