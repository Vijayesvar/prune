"""A CrewAI LLM backed by Prune's fake provider (tests and examples)."""

from __future__ import annotations

from typing import Any

from crewai.llms.base_llm import BaseLLM
from prune_core.testing.fake_llm import get_world


class FakeCrewLLM(BaseLLM):
    """Deterministic CrewAI LLM. ``agent_id`` picks the fake agent's spec."""

    world_name: str = ""
    agent_id: str = ""

    def __init__(self, world_name: str, agent_id: str, **kw: Any) -> None:
        super().__init__(model="fake-model", world_name=world_name, agent_id=agent_id, **kw)

    def call(self, messages: Any, tools: Any = None, callbacks: Any = None, available_functions: Any = None,
             from_task: Any = None, from_agent: Any = None, response_model: Any = None) -> str:
        world = get_world(self.world_name)
        text = messages if isinstance(messages, str) else " ".join(str(m.get("content", "")) for m in messages)
        spec = world._by_id.get(self.agent_id)
        tin = max(1, len(text) // 4) // 10 + (spec.tokens_per_call // 2 if spec else 50)
        tout = spec.tokens_per_call if spec else 100
        self._track_token_usage_internal({"prompt_tokens": tin, "completion_tokens": tout,
                                          "total_tokens": tin + tout})
        return f"Thought: I have what I need.\nFinal Answer: [{self.agent_id}] {text[-80:]}"

    async def acall(self, *args: Any, **kwargs: Any) -> str:
        return self.call(*args, **kwargs)

    def supports_function_calling(self) -> bool:
        return False

    def supports_stop_words(self) -> bool:
        return False

    def get_context_window_size(self) -> int:
        return 128_000
