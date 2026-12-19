"""Generic Python adapter (spec 7.2): works with any framework.

The user supplies ``def build(excluded: set[str]) -> Callable[[dict], Any]`` and lists
the agents in ``prune.yaml``. Without ``edges`` the agents form a pipeline in the
listed order.
"""

from __future__ import annotations

from typing import Any

from prune_core.adapters.base import RunContext, Runnable, RunOutput, default_validate_removal, run_callable
from prune_core.adapters.instrument import instrument_clients
from prune_core.config import WorkflowConfig
from prune_core.models import END, AgentNode, Task, Workflow


class PythonAdapter:
    """Adapter for a plain factory function."""

    framework = "python"

    def __init__(self, config: WorkflowConfig, allow_side_effect_removal: bool = False) -> None:
        self.config = config
        self.allow_side_effect_removal = allow_side_effect_removal or config.allow_side_effect_removal
        instrument_clients()

    def discover(self, target: Any) -> Workflow:
        """Build the workflow from the ``agents`` list in prune.yaml."""
        cfg = self.config
        if not cfg.agents:
            raise ValueError("the python adapter needs an 'agents' list under 'workflow' in prune.yaml")
        ids = [a.id for a in cfg.agents]
        side = set(cfg.side_effect_tools)
        agents = [
            AgentNode(
                id=a.id,
                name=a.name or a.id,
                role=a.role,
                model=a.model,
                tools=tuple(a.tools),
                has_side_effects=bool(side & set(a.tools)),
                protected=a.protected or a.id in cfg.protected,
            )
            for a in cfg.agents
        ]
        if cfg.edges is not None:
            edges = [(a, b) for a, b in cfg.edges]
        else:
            edges = list(zip(ids, ids[1:], strict=False)) + [(ids[-1], END)]
        entry = cfg.entry or ids[0]
        unknown = {n for e in edges for n in e} - set(ids) - {END}
        if unknown:
            raise ValueError(f"edges mention unknown agents: {', '.join(sorted(unknown))}")
        name = cfg.name or cfg.target.split(":")[0]
        return Workflow(name=name, agents=agents, edges=edges, entry=entry, framework=self.framework)

    def build_variant(self, target: Any, removed: frozenset[str]) -> Runnable:
        """Call the user's factory with the excluded agents."""
        fn = target(set(removed))
        instrument_clients()
        if not callable(fn):
            raise TypeError("the factory must return a callable taking the task input")
        return fn

    def validate_removal(self, workflow: Workflow, removed: frozenset[str]) -> list[str]:
        """Shared rules only."""
        return default_validate_removal(workflow, removed, self.allow_side_effect_removal)

    async def run(self, runnable: Runnable, task: Task, ctx: RunContext) -> RunOutput:
        """Call the runnable with the task input."""
        instrument_clients()
        return await run_callable(runnable, task.input, ctx)
