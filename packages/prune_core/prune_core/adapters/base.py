"""Adapter protocol, run context, usage collection and graph rewiring (spec section 7)."""

from __future__ import annotations

import asyncio
import contextvars
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from prune_core.cost import Pricer
from prune_core.mocking import ToolRegistry
from prune_core.models import END, LLMCall, Task, Workflow

Runnable = Any
"""Whatever an adapter's ``build_variant`` returns; only that adapter's ``run`` uses it."""


class CancellationToken:
    """Cooperative cancellation flag shared by every trial of an audit."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        """Ask running trials to stop."""
        self._event.set()

    @property
    def cancelled(self) -> bool:
        """True once :meth:`cancel` was called."""
        return self._event.is_set()


class UsageCollector:
    """Collects :class:`LLMCall` records for one trial. Thread-safe."""

    def __init__(self, pricer: Pricer | None = None) -> None:
        self.pricer = pricer
        self._calls: list[LLMCall] = []
        self._lock = threading.Lock()

    def add(self, call: LLMCall) -> None:
        """Add a finished call."""
        with self._lock:
            self._calls.append(call)

    def record(
        self,
        model: str,
        tokens_in: int,
        tokens_out: int,
        latency_ms: float = 0.0,
        agent_id: str | None = None,
    ) -> LLMCall:
        """Record a call, pricing it and attributing it to the current agent."""
        cost = self.pricer.cost(model, tokens_in, tokens_out) if self.pricer else None
        call = LLMCall(
            agent_id=agent_id or current_agent() or "unknown",
            model=model,
            tokens_in=int(tokens_in),
            tokens_out=int(tokens_out),
            cost_usd=cost,
            latency_ms=latency_ms,
        )
        self.add(call)
        return call

    @property
    def calls(self) -> list[LLMCall]:
        """A copy of the collected calls."""
        with self._lock:
            return list(self._calls)


_collector: contextvars.ContextVar[UsageCollector | None] = contextvars.ContextVar(
    "prune_collector", default=None
)
_agent: contextvars.ContextVar[str | None] = contextvars.ContextVar("prune_agent", default=None)
_seed: contextvars.ContextVar[int | None] = contextvars.ContextVar("prune_seed", default=None)
_models: contextvars.ContextVar[dict[str, str] | None] = contextvars.ContextVar("prune_models", default=None)

_agent_resolvers: list[Callable[[], str | None]] = []
"""Extra ways to name the running agent when :func:`track` was not used (adapters register them)."""


def register_agent_resolver(fn: Callable[[], str | None]) -> None:
    """Let an adapter name the agent behind a model call (used for model swaps)."""
    if fn not in _agent_resolvers:
        _agent_resolvers.append(fn)


def resolve_agent() -> str | None:
    """The running agent: from :func:`track`, else from a registered resolver."""
    aid = _agent.get()
    if aid:
        return aid
    for fn in _agent_resolvers:
        try:
            found = fn()
        except Exception:  # noqa: BLE001 - a resolver must never break a model call
            found = None
        if found:
            return found
    return None


def model_swaps() -> dict[str, str]:
    """Agents the running trial switches to another model: agent id -> model."""
    return dict(_models.get() or {})


def swapped_model(agent_id: str | None = None) -> str | None:
    """The model ``agent_id`` (default: the running agent) must use in this trial, if switched."""
    swaps = _models.get()
    if not swaps:
        return None
    aid = agent_id or resolve_agent()
    return swaps.get(aid) if aid else None


def current_collector() -> UsageCollector | None:
    """The usage collector of the running trial, if any."""
    return _collector.get()


def current_agent() -> str | None:
    """The agent currently running, as set by :func:`track`."""
    return _agent.get()


def current_seed() -> int | None:
    """The seed of the running trial; pass it to any model call that accepts one."""
    return _seed.get()


@contextmanager
def track(agent_id: str) -> Iterator[None]:
    """Attribute model calls inside the block to ``agent_id``.

    Example::

        with prune.track("researcher"):
            client.chat.completions.create(...)
    """
    token = _agent.set(agent_id)
    try:
        yield
    finally:
        _agent.reset(token)


def record_llm_call(model: str, tokens_in: int, tokens_out: int, latency_ms: float = 0.0,
                    agent_id: str | None = None) -> None:
    """Record usage into the running trial's collector (no-op outside an audit)."""
    col = current_collector()
    if col is not None:
        col.record(model, tokens_in, tokens_out, latency_ms, agent_id)


@dataclass
class RunContext:
    """Everything an adapter needs to run one trial."""

    tools: ToolRegistry
    usage: UsageCollector
    timeout_s: float = 120.0
    cancel: CancellationToken = field(default_factory=CancellationToken)
    seed: int | None = None
    models: dict[str, str] = field(default_factory=dict)
    """Agents to run on another model in this trial: agent id -> model."""

    @contextmanager
    def activate(self) -> Iterator[None]:
        """Install the collector, tool registry and seed in the current context."""
        from prune_core.mocking import reset_registry, set_registry

        t1 = _collector.set(self.usage)
        t2 = set_registry(self.tools)
        t3 = _seed.set(self.seed)
        t4 = _models.set(dict(self.models) or None)
        try:
            yield
        finally:
            _models.reset(t4)
            _seed.reset(t3)
            reset_registry(t2)
            _collector.reset(t1)


