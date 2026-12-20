"""Case study: the quickstart team from langchain-ai/langgraph-supervisor-py (MIT licence).

A supervisor routes questions to a research expert (a web search tool that returns 2024 FAANG
headcounts) and a math expert (add and multiply tools). The agents, tools and prompts below are
the README's quickstart, unchanged. Only the model is swapped for the one under test
(``PRUNE_EXAMPLE_MODEL``, served at ``PRUNE_EXAMPLE_BASE_URL``).

The supervisor hands off with tools, so Prune cannot rewire around a removed agent:
``build_without`` builds the same supervisor over the remaining agents (``workflow.variant``).
Quality: the final answer contains the right number (within 0.1%).
"""

from __future__ import annotations

import os
import re
from typing import Any

from langgraph.prebuilt import create_react_agent
from langgraph_supervisor import create_supervisor

SUPERVISOR_PROMPT = (
    "You are a team supervisor managing a research expert and a math expert. "
    "For current events, use research_agent. "
    "For math problems, use math_agent."
)


def _model() -> Any:
    from langchain_openai import ChatOpenAI

    model = os.environ.get("PRUNE_EXAMPLE_MODEL")
    if not model:
        raise RuntimeError("set PRUNE_EXAMPLE_MODEL (and PRUNE_EXAMPLE_BASE_URL for Ollama)")
    base_url = os.environ.get("PRUNE_EXAMPLE_BASE_URL")
    return ChatOpenAI(model=model, base_url=base_url or None, temperature=0,
                      max_tokens=int(os.environ.get("CASE_MAX_TOKENS", "400")))


def add(a: float, b: float) -> float:
    """Add two numbers."""
    return a + b


def multiply(a: float, b: float) -> float:
    """Multiply two numbers."""
    return a * b


def web_search(query: str) -> str:
    """Search the web for information."""
    return (
        "Here are the headcounts for each of the FAANG companies in 2024:\n"
        "1. **Facebook (Meta)**: 67,317 employees.\n"
        "2. **Apple**: 164,000 employees.\n"
        "3. **Amazon**: 1,551,000 employees.\n"
        "4. **Netflix**: 14,000 employees.\n"
        "5. **Google (Alphabet)**: 181,269 employees."
    )


def _agents(model: Any) -> list[Any]:
    math_agent = create_react_agent(
        model=model,
        tools=[add, multiply],
        name="math_expert",
        prompt="You are a math expert. Always use one tool at a time.",
    )
    research_agent = create_react_agent(
        model=model,
        tools=[web_search],
        name="research_expert",
        prompt="You are a world class researcher with access to web search. Do not do any math.",
    )
    return [research_agent, math_agent]


def build() -> Any:
    """The quickstart team (an uncompiled StateGraph)."""
    model = _model()
    return create_supervisor(_agents(model), model=model, prompt=SUPERVISOR_PROMPT)


def build_without(removed: frozenset[str]) -> Any:
    """The same supervisor over the agents that remain."""
    model = _model()
    agents = [a for a in _agents(model) if a.name not in removed]
    return create_supervisor(agents, model=model, prompt=SUPERVISOR_PROMPT)


_NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def final_answer(output: Any) -> str:
    messages = (output or {}).get("messages") or []
    for m in reversed(messages):
        if isinstance(m, dict) and m.get("type") == "ai" and str(m.get("content") or "").strip():
            return str(m["content"])
    return ""


def score(task: Any, output: Any) -> float:
    """1 when the final answer contains the expected number (within 0.1%), else 0."""
    expected = float((task.expected or {})["answer"])
    for raw in _NUMBER.findall(final_answer(output)):
        try:
            value = float(raw.replace(",", ""))
        except ValueError:
            continue
        if abs(value - expected) <= max(abs(expected) * 0.001, 0.05):
            return 1.0
    return 0.0
