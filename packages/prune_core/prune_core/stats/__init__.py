"""Paired bootstrap statistics and verdicts (spec section 11).

All comparisons are paired by task: per-task means over repeats are compared between
baseline and variant, and tasks are resampled with replacement.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from statistics import NormalDist
from typing import TypeAlias

import numpy as np
from numpy.typing import NDArray

from prune_core.models import Constraint, ConstraintResult, Interval, TaskImpact, Trial, Verdict

FloatArray: TypeAlias = NDArray[np.float64]

WORST_TASK_THRESHOLD = 0.2
LOW_CONFIDENCE_MISS_RATE = 0.10
SMALL_SAMPLE = 30
"""Below this many tasks the quality interval uses BCa instead of the plain percentile bootstrap."""
DEFAULT_MIN_TASKS = 20


def zero_variance_halfwidth(n: int, confidence: float) -> float:
    """How far an unseen effect could reach when every one of ``n`` task deltas was equal.

    Scores lie in [0, 1]. Seeing no difference on ``n`` tasks only shows that a difference on
    any task is rare: the one-sided bound on that rate is ``-ln(alpha) / n`` (the rule of three
    at 95%, ``3 / n``), and a task that changes can move the mean by up to 1/n of its full
    range. So with 20 unchanged tasks a drop of up to 15 points cannot be ruled out.
    """
    alpha = (1.0 - confidence) / 2.0
    return -math.log(alpha) / max(n, 1)


HOLDOUT_SHARE = 0.2
"""At least this share of tasks is held out, when holding out is worth it."""
HOLDOUT_MAX_SHARE = 0.3
"""Never hold out more than this share: the search keeps most of the tasks."""


def holdout_needed(margin: float, confidence: float) -> int:
    """The fewest held-out tasks that could ever confirm a cut within ``margin``.

    The size where the bound for every task being unchanged, :func:`zero_variance_halfwidth`,
    fits inside the margin: about 150 tasks for a 2-point margin and 60 for 5 points at 90%.
    """
    if margin <= 0:
        return 10**9
    n = max(1, math.ceil(-math.log((1.0 - confidence) / 2.0) / margin))
    while zero_variance_halfwidth(n, confidence) >= margin:
        n += 1
    return n


def holdout_size(n_tasks: int, margin: float, confidence: float, min_tasks: int) -> int:
    """How many tasks to hold out for the final check; 0 means none.

    Hold out ``max(holdout_needed, 20% of tasks)`` only when that leaves the search at least 70%
    of the tasks and at least ``min_tasks``. Otherwise a held-out set could not pass, and the
    final check reruns the search tasks with more runs instead.
    """
    n_hold = max(holdout_needed(margin, confidence), math.ceil(HOLDOUT_SHARE * n_tasks))
    if n_hold > HOLDOUT_MAX_SHARE * n_tasks or n_tasks - n_hold < min_tasks:
        return 0
    return n_hold


def per_test_confidence(confidence: float, k: int) -> float:
    """Bonferroni: the confidence each of ``k`` tests needs so all hold together at ``confidence``."""
    return 1.0 - (1.0 - confidence) / max(k, 1)


def _alpha(confidence: float) -> tuple[float, float]:
    a = (1.0 - confidence) / 2.0
    return 100.0 * a, 100.0 * (1.0 - a)


def _resample_index(n: int, n_resamples: int, seed: int) -> NDArray[np.int64]:
    rng = np.random.default_rng(seed)
    return rng.integers(0, n, size=(n_resamples, n))


def bootstrap_mean_ci(values: Sequence[float] | FloatArray, confidence: float = 0.9,
                      n_resamples: int = 10_000, seed: int = 0) -> Interval:
    """Percentile bootstrap CI of the mean of ``values``."""
    arr = np.asarray(values, dtype=float)
    if arr.size == 0:
        raise ValueError("no values")
    point = float(arr.mean())
    if arr.size == 1 or np.all(arr == arr[0]):
        return Interval(point=point, low=point, high=point)
    idx = _resample_index(arr.size, n_resamples, seed)
    means = arr[idx].mean(axis=1)
    lo, hi = np.percentile(means, _alpha(confidence))
    return Interval(point=point, low=float(lo), high=float(hi))


def bca_mean_ci(values: Sequence[float] | FloatArray, confidence: float = 0.9,
                n_resamples: int = 10_000, seed: int = 0) -> Interval:
    """Bias-corrected and accelerated bootstrap CI of the mean.

    The plain percentile interval is too narrow on small samples; BCa corrects for bias and
    skew, which matters for the lumpy deltas pass/fail scores give on a few dozen tasks.
    """
    arr = np.asarray(values, dtype=float)
    n = arr.size
    point = float(arr.mean())
    idx = _resample_index(n, n_resamples, seed)
    means = arr[idx].mean(axis=1)
    nd = NormalDist()
    share_below = float(np.mean(means < point))
    if share_below <= 0.0 or share_below >= 1.0:
        lo, hi = np.percentile(means, _alpha(confidence))
        return Interval(point=point, low=float(lo), high=float(hi))
    z0 = nd.inv_cdf(share_below)
    jack = (arr.sum() - arr) / (n - 1)
    d = jack.mean() - jack
    denom = 6.0 * float((d ** 2).sum()) ** 1.5
    accel = float((d ** 3).sum()) / denom if denom > 0 else 0.0
    a = (1.0 - confidence) / 2.0
    bounds = []
    for z in (nd.inv_cdf(a), nd.inv_cdf(1.0 - a)):
        adj = z0 + (z0 + z) / (1.0 - accel * (z0 + z))
        bounds.append(100.0 * min(max(nd.cdf(adj), 0.0), 1.0))
    lo, hi = np.percentile(means, bounds)
    return Interval(point=point, low=float(lo), high=float(hi))


def quality_delta_ci(deltas: Sequence[float] | FloatArray, confidence: float = 0.9,
                     n_resamples: int = 10_000, seed: int = 0) -> Interval:
    """CI of the mean per-task quality change, honest about small or uniform samples.

    When every delta is equal (including a single task) the interval is not zero-width: it
    reaches :func:`zero_variance_halfwidth` either side. Under :data:`SMALL_SAMPLE` tasks the
    interval is BCa, otherwise the percentile bootstrap.
    """
    arr = np.asarray(deltas, dtype=float)
    if arr.size == 0:
        raise ValueError("no values")
    point = float(arr.mean())
    if arr.size == 1 or np.all(arr == arr[0]):
        h = zero_variance_halfwidth(arr.size, confidence)
        return Interval(point=point, low=max(-1.0, point - h), high=min(1.0, point + h))
    if arr.size < SMALL_SAMPLE:
        return bca_mean_ci(arr, confidence, n_resamples, seed)
    return bootstrap_mean_ci(arr, confidence, n_resamples, seed)


def bootstrap_ratio_ci(variant: Sequence[float] | FloatArray, baseline: Sequence[float] | FloatArray,
                       confidence: float = 0.9, n_resamples: int = 10_000, seed: int = 0) -> Interval | None:
    """CI of ``sum(variant)/sum(baseline) - 1`` in percent, resampling tasks in pairs."""
    v = np.asarray(variant, dtype=float)
    b = np.asarray(baseline, dtype=float)
    if v.size == 0 or b.sum() <= 0:
        return None
    point = float((v.sum() / b.sum() - 1.0) * 100.0)
    if v.size == 1:
        return Interval(point=point, low=point, high=point)
    idx = _resample_index(v.size, n_resamples, seed)
    bs = b[idx].sum(axis=1)
    vs = v[idx].sum(axis=1)
    ok = bs > 0
    ratios = (vs[ok] / bs[ok] - 1.0) * 100.0
    if ratios.size == 0:
        return Interval(point=point, low=point, high=point)
    lo, hi = np.percentile(ratios, _alpha(confidence))
    return Interval(point=point, low=float(lo), high=float(hi))


def bootstrap_p95_ratio_ci(variant: Sequence[float] | FloatArray, baseline: Sequence[float] | FloatArray,
                           confidence: float = 0.9, n_resamples: int = 10_000,
                           seed: int = 0) -> Interval | None:
    """CI of the relative change of the 95th percentile (as a fraction, 0.1 = +10%)."""
    v = np.asarray(variant, dtype=float)
    b = np.asarray(baseline, dtype=float)
    if v.size == 0 or np.percentile(b, 95) <= 0:
        return None
    point = float(np.percentile(v, 95) / np.percentile(b, 95) - 1.0)
    if v.size == 1:
        return Interval(point=point, low=point, high=point)
    idx = _resample_index(v.size, n_resamples, seed)
    bp = np.percentile(b[idx], 95, axis=1)
    vp = np.percentile(v[idx], 95, axis=1)
    ok = bp > 0
    ratios = vp[ok] / bp[ok] - 1.0
    lo, hi = np.percentile(ratios, _alpha(confidence))
    return Interval(point=point, low=float(lo), high=float(hi))


def per_task_mean(trials: Sequence[Trial], fn: Callable[[Trial], float | None]) -> dict[str, float]:
    """Average ``fn(trial)`` over repeats for each task; ``None`` values are skipped."""
    acc: dict[str, list[float]] = defaultdict(list)
    for t in trials:
        v = fn(t)
        if v is not None:
            acc[t.task_id].append(float(v))
    return {k: float(np.mean(v)) for k, v in acc.items() if v}


def task_variance(trials: Sequence[Trial]) -> dict[str, float]:
    """Within-task variance of quality across repeats."""
    acc: dict[str, list[float]] = defaultdict(list)
    for t in trials:
        acc[t.task_id].append(t.quality)
    return {k: float(np.var(v)) if len(v) > 1 else 0.0 for k, v in acc.items()}


def _constraint_value(metric: str) -> Callable[[Trial], float | None]:
    if metric == "failure_rate":
        return lambda t: 1.0 if t.error is not None else 0.0

    def get(t: Trial) -> float | None:
        if t.error is not None:
            return None
        return t.constraint_values.get(metric)

    return get


def evaluate_constraint(c: Constraint, base: Sequence[Trial], var: Sequence[Trial], tasks: list[str],
                        confidence: float, n_resamples: int, seed: int) -> ConstraintResult:
    """Check one constraint for a variant against baseline."""
    if c.metric == "latency_p95":
        bl = per_task_mean(base, lambda t: t.latency_ms)
        vl = per_task_mean(var, lambda t: t.latency_ms)
        common = [k for k in tasks if k in bl and k in vl]
        ci = bootstrap_p95_ratio_ci([vl[k] for k in common], [bl[k] for k in common], confidence,
                                    n_resamples, seed) if common else None
        values_ci = ci
    else:
        fn = _constraint_value(c.metric)
        bm, vm = per_task_mean(base, fn), per_task_mean(var, fn)
        if c.rule == "max_increase":
            common = [k for k in tasks if k in bm and k in vm]
            values_ci = bootstrap_mean_ci([vm[k] - bm[k] for k in common], confidence, n_resamples,
                                          seed) if common else None
        else:
            vals = [vm[k] for k in tasks if k in vm]
            values_ci = bootstrap_mean_ci(vals, confidence, n_resamples, seed) if vals else None
        ci = values_ci
    if ci is None:
        return ConstraintResult(metric=c.metric, rule=c.rule, threshold=c.threshold, delta=None,
                                passed=False, clear_fail=False)
    if c.rule in ("max_increase", "max_value"):
        passed = ci.high <= c.threshold + 1e-12
        clear = ci.low > c.threshold + 1e-12
    else:  # min_value
        passed = ci.low >= c.threshold - 1e-12
        clear = ci.high < c.threshold - 1e-12
    return ConstraintResult(metric=c.metric, rule=c.rule, threshold=c.threshold, delta=ci,
                            passed=passed, clear_fail=clear)


def too_few_tasks(n_tasks: int, min_tasks: int) -> str | None:
    """The reason a comparison on ``n_tasks`` tasks cannot support a cut, or ``None``."""
    return f"too few tasks ({n_tasks} of {min_tasks})" if n_tasks < min_tasks else None


def decide(quality: Interval | None, constraints: list[ConstraintResult], margin: float,
           n_tasks: int | None = None, min_tasks: int = 0) -> Verdict:
    """Apply the verdict table of spec 11.4.

    With fewer than ``min_tasks`` tasks a variant is never called safe to cut or an
    improvement: it can still be kept when it clearly hurts.
    """
    if quality is None:
        return Verdict.INSUFFICIENT
    if n_tasks is not None and n_tasks < min_tasks:
        if quality.high < -margin or any(c.clear_fail for c in constraints):
            return Verdict.KEEP
        return Verdict.INSUFFICIENT
    all_pass = all(c.passed for c in constraints)
    any_clear_fail = any(c.clear_fail for c in constraints)
    if quality.low > 0 and all_pass:
        return Verdict.IMPROVES
    if quality.low > -margin and all_pass:
        return Verdict.SAFE_TO_CUT
    if quality.high < -margin or any_clear_fail:
        return Verdict.KEEP
    return Verdict.INSUFFICIENT


@dataclass
class Comparison:
    """Everything known about a variant compared with baseline."""

    verdict: Verdict
    quality: Interval | None
    cost: Interval | None
    tokens: Interval | None
    latency: Interval | None
    constraints: list[ConstraintResult]
    task_deltas: dict[str, float]
    worst_tasks: list[TaskImpact]
    n_tasks: int
    n_trials: int
    cost_known: bool
    fixture_miss_rate: float
    min_tasks: int = 0
    margin: float = 0.0
    confidence: float = 0.9

    @property
    def too_few(self) -> str | None:
        """Why there were too few tasks to call this a cut, or ``None``."""
        return too_few_tasks(self.n_tasks, self.min_tasks)

    @property
    def breaches(self) -> list[str]:
        """Metrics of constraints that did not pass."""
        return [c.metric for c in self.constraints if not c.passed]

    @property
    def low_confidence(self) -> bool:
        """True when too many tool calls had no fixture."""
        return self.fixture_miss_rate > LOW_CONFIDENCE_MISS_RATE

    @property
    def saving_pct(self) -> float:
        """Cost saving in percent (tokens when cost is unknown)."""
        ci = self.cost if self.cost_known and self.cost is not None else self.tokens
        return -ci.point if ci is not None else 0.0


def compare(baseline: Sequence[Trial], variant: Sequence[Trial], constraints: list[Constraint],
            margin: float, confidence: float = 0.9, n_resamples: int = 10_000, seed: int = 0,
            outputs: bool = True, min_tasks: int = 0) -> Comparison:
    """Paired comparison of a variant against baseline over their common tasks."""
    bq = per_task_mean(baseline, lambda t: t.quality)
    vq = per_task_mean(variant, lambda t: t.quality)
    tasks = sorted(set(bq) & set(vq))
    deltas = {k: vq[k] - bq[k] for k in tasks}
    quality = quality_delta_ci(list(deltas.values()), confidence, n_resamples, seed) if tasks else None

    cost_known = all(t.cost_known for t in (*baseline, *variant))
    bc, vc = per_task_mean(baseline, lambda t: t.cost_usd), per_task_mean(variant, lambda t: t.cost_usd)
    cost = bootstrap_ratio_ci([vc[k] for k in tasks], [bc[k] for k in tasks], confidence, n_resamples,
                              seed + 1) if tasks and cost_known else None
    bt, vt = per_task_mean(baseline, lambda t: t.tokens), per_task_mean(variant, lambda t: t.tokens)
    tokens = bootstrap_ratio_ci([vt[k] for k in tasks], [bt[k] for k in tasks], confidence, n_resamples,
                                seed + 2) if tasks else None
    bl, vl = per_task_mean(baseline, lambda t: t.latency_ms), per_task_mean(variant, lambda t: t.latency_ms)
    latency = bootstrap_ratio_ci([vl[k] for k in tasks], [bl[k] for k in tasks], confidence, n_resamples,
                                 seed + 3) if tasks else None

    cons = [evaluate_constraint(c, baseline, variant, tasks, confidence, n_resamples, seed + 4 + i)
            for i, c in enumerate(constraints)]
    verdict = decide(quality, cons, margin, len(tasks), min_tasks) if tasks else Verdict.INSUFFICIENT

    worst: list[TaskImpact] = []
    if outputs:
        first_b = {t.task_id: t.output for t in sorted(baseline, key=lambda t: t.repeat_index)}
        first_v = {t.task_id: t.output for t in sorted(variant, key=lambda t: t.repeat_index)}
        for k in sorted(tasks, key=lambda k: deltas[k]):
            if deltas[k] < -WORST_TASK_THRESHOLD:
                worst.append(TaskImpact(task_id=k, delta=deltas[k], baseline_output=first_b.get(k),
                                        variant_output=first_v.get(k)))
    misses = sum(1 for t in variant if t.fixture_miss)
    return Comparison(
        verdict=verdict, quality=quality, cost=cost, tokens=tokens, latency=latency, constraints=cons,
        task_deltas=deltas, worst_tasks=worst[:10], n_tasks=len(tasks), n_trials=len(variant),
        cost_known=cost_known, fixture_miss_rate=misses / len(variant) if variant else 0.0,
        min_tasks=min_tasks, margin=margin, confidence=confidence,
    )


def correlation(a: dict[str, float], b: dict[str, float]) -> float | None:
    """Pearson correlation over common keys; ``None`` when undefined."""
    keys = sorted(set(a) & set(b))
    if len(keys) < 3:
        return None
    x = np.array([a[k] for k in keys])
    y = np.array([b[k] for k in keys])
    if x.std() == 0 or y.std() == 0:
        return None
    return float(np.corrcoef(x, y)[0, 1])
