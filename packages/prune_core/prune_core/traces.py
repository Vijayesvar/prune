"""Find agents that never run, from exported traces alone.

The expected agents come from the team definition (the adapter's ``discover``), never from the
traces: the runtime is the thing that may be wrong. Each trace is one top-level run; for every
expected agent Prune counts the runs where it was called, errored or returned nothing, its share
of the run's tokens, and handoffs that targeted it without it running.

No model or network calls are made: this only reads a file.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from prune_core import __version__
from prune_core.datasets import DatasetError
from prune_core.datasets.importers import _attrs, _maybe_json, _read, _sid, _spans

TRACES_SCHEMA_VERSION = "1"
TRACES_SCHEMA_ID = "https://raw.githubusercontent.com/Vijayesvar/prune/main/schemas/traces.v1.json"
DEFAULT_MIN_RUNS = 20
RARE_SHARE = 0.05
"""Called in fewer than this share of runs: ``rare``."""
PROBLEM_SHARE = 0.20
"""More than this share of an agent's calls errored (``errors``) or returned nothing (``empty``)."""
HANDOFF_PREFIXES = ("transfer_to_", "handoff_to_")
GOTO_KEYS = ("langgraph_goto", "goto", "command_goto")
NO_CHARGE = "No model calls, nothing charged."


class TraceStatus(StrEnum):
    DEAD = "dead"
    RARE = "rare"
    ERRORS = "errors"
    EMPTY = "empty"
    OK = "ok"
    UNKNOWN = "unknown"


STATUS_LABEL = {
    TraceStatus.DEAD: "dead",
    TraceStatus.RARE: "rarely called",
    TraceStatus.ERRORS: "errors",
    TraceStatus.EMPTY: "returns nothing",
    TraceStatus.OK: "ok",
    TraceStatus.UNKNOWN: "not enough traces",
}


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class TraceAgentStat(_Frozen):
    """One expected agent across all runs in the trace file."""

    agent_id: str
    status: TraceStatus
    runs_called: int
    runs_errored: int
    """Runs where it was called and errored."""
    runs_empty: int
    """Runs where it was called, did not error, and returned nothing."""
    runs_routed_not_run: int
    """Runs where a handoff targeted it but it never ran."""
    token_share: float | None = None
    """Its share of all tokens in the runs, when the traces carry token counts."""
    note: str = ""


class TraceReport(_Frozen):
    """Everything ``prune traces`` found. Serialised to ``traces.json``."""

    schema_version: str = TRACES_SCHEMA_VERSION
    workflow: str
    framework: str
    source: str
    file: str
    n_runs: int
    min_runs: int
    agents: list[TraceAgentStat]
    unmatched_names: list[str] = Field(default_factory=list)
    """Agent-like names in the traces that match no agent in the team definition."""
    has_tokens: bool = False
    created_at: datetime
    prune_version: str

    @property
    def dead(self) -> list[TraceAgentStat]:
        return [a for a in self.agents if a.status is TraceStatus.DEAD]


def traces_schema() -> dict[str, Any]:
    """JSON Schema of ``traces.json`` (published as ``schemas/traces.v1.json``)."""
    schema = TraceReport.model_json_schema(mode="serialization")
    schema["$id"] = TRACES_SCHEMA_ID
    return schema


# ------------------------------------------------------------------ matching names to agents


def _norm(name: str) -> str:
    return re.sub(r"[\s\-.]+", "_", name.strip().lower())


@dataclass
class AgentMatcher:
    """Maps names seen in traces onto the team definition's agent ids."""

    agents: list[str]
    aliases: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._by_norm = {_norm(a): a for a in self.agents}
        self._aliases = {_norm(k): v for k, v in self.aliases.items()}

    def __call__(self, name: Any) -> str | None:
        if not isinstance(name, str) or not name:
            return None
        n = _norm(name)
        if n in self._aliases:
            return self._by_norm.get(_norm(self._aliases[n]))
        return self._by_norm.get(n)


# ------------------------------------------------------------------ one run, any format


