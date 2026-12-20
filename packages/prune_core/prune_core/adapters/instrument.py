"""Usage capture for the OpenAI, Anthropic and LiteLLM clients (spec 7.2).

:func:`instrument_clients` wraps the clients' create methods once per process. The
wrappers read token usage from responses and record it into the running trial's
collector, attributed to the agent set by :func:`prune_core.adapters.base.track`.
Outside an audit they only call through.
"""

from __future__ import annotations

import functools
import importlib
import time
from collections.abc import Callable
from typing import Any

from prune_core.adapters.base import current_collector, current_seed, swapped_model

_done: set[str] = set()

# (module, class, attribute, usage reader)
_TARGETS: list[tuple[str, str | None, str, str]] = [
    ("openai.resources.chat.completions", "Completions", "create", "openai"),
    ("openai.resources.chat.completions", "AsyncCompletions", "create", "openai"),
    ("openai.resources.responses", "Responses", "create", "openai_responses"),
    ("openai.resources.responses", "AsyncResponses", "create", "openai_responses"),
    ("anthropic.resources.messages", "Messages", "create", "anthropic"),
    ("anthropic.resources.messages", "AsyncMessages", "create", "anthropic"),
    ("litellm", None, "completion", "openai"),
    ("litellm", None, "acompletion", "openai"),
]


def read_usage(resp: Any, kind: str) -> tuple[int, int]:
    """Return ``(tokens_in, tokens_out)`` from a response object or dict."""
    usage = resp.get("usage") if isinstance(resp, dict) else getattr(resp, "usage", None)
    if usage is None:
        return 0, 0

    def g(name: str) -> int:
        v = usage.get(name) if isinstance(usage, dict) else getattr(usage, name, None)
        return int(v or 0)

    if kind == "anthropic":
        return g("input_tokens"), g("output_tokens")
    if kind == "openai_responses":
        return g("input_tokens"), g("output_tokens")
    return g("prompt_tokens"), g("completion_tokens")


def _model_of(resp: Any, kwargs: dict[str, Any]) -> str:
    m = resp.get("model") if isinstance(resp, dict) else getattr(resp, "model", None)
    return str(m or kwargs.get("model") or "unknown")


def wrap(fn: Callable[..., Any], kind: str) -> Callable[..., Any]:
    """Wrap a sync or async client method so its usage is recorded."""
    import asyncio

    if getattr(fn, "__prune_wrapped__", False):
        return fn

    def _inject_seed(kwargs: dict[str, Any]) -> None:
        seed = current_seed()
        if seed is not None and kind == "openai" and "seed" not in kwargs:
            kwargs["seed"] = seed
        swap = swapped_model()
        if swap and "model" in kwargs:
            kwargs["model"] = swap

    if asyncio.iscoroutinefunction(fn):

        @functools.wraps(fn)
        async def awrapped(*args: Any, **kwargs: Any) -> Any:
            col = current_collector()
            if col is not None:
                _inject_seed(kwargs)
            start = time.perf_counter()
            resp = await fn(*args, **kwargs)
            if col is not None and not kwargs.get("stream"):
                tin, tout = read_usage(resp, kind)
                col.record(_model_of(resp, kwargs), tin, tout, (time.perf_counter() - start) * 1000)
            return resp

        awrapped.__prune_wrapped__ = True  # type: ignore[attr-defined]
        return awrapped

    @functools.wraps(fn)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        col = current_collector()
        if col is not None:
            _inject_seed(kwargs)
        start = time.perf_counter()
        resp = fn(*args, **kwargs)
        if col is not None and not kwargs.get("stream"):
            tin, tout = read_usage(resp, kind)
            col.record(_model_of(resp, kwargs), tin, tout, (time.perf_counter() - start) * 1000)
        return resp

    wrapped.__prune_wrapped__ = True  # type: ignore[attr-defined]
    return wrapped


def instrument_clients(only_loaded: bool = True) -> list[str]:
    """Patch client classes once. Returns the newly patched targets.

    With ``only_loaded`` (the default) only modules the user's code already imported are
    patched, so Prune never pays for importing SDKs the workflow does not use.
    """
    import sys

    patched: list[str] = []
    for module_name, cls_name, attr, kind in _TARGETS:
        key = f"{module_name}.{cls_name}.{attr}"
        if key in _done:
            continue
        if only_loaded and module_name.split(".")[0] not in sys.modules:
            continue
        try:
            mod = importlib.import_module(module_name)
        except Exception:  # noqa: BLE001 - optional dependency
            continue
        owner: Any = getattr(mod, cls_name, None) if cls_name else mod
        if owner is None or not hasattr(owner, attr):
            continue
        setattr(owner, attr, wrap(getattr(owner, attr), kind))
        _done.add(key)
        patched.append(key)
    return patched
