"""Core data models for Prune.

Every model is frozen except run-time accumulators. ``AuditResult`` is the
contract written to ``results.json``; its JSON Schema is published at
``schemas/results.v1.json``.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

END = "__end__"
"""Name of the implicit end node in a workflow graph."""

RESULTS_SCHEMA_VERSION = "1"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Verdict(StrEnum):
    """Outcome of removing an agent."""

    IMPROVES = "improves"
    SAFE_TO_CUT = "safe_to_cut"
    KEEP = "keep"
    INSUFFICIENT = "insufficient"
    NOT_REMOVABLE = "not_removable"
    NEVER_RAN = "never_ran"
    """Made no model or tool call in any baseline run, so removing it was not tested."""

    @property
    def is_cuttable(self) -> bool:
        """True for verdicts that allow the agent to be removed."""
        return self in (Verdict.IMPROVES, Verdict.SAFE_TO_CUT)

    @property
    def is_decisive(self) -> bool:
        """True when more repeats would not change the decision."""
        return self is not Verdict.INSUFFICIENT


class AgentNode(_Frozen):
    """One agent in a workflow graph."""

    id: str
    name: str = ""
    role: str = ""
    model: str | None = None
    has_side_effects: bool = False
    protected: bool = False
    tools: tuple[str, ...] = ()


class Workflow(_Frozen):
    """An agent team as a directed graph. ``END`` marks the end node."""

    name: str
    agents: list[AgentNode]
    edges: list[tuple[str, str]] = Field(default_factory=list)
    entry: str
    framework: str = "python"

    def agent(self, agent_id: str) -> AgentNode:
        """Return the agent with ``agent_id`` or raise ``KeyError``."""
        for a in self.agents:
            if a.id == agent_id:
                return a
        raise KeyError(agent_id)

    @property
    def agent_ids(self) -> list[str]:
        """Agent ids in declaration order."""
        return [a.id for a in self.agents]


class Task(_Frozen):
    """One test task."""

    id: str
    input: dict[str, Any] = Field(default_factory=dict)
    expected: Any = None
    tags: tuple[str, ...] = ()
    fixtures_id: str | None = None
    reference_output: Any = None
    """Recorded original output, used by ``reference_similarity`` for replayed traces."""
    expected_source: str | None = None
    """Where ``expected`` came from. ``full_team_draft``: the full team's own answer, written by
    ``prune promote`` and not yet checked by a person."""


def variant_id_for(removed: frozenset[str]) -> str:
    """Stable id for a set of removed agents."""
    raw = json.dumps(sorted(removed))
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


SWAP = "\u21d2"
"""Separator of a model-swap key, ``agent⇒model``. Keys without it name removed agents."""


def swap_key(agent_id: str, model: str) -> str:
    """The variant key for running ``agent_id`` on ``model`` instead of its own model."""
    return f"{agent_id}{SWAP}{model}"


def split_key(key: frozenset[str] | set[str] | list[str] | tuple[str, ...]) -> tuple[frozenset[str], dict[str, str]]:
    """Split a variant key into removed agents and model swaps (agent -> model)."""
    removed = frozenset(k for k in key if SWAP not in k)
    models = dict(k.split(SWAP, 1) for k in key if SWAP in k)
    return removed, models


class Variant(_Frozen):
    """A team with some agents removed, or some agents switched to another model."""

    id: str
    removed: frozenset[str]
    label: str
    models: dict[str, str] = Field(default_factory=dict)
    """Agents run on another model: agent id -> model."""

    @classmethod
    def of(cls, removed: frozenset[str] | set[str] | list[str] | tuple[str, ...] = ()) -> Variant:
        """Build a variant with a stable hashed id and a readable label.

        ``removed`` may also hold swap keys from :func:`swap_key`.
        """
        fs = frozenset(removed)
        gone, models = split_key(fs)
        parts = (["-" + "-".join(sorted(gone))] if gone else []) + [
            f"{a}\u2192{m}" for a, m in sorted(models.items())]
        label = " ".join(parts) if parts else "baseline"
        return cls(id=variant_id_for(fs), removed=gone, label=label, models=models)

    @property
    def is_baseline(self) -> bool:
        """True when nothing is removed or switched."""
        return not self.removed and not self.models


class LLMCall(_Frozen):
    """Usage of one model call, attributed to an agent."""

    agent_id: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float | None = 0.0
    latency_ms: float = 0.0


class Trial(_Frozen):
    """One run of one variant on one task."""

    variant_id: str
    task_id: str
    repeat_index: int
    output: Any = None
    scores: dict[str, float] = Field(default_factory=dict)
    weights: dict[str, float] = Field(default_factory=dict)
    constraint_flags: dict[str, bool] = Field(default_factory=dict)
    constraint_values: dict[str, float] = Field(default_factory=dict)
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    cost_known: bool = True
    latency_ms: float = 0.0
    error: str | None = None
    calls: list[LLMCall] = Field(default_factory=list)
    fixture_miss: bool = False
    tool_calls: int = 0
    fixture_misses: int = 0
    tools_by_agent: dict[str, list[str]] = Field(default_factory=dict)
    copied_from_baseline: bool = False
    """Not run: the removed agent never ran on this task in the full team, so the full team's
    trial stands in for it (see ``Audit._verified_skips``)."""

    @property
    def quality(self) -> float:
        """Weighted mean of quality scores (scorer ``weight``, default 1); 0 for failed trials."""
        if self.error is not None or not self.scores:
            return 0.0
        w = {k: self.weights.get(k, 1.0) for k in self.scores}
        total = sum(w.values())
        if total <= 0:
            return 0.0
        return sum(self.scores[k] * w[k] for k in self.scores) / total

    @property
    def tokens(self) -> int:
        """Total tokens used."""
        return self.tokens_in + self.tokens_out


class Metric(_Frozen):
    """A named measure."""

    name: str
    kind: Literal["quality", "constraint"] = "quality"
    higher_is_better: bool = True


class Constraint(_Frozen):
    """A hard limit that must hold whatever the cost saving."""

    metric: str
    rule: Literal["max_increase", "max_value", "min_value"] = "max_increase"
    threshold: float = 0.0


class Interval(_Frozen):
    """A point estimate with a confidence interval."""

    point: float
    low: float
    high: float


class ConstraintResult(_Frozen):
    """Outcome of one constraint for one variant."""

    metric: str
    rule: str
    threshold: float
    delta: Interval | None
    passed: bool
    clear_fail: bool
    """True when the CI is fully on the failing side of the threshold."""


class TaskImpact(_Frozen):
    """A task where a removal made quality worse."""

    task_id: str
    delta: float
    input: Any = None
    baseline_output: Any = None
    variant_output: Any = None


class AgentFinding(_Frozen):
    """The verdict and evidence for removing one agent."""

    agent_id: str
    verdict: Verdict
    reason: str | None = None
    quality_delta: Interval | None = None
    cost_delta: Interval | None = None
    """Change in cost per task, percent of baseline (negative = saving)."""
    token_delta: Interval | None = None
    """Change in tokens per task, percent of baseline."""
    latency_delta: Interval | None = None
    """Change in latency per task, percent of baseline."""
    constraint_results: list[ConstraintResult] = Field(default_factory=list)
    constraint_breaches: list[str] = Field(default_factory=list)
    n_tasks: int = 0
    n_trials: int = 0
    cost_share: float = 0.0
    """Share of baseline workflow cost (or tokens) spent by this agent, 0..1."""
    fixture_miss_rate: float = 0.0
    low_confidence: bool = False
    worst_tasks: list[TaskImpact] = Field(default_factory=list)
    audit_cost_usd: float = 0.0
    """What the audit spent running the team without this agent (workflow runs, not the judge)."""
    stopped_early_after: int | None = None
    """Tasks run before testing stopped because the agent clearly matters (``None``: not stopped)."""
    unchanged_tasks: int = 0
    """Tasks counted as unchanged without running: the agent never ran on them in the full team."""
    quality_without: float | None = None
    """Mean quality of the team without this agent, on the tasks it was tested on. When testing
    stopped early these are fewer than all tasks, so it is not the baseline plus the delta."""


class DowngradeVerdict(StrEnum):
    """Outcome of running one agent on a cheaper model."""

    SAFE = "safe_to_downgrade"
    """Quality holds (or improves) and constraints hold on the cheaper model."""
    KEEP = "keep_model"
    """Quality or a constraint got worse on the cheaper model."""
    INSUFFICIENT = "insufficient"
    NOT_APPLIED = "not_applied"
    """The agent's calls never used the cheaper model, so the switch could not be tested."""
    NOT_CHEAPER = "not_cheaper"
    """The model to try costs the same or more than the agent's own model."""