@dataclass
class RunObs:
    """What one top-level run shows about each agent."""

    run_id: str
    called: set[str] = field(default_factory=set)
    errored: set[str] = field(default_factory=set)
    with_output: set[str] = field(default_factory=set)
    nonempty: set[str] = field(default_factory=set)
    routed: set[str] = field(default_factory=set)
    tokens: Counter[str] = field(default_factory=Counter)
    total_tokens: int = 0
    unmatched: set[str] = field(default_factory=set)

    def output(self, agent: str, value: Any) -> None:
        self.with_output.add(agent)
        if not _is_empty(value):
            self.nonempty.add(agent)

    @property
    def empty(self) -> set[str]:
        return {a for a in self.called if a in self.with_output and a not in self.nonempty and a not in self.errored}


def _is_empty(v: Any) -> bool:
    v = _maybe_json(v)
    if v is None:
        return True
    if isinstance(v, str):
        return not v.strip()
    if isinstance(v, dict):
        return all(_is_empty(x) for x in v.values())
    if isinstance(v, (list, tuple)):
        return all(_is_empty(x) for x in v)
    return False


def _handoff_target(name: Any) -> str | None:
    if isinstance(name, str):
        for p in HANDOFF_PREFIXES:
            if name.startswith(p):
                return name[len(p):]
    return None


def _owner(own: dict[Any, str | None], parent_of: dict[Any, Any], key: Any) -> str | None:
    """The agent a span or run belongs to: its own, or its nearest ancestor's."""
    seen = 0
    while key is not None and seen < 10_000:
        if own.get(key):
            return own[key]
        key = parent_of.get(key)
        seen += 1
    return None


def _int(v: Any) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


# ------------------------------------------------------------------ LangSmith


def _ls_metadata(run: dict[str, Any]) -> dict[str, Any]:
    extra = run.get("extra") or {}
    md = (extra.get("metadata") if isinstance(extra, dict) else None) or run.get("metadata") or {}
    return md if isinstance(md, dict) else {}


def _ls_tokens(run: dict[str, Any]) -> int:
    total = _int(run.get("total_tokens"))
    if total:
        return total
    total = _int(run.get("prompt_tokens")) + _int(run.get("completion_tokens"))
    if total:
        return total
    usage = ((run.get("outputs") or {}).get("llm_output") or {}).get("token_usage") \
        if isinstance(run.get("outputs"), dict) and isinstance((run.get("outputs") or {}).get("llm_output"), dict) \
        else None
    return _int((usage or {}).get("total_tokens")) if isinstance(usage, dict) else 0


def _ls_runs(data: Any) -> list[tuple[str, list[tuple[dict[str, Any], str | None]]]]:
    """(trace id, [(run, parent id)]) per top-level run, from nested or flat exports."""
    if isinstance(data, dict):
        data = data.get("runs") or data.get("examples") or [data]
    items = [d for d in data if isinstance(d, dict)]
    flat = any(d.get("parent_run_id") for d in items)
    out: list[tuple[str, list[tuple[dict[str, Any], str | None]]]] = []
    if flat:
        groups: dict[str, list[tuple[dict[str, Any], str | None]]] = defaultdict(list)
        for d in items:
            groups[str(d.get("trace_id") or d.get("id"))].append((d, d.get("parent_run_id")))
        return list(groups.items())
    for i, root in enumerate(items):
        nodes: list[tuple[dict[str, Any], str | None]] = []
        stack: list[tuple[dict[str, Any], str | None]] = [(root, None)]
        n = 0
        while stack:
            run, parent = stack.pop(0)
            rid = str(run.get("id") or f"_{i}_{n}")
            n += 1
            run = {**run, "id": rid}
            nodes.append((run, parent))
            stack.extend((c, rid) for c in run.get("child_runs") or [])
        out.append((str(root.get("trace_id") or root.get("id") or f"ls{i + 1}"), nodes))
    return out


