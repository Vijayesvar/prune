"""LangGraph adapter: the research_team example end to end on the fake provider."""

from __future__ import annotations

import asyncio
import importlib
import shutil
import sys
from pathlib import Path

import pytest

pytest.importorskip("langgraph")

from prune_core.adapters.base import RunContext, UsageCollector  # noqa: E402
from prune_core.config import load_config  # noqa: E402
from prune_core.cost import Pricer  # noqa: E402
from prune_core.datasets import load_jsonl  # noqa: E402
from prune_core.engine import Audit  # noqa: E402
from prune_core.mocking import FixtureStore, ToolRegistry  # noqa: E402
from prune_core.models import END, Task, Verdict  # noqa: E402
from prune_core.store import Store  # noqa: E402
from prune_langgraph import LangGraphAdapter  # noqa: E402
from prune_langgraph.patch import rewrite_source  # noqa: E402

EX = Path(__file__).resolve().parents[1] / "examples" / "research_team"


@pytest.fixture
def example(tmp_path, monkeypatch):
    dst = tmp_path / "research_team"
    shutil.copytree(EX, dst, ignore=shutil.ignore_patterns(".prune", "__pycache__"))
    monkeypatch.syspath_prepend(str(dst))
    sys.modules.pop("graph", None)
    graph = importlib.import_module("graph")
    cfg = load_config(dst / "prune.yaml")
    return cfg, graph


def test_discover(example):
    cfg, graph = example
    wf = LangGraphAdapter(cfg.workflow).discover(graph.build_graph)
    assert wf.agent_ids == ["planner", "web_researcher", "docs_researcher", "writer", "reviewer"]
    assert wf.entry == "planner"
    assert ("writer", "reviewer") in wf.edges and ("writer", END) in wf.edges
    assert wf.agent("web_researcher").tools == ("web_search",)


def test_every_single_removal_runs(example):
    cfg, graph = example
    ad = LangGraphAdapter(cfg.workflow)
    wf = ad.discover(graph.build_graph)
    for agent in wf.agent_ids:
        reasons = ad.validate_removal(wf, frozenset({agent}))
        if agent == "planner":
            assert reasons == ["planner is protected"]
            continue
        assert reasons == []
        runnable = ad.build_variant(graph.build_graph, frozenset({agent}))
        ctx = RunContext(tools=ToolRegistry("t1", FixtureStore(), mode="record"), usage=UsageCollector(Pricer()))
        out = asyncio.run(ad.run(runnable, Task(id="t1", input={"question": "q"}), ctx))
        assert out.error is None, out.error
        assert agent not in out.output["ran"]
        assert {c.agent_id for c in out.calls} == set(out.output["ran"])
        assert all(c.cost_usd and c.cost_usd > 0 for c in out.calls)


def test_invalid_removal_reported_not_crashed(example):
    cfg, graph = example
    ad = LangGraphAdapter(cfg.workflow)
    wf = ad.discover(graph.build_graph)
    assert ad.validate_removal(wf, frozenset(wf.agent_ids))
    assert ad.validate_removal(wf, frozenset({"nope"}))
    # A compiled graph is read through the builder it keeps.
    assert ad.discover(lambda: graph.build_graph().compile()).agent_ids == wf.agent_ids
    with pytest.raises(TypeError):
        ad.discover(lambda: {"not": "a graph"})


def test_tool_record_and_replay(example):
    cfg, graph = example
    ad = LangGraphAdapter(cfg.workflow)
    store = FixtureStore()
    runnable = ad.build_variant(graph.build_graph, frozenset())
    rec = ToolRegistry("t1", store, mode="record")
    asyncio.run(ad.run(runnable, Task(id="t1", input={"question": "q"}),
                       RunContext(tools=rec, usage=UsageCollector(Pricer()))))
    assert rec.calls == 1 and len(store) == 1
    rep = ToolRegistry("t1", store, mode="replay")
    asyncio.run(ad.run(runnable, Task(id="t1", input={"question": "q"}),
                       RunContext(tools=rep, usage=UsageCollector(Pricer()))))
    assert rep.calls == 1 and rep.misses == 0


def test_audit_end_to_end(example, tmp_path):
    cfg, graph = example
    # 150 tasks (120 search, 30 held out) and a 10-point margin: enough for the deterministic fake
    # team to keep the writer (-0.25) and confirm the reviewer cut on held-out tasks.
    exp = cfg.experiment.model_copy(update={"bootstrap_resamples": 1000, "equivalence_margin": 0.1})
    cfg = cfg.model_copy(update={"experiment": exp})
    audit = Audit(config=cfg, adapter=LangGraphAdapter(cfg.workflow), target=graph.build_graph,
                  tasks=load_jsonl(cfg.resolve("tasks.jsonl"))[:150], store=Store(tmp_path / "s.sqlite"))
    result = asyncio.run(audit.run())
    assert result.finding("writer").verdict is Verdict.KEEP
    assert result.finding("writer").quality_delta.point == pytest.approx(-0.25)
    assert result.finding("reviewer").verdict is Verdict.SAFE_TO_CUT
    assert "reviewer" in result.recommended.removed
    # Overlapping researchers: at most one is cut.
    assert len(result.recommended.removed & {"web_researcher", "docs_researcher"}) == 1
    patch = LangGraphAdapter(cfg.workflow).slim_outputs(cfg, result)["langgraph.patch"]
    assert '-    g.add_node("reviewer", reviewer)' in patch
    assert '{"review": END, "done": END}' in patch


