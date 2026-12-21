"""Spec section 18.2 required cases on the fake provider."""

from __future__ import annotations

import asyncio

import pytest
from prune_core.engine import AuditCrash
from prune_core.models import Variant, Verdict
from prune_core.store import Store
from prune_core.testing.fake_llm import FakeAgent, FakeWorld

from tests.helpers import make_audit, run_audit, support_world


def test_redundant_reviewer_is_cut(tmp_path):
    """Case 1: contribution 0 is safe_to_cut and in the recommended cut."""
    result, _ = run_audit(support_world("c1"), tmp_path, protected=["manager"])
    assert result.finding("reviewer").verdict is Verdict.SAFE_TO_CUT
    assert "reviewer" in result.recommended.removed
    assert result.recommended.validated
    assert result.recommended.cost_saving_pct > 0
    assert result.finding("manager").verdict is Verdict.NOT_REMOVABLE


def test_key_researcher_is_kept(tmp_path):
    """Case 2: contribution 0.3 is keep."""
    result, _ = run_audit(support_world("c2"), tmp_path)
    f = result.finding("researcher")
    assert f.verdict is Verdict.KEEP
    assert f.quality_delta is not None and f.quality_delta.point == pytest.approx(-0.3)
    assert "researcher" not in result.recommended.removed


def test_overlapping_researchers_only_one_cut(tmp_path):
    """Case 3: each looks safe alone; the combination check stops cutting both."""
    world = FakeWorld("c3", [
        FakeAgent("manager", 0.1, tokens_per_call=50),
        FakeAgent("res_a", 0.25, overlaps_with="res_b", tokens_per_call=300, role="Researcher"),
        FakeAgent("res_b", 0.25, overlaps_with="res_a", tokens_per_call=200, role="researcher"),
        FakeAgent("writer", 0.2),
    ])
    result, _ = run_audit(world, tmp_path, protected=["manager"])
    assert result.finding("res_a").verdict is Verdict.SAFE_TO_CUT
    assert result.finding("res_b").verdict is Verdict.SAFE_TO_CUT
    assert ("res_a", "res_b") in result.overlapping_pairs
    both = [c for c in result.combinations_tested if c.removed == frozenset({"res_a", "res_b"})]
    assert both and both[0].verdict is Verdict.KEEP
    assert result.recommended.removed == frozenset({"res_a"})  # larger saving goes first


def test_policy_constraint_keeps_agent(tmp_path):
    """Case 4: removal improves quality and cost but breaks a policy constraint."""
    world = FakeWorld("c4", [
        FakeAgent("manager", 0.1),
        FakeAgent("guard", -0.05, tokens_per_call=400, guards=("policy_violation",)),
        FakeAgent("writer", 0.3),
    ])
    constraints = [{"metric": "policy_violation", "type": "python", "path": "prune_core.testing.fake_llm:violation",
                    "rule": "max_increase", "threshold": 0.0}]
    result, _ = run_audit(world, tmp_path, constraints=constraints)
    f = result.finding("guard")
    assert f.verdict is Verdict.KEEP
    assert f.quality_delta.low > 0 and f.cost_delta.point < 0
    assert f.constraint_breaches == ["policy_violation"]
    assert "guard" not in result.recommended.removed


def test_noise_insufficient_then_resolved(tmp_path):
    """Case 5: high noise and few repeats give insufficient; adaptive repeats resolve it."""
    world = FakeWorld("c5", [FakeAgent("manager", 0.3, noise=0.2), FakeAgent("helper", 0.0)])
    low, _ = run_audit(world, tmp_path / "a", n_tasks=30, min_repeats=2, max_repeats=2, seed=3,
                       equivalence_margin=0.05)
    assert low.finding("helper").verdict is Verdict.INSUFFICIENT
    high, audit = run_audit(world, tmp_path / "b", n_tasks=30, min_repeats=2, max_repeats=12, seed=3,
                            equivalence_margin=0.05)
    f = high.finding("helper")
    assert f.verdict.is_cuttable
    assert f.n_trials > 60  # extra repeats were added


def test_budget_stop_partial_result(tmp_path):
    """Case 6 (engine side): budget stop returns a valid partial result."""
    result, audit = run_audit(support_world("c6"), tmp_path, budget_usd=0.05)
    assert result.stopped_by_budget
    assert result.spend_usd <= 0.05 + 0.01
    assert all(f.verdict in (Verdict.INSUFFICIENT, Verdict.NOT_REMOVABLE) for f in result.findings)
    assert any(f.reason == "budget" for f in result.findings)
    assert any("budget" in w for w in result.warnings)


