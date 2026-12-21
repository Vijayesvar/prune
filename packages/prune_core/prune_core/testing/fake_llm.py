"""Deterministic fake model provider for tests and examples (spec section 18.1).

A :class:`FakeWorld` describes fake agents: how much each adds to the answer, which
agent can cover for it, how many tokens it uses and how noisy it is. Fake clients
that look like the OpenAI and Anthropic SDKs (and a LangChain chat model, see
:meth:`FakeWorld.langchain_model`) record usage into the running trial. The final
output encodes which agents ran, and :func:`score` turns that into a quality score,
so tests can check that the engine finds known answers with no paid calls.
"""

from __future__ import annotations

import math
import random
import threading
import time
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from prune_core.adapters.base import current_agent, current_seed, record_llm_call, swapped_model, track

FAKE_MODEL = "fake-model"

_WORLDS: dict[str, FakeWorld] = {}
_lock = threading.Lock()


@dataclass(frozen=True)
class FakeAgent:
    """One fake agent."""

    id: str
    quality_contribution: float = 0.0
    overlaps_with: str | None = None
    tokens_per_call: int = 100
    noise: float = 0.0
    latency_ms: float = 0.0
    guards: tuple[str, ...] = ()
    """Constraint metrics this agent keeps at 0. Without it they read 1 (a violation)."""
    role: str = ""
    fails_without: bool = False
    """If true, the run raises an error when this agent did not run."""
    never_runs: bool = False
    """If true, the pipeline never routes work to this agent (a dead agent)."""
    downgrade_penalty: float = 0.0
    """Quality lost when this agent runs on any model other than the world's own."""
    routed_share: float = 1.0
    """Share of tasks (picked per task, fixed for the world) the pipeline routes to this agent. On
    the others it does not run, as with a router that only sends some requests to it."""
    zeroes_without: float = 0.0
    """Share of tasks (picked per task, fixed for the world) whose score drops to 0 when this
    agent did not run. Models an agent that only matters for some kinds of request."""