def _parse_langsmith(data: Any, match: AgentMatcher) -> list[RunObs]:
    runs = []
    for trace_id, nodes in _ls_runs(data):
        obs = RunObs(trace_id)
        parent_ids = {str(r.get("id")): p for r, p in nodes}
        own: dict[str, str | None] = {}
        for r, _ in nodes:
            if r.get("run_type") in ("chain", "llm", "prompt", "agent"):
                md = _ls_metadata(r)
                own[str(r.get("id"))] = match(r.get("name")) or match(md.get("langgraph_node"))
            else:
                own[str(r.get("id"))] = None

        ctx = partial(_owner, own, parent_ids)
        for r, parent in nodes:
            rid = str(r.get("id"))
            agent = own.get(rid)
            md = _ls_metadata(r)
            if agent:
                obs.called.add(agent)
                if r.get("error"):
                    obs.errored.add(agent)
                if ctx(parent) != agent and "outputs" in r:
                    obs.output(agent, r.get("outputs"))
            elif r.get("name") and (r.get("run_type") == "agent" or md.get("langgraph_node") == r.get("name")):
                obs.unmatched.add(str(r.get("name")))  # a graph node or agent the definition doesn't list
            if r.get("run_type") == "llm":
                t = _ls_tokens(r)
                obs.total_tokens += t
                a = agent or ctx(parent)
                if a:
                    obs.tokens[a] += t
            if r.get("run_type") == "tool":
                target = match(_handoff_target(r.get("name")))
                if target:
                    obs.routed.add(target)
            for k in GOTO_KEYS:
                raw = md.get(k)
                gotos: list[Any] = raw if isinstance(raw, list) else [raw]
                for g in gotos:
                    target = match(g)
                    if target:
                        obs.routed.add(target)
        runs.append(obs)
    return runs


# ------------------------------------------------------------------ OpenTelemetry / OpenInference


def _otel_agent_name(span: dict[str, Any], a: dict[str, Any]) -> Any:
    name = a.get("gen_ai.agent.name") or a.get("agent.name")
    if name:
        return name
    if str(a.get("openinference.span.kind", "")).upper() == "AGENT":
        return span.get("name")
    return None


def _otel_error(span: dict[str, Any], a: dict[str, Any]) -> bool:
    status = span.get("status") or {}
    code = status.get("code", status.get("status_code")) if isinstance(status, dict) else status
    if str(code).upper() in ("2", "ERROR", "STATUS_CODE_ERROR"):
        return True
    return any(k.startswith("exception.") or k == "error.type" for k in a)


def _otel_tokens(a: dict[str, Any]) -> int:
    total = _int(a.get("llm.token_count.total")) or _int(a.get("gen_ai.usage.total_tokens"))
    if total:
        return total
    return (_int(a.get("gen_ai.usage.input_tokens")) + _int(a.get("gen_ai.usage.output_tokens"))
            or _int(a.get("gen_ai.usage.prompt_tokens")) + _int(a.get("gen_ai.usage.completion_tokens"))
            or _int(a.get("llm.token_count.prompt")) + _int(a.get("llm.token_count.completion")))


OUTPUT_KEYS = ("output.value", "gen_ai.completion", "gen_ai.output.messages")


def _parse_otel(data: Any, match: AgentMatcher) -> list[RunObs]:
    by_trace: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for s in _spans(data):
        by_trace[_sid(s, "trace_id", "traceId") or "trace"].append(s)
    runs = []
    for trace_id, group in by_trace.items():
        obs = RunObs(trace_id)
        sid = {id(s): _sid(s, "span_id", "spanId") for s in group}
        parent_of = {sid[id(s)]: _sid(s, "parent_id", "parentSpanId", "parent_span_id") for s in group}
        attrs = {sid[id(s)]: _attrs(s) for s in group}
        own: dict[str | None, str | None] = {}
        for s in group:
            name = _otel_agent_name(s, attrs[sid[id(s)]])
            own[sid[id(s)]] = match(name)
            if name and not own[sid[id(s)]]:
                obs.unmatched.add(str(name))

        ctx = partial(_owner, own, parent_of)
        token_spans = {k for k, a in attrs.items() if _otel_tokens(a)}
        has_token_child = {parent_of[k] for k in token_spans}
        for s in group:
            k = sid[id(s)]
            a = attrs[k]
            agent = own.get(k)
            if agent:
                obs.called.add(agent)
                if _otel_error(s, a):
                    obs.errored.add(agent)
                if ctx(parent_of.get(k)) != agent:
                    for key in OUTPUT_KEYS:
                        if key in a:
                            obs.output(agent, a[key])
                            break
            elif _otel_error(s, a):
                a_ctx = ctx(parent_of.get(k))
                if a_ctx:
                    obs.errored.add(a_ctx)
            if k in token_spans and k not in has_token_child:
                t = _otel_tokens(a)
                obs.total_tokens += t
                owner = agent or ctx(parent_of.get(k))
                if owner:
                    obs.tokens[owner] += t
            tool = a.get("gen_ai.tool.name") or a.get("tool.name") or s.get("name")
            target = match(_handoff_target(tool)) or match(a.get("handoff.to_agent") or a.get("to_agent"))
            if target:
                obs.routed.add(target)
        runs.append(obs)
    return runs


