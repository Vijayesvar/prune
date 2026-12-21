import numpy as np
import pytest
from prune_core.models import Constraint, Interval, Trial, Verdict
from prune_core.stats import (
    bootstrap_mean_ci,
    bootstrap_p95_ratio_ci,
    bootstrap_ratio_ci,
    compare,
    correlation,
    decide,
    evaluate_constraint,
)


def test_identical_samples_ci_around_zero():
    rng = np.random.default_rng(1)
    b = rng.normal(0.6, 0.1, 50)
    ci = bootstrap_mean_ci(b - b, 0.9, 10_000, 7)
    assert ci.low == ci.high == 0.0


def test_noisy_zero_difference_contains_zero():
    rng = np.random.default_rng(2)
    d = rng.normal(0.0, 0.05, 200)
    ci = bootstrap_mean_ci(d, 0.9, 10_000, 3)
    assert ci.low < 0 < ci.high


def test_constant_shift_ci_around_point_one():
    rng = np.random.default_rng(3)
    b = rng.normal(0.5, 0.1, 40)
    ci = bootstrap_mean_ci((b + 0.1) - b, 0.9, 10_000, 1)
    assert ci.point == pytest.approx(0.1)
    assert ci.low == pytest.approx(0.1) and ci.high == pytest.approx(0.1)
    noisy = bootstrap_mean_ci(0.1 + rng.normal(0, 0.02, 200), 0.9, 10_000, 1)
    assert 0.095 < noisy.low < 0.1 < noisy.high < 0.105


def test_bootstrap_is_seeded():
    d = np.random.default_rng(5).normal(0, 1, 30)
    assert bootstrap_mean_ci(d, seed=9) == bootstrap_mean_ci(d, seed=9)
    with pytest.raises(ValueError):
        bootstrap_mean_ci([])


def test_ratio_and_p95():
    ci = bootstrap_ratio_ci([0.5, 0.5, 0.5], [1, 1, 1])
    assert ci.point == pytest.approx(-50)
    assert bootstrap_ratio_ci([1], [0]) is None
    assert bootstrap_ratio_ci([2.0], [1.0]).point == pytest.approx(100)
    p = bootstrap_p95_ratio_ci([2, 2, 2, 2], [1, 1, 1, 1])
    assert p.point == pytest.approx(1.0)
    assert bootstrap_p95_ratio_ci([1], [0]) is None


def test_decide_table():
    m = 0.02
    iv = lambda lo, hi: Interval(point=(lo + hi) / 2, low=lo, high=hi)  # noqa: E731
    assert decide(iv(0.01, 0.05), [], m) is Verdict.IMPROVES
    assert decide(iv(-0.01, 0.01), [], m) is Verdict.SAFE_TO_CUT
    assert decide(iv(-0.2, -0.1), [], m) is Verdict.KEEP
    assert decide(iv(-0.05, 0.01), [], m) is Verdict.INSUFFICIENT
    assert decide(None, [], m) is Verdict.INSUFFICIENT


def _t(v, task, q, rep=0, err=None, lat=10.0, **cv):
    return Trial(variant_id=v, task_id=task, repeat_index=rep, scores={"q": q}, error=err, latency_ms=lat,
                 cost_usd=0.01, tokens_in=10, tokens_out=10, constraint_values=cv)


def test_constraint_rules():
    base = [_t("b", f"t{i}", 1.0, pol=0.0) for i in range(5)]
    var = [_t("v", f"t{i}", 1.0, pol=1.0) for i in range(5)]
    tasks = [f"t{i}" for i in range(5)]
    r = evaluate_constraint(Constraint(metric="pol", rule="max_increase", threshold=0.0), base, var, tasks,
                            0.9, 1000, 0)
    assert not r.passed and r.clear_fail
    r = evaluate_constraint(Constraint(metric="pol", rule="max_value", threshold=1.0), base, var, tasks, 0.9, 1000, 0)
    assert r.passed
    r = evaluate_constraint(Constraint(metric="pol", rule="min_value", threshold=2.0), base, var, tasks, 0.9, 1000, 0)
    assert not r.passed and r.clear_fail
    slow = [_t("v", f"t{i}", 1.0, lat=30.0) for i in range(5)]
    r = evaluate_constraint(Constraint(metric="latency_p95", threshold=0.5), base, slow, tasks, 0.9, 1000, 0)
    assert not r.passed and r.delta.point == pytest.approx(2.0)
    r = evaluate_constraint(Constraint(metric="missing"), base, var, tasks, 0.9, 1000, 0)
    assert not r.passed and r.delta is None