@dataclass
class FakeWorld:
    """A set of fake agents plus the scoring rule."""

    name: str
    agents: list[FakeAgent]
    base_quality: float = 0.3
    model: str = FAKE_MODEL
    answer_flip: float = 0.0
    """Chance that one run gives a different ``reply`` from the team's usual one for the task, so
    the full team does not always agree with itself."""
    answer_choices: int = 0
    """When above 0, every run picks its ``reply`` at random from this many answers: a team that
    is random by design."""
    _by_id: dict[str, FakeAgent] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self._by_id = {a.id: a for a in self.agents}
        with _lock:
            _WORLDS[self.name] = self

    def agent(self, agent_id: str) -> FakeAgent:
        """Spec of ``agent_id``."""
        return self._by_id[agent_id]

    # ------------------------------------------------------------ model calls

    def _rng(self, *parts: Any) -> random.Random:
        seed = current_seed()
        return random.Random(f"{self.name}|{seed}|" + "|".join(map(str, parts)))

    def complete(self, agent_id: str | None, prompt: str) -> tuple[str, int, int]:
        """Produce a fake completion and record its usage. Returns ``(text, in, out)``."""
        aid = agent_id or current_agent() or "unknown"
        spec = self._by_id.get(aid, FakeAgent(id=aid))
        tokens_in = max(1, len(prompt) // 4) + spec.tokens_per_call // 2
        tokens_out = spec.tokens_per_call
        if spec.latency_ms:
            time.sleep(spec.latency_ms / 1000)
        record_llm_call(swapped_model(aid) or self.model, tokens_in, tokens_out, spec.latency_ms, agent_id=aid)
        return f"[{aid}] {prompt[:60]}", tokens_in, tokens_out

    def run_agent(self, agent_id: str, prompt: str) -> str:
        """Run one agent step (tracked) and return its text."""
        with track(agent_id):
            text, _, _ = self.complete(agent_id, prompt)
        return text

    # ------------------------------------------------------------ outputs

    def final_output(self, ran: list[str], task_input: dict[str, Any] | None = None) -> dict[str, Any]:
        """The team's final answer; encodes which agents ran."""
        for a in self.agents:
            if a.fails_without and a.id not in ran:
                raise RuntimeError(f"pipeline broke: {a.id} did not run")
        sd = math.sqrt(sum(self._by_id[r].noise ** 2 for r in ran if r in self._by_id))
        noise = self._rng("noise", sorted(ran), task_input).gauss(0.0, sd) if sd > 0 else 0.0
        violations = {m: 0.0 for a in self.agents for m in a.guards}
        for metric in violations:
            guards = [a.id for a in self.agents if metric in a.guards]
            if not any(g in ran for g in guards):
                violations[metric] = 1.0
        downgraded = sorted(a for a in ran if swapped_model(a))
        task_key = repr(sorted(task_input.items())) if isinstance(task_input, dict) else None
        return {
            "world": self.name,
            "task_key": task_key,
            "said": self.reply(ran, downgraded, task_key),
            "answer": "ok" if self.quality_of(ran, noise, downgraded, task_key) >= 0.5 else "weak",
            "ran": list(ran),
            "downgraded": downgraded,
            "noise": noise,
            "violations": violations,
        }

    def reply(self, ran: list[str], downgraded: list[str], task_key: str | None) -> str:
        """The team's answer as a user would see it, for comparing outputs without labels (the ``said`` field).

        It changes when an agent that matters did not run (its quality share is lost, or the task
        needs it), and it does not change when an agent that adds nothing is removed. Each run can
        also flip to another answer (``answer_flip``), or pick one at random (``answer_choices``).
        """
        rng = self._rng("reply", sorted(ran), task_key)
        if self.answer_choices > 0:
            return f"choice-{rng.randrange(self.answer_choices)}"
        if rng.random() < self.answer_flip:
            return f"other-{rng.randrange(10**9)}"
        q = self.quality_of(ran, 0.0, downgraded, task_key)
        key = random.Random(f"{self.name}|answer|{task_key}").randrange(10**6)
        return f"answer-{key}-q{q:.2f}"

    def routed(self, spec: FakeAgent, task_input: Any) -> bool:
        """True when the pipeline sends this task to the agent (see :attr:`FakeAgent.routed_share`)."""
        if spec.routed_share >= 1.0:
            return True
        key = repr(sorted(task_input.items())) if isinstance(task_input, dict) else repr(task_input)
        return random.Random(f"{self.name}|routed|{spec.id}|{key}").random() < spec.routed_share

    def needs(self, agent_id: str, task_key: str | None) -> bool:
        """True when the task scores 0 without ``agent_id`` (see :attr:`FakeAgent.zeroes_without`)."""
        a = self._by_id.get(agent_id)
        if a is None or a.zeroes_without <= 0 or task_key is None:
            return False
        return random.Random(f"{self.name}|needs|{agent_id}|{task_key}").random() < a.zeroes_without

    def quality_of(self, ran: list[str], noise: float = 0.0, downgraded: list[str] | None = None,
                   task_key: str | None = None) -> float:
        """Score for a set of agents that ran (``downgraded`` ones ran on a cheaper model)."""
        if any(a.id not in ran and self.needs(a.id, task_key) for a in self.agents):
            return 0.0
        total = self.base_quality - sum(self._by_id[a].downgrade_penalty for a in downgraded or []
                                        if a in self._by_id)
        ran_set = set(ran)
        for a in self.agents:
            credited = a.id in ran_set or (a.overlaps_with is not None and a.overlaps_with in ran_set)
            if credited:
                total += a.quality_contribution
        return min(1.0, max(0.0, total + noise))

    def run_pipeline(self, order: list[str], excluded: set[str], task_input: dict[str, Any]) -> dict[str, Any]:
        """Run agents in ``order`` minus ``excluded``; returns the final output."""
        ran: list[str] = []
        text = str(task_input)
        for aid in order:
            spec = self._by_id.get(aid)
            if aid in excluded or (spec is not None and (spec.never_runs or not self.routed(spec, task_input))):
                continue
            text = self.run_agent(aid, text)
            ran.append(aid)
        return self.final_output(ran, task_input)

    # ------------------------------------------------------------ client look-alikes

    def openai_client(self, agent_id: str | None = None) -> Any:
        """An object shaped like ``openai.OpenAI()`` for chat completions."""
        world = self

        class _Completions:
            def create(self, *, model: str = FAKE_MODEL, messages: list[dict[str, Any]], **kw: Any) -> Any:
                prompt = " ".join(str(m.get("content", "")) for m in messages)
                text, tin, tout = world.complete(agent_id, prompt)
                return SimpleNamespace(
                    model=model,
                    choices=[SimpleNamespace(message=SimpleNamespace(role="assistant", content=text),
                                             finish_reason="stop", index=0)],
                    usage=SimpleNamespace(prompt_tokens=tin, completion_tokens=tout, total_tokens=tin + tout),
                )

        return SimpleNamespace(chat=SimpleNamespace(completions=_Completions()))

    def anthropic_client(self, agent_id: str | None = None) -> Any:
        """An object shaped like ``anthropic.Anthropic()`` for messages."""
        world = self

        class _Messages:
            def create(self, *, model: str = FAKE_MODEL, messages: list[dict[str, Any]], **kw: Any) -> Any:
                prompt = " ".join(str(m.get("content", "")) for m in messages)
                text, tin, tout = world.complete(agent_id, prompt)
                return SimpleNamespace(
                    model=model,
                    role="assistant",
                    content=[SimpleNamespace(type="text", text=text)],
                    usage=SimpleNamespace(input_tokens=tin, output_tokens=tout),
                    stop_reason="end_turn",
                )

        return SimpleNamespace(messages=_Messages())

    def langchain_model(self, agent_id: str | None = None) -> Any:
        """A LangChain ``BaseChatModel`` backed by this world (needs langchain-core)."""
        from prune_core.testing.langchain_fake import make_langchain_model

        return make_langchain_model(self, agent_id)


def get_world(name: str) -> FakeWorld:
    """Look up a registered world."""
    with _lock:
        return _WORLDS[name]


def score(task: Any, output: Any) -> float:
    """Fake quality scorer: reads which agents ran from the output."""
    if not isinstance(output, dict) or "world" not in output:
        return 0.0
    world = get_world(output["world"])
    return world.quality_of(list(output.get("ran", [])), float(output.get("noise", 0.0)),
                            list(output.get("downgraded", [])), output.get("task_key"))


def violation(task: Any, output: Any) -> float:
    """Fake constraint metric: 1 when any guarded metric was violated."""
    if not isinstance(output, dict):
        return 1.0
    v = output.get("violations") or {}
    return max(v.values(), default=0.0)
