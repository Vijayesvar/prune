"""Prune core: framework-free engine that finds agents a team can do without."""

from __future__ import annotations

__version__ = "0.2.0"

from prune_core.adapters.base import record_llm_call, track  # noqa: E402
from prune_core.mocking import tool  # noqa: E402

__all__ = ["__version__", "record_llm_call", "tool", "track"]
