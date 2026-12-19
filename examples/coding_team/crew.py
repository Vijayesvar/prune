"""Coding team example (CrewAI): planner, coder, tester, critic. The critic adds nothing.

Agents and tasks live in config/*.yaml, so Prune can write slimmer YAML files.
Runs on Prune's fake LLM by default; set ``PRUNE_EXAMPLE_MODEL`` to use a real model.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from crewai import Agent, Crew, Process, Task
from prune_core.testing.fake_llm import FakeAgent, FakeWorld

HERE = Path(__file__).parent
WORLD = FakeWorld("coding_team", [
    FakeAgent("planner", 0.15, tokens_per_call=200),
    FakeAgent("coder", 0.35, tokens_per_call=900),
    FakeAgent("tester", 0.20, tokens_per_call=500),
    FakeAgent("critic", 0.0, tokens_per_call=400),
], base_quality=0.3)


def _llm(agent: str) -> Any:
    model = os.environ.get("PRUNE_EXAMPLE_MODEL")
    if model:
        from crewai import LLM

        base_url = os.environ.get("PRUNE_EXAMPLE_BASE_URL")
        max_tokens = os.environ.get("PRUNE_EXAMPLE_MAX_TOKENS")
        # An OpenAI-compatible server (Ollama, vLLM, ...) is addressed as openai/<model> plus base_url.
        return LLM(model=f"openai/{model}" if base_url else model, base_url=base_url or None,
                   temperature=0, max_tokens=int(max_tokens) if max_tokens else None)
    from prune_crewai.testing import FakeCrewLLM

    return FakeCrewLLM(WORLD.name, agent)


def build_crew() -> Crew:
    """Build the crew from YAML (what Prune's target points at)."""
    agents_cfg = yaml.safe_load((HERE / "config" / "agents.yaml").read_text())
    tasks_cfg = yaml.safe_load((HERE / "config" / "tasks.yaml").read_text())
    agents = {k: Agent(**v, llm=_llm(k), allow_delegation=False, verbose=False) for k, v in agents_cfg.items()}
    tasks: dict[str, Task] = {}
    for k, v in tasks_cfg.items():
        ctx = [tasks[c] for c in v.get("context", [])]
        kwargs = {"description": v["description"], "expected_output": v["expected_output"],
                  "agent": agents[v["agent"]]}
        if ctx:
            kwargs["context"] = ctx
        tasks[k] = Task(**kwargs)
    return Crew(name="coding_team", agents=list(agents.values()), tasks=list(tasks.values()),
                process=Process.sequential, verbose=False)


def score(task: Any, output: Any) -> float:
    """Fake quality from which agents ran; keyword match for a real model."""
    if os.environ.get("PRUNE_EXAMPLE_MODEL"):
        kws = (task.expected or {}).get("keywords", [])
        raw = str((output or {}).get("raw", "")).lower()
        return sum(k in raw for k in kws) / len(kws) if kws else 0.0
    return WORLD.quality_of(list((output or {}).get("agents", [])))
