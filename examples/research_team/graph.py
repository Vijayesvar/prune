"""Research team example (LangGraph): two researchers overlap, one is enough.

Uses Prune's fake chat model by default. Set ``PRUNE_EXAMPLE_MODEL`` to use a real
OpenAI model through ``langchain-openai``.
"""

from __future__ import annotations

import operator
import os
from typing import Annotated, Any, TypedDict

from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from prune_core.testing.fake_llm import FakeAgent, FakeWorld

WORLD = FakeWorld("research_team", [
    FakeAgent("planner", 0.10, tokens_per_call=150),
    FakeAgent("web_researcher", 0.25, overlaps_with="docs_researcher", tokens_per_call=700, role="researcher"),
    FakeAgent("docs_researcher", 0.25, overlaps_with="web_researcher", tokens_per_call=500, role="researcher"),
    FakeAgent("writer", 0.25, tokens_per_call=400),
    FakeAgent("reviewer", 0.0, tokens_per_call=350),
], base_quality=0.15)


class State(TypedDict, total=False):
    question: str
    notes: Annotated[list[str], operator.add]
    ran: Annotated[list[str], operator.add]
    answer: str


@tool
def web_search(query: str) -> str:
    """Search the web (read-only)."""
    return f"results for {query}"


def _model(agent: str) -> Any:
    if os.environ.get("PRUNE_EXAMPLE_MODEL"):
        from langchain_openai import ChatOpenAI

        max_tokens = os.environ.get("PRUNE_EXAMPLE_MAX_TOKENS")
        return ChatOpenAI(model=os.environ["PRUNE_EXAMPLE_MODEL"], temperature=0,
                          base_url=os.environ.get("PRUNE_EXAMPLE_BASE_URL") or None,
                          max_tokens=int(max_tokens) if max_tokens else None)
    return WORLD.langchain_model(agent)


def _step(agent: str, prompt: str) -> dict[str, Any]:
    msg = _model(agent).invoke(prompt)
    return {"notes": [str(msg.content)], "ran": [agent]}


def planner(state: State) -> dict[str, Any]:
    """Break the question into research steps."""
    return _step("planner", f"Plan research for: {state['question']}")


def web_researcher(state: State) -> dict[str, Any]:
    """Research on the web."""
    hits = web_search.invoke({"query": state["question"]})
    return _step("web_researcher", f"Summarise {hits}")


def docs_researcher(state: State) -> dict[str, Any]:
    """Research internal documents."""
    return _step("docs_researcher", f"Search docs for {state['question']}")


def writer(state: State) -> dict[str, Any]:
    """Write the answer."""
    out = _step("writer", "Write an answer from: " + " | ".join(state.get("notes", [])))
    out["answer"] = out["notes"][0]
    return out


def reviewer(state: State) -> dict[str, Any]:
    """Proofread the answer."""
    return _step("reviewer", f"Review: {state.get('answer', '')}")


def route_after_writer(state: State) -> str:
    return "review"


def build_graph() -> StateGraph:
    """Return the uncompiled graph builder (what Prune's target points at)."""
    g = StateGraph(State)
    g.add_node("planner", planner)
    g.add_node("web_researcher", web_researcher)
    g.add_node("docs_researcher", docs_researcher)
    g.add_node("writer", writer)
    g.add_node("reviewer", reviewer)
    g.add_edge(START, "planner")
    g.add_edge("planner", "web_researcher")
    g.add_edge("web_researcher", "docs_researcher")
    g.add_edge("docs_researcher", "writer")
    g.add_conditional_edges("writer", route_after_writer, {"review": "reviewer", "done": END})
    g.add_edge("reviewer", END)
    return g


def score(task: Any, output: Any) -> float:
    """Quality from which agents ran (fake model) or keyword match (real model)."""
    if os.environ.get("PRUNE_EXAMPLE_MODEL"):
        kws = (task.expected or {}).get("keywords", [])
        ans = str((output or {}).get("answer", "")).lower()
        return sum(k in ans for k in kws) / len(kws) if kws else 0.0
    return WORLD.quality_of(list((output or {}).get("ran", [])))
