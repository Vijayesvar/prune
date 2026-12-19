"""The support team on the OpenAI Agents SDK: triage hands off down a chain; the reviewer adds nothing.

Uses Prune's fake model by default; set ``PRUNE_EXAMPLE_MODEL`` to use a real OpenAI model.
"""

from __future__ import annotations

import os
from typing import Any

from agents import Agent
from prune_core.testing.fake_llm import FakeAgent, FakeWorld

WORLD = FakeWorld("support_agents", [
    FakeAgent("triage", 0.10, tokens_per_call=120),
    FakeAgent("researcher", 0.30, tokens_per_call=600),
    FakeAgent("writer", 0.30, tokens_per_call=400),
    FakeAgent("reviewer", 0.0, tokens_per_call=450),
], base_quality=0.3)


def _model(name: str) -> Any:
    if os.environ.get("PRUNE_EXAMPLE_MODEL"):
        base_url = os.environ.get("PRUNE_EXAMPLE_BASE_URL")
        if not base_url:
            return os.environ["PRUNE_EXAMPLE_MODEL"]
        # OpenAI-compatible server (Ollama, vLLM, ...): these speak Chat Completions, not Responses.
        from agents import OpenAIChatCompletionsModel
        from openai import AsyncOpenAI

        return OpenAIChatCompletionsModel(model=os.environ["PRUNE_EXAMPLE_MODEL"],
                                          openai_client=AsyncOpenAI(base_url=base_url))
    from prune_openai_agents.testing import FakeAgentsModel

    return FakeAgentsModel(WORLD.name, name)


def build_agent() -> Agent:
    """Return the starting agent (what Prune's target points at)."""
    reviewer = Agent(name="reviewer", instructions="Proofread the reply and return it.",
                     handoff_description="proofreads replies", model=_model("reviewer"))
    writer = Agent(name="writer", instructions="Write the customer reply, then hand off for review.",
                   handoff_description="writes replies", handoffs=[reviewer], model=_model("writer"))
    researcher = Agent(name="researcher", instructions="Find the facts, then hand off to the writer.",
                       handoff_description="finds facts", handoffs=[writer], model=_model("researcher"))
    return Agent(name="triage", instructions="Read the message and hand off to research.",
                 handoffs=[researcher], model=_model("triage"))


def score(task: Any, output: Any) -> float:
    """Fake quality from the agents that ran."""
    from prune_openai_agents.testing import ran_from_output

    text = str((output or {}).get("final_output", ""))
    if os.environ.get("PRUNE_EXAMPLE_MODEL"):
        kws = (task.expected or {}).get("keywords", [])
        return sum(k in text.lower() for k in kws) / len(kws) if kws else 0.0
    return WORLD.quality_of(ran_from_output(text))