# ------------------------------------------------------------------ Opik


def _parse_opik(data: Any, match: AgentMatcher) -> list[RunObs]:
    if isinstance(data, dict):
        data = data.get("traces") or data.get("content") or data.get("spans") or [data]
    items = [d for d in data if isinstance(d, dict)]
    traces: list[tuple[str, list[dict[str, Any]]]] = []
    if items and all("spans" not in d and d.get("trace_id") for d in items):
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for d in items:
            groups[str(d["trace_id"])].append(d)
        traces = list(groups.items())
    else:
        traces = [(str(d.get("id") or f"opik{i + 1}"), list(d.get("spans") or [])) for i, d in enumerate(items)]
    runs = []
    for trace_id, spans in traces:
        obs = RunObs(trace_id)
        parent_of = {str(s.get("id")): (str(s["parent_span_id"]) if s.get("parent_span_id") else None)
                     for s in spans}
        own = {str(s.get("id")): (match(s.get("name")) if s.get("type") != "tool" else None) for s in spans}
        ctx = partial(_owner, own, parent_of)

        for s in spans:
            k = str(s.get("id"))
            agent = own.get(k)
            usage = s.get("usage") or {}
            t = _int(usage.get("total_tokens")) or (_int(usage.get("prompt_tokens"))
                                                     + _int(usage.get("completion_tokens")))
            if agent:
                obs.called.add(agent)
                if s.get("error_info"):
                    obs.errored.add(agent)
                if ctx(parent_of.get(str(s.get("id")))) != agent and "output" in s:
                    obs.output(agent, s.get("output"))
            elif s.get("type") == "general" and s.get("name") and s.get("parent_span_id"):
                obs.unmatched.add(str(s.get("name")))
            if t and s.get("type") == "llm":
                obs.total_tokens += t
                owner = agent or ctx(parent_of.get(str(s.get("id"))))
                if owner:
                    obs.tokens[owner] += t
            if s.get("type") == "tool":
                target = match(_handoff_target(s.get("name")))
                if target:
                    obs.routed.add(target)
        runs.append(obs)
    return runs


PARSERS: dict[str, Callable[[Any, AgentMatcher], list[RunObs]]] = {
    "langsmith": _parse_langsmith, "otel": _parse_otel, "opik": _parse_opik,
}


def read_runs(source: str, path: str | Path, match: AgentMatcher) -> list[RunObs]:
    """Parse a trace export into one :class:`RunObs` per top-level run."""
    if source not in PARSERS:
        raise DatasetError(f"unknown trace format {source!r} (use langsmith, otel or opik)")
    p = Path(path)
    if not p.exists():
        raise DatasetError(f"{p}: file not found")
    try:
        return PARSERS[source](_read(p), match)
    except DatasetError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        raise DatasetError(f"{p}: could not read it as a {source} export: {e}") from e


# ------------------------------------------------------------------ verdicts


def _status(n: int, min_runs: int, called: int, errored: int, empty: int) -> TraceStatus:
    if n < min_runs:
        return TraceStatus.UNKNOWN
    if called == 0:
        return TraceStatus.DEAD
    if called / n < RARE_SHARE:
        return TraceStatus.RARE
    if errored / called > PROBLEM_SHARE:
        return TraceStatus.ERRORS
    if empty / called > PROBLEM_SHARE:
        return TraceStatus.EMPTY
    return TraceStatus.OK


