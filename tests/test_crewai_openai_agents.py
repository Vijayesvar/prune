"""CrewAI and OpenAI Agents SDK adapters on the fake provider."""

from __future__ import annotations

import asyncio
import importlib
import shutil
import sys
from pathlib import Path

import pytest
from prune_core.adapters.base import RunContext, UsageCollector
from prune_core.config import load_config
from prune_core.cost import Pricer
from prune_core.datasets import load_jsonl
from prune_core.engine import Audit
from prune_core.mocking import FixtureStore, ToolRegistry
from prune_core.models import END, Task, Verdict
from prune_core.store import Store

ROOT = Path(__file__).resolve().parents[1] / "examples"


def _load(tmp_path, monkeypatch, example, module, config="prune.yaml"):
    dst = tmp_path / example
    shutil.copytree(ROOT / example, dst, ignore=shutil.ignore_patterns(".prune", "__pycache__"))
    monkeypatch.syspath_prepend(str(dst))
    sys.modules.pop(module, None)
    mod = importlib.import_module(module)
    return load_config(dst / config), mod


def _ctx():
    return RunContext(tools=ToolRegistry("t", FixtureStore()), usage=UsageCollector(Pricer()), timeout_s=60)


def _audit(cfg, adapter, target, tmp_path, n=29, margin=0.2):
    # 29 tasks: under the 30 needed for a held-out check, so the search tasks are reused for the
    # final check. A deterministic fake team on 29 tasks can rule out a drop of ~15 points, hence
    # the 20-point margin.
    exp = cfg.experiment.model_copy(update={"bootstrap_resamples": 1000, "equivalence_margin": margin})
    cfg = cfg.model_copy(update={"experiment": exp})
    tasks = load_jsonl(cfg.resolve(cfg.dataset.path))[:n]
    return asyncio.run(Audit(config=cfg, adapter=adapter, target=target, tasks=tasks,
                             store=Store(tmp_path / "s.sqlite")).run())


# ------------------------------------------------------------------ CrewAI


@pytest.fixture
def crew_example(tmp_path, monkeypatch):
    pytest.importorskip("crewai")
    return _load(tmp_path, monkeypatch, "coding_team", "crew")


def test_crewai_discover_and_variants(crew_example):
    from prune_crewai import CrewAIAdapter

    cfg, mod = crew_example
    ad = CrewAIAdapter(cfg.workflow)
    wf = ad.discover(mod.build_crew)
    assert wf.agent_ids == ["planner", "coder", "tester", "critic"]
    assert wf.edges == [("planner", "coder"), ("coder", "tester"), ("tester", "critic"), ("critic", END)]
    assert ad.validate_removal(wf, frozenset({"coder"})) == ["coder is protected"]
    for agent in ("planner", "tester", "critic"):
        assert ad.validate_removal(wf, frozenset({agent})) == []
        out = asyncio.run(ad.run(ad.build_variant(mod.build_crew, frozenset({agent})), Task(
            id="t", input={"request": "add x"}), _ctx()))
        assert out.error is None, out.error
        assert agent not in out.output["agents"]
        assert {c.agent_id for c in out.calls} == set(out.output["agents"])
    # Context of a removed task is passed on: without the tester, critique still sees the code.
    crew = ad._slim(mod.build_crew, frozenset({"tester"}))
    critique = crew.tasks[-1]
    assert [t.description for t in critique.context] == ["Implement the plan"]
    assert ad.validate_removal(wf, frozenset({"nope"}))
    with pytest.raises(TypeError):
        ad.discover(lambda: 5)


def test_crewai_audit_and_yaml(crew_example, tmp_path):
    from prune_crewai import CrewAIAdapter

    cfg, mod = crew_example
    ad = CrewAIAdapter(cfg.workflow)
    result = _audit(cfg, ad, mod.build_crew, tmp_path, n=20, margin=0.25)  # CrewAI is slow per task
    assert result.finding("critic").verdict is Verdict.SAFE_TO_CUT
    assert not result.finding("tester").verdict.is_cuttable  # worth 0.2: too close to the margin to call
    assert result.recommended.removed == frozenset({"critic"})
    files = ad.slim_outputs(cfg, result)
    assert "critic:" not in files["agents.yaml"] and "critique:" not in files["tasks.yaml"]


def test_crewai_hierarchical(crew_example):
    from crewai import Process
    from prune_crewai import CrewAIAdapter

    cfg, mod = crew_example
    from prune_crewai.testing import FakeCrewLLM

    def hier():
        c = mod.build_crew()
        return c.model_copy(update={"process": Process.hierarchical, "manager_llm": FakeCrewLLM(mod.WORLD.name, "m")})

    ad = CrewAIAdapter(cfg.workflow)
    wf = ad.discover(hier)
    assert wf.entry == "manager" and wf.agent("manager").protected
    assert ("manager", "critic") in wf.edges


