"""Case study: CrewAI's game-builder crew (crewAIInc/crewAI-examples, crews/game-builder-crew).

The crew is imported from the upstream repo, unchanged: a senior engineer writes the game, a QA
engineer checks it for errors, and a chief QA engineer checks it does what was asked. Only the
model is swapped, for the one under test (``PRUNE_EXAMPLE_MODEL``, served at
``PRUNE_EXAMPLE_BASE_URL``). Fetch the upstream code first: ``bash ../fetch_upstream.sh``.

Quality is two scores: ``runs`` plays the game in a separate, isolated Python process with
scripted keyboard input and checks it does not crash; the LLM judge checks it implements the
request.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
UPSTREAM = Path(os.environ.get("CASE_UPSTREAM", HERE.parent / "_upstream" / "crewAI-examples"))
SRC = UPSTREAM / "crews" / "game-builder-crew" / "src"


def _llm() -> Any:
    from crewai import LLM

    model = os.environ.get("PRUNE_EXAMPLE_MODEL")
    if not model:
        raise RuntimeError("set PRUNE_EXAMPLE_MODEL (and PRUNE_EXAMPLE_BASE_URL for Ollama)")
    base_url = os.environ.get("PRUNE_EXAMPLE_BASE_URL")
    return LLM(model=f"openai/{model}" if base_url else model, base_url=base_url or None,
               temperature=0, max_tokens=int(os.environ.get("CASE_MAX_TOKENS", "1500")))


def build_crew(llm: Any = None) -> Any:
    """The upstream crew with every agent on the model under test."""
    if not SRC.is_dir():
        raise RuntimeError(f"upstream code not found at {SRC}: run case-studies/fetch_upstream.sh")
    if str(SRC) not in sys.path:
        sys.path.insert(0, str(SRC))
    from game_builder_crew.crew import GameBuilderCrew

    crew = GameBuilderCrew().crew()
    model = llm if llm is not None else _llm()
    for agent in crew.agents:
        agent.llm = model
        agent.verbose = False
    crew.verbose = False
    return crew


def score_runs(task: Any, output: Any) -> float:
    """1 when the final code plays through the scripted input without crashing, else 0."""
    from grading import plays_without_crashing

    out = output or {}
    return plays_without_crashing(str(out.get("raw", "")), str((task.expected or {}).get("stdin", "")))
