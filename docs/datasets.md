# Datasets and replay

## Build a task set from production traces

```bash
prune dataset import export.json --from langsmith    # LangSmith runs or dataset export
prune dataset import spans.json  --from otel         # OTLP JSON, Phoenix / OpenInference spans
prune dataset import opik.json   --from opik
prune dataset build --size 50 --by agent             # or --by tag
```

`import` writes `.prune/imported/tasks.jsonl` plus a fixture store with every tool call it found.
`build` draws a stratified sample (largest-remainder allocation, at least one task per stratum)
and writes `evals/tasks.jsonl`.

## Tool record and replay

Agents call tools: search, databases, ticketing systems. An audit runs your team hundreds of
times, so Prune records tool results once and replays them:

- `mocking: record_replay` (default): the first baseline repeat calls tools for real (read-only
  ones only) and records results; every later trial replays them, keyed by task, tool and
  arguments.
- `mocking: replay`: never call a tool; a missing fixture returns a stub and counts as a
  **fixture miss**.
- `mocking: off`: call tools every time (only for tools with no cost or side effects).

Tasks imported from traces carry their recorded tool results and always replay.
Tools in `side_effect_tools` are always stubbed, whatever the mode.

When a variant asks a tool something the baseline never did (a different search query, say),
there is no fixture. The report shows each agent's fixture-miss rate and warns when it is high,
because those trials ran on stub data.
