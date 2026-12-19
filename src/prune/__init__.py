"""Public helpers for user code: ``prune.track``, ``prune.tool``, ``prune.load_lock`` and ``prune.apply``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from prune_core import __version__
from prune_core.adapters.base import record_llm_call, track
from prune_core.mocking import tool

__all__ = ["__version__", "apply", "excluded_agents", "load_lock", "record_llm_call", "tool", "track"]


def load_lock(path: str | Path = "prune.lock.yaml") -> dict[str, Any]:
    """Read a ``prune.lock.yaml``; an empty lock when the file does not exist."""
    p = Path(path)
    if not p.exists():
        return {"excluded_agents": []}
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    data.setdefault("excluded_agents", [])
    return data


def excluded_agents(path: str | Path = "prune.lock.yaml") -> set[str]:
    """The agents a lock file removes; pass this to your factory."""
    return set(load_lock(path)["excluded_agents"])


def apply(agent: Any, lock: dict[str, Any] | str | Path = "prune.lock.yaml") -> Any:
    """OpenAI Agents SDK: return ``agent`` with removed agents stripped from every handoff list."""
    from prune_openai_agents import strip_handoffs

    data = lock if isinstance(lock, dict) else load_lock(lock)
    return strip_handoffs(agent, frozenset(data.get("excluded_agents", [])))
