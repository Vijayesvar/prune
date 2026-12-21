"""The Agents SDK support team as a plain function on Prune's fake model, for ``prune quick``.

The agents match the names in ``traces/agents_sdk_gpt-4o-mini.otel.json``. As in those traces, the
reviewer is never routed to. Run: ``prune quick -c prune.quick.yaml --traces
traces/agents_sdk_gpt-4o-mini.otel.json --from otel``. No API key needed.
"""

from __future__ import annotations

from typing import Any

from prune_core.testing.fake_llm import FakeAgent, FakeWorld

WORLD = FakeWorld("support_quick", [
    FakeAgent("triage", 0.0, tokens_per_call=120),
    FakeAgent("researcher", 0.3, tokens_per_call=600),
    FakeAgent("writer", 0.3, tokens_per_call=400),
    FakeAgent("reviewer", 0.0, tokens_per_call=450, never_runs=True),
], base_quality=0.3, answer_flip=0.02)
ORDER = [a.id for a in WORLD.agents]


def build(excluded: set[str]) -> Any:
    """Return the team without ``excluded``."""
    def run(task: Any) -> dict[str, Any]:
        return WORLD.run_pipeline(ORDER, set(excluded), task if isinstance(task, dict) else {"input": task})
    return run