class DowngradeFinding(_Frozen):
    """The evidence for running one agent on a cheaper model."""

    agent_id: str
    to_model: str
    from_models: list[str] = Field(default_factory=list)
    """Models the agent used in the baseline."""
    verdict: DowngradeVerdict
    reason: str | None = None
    quality_delta: Interval | None = None
    cost_delta: Interval | None = None
    """Change in cost per task, percent of baseline (negative = saving)."""
    constraint_breaches: list[str] = Field(default_factory=list)
    n_tasks: int = 0
    n_trials: int = 0
    audit_cost_usd: float = 0.0


class CutSet(_Frozen):
    """A set of agents removed together and how that team performed."""

    removed: frozenset[str]
    quality_delta: Interval | None = None
    cost_saving_pct: float = 0.0
    token_saving_pct: float = 0.0
    latency_saving_pct: float = 0.0
    passes_constraints: bool = True
    validated: bool = False
    verdict: Verdict | None = None
    note: str | None = None
    holdout: bool = False
    """True when the final check ran on held-out tasks the search never saw."""
    n_tasks: int = 0
    n_trials: int = 0
    search_quality_delta: Interval | None = None
    """For a cut checked on held-out tasks: its quality change on the search tasks."""


class Accuracy(_Frozen):
    """How much evidence the audit had and how its error rate is controlled."""

    n_search_tasks: int
    n_holdout_tasks: int = 0
    """0 when there were too few tasks to hold any out."""
    holdout_needed: int | None = None
    """Held-out tasks the margin needs before a held-out check could pass."""
    agents_tested: int = 0
    confidence: float
    """Audit-wide confidence."""
    per_agent_confidence: float
    """Confidence of each agent's interval (Bonferroni over the agents tested)."""
    margin: float
    min_tasks: int
    detectable_drop: float | None = None
    """The smallest quality drop the search tasks can rule out (0.10 = 10 points)."""
    noisy_task_share: float | None = None
    """Share of tasks whose score changed between repeats of the full team."""


