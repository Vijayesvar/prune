"""Case study: the quickstart swarm from langchain-ai/langgraph-swarm-py (MIT licence).

Alice, an addition expert with an ``add`` tool, and Bob, who speaks like a pirate, can hand the
conversation to each other. The agents, tools and prompts below are the README's quickstart,
unchanged. Only the model is swapped for the one under test (``PRUNE_EXAMPLE_MODEL``, served at
``PRUNE_EXAMPLE_BASE_URL``).

Agents hand off with tools, so Prune cannot rewire around a removed agent: ``build_without``
builds the same swarm without Bob and without Alice's handoff tool to him (``workflow.variant``).
Alice is the default active agent, so she is protected.

Quality: the final answer contains the right sum.
"""
from __future__ import annotations

import os
import re
from typing import Any

from langchain.agents import create_agent
from langgraph_swarm import create_handoff_tool, create_swarm


def _model() -> Any:
    from langchain_openai import ChatOpenAI

    model = os.environ.get("PRUNE_EXAMPLE_MODEL")
    if not model:
        raise RuntimeError("set PRUNE_EXAMPLE_MODEL (and PRUNE_EXAMPLE_BASE_URL for Ollama)")
    base_url = os.environ.get("PRUNE_EXAMPLE_BASE_URL")
    return ChatOpenAI(model=model, base_url=base_url or None, temperature=0,
                      max_tokens=int(os.environ.get("CASE_MAX_TOKENS", "400")))


def add(a: int, b: int) -> int:
    """Add two numbers"""
    return a + b


def _agents(model: Any, removed: frozenset[str]) -> list[Any]:
    alice_tools: list[Any] = [add]
    if "Bob" not in removed:
        alice_tools.append(create_handoff_tool(agent_name="Bob", description="Transfer to Bob"))
    alice = create_agent(model, tools=alice_tools, system_prompt="You are Alice, an addition expert.", name="Alice")
    bob = create_agent(
        model,
        tools=[create_handoff_tool(agent_name="Alice", description="Transfer to Alice, she can help with math")],
        system_prompt="You are Bob, you speak like a pirate.",
        name="Bob",
    )
    return [a for a in (alice, bob) if a.name not in removed]


def build() -> Any:
    """The quickstart swarm (an uncompiled StateGraph)."""
    return create_swarm(_agents(_model(), frozenset()), default_active_agent="Alice")


def build_without(removed: frozenset[str]) -> Any:
    """The same swarm over the agents that remain."""
    return create_swarm(_agents(_model(), frozenset(removed)), default_active_agent="Alice")


_NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def final_answer(output: Any) -> str:
    messages = (output or {}).get("messages") or []
    for m in reversed(messages):
        if isinstance(m, dict) and m.get("type") == "ai" and str(m.get("content") or "").strip():
            return str(m["content"])
    return ""


def score(task: Any, output: Any) -> float:
    """1 when the final answer contains the expected sum, else 0."""
    expected = float((task.expected or {})["answer"])
    for raw in _NUMBER.findall(final_answer(output)):
        try:
            if abs(float(raw.replace(",", "")) - expected) < 0.5:
                return 1.0
        except ValueError:
            continue
    return 0.0
