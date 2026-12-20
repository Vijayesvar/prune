# LangGraph

```bash
pip install "prune-agents[langgraph]"
```

```yaml
workflow:
  adapter: langgraph
  target: "graph:build_graph"     # returns a StateGraph (not compiled) or a compiled graph
  protected: [planner]
```

## What Prune reads

- **Agents**: graph nodes. A node's role comes from `metadata={"role": ...}` or the first line of
  its function's docstring. Nodes running a `ToolNode` are treated as tool executors and protected.
- **Edges**: normal edges, conditional edges (with their path maps) and the entry point.
- **Tools**: tools bound in `ToolNode`s and `@tool` functions a node references.

## How variants are built

Prune deep-copies the builder, removes the node, and rewires: every edge into the node is
retargeted to the node's successors, conditional path maps are updated, and if the predecessor's
only way out was a conditional edge through the removed node it inherits that node's branches.
Variants that would leave no path to `END` are marked not removable.

## Supervisors and handoffs

Teams built with `langgraph-supervisor`, `langgraph-swarm` or your own `Command(goto=...)` handoffs
route through tools, not edges. Prune reads each node's `destinations` as edges, but it cannot
rewire a handoff: the supervisor would still offer to transfer to the removed agent. Without help,
those agents are marked not removable, with the reason.

Give Prune a `variant` factory that builds the team without some agents:

```python
# graph.py
def build():
    return create_supervisor([research_agent, math_agent], model=model, prompt=PROMPT)

def build_without(removed: frozenset[str]):
    agents = [a for a in (research_agent, math_agent) if a.name not in removed]
    return create_supervisor(agents, model=model, prompt=PROMPT)
```

```yaml
workflow:
  adapter: langgraph
  target: "graph:build"
  variant: "graph:build_without"
  protected: [supervisor]
```

The factory works with every adapter: use it whenever removing an agent needs more than rewiring.

## Usage

A callback handler attributes each LLM call to the node that made it (`langgraph_node`
metadata) and reads `usage_metadata`, so any LangChain chat model works.

## Output

Besides the reports, Prune writes `langgraph.patch`: a unified diff of the module that builds
your graph with the cut nodes' `add_node` calls removed and edges rewired. Review it and apply it
with `git apply`.

See `examples/research_team`.