def test_compare_worst_tasks_and_misses():
    base = [_t("b", f"t{i}", 0.9, rep) for i in range(6) for rep in range(2)]
    var = [_t("v", f"t{i}", 0.9 if i else 0.4, rep) for i in range(6) for rep in range(2)]
    var[0] = var[0].model_copy(update={"fixture_miss": True})
    c = compare(base, var, [Constraint(metric="failure_rate", threshold=0.02)], 0.02, n_resamples=1000)
    assert c.worst_tasks[0].task_id == "t0" and c.worst_tasks[0].delta == pytest.approx(-0.5)
    assert c.fixture_miss_rate == pytest.approx(1 / 12)
    assert not c.low_confidence
    assert c.saving_pct == pytest.approx(0.0)


def test_correlation():
    assert correlation({"a": 1, "b": 2, "c": 3}, {"a": 2, "b": 4, "c": 6}) == pytest.approx(1.0)
    assert correlation({"a": 1, "b": 1, "c": 1}, {"a": 1, "b": 2, "c": 3}) is None
    assert correlation({"a": 1}, {"a": 1}) is None


# ---------------------------------------------------------------- accuracy fixes (0.4.0)

def test_unchanged_tasks_are_not_enough_to_cut():
    from prune_core.stats import decide, quality_delta_ci

    for n in (1, 3, 20):
        q = quality_delta_ci([0.0] * n, 0.9)
        assert decide(q, [], 0.02, n, 20) is Verdict.INSUFFICIENT
    q = quality_delta_ci([0.0] * 20, 0.9)
    assert q.low == pytest.approx(-0.15, abs=0.001)  # rule of three: 3 / 20
    assert decide(quality_delta_ci([0.0] * 200, 0.9), [], 0.02, 200, 20) is Verdict.SAFE_TO_CUT


def test_too_few_tasks_can_still_be_kept():
    from prune_core.models import Interval
    from prune_core.stats import decide

    assert decide(Interval(point=-0.5, low=-0.6, high=-0.4), [], 0.02, 5, 20) is Verdict.KEEP
    assert decide(Interval(point=0.0, low=-0.001, high=0.001), [], 0.02, 5, 20) is Verdict.INSUFFICIENT


def test_small_samples_use_a_wider_bca_interval():
    import numpy as np
    from prune_core.stats import bootstrap_mean_ci, quality_delta_ci

    d = list(np.random.default_rng(3).choice([0.0, 0.0, 0.0, -1.0], size=12))
    bca, plain = quality_delta_ci(d, 0.9, 4000, 1), bootstrap_mean_ci(d, 0.9, 4000, 1)
    assert bca.low <= plain.low


def test_bonferroni_and_holdout_split():
    from prune_core.engine import split_tasks
    from prune_core.models import Task
    from prune_core.stats import per_test_confidence

    assert per_test_confidence(0.9, 5) == pytest.approx(0.98)
    tasks = [Task(id=f"t{i}", input={}, tags=("a" if i % 2 else "b",)) for i in range(50)]
    search, held = split_tasks(tasks, 42, 10)
    assert len(held) == 10 and len(search) == 40
    assert {t.tags[0] for t in held} == {"a", "b"}
    assert split_tasks(tasks, 42, 10) == (search, held)  # fixed by seed
    assert split_tasks(tasks, 42, 0) == (tasks, [])


def test_holdout_is_only_as_big_as_can_pass():
    from prune_core.stats import holdout_needed, holdout_size, zero_variance_halfwidth

    for margin in (0.02, 0.05, 0.1):
        n = holdout_needed(margin, 0.9)
        assert zero_variance_halfwidth(n, 0.9) < margin <= zero_variance_halfwidth(n - 1, 0.9)
    assert holdout_needed(0.02, 0.9) == 150
    assert holdout_needed(0.05, 0.9) == 60
    assert holdout_size(50, 0.02, 0.9, 20) == 0
    assert holdout_size(300, 0.05, 0.9, 20) == 60
    assert holdout_size(600, 0.02, 0.9, 20) == 150
    assert holdout_size(1000, 0.02, 0.9, 20) == 200  # 20% once that is more than needed
    assert holdout_size(150, 0.1, 0.9, 20) == 30
    assert holdout_size(40, 0.1, 0.9, 30) == 0  # would leave the search under min_tasks
