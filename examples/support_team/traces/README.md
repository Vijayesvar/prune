# Traces of the Agents SDK support team

`agents_sdk_gpt-4o-mini.otel.json` holds the 32 full-team runs of the Agents SDK support team on
gpt-4o-mini from the case study ([run 50614594488](https://github.com/Vijayesvar/prune/actions/runs/50614594488),
16 emails × 2 repeats), as OpenTelemetry spans.

It was **converted, not exported**: that run kept Prune's trial store, not an OTel export, so
[`scripts/store_to_otel.py`](../../../scripts/store_to_otel.py) turned each recorded run into one
trace. Each model call becomes a `chat` span, with its model and token counts, under an agent span
carrying `gen_ai.agent.name`. Nothing is added that the store did not record. The store does not
record handoff attempts, so the file has no handoff spans, and "never routed" below means no
handoff appears in this data.

```bash
cd examples/support_team
prune traces traces/agents_sdk_gpt-4o-mini.otel.json --from otel -c prune.openai_agents.yaml
```

No API key is needed: the team definition comes from `agents_app.py` on Prune's fake model, and
the check makes no model calls. It reports the reviewer as dead, with no call in 32 of 32 runs,
matching the case study's *never ran* verdict.
