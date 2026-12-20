"""Case study: CrewAI's screenplay writer (crewAIInc/crewAI-examples, crews/screenplay_writer).

The upstream script turns a newsgroup discussion into a two-person screenplay with a crew of three
agents in sequence: an analyst, a scriptwriter and a formatter. Its agents and tasks are loaded
from the upstream YAML, unchanged. Two things differ from the upstream script, both needed to run
it at all: the crew is built with today's CrewAI API (the script uses ``task.execute()`` and
``verbose=2``, both since removed), and the discussion is passed to ``kickoff`` as the
``discussion`` input, which the script never does, so its agents never see the post. The spam
filter and the scorer run outside the crew upstream and are not part of this audit.
Fetch the upstream code first: ``bash ../fetch_upstream.sh``.

Quality is two scores: ``format`` checks the script against the format the formatter is asked
for; the LLM judge checks the dialogue keeps both sides' main points.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
UPSTREAM = Path(os.environ.get("CASE_UPSTREAM", HERE.parent / "_upstream" / "crewAI-examples"))
CONFIG = UPSTREAM / "crews" / "screenplay_writer" / "config"


def _llm() -> Any:
    from crewai import LLM

    model = os.environ.get("PRUNE_EXAMPLE_MODEL")
    if not model:
        raise RuntimeError("set PRUNE_EXAMPLE_MODEL (and PRUNE_EXAMPLE_BASE_URL for Ollama)")
    base_url = os.environ.get("PRUNE_EXAMPLE_BASE_URL")
    return LLM(model=f"openai/{model}" if base_url else model, base_url=base_url or None,
               temperature=0, max_tokens=int(os.environ.get("CASE_MAX_TOKENS", "900")))


def build_crew(llm: Any = None) -> Any:
    """The upstream crew: analyst -> scriptwriter -> formatter, from the upstream YAML."""
    from crewai import Agent, Crew, Process, Task

    if not CONFIG.is_dir():
        raise RuntimeError(f"upstream config not found at {CONFIG}: run case-studies/fetch_upstream.sh")
    agents_cfg = yaml.safe_load((CONFIG / "agents.yaml").read_text(encoding="utf-8"))
    tasks_cfg = yaml.safe_load((CONFIG / "tasks.yaml").read_text(encoding="utf-8"))
    model = llm if llm is not None else _llm()
    agents = {k: Agent(config=agents_cfg[k], allow_delegation=False, verbose=False, llm=model)
              for k in ("analyst", "scriptwriter", "formatter")}
    tasks = [Task(description=tasks_cfg[t]["description"], expected_output=tasks_cfg[t]["expected_output"],
                  agent=agents[a])
             for t, a in (("task1", "analyst"), ("task2", "scriptwriter"), ("task3", "formatter"))]
    return Crew(agents=list(agents.values()), tasks=tasks, process=Process.sequential, verbose=False)


def score_format(task: Any, output: Any) -> float:
    from grading import format_score

    return format_score(str((output or {}).get("raw", "")))
