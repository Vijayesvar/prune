# OpenAI Agents SDK

```bash
pip install "prune-agents[openai-agents]"
```

```yaml
workflow:
  adapter: openai_agents
  target: "agents_app:build_agent"   # returns the entry Agent
```

## What Prune reads

Prune walks handoffs from the entry agent. Each agent is a node, each handoff an edge, and agents
without handoffs lead to the end.

## How variants are built

A removed agent's place in every handoff list is taken by the agents *it* hands off to. If the
entry agent is removed, its single successor becomes the entry (otherwise the entry is not
removable).

## Usage

Prune registers its own tracing processor for the audit, reads token usage from generation and
response spans, and attributes it to the agent span that contains them. It replaces the default
trace exporter only for the duration of the audit run.

## Output

`APPLY.md` lists the handoff changes. In code:

```python
import prune
agent = prune.apply(build_agent(), ".prune/latest/prune.lock.yaml")
```

See `examples/support_team/agents_app.py` (`prune audit -c prune.openai_agents.yaml`).
