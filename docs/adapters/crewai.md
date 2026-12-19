# CrewAI

```bash
pip install "prune-agents[crewai]"
```

```yaml
workflow:
  adapter: crewai
  target: "crew:build_crew"       # returns a Crew
  protected: [coder]
```

## What Prune reads

- **Agents**: each crew agent; its id is a slug of its `role` ("Senior Coder" becomes
  `senior_coder`).
- **Edges**: sequential crews follow task order. Hierarchical crews get a synthetic, protected
  `manager` agent in front.

## How variants are built

Prune builds a **fresh crew for every trial** (crews hold state and LLM objects that must not be
shared between concurrent runs). Tasks owned by a removed agent are dropped, and their `context`
is passed on to the tasks that depended on them.

## Usage

Token usage is read from each LLM's usage counters and split across agents by step callbacks.
CrewAI telemetry and tracing are switched off during audits.

## Output

If your crew uses `config/agents.yaml` and `config/tasks.yaml`, Prune writes edited copies
without the cut agents and their tasks.

See `examples/coding_team`.
