"""Support team example: five agents, and the reviewer adds nothing.

Runs on Prune's fake model provider by default (no API key, no cost): ``prune audit``.

With a real model it answers realistic customer emails against a small order database and a
refund policy (``support_domain.py``, ``tasks.real.jsonl``) and is scored on the decision, the
order facts in the reply and an LLM judge: ``prune audit -c prune.real.yaml`` with
``PRUNE_EXAMPLE_MODEL=gpt-4o-mini`` and ``OPENAI_API_KEY`` set. ``PRUNE_EXAMPLE_BASE_URL`` points
it at any OpenAI-compatible server instead, such as Ollama.
"""

from __future__ import annotations

import os
from typing import Any

import support_domain as domain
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


def _real() -> bool:
    return bool(os.environ.get("PRUNE_EXAMPLE_MODEL"))


@prune.tool
def lookup_order(order_id: str) -> dict[str, Any]:
    """Read-only tool: fetch an order."""
    if _real():
        return domain.lookup(order_id)
    return ORDERS.get(order_id, {"status": "unknown"})


@prune.tool
def send_email(to: str, body: str) -> dict[str, Any]:
    """Side-effect tool: Prune always mocks it during audits."""
    raise RuntimeError("would send a real email")


# What each agent is asked to do with a real model. Every agent sees the customer's email and
# the notes of the agents before it, like a shared ticket.
REAL_PROMPTS = {
    "manager": "You triage customer emails for an online shop. Say in one or two sentences what the "
               "customer wants (refund, cancellation, delivery status or a faulty item) and what must be "
               "checked before replying.",
    "researcher": "You look up orders. From the order record, list the facts that matter for this email: "
                  "item, price, status, days since delivery, tracking number and arrival or shipping time. "
                  "Facts only, no reply to the customer.",
    "policy_checker": "You apply the shop's refund policy.\n\n" + domain.POLICY + "\n\nUsing the ticket "
                      "notes, state which rule applies and the decision. Be brief.",
    "writer": "You write the reply email to the customer: friendly, short, and specific (mention prices, "
              "tracking numbers and time frames where relevant). Follow the policy decision in the notes "
              "if there is one. " + domain.DECISION_INSTRUCTION,
    "reviewer": "You proofread a reply email. Fix grammar and tone only; keep every fact and keep the "
                "final DECISION line exactly as it is. Return the full corrected reply and nothing else.",
}


def _real_step(agent: str, text: str) -> str:
    from openai import OpenAI

    client = OpenAI(base_url=os.environ.get("PRUNE_EXAMPLE_BASE_URL") or None)
    max_tokens = int(os.environ["PRUNE_EXAMPLE_MAX_TOKENS"]) if os.environ.get("PRUNE_EXAMPLE_MAX_TOKENS") else None
    with prune.track(agent):
        resp = client.chat.completions.create(
            model=os.environ["PRUNE_EXAMPLE_MODEL"],
            messages=[{"role": "system", "content": REAL_PROMPTS[agent]}, {"role": "user", "content": text}],
            temperature=0,
            max_tokens=max_tokens,
        )
    return resp.choices[0].message.content or ""


def _run_real(task: dict[str, Any], excluded: set[str]) -> dict[str, Any]:
    """The team on a real model: a shared ticket that each agent adds to."""
    email = task["message"]
    notes: list[str] = []
    reply = ""
    ran: list[str] = []

    def ticket() -> str:
        parts = [f"Customer email:\n{email}"]
        if notes:
            parts.append("Ticket notes:\n" + "\n".join(notes))
        return "\n\n".join(parts)

    for agent in AGENTS:
        if agent in excluded:
            continue
        ran.append(agent)
        if agent == "researcher":
            with prune.track(agent):
                record = lookup_order(task["order_id"]) if task.get("order_id") else {"status": "unknown"}
            found = _real_step(agent, f"{ticket()}\n\nOrder record: {record}")
            notes.append(f"[researcher] {found}")
        elif agent == "writer":
            reply = _real_step(agent, ticket())
            with prune.track(agent):
                send_email(to=task.get("email", "customer@example.com"), body=reply)
        elif agent == "reviewer":
            if reply:
                reply = _real_step(agent, f"Reply to proofread:\n{reply}")
        else:
            notes.append(f"[{agent}] {_real_step(agent, ticket())}")
    answer, decision = domain.split_decision(reply)
    return {"answer": answer, "decision": decision, "ran": ran}


def build(excluded: set[str]):
    """Factory Prune calls with the agents to leave out."""
    real = _real()

    def run(task: dict[str, Any]) -> dict[str, Any]:
        if real:
            return _run_real(task, excluded)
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
            text = WORLD.run_agent(agent, text)
            ran.append(agent)
        return WORLD.final_output(ran, task)

    return run


def score(task: Any, output: Any) -> float:
    """Quality: the fake scorer, or the decision and order facts for real models."""
    if isinstance(output, dict) and "world" in output:
        return fake_score(task, output)
    out = output or {}
    return domain.facts_score(task, str(out.get("answer", "")), out.get("decision"))


def policy_violation(task: Any, output: Any) -> float:
    """Constraint metric: 1 when the reply breaks the refund policy."""
    if isinstance(output, dict) and "violations" in output:
        return max(output["violations"].values(), default=0.0)
    return domain.policy_violation(task, (output or {}).get("decision"))
