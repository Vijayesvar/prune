# Hosted app

**Planned, not available yet.** Follow [issue #2](https://github.com/Vijayesvar/prune/issues/2)
for news. The open-source CLI is complete on its own.

A hosted app could add audit history per workflow, diffs between audits, a daily view of each
agent's cost share from OpenTelemetry traces, and alerts when an agent's cost share rises without
an audit showing it helps.

## What `prune push` would send

`prune push` and `prune login` exist in the CLI, but they have no default server: they need
`--api-url` or `PRUNE_API_URL`, and without one they exit with an error and send nothing.

When pointed at a server, `prune push` sends metrics, verdicts and the report. Task inputs and
outputs are replaced by hashes unless `output.share_examples: true`. It never sends your model API
keys.

Traces would be sent to `/v1/otlp/v1/traces` with `Authorization: Bearer <key>`. Prompt and
completion text attributes would be dropped on arrival, and only daily totals per agent kept.

## What it would never do

Hold your model API keys or run your agents. Its API keys would be stored hashed, with only their
prefix shown after creation.

## Source

The hosted app would be a separate, closed-source service. Everything it receives comes from
`prune push` and the OpenTelemetry exporter, so you can check exactly what would leave your machine
in this repository's code (`packages/prune_cli` and `packages/prune_core`).
