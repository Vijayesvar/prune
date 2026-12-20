"""An Agents SDK ``Model`` backed by Prune's fake provider (tests and examples)."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

from agents.items import ModelResponse
from agents.models.interface import Model
from agents.tracing import generation_span
from agents.usage import Usage
from openai.types.responses import ResponseFunctionToolCall, ResponseOutputMessage, ResponseOutputText
from prune_core.testing.fake_llm import get_world

RAN_PREFIX = "RAN:"


def _ran_so_far(items: Any) -> list[str]:
    ran: list[str] = []
    if isinstance(items, str):
        return ran
    for it in items:
        content = it.get("content") if isinstance(it, dict) else getattr(it, "content", None)
        texts: list[str] = []
        if isinstance(content, str):
            texts.append(content)
        elif isinstance(content, list):
            for c in content:
                t = c.get("text") if isinstance(c, dict) else getattr(c, "text", None)
                if t:
                    texts.append(t)
        for t in texts:
            if t.startswith(RAN_PREFIX):
                for a in t[len(RAN_PREFIX):].split(","):
                    a = a.strip()
                    if a and a not in ran:
                        ran.append(a)
    return ran


class FakeAgentsModel(Model):
    """Each agent notes that it ran, then hands off to its first handoff or answers."""

    def __init__(self, world_name: str, agent_id: str) -> None:
        self.world_name = world_name
        self.agent_id = agent_id
        self.model = "fake-model"

    async def get_response(self, system_instructions: Any, input: Any, model_settings: Any, tools: Any,
                           output_schema: Any, handoffs: Any, tracing: Any, *, previous_response_id: Any = None,
                           conversation_id: Any = None, prompt: Any = None) -> ModelResponse:
        world = get_world(self.world_name)
        spec = world._by_id.get(self.agent_id)
        text_in = input if isinstance(input, str) else json.dumps([str(i)[:200] for i in input])
        tin = max(1, len(text_in) // 40) + (spec.tokens_per_call // 2 if spec else 50)
        tout = spec.tokens_per_call if spec else 100
        ran = [*_ran_so_far(input), self.agent_id]
        output: list[Any] = [ResponseOutputMessage(
            id=f"msg_{uuid.uuid4().hex[:8]}", type="message", role="assistant", status="completed",
            content=[ResponseOutputText(type="output_text", text=RAN_PREFIX + ",".join(ran), annotations=[])],
        )]
        if handoffs:
            h = handoffs[0]
            output.append(ResponseFunctionToolCall(
                type="function_call", name=h.tool_name, arguments="{}", call_id=f"call_{uuid.uuid4().hex[:8]}",
                id=f"fc_{uuid.uuid4().hex[:8]}", status="completed"))
        with generation_span(model=self.model, usage={"input_tokens": tin, "output_tokens": tout}):
            pass
        return ModelResponse(output=output, usage=Usage(requests=1, input_tokens=tin, output_tokens=tout,
                                                        total_tokens=tin + tout), response_id=None)

    async def stream_response(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:  # pragma: no cover
        raise NotImplementedError("streaming is not used by Prune")
        yield


def ran_from_output(text: str) -> list[str]:
    """Agents listed in a final ``RAN:a,b`` message."""
    return _ran_so_far([{"content": text}]) if isinstance(text, str) else []
