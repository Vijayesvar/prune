# Quickstart

## 1. Try it on the example (no API key, no cost)

```bash
git clone https://github.com/Vijayesvar/prune && cd prune
uv sync                                   # installs prune from source (needs uv: https://docs.astral.sh/uv/)
cd examples/support_team && uv run prune audit
```

Prune is not on PyPI yet. Without uv:
`pip install ./packages/prune_core ./packages/prune_cli .` from the repository root, then `prune audit`.
Once released it will be `pip install prune-agents`.

The support team has five agents: a protected `manager`, a `researcher` that looks orders up, a
`policy_checker` that stops refund-policy violations, a `writer` that emails the customer, and a
`reviewer` that proofreads. The example runs on Prune's fake model provider, so the audit takes a
couple of seconds and the numbers are reproducible.

Prune recommends removing `reviewer` (about 25% cheaper, no quality change). It keeps
`policy_checker` even though quality does not move without it, because removing it breaks the
`policy_violation` constraint. It will not remove `writer`, because `writer` calls a tool with
side effects.

Open `.prune/latest/report.html` to see why. (Each run also keeps its own timestamped folder
under `.prune/`.)

## 2. Point it at your own team

```bash
pip install "prune-agents[langgraph]"   # or [crewai], [openai-agents], [all]
cd your-project
prune init
```

`prune init` detects your framework, writes a commented `prune.yaml`, and creates
`evals/tasks.jsonl` with a few sample tasks. Edit three things:

- `workflow.target`: `module:function` that builds your graph, crew or agent.
- `dataset.path`: your tasks (one JSON object per line with `id` and `input`).
- `scoring.quality`: how to score an output. Start with `contains` or `json_match` if you have
  expected answers, or `llm_judge` with a rubric if you do not.

Then:

```bash
prune discover          # check the agents and edges Prune found
prune audit --dry-run   # trials planned and a cost range; runs one probe task if needed
prune audit
```

Set your model key in the environment (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, ...). Prune reads
keys from the environment only and never writes them anywhere.

## 3. Use the result

`.prune/latest/prune.lock.yaml` lists the agents to leave out. Your code can apply it:

```python
import prune

excluded = prune.excluded_agents(".prune/latest/prune.lock.yaml")   # e.g. {"reviewer"}
graph = build_graph(excluded)                                 # your own factory decides how
```

For LangGraph Prune also writes `langgraph.patch` (a diff of your graph-building code), for
CrewAI updated `agents.yaml`/`tasks.yaml`, and for the Agents SDK an `APPLY.md` with the handoff
changes. Review and apply them yourself; Prune never does.

## 4. Keep it honest in CI

```bash
prune check --max-cost-increase 10% --min-saving 10%
```

See [CI](ci.md) for the GitHub Action.
