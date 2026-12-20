"""LangGraph adapter for Prune (spec 7.3).

``target`` is a function returning a ``StateGraph`` builder, the builder itself, or a compiled graph.
"""

from __future__ import annotations

import asyncio
import copy
import time
from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.tools import BaseTool
from langgraph.graph import END as LG_END
from langgraph.graph import START as LG_START
from langgraph.graph import StateGraph
from prune_core.adapters.base import (
    RunContext,
    RunOutput,
    UsageCollector,
    default_validate_removal,
    register_agent_resolver,
    successors,
)
from prune_core.adapters.instrument import instrument_clients
from prune_core.config import PruneConfig, WorkflowConfig
from prune_core.mocking import call_tool
from prune_core.models import END, AgentNode, AuditResult, Task, Workflow

__all__ = ["LangGraphAdapter", "UsageCallback", "rewire_builder", "top_level_node"]


def _builder(target: Any) -> StateGraph:
    is_graph = isinstance(target, StateGraph) or isinstance(getattr(target, "builder", None), StateGraph)
    b = target() if callable(target) and not is_graph else target
    if not isinstance(b, StateGraph) and isinstance(getattr(b, "builder", None), StateGraph):
        b = b.builder  # a compiled graph keeps the builder it was compiled from
    if not isinstance(b, StateGraph):
        raise TypeError("the LangGraph target must be a StateGraph builder, a compiled graph, "
                        "or a function returning one")
    return b


def _norm(n: str) -> str:
    return END if n == LG_END else n


def _tool_nodes(builder: StateGraph) -> dict[str, list[str]]:
    """Map node name -> tool names for ToolNode nodes."""
    out: dict[str, list[str]] = {}
    for name, spec in builder.nodes.items():
        tools = getattr(spec.runnable, "tools_by_name", None)
        if isinstance(tools, dict):
            out[name] = list(tools)
    return out


def _node_func(spec: Any) -> Any:
    r = spec.runnable
    return getattr(r, "func", None) or getattr(r, "afunc", None) or r


def _referenced_tools(builder: StateGraph) -> dict[str, list[BaseTool]]:
    """``@tool`` objects that node functions reference by global name."""
    found: dict[str, list[BaseTool]] = {}
    for name, spec in builder.nodes.items():
        fn = _node_func(spec)
        code = getattr(fn, "__code__", None)
        glb = getattr(fn, "__globals__", {})
        if code is None:
            continue
        tools = [glb[n] for n in code.co_names if isinstance(glb.get(n), BaseTool)]
        if tools:
            found[name] = tools
    return found


def _wrap_tool(tool: BaseTool) -> None:
    """Route a LangChain tool through Prune's record/replay registry (idempotent)."""
    if getattr(tool, "__prune_wrapped__", False):
        return
    func = getattr(tool, "func", None)
    coro = getattr(tool, "coroutine", None)
    if func is not None:
        original = func

        def wrapped(*args: Any, **kwargs: Any) -> Any:
            return call_tool(tool.name, original, *args, **kwargs)

        object.__setattr__(tool, "func", wrapped)
    if coro is not None:
        from prune_core.mocking import acall_tool

        original_c = coro

        async def awrapped(*args: Any, **kwargs: Any) -> Any:
            return await acall_tool(tool.name, original_c, *args, **kwargs)

        object.__setattr__(tool, "coroutine", awrapped)
    try:
        object.__setattr__(tool, "__prune_wrapped__", True)
    except (AttributeError, TypeError):
        pass


def _handoffs(builder: StateGraph) -> dict[str, list[str]]:
    """Destinations a node reaches by returning ``Command(goto=...)``, as declared with ``destinations``."""
    out: dict[str, list[str]] = {}
    for name, spec in builder.nodes.items():
        ends = getattr(spec, "ends", None) or ()
        targets = list(ends.keys()) if isinstance(ends, dict) else list(ends)
        if targets:
            out[name] = [t for t in targets if t != name]
    return out


def _successor_map(builder: StateGraph) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for a, b in sorted(builder.edges):
        out.setdefault(a, []).append(b)
    for a, branches in builder.branches.items():
        for spec in branches.values():
            for target in (spec.ends or {}).values():
                if target not in out.setdefault(a, []):
                    out[a].append(target)
    for a, targets in _handoffs(builder).items():
        for target in targets:
            if target not in out.setdefault(a, []):
                out[a].append(target)
    return out


