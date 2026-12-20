"""CrewAI adapter for Prune (spec 7.4). ``target`` returns a ``Crew``."""

from __future__ import annotations

import asyncio
import copy
import os
import re
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")

from crewai import Crew, Process  # noqa: E402
from prune_core.adapters.base import RunContext, RunOutput, default_validate_removal, track  # noqa: E402
from prune_core.config import PruneConfig, WorkflowConfig  # noqa: E402
from prune_core.models import END, AgentNode, AuditResult, Task, Workflow  # noqa: E402

__all__ = ["CrewAIAdapter", "agent_id"]

MANAGER = "manager"


def agent_id(agent: Any) -> str:
    """Stable id of a crew agent: an explicit ``prune_id``, else its role as a slug."""
    explicit = getattr(agent, "prune_id", None)
    if explicit:
        return str(explicit)
    return re.sub(r"[^a-z0-9]+", "_", str(agent.role).lower()).strip("_")


def _crew(target: Any) -> Crew:
    c = target() if callable(target) and not isinstance(target, Crew) else target
    if not isinstance(c, Crew):
        raise TypeError("the CrewAI target must return a Crew")
    return c


def _context(task: Any) -> list[Any]:
    ctx = getattr(task, "context", None)
    return list(ctx) if isinstance(ctx, list | tuple) else []


def _own_llm(llm: Any) -> Any:
    """A copy of ``llm`` with its own token counter, or ``None`` when it cannot be copied.

    Agents often share one LLM object; with a copy each, every call counts for the agent that made it.
    """
    try:
        c = llm.model_copy()
        c.__pydantic_private__ = dict(c.__pydantic_private__ or {})
        c._token_usage = copy.deepcopy(llm._token_usage)
    except Exception:  # noqa: BLE001
        return None
    return c


def _llm_with_model(llm: Any, model: str) -> Any:
    """A copy of ``llm`` that calls ``model``, with its own token counter; ``None`` when it cannot be made."""
    try:
        c = llm.model_copy(update={"model": model})
        c.__pydantic_private__ = dict(c.__pydantic_private__ or {})
        c._token_usage = copy.deepcopy(llm._token_usage)
    except Exception:  # noqa: BLE001
        return None
    return c


def _hierarchical(crew: Crew) -> bool:
    return crew.process == Process.hierarchical


