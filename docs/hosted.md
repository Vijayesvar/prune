# Hosted app

The open-source CLI is complete on its own. The hosted app adds history and monitoring:

- audit history per workflow, with a timeline of cost and quality, and diffs between audits;
- **live cost share**: send OpenTelemetry traces and see each agent's share of cost per day;
- **alerts** by email or Slack when an agent's cost share rises without a recent audit showing it
  helps, or when a new, never-audited agent appears;
- PDF reports, white-labelled for agencies, and client workspaces.

## Sending audits

```bash
prune login --api-key prn_xxxxxxxx_... --api-url https://api.prune.example
prune push                     # after prune audit
```

`prune push` sends metrics, verdicts and the report. Task inputs and outputs are replaced by
hashes unless `output.share_examples: true`.

## Sending traces

Point an OTLP/HTTP exporter at `/v1/otlp/v1/traces` with `Authorization: Bearer <key>`.
JSON and protobuf are accepted. Set `prune.workflow` and `gen_ai.agent.name` (or `agent.name`)
on spans; token counts are read from the `gen_ai.usage.*` or OpenInference attributes. Prompt and
completion text attributes are dropped on arrival and spans are not stored: only daily totals per
agent are kept.

## What the hosted app never does

It never holds your model API keys and never runs your agents. API keys are stored hashed; only
their prefix is shown after creation. Every query is scoped to your organisation.

## Plans

| | Free | Pro | Agency | Enterprise |
|---|---|---|---|---|
| Workflows | 1 | 3 | 20 | unlimited |
| History | 30 days | full | full | full |
| Alerts, CI comments, PDF | | yes | yes | yes |
| White-label PDF, client workspaces | | | yes | yes |

## Running it yourself

`hosted/` contains the FastAPI API and worker (`hosted/api`), the Next.js app (`hosted/web`) and a
`docker-compose.yml`:

```bash
cd hosted
docker compose up
```
