"""OpenAI Agents SDK adapter for Prune (spec 7.5). ``target`` returns the starting ``Agent``."""

from __future__ import annotations

import copy
import threading
import time
import uuid
from typing import Any

from agents import Agent, RunConfig, Runner, set_trace_processors, trace
from agents.handoffs import Handoff
from agents.tracing import TracingProcessor
from agents.tracing.span_data import AgentSpanData, GenerationSpanData, ResponseSpanData
from prune_core.adapters.base import RunContext, RunOutput, UsageCollector, default_validate_removal
from prune_core.config import WorkflowConfig
from prune_core.models import END, AgentNode, Task, Workflow

__all__ = ["OpenAIAgentsAdapter", "PruneTracingProcessor", "handoff_targets", "strip_handoffs"]


def _agent_of(h: Any) -> Agent[Any] | None:
    if isinstance(h, Agent):
        return h
    if isinstance(h, Handoff):
        ref = getattr(h, "_agent_ref", None)
        a = ref() if callable(ref) else ref
        return a if isinstance(a, Agent) else None
    return None


def _name(h: Any) -> str:
    if isinstance(h, Agent):
        return h.name
    return str(getattr(h, "agent_name", h))


def handoff_targets(agent: Agent[Any]) -> list[Agent[Any]]:
    """Agents reachable in one handoff."""
    return [a for a in (_agent_of(h) for h in agent.handoffs) if a is not None]


def _walk(start: Agent[Any]) -> list[Agent[Any]]:
    seen: dict[str, Agent[Any]] = {}
    stack = [start]
    while stack:
        a = stack.pop(0)
        if a.name in seen:
            continue
        seen[a.name] = a
        stack.extend(handoff_targets(a))
    return list(seen.values())


def with_model(current: Any, model: str) -> Any:
    """``current`` switched to ``model``: a string, or a copy of a model object that keeps its client."""
    if current is None or isinstance(current, str):
        return model
    try:
        c = copy.copy(current)
        c.model = model
    except Exception:  # noqa: BLE001 - an unknown model object: fall back to the name
        return model
    return c


def strip_handoffs(start: Agent[Any], removed: frozenset[str],
                   models: dict[str, str] | None = None) -> Agent[Any]:
    """Clone the agent graph without ``removed`` agents.

    Handoffs to a removed agent are replaced by that agent's own handoffs, so paths stay
    connected; an agent keeps every other handoff. If ``start`` is removed, its single
    successor becomes the start. Agents named in ``models`` are switched to that model.
    """
    clones: dict[str, Agent[Any]] = {}
    models = models or {}

    def resolve(h: Any, seen: frozenset[str]) -> list[Any]:
        a = _agent_of(h)
        name = _name(h)
        if name not in removed:
            return [h]
        if a is None or name in seen:
            return []
        out: list[Any] = []
        for nh in a.handoffs:
            out.extend(resolve(nh, seen | {name}))
        return out

    def clone(a: Agent[Any]) -> Agent[Any]:
        if a.name in clones:
            return clones[a.name]
        c = a.clone(model=with_model(a.model, models[a.name])) if a.name in models else a.clone()
        clones[a.name] = c
        new: list[Any] = []
        names: set[str] = set()
        for h in a.handoffs:
            for r in resolve(h, frozenset()):
                n = _name(r)
                if n in names or n == a.name:
                    continue
                names.add(n)
                target = _agent_of(r)
                if isinstance(r, Agent):
                    new.append(clone(r))
                elif target is not None and isinstance(r, Handoff):
                    from agents import handoff

                    new.append(handoff(clone(target)))
                else:
                    new.append(r)
        c.handoffs = new
        return c

    entry = start
    while entry.name in removed:
        nxt = handoff_targets(entry)
        if len(nxt) != 1:
            raise ValueError(f"{entry.name} is the entry agent and has no single successor")
        entry = nxt[0]
    return clone(entry)


class PruneTracingProcessor(TracingProcessor):
    """Records generation spans with the name of the agent that made them."""

    def __init__(self) -> None:
        self._collectors: dict[str, UsageCollector] = {}
        self._agent_spans: dict[str, str] = {}
        self._parents: dict[str, str | None] = {}
        self._lock = threading.Lock()

    def register(self, trace_id: str, collector: UsageCollector) -> None:
        with self._lock:
            self._collectors[trace_id] = collector

    def unregister(self, trace_id: str) -> None:
        with self._lock:
            self._collectors.pop(trace_id, None)

    def on_trace_start(self, trace: Any) -> None:
        pass

    def on_trace_end(self, trace: Any) -> None:
        pass

    def on_span_start(self, span: Any) -> None:
        with self._lock:
            self._parents[span.span_id] = span.parent_id
            if isinstance(span.span_data, AgentSpanData):
                self._agent_spans[span.span_id] = span.span_data.name

    def _agent_for(self, span_id: str | None) -> str:
        while span_id is not None:
            if span_id in self._agent_spans:
                return self._agent_spans[span_id]
            span_id = self._parents.get(span_id)
        return "unknown"

    def on_span_end(self, span: Any) -> None:
        data = span.span_data
        with self._lock:
            col = self._collectors.get(span.trace_id)
            agent = self._agent_for(span.parent_id)
        if col is None:
            return
        if isinstance(data, GenerationSpanData) and data.usage:
            u = data.usage
            col.record(str(data.model or "unknown"), int(u.get("input_tokens", u.get("prompt_tokens", 0))),
                       int(u.get("output_tokens", u.get("completion_tokens", 0))), agent_id=agent)
        elif isinstance(data, ResponseSpanData) and data.response is not None and data.response.usage:
            u = data.response.usage
            col.record(str(data.response.model), u.input_tokens, u.output_tokens, agent_id=agent)

    def shutdown(self) -> None:
        pass

    def force_flush(self) -> None:
        pass