@dataclass
class RunOutput:
    """Result of running one variant on one task."""

    output: Any = None
    error: str | None = None
    calls: list[LLMCall] = field(default_factory=list)
    latency_ms: float = 0.0


@runtime_checkable
class Adapter(Protocol):
    """What every framework adapter implements."""

    framework: str

    def discover(self, target: Any) -> Workflow:
        """Read the agents and edges of the user's workflow."""
        ...

    def build_variant(self, target: Any, removed: frozenset[str]) -> Runnable:
        """Build a runnable team with ``removed`` agents taken out."""
        ...

    def validate_removal(self, workflow: Workflow, removed: frozenset[str]) -> list[str]:
        """Reasons the removal is invalid; empty when it is fine."""
        ...

    async def run(self, runnable: Runnable, task: Task, ctx: RunContext) -> RunOutput:
        """Run one task. Must not raise for errors in user code: put them in ``RunOutput.error``."""
        ...


# ---------------------------------------------------------------- graph helpers


def successors(edges: list[tuple[str, str]], node: str) -> list[str]:
    """Outgoing neighbours of ``node`` in edge order, without duplicates."""
    out: list[str] = []
    for a, b in edges:
        if a == node and b not in out:
            out.append(b)
    return out


def rewire(workflow: Workflow, removed: frozenset[str]) -> tuple[list[tuple[str, str]], str | None]:
    """Remove agents and rewire incoming edges to outgoing ones.

    Returns ``(edges, entry)``. ``entry`` is ``None`` when the entry agent was removed
    and has no single successor.
    """
    edges = list(workflow.edges)
    entry: str | None = workflow.entry
    order = [a for a in workflow.agent_ids if a in removed] + sorted(removed - set(workflow.agent_ids))
    for r in order:
        outs = successors(edges, r)
        new_edges: list[tuple[str, str]] = []
        for a, b in edges:
            if a == r:
                continue
            if b == r:
                for o in outs:
                    if o != a and (a, o) not in new_edges:
                        new_edges.append((a, o))
                continue
            if (a, b) not in new_edges:
                new_edges.append((a, b))
        edges = new_edges
        if entry == r:
            entry = outs[0] if len(outs) == 1 else None
    return edges, entry


def _reaches_end(edges: list[tuple[str, str]], entry: str, nodes: set[str]) -> bool:
    seen = {entry}
    stack = [entry]
    while stack:
        n = stack.pop()
        outs = successors(edges, n)
        if n == END or (n in nodes and not outs):
            return True
        for o in outs:
            if o not in seen:
                seen.add(o)
                stack.append(o)
    return False


def default_validate_removal(
    workflow: Workflow, removed: frozenset[str], allow_side_effect_removal: bool = False
) -> list[str]:
    """Shared removal rules every adapter follows (spec 7.1)."""
    reasons: list[str] = []
    ids = set(workflow.agent_ids)
    unknown = removed - ids
    if unknown:
        reasons.append(f"unknown agents: {', '.join(sorted(unknown))}")
        return reasons
    for aid in sorted(removed):
        agent = workflow.agent(aid)
        if agent.protected:
            reasons.append(f"{aid} is protected")
        if agent.has_side_effects and not allow_side_effect_removal:
            reasons.append(f"{aid} calls tools with side effects (set allow_side_effect_removal: true)")
    if removed >= ids:
        reasons.append("removing every agent leaves nothing to run")
        return reasons
    edges, entry = rewire(workflow, removed)
    if workflow.entry in removed and entry is None:
        reasons.append(f"{workflow.entry} is the entry agent and has no single successor")
        return reasons
    if entry is not None and not _reaches_end(edges, entry, ids - removed):
        reasons.append("removal leaves no path to an end node")
    return reasons


async def run_callable(fn: Any, arg: Any, ctx: RunContext) -> RunOutput:
    """Run a sync or async callable under ``ctx`` with timeout, capturing errors."""
    start = time.perf_counter()
    out = RunOutput()
    try:
        with ctx.activate():
            if asyncio.iscoroutinefunction(fn) or asyncio.iscoroutinefunction(type(fn).__call__):
                coro = fn(arg)
            else:
                # to_thread copies the current contextvars, so collector and registry follow.
                coro = asyncio.to_thread(_call_and_await_sync, fn, arg)
            result = await asyncio.wait_for(coro, timeout=ctx.timeout_s)
            if asyncio.iscoroutine(result):
                result = await asyncio.wait_for(result, timeout=ctx.timeout_s)
            out.output = result
    except TimeoutError:
        out.error = f"timeout after {ctx.timeout_s}s"
    except Exception as e:  # noqa: BLE001 - user code may raise anything
        out.error = f"{type(e).__name__}: {e}"
    out.latency_ms = (time.perf_counter() - start) * 1000
    out.calls = ctx.usage.calls
    return out


def _call_and_await_sync(fn: Any, arg: Any) -> Any:
    result = fn(arg)
    if asyncio.iscoroutine(result):
        return asyncio.run(result)
    return result