class BaselineSummary(_Frozen):
    """Quality, cost and speed of the full team."""

    quality_mean: float
    cost_per_task: float
    tokens_per_task: float
    latency_mean_ms: float
    latency_p95_ms: float
    failure_rate: float
    n_tasks: int
    n_trials: int
    cost_known: bool = True
    cost_share: dict[str, float] = Field(default_factory=dict)


class AuditResult(_Frozen):
    """Everything an audit found. Serialised to ``results.json``."""

    schema_version: str = RESULTS_SCHEMA_VERSION
    workflow: Workflow
    config_hash: str
    baseline: BaselineSummary
    findings: list[AgentFinding]
    recommended: CutSet
    alternatives: list[CutSet] = Field(default_factory=list)
    combinations_tested: list[CutSet] = Field(default_factory=list)
    overlapping_pairs: list[tuple[str, str]] = Field(default_factory=list)
    spend_usd: float = 0.0
    judge_spend_usd: float = 0.0
    simulated: bool = False
    """True when every model call went to Prune's fake provider, so nothing was charged."""
    started_at: datetime
    finished_at: datetime
    prune_version: str
    settings: dict[str, Any] = Field(default_factory=dict)
    runs_saved: int = 0
    """Runs not needed thanks to early stopping and to tasks where an agent never ran."""
    warnings: list[str] = Field(default_factory=list)
    stopped_by_budget: bool = False
    baseline_failed: bool = False
    judge_agreement: float | None = None
    fixture_miss_rates: dict[str, float] = Field(default_factory=dict)
    downgrades: list[DowngradeFinding] = Field(default_factory=list)
    accuracy: Accuracy | None = None
    """Agents tried on a cheaper model (the ``downgrade`` section), one at a time."""

    def finding(self, agent_id: str) -> AgentFinding:
        """Return the finding for ``agent_id`` or raise ``KeyError``."""
        for f in self.findings:
            if f.agent_id == agent_id:
                return f
        raise KeyError(agent_id)