def rewire_builder(builder: StateGraph, removed: frozenset[str]) -> StateGraph:
    """Deep-copy ``builder`` and take out ``removed`` nodes, rewiring around them."""
    g = copy.deepcopy(builder)
    for r in [n for n in builder.nodes if n in removed]:
        normal_out = sorted(b for a, b in g.edges if a == r)
        r_branches = dict(g.branches.get(r, {}))
        cond_targets = [t for spec in r_branches.values() for t in (spec.ends or {}).values()]
        succ = normal_out or cond_targets or [LG_END]
        first = succ[0]
        new_edges: set[tuple[str, str]] = set()
        for a, b in g.edges:
            if a == r:
                continue
            if b == r:
                if r_branches and not normal_out:
                    # The predecessor takes over the removed node's routing.
                    for key, spec in r_branches.items():
                        g.branches[a][f"{key}__via_{r}"] = spec
                else:
                    for s in succ:
                        if s != a:
                            new_edges.add((a, s))
                continue
            new_edges.add((a, b))
        g.edges = new_edges
        g.branches.pop(r, None)
        for branches in g.branches.values():
            for key, spec in list(branches.items()):
                if spec.ends:
                    ends = {k: (first if v == r else v) for k, v in spec.ends.items()}
                    branches[key] = spec._replace(ends=ends)
                else:
                    path = spec.path

                    # Bind this iteration's node and successor: with several removed nodes a plain
                    # closure would see only the last ones.
                    def mapped(*args: Any, _path: Any = path, _r: str = r, _first: str = first,
                               **kwargs: Any) -> Any:
                        res = _path.invoke(*args, **kwargs) if hasattr(_path, "invoke") else _path(*args, **kwargs)
                        if isinstance(res, list):
                            return [_first if x == _r else x for x in res]
                        return _first if res == _r else res

                    from langchain_core.runnables import RunnableLambda

                    branches[key] = spec._replace(path=RunnableLambda(mapped))
        g.waiting_edges = {
            (tuple(s for s in starts if s != r), (first if end == r else end))
            for starts, end in g.waiting_edges
            if any(s != r for s in starts)
        }
        del g.nodes[r]
    return g


def top_level_node(metadata: dict[str, Any] | None) -> str:
    """The top-level graph node a call belongs to.

    Inside a subgraph (a supervisor's agents are compiled sub-agents) ``langgraph_node`` names the
    inner node, such as ``agent``; the checkpoint namespace (``outer:<id>|inner:<id>``) starts with
    the outer one.
    """
    meta = metadata or {}
    ns = str(meta.get("langgraph_checkpoint_ns") or meta.get("checkpoint_ns") or "")
    first = ns.split("|", 1)[0].split(":", 1)[0]
    return first or str(meta.get("langgraph_node") or "unknown")


def current_node() -> str | None:
    """The top-level graph node whose code is running, from LangChain's run context."""
    from langchain_core.runnables.config import var_child_runnable_config

    cfg = var_child_runnable_config.get()
    meta = (cfg or {}).get("metadata") or {}
    if not (meta.get("langgraph_node") or meta.get("langgraph_checkpoint_ns") or meta.get("checkpoint_ns")):
        return None
    return top_level_node(meta)


class UsageCallback(BaseCallbackHandler):
    """Records ``usage_metadata`` from every model call, attributed to its top-level node."""

    def __init__(self, usage: UsageCollector) -> None:
        self.usage = usage
        self._nodes: dict[UUID, tuple[str, float]] = {}

    def _start(self, run_id: UUID, metadata: dict[str, Any] | None) -> None:
        self._nodes[run_id] = (top_level_node(metadata), time.perf_counter())

    def on_chat_model_start(self, serialized: Any, messages: Any, *, run_id: UUID,
                            metadata: dict[str, Any] | None = None, **kwargs: Any) -> None:
        self._start(run_id, metadata)

    def on_llm_start(self, serialized: Any, prompts: Any, *, run_id: UUID,
                     metadata: dict[str, Any] | None = None, **kwargs: Any) -> None:
        self._start(run_id, metadata)

    def on_llm_end(self, response: Any, *, run_id: UUID, **kwargs: Any) -> None:
        node, start = self._nodes.pop(run_id, ("unknown", time.perf_counter()))
        tin = tout = 0
        model = None
        for gen_list in response.generations:
            for gen in gen_list:
                msg = getattr(gen, "message", None)
                um = getattr(msg, "usage_metadata", None) or {}
                tin += int(um.get("input_tokens", 0))
                tout += int(um.get("output_tokens", 0))
                rm = getattr(msg, "response_metadata", None) or {}
                model = model or rm.get("model_name") or rm.get("model")
        if not (tin or tout) and response.llm_output:
            tu = response.llm_output.get("token_usage") or {}
            tin, tout = int(tu.get("prompt_tokens", 0)), int(tu.get("completion_tokens", 0))
            model = model or response.llm_output.get("model_name")
        self.usage.record(str(model or "unknown"), tin, tout, (time.perf_counter() - start) * 1000, agent_id=node)


