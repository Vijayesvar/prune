"""Adapter protocol and the generic Python adapter."""

from __future__ import annotations

import importlib
from importlib.metadata import entry_points
from typing import Any

from prune_core.adapters.base import (
    Adapter,
    CancellationToken,
    RunContext,
    RunOutput,
    UsageCollector,
    current_agent,
    current_collector,
    current_seed,
    default_validate_removal,
    record_llm_call,
    rewire,
    track,
)
from prune_core.config import WorkflowConfig

__all__ = [
    "Adapter",
    "CancellationToken",
    "RunContext",
    "RunOutput",
    "UsageCollector",
    "current_agent",
    "current_collector",
    "current_seed",
    "default_validate_removal",
    "get_adapter",
    "load_target",
    "record_llm_call",
    "rewire",
    "track",
]

_BUILTIN = {
    "langgraph": "prune_langgraph:LangGraphAdapter",
    "crewai": "prune_crewai:CrewAIAdapter",
    "openai_agents": "prune_openai_agents:OpenAIAgentsAdapter",
}


def load_target(path: str) -> Any:
    """Import ``package.module:attr``."""
    mod_name, _, attr = path.partition(":")
    mod = importlib.import_module(mod_name)
    obj: Any = mod
    for part in attr.split("."):
        obj = getattr(obj, part)
    return obj


def get_adapter(config: WorkflowConfig) -> Any:
    """Return an adapter instance for ``config.adapter``."""
    if config.adapter == "python":
        from prune_core.adapters.python import PythonAdapter

        return PythonAdapter(config)
    spec = None
    for ep in entry_points(group="prune.adapters"):
        if ep.name == config.adapter:
            spec = ep.value
    spec = spec or _BUILTIN[config.adapter]
    try:
        cls = load_target(spec)
    except ImportError as e:
        extra = config.adapter.replace("_", "-")
        raise ImportError(
            f"the {config.adapter} adapter is not installed: pip install 'prune-agents[{extra}]' ({e})"
        ) from e
    return cls(config)
