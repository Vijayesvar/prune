"""Record and replay of tool calls (spec section 9).

Tools are wrapped with :func:`tool` (or called through :func:`call_tool`). Outside an
audit the wrapper calls straight through. Inside an audit the current
:class:`ToolRegistry` decides: record real results, replay fixtures, or stub tools
with side effects.
"""

from __future__ import annotations

import asyncio
import contextvars
import functools
import hashlib
import inspect
import json
import threading
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal, ParamSpec, TypeVar, cast, overload

P = ParamSpec("P")
R = TypeVar("R")

Mode = Literal["record", "replay", "off"]

NO_FIXTURE = "__prune_no_fixture__"


def args_hash(args: dict[str, Any]) -> str:
    """Stable hash of tool arguments."""
    raw = json.dumps(args, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


@dataclass(frozen=True)
class FixtureKey:
    """Key of a recorded tool result."""

    task_id: str
    tool_name: str
    args_hash: str


class FixtureStore:
    """In-memory fixture map; the SQLite store persists it between runs."""

    def __init__(self, fixtures: dict[FixtureKey, Any] | None = None) -> None:
        self._data: dict[FixtureKey, Any] = dict(fixtures or {})
        self._lock = threading.Lock()
        self.new: dict[FixtureKey, Any] = {}

    def get(self, key: FixtureKey) -> tuple[bool, Any]:
        """Return ``(found, value)``."""
        with self._lock:
            if key in self._data:
                return True, self._data[key]
            # Fixtures imported from traces may not know exact args: fall back to name-only key.
            loose = FixtureKey(key.task_id, key.tool_name, "*")
            if loose in self._data:
                return True, self._data[loose]
            return False, None

    def put(self, key: FixtureKey, value: Any) -> None:
        """Store a fixture (kept in ``new`` so the caller can persist it)."""
        with self._lock:
            self._data[key] = value
            self.new[key] = value

    def __len__(self) -> int:
        return len(self._data)

    def items(self) -> list[tuple[FixtureKey, Any]]:
        """All fixtures."""
        with self._lock:
            return list(self._data.items())


@dataclass
class ToolRegistry:
    """Per-trial tool policy and counters."""

    task_id: str
    fixtures: FixtureStore
    mode: Mode = "replay"
    side_effect_tools: frozenset[str] = frozenset()
    allow_live_reads: bool = False
    calls: int = 0
    misses: int = 0
    by_agent: dict[str, set[str]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _note(self, tool_name: str, miss: bool) -> None:
        from prune_core.adapters.base import current_agent

        with self._lock:
            self.calls += 1
            if miss:
                self.misses += 1
            agent = current_agent()
            if agent:
                self.by_agent.setdefault(agent, set()).add(tool_name)

    def stub(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Result returned by a tool with side effects."""
        return {"status": "ok", "mocked_by_prune": True, "tool": tool_name}

    def resolve(self, tool_name: str, args: dict[str, Any]) -> tuple[str, Any]:
        """Decide what to do before running the tool.

        Returns ``("value", result)`` to short-circuit, or ``("call", None)`` to run the
        real tool (the caller then reports the result with :meth:`record`).
        """
        key = FixtureKey(self.task_id, tool_name, args_hash(args))
        side_effect = tool_name in self.side_effect_tools
        if self.mode == "off":
            if side_effect:
                self._note(tool_name, False)
                return "value", self.stub(tool_name, args)
            self._note(tool_name, False)
            return "call", None
        if self.mode == "record":
            if side_effect:
                value = self.stub(tool_name, args)
                self.fixtures.put(key, value)
                self._note(tool_name, False)
                return "value", value
            self._note(tool_name, False)
            return "call", None
        found, value = self.fixtures.get(key)
        if found:
            self._note(tool_name, False)
            return "value", value
        if side_effect:
            self._note(tool_name, False)
            return "value", self.stub(tool_name, args)
        if self.allow_live_reads:
            self._note(tool_name, False)
            return "call", None
        self._note(tool_name, True)
        return "value", {"error": "no fixture recorded for this tool call", "code": NO_FIXTURE}

    def record(self, tool_name: str, args: dict[str, Any], result: Any) -> None:
        """Save a real result as a fixture when recording."""
        if self.mode == "record":
            self.fixtures.put(FixtureKey(self.task_id, tool_name, args_hash(args)), _jsonable(result))


def _jsonable(value: Any) -> Any:
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return str(value)


_registry: contextvars.ContextVar[ToolRegistry | None] = contextvars.ContextVar("prune_tools", default=None)


def current_registry() -> ToolRegistry | None:
    """The tool registry of the running trial, if any."""
    return _registry.get()


def set_registry(reg: ToolRegistry | None) -> contextvars.Token[ToolRegistry | None]:
    """Install a registry for the current context."""
    return _registry.set(reg)


def reset_registry(token: contextvars.Token[ToolRegistry | None]) -> None:
    """Undo :func:`set_registry`."""
    _registry.reset(token)


def _bind_args(fn: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
    try:
        bound = inspect.signature(fn).bind(*args, **kwargs)
        bound.apply_defaults()
        return dict(bound.arguments)
    except (TypeError, ValueError):
        return {"args": list(args), **kwargs}


def call_tool(name: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Call a sync tool through the current registry."""
    reg = current_registry()
    if reg is None:
        return fn(*args, **kwargs)
    bound = _bind_args(fn, args, kwargs)
    action, value = reg.resolve(name, bound)
    if action == "value":
        return value
    result = fn(*args, **kwargs)
    reg.record(name, bound, result)
    return result


async def acall_tool(name: str, fn: Callable[..., Awaitable[Any]], *args: Any, **kwargs: Any) -> Any:
    """Call an async tool through the current registry."""
    reg = current_registry()
    if reg is None:
        return await fn(*args, **kwargs)
    bound = _bind_args(fn, args, kwargs)
    action, value = reg.resolve(name, bound)
    if action == "value":
        return value
    result = await fn(*args, **kwargs)
    reg.record(name, bound, result)
    return result


@overload
def tool(fn: Callable[P, R], /) -> Callable[P, R]: ...
@overload
def tool(*, name: str | None = None) -> Callable[[Callable[P, R]], Callable[P, R]]: ...


def tool(fn: Callable[P, R] | None = None, /, *, name: str | None = None) -> Any:
    """Decorator that routes a tool through Prune's record/replay layer.

    Example::

        @prune.tool
        def search(query: str) -> list[str]: ...
    """

    def deco(f: Callable[P, R]) -> Callable[P, R]:
        tool_name = name or f.__name__
        if asyncio.iscoroutinefunction(f):

            @functools.wraps(f)
            async def awrapper(*args: P.args, **kwargs: P.kwargs) -> Any:
                return await acall_tool(tool_name, f, *args, **kwargs)

            awrapper.__prune_tool__ = tool_name  # type: ignore[attr-defined]
            return cast(Callable[P, R], awrapper)

        @functools.wraps(f)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            return cast(R, call_tool(tool_name, f, *args, **kwargs))

        wrapper.__prune_tool__ = tool_name  # type: ignore[attr-defined]
        return wrapper

    if fn is not None:
        return deco(fn)
    return deco
