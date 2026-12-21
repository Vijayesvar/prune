"""Loading and validating ``prune.yaml`` (spec section 6).

Validation errors are reported with the line number of the offending key.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from prune_core.models import Constraint


class ConfigError(Exception):
    """Raised when ``prune.yaml`` cannot be loaded. ``str()`` is user-facing."""

    def __init__(self, message: str, errors: list[str] | None = None) -> None:
        super().__init__(message)
        self.errors = errors or [message]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentSpec(_Strict):
    """An agent declared in prune.yaml (used by the generic python adapter)."""

    id: str
    name: str = ""
    role: str = ""
    model: str | None = None
    tools: list[str] = Field(default_factory=list)
    protected: bool = False


class WorkflowConfig(_Strict):
    """The ``workflow`` section."""

    adapter: Literal["langgraph", "crewai", "openai_agents", "python"] = "python"
    target: str
    name: str | None = None
    protected: list[str] = Field(default_factory=list)
    side_effect_tools: list[str] = Field(default_factory=list)
    allow_side_effect_removal: bool = False
    agents: list[AgentSpec] = Field(default_factory=list)
    edges: list[tuple[str, str]] | None = None
    entry: str | None = None
    timeout_s: float = 120.0
    variant: str | None = None
    """Optional ``package.module:factory``: called with the frozenset of removed agent ids, it returns
    the target without them. For teams whose routing Prune cannot rewire on its own, such as
    LangGraph supervisors that hand off through tools."""

    @field_validator("agents", mode="before")
    @classmethod
    def _agents_as_strings(cls, v: Any) -> Any:
        if isinstance(v, list):
            return [{"id": a} if isinstance(a, str) else a for a in v]
        return v

    @field_validator("target", "variant")
    @classmethod
    def _target_has_colon(cls, v: str | None) -> str | None:
        if v is not None and ":" not in v:
            raise ValueError("target and variant must look like 'package.module:factory'")
        return v


class DatasetConfig(_Strict):
    """The ``dataset`` section."""

    source: Literal["file", "langsmith", "otel", "opik"] = "file"
    path: str = "evals/tasks.jsonl"
    sample: int | None = Field(default=None, gt=0)


class ScorerConfig(BaseModel):
    """A quality scorer. Extra keys are passed to the scorer."""

    model_config = ConfigDict(extra="allow")

    name: str
    type: Literal[
        "exact", "contains", "regex", "json_match", "numeric", "python", "llm_judge", "reference_similarity"
    ]
    field: str | None = None
    weight: float = 1.0

    def options(self) -> dict[str, Any]:
        """Scorer-specific options (extra keys)."""
        return dict(self.model_extra or {})


class ConstraintConfig(BaseModel):
    """A hard limit. Built-in metrics need no ``type``; others define a scorer."""

    model_config = ConfigDict(extra="allow")

    metric: str
    rule: Literal["max_increase", "max_value", "min_value"] = "max_increase"
    threshold: float = 0.0
    type: (
        Literal["exact", "contains", "regex", "json_match", "numeric", "python", "llm_judge", "reference_similarity"]
        | None
    ) = None
    field: str | None = None

    @model_validator(mode="after")
    def _needs_type(self) -> ConstraintConfig:
        if self.metric not in BUILTIN_CONSTRAINT_METRICS and self.type is None:
            raise ValueError(
                f"constraint '{self.metric}' is not built in "
                f"({', '.join(sorted(BUILTIN_CONSTRAINT_METRICS))}); give it a scorer 'type'"
            )
        return self

    def to_constraint(self) -> Constraint:
        """The rule part of this constraint."""
        return Constraint(metric=self.metric, rule=self.rule, threshold=self.threshold)

    def as_scorer(self) -> ScorerConfig:
        """The scorer that produces this constraint's metric."""
        extra = dict(self.model_extra or {})
        return ScorerConfig(name=self.metric, type=self.type or "exact", field=self.field, **extra)


BUILTIN_CONSTRAINT_METRICS = frozenset({"failure_rate", "latency_p95"})


class JudgeConfig(_Strict):
    """Settings for LLM judges."""

    model: str = "gpt-4o-mini"
    provider: Literal["openai", "anthropic", "litellm", "fake"] = "openai"
    max_retries: int = 3


DEFAULT_IGNORE_FIELDS = ("run_id", "trace_id", "span_id", "metadata", "usage", "timestamp", "latency_ms")


class EquivalenceConfig(_Strict):
    """How ``scoring.mode: equivalence`` decides that two outputs say the same thing."""

    field: str | None = None
    """Dotted field of the output to compare; the whole output when unset."""
    numeric_tolerance: float = Field(default=0.0, ge=0)
    """Largest absolute difference between two numbers that still counts as equal."""
    ignore_fields: list[str] = Field(default_factory=lambda: list(DEFAULT_IGNORE_FIELDS))
    """Keys dropped (at any depth) before comparing, such as run ids and timings."""
    judge: bool = True
    """Ask the judge model when exact and structured comparison find a difference. Off: any
    difference counts as a change."""


