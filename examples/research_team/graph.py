"""Research team example (LangGraph): two researchers overlap, one is enough.

Uses Prune's fake chat model by default. With ``PRUNE_EXAMPLE_MODEL`` set (a real model through
``langchain-openai``), the team answers questions about a fictional database from two sources
that hold the same facts, web articles and internal docs (``lumen_corpus.py``):
``prune audit -c prune.real.yaml``.
"""

from __future__ import annotations

import operator
import os
from typing import Annotated, Any, TypedDict

import lumen_corpus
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


def _real() -> bool:
    return bool(os.environ.get("PRUNE_EXAMPLE_MODEL"))


@tool
def web_search(query: str) -> str:
    """Search the web (read-only)."""
    if _real():
        return lumen_corpus.search(lumen_corpus.WEB, query)
    return f"results for {query}"


@tool
def docs_search(query: str) -> str:
    """Search the internal documentation (read-only)."""
    return lumen_corpus.search(lumen_corpus.DOCS, query)


def _notes(state: State) -> str:
    return "\n".join(state.get("notes", [])) or "(no research notes)"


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
    if _real():
        out = _step("planner", "In one sentence, say which facts must be found to answer this question about "
                               f"the Lumen DB database: {state['question']}")
        out["notes"] = [f"[plan] {out['notes'][0]}"]
        return out
    return _step("planner", f"Plan research for: {state['question']}")


def _research(agent: str, source: str, hits: str, state: State) -> dict[str, Any]:
    out = _step(agent, f"Question: {state['question']}\n\nSearch results from {source}:\n{hits}\n\n"
                       "Quote the facts from these results that answer the question, with exact numbers and "
                       "names. If they do not answer it, say 'nothing found'.")
    out["notes"] = [f"[{source}] {out['notes'][0]}"]
    return out


def web_researcher(state: State) -> dict[str, Any]:
    """Research on the web."""
    hits = web_search.invoke({"query": state["question"]})
    if _real():
        return _research("web_researcher", "the web", hits, state)
    return _step("web_researcher", f"Summarise {hits}")


def docs_researcher(state: State) -> dict[str, Any]:
    """Research internal documents."""
    if _real():
        return _research("docs_researcher", "the internal docs", docs_search.invoke({"query": state["question"]}),
                         state)
    return _step("docs_researcher", f"Search docs for {state['question']}")


def writer(state: State) -> dict[str, Any]:
    """Write the answer."""
    if _real():
        out = _step("writer", f"Question: {state['question']}\n\nResearch notes:\n{_notes(state)}\n\n"
                              "Answer the question in one or two sentences using only the research notes. "
                              "If the notes do not contain the answer, say that you don't know.")
        out["answer"] = out["notes"][0]
        return out
    out = _step("writer", "Write an answer from: " + " | ".join(state.get("notes", [])))
    out["answer"] = out["notes"][0]
    return out


def reviewer(state: State) -> dict[str, Any]:
    """Proofread the answer."""
    if _real():
        out = _step("reviewer", f"Question: {state['question']}\n\nResearch notes:\n{_notes(state)}\n\n"
                                f"Draft answer: {state.get('answer', '')}\n\nCheck the draft against the notes "
                                "and fix any mistake. Reply with the final answer only.")
        out["answer"] = out["notes"][0]
        return out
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
    """Quality from which agents ran (fake model) or the facts the answer must contain (real model)."""
    if _real():
        expected = task.expected or {}
        must = expected.get("must_include") or expected.get("keywords") or []
        ans = str((output or {}).get("answer", "")).lower()
        return sum(m.lower() in ans for m in must) / len(must) if must else 0.0
    return WORLD.quality_of(list((output or {}).get("ran", [])))
