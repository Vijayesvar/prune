"""Experiment planner and runner."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import random
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from prune_core import __version__
from prune_core.adapters.base import CancellationToken, RunContext, UsageCollector
from prune_core.config import BUILTIN_CONSTRAINT_METRICS, PruneConfig
from prune_core.cost import Pricer, pricer_from_overrides
from prune_core.mocking import FixtureStore, Mode, ToolRegistry
from prune_core.models import (
    Accuracy,
    AgentFinding,
    AuditResult,
    BaselineSummary,
    CutSet,
    DowngradeFinding,
    DowngradeVerdict,
    Task,
    Trial,
    Variant,
    Verdict,
    Workflow,
    split_key,
    swap_key,
)
from prune_core.scoring import Scorer, build_scorer, get_field
from prune_core.scoring.judge import JudgeClient, load_calibration
from prune_core.stats import (
    Comparison,
    compare,
    correlation,
    holdout_needed,
    holdout_size,
    per_test_confidence,
    task_variance,
    zero_variance_halfwidth,
)
from prune_core.store import Store
from prune_core.testing.fake_llm import FAKE_MODEL

Progress = Callable[[str, int, int], None]


#: Above this share of failed baseline runs the audit stops before testing any agent.
BASELINE_FAILURE_LIMIT = 0.5
#: Above this share of tasks scoring differently between repeats of the full team, warn.
NOISY_TASK_LIMIT = 0.10
#: Extra one-sided error budget for stopping an agent early toward keep, split by Bonferroni over
#: the interim looks and the agents tested. A useless agent can be wrongly kept at most this much
#: more often; stopping is never allowed toward safe to cut.
EARLY_STOP_ALPHA = 0.01
#: Interim looks during leave-one-out, as shares of the search tasks.
EARLY_LOOKS = (0.25, 0.5)
#: No interim look on fewer tasks than this.
EARLY_MIN_TASKS = 10
#: Tasks run without an agent to check that its removal leaves outputs identical where it never ran.
SKIP_CHECKS = 3


def split_tasks(tasks: list[Task], seed: int, n_hold: int) -> tuple[list[Task], list[Task]]:
    """Split tasks once, by seed, into search tasks and ``n_hold`` held-out tasks for the final
    check (see :func:`~prune_core.stats.holdout_size`), drawn evenly across tags so both sets keep
    the same mix of kinds of task.
    """
    if n_hold <= 0:
        return list(tasks), []
    rng = random.Random(f"{seed}|holdout")
    groups: dict[str, list[str]] = defaultdict(list)
    for t in sorted(tasks, key=lambda t: t.id):
        groups[t.tags[0] if t.tags else ""].append(t.id)
    for ids in groups.values():
        rng.shuffle(ids)
    order: list[str] = []
    queues = [groups[k] for k in sorted(groups)]
    while any(queues):
        for q in queues:
            if q:
                order.append(q.pop())
    held = set(order[:n_hold])
    return [t for t in tasks if t.id not in held], [t for t in tasks if t.id in held]


def detectable_drop(n_tasks: int, confidence: float, noise_sd: float | None = None, repeats: int = 1) -> float:
    """The smallest quality drop ``n_tasks`` tasks can rule out at ``confidence``.

    With a measured spread of scores between repeats of the same task, the paired interval
    half-width; before any runs (or with no spread), the bound for when every task is unchanged.
    """
    if noise_sd:
        from statistics import NormalDist
        z = NormalDist().inv_cdf(1 - (1 - confidence) / 2)
        noisy = z * math.sqrt(2.0 / max(repeats, 1)) * noise_sd / math.sqrt(max(n_tasks, 1))
        return max(noisy, zero_variance_halfwidth(n_tasks, confidence))
    return zero_variance_halfwidth(n_tasks, confidence)

class AuditCrash(Exception):
    """Raised by tests to simulate a crash mid-audit."""


@dataclass
class Plan:
    """What an audit will run, for ``--dry-run``."""

    n_tasks: int
    removable: list[str]
    not_removable: dict[str, list[str]]
    baseline_runs: int
    leave_one_out_runs: int
    max_adaptive_runs: int
    max_combination_runs: int
    max_validation_runs: int
    cost_per_run: float | None
    cached_runs: int
    max_early_saved_runs: int = 0
    """Leave-one-out runs saved if every agent clearly matters at the first interim look."""
    downgrade_runs: int = 0
    """Runs for the cheaper-model test (at most; agents that are cut or never ran are skipped)."""
    max_downgrade_adaptive_runs: int = 0
    n_holdout: int = 0
    holdout_needed: int = 0
    """Held-out tasks the margin needs before a held-out check could pass."""
    n_total: int = 0
    per_agent_confidence: float = 0.9
    margin: float = 0.02
    detectable_drop: float | None = None

    @property
    def min_runs(self) -> int:
        """Runs needed when no adaptive repeats or combinations are required."""
        return self.baseline_runs + self.leave_one_out_runs

    @property
    def max_runs(self) -> int:
        """Worst-case number of runs."""
        return (self.min_runs + self.max_adaptive_runs + self.max_combination_runs + self.max_validation_runs
                + self.downgrade_runs + self.max_downgrade_adaptive_runs)

    def cost_range(self) -> tuple[float, float] | None:
        """Estimated (min, max) workflow cost in USD."""
        if self.cost_per_run is None:
            return None
        return self.min_runs * self.cost_per_run, self.max_runs * self.cost_per_run


def normalise_role(role: str) -> str:
    """Role text compared for overlap: lowercase words, digits and punctuation removed."""
    words = [w for w in "".join(c.lower() if c.isalpha() else " " for c in role).split() if w]
    return " ".join(words)


def tasks_hash(tasks: list[Task]) -> str:
    """Hash of task content."""
    raw = json.dumps([t.model_dump(mode="json") for t in tasks], sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _trial_seed(seed: int, variant_id: str, task_id: str, rep: int) -> int:
    h = hashlib.sha256(f"{seed}|{variant_id}|{task_id}|{rep}".encode()).hexdigest()
    return int(h[:8], 16) % (2**31)


@dataclass
class _VariantState:
    variant: Variant
    runnable: Any = None
    build_error: str | None = None
    budget_short: bool = False


@dataclass
class Audit:
    """Runs the full experiment plan for one workflow."""

    config: PruneConfig
    adapter: Any
    target: Any
    tasks: list[Task]
    store: Store
    judge: JudgeClient | None = None
    pricer: Pricer | None = None
    progress: Progress | None = None
    resume: bool = False
    quick: bool = False
    """Leave-one-out only (no combinations or final validation); used by ``prune check``."""
    budget_usd: float | None = None
    trace_idle: dict[str, str] = field(default_factory=dict)
    """Agents production traces show never running (agent -> reason). They are reported as never
    ran and their removal is not tested."""
    crash_after: int | None = None
    """Test hook: raise :class:`AuditCrash` after this many new trials."""

    workflow: Workflow | None = field(default=None, init=False)
    runs_executed: int = field(default=0, init=False)
    budget_stopped: bool = field(default=False, init=False)
    baseline_failed: bool = field(default=False, init=False)
    stop_reason: str = field(default="most baseline runs failed", init=False)
    """Why the audit stopped after the baseline, when ``baseline_failed``."""
    cancel: CancellationToken = field(default_factory=CancellationToken, init=False)
    warnings: list[str] = field(default_factory=list, init=False)
    _failed_validation: set[frozenset[str]] = field(default_factory=set, init=False)
    _never_ran: set[str] = field(default_factory=set, init=False)
    _conf: float = field(default=0.9, init=False)
    """Confidence of each comparison in the search (Bonferroni over the agents tested)."""
    _agents_tested: int = field(default=0, init=False)
    _early: dict[str, int] = field(default_factory=dict, init=False)
    """Agent -> tasks run before leave-one-out stopped early toward keep."""
    _skipped: dict[str, set[str]] = field(default_factory=dict, init=False)
    """Agent -> search tasks counted as unchanged because the agent never ran on them."""
    runs_saved: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        exp = self.config.experiment
        self.exp = exp
        self.budget = self.budget_usd if self.budget_usd is not None else exp.budget_usd
        self.pricer = self.pricer or pricer_from_overrides(dict(self.config.pricing.overrides))
        if self.judge is None and self._needs_judge():
            self.judge = JudgeClient(self.config.scoring.judge, cache=self.store, pricer=self.pricer)
        base = self.config.base_dir
        self.quality_scorers: list[Scorer] = [
            build_scorer(s, self.judge, base) for s in self.config.scoring.quality
        ]
        self.constraint_scorers: list[Scorer] = [
            build_scorer(c.as_scorer(), self.judge, base)
            for c in self.config.scoring.constraints
            if c.metric not in BUILTIN_CONSTRAINT_METRICS
        ]
        self.constraints = self.config.constraints()
        self.config_hash = hashlib.sha256(
            f"{self.config.run_hash()}|{tasks_hash(self.tasks)}".encode()
        ).hexdigest()[:16]
        self.fixtures = FixtureStore(self.store.fixtures())
        self._tasks = {t.id: t for t in self.tasks}
        self.holdout_needed = holdout_needed(self.exp.equivalence_margin, self.exp.confidence)
        n_hold = holdout_size(len(self.tasks), self.exp.equivalence_margin, self.exp.confidence,
                              self.exp.min_tasks)
        self.search_tasks, self.holdout_tasks = split_tasks(self.tasks, self.exp.seed, n_hold)
        self._search_ids = {t.id for t in self.search_tasks}
        self._conf = self.exp.confidence
        self._variants: dict[str, _VariantState] = {}
        self._spent_trials = 0.0
        self._est_per_trial = 0.0
        self._base_cost = 0.0
        self._base_n = 0
        self._semaphore: asyncio.Semaphore | None = None
        self._lock = asyncio.Lock()
        self._comparisons: dict[str, Comparison] = {}

    # ------------------------------------------------------------------ setup

    def _needs_judge(self) -> bool:
        types = [s.type for s in self.config.scoring.quality] + [
            c.type for c in self.config.scoring.constraints if c.type
        ]
        return any(t in ("llm_judge", "reference_similarity") for t in types)

    def discover(self) -> Workflow:
        """Discover the workflow and apply ``protected`` from the config."""
        if self.workflow is None:
            wf = self.adapter.discover(self.target)
            protected = set(self.config.workflow.protected)
            unknown = protected - set(wf.agent_ids)
            if unknown:
                self.warnings.append(f"protected agents not found in workflow: {', '.join(sorted(unknown))}")
            agents = [a.model_copy(update={"protected": a.protected or a.id in protected}) for a in wf.agents]
            self.workflow = wf.model_copy(update={"agents": agents})
        return self.workflow

    def removal_reasons(self, removed: frozenset[str]) -> list[str]:
        """Why ``removed`` cannot be taken out (empty when it can)."""
        wf = self.discover()
        return list(self.adapter.validate_removal(wf, removed))

    def _build(self, removed: frozenset[str]) -> Any:
        """The adapter's variant, or the user's ``workflow.variant`` factory's team when one is set."""
        removed, _ = split_key(removed)  # model swaps are applied when each trial runs
        factory = self.config.workflow.variant
        if factory and removed:
            from prune_core.adapters import load_target

            return self.adapter.build_variant(load_target(factory)(frozenset(removed)), frozenset())
        return self.adapter.build_variant(self.target, removed)

    def _state(self, removed: frozenset[str]) -> _VariantState:
        v = Variant.of(removed)
        st = self._variants.get(v.id)
        if st is None:
            st = _VariantState(variant=v)
            try:
                st.runnable = self._build(removed)
            except Exception as e:  # noqa: BLE001
                st.build_error = f"{type(e).__name__}: {e}"
            self._variants[v.id] = st
        return st

    # ------------------------------------------------------------------ trials

    def _spent(self) -> float:
        return self._spent_trials + (self.judge.spend_usd if self.judge else 0.0)

    def _load_spend(self) -> None:
        trials = self.store.trials(self.config_hash)
        self._spent_trials = sum(t.cost_usd for t in trials if not t.copied_from_baseline)
        base = [t for t in trials if t.variant_id == Variant.of().id]
        self._base_cost = sum(t.cost_usd for t in base)
        self._base_n = len(base)
        if base:
            self._est_per_trial = self._base_cost / self._base_n

    def _score(self, task: Task, output: Any, error: str | None) -> tuple[dict[str, float], dict[str, float]]:
        if error is not None:
            return {}, {}
        scores: dict[str, float] = {}
        for s in self.quality_scorers:
            try:
                scores[s.name] = float(s.score(task, output))
            except Exception as e:  # noqa: BLE001
                scores[s.name] = 0.0
                msg = f"scorer {s.name} failed: {type(e).__name__}: {e}"
                if msg not in self.warnings:
                    self.warnings.append(msg)
        cvals: dict[str, float] = {}
        for s in self.constraint_scorers:
            try:
                cvals[s.name] = float(s.score(task, output))
            except Exception as e:  # noqa: BLE001
                msg = f"constraint scorer {s.name} failed: {type(e).__name__}: {e}"
                if msg not in self.warnings:
                    self.warnings.append(msg)
        return scores, cvals

    async def _run_one(self, st: _VariantState, task: Task, rep: int, mode: Mode) -> Trial | None:
        cached = self.store.get_trial(self.config_hash, st.variant.id, task.id, rep)
        if cached is not None:
            return cached
        assert self._semaphore is not None
        async with self._semaphore:
            if self.cancel.cancelled:
                return None
            async with self._lock:
                est = self._est_per_trial
                if self._spent() + est > self.budget + 1e-12:
                    self.budget_stopped = True
                    st.budget_short = True
                    return None
                # Reserve the estimate so concurrent trials do not overshoot.
                self._spent_trials += est
            registry = ToolRegistry(
                task_id=task.fixtures_id or task.id,
                fixtures=self.fixtures,
                mode=mode,
                side_effect_tools=frozenset(self.config.workflow.side_effect_tools),
                allow_live_reads=self.exp.allow_live_reads,
            )
            ctx = RunContext(
                tools=registry,
                usage=UsageCollector(self.pricer),
                timeout_s=self.config.workflow.timeout_s,
                cancel=self.cancel,
                seed=_trial_seed(self.exp.seed, st.variant.id, task.id, rep),
                models=dict(st.variant.models),
            )
            if st.build_error is not None:
                from prune_core.adapters.base import RunOutput

                out = RunOutput(error=f"build failed: {st.build_error}")
            else:
                out = await self.adapter.run(st.runnable, task, ctx)
            scores, cvals = await asyncio.to_thread(self._score, task, out.output, out.error)
            calls = out.calls
            cost_known = all(c.cost_usd is not None for c in calls)
            trial = Trial(
                variant_id=st.variant.id,
                task_id=task.id,
                repeat_index=rep,
                output=_jsonable(out.output),
                scores=scores,
                weights={s.name: s.weight for s in self.config.scoring.quality},
                constraint_values=cvals,
                constraint_flags={},
                tokens_in=sum(c.tokens_in for c in calls),
                tokens_out=sum(c.tokens_out for c in calls),
                cost_usd=sum(c.cost_usd or 0.0 for c in calls),
                cost_known=cost_known,
                latency_ms=out.latency_ms,
                error=out.error,
                calls=calls,
                fixture_miss=registry.misses > 0,
                tool_calls=registry.calls,
                fixture_misses=registry.misses,
                tools_by_agent={k: sorted(v) for k, v in registry.by_agent.items()},
            )
            self.store.put_trial(self.config_hash, trial)
            for key, value in list(self.fixtures.new.items()):
                self.store.put_fixture(key, value)
                self.fixtures.new.pop(key, None)
            async with self._lock:
                self._spent_trials += trial.cost_usd - est
                self.runs_executed += 1
                if st.variant.is_baseline:
                    self._base_cost += trial.cost_usd
                    self._base_n += 1
                    self._est_per_trial = self._base_cost / self._base_n
                if self.crash_after is not None and self.runs_executed >= self.crash_after:
                    self.cancel.cancel()
                    raise AuditCrash(f"simulated crash after {self.runs_executed} trials")
            return trial

    async def _run_jobs(self, jobs: list[tuple[_VariantState, Task, int, Mode]], label: str) -> None:
        if not jobs or self.cancel.cancelled:
            return
        rng = random.Random(f"{self.exp.seed}|{label}")
        jobs = list(jobs)
        rng.shuffle(jobs)
        total = len(jobs)
        done = 0

        async def one(job: tuple[_VariantState, Task, int, Mode]) -> None:
            nonlocal done
            await self._run_one(*job)
            done += 1
            if self.progress:
                self.progress(label, done, total)

        results = await asyncio.gather(*(one(j) for j in jobs), return_exceptions=True)
        for r in results:
            if isinstance(r, AuditCrash):
                raise r
            if isinstance(r, BaseException):
                raise r

    def _trials(self, variant: Variant) -> list[Trial]:
        return self.store.trials(self.config_hash, variant.id)

    def _repeats_by_task(self, variant: Variant) -> Counter[str]:
        return Counter(t.task_id for t in self._trials(variant))

    def _mode(self, rep: int, baseline: bool, task: Task | None = None) -> Mode:
        m = self.exp.mocking
        if m == "off":
            return "off"
        if task is not None and task.fixtures_id:
            return "replay"  # fixtures imported from traces are replayed, never re-recorded
        if m == "record_replay" and baseline and rep == 0:
            return "record"
        return "replay"

    async def _ensure(self, removed: frozenset[str], repeats: int, task_ids: list[str] | None = None,
                      label: str = "") -> None:
        """Make sure every task has at least ``repeats`` trials for this variant."""
        st = self._state(removed)
        ids = task_ids if task_ids is not None else [t.id for t in self.search_tasks]
        jobs = []
        for tid in ids:
            for rep in range(repeats):
                jobs.append((st, self._tasks[tid], rep, self._mode(rep, st.variant.is_baseline, self._tasks[tid])))
        if st.variant.is_baseline and self.exp.mocking == "record_replay":
            await self._run_jobs([j for j in jobs if j[2] == 0], label or "baseline (record)")
            await self._run_jobs([j for j in jobs if j[2] != 0], label or "baseline")
        else:
            await self._run_jobs(jobs, label or st.variant.label)

    def _complete(self, removed: frozenset[str], repeats: int) -> bool:
        counts = self._repeats_by_task(Variant.of(removed))
        return all(counts.get(t.id, 0) >= repeats for t in self.search_tasks)

    def _compare(self, removed: frozenset[str]) -> Comparison:
        """Compare a variant with the full team on the search tasks (cached for the report)."""
        base = [t for t in self._trials(Variant.of()) if t.task_id in self._search_ids]
        var = [t for t in self._trials(Variant.of(removed)) if t.task_id in self._search_ids]
        seed = int(hashlib.sha256(f"{self.exp.seed}|{sorted(removed)}".encode()).hexdigest()[:8], 16)
        c = compare(base, var, self.constraints, self.exp.equivalence_margin, self._conf,
                    self.exp.bootstrap_resamples, seed, min_tasks=self.exp.min_tasks)
        self._comparisons[Variant.of(removed).id] = c
        return c

    def _compare_holdout(self, removed: frozenset[str]) -> Comparison:
        """One fixed test of a cut on the held-out tasks, at the audit-wide confidence."""
        held = {t.id for t in self.holdout_tasks}
        base = [t for t in self._trials(Variant.of()) if t.task_id in held]
        var = [t for t in self._trials(Variant.of(removed)) if t.task_id in held]
        seed = int(hashlib.sha256(f"{self.exp.seed}|holdout|{sorted(removed)}".encode()).hexdigest()[:8], 16)
        return compare(base, var, self.constraints, self.exp.equivalence_margin, self.exp.confidence,
                       self.exp.bootstrap_resamples, seed, min_tasks=min(self.exp.min_tasks, len(held)))

    async def _adaptive(self, sets: list[frozenset[str]]) -> dict[frozenset[str], Comparison]:
        """Compare variants and add repeats where verdicts are insufficient."""
        base_v = Variant.of()
        comps = {s: self._compare(s) for s in sets}
        while not self.budget_stopped and not self.cancel.cancelled:
            pending = [s for s, c in comps.items() if c.verdict is Verdict.INSUFFICIENT]
            if not pending:
                break
            base_counts = self._repeats_by_task(base_v)
            base_extra: set[str] = set()
            jobs: list[tuple[_VariantState, Task, int, Mode]] = []
            for s in pending:
                v = Variant.of(s)
                counts = self._repeats_by_task(v)
                var_trials = self._trials(v) + self._trials(base_v)
                variances = task_variance(var_trials)
                skipped = self._skipped.get(next(iter(s)), set()) if len(s) == 1 else set()
                candidates = [t.id for t in self.search_tasks
                              if counts.get(t.id, 0) < self.exp.max_repeats and t.id not in skipped]
                if not candidates:
                    continue
                candidates.sort(key=lambda k: variances.get(k, 0.0), reverse=True)
                chosen = candidates[: max(1, math.ceil(len(candidates) / 2))]
                st = self._state(s)
                for tid in chosen:
                    jobs.append((st, self._tasks[tid], counts.get(tid, 0), "replay"))
                    if base_counts.get(tid, 0) <= counts.get(tid, 0):
                        base_extra.add(tid)
            if not jobs:
                break
            bst = self._state(frozenset())
            base_jobs: list[tuple[_VariantState, Task, int, Mode]] = []
            for tid in sorted(base_extra):
                rep = base_counts.get(tid, 0)
                if rep < self.exp.max_repeats:
                    base_jobs.append((bst, self._tasks[tid], rep, self._mode(rep, True, self._tasks[tid])))
            await self._run_jobs(base_jobs + jobs, "adaptive repeats")
            comps = {s: self._compare(s) for s in sets}
        return comps

    def _early_looks(self) -> list[int]:
        n = len(self.search_tasks)
        return sorted({c for f in EARLY_LOOKS if EARLY_MIN_TASKS <= (c := math.ceil(f * n)) < n})

    async def _verified_skips(self, agent: str, task_ids: list[str], copy_reps: int | None) -> set[str]:
        """Tasks where removing ``agent`` cannot change the output, checked before it is trusted.

        A task qualifies when every full-team run on it recorded calls, none by ``agent``, and all
        gave the same output. The removal is then run on up to :data:`SKIP_CHECKS` such tasks; only
        if each output is identical to the full team's are the others skipped. With ``copy_reps``,
        the full team's first ``copy_reps`` trials are stored for the variant, so comparisons see an
        unchanged task.
        """
        by_task: dict[str, list[Trial]] = defaultdict(list)
        wanted = set(task_ids)
        for t in self._trials(Variant.of()):
            if t.task_id in wanted:
                by_task[t.task_id].append(t)

        def idle(trs: list[Trial]) -> bool:
            outs = {json.dumps(t.output, sort_keys=True, default=str) for t in trs}
            return bool(trs) and len(outs) == 1 and all(
                t.error is None and t.calls and agent not in {c.agent_id for c in t.calls}
                and not t.tools_by_agent.get(agent) for t in trs)

        eligible = [tid for tid in task_ids if idle(by_task.get(tid, []))]
        if len(eligible) <= SKIP_CHECKS:
            return set()
        check, rest = eligible[:SKIP_CHECKS], eligible[SKIP_CHECKS:]
        removed = frozenset({agent})
        st = self._state(removed)
        await self._run_jobs([(st, self._tasks[t], 0, "replay") for t in check], "checking skips")
        var = {t.task_id: t for t in self._trials(Variant.of(removed)) if t.repeat_index == 0}
        base0 = {t.task_id: t for t in self._trials(Variant.of()) if t.repeat_index == 0}
        for tid in check:
            v = var.get(tid)
            if v is None or v.error is not None or v.output != base0[tid].output:
                return set()
        if copy_reps is not None:
            vid = Variant.of(removed).id
            for tid in rest:
                for t in sorted(by_task[tid], key=lambda x: x.repeat_index)[:copy_reps]:
                    self.store.put_trial(self.config_hash,
                                         t.model_copy(update={"variant_id": vid, "copied_from_baseline": True}))
        return set(rest)

    async def _leave_one_out(self, singles: list[frozenset[str]], mn: int) -> None:
        """Run each agent's removal, skipping tasks it never ran on and stopping early toward keep.

        At each interim look an agent whose quality drop is clearly beyond the margin, at the
        stricter confidence of :data:`EARLY_STOP_ALPHA`, stops: more tasks could not make it safe to
        cut. No agent ever stops early toward safe to cut.
        """
        tasks = self.search_tasks
        ids = [t.id for t in tasks]
        n = len(tasks)
        for s in singles:
            agent = next(iter(s))
            self._skipped[agent] = await self._verified_skips(agent, ids, mn)
            self.runs_saved += len(self._skipped[agent]) * mn
        looks = self._early_looks()
        conf = 1.0 - 2.0 * EARLY_STOP_ALPHA / (max(1, len(looks)) * max(1, len(singles)))
        active, start = list(singles), 0
        for cp in [*looks, n]:
            jobs: list[tuple[_VariantState, Task, int, Mode]] = []
            for s in active:
                st = self._state(s)
                skip = self._skipped[next(iter(s))]
                jobs += [(st, t, rep, "replay") for t in tasks[start:cp] if t.id not in skip for rep in range(mn)]
            await self._run_jobs(jobs, "leave-one-out")
            start = cp
            if cp == n or self.budget_stopped or self.cancel.cancelled:
                break
            still = []
            for s in active:
                agent = next(iter(s))
                var = self._trials(Variant.of(s))
                done = {t.task_id for t in var}
                base = [t for t in self._trials(Variant.of()) if t.task_id in done]
                c = compare(base, var, self.constraints, self.exp.equivalence_margin, conf,
                            self.exp.bootstrap_resamples, self.exp.seed, outputs=False)
                if c.quality is not None and c.quality.high < -self.exp.equivalence_margin:
                    self._early[agent] = cp
                    left = [t for t in tasks[cp:] if t.id not in self._skipped[agent]]
                    self.runs_saved += len(left) * mn
                else:
                    still.append(s)
            active = still

    # ------------------------------------------------------------------ plan

    async def plan(self) -> Plan:
        """Count planned runs and estimate cost.

        When no baseline trial is stored yet, one baseline trial is run to measure cost;
        it is stored and reused by the real audit.
        """
        wf = self.discover()
        removable, not_rem = self._removable(wf)
        n = len(self.search_tasks)
        n_hold = len(self.holdout_tasks)
        mn, mx = self.exp.min_repeats, self.exp.max_repeats
        k = len(removable)
        combos = max(0, min(self.exp.max_combination_size, k) - 1) * k
        self._load_spend()
        if self._est_per_trial == 0 and self.tasks:
            self._semaphore = asyncio.Semaphore(1)
            st = self._state(frozenset())
            await self._run_one(st, self.tasks[0], 0, self._mode(0, True, self.tasks[0]))
            self._load_spend()
        cost = self._est_per_trial if self._est_per_trial > 0 else None
        dg = self.config.downgrade
        n_dg = 0 if dg is None else sum(1 for a in wf.agent_ids if dg.target_for(a) is not None)
        return Plan(
            downgrade_runs=n_dg * n * mn, max_downgrade_adaptive_runs=n_dg * n * (mx - mn),
            n_tasks=n, removable=removable, not_removable=not_rem,
            baseline_runs=n * mn, leave_one_out_runs=k * n * mn,
            max_adaptive_runs=(k + 1) * n * (mx - mn),
            max_combination_runs=0 if self.quick else combos * n * mx,
            max_validation_runs=0 if self.quick else 2 * (n_hold or n) * mx,
            max_early_saved_runs=k * (n - looks[0]) * mn if (looks := self._early_looks()) else 0,
            cost_per_run=cost, cached_runs=self.store.count_trials(self.config_hash),
            n_holdout=n_hold, holdout_needed=self.holdout_needed, n_total=len(self.tasks),
            per_agent_confidence=per_test_confidence(self.exp.confidence, k),
            margin=self.exp.equivalence_margin,
            detectable_drop=self._detectable(per_test_confidence(self.exp.confidence, k)),
        )

    def _noise(self) -> tuple[float | None, float | None, int]:
        """(spread of scores between repeats, share of tasks whose score changed, repeats) on the
        full team's search tasks; ``None`` before any task has two repeats."""
        by_task: dict[str, list[float]] = defaultdict(list)
        for t in self._trials(Variant.of()):
            if t.task_id in self._search_ids:
                by_task[t.task_id].append(t.quality)
        multi = [v for v in by_task.values() if len(v) > 1]
        if not multi:
            return None, None, 1
        sd = math.sqrt(float(np.mean([np.var(v, ddof=1) for v in multi])))
        changed = sum(1 for v in multi if max(v) - min(v) > 1e-9) / len(multi)
        return sd, changed, min(len(v) for v in multi)

    def _detectable(self, confidence: float) -> float:
        sd, _, reps = self._noise()
        return detectable_drop(len(self.search_tasks), confidence, sd, reps)

    def _removable(self, wf: Workflow) -> tuple[list[str], dict[str, list[str]]]:
        removable: list[str] = []
        not_rem: dict[str, list[str]] = {}
        for a in wf.agent_ids:
            reasons = self.removal_reasons(frozenset({a}))
            if reasons:
                not_rem[a] = reasons
            else:
                removable.append(a)
        return removable, not_rem

    # ------------------------------------------------------------------ run

    async def run(self) -> AuditResult:
        """Run the audit and return the result (partial when the budget stops it)."""
        started = datetime.now(UTC)
        if not self.resume:
            self.store.delete_trials(self.config_hash)
        self._semaphore = asyncio.Semaphore(self.exp.concurrency)
        self._load_spend()
        wf = self.discover()
        mn = self.exp.min_repeats

        # 1. Baseline
        await self._ensure(frozenset(), mn, label="baseline")
        self._mark_side_effects()
        wf = self.discover()
        removable, not_rem = self._removable(wf)
        base_trials = self._trials(Variant.of())
        self.baseline_failed = bool(base_trials) and (
            sum(t.error is not None for t in base_trials) / len(base_trials) > BASELINE_FAILURE_LIMIT)
        broken = None if self.baseline_failed else self._scoring_problem(base_trials)
        if broken:
            self.baseline_failed = True
            self.stop_reason = "the full team's outputs could not be scored"
            self.warnings.append(broken + " Prune stopped without testing any agent: with no quality signal, "
                                 "every agent would look safe to cut.")

        # 2. Leave-one-out (skipped when the team itself does not work). Agents that
        # never ran in the baseline are reported as such, not tested.
        self._never_ran = set() if self.baseline_failed else set(self._unused(removable, base_trials))
        self._never_ran |= set(self.trace_idle) & set(removable)
        singles = [frozenset({a}) for a in removable if a not in self._never_ran]
        self._agents_tested = len(singles)
        self._conf = per_test_confidence(self.exp.confidence, len(singles))
        if not self.baseline_failed:
            await self._leave_one_out(singles, mn)

        # 3. Adaptive repeats
        baseline_ok = self._complete(frozenset(), mn) and not self.baseline_failed
        comps: dict[frozenset[str], Comparison] = {}
        if baseline_ok:
            comps = await self._adaptive(singles)

        findings = self._findings(wf, removable, not_rem, comps, baseline_ok)

        # 4-6. Overlap, combinations, validation
        overlapping: list[tuple[str, str]] = []
        tested: list[CutSet] = []
        recommended = CutSet(removed=frozenset(), note="nothing can be cut")
        if self.baseline_failed:
            recommended = CutSet(removed=frozenset(), note=f"not tested: {self.stop_reason}")
        alternatives: list[CutSet] = []
        if baseline_ok and not self.quick:
            cuttable = [f for f in findings if f.verdict.is_cuttable]
            overlapping = self._overlaps(cuttable, wf)
            cut, tested = await self._greedy(cuttable, overlapping)
            recommended = await self._validate(cut)
            tested = [self._refresh(c) for c in tested]
            findings = self._revalidated(wf, removable, not_rem, comps, baseline_ok, findings)
            alternatives = [c for c in tested if c.verdict is not None and c.verdict.is_cuttable
                            and c.removed != recommended.removed]
        elif baseline_ok and self.quick:
            cuttable = [f for f in findings if f.verdict.is_cuttable]
            alternatives = [self._cutset(frozenset({f.agent_id})) for f in cuttable]

        # 7. Cheaper models, one agent at a time (the ``downgrade`` section)
        downgrades: list[DowngradeFinding] = []
        if baseline_ok and self.config.downgrade is not None:
            downgrades = await self._downgrades(wf, recommended)

        if self.budget_stopped:
            self.warnings.append(
                f"budget of ${self.budget:.2f} reached: unfinished variants are marked insufficient")
        result = self._result(wf, findings, recommended, alternatives, tested, overlapping, started)
        return result.model_copy(update={"downgrades": downgrades}) if downgrades else result

    # ------------------------------------------------------------------ cheaper models

    def _baseline_models(self) -> dict[str, list[str]]:
        """Models each agent called in the baseline."""
        seen: dict[str, set[str]] = defaultdict(set)
        for t in self._trials(Variant.of()):
            for c in t.calls:
                seen[c.agent_id].add(c.model)
        return {a: sorted(m) for a, m in seen.items()}

    @staticmethod
    def _same_model(used: str, wanted: str) -> bool:
        """True when a recorded model name is ``wanted`` (allowing provider prefixes and dated versions)."""
        u = used.lower().rsplit("/", 1)[-1]
        w = wanted.lower().rsplit("/", 1)[-1]
        return u == w or u.startswith(w + "-") or w.startswith(u + "-")

    def _price(self, model: str) -> float | None:
        """Cost of a million input and a million output tokens on ``model``."""
        assert self.pricer is not None
        return self.pricer.cost(model, 1_000_000, 1_000_000)

    def _downgrade_plan(
        self, wf: Workflow, recommended: CutSet
    ) -> tuple[list[tuple[str, str]], list[DowngradeFinding]]:
        """Agents to try on a cheaper model, and findings for those that cannot be tried."""
        cfg = self.config.downgrade
        assert cfg is not None
        used = self._baseline_models()
        unknown = set(cfg.agents) - set(wf.agent_ids)
        if unknown:
            self.warnings.append(f"downgrade.agents not found in workflow: {', '.join(sorted(unknown))}")
        todo: list[tuple[str, str]] = []
        skipped: list[DowngradeFinding] = []
        for a in wf.agent_ids:
            target = cfg.target_for(a)
            if target is None or a in recommended.removed or a in self._never_ran:
                continue
            models = used.get(a, [])
            if not models:
                if cfg.agents:
                    skipped.append(DowngradeFinding(
                        agent_id=a, to_model=target, verdict=DowngradeVerdict.NOT_APPLIED,
                        reason="made no model call in the baseline, so there is no model to switch"))
                continue
            if all(self._same_model(m, target) for m in models):
                skipped.append(DowngradeFinding(
                    agent_id=a, to_model=target, from_models=models, verdict=DowngradeVerdict.NOT_CHEAPER,
                    reason=f"already uses {target}"))
                continue
            new = self._price(target)
            old = [p for p in (self._price(m) for m in models) if p is not None]
            if new is not None and old and new >= max(old):
                skipped.append(DowngradeFinding(
                    agent_id=a, to_model=target, from_models=models, verdict=DowngradeVerdict.NOT_CHEAPER,
                    reason=f"{target} costs as much as or more than {', '.join(models)}"))
                continue
            if new is None:
                self.warnings.append(f"no price known for {target}: add it under pricing.overrides to see "
                                     "the saving from a downgrade")
            todo.append((a, target))
        return todo, skipped

    async def _downgrades(self, wf: Workflow, recommended: CutSet) -> list[DowngradeFinding]:
        """Run each agent on its cheaper model with the rest of the team unchanged, and compare."""
        todo, skipped = self._downgrade_plan(wf, recommended)
        used = self._baseline_models()
        keys = [frozenset({swap_key(a, m)}) for a, m in todo]
        jobs: list[tuple[_VariantState, Task, int, Mode]] = []
        for k in keys:
            st = self._state(k)
            for t in self.search_tasks:
                for rep in range(self.exp.min_repeats):
                    jobs.append((st, t, rep, "replay"))
        await self._run_jobs(jobs, "cheaper models")
        comps = await self._adaptive(keys) if keys and not self.cancel.cancelled else {}
        out: list[DowngradeFinding] = []
        for (a, target), k in zip(todo, keys, strict=True):
            trials = self._trials(Variant.of(k))
            base: dict[str, Any] = dict(agent_id=a, to_model=target, from_models=used.get(a, []),
                        audit_cost_usd=sum(t.cost_usd for t in trials if not t.copied_from_baseline))
            mine = [c for t in trials for c in t.calls if c.agent_id == a]
            c = comps.get(k)
            if not trials or c is None:
                out.append(DowngradeFinding(**base, verdict=DowngradeVerdict.INSUFFICIENT,
                                            reason="budget" if self.budget_stopped else "no trials"))
                continue
            failed = [t.error for t in trials if t.error is not None]
            if len(failed) == len(trials):
                common = Counter(e[:240] for e in failed).most_common(1)[0][0]
                out.append(DowngradeFinding(
                    **base, verdict=DowngradeVerdict.NOT_APPLIED, n_tasks=c.n_tasks, n_trials=c.n_trials,
                    reason=f"every run with this agent on {target} failed, so nothing was compared. "
                           f"Most common error: {common}. Check the model name, that your key can use it, "
                           "and that it accepts the settings your code sends (some newer models reject "
                           "temperature or max_tokens)"))
                continue
            if not any(self._same_model(x.model, target) for x in mine):
                got = sorted({x.model for x in mine})
                out.append(DowngradeFinding(
                    **base, verdict=DowngradeVerdict.NOT_APPLIED, n_tasks=c.n_tasks, n_trials=c.n_trials,
                    reason=(f"its calls still used {', '.join(got)}" if got
                            else "it made no model call in these runs")
                    + f": Prune could not switch this agent to {target}. Set the model in your code "
                      "and audit again, or use a supported client (see docs/configuration.md)"))
                continue
            if c.verdict.is_cuttable:
                verdict, reason = DowngradeVerdict.SAFE, None
            elif c.verdict is Verdict.KEEP:
                verdict = DowngradeVerdict.KEEP
                reason = ("breaks constraints: " + ", ".join(c.breaches)) if c.breaches else "quality drops"
            else:
                verdict = DowngradeVerdict.INSUFFICIENT
                reason = "budget" if self.budget_stopped else self._insufficient_reason(c)
            out.append(DowngradeFinding(
                **base, verdict=verdict, reason=reason, quality_delta=c.quality, cost_delta=c.cost,
                constraint_breaches=c.breaches, n_tasks=c.n_tasks, n_trials=c.n_trials))
        return out + skipped

    def _mark_side_effects(self) -> None:
        side = set(self.config.workflow.side_effect_tools)
        if not side or self.workflow is None:
            return
        used: dict[str, set[str]] = defaultdict(set)
        for t in self._trials(Variant.of()):
            for agent, tools in t.tools_by_agent.items():
                used[agent].update(tools)
        agents = [
            a.model_copy(update={"has_side_effects": a.has_side_effects or bool(used.get(a.id, set()) & side)})
            for a in self.workflow.agents
        ]
        self.workflow = self.workflow.model_copy(update={"agents": agents})

    def _insufficient_reason(self, c: Comparison) -> str:
        """Why a comparison is inconclusive: the quality interval, or a constraint not shown to hold."""
        too_few = getattr(c, "too_few", None)
        if too_few:
            return (f"{too_few}: Prune needs at least {c.min_tasks} tasks to call an agent safe to cut "
                    "(experiment.min_tasks)")
        unsure = [r.metric for r in c.constraints if not r.passed]
        if c.quality is not None and c.quality.low > -self.exp.equivalence_margin and unsure:
            return "quality holds, but not shown to stay within: " + ", ".join(unsure)
        return "confidence interval spans the margin"

    def _scoring_problem(self, base: list[Trial]) -> str | None:
        """Why the baseline cannot be scored: a scored field no output has, or zero quality everywhere."""
        ok = [t for t in base if t.error is None]
        if not ok:
            return None
        for s in self.config.scoring.quality:
            if s.field and all(get_field(t.output, s.field) is None for t in ok):
                sample = ok[0].output
                have = (", ".join(sorted(map(str, sample))) if isinstance(sample, dict)
                        else type(sample).__name__)
                return (f"Scorer '{s.name}' reads the field '{s.field}', which no output of the full team "
                        f"has (outputs have: {have}). Set scoring.quality[].field in prune.yaml to one of "
                        f"those, or remove it to score the whole output.")
        if all(t.quality == 0 for t in ok):
            sample = ok[0].output
            have = (f" (outputs have: {', '.join(sorted(map(str, sample)))})" if isinstance(sample, dict)
                    else "")
            return ("Every run of the full team scored 0 on quality, so no agent can be judged" + have + ". "
                    "Check scoring.quality in prune.yaml against a real output: run prune audit --dry-run "
                    "and look at the probe task's output.")
        return None

    @staticmethod
    def _baseline_failures(base: list[Trial], limit: float = 0.2, stopped: bool = False) -> str | None:
        """A warning when more than ``limit`` of baseline trials failed, naming the commonest error."""
        errors = [t.error for t in base if t.error is not None]
        if not base or len(errors) / len(base) <= limit:
            return None
        common, count = Counter(e[:160] for e in errors).most_common(1)[0]
        effect = ("so Prune stopped without testing any agent. Fix the error and run the audit again"
                  if stopped else "so these verdicts are not meaningful")
        share = len(errors) / len(base)
        return f"{share:.0%} of baseline runs failed, {effect}. Most common error ({count}x): {common}"

    @staticmethod
    def _idle_agents(findings: list[AgentFinding], base: list[Trial]) -> list[str]:
        """Removable agents that made no model call in any baseline trial.

        Empty when the adapter recorded no calls at all, so workflows without
        per-agent tracking get no false alarm.
        """
        called = {c.agent_id for t in base for c in t.calls}
        if not called:
            return []
        return [f.agent_id for f in findings
                if f.verdict not in (Verdict.NOT_REMOVABLE, Verdict.NEVER_RAN) and f.agent_id not in called]

    def _cost_share(self) -> dict[str, float]:
        per_agent: dict[str, float] = defaultdict(float)
        trials = self._trials(Variant.of())
        use_cost = all(t.cost_known for t in trials) and sum(t.cost_usd for t in trials) > 0
        for t in trials:
            for c in t.calls:
                per_agent[c.agent_id] += (c.cost_usd or 0.0) if use_cost else (c.tokens_in + c.tokens_out)
        total = sum(per_agent.values())
        return {k: v / total for k, v in sorted(per_agent.items())} if total > 0 else {}

    def _findings(self, wf: Workflow, removable: list[str], not_rem: dict[str, list[str]],
                  comps: dict[frozenset[str], Comparison], baseline_ok: bool) -> list[AgentFinding]:
        share = self._cost_share()
        out: list[AgentFinding] = []
        for a in wf.agent_ids:
            if a in not_rem:
                out.append(AgentFinding(agent_id=a, verdict=Verdict.NOT_REMOVABLE, reason="; ".join(not_rem[a]),
                                        cost_share=share.get(a, 0.0)))
                continue
            if a in self._never_ran:
                n = len(self._trials(Variant.of()))
                idle_reason = self.trace_idle.get(a) or (
                    f"made no model or tool call in {n} baseline runs, so removing it was not tested. "
                    "It costs nothing today; check the team actually routes work to it")
                out.append(AgentFinding(agent_id=a, verdict=Verdict.NEVER_RAN, cost_share=share.get(a, 0.0),
                                        reason=idle_reason))
                continue
            s = frozenset({a})
            c = comps.get(s)
            st = self._variants.get(Variant.of(s).id)
            short = (not baseline_ok) or (st is not None and st.budget_short) or not self._complete(
                s, self.exp.min_repeats)
            if c is None or (short and self.budget_stopped):
                out.append(AgentFinding(
                    agent_id=a, verdict=Verdict.INSUFFICIENT,
                    reason=f"not tested: {self.stop_reason}" if self.baseline_failed
                    else "budget" if self.budget_stopped else "no trials", cost_share=share.get(a, 0.0),
                    quality_delta=c.quality if c else None, n_tasks=c.n_tasks if c else 0,
                    n_trials=c.n_trials if c else 0))
                continue
            reason = None
            if c.verdict is Verdict.INSUFFICIENT:
                reason = "budget" if self.budget_stopped else self._insufficient_reason(c)
            elif c.verdict is Verdict.KEEP and c.breaches:
                reason = "breaks constraints: " + ", ".join(c.breaches)
            out.append(AgentFinding(
                agent_id=a, verdict=c.verdict, reason=reason, quality_delta=c.quality, cost_delta=c.cost,
                token_delta=c.tokens, latency_delta=c.latency, constraint_results=c.constraints,
                constraint_breaches=c.breaches, n_tasks=c.n_tasks, n_trials=c.n_trials,
                cost_share=share.get(a, 0.0), fixture_miss_rate=c.fixture_miss_rate,
                low_confidence=c.low_confidence, worst_tasks=self._with_inputs(c),
                audit_cost_usd=sum(t.cost_usd for t in self._trials(Variant.of(s)) if not t.copied_from_baseline),
                quality_without=self._quality_without(c),
            ))
        return out

    def _quality_without(self, c: Comparison) -> float | None:
        """Full-team quality plus the change, both on the tasks the variant was compared on."""
        by_task: dict[str, list[float]] = {}
        for t in self._trials(Variant.of()):
            by_task.setdefault(t.task_id, []).append(t.quality)
        vals = [sum(by_task[tid]) / len(by_task[tid]) + d for tid, d in c.task_deltas.items() if by_task.get(tid)]
        return sum(vals) / len(vals) if vals else None

    @staticmethod
    def _unused(agents: list[str], base: list[Trial]) -> list[str]:
        """Agents with no model call and no tool call in any baseline trial.

        Empty when the adapter recorded no calls at all, so workflows without
        per-agent tracking are never reported as idle.
        """
        called = {c.agent_id for t in base for c in t.calls}
        if not called:
            return []
        tooled = {a for t in base for a, tools in t.tools_by_agent.items() if tools}
        return [a for a in agents if a not in called and a not in tooled]

    def _revalidated(self, wf: Workflow, removable: list[str], not_rem: dict[str, list[str]],
                     comps: dict[frozenset[str], Comparison], baseline_ok: bool,
                     findings: list[AgentFinding]) -> list[AgentFinding]:
        """Per-agent findings recomputed with the repeats final validation added.

        Validation adds baseline and variant repeats, so an agent that looked safe to cut
        can fail it. Without this the report would keep the stale verdict.
        """
        before = {f.agent_id: f.verdict for f in findings}
        out = self._findings(wf, removable, not_rem, {s: self._compare(s) for s in comps}, baseline_ok)
        note = "looked safe to cut with fewer repeats, but not after final validation"
        return [f.model_copy(update={"reason": "; ".join(filter(None, [f.reason, note]))})
                if before[f.agent_id].is_cuttable and not f.verdict.is_cuttable else f for f in out]

    def _with_inputs(self, c: Comparison) -> list[Any]:
        return [w.model_copy(update={"input": self._tasks[w.task_id].input}) for w in c.worst_tasks]

    def _overlaps(self, cuttable: list[AgentFinding], wf: Workflow) -> list[tuple[str, str]]:
        pairs: list[tuple[str, str]] = []
        for i, fa in enumerate(cuttable):
            for fb in cuttable[i + 1:]:
                ra, rb = normalise_role(wf.agent(fa.agent_id).role), normalise_role(wf.agent(fb.agent_id).role)
                ca = self._comparisons.get(Variant.of({fa.agent_id}).id)
                cb = self._comparisons.get(Variant.of({fb.agent_id}).id)
                corr = correlation(ca.task_deltas, cb.task_deltas) if ca and cb else None
                if (ra and ra == rb) or (corr is not None and corr > 0.5):
                    pairs.append((fa.agent_id, fb.agent_id))
        return pairs

    def _cutset(self, removed: frozenset[str], validated: bool = False, note: str | None = None) -> CutSet:
        c = self._comparisons.get(Variant.of(removed).id) or self._compare(removed)
        return CutSet(
            removed=removed, quality_delta=c.quality,
            cost_saving_pct=-(c.cost.point) if c.cost is not None else 0.0,
            token_saving_pct=-(c.tokens.point) if c.tokens is not None else 0.0,
            latency_saving_pct=-(c.latency.point) if c.latency is not None else 0.0,
            passes_constraints=all(r.passed for r in c.constraints),
            validated=validated, verdict=c.verdict, note=note, n_tasks=c.n_tasks, n_trials=c.n_trials,
        )

    def _refresh(self, cs: CutSet) -> CutSet:
        """Recompute a tested combination with every trial gathered so far.

        Validation adds repeats, so a combination that looked safe during the search
        can fail later. Without this the report would show the stale verdict.
        """
        if not cs.removed or not self._trials(Variant.of(cs.removed)):
            return cs
        self._compare(cs.removed)  # refreshes the cached comparison _cutset reads
        note = cs.note
        if cs.removed in self._failed_validation:
            note = "; ".join(filter(None, [note, "failed final validation with more repeats"]))
        return self._cutset(cs.removed, validated=cs.validated, note=note)

    async def _evaluate(self, removed: frozenset[str]) -> Comparison:
        if self.budget_stopped:
            return self._compare(removed)
        await self._ensure(removed, self.exp.min_repeats, label=Variant.of(removed).label)
        comps = await self._adaptive([removed])
        return comps[removed]

    async def _greedy(self, cuttable: list[AgentFinding],
                      overlapping: list[tuple[str, str]]) -> tuple[list[str], list[CutSet]]:
        """Greedy combination search."""
        def saving(f: AgentFinding) -> float:
            ci = f.cost_delta if f.cost_delta is not None else f.token_delta
            return -ci.point if ci is not None else 0.0

        order = sorted(cuttable, key=saving, reverse=True)
        partners: dict[str, set[str]] = defaultdict(set)
        for a, b in overlapping:
            partners[a].add(b)
            partners[b].add(a)
        cut: list[str] = []
        tested: list[CutSet] = []
        for f in order:
            if len(cut) >= self.exp.max_combination_size or self.budget_stopped:
                break
            cand = frozenset([*cut, f.agent_id])
            if self.removal_reasons(cand):
                tested.append(CutSet(removed=cand, note="invalid removal: " + "; ".join(self.removal_reasons(cand))))
                continue
            ok = True
            for p in sorted(partners[f.agent_id] & set(cut)):
                pair = frozenset({p, f.agent_id})
                if pair == cand:
                    continue
                pc = await self._evaluate(pair)
                tested.append(self._cutset(pair, note="overlapping pair tested together"))
                if not pc.verdict.is_cuttable:
                    ok = False
            if not ok:
                continue
            c = await self._evaluate(cand) if len(cand) > 1 else self._comparisons[Variant.of(cand).id]
            if len(cand) > 1:
                tested.append(self._cutset(cand))
            if c.verdict.is_cuttable:
                cut.append(f.agent_id)
        return cut, tested

    async def _validate(self, cut: list[str]) -> CutSet:
        """Final check of the recommended cut.

        With held-out tasks: one fixed test, at ``max_repeats``, of the cut and a fresh baseline
        on tasks the search never saw. A pass recommends the cut and a clear failure recommends
        nothing. When the held-out tasks cannot decide, or there are too few tasks to hold any
        out (:func:`~prune_core.stats.holdout_size`): the search tasks again at ``max_repeats``,
        dropping the last agent added until a cut passes.
        """
        if not cut:
            return CutSet(removed=frozenset(), validated=False, note=self._nothing_note())
        if self.holdout_tasks:
            held, undecided = await self._validate_holdout(frozenset(cut))
            if not undecided:
                return held
            note = ("checked with more runs on the search tasks; the held-out check had too few tasks "
                    "to decide")
        else:
            note = (f"not validated on held-out tasks (a {self.exp.equivalence_margin * 100:g}-point margin "
                    f"needs about {self.holdout_needed} held out; you have {len(self.tasks)} tasks)")
        return await self._validate_search(list(cut), note)

    async def _validate_search(self, cut: list[str], unheld: str) -> CutSet:
        mx = self.exp.max_repeats
        while cut:
            removed = frozenset(cut)
            await self._ensure(frozenset(), mx, label="validation (baseline)")
            await self._ensure(removed, mx, label="validation")
            if self.budget_stopped:
                return self._cutset(removed, validated=False, note="not validated: budget reached")
            c = self._compare(removed)
            if c.verdict.is_cuttable:
                return self._cutset(removed, validated=True, note=unheld)
            self._failed_validation.add(removed)
            cut.pop()
        return CutSet(removed=frozenset(), validated=False, note=self._nothing_note())

    def _nothing_note(self) -> str:
        failed = sorted({a for r in self._failed_validation for a in r})
        if not failed:
            return "nothing can be cut"
        if len(failed) == 1:
            return f"{failed[0]} looked safe to cut on its own, but removing it failed the final check"
        names = ", ".join(failed[:-1]) + f" and {failed[-1]}"
        return f"{names} each looked safe to cut, but removing them together failed the final check"

    async def _validate_holdout(self, removed: frozenset[str]) -> tuple[CutSet, bool]:
        """The held-out test; the flag is True when the held-out tasks could not decide."""
        ids = [t.id for t in self.holdout_tasks]
        mx = self.exp.max_repeats
        await self._ensure(frozenset(), mx, ids, label="held-out check (baseline)")
        await self._ensure(removed, mx, ids, label="held-out check")
        search = self._comparisons.get(Variant.of(removed).id) or self._compare(removed)
        if self.budget_stopped:
            return CutSet(removed=frozenset(), note="not validated: budget reached before the held-out check",
                          search_quality_delta=search.quality), False
        c = self._compare_holdout(removed)
        names = ", ".join(sorted(removed))
        if c.verdict is Verdict.INSUFFICIENT and not c.breaches:
            return CutSet(removed=frozenset()), True
        if c.verdict.is_cuttable:
            return CutSet(
                removed=removed, quality_delta=c.quality,
                cost_saving_pct=-(c.cost.point) if c.cost is not None else 0.0,
                token_saving_pct=-(c.tokens.point) if c.tokens is not None else 0.0,
                latency_saving_pct=-(c.latency.point) if c.latency is not None else 0.0,
                passes_constraints=all(r.passed for r in c.constraints), validated=True, verdict=c.verdict,
                holdout=True, n_tasks=c.n_tasks, n_trials=c.n_trials, search_quality_delta=search.quality,
                note=f"checked on {c.n_tasks} held-out tasks the search never used"), False
        self._failed_validation.add(removed)
        why = "breaks constraints: " + ", ".join(c.breaches) if c.breaches else "quality dropped"
        return CutSet(removed=frozenset(), validated=False, holdout=True, n_tasks=c.n_tasks, n_trials=c.n_trials,
                      quality_delta=c.quality, search_quality_delta=search.quality,
                      note=f"nothing recommended: removing {names} looked safe on the {search.n_tasks} search "
                           f"tasks but failed on {c.n_tasks} held-out tasks ({why})"), False

    # ------------------------------------------------------------------ result

    def _result(self, wf: Workflow, findings: list[AgentFinding], recommended: CutSet,
                alternatives: list[CutSet], tested: list[CutSet], overlapping: list[tuple[str, str]],
                started: datetime) -> AuditResult:
        base = self._trials(Variant.of())
        task_q: dict[str, list[float]] = defaultdict(list)
        task_c: dict[str, list[float]] = defaultdict(list)
        task_t: dict[str, list[float]] = defaultdict(list)
        for t in base:
            task_q[t.task_id].append(t.quality)
            task_c[t.task_id].append(t.cost_usd)
            task_t[t.task_id].append(t.tokens)
        lat = [t.latency_ms for t in base]
        cost_known = all(t.cost_known for t in base)
        summary = BaselineSummary(
            quality_mean=float(np.mean([np.mean(v) for v in task_q.values()])) if task_q else 0.0,
            cost_per_task=float(np.mean([np.mean(v) for v in task_c.values()])) if task_c else 0.0,
            tokens_per_task=float(np.mean([np.mean(v) for v in task_t.values()])) if task_t else 0.0,
            latency_mean_ms=float(np.mean(lat)) if lat else 0.0,
            latency_p95_ms=float(np.percentile(lat, 95)) if lat else 0.0,
            failure_rate=float(np.mean([t.error is not None for t in base])) if base else 0.0,
            n_tasks=len(task_q), n_trials=len(base), cost_known=cost_known, cost_share=self._cost_share(),
        )
        warnings = list(self.warnings)
        failed = self._baseline_failures(base, stopped=self.baseline_failed)
        if failed:
            warnings.append(failed)
        idle = self._idle_agents(findings, base)
        if idle:
            warnings.append(
                f"never made a model call in the baseline: {', '.join(idle)}. Their verdicts only reflect how "
                "removing them rewires the team; check the workflow (or the model) actually routes work to them")
        if not cost_known:
            warnings.append("some models have no known price: savings are shown as token savings")
        miss_rates = {}
        for st in self._variants.values():
            trials = self._trials(st.variant)
            if trials:
                rate = sum(t.fixture_miss for t in trials) / len(trials)
                miss_rates[st.variant.label] = rate
                if rate > 0.10:
                    warnings.append(f"{st.variant.label}: {rate:.0%} of trials had tool calls with no fixture "
                                    "(verdicts are low confidence)")
        agreement = None
        if self.judge is not None:
            agreement = load_calibration(self.calibration_path())
            if agreement is None:
                warnings.append("LLM judge not calibrated: run `prune calibrate` and check its disagreements "
                                "before trusting verdicts that rest on the judge")
            elif agreement < 0.8:
                warnings.append(f"low judge agreement: {agreement:.0%} (under 80%)")
            judge_model = self.config.scoring.judge.model
            agent_models = {c.model for t in base for c in t.calls}
            if judge_model and any(self._same_model(m, judge_model) for m in agent_models):
                warnings.append(f"the judge ({judge_model}) is the same model as one of your agents, so it may "
                                "favour that agent's style of answer. Use a different judge model if you can")
        sd, noisy_share, _ = self._noise()
        if noisy_share is not None and noisy_share > NOISY_TASK_LIMIT:
            warnings.append(f"your scorer or agents are noisy: {noisy_share:.0%} of tasks scored differently "
                            "between repeats of the full team, so verdicts need more runs (raise "
                            "experiment.max_repeats)")
        accuracy = Accuracy(
            n_search_tasks=len(self.search_tasks), n_holdout_tasks=len(self.holdout_tasks),
            holdout_needed=self.holdout_needed,
            agents_tested=self._agents_tested, confidence=self.exp.confidence, per_agent_confidence=self._conf,
            margin=self.exp.equivalence_margin, min_tasks=self.exp.min_tasks,
            detectable_drop=self._detectable(self._conf) if self.search_tasks else None,
            noisy_task_share=noisy_share)
        all_trials = self.store.trials(self.config_hash)
        spend = sum(t.cost_usd for t in all_trials if not t.copied_from_baseline)
        used_models = {c.model for t in all_trials for c in t.calls}
        judge_fake = self.judge is None or self.config.scoring.judge.provider == "fake" \
            or bool(os.environ.get("PRUNE_FAKE_JUDGE"))
        simulated = bool(used_models) and used_models <= {FAKE_MODEL} and judge_fake
        findings = [f.model_copy(update={"stopped_early_after": self._early.get(f.agent_id),
                                         "unchanged_tasks": len(self._skipped.get(f.agent_id, ()))})
                    for f in findings]
        return AuditResult(
            runs_saved=self.runs_saved,
            workflow=wf,
            config_hash=self.config_hash,
            baseline=summary,
            findings=findings,
            recommended=recommended,
            alternatives=alternatives,
            combinations_tested=tested,
            overlapping_pairs=overlapping,
            spend_usd=spend + (self.judge.spend_usd if self.judge else 0.0),
            judge_spend_usd=self.judge.spend_usd if self.judge else 0.0,
            simulated=simulated,
            started_at=started,
            finished_at=datetime.now(UTC),
            prune_version=__version__,
            settings={
                **self.exp.model_dump(mode="json"),
                "budget_usd": self.budget,
                "quick": self.quick,
                "n_tasks": len(self.tasks),
                "adapter": self.config.workflow.adapter,
                "scorers": [s.name for s in self.config.scoring.quality],
                "constraints": [c.model_dump(mode="json") for c in self.constraints],
                "pricing_last_updated": self.pricer.last_updated if self.pricer else "unknown",
            },
            warnings=warnings,
            stopped_by_budget=self.budget_stopped,
            baseline_failed=self.baseline_failed,
            judge_agreement=agreement,
            fixture_miss_rates=miss_rates,
            accuracy=accuracy,
        )

    def calibration_path(self) -> Path:
        """Where ``prune calibrate`` stores its result."""
        return self.config.resolve(self.config.output.dir) / "calibration.json"


def _jsonable(value: Any) -> Any:
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        if hasattr(value, "model_dump"):
            try:
                return value.model_dump(mode="json")
            except Exception:  # noqa: BLE001
                pass
        return str(value)