class ScoringConfig(_Strict):
    """The ``scoring`` section."""

    mode: Literal["scorers", "equivalence"] = "scorers"
    """``scorers``: score outputs with ``quality``. ``equivalence``: no labels; compare each
    output with the full team's own output (``prune screen``)."""
    quality: list[ScorerConfig] = Field(default_factory=list)
    constraints: list[ConstraintConfig] = Field(default_factory=list)
    judge: JudgeConfig = Field(default_factory=JudgeConfig)
    equivalence: EquivalenceConfig = Field(default_factory=EquivalenceConfig)

    @model_validator(mode="after")
    def _has_quality(self) -> ScoringConfig:
        if self.mode == "scorers" and not self.quality:
            raise ValueError("at least one quality scorer is required (or set mode: equivalence)")
        names = [q.name for q in self.quality] + [c.metric for c in self.constraints]
        dupes = {n for n in names if names.count(n) > 1}
        if dupes:
            raise ValueError(f"duplicate metric names: {', '.join(sorted(dupes))}")
        return self


class ScreenConfig(_Strict):
    """The ``screen`` section: ``prune screen`` without labels."""

    margin: float = Field(default=0.10, gt=0, le=1)
    """A drop in agreement up to this much below the full team's own agreement counts as no change."""
    inputs: int = Field(default=30, ge=1)
    """Inputs sampled for a screen."""
    min_inputs: int = Field(default=20, ge=1)
    """No agent is reported as ``no change seen`` on fewer inputs than this."""
    repeats: int = Field(default=3, ge=2)
    """Runs of the full team per input; the first is the reference, the rest measure its own noise."""
    variant_repeats: int = Field(default=3, ge=1)
    """Runs per input of the team without each agent."""
    min_agreement: float = Field(default=0.5, gt=0, lt=1)
    """Below this agreement of the full team with itself, the screen stops: answers are too random."""


class ExperimentConfig(_Strict):
    """The ``experiment`` section."""

    equivalence_margin: float = Field(default=0.02, ge=0, le=1)
    confidence: float = Field(default=0.90, gt=0.5, lt=1)
    min_repeats: int = Field(default=2, ge=1)
    max_repeats: int = Field(default=5, ge=1)
    max_combination_size: int = Field(default=3, ge=1)
    concurrency: int = Field(default=8, ge=1)
    budget_usd: float = Field(default=25.0, gt=0)
    seed: int = 42
    bootstrap_resamples: int = Field(default=10_000, ge=100)
    min_tasks: int = Field(default=20, ge=1)
    """A variant compared on fewer tasks than this is never called safe to cut."""
    mocking: Literal["record_replay", "replay", "off"] = "record_replay"
    allow_live_reads: bool = False

    @model_validator(mode="after")
    def _repeats(self) -> ExperimentConfig:
        if self.max_repeats < self.min_repeats:
            raise ValueError("max_repeats must be >= min_repeats")
        return self


class PriceOverride(_Strict):
    """Per-model price override."""

    input_per_mtok: float = Field(ge=0)
    output_per_mtok: float = Field(ge=0)


class PricingConfig(_Strict):
    """The ``pricing`` section."""

    overrides: dict[str, PriceOverride] = Field(default_factory=dict)


class TracesConfig(_Strict):
    """The ``traces`` section, used by ``prune traces``.

    ``agent_aliases`` maps a name as it appears in your traces to the agent id in your code, for
    agents whose span or run name differs, e.g. ``{"Customer Triage": triage}``.
    """

    agent_aliases: dict[str, str] = Field(default_factory=dict)


class DowngradeConfig(_Strict):
    """The ``downgrade`` section: try each agent on a cheaper model.

    ``to`` is one model for every agent, or a map from agent id to model. ``agents`` limits the
    test to some agents; by default every agent that made a model call in the baseline is tried.
    Each agent is switched alone, with the rest of the team unchanged, and compared with the full
    team using the same statistics as a removal.
    """

    to: str | dict[str, str]
    agents: list[str] = Field(default_factory=list)

    def target_for(self, agent_id: str) -> str | None:
        """The model to try for ``agent_id``, or ``None`` when it is not part of the test."""
        if self.agents and agent_id not in self.agents:
            return None
        if isinstance(self.to, str):
            return self.to
        return self.to.get(agent_id)


OutputFormat = Literal["md", "html", "json"]


def _default_formats() -> list[OutputFormat]:
    return ["md", "html", "json"]


class OutputConfig(_Strict):
    """The ``output`` section."""

    dir: str = ".prune/"
    formats: list[OutputFormat] = Field(default_factory=_default_formats)
    share_examples: bool = False


