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

## Usage

A callback handler attributes each LLM call to the node that made it (`langgraph_node`
metadata) and reads `usage_metadata`, so any LangChain chat model works.

## Output

Besides the reports, Prune writes `langgraph.patch`: a unified diff of the module that builds
your graph with the cut nodes' `add_node` calls removed and edges rewired. Review it and apply it
with `git apply`.

See `examples/research_team`.