SCREEN_SCHEMA_VERSION = "1"


class ScreenVerdict(StrEnum):
    """Outcome of removing an agent in ``prune screen``, which compares outputs without labels.

    These are weaker than audit verdicts on purpose: a screen never says an agent is safe to cut.
    """

    NO_CHANGE_SEEN = "no_change_seen"
    """Without the agent the team agrees with its own answers about as often as the full team
    agrees with itself."""
    CHANGES_ANSWERS = "changes_answers"
    """Without the agent the team gives different answers clearly more often."""
    UNCLEAR = "unclear"
    NOT_REMOVABLE = "not_removable"
    NEVER_RAN = "never_ran"

    @property
    def label(self) -> str:
        """The verdict as people read it."""
        return self.value.replace("_", " ")


class ScreenFinding(_Frozen):
    """What removing one agent did to the team's answers."""

    agent_id: str
    verdict: ScreenVerdict
    agreement: float | None = None
    """Share of the team's answers without this agent that match the full team's first answer."""
    floor: float | None = None
    """Share of the full team's repeat answers that match its first answer, on the same inputs."""
    delta: Interval | None = None
    """``agreement - floor`` per input, averaged, with its confidence interval."""
    n_inputs: int = 0
    changed_inputs: list[str] = Field(default_factory=list)
    """Inputs where every run without the agent differed while every repeat of the full team matched."""
    cost_share: float | None = None
    """This agent's share of the full team's spend (or tokens when prices are unknown)."""
    reasons: list[str] = Field(default_factory=list)
    runs: int = 0


class ScreenResult(_Frozen):
    """Written to ``screen.json`` by ``prune screen``. Never written to ``prune.lock.yaml``."""

    schema_version: str = SCREEN_SCHEMA_VERSION
    prune_version: str
    workflow: str
    input_source: str
    started_at: datetime
    finished_at: datetime
    n_inputs: int
    repeats: int
    variant_repeats: int
    margin: float
    confidence: float
    agreement_floor: float | None = None
    """Share of the full team's repeat answers that match its first answer, over all inputs."""
    findings: list[ScreenFinding] = Field(default_factory=list)
    stopped: str | None = None
    """Why the screen stopped before testing agents, when it did."""
    warnings: list[str] = Field(default_factory=list)
    limits: str = ""
    runs: int = 0
    spend_usd: float = 0.0
    judge_calls: int = 0
    rules: dict[str, int] = Field(default_factory=dict)
    """How many comparisons each equivalence rule decided (exact, structured, judge, no_judge)."""
    next_steps: list[str] = Field(default_factory=list)

    @property
    def no_change(self) -> list[ScreenFinding]:
        """Agents whose removal left the answers unchanged."""
        return [f for f in self.findings if f.verdict is ScreenVerdict.NO_CHANGE_SEEN]
