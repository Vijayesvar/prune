"""LangChain chat model backed by a :class:`FakeWorld`. Imported only when langchain-core exists."""

from __future__ import annotations

from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult


class FakeChatModel(BaseChatModel):  # type: ignore[misc,unused-ignore]
    """Deterministic chat model; usage appears in ``usage_metadata``."""

    world_name: str
    agent_id: str | None = None

    @property
    def _llm_type(self) -> str:
        return "prune-fake"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        from prune_core.adapters.base import current_agent
        from prune_core.testing.fake_llm import get_world

        world = get_world(self.world_name)
        prompt = " ".join(str(m.content) for m in messages)
        aid = self.agent_id or current_agent() or "unknown"
        spec = world._by_id.get(aid)
        tin = max(1, len(prompt) // 4) + (spec.tokens_per_call // 2 if spec else 50)
        tout = spec.tokens_per_call if spec else 100
        text = f"[{aid}] {prompt[:60]}"
        msg = AIMessage(
            content=text,
            usage_metadata={"input_tokens": tin, "output_tokens": tout, "total_tokens": tin + tout},
            response_metadata={"model_name": world.model},
        )
        return ChatResult(generations=[ChatGeneration(message=msg)])


def make_langchain_model(world: Any, agent_id: str | None) -> FakeChatModel:
    """Build a fake chat model for ``world``."""
    return FakeChatModel(world_name=world.name, agent_id=agent_id)