def test_resume_after_crash_reruns_nothing(tmp_path):
    """Case 7: resume after a forced crash skips every stored trial."""
    world = support_world("c7")
    store = Store(tmp_path / "store.sqlite")
    audit = make_audit(world, tmp_path, store=store, audit_kwargs={"crash_after": 50})
    with pytest.raises(AuditCrash):
        asyncio.run(audit.run())
    stored = store.count_trials(audit.config_hash)
    assert stored >= 50
    stored_keys = {(t.variant_id, t.task_id, t.repeat_index) for t in store.trials(audit.config_hash)}

    resumed = make_audit(world, tmp_path, store=store, audit_kwargs={"resume": True})
    result = asyncio.run(resumed.run())
    total = store.count_trials(resumed.config_hash)
    assert resumed.runs_executed == total - stored
    after = {(t.variant_id, t.task_id, t.repeat_index): t for t in store.trials(resumed.config_hash)}
    assert stored_keys <= set(after)
    assert result.finding("reviewer").verdict is Verdict.SAFE_TO_CUT


def test_fresh_audit_without_resume_reruns(tmp_path):
    world = support_world("c8")
    store = Store(tmp_path / "s.sqlite")
    a1 = make_audit(world, tmp_path, store=store)
    asyncio.run(a1.run())
    a2 = make_audit(world, tmp_path, store=store)
    asyncio.run(a2.run())
    assert a2.runs_executed == a1.runs_executed


def test_errors_count_as_failures(tmp_path):
    world = FakeWorld("c9", [FakeAgent("a", 0.3), FakeAgent("b", 0.2, fails_without=True), FakeAgent("c", 0.0)])
    result, _ = run_audit(world, tmp_path)
    f = result.finding("b")
    assert f.verdict is Verdict.KEEP
    fr = next(c for c in f.constraint_results if c.metric == "failure_rate")
    assert not fr.passed and fr.clear_fail
    assert result.finding("c").verdict is Verdict.SAFE_TO_CUT


def test_dry_run_plan(tmp_path):
    audit = make_audit(support_world("c10"), tmp_path, protected=["manager"])
    plan = asyncio.run(audit.plan())
    assert plan.removable == ["researcher", "writer", "reviewer"]
    # 150 tasks: 120 search tasks, 30 held out for the final check
    assert plan.n_tasks == 120 and plan.n_holdout == 30
    assert plan.baseline_runs == 240 and plan.leave_one_out_runs == 720
    assert plan.cost_per_run and plan.cost_range()[0] > 0
    assert plan.max_runs > plan.min_runs


def test_quick_mode_skips_combinations(tmp_path):
    result, _ = run_audit(support_world("c11"), tmp_path, audit_kwargs={"quick": True})
    assert result.combinations_tested == []
    assert any(c.removed == frozenset({"reviewer"}) for c in result.alternatives)


def test_nothing_to_cut_when_every_agent_helps(tmp_path):
    """Every agent contributes: all keep, and the recommendation is to change nothing."""
    world = FakeWorld("all_needed", [FakeAgent("a", 0.3, tokens_per_call=100),
                                     FakeAgent("b", 0.25, tokens_per_call=200),
                                     FakeAgent("c", 0.2, tokens_per_call=150)])
    result, _ = run_audit(world, tmp_path)
    assert {f.verdict for f in result.findings} == {Verdict.KEEP}
    assert result.recommended is None or not result.recommended.removed


def test_agents_that_never_ran_are_flagged():
    """An agent with no model call in the baseline is named; none when nothing was tracked."""
    from types import SimpleNamespace as NS

    from prune_core.engine import Audit

    findings = [NS(agent_id="triage", verdict=Verdict.INSUFFICIENT),
                NS(agent_id="writer", verdict=Verdict.INSUFFICIENT),
                NS(agent_id="sender", verdict=Verdict.NOT_REMOVABLE)]
    base = [NS(calls=[NS(agent_id="triage")]), NS(calls=[NS(agent_id="triage")])]
    assert Audit._idle_agents(findings, base) == ["writer"]
    assert Audit._idle_agents(findings, [NS(calls=[])]) == []


def test_combinations_are_refreshed_and_labelled_after_validation(tmp_path):
    """Tested combinations reflect every trial, and one that failed validation says so."""
    from prune_core.models import CutSet

    world = FakeWorld("refresh", [FakeAgent("a", 0.3, tokens_per_call=100),
                                  FakeAgent("b", 0.0, tokens_per_call=200),
                                  FakeAgent("c", 0.0, tokens_per_call=150)])
    result, audit = run_audit(world, tmp_path)
    pair = frozenset({"b", "c"})
    assert any(c.removed == pair for c in result.combinations_tested)
    stale = CutSet(removed=pair, cost_saving_pct=99.0, verdict=Verdict.SAFE_TO_CUT)
    fresh = audit._refresh(stale)
    assert fresh.cost_saving_pct != 99.0
    assert fresh.note is None
    audit._failed_validation.add(pair)
    assert "failed final validation" in (audit._refresh(stale).note or "")
    assert audit._refresh(CutSet(removed=frozenset({"zzz"}))).note is None  # untested set is left alone