class PruneConfig(_Strict):
    """The whole ``prune.yaml``."""

    version: Literal[1] = 1
    workflow: WorkflowConfig
    dataset: DatasetConfig = Field(default_factory=DatasetConfig)
    scoring: ScoringConfig
    experiment: ExperimentConfig = Field(default_factory=ExperimentConfig)
    pricing: PricingConfig = Field(default_factory=PricingConfig)
    output: OutputConfig = Field(default_factory=OutputConfig)
    downgrade: DowngradeConfig | None = None
    traces: TracesConfig = Field(default_factory=TracesConfig)
    screen: ScreenConfig = Field(default_factory=ScreenConfig)

    base_dir: Path = Field(default=Path("."), exclude=True)
    """Directory relative paths are resolved against (the config's folder)."""

    def resolve(self, path: str | Path) -> Path:
        """Resolve a path from the config relative to the config's folder."""
        p = Path(path)
        return p if p.is_absolute() else (self.base_dir / p)

    def constraints(self) -> list[Constraint]:
        """All constraint rules."""
        return [c.to_constraint() for c in self.scoring.constraints]

    def run_hash(self) -> str:
        """Hash of every setting that changes trial results.

        Budget, concurrency, repeat counts and output settings are excluded so that
        ``--resume`` keeps working when they change.
        """
        data = self.model_dump(
            mode="json",
            exclude={
                "base_dir": True,
                "output": True,
                "downgrade": True,
                "traces": True,
                "screen": True,
                "experiment": {"budget_usd", "concurrency", "min_repeats", "max_repeats",
                               "max_combination_size", "confidence", "equivalence_margin",
                               "bootstrap_resamples", "min_tasks"},
            },
        )
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:16]


def _node_line(root: yaml.Node | None, loc: tuple[int | str, ...]) -> int | None:
    """Find the 1-based line of the YAML node at ``loc``; falls back to the nearest parent."""
    node = root
    line = node.start_mark.line + 1 if node is not None else None
    for part in loc:
        if node is None:
            break
        nxt: yaml.Node | None = None
        if isinstance(node, yaml.MappingNode):
            for k, v in node.value:
                if isinstance(k, yaml.ScalarNode) and k.value == str(part):
                    nxt = v
                    line = k.start_mark.line + 1
                    break
        elif isinstance(node, yaml.SequenceNode) and isinstance(part, int) and part < len(node.value):
            nxt = node.value[part]
            line = nxt.start_mark.line + 1
        if nxt is None:
            break
        node = nxt
    return line


def parse_config(text: str, source: str = "prune.yaml", base_dir: Path | None = None) -> PruneConfig:
    """Parse and validate config text. Raises ``ConfigError`` with line numbers."""
    try:
        root = yaml.compose(text)
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f"{source}:{mark.line + 1}" if mark is not None else source
        raise ConfigError(f"{where}: invalid YAML: {getattr(e, 'problem', e)}") from e
    if not isinstance(data, dict):
        raise ConfigError(f"{source}:1: config must be a mapping of sections")
    try:
        cfg = PruneConfig.model_validate(data)
    except ValidationError as e:
        errors = []
        for err in e.errors():
            loc = tuple(p for p in err["loc"] if not (isinstance(p, str) and p.startswith("function-")))
            # Strip pydantic's union/literal tags from the location.
            loc = tuple(p for p in loc if not (isinstance(p, str) and ("[" in p or p in ("str", "dict"))))
            line = _node_line(root, loc)
            dotted = ".".join(str(p) for p in loc) or "(root)"
            msg = err["msg"]
            if err["type"] == "extra_forbidden":
                msg = "unknown key"
            errors.append(f"{source}:{line}: {dotted}: {msg}")
        raise ConfigError("invalid config:\n  " + "\n  ".join(errors), errors) from e
    return cfg.model_copy(update={"base_dir": base_dir or Path(".")})


def load_config(path: str | Path) -> PruneConfig:
    """Load ``prune.yaml`` from disk."""
    p = Path(path)
    if not p.exists():
        raise ConfigError(f"{p}: file not found (run `prune init` to create one)")
    return parse_config(p.read_text(encoding="utf-8"), source=str(p), base_dir=p.resolve().parent)


DEFAULT_CONFIG_TEMPLATE = """\
# Prune configuration. Docs: https://github.com/Vijayesvar/prune/blob/main/docs/configuration.md
version: 1

workflow:
  adapter: {adapter}          # langgraph | crewai | openai_agents | python
  target: "{target}"   # import path to a factory
  protected: []               # agents that are never removed
  side_effect_tools: []       # tools that are always mocked, e.g. [send_email, issue_refund]
{agents_block}
dataset:
  source: file                # file | langsmith | otel | opik
  path: evals/tasks.jsonl
  sample: 50                  # max tasks used, stratified by tag

scoring:
  quality:
    - name: correct
      type: contains          # exact | contains | regex | json_match | numeric | python | llm_judge
      field: {field}               # the part of your team's output to score; remove to score all of it
  constraints:
    - metric: failure_rate    # errors or timeouts
      rule: max_increase
      threshold: 0.02

experiment:
  equivalence_margin: 0.02    # quality drop treated as "no real change"
  confidence: 0.90
  min_repeats: 2
  max_repeats: 5
  max_combination_size: 3
  concurrency: 8
  budget_usd: 25.00           # hard stop
  seed: 42

pricing:
  overrides: {{}}               # "my-finetune": {{input_per_mtok: 1.0, output_per_mtok: 3.0}}

output:
  dir: .prune/
  formats: [md, html, json]
"""
