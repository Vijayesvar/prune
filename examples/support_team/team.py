"""Support team example: five agents, and the reviewer adds nothing.

Runs on Prune's fake model provider by default (no API key, no cost). Set
``PRUNE_EXAMPLE_MODEL=gpt-4o-mini`` (and ``OPENAI_API_KEY``) to run it against a real model.
"""

from __future__ import annotations

import os
from typing import Any

from prune_core.testing.fake_llm import FakeAgent, FakeWorld
from prune_core.testing.fake_llm import score as fake_score

import prune

AGENTS = ["manager", "researcher", "policy_checker", "writer", "reviewer"]

ROLES = {
    "manager": "Read the customer message and decide what needs to happen.",
    "researcher": "Look up the order and the facts needed to answer.",
    "policy_checker": "Check the planned answer against the refund policy.",
    "writer": "Write the reply to the customer and send it.",
    "reviewer": "Proofread the reply.",
}

WORLD = FakeWorld("support_team", [
    FakeAgent("manager", 0.10, tokens_per_call=120),
    FakeAgent("researcher", 0.30, tokens_per_call=600),
    FakeAgent("policy_checker", 0.0, tokens_per_call=250, guards=("policy_violation",)),
    FakeAgent("writer", 0.25, tokens_per_call=400),
    FakeAgent("reviewer", 0.0, tokens_per_call=450),
], base_quality=0.3)

ORDERS = {"1001": {"status": "shipped", "days_since_purchase": 12},
          "1002": {"status": "delivered", "days_since_purchase": 45}}


@prune.tool
def lookup_order(order_id: str) -> dict[str, Any]:
    """Read-only tool: fetch an order."""
    return ORDERS.get(order_id, {"status": "unknown"})


@prune.tool
def send_email(to: str, body: str) -> dict[str, Any]:
    """Side-effect tool: Prune always mocks it during audits."""
    raise RuntimeError("would send a real email")


def _real_step(agent: str, text: str) -> str:
    from openai import OpenAI

    client = OpenAI(base_url=os.environ.get("PRUNE_EXAMPLE_BASE_URL") or None)
    max_tokens = int(os.environ["PRUNE_EXAMPLE_MAX_TOKENS"]) if os.environ.get("PRUNE_EXAMPLE_MAX_TOKENS") else None
    with prune.track(agent):
        resp = client.chat.completions.create(
            model=os.environ["PRUNE_EXAMPLE_MODEL"],
            messages=[{"role": "system", "content": ROLES[agent]}, {"role": "user", "content": text}],
            temperature=0,
            max_tokens=max_tokens,
        )
    return resp.choices[0].message.content or ""


def build(excluded: set[str]):
    """Factory Prune calls with the agents to leave out."""
    real = bool(os.environ.get("PRUNE_EXAMPLE_MODEL"))

    def run(task: dict[str, Any]) -> dict[str, Any]:
        text = task["message"]
        ran: list[str] = []
        for agent in AGENTS:
            if agent in excluded:
                continue
            if agent == "researcher" and task.get("order_id"):
                with prune.track(agent):
                    text += f"\nOrder: {lookup_order(task['order_id'])}"
            if agent == "writer":
                with prune.track(agent):
                    send_email(to=task.get("email", "customer@example.com"), body=text[:200])
            text = _real_step(agent, text) if real else WORLD.run_agent(agent, text)
            ran.append(agent)
        if real:
            return {"answer": text, "ran": ran}
        return WORLD.final_output(ran, task)

    return run


def score(task: Any, output: Any) -> float:
    """Quality: the fake scorer, or keyword overlap with the expected answer for real models."""
    if isinstance(output, dict) and "world" in output:
        return fake_score(task, output)
    expected = (task.expected or {}).get("keywords", [])
    answer = str((output or {}).get("answer", "")).lower()
    return sum(k.lower() in answer for k in expected) / len(expected) if expected else 0.0


def policy_violation(task: Any, output: Any) -> float:
    """Constraint metric: 1 when the reply breaks the refund policy."""
    if isinstance(output, dict) and "violations" in output:
        return max(output["violations"].values(), default=0.0)
    return float("policy_checker" not in (output or {}).get("ran", []))