def test_agents_that_never_run_get_their_own_verdict(tmp_path):
    """A dead agent is reported from the baseline traces, not ablated, and never recommended."""
    from prune_core.report import render_markdown

    world = FakeWorld("dead", [FakeAgent("a", 0.3, tokens_per_call=100),
                               FakeAgent("b", 0.0, tokens_per_call=200),
                               FakeAgent("ghost", 0.0, tokens_per_call=300, never_runs=True)])
    result, audit = run_audit(world, tmp_path)
    by = {f.agent_id: f for f in result.findings}
    assert by["ghost"].verdict is Verdict.NEVER_RAN
    assert by["ghost"].n_trials == 0 and by["ghost"].audit_cost_usd == 0
    assert not audit._trials(Variant.of(frozenset({"ghost"})))
    assert "ghost" not in result.recommended.removed and result.recommended.removed == frozenset({"b"})
    assert by["b"].audit_cost_usd > 0
    assert not any("ghost" in w for w in result.warnings)  # reported as a verdict, not a warning
    md = render_markdown(result)
    assert "## Agents that never ran" in md and "ghost never ran in the baseline" in md
    assert "Pays for itself after" in md and "Quality without it" in md


def test_single_agents_are_rechecked_after_validation(tmp_path):
    """An agent that looked safe but fails final validation loses its verdict, and the empty cut says why."""
    world = FakeWorld("recheck", [FakeAgent("a", 0.3, tokens_per_call=100),
                                  FakeAgent("b", 0.0, tokens_per_call=200)])
    result, audit = run_audit(world, tmp_path)
    assert {f.agent_id: f.verdict for f in result.findings}["a"] is Verdict.KEEP
    wf = audit.discover()
    removable, not_rem = audit._removable(wf)
    stale = [f.model_copy(update={"verdict": Verdict.SAFE_TO_CUT}) if f.agent_id == "a" else f
             for f in result.findings]
    fresh = {f.agent_id: f for f in audit._revalidated(wf, removable, not_rem,
                                                       {frozenset({x}): None for x in removable}, True, stale)}
    assert fresh["a"].verdict is Verdict.KEEP
    assert "not after final validation" in (fresh["a"].reason or "")
    assert fresh["b"].reason is None
    audit._failed_validation.add(frozenset({"a"}))
    note = asyncio.run(audit._validate([])).note or ""
    assert note == "a looked safe to cut on its own, but removing it failed the final check"


def test_quality_uses_scorer_weights():
    """Scorer weights apply; trials stored without weights keep the plain mean."""
    from prune_core.models import Trial

    t = Trial(variant_id="v", task_id="t", repeat_index=0, scores={"facts": 1.0, "judge": 0.0},
              weights={"facts": 3.0, "judge": 1.0})
    assert t.quality == 0.75
    assert Trial(variant_id="v", task_id="t", repeat_index=0, scores={"a": 1.0, "b": 0.0}).quality == 0.5


def test_high_baseline_failure_rate_is_warned():
    """A baseline that mostly fails is called out with its commonest error."""
    from prune_core.engine import Audit
    from prune_core.models import Trial

    def trial(err):
        return Trial(variant_id="v", task_id="t", repeat_index=0, error=err)

    base = [trial("timeout after 120.0s")] * 3 + [trial(None)]
    msg = Audit._baseline_failures(base)
    assert msg is not None and "75%" in msg and "timeout after 120.0s (3x)" not in msg
    assert "(3x): timeout after 120.0s" in msg
    assert Audit._baseline_failures([trial(None)] * 9 + [trial("boom")]) is None


def test_insufficient_reason_names_an_unproven_constraint(tmp_path):
    """When quality is fine but a constraint is uncertain, the reason says which one."""
    from types import SimpleNamespace as NS

    from prune_core.models import Interval

    audit = make_audit(support_world("reason"), tmp_path)
    ok_quality = Interval(point=0.02, low=-0.01, high=0.05)
    unsure = NS(quality=ok_quality, constraints=[NS(metric="policy_violation", passed=False)])
    assert audit._insufficient_reason(unsure) == "quality holds, but not shown to stay within: policy_violation"
    wide = NS(quality=Interval(point=0.0, low=-0.2, high=0.1), constraints=[])
    assert audit._insufficient_reason(wide) == "confidence interval spans the margin"


