"""The support team on the OpenAI Agents SDK: triage hands off down a chain; the reviewer adds nothing.

Uses Prune's fake model by default. With ``PRUNE_EXAMPLE_MODEL`` set, the agents answer the
realistic emails in ``tasks.real.jsonl``: ``prune audit -c prune.openai_agents.real.yaml``.
"""

from __future__ import annotations

import os
from typing import Any

import support_domain as domain
from agents import Agent, function_tool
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


@function_tool
def lookup_order(order_id: str) -> str:
    """Look up an order by its number. Read-only."""
    return str(domain.lookup(order_id))


def _build_real() -> Agent:
    reviewer = Agent(
        name="reviewer", handoff_description="proofreads replies", model=_model("reviewer"),
        instructions="Proofread the customer reply you were given. Fix grammar and tone only; keep every "
                     "fact and the final DECISION line. Output the full corrected reply and nothing else.")
    writer = Agent(
        name="writer", handoff_description="writes the reply to the customer", handoffs=[reviewer],
        model=_model("writer"),
        instructions="You write the reply email to the customer of an online shop, using the order facts in "
                     "the conversation and this policy:\n\n" + domain.POLICY + "\n\nBe friendly, short and "
                     "specific (prices, tracking numbers, time frames). " + domain.DECISION_INSTRUCTION
                     + " If a reviewer is available, hand the reply to the reviewer.")
    researcher = Agent(
        name="researcher", handoff_description="looks up the order", handoffs=[writer], tools=[lookup_order],
        model=_model("researcher"),
        instructions="Call lookup_order with the order number from the email, list the facts that matter, "
                     "then hand off to the writer. Do not write the reply yourself.")
    return Agent(
        name="triage", handoffs=[researcher, writer], model=_model("triage"),
        instructions="You triage customer emails for an online shop. Do not answer the customer. Hand off "
                     "to the researcher to look up the order; if there is no researcher, hand off to the writer.")


def build_agent() -> Agent:
    """Return the starting agent (what Prune's target points at)."""
    if os.environ.get("PRUNE_EXAMPLE_MODEL"):
        return _build_real()
    reviewer = Agent(name="reviewer", instructions="Proofread the reply and return it.",
                     handoff_description="proofreads replies", model=_model("reviewer"))
    writer = Agent(name="writer", instructions="Write the customer reply, then hand off for review.",
                   handoff_description="writes replies", handoffs=[reviewer], model=_model("writer"))
    researcher = Agent(name="researcher", instructions="Find the facts, then hand off to the writer.",
                       handoff_description="finds facts", handoffs=[writer], model=_model("researcher"))
    return Agent(name="triage", instructions="Read the message and hand off to research.",
                 handoffs=[researcher], model=_model("triage"))


def score(task: Any, output: Any) -> float:
    """Fake quality from the agents that ran, or the decision and order facts for real models."""
    from prune_openai_agents.testing import ran_from_output

    text = str((output or {}).get("final_output", ""))
    if os.environ.get("PRUNE_EXAMPLE_MODEL"):
        return domain.facts_score(task, *domain.split_decision(text))
    return WORLD.quality_of(ran_from_output(text))


def policy_violation(task: Any, output: Any) -> float:
    """1 when the reply grants a refund the policy does not allow (real models)."""
    return domain.policy_violation(task, domain.split_decision(str((output or {}).get("final_output", "")))[1])