def summarise(runs: list[RunObs], agents: Iterable[str], *, workflow: str, framework: str, source: str,
              file: str, min_runs: int = DEFAULT_MIN_RUNS) -> TraceReport:
    """Per-agent counts and statuses for the expected ``agents`` across ``runs``."""
    n = len(runs)
    total_tokens = sum(r.total_tokens for r in runs)
    stats = []
    for a in agents:
        called = sum(a in r.called for r in runs)
        errored = sum(a in r.errored and a in r.called for r in runs)
        empty = sum(a in r.empty for r in runs)
        routed = sum(a in r.routed and a not in r.called for r in runs)
        status = _status(n, min_runs, called, errored, empty)
        share = (sum(r.tokens[a] for r in runs) / total_tokens) if total_tokens else None
        if status is TraceStatus.DEAD:
            note = (f"never routed: no call and no handoff to it in {n} runs" if routed == 0
                    else f"routed in {routed} of {n} runs but never ran")
        elif status is TraceStatus.UNKNOWN:
            note = f"only {n} runs; need {min_runs}"
        elif routed:
            note = f"routed but did not run in {routed} runs"
        else:
            note = ""
        stats.append(TraceAgentStat(agent_id=a, status=status, runs_called=called, runs_errored=errored,
                                    runs_empty=empty, runs_routed_not_run=routed, token_share=share, note=note))
    unmatched = sorted({u for r in runs for u in r.unmatched})[:20]
    return TraceReport(workflow=workflow, framework=framework, source=source, file=file, n_runs=n,
                       min_runs=min_runs, agents=stats, unmatched_names=unmatched, has_tokens=total_tokens > 0,
                       created_at=datetime.now(UTC), prune_version=__version__)


def dead_line(a: TraceAgentStat, n: int) -> str:
    """The sentence printed under the table for a dead agent."""
    how = ("Never routed: nothing sent work to it" if a.runs_routed_not_run == 0
           else f"Routed, never ran: a handoff targeted it in {a.runs_routed_not_run} runs, but it never ran")
    return (f"{a.agent_id} is in your team definition but made no call in {n} of {n} runs. {how}. "
            "Check the routing before deleting the agent.")


def render_traces_markdown(rep: TraceReport) -> str:
    """``traces.md``."""
    lines = [f"# Prune traces: {rep.workflow}", "",
             f"{rep.n_runs} runs from `{rep.file}` ({rep.source}), checked against the {len(rep.agents)} agents "
             f"in the team definition ({rep.framework}). {NO_CHARGE}", ""]
    if rep.n_runs < rep.min_runs:
        lines += [f"Only {rep.n_runs} runs: Prune needs at least {rep.min_runs} to call an agent dead or rare, "
                  "so every status is *not enough traces*.", ""]
    lines += ["| Agent | Status | Runs called | Errored | Returned nothing | Routed, never ran | Token share |",
              "|---|---|---|---|---|---|---|"]
    for a in rep.agents:
        share = "n/a" if a.token_share is None else f"{a.token_share:.0%}"
        lines.append(f"| `{a.agent_id}` | {STATUS_LABEL[a.status]} | {a.runs_called} / {rep.n_runs} | "
                     f"{a.runs_errored} | {a.runs_empty} | {a.runs_routed_not_run} | {share} |")
    if rep.dead:
        lines += ["", "## Dead agents", ""]
        lines += [f"- {dead_line(a, rep.n_runs)}" for a in rep.dead]
        lines += ["", "A dead agent is a routing or configuration finding, not a saving: it costs nothing "
                  "today. Fix the routing, or remove it if the team never needs it."]
    if rep.unmatched_names:
        lines += ["", "Names in the traces that match no agent (map them with `traces.agent_aliases` in "
                  "prune.yaml if they are agents): " + ", ".join(f"`{u}`" for u in rep.unmatched_names)]
    lines += ["", f"_prune {rep.prune_version} · {rep.created_at:%Y-%m-%d %H:%M} UTC_", ""]
    return "\n".join(lines)


def write_trace_outputs(rep: TraceReport, out_dir: Path) -> dict[str, Path]:
    """Write ``traces.json`` and ``traces.md`` into ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {"json": out_dir / "traces.json", "md": out_dir / "traces.md"}
    paths["json"].write_text(json.dumps(json.loads(rep.model_dump_json()), indent=2) + "\n", encoding="utf-8")
    paths["md"].write_text(render_traces_markdown(rep), encoding="utf-8")
    return paths