def test_failing_baseline_stops_before_testing_agents(tmp_path):
    """A team that mostly fails is not ablated: nothing is tested, nothing recommended."""
    audit = make_audit(support_world("broken"), tmp_path, n_tasks=6)

    def build(excluded):
        def run(inp):
            raise RuntimeError("429: no credits remaining")
        return run

    audit.target = build
    result = asyncio.run(audit.run())
    assert result.baseline_failed
    assert not result.recommended.removed and result.recommended.note == "not tested: most baseline runs failed"
    removable = [f for f in result.findings if f.verdict is not Verdict.NOT_REMOVABLE]
    assert removable and all(f.verdict is Verdict.INSUFFICIENT for f in removable)
    assert all(f.reason == "not tested: most baseline runs failed" for f in removable)
    assert audit.runs_executed == result.baseline.n_trials  # no leave-one-out runs
    assert any("stopped without testing any agent" in w and "no credits" in w for w in result.warnings)


def test_variant_factory_builds_each_reduced_team(tmp_path):
    """``workflow.variant`` builds reduced teams for routing Prune cannot rewire itself."""
    from tests import helpers

    world = support_world("variant")
    helpers.VARIANT_CALLS.clear()
    helpers.VARIANT_WORLD["world"] = world
    audit = make_audit(world, tmp_path, protected=["manager"])
    audit.config = audit.config.model_copy(update={
        "workflow": audit.config.workflow.model_copy(update={"variant": "tests.helpers:variant"})})
    result = asyncio.run(audit.run())
    assert frozenset({"reviewer"}) in helpers.VARIANT_CALLS
    assert frozenset() not in helpers.VARIANT_CALLS  # the full team still comes from the target
    assert result.finding("reviewer").verdict is Verdict.SAFE_TO_CUT
    assert result.recommended.removed == frozenset({"reviewer"})


def test_variant_must_name_a_factory():
    from prune_core.config import PruneConfig

    with pytest.raises(ValueError, match="variant"):
        PruneConfig.model_validate({"version": 1, "workflow": {"target": "a:b", "variant": "nocolon"}})


def _audit_scoring(tmp_path, quality):
    """An audit of the support team whose quality scorers are replaced by ``quality``."""
    from prune_core.adapters.python import PythonAdapter
    from prune_core.config import ScorerConfig
    from prune_core.engine import Audit

    from tests.helpers import factory, make_config, make_tasks

    world = support_world("scoring")
    cfg = make_config(world, tmp_path, protected=["manager"])
    cfg.scoring.quality = [ScorerConfig.model_validate(q) for q in quality]
    return Audit(config=cfg, adapter=PythonAdapter(cfg.workflow), target=factory(world),
                 tasks=make_tasks(6), store=Store(tmp_path / "store.sqlite"))


def test_missing_score_field_stops_the_audit(tmp_path):
    """Scoring a field no output has would make every agent look safe to cut: stop instead."""
    result = asyncio.run(_audit_scoring(tmp_path, [{"name": "correct", "type": "contains", "field": "reply"}]).run())
    assert result.baseline_failed
    assert not result.recommended.removed
    assert any("reads the field 'reply'" in w for w in result.warnings)
    assert all(f.verdict in (Verdict.INSUFFICIENT, Verdict.NOT_REMOVABLE) for f in result.findings)


def test_zero_quality_everywhere_stops_the_audit(tmp_path):
    result = asyncio.run(_audit_scoring(tmp_path, [{"name": "q", "type": "contains", "value": "zz-never-zz"}]).run())
    assert result.baseline_failed
    assert any("scored 0 on quality" in w for w in result.warnings)


def test_undecided_holdout_falls_back_to_the_search_tasks(tmp_path, monkeypatch):
    """A held-out check that cannot decide does not throw the cut away (held-out fix, section 2)."""
    from prune_core.stats import Comparison

    audit = make_audit(support_world("c-hold"), tmp_path, protected=["manager"])
    assert len(audit.holdout_tasks) == 30
    real = audit._compare_holdout

    def undecided(removed):
        c = real(removed)
        return Comparison(**{**c.__dict__, "verdict": Verdict.INSUFFICIENT})

    monkeypatch.setattr(audit, "_compare_holdout", undecided)
    rec = asyncio.run(audit.run()).recommended
    assert rec.removed == frozenset({"reviewer"}) and rec.validated and not rec.holdout
    assert rec.note == "checked with more runs on the search tasks; the held-out check had too few tasks to decide"


def test_small_audit_holds_nothing_out_and_says_why(tmp_path):
    from prune_core.report import final_check_line

    audit = make_audit(support_world("c-small"), tmp_path, n_tasks=50, protected=["manager"])
    assert audit.holdout_tasks == [] and len(audit.search_tasks) == 50
    assert final_check_line(50, 0, audit.holdout_needed, 0.1) == (
        "Final check: on the search tasks with more runs. Held-out tasks need about 30 tasks for a "
        "10-point margin; you have 50.")
    rec = asyncio.run(audit.run()).recommended
    assert rec.removed == frozenset({"reviewer"}) and rec.validated
    assert rec.note.startswith("not validated on held-out tasks (a 10-point margin needs about 30 held out")