def test_rewrite_source_entry_and_fanout(example):
    cfg, graph = example
    wf = LangGraphAdapter(cfg.workflow).discover(graph.build_graph)
    src = 'g.set_entry_point("planner")\ng.add_edge("planner", "writer")\n'
    out = rewrite_source(src, wf, frozenset({"planner"}))
    assert 'g.set_entry_point("web_researcher")' in out
    assert rewrite_source("x = 1\n", wf, frozenset({"planner"})) is None


def test_rewire_two_removed_nodes_behind_unmapped_conditional():
    """Each removed node keeps its own successor when a router returns node names directly."""
    from typing import TypedDict

    from langgraph.graph import END as LG_END
    from langgraph.graph import StateGraph
    from prune_langgraph import rewire_builder

    class S(TypedDict):
        n: int
        path: list[str]

    def step(name):
        return lambda s: {"path": s["path"] + [name]}

    def route(s):
        return "x" if s["n"] > 0 else "y"

    b = StateGraph(S)
    for name in ("a", "x", "y", "z"):
        b.add_node(name, step(name))
    b.set_entry_point("a")
    b.add_conditional_edges("a", route)
    b.add_edge("x", LG_END)
    b.add_edge("y", "z")
    b.add_edge("z", LG_END)

    g = rewire_builder(b, frozenset({"x", "y"})).compile()
    assert g.invoke({"n": 1, "path": []})["path"] == ["a"]          # x -> END
    assert g.invoke({"n": 0, "path": []})["path"] == ["a", "z"]     # y -> z


def _handoff_graph():
    from langgraph.graph import END as LG_END
    from langgraph.graph import START, MessagesState, StateGraph
    from langgraph.types import Command

    def supervisor(state: MessagesState) -> Command:
        return Command(goto="math_expert")

    def worker(state: MessagesState) -> dict:
        return {"messages": []}

    b = StateGraph(MessagesState)
    b.add_node("supervisor", supervisor, destinations=("research_expert", "math_expert", LG_END))
    b.add_node("research_expert", worker)
    b.add_node("math_expert", worker)
    b.add_edge(START, "supervisor")
    b.add_edge("research_expert", "supervisor")
    b.add_edge("math_expert", "supervisor")
    return b


def test_handoff_destinations_are_edges_and_need_a_variant():
    from prune_core.config import WorkflowConfig

    adapter = LangGraphAdapter(WorkflowConfig(adapter="langgraph", target="m:f", protected=["supervisor"]))
    wf = adapter.discover(_handoff_graph())
    assert ("supervisor", "math_expert") in wf.edges
    assert ("supervisor", "research_expert") in wf.edges
    reasons = adapter.validate_removal(wf, frozenset({"math_expert"}))
    assert any("workflow.variant" in r for r in reasons)

    with_variant = LangGraphAdapter(WorkflowConfig(adapter="langgraph", target="m:f", variant="m:g"))
    wf2 = with_variant.discover(_handoff_graph())
    assert not with_variant.validate_removal(wf2, frozenset({"math_expert"}))


def test_calls_inside_subgraphs_count_for_the_top_level_node():
    from prune_langgraph import top_level_node

    assert top_level_node({"langgraph_node": "agent",
                           "langgraph_checkpoint_ns": "math_expert:1f0|agent:2a1"}) == "math_expert"
    assert top_level_node({"langgraph_node": "writer", "langgraph_checkpoint_ns": "writer:9c3"}) == "writer"
    assert top_level_node({"langgraph_node": "writer"}) == "writer"
    assert top_level_node(None) == "unknown"


def test_current_node_names_the_running_node():
    """The cheaper-model test needs to know which node made a model call."""
    from typing import TypedDict

    from langgraph.graph import END as G_END
    from langgraph.graph import START as G_START
    from langgraph.graph import StateGraph
    from prune_langgraph import current_node

    class S(TypedDict):
        who: str

    def alpha(state: S) -> S:
        return {"who": current_node() or ""}

    g = StateGraph(S)
    g.add_node("alpha", alpha)
    g.add_edge(G_START, "alpha")
    g.add_edge("alpha", G_END)
    assert g.compile().invoke({"who": ""})["who"] == "alpha"
    assert current_node() is None