_PROCESSOR: PruneTracingProcessor | None = None


def processor() -> PruneTracingProcessor:
    """The process-wide tracing processor (replaces the default exporter during audits)."""
    global _PROCESSOR
    if _PROCESSOR is None:
        _PROCESSOR = PruneTracingProcessor()
        set_trace_processors([_PROCESSOR])
    return _PROCESSOR


def _plain_output(value: Any) -> Any:
    if isinstance(value, str | int | float | bool) or value is None:
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return str(value)


class OpenAIAgentsAdapter:
    """Adapter for the OpenAI Agents SDK."""

    framework = "openai_agents"

    def __init__(self, config: WorkflowConfig) -> None:
        self.config = config

    def _start(self, target: Any) -> Agent[Any]:
        a = target() if callable(target) and not isinstance(target, Agent) else target
        if not isinstance(a, Agent):
            raise TypeError("the OpenAI Agents target must return the starting Agent")
        return a

    def discover(self, target: Any) -> Workflow:
        """Walk handoffs recursively."""
        start = self._start(target)
        side = set(self.config.side_effect_tools)
        nodes: list[AgentNode] = []
        edges: list[tuple[str, str]] = []
        for a in _walk(start):
            tools = tuple(getattr(t, "name", str(t)) for t in a.tools)
            model = a.model if isinstance(a.model, str) else getattr(a.model, "model", None)
            instr = a.instructions if isinstance(a.instructions, str) else ""
            nodes.append(AgentNode(id=a.name, name=a.name, role=a.handoff_description or instr[:120],
                                   model=model if isinstance(model, str) else None, tools=tools,
                                   has_side_effects=bool(side & set(tools)),
                                   protected=a.name in self.config.protected))
            targets = handoff_targets(a)
            for t in targets:
                edges.append((a.name, t.name))
            if not targets:
                edges.append((a.name, END))
        return Workflow(name=self.config.name or start.name, agents=nodes, edges=edges, entry=start.name,
                        framework=self.framework)

    def validate_removal(self, workflow: Workflow, removed: frozenset[str]) -> list[str]:
        """Shared rules."""
        return default_validate_removal(workflow, removed, self.config.allow_side_effect_removal)

    def build_variant(self, target: Any, removed: frozenset[str]) -> Agent[Any]:
        """Clone the agents with removed agents stripped from every handoff list."""
        return strip_handoffs(self._start(target), removed)

    async def run(self, runnable: Agent[Any], task: Task, ctx: RunContext) -> RunOutput:
        """Run the agent graph; usage comes from tracing spans."""
        import asyncio

        proc = processor()
        start = time.perf_counter()
        out = RunOutput()
        trace_id = f"trace_{uuid.uuid4().hex}"
        proc.register(trace_id, ctx.usage)
        text = task.input.get("input") if isinstance(task.input.get("input"), str) else None
        prompt = text or task.input.get("message") or str(task.input)
        if ctx.models:  # the cheaper-model test switches some agents' models
            runnable = strip_handoffs(runnable, frozenset(), ctx.models)
        try:
            with ctx.activate(), trace("prune-audit", trace_id=trace_id):
                result = await asyncio.wait_for(
                    Runner.run(runnable, str(prompt), max_turns=20,
                               run_config=RunConfig(tracing_disabled=False, workflow_name="prune-audit")),
                    timeout=ctx.timeout_s)
            out.output = {"final_output": _plain_output(result.final_output),
                          "last_agent": result.last_agent.name}
        except TimeoutError:
            out.error = f"timeout after {ctx.timeout_s}s"
        except Exception as e:  # noqa: BLE001
            out.error = f"{type(e).__name__}: {e}"
        finally:
            proc.unregister(trace_id)
        out.latency_ms = (time.perf_counter() - start) * 1000
        out.calls = ctx.usage.calls
        return out

    def slim_outputs(self, cfg: Any, result: Any) -> dict[str, str]:
        """The lock file covers this adapter; apply it with ``prune.apply(agent, lock)``."""
        if not result.recommended.removed:
            return {}
        return {"APPLY.md": (
            "# Apply the slimmer team\n\n```python\nimport prune\n\n"
            "agent = prune.apply(build_agent(), \"prune.lock.yaml\")\n```\n\n"
            f"This strips {', '.join(sorted(result.recommended.removed))} from every handoff list at run time.\n")}
