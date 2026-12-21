"""``prune screen``: leave-one-out without expected answers or a scorer.

The full team runs ``repeats`` times on every input. Its first answer is the reference; the other
runs measure how often the team agrees with itself (the agreement floor). The team without each
agent runs ``variant_repeats`` times per input, and each run is compared with the reference.

Per input, ``agreement without the agent - agreement of the full team with itself`` is the change.
An agent shows **no change** when the lower end of the confidence interval of the mean change is
above ``-margin`` and no input changed consistently: every run without the agent differed while
every repeat of the full team matched. It **changes answers** when the upper end is below
``-margin``, the same bar the audit uses to keep an agent.

This only shows whether answers change. It never shows that they improve, and it cannot tell
whether the full team was right, so a screen never writes a lock file or says "safe to cut".
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from prune_core import __version__
from prune_core.config import PruneConfig
from prune_core.cost import Pricer
from prune_core.engine import BASELINE_FAILURE_LIMIT, Audit, Progress, _VariantState
from prune_core.mocking import Mode
from prune_core.models import (
    ScreenFinding,
    ScreenResult,
    ScreenVerdict,
    Task,
    Trial,
    Variant,
)
from prune_core.scoring.equivalence import LIMITS, Equivalence, EquivalenceJudge, EquivalenceScorer
from prune_core.stats import holdout_needed, quality_delta_ci, too_few_tasks
from prune_core.store import Store

Compare = Callable[[Any, Any, Any], Equivalence]


def screen_decision(deltas: list[float], margin: float, confidence: float, consistent: bool,
                    min_inputs: int, resamples: int = 10_000, seed: int = 0) -> tuple[ScreenVerdict, Any]:
    """The verdict for one agent from its per-input changes in agreement."""
    if not deltas:
        return ScreenVerdict.UNCLEAR, None
    iv = quality_delta_ci(deltas, confidence, resamples, seed)
    if iv.high < -margin:
        return ScreenVerdict.CHANGES_ANSWERS, iv
    if too_few_tasks(len(deltas), min_inputs):
        return ScreenVerdict.UNCLEAR, iv
    if iv.low > -margin and not consistent:
        return ScreenVerdict.NO_CHANGE_SEEN, iv
    return ScreenVerdict.UNCLEAR, iv


def screen_next_steps(result: ScreenResult, margin: float, confidence: float) -> list[str]:
    """What to run next, in plain words."""
    steps: list[str] = []
    if result.stopped:
        return steps
    quiet = result.no_change
    names = ", ".join(f.agent_id for f in quiet)
    n = result.n_inputs
    need = holdout_needed(0.05, confidence)
    if quiet:
        word = "agent shows" if len(quiet) == 1 else "agents show"
        steps.append(f"{len(quiet)} {word} no change on {n} inputs ({names}). This is not a verdict that "
                     "they are safe to cut: confirm with `prune audit`, which also writes a lock file.")
    else:
        steps.append(f"No agent showed no change on {n} inputs.")
    steps.append(f"You have {n} inputs; an audit that confirms a 5-point margin needs about {need}. "
                 "Run `prune promote` to turn these inputs and the full team's answers into draft audit "
                 "tasks, then fix any wrong answers before auditing.")
    return steps


@dataclass
class Screen:
    """Runs a no-label screen for one workflow."""

    config: PruneConfig
    adapter: Any
    target: Any
    tasks: list[Task]
    store: Store
    pricer: Pricer | None = None
    progress: Progress | None = None
    budget_usd: float | None = None
    trace_idle: dict[str, str] = field(default_factory=dict)
    """Agents traces show never running; reported as never ran and not tested."""
    input_source: str = "tasks"
    resume: bool = False
    judge: EquivalenceJudge | None = None

    def __post_init__(self) -> None:
        cfg = self.config.model_copy(deep=True)
        cfg.scoring.mode = "equivalence"
        self.config = cfg
        self.sc = cfg.screen
        self.audit = Audit(cfg, self.adapter, self.target, self.tasks, self.store, pricer=self.pricer,
                           progress=self.progress, budget_usd=self.budget_usd, trace_idle=dict(self.trace_idle))
        if self.judge is None and cfg.scoring.equivalence.judge:
            self.judge = EquivalenceJudge(cfg.scoring.judge, cache=self.store, pricer=self.audit.pricer,
                                          seed=cfg.experiment.seed)
        self.rules: dict[str, int] = {}
        self._ids = [t.id for t in self.tasks]

    # ------------------------------------------------------------------ helpers

    def _by_task(self, removed: frozenset[str]) -> dict[str, dict[int, Trial]]:
        out: dict[str, dict[int, Trial]] = {}
        for t in self.audit._trials(Variant.of(removed)):
            out.setdefault(t.task_id, {})[t.repeat_index] = t
        return out

    def _compare_all(self, scorer: EquivalenceScorer,
                     pairs: list[tuple[Any, Any, Any]]) -> list[Equivalence]:
        """Compare many ``(reference, output, request)`` pairs, the judge calls in parallel."""
        def one(p: tuple[Any, Any, Any]) -> Equivalence:
            return scorer.compare(*p)

        workers = max(1, self.config.experiment.concurrency)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(one, pairs))
        for r in results:
            self.rules[r.rule] = self.rules.get(r.rule, 0) + 1
        return results

    def _agreements(self, scorer: EquivalenceScorer, refs: dict[str, Trial],
                    runs: dict[str, dict[int, Trial]], reps: range) -> dict[str, list[float]]:
        """Per input, 1/0 for each run in ``reps`` matching the reference (a failed run is 0)."""
        pairs: list[tuple[Any, Any, Any]] = []
        keys: list[tuple[str, int]] = []
        out: dict[str, list[float]] = {tid: [] for tid in refs}
        for tid, ref in refs.items():
            for r in reps:
                t = runs.get(tid, {}).get(r)
                if t is None:
                    continue
                if t.error is not None:
                    out[tid].append(0.0)
                    continue
                pairs.append((ref.output, t.output, self.audit._tasks[tid].input))
                keys.append((tid, r))
        for (tid, _), eq in zip(keys, self._compare_all(scorer, pairs), strict=True):
            out[tid].append(1.0 if eq.same else 0.0)
        return out

    async def estimate(self) -> tuple[int, float | None]:
        """``(planned runs, cost per run)``. Runs one full-team trial to measure cost when none is
        stored; it is kept and reused by :meth:`run` when ``resume`` is set."""
        a = self.audit
        wf = a.discover()
        removable, _ = a._removable(wf)
        k = len([x for x in removable if x not in self.trace_idle])
        n = len(self.tasks)
        a._load_spend()
        if a._est_per_trial == 0 and self.tasks:
            a._semaphore = asyncio.Semaphore(1)
            await a._run_one(a._state(frozenset()), self.tasks[0], 0, a._mode(0, True, self.tasks[0]))
        cost = a._est_per_trial if a._est_per_trial > 0 else None
        return n * self.sc.repeats + k * n * self.sc.variant_repeats, cost

    def reference_outputs(self) -> list[dict[str, Any]]:
        """Each input with the full team's first answer, for ``prune promote``."""
        runs = self._by_task(frozenset())
        out = []
        for t in self.tasks:
            first = runs.get(t.id, {}).get(0)
            if first is not None and first.error is None:
                out.append({"id": t.id, "input": t.input, "output": first.output})
        return out

    # ------------------------------------------------------------------ run

    async def run(self) -> ScreenResult:
        """Run the screen and return the result."""
        started = datetime.now(UTC)
        a = self.audit
        if not self.resume:
            self.store.delete_trials(a.config_hash)
        a._semaphore = asyncio.Semaphore(self.config.experiment.concurrency)
        a._load_spend()
        wf = a.discover()
        sc = self.sc
        conf = self.config.experiment.confidence

        await a._ensure(frozenset(), sc.repeats, self._ids, label="full team")
        a._mark_side_effects()
        wf = a.discover()
        removable, not_rem = a._removable(wf)
        base = a._trials(Variant.of())
        names = sorted({x for ag in wf.agents for x in (ag.id, ag.name) if x})
        scorer = EquivalenceScorer(self.config.scoring.equivalence, agent_names=names, judge=self.judge)

        def finish(findings: list[ScreenFinding], floor: float | None, stopped: str | None,
                   warnings: list[str]) -> ScreenResult:
            spend = a._spent_trials + (self.judge.spend_usd if self.judge else 0.0)
            res = ScreenResult(
                prune_version=__version__, workflow=wf.name, input_source=self.input_source,
                started_at=started, finished_at=datetime.now(UTC), n_inputs=len(self.tasks),
                repeats=sc.repeats, variant_repeats=sc.variant_repeats, margin=sc.margin, confidence=conf,
                agreement_floor=floor, findings=findings, stopped=stopped, warnings=warnings, limits=LIMITS,
                runs=a.runs_executed, spend_usd=round(spend, 6),
                judge_calls=self.judge.calls if self.judge else 0, rules=dict(self.rules),
            )
            return res.model_copy(update={"next_steps": screen_next_steps(res, sc.margin, conf)})

        warnings: list[str] = []
        if a.budget_stopped:
            return finish([], None, f"the budget of ${a.budget:.2f} ran out during the full team's runs", warnings)
        failed = sum(t.error is not None for t in base)
        if base and failed / len(base) > BASELINE_FAILURE_LIMIT:
            return finish([], None, f"{failed} of {len(base)} runs of the full team failed", warnings)

        base_runs = self._by_task(frozenset())
        refs = {tid: r[0] for tid, r in base_runs.items() if 0 in r and r[0].error is None}
        dropped = len(self._ids) - len(refs)
        if dropped:
            warnings.append(f"{dropped} inputs were left out because the full team's first run on them failed.")
        floor_runs = self._agreements(scorer, refs, base_runs, range(1, sc.repeats))
        floor_t = {tid: sum(v) / len(v) for tid, v in floor_runs.items() if v}
        floor = sum(floor_t.values()) / len(floor_t) if floor_t else None
        if floor is not None and floor < sc.min_agreement:
            return finish([], floor, (
                f"the full team agrees with itself on only {floor:.0%} of inputs, so comparing answers "
                "cannot tell a removed agent from chance. Lower the temperature, compare one field of the "
                "output (scoring.equivalence.field), or use `prune audit` with a scorer."), warnings)

        never = set(a._unused(removable, base)) | (set(self.trace_idle) & set(removable))
        singles = [ag for ag in removable if ag not in never]
        skipped: dict[str, set[str]] = {}
        for ag in singles:
            skipped[ag] = await a._verified_skips(ag, list(refs), None)
        jobs: list[tuple[_VariantState, Task, int, Mode]] = []
        for ag in singles:
            st = a._state(frozenset({ag}))
            for tid in refs:
                if tid in skipped[ag]:
                    continue
                for rep in range(sc.variant_repeats):
                    jobs.append((st, a._tasks[tid], rep, "replay"))
        await a._run_jobs(jobs, "without each agent")
        if a.budget_stopped:
            warnings.append(f"the budget of ${a.budget:.2f} ran out: agents not fully run are marked unclear")

        share = a._cost_share()
        findings: list[ScreenFinding] = []
        for ag in wf.agent_ids:
            if ag in not_rem:
                findings.append(ScreenFinding(agent_id=ag, verdict=ScreenVerdict.NOT_REMOVABLE,
                                              reasons=not_rem[ag], cost_share=share.get(ag)))
                continue
            if ag in never:
                why = self.trace_idle.get(ag, "made no model or tool call in any run of the full team")
                findings.append(ScreenFinding(agent_id=ag, verdict=ScreenVerdict.NEVER_RAN, reasons=[why],
                                              cost_share=share.get(ag)))
                continue
            runs = self._by_task(frozenset({ag}))
            var = self._agreements(scorer, refs, runs, range(sc.variant_repeats))
            deltas: list[float] = []
            changed: list[str] = []
            agree: list[float] = []
            for tid, f in floor_t.items():
                v = [f] * sc.variant_repeats if tid in skipped.get(ag, ()) else (var.get(tid) or [])
                if len(v) < sc.variant_repeats:
                    continue
                mean_v = sum(v) / len(v)
                agree.append(mean_v)
                deltas.append(mean_v - f)
                if f == 1.0 and mean_v == 0.0:
                    changed.append(tid)
            verdict, iv = screen_decision(deltas, sc.margin, conf, bool(changed), sc.min_inputs,
                                          self.config.experiment.bootstrap_resamples, self.config.experiment.seed)
            reasons: list[str] = []
            if len(deltas) < len(floor_t):
                reasons.append(f"ran on {len(deltas)} of {len(floor_t)} inputs")
            if (msg := too_few_tasks(len(deltas), sc.min_inputs)) and verdict is ScreenVerdict.UNCLEAR:
                reasons.append(msg.replace("tasks", "inputs"))
            if skipped.get(ag):
                reasons.append(f"{len(skipped[ag])} inputs counted as unchanged without running: it never ran on "
                               "them in the full team (checked on 3 inputs first)")
            if changed:
                reasons.append(f"changed the answer every time on {len(changed)} input(s) where the full team "
                               "was consistent")
            used = [floor_t[t] for t in floor_t if t in var and len(var[t]) >= sc.variant_repeats]
            findings.append(ScreenFinding(
                agent_id=ag, verdict=verdict, agreement=sum(agree) / len(agree) if agree else None,
                floor=sum(used) / len(used) if used else None, delta=iv, n_inputs=len(deltas),
                changed_inputs=changed[:10], cost_share=share.get(ag), reasons=reasons,
                runs=sum(len(r) for r in runs.values()),
            ))
        return finish(findings, floor, None, warnings)