def _plain(value: Any) -> Any:
    """Make graph state JSON-friendly (messages become dicts)."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    if hasattr(value, "content") and hasattr(value, "type"):
        return {"type": value.type, "content": _plain(value.content)}
    if isinstance(value, str | int | float | bool) or value is None:
        return value
    if hasattr(value, "model_dump"):
        return _plain(value.model_dump())
    return str(value)


class LangGraphAdapter:
    """Adapter for LangGraph ``StateGraph`` builders."""

    framework = "langgraph"

    def __init__(self, config: WorkflowConfig) -> None:
        self.config = config
        self._handoff_targets: set[str] = set()

    def discover(self, target: Any) -> Workflow:
        """Nodes become agents; normal and conditional edges and ``Command`` handoffs become edges."""
        b = _builder(target)
        self._handoff_targets = {t for ts in _handoffs(b).values() for t in ts}
        tool_nodes = _tool_nodes(b)
        ref_tools = _referenced_tools(b)
        side = set(self.config.side_effect_tools)
        succ = _successor_map(b)
        entry_targets = succ.get(LG_START, [])
        if not entry_targets:
            raise ValueError("the graph has no entry point (add an edge from START)")
        agents = []
        for name, spec in b.nodes.items():
            meta = spec.metadata or {}
            tools = tool_nodes.get(name, []) + [t.name for t in ref_tools.get(name, [])]
            doc = (getattr(_node_func(spec), "__doc__", None) or "").strip().splitlines()
            agents.append(AgentNode(
                id=name, name=name, role=str(meta.get("role") or (doc[0] if doc else "")),
                model=meta.get("model"), tools=tuple(tools),
                has_side_effects=bool(side & set(tools)),
                protected=name in self.config.protected or name in tool_nodes,
            ))
        edges = [(a, _norm(t)) for a, ts in succ.items() if a != LG_START for t in ts]
        return Workflow(name=self.config.name or getattr(target, "__name__", "graph"), agents=agents,
                        edges=edges, entry=entry_targets[0], framework=self.framework)

    def validate_removal(self, workflow: Workflow, removed: frozenset[str]) -> list[str]:
        """Shared rules; ToolNode nodes are marked protected in ``discover``.

        A node that other nodes hand off to with ``Command(goto=...)`` cannot be rewired around:
        the handoff would still name it. Such teams need ``workflow.variant``.
        """
        reasons = default_validate_removal(workflow, removed, self.config.allow_side_effect_removal)
        if not self.config.variant:
            for r in sorted(removed & self._handoff_targets):
                reasons.append(f"{r} is reached through a handoff (Command); set workflow.variant to a "
                               "factory that builds the team without it")
        return reasons

    def build_variant(self, target: Any, removed: frozenset[str]) -> Any:
        """Rewire, wrap tools for record/replay, and compile.

        The full team is compiled as built, not deep-copied: a copy can break the sentinels that
        prebuilt agents and handoff tools compare by identity.
        """
        b = rewire_builder(_builder(target), removed) if removed else _builder(target)
        for spec in b.nodes.values():
            for tool in getattr(spec.runnable, "tools_by_name", {}).values():
                _wrap_tool(tool)
        for tools in _referenced_tools(b).values():
            for tool in tools:
                _wrap_tool(tool)
        return b.compile()

    async def run(self, runnable: Any, task: Task, ctx: RunContext) -> RunOutput:
        """Invoke the compiled graph with the task input."""
        start = time.perf_counter()
        out = RunOutput()
        cb = UsageCallback(ctx.usage)
        if ctx.models:
            # The cheaper-model test: model clients switch the model per node (see current_node).
            register_agent_resolver(current_node)
            instrument_clients()
        try:
            with ctx.activate():
                config = {"callbacks": [cb], "recursion_limit": 50,
                          "configurable": {"thread_id": f"prune-{task.id}", "seed": ctx.seed}}
                res = await asyncio.wait_for(runnable.ainvoke(task.input, config=config), timeout=ctx.timeout_s)
                out.output = _plain(res)
        except TimeoutError:
            out.error = f"timeout after {ctx.timeout_s}s"
        except Exception as e:  # noqa: BLE001
            out.error = f"{type(e).__name__}: {e}"
        out.latency_ms = (time.perf_counter() - start) * 1000
        out.calls = ctx.usage.calls
        return out

    def slim_outputs(self, cfg: PruneConfig, result: AuditResult) -> dict[str, str]:
        """A patch against the user's graph module when it uses literal add_node/add_edge calls."""
        from prune_langgraph.patch import graph_patch

        patch = graph_patch(cfg, result)
        return {"langgraph.patch": patch} if patch else {}


__all__ += ["successors"]