# ------------------------------------------------------------------ OpenAI Agents SDK


@pytest.fixture
def agents_example(tmp_path, monkeypatch):
    pytest.importorskip("agents")
    return _load(tmp_path, monkeypatch, "support_team", "agents_app", "prune.openai_agents.yaml")


def test_openai_agents_discover_variants_and_apply(agents_example, tmp_path):
    import yaml
    from prune_openai_agents import OpenAIAgentsAdapter, handoff_targets

    import prune

    cfg, mod = agents_example
    ad = OpenAIAgentsAdapter(cfg.workflow)
    wf = ad.discover(mod.build_agent)
    assert wf.agent_ids == ["triage", "researcher", "writer", "reviewer"]
    assert ("writer", "reviewer") in wf.edges and ("reviewer", END) in wf.edges
    for agent in wf.agent_ids:
        reasons = ad.validate_removal(wf, frozenset({agent}))
        assert reasons == []
        out = asyncio.run(ad.run(ad.build_variant(mod.build_agent, frozenset({agent})),
                                 Task(id="t", input={"message": "hi"}), _ctx()))
        assert out.error is None, out.error
        assert agent not in out.output["final_output"]
        assert {c.agent_id for c in out.calls} == set(out.output["final_output"][4:].split(","))
    # Removing the researcher hands triage straight to the writer.
    slim = ad.build_variant(mod.build_agent, frozenset({"researcher"}))
    assert [a.name for a in handoff_targets(slim)] == ["writer"]
    lock = tmp_path / "prune.lock.yaml"
    lock.write_text(yaml.safe_dump({"excluded_agents": ["reviewer"]}))
    applied = prune.apply(mod.build_agent(), lock)
    writer = handoff_targets(handoff_targets(applied)[0])[0]
    assert handoff_targets(writer) == []
    assert prune.excluded_agents(lock) == {"reviewer"}
    assert prune.load_lock(tmp_path / "missing.yaml") == {"excluded_agents": []}


def test_openai_agents_audit(agents_example, tmp_path):
    from prune_openai_agents import OpenAIAgentsAdapter

    cfg, mod = agents_example
    result = _audit(cfg, OpenAIAgentsAdapter(cfg.workflow), mod.build_agent, tmp_path)
    assert result.finding("reviewer").verdict is Verdict.SAFE_TO_CUT
    assert result.finding("researcher").verdict is Verdict.KEEP
    assert result.recommended.removed == frozenset({"reviewer"})
    assert result.baseline.cost_share["reviewer"] > 0.2


def test_crewai_shared_llm_counts_each_agent(crew_example):
    """Agents that share one LLM object still get their own token counts."""
    from prune_crewai import CrewAIAdapter
    from prune_crewai.testing import FakeCrewLLM

    cfg, mod = crew_example
    ad = CrewAIAdapter(cfg.workflow)

    def shared():
        crew = mod.build_crew()
        llm = FakeCrewLLM(mod.WORLD.name, "coder")
        for a in crew.agents:
            a.llm = llm
        return crew

    crew = shared()
    out = asyncio.run(ad.run(crew, Task(id="t", input={"request": "add x"}), _ctx()))
    assert out.error is None, out.error
    assert len({id(a.llm) for a in crew.agents}) == 4  # a copy each, with its own counter
    tokens: dict[str, int] = {}
    for c in out.calls:
        tokens[c.agent_id] = tokens.get(c.agent_id, 0) + c.tokens_out
    assert set(tokens) == {"planner", "coder", "tester", "critic"}
    assert len(set(tokens.values())) == 1  # same fake model, one call each: equal, and none dropped


def test_model_swaps_reach_each_framework(crew_example, agents_example):
    """The cheaper-model test switches one agent's model; usage shows the new model."""
    from prune_crewai import CrewAIAdapter
    from prune_openai_agents import OpenAIAgentsAdapter

    cfg, mod = crew_example
    ad = CrewAIAdapter(cfg.workflow)
    ctx = _ctx()
    ctx.models = {"tester": "fake-mini"}
    out = asyncio.run(ad.run(ad.build_variant(mod.build_crew, frozenset()), Task(id="t", input={"request": "x"}), ctx))
    assert out.error is None, out.error
    models = {c.agent_id: c.model for c in out.calls}
    assert models["tester"] == "fake-mini" and models["coder"] != "fake-mini"

    cfg, mod = agents_example
    ad2 = OpenAIAgentsAdapter(cfg.workflow)
    ctx = _ctx()
    ctx.models = {"writer": "fake-mini"}
    out = asyncio.run(ad2.run(ad2.build_variant(mod.build_agent, frozenset()), Task(id="t", input={"message": "hi"}),
                              ctx))
    assert out.error is None, out.error
    models = {c.agent_id: c.model for c in out.calls}
    assert models["writer"] == "fake-mini" and models["triage"] == "fake-model"