class CrewAIAdapter:
    """Adapter for CrewAI crews (sequential and hierarchical)."""

    framework = "crewai"

    def __init__(self, config: WorkflowConfig) -> None:
        self.config = config

    def discover(self, target: Any) -> Workflow:
        """Agents are crew agents; edges follow task order or manager to agents."""
        crew = _crew(target)
        side = set(self.config.side_effect_tools)
        agents: list[AgentNode] = []
        for a in crew.agents:
            tools = tuple(getattr(t, "name", str(t)) for t in (a.tools or []))
            aid = agent_id(a)
            llm = getattr(a, "llm", None)
            agents.append(AgentNode(
                id=aid, name=str(a.role), role=str(a.goal or a.role), model=getattr(llm, "model", None),
                tools=tools, has_side_effects=bool(side & set(tools)), protected=aid in self.config.protected,
            ))
        edges: list[tuple[str, str]] = []
        if _hierarchical(crew):
            agents.insert(0, AgentNode(id=MANAGER, name="manager", role="hierarchical manager", protected=True))
            edges = [(MANAGER, a.id) for a in agents[1:]] + [(a.id, END) for a in agents[1:]]
            entry = MANAGER
        else:
            order: list[str] = []
            for t in crew.tasks:
                if t.agent is not None:
                    aid = agent_id(t.agent)
                    if not order or order[-1] != aid:
                        order.append(aid)
            for a, b in zip(order, order[1:], strict=False):
                if (a, b) not in edges and a != b:
                    edges.append((a, b))
            if order:
                edges.append((order[-1], END))
            entry = order[0] if order else agents[0].id
        return Workflow(name=self.config.name or (crew.name or "crew"), agents=agents, edges=edges, entry=entry,
                        framework=self.framework)

    def validate_removal(self, workflow: Workflow, removed: frozenset[str]) -> list[str]:
        """Shared rules; the hierarchical manager is protected."""
        return default_validate_removal(workflow, removed, self.config.allow_side_effect_removal)

    def build_variant(self, target: Any, removed: frozenset[str]) -> Any:
        """A factory for crews without ``removed`` agents.

        Each trial builds its own crew so concurrent trials never share LLM usage counters.
        The first crew is built here so build errors surface early.
        """
        self._slim(target, removed)

        def factory() -> Crew:
            return self._slim(target, removed)

        return factory

    def _slim(self, target: Any, removed: frozenset[str]) -> Crew:
        """A new crew without ``removed`` agents (and, in sequential mode, their tasks)."""
        crew = _crew(target)
        agents = [a for a in crew.agents if agent_id(a) not in removed]
        if _hierarchical(crew):
            tasks = list(crew.tasks)
            for t in tasks:
                if t.agent is not None and agent_id(t.agent) in removed:
                    t.agent = None
        else:
            tasks = []
            carried: list[Any] = []
            dropped: dict[int, list[Any]] = {}
            for t in crew.tasks:
                if t.agent is not None and agent_id(t.agent) in removed:
                    ctx = [c for c in _context(t)]
                    dropped[id(t)] = ctx
                    carried.extend(c for c in ctx if c not in carried)
                    continue
                if carried or any(id(c) in dropped for c in _context(t)):
                    new_ctx: list[Any] = []
                    for c in _context(t):
                        if id(c) in dropped:
                            new_ctx.extend(x for x in dropped[id(c)] if x not in new_ctx)
                        elif c not in new_ctx:
                            new_ctx.append(c)
                    for c in carried:
                        if c not in new_ctx:
                            new_ctx.append(c)
                    t.context = new_ctx
                    carried = []
                tasks.append(t)
            if not tasks:
                raise ValueError("removing these agents leaves no tasks")
        kwargs: dict[str, Any] = {"agents": agents, "tasks": tasks, "process": crew.process, "verbose": False}
        for k in ("manager_llm", "manager_agent", "name"):
            v = getattr(crew, k, None)
            if v is not None:
                kwargs[k] = v
        return Crew(**kwargs)

    async def run(self, runnable: Any, task: Task, ctx: RunContext) -> RunOutput:
        """Kick off a fresh crew and attribute token usage to agents."""
        start = time.perf_counter()
        out = RunOutput()
        crew = await asyncio.to_thread(runnable) if callable(runnable) and not isinstance(runnable, Crew) else runnable
        for a in crew.agents:  # model swaps for the cheaper-model test
            new_model = ctx.models.get(agent_id(a))
            if new_model and getattr(a, "llm", None) is not None:
                swapped = _llm_with_model(a.llm, new_model)
                if swapped is not None:
                    a.llm = swapped
        seen: set[int] = set()
        for a in crew.agents:
            llm = getattr(a, "llm", None)
            if llm is None or not hasattr(llm, "get_token_usage_summary"):
                continue
            if id(llm) in seen:
                own = _own_llm(llm)
                if own is not None:
                    a.llm = own
            seen.add(id(a.llm))
        llms: dict[int, Any] = {}
        users: dict[int, list[str]] = defaultdict(list)
        steps: dict[str, int] = defaultdict(int)
        for a in crew.agents:
            llm = getattr(a, "llm", None)
            if llm is not None and hasattr(llm, "get_token_usage_summary"):
                llms[id(llm)] = llm
                users[id(llm)].append(agent_id(a))
            aid = agent_id(a)
            prev = a.step_callback

            def cb(step: Any, _aid: str = aid, _prev: Any = prev) -> None:
                steps[_aid] += 1
                if _prev:
                    _prev(step)

            a.step_callback = cb
        before = {k: llm.get_token_usage_summary() for k, llm in llms.items()}

        def kickoff() -> Any:
            with track("crew"):
                return crew.kickoff(inputs=dict(task.input))

        try:
            with ctx.activate():
                result = await asyncio.wait_for(asyncio.to_thread(kickoff), timeout=ctx.timeout_s)
            tasks_out = list(getattr(result, "tasks_output", []) or [])
            role_to_id = {str(a.role): agent_id(a) for a in crew.agents}
            out.output = {
                "raw": str(result.raw),
                "tasks": [str(t.raw) for t in tasks_out],
                "agents": [role_to_id.get(str(t.agent), str(t.agent)) for t in tasks_out],
            }
        except TimeoutError:
            out.error = f"timeout after {ctx.timeout_s}s"
        except Exception as e:  # noqa: BLE001
            out.error = f"{type(e).__name__}: {e}"
        for key, llm in llms.items():
            after = llm.get_token_usage_summary()
            tin = after.prompt_tokens - before[key].prompt_tokens
            tout = after.completion_tokens - before[key].completion_tokens
            if tin <= 0 and tout <= 0:
                continue
            owners = users[key]
            total_steps = sum(steps[o] for o in owners) or len(owners)
            for o in owners:
                share = (steps[o] / total_steps) if sum(steps[x] for x in owners) else 1 / len(owners)
                if share > 0:
                    ctx.usage.record(str(llm.model), round(tin * share), round(tout * share), agent_id=o)
        out.latency_ms = (time.perf_counter() - start) * 1000
        out.calls = ctx.usage.calls
        return out

    def slim_outputs(self, cfg: PruneConfig, result: AuditResult) -> dict[str, str]:
        """New agents.yaml / tasks.yaml when the crew is defined in YAML."""
        import importlib.util

        import yaml

        removed = result.recommended.removed
        if not removed:
            return {}
        spec = importlib.util.find_spec(cfg.workflow.target.split(":")[0])
        if spec is None or spec.origin is None:
            return {}
        cdir = Path(spec.origin).parent / "config"
        agents_p, tasks_p = cdir / "agents.yaml", cdir / "tasks.yaml"
        if not (agents_p.exists() and tasks_p.exists()):
            return {}
        agents = yaml.safe_load(agents_p.read_text(encoding="utf-8")) or {}
        tasks = yaml.safe_load(tasks_p.read_text(encoding="utf-8")) or {}
        dropped = {k for k, v in tasks.items() if str((v or {}).get("agent")) in removed}
        new_tasks = {}
        for k, v in tasks.items():
            if k in dropped:
                continue
            v = dict(v or {})
            if "context" in v:
                v["context"] = [c for c in v["context"] if c not in dropped]
            new_tasks[k] = v
        new_agents = {k: v for k, v in agents.items() if k not in removed}
        head = "# Written by Prune: the slimmer team. Review, then replace your config file.\n"
        return {"agents.yaml": head + yaml.safe_dump(new_agents, sort_keys=False),
                "tasks.yaml": head + yaml.safe_dump(new_tasks, sort_keys=False)}
