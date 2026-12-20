# Configuration reference

`prune init` writes a commented `prune.yaml`. Every key, with defaults:

```yaml
version: 1

workflow:
  adapter: langgraph            # python | langgraph | crewai | openai_agents
  target: "my_app.graph:build"  # module:attribute that builds the team
  name: my_team                 # optional; defaults to the target module
  protected: [planner]          # never removed
  side_effect_tools: [send_email, create_ticket]   # always mocked; their callers are not removable
  allow_side_effect_removal: false
  timeout_s: 120                # per trial
  variant: null                 # optional module:factory(removed) -> team without those agents
  # python adapter only: list the agents, and edges if not a straight pipeline
  agents: [{id: researcher, role: research, tools: [search]}]
  edges: []
  entry: null

dataset:
  source: file                  # file | langsmith | otel | opik
  path: evals/tasks.jsonl
  sample: null                  # stratified sample size (by tag)

scoring:
  quality:                      # at least one; weighted mean if several
    - {name: correct, type: json_match, fields: [answer], weight: 1.0}
  constraints:
    - {metric: failure_rate, rule: max_increase, threshold: 0.02}
    - {metric: latency_p95, rule: max_increase, threshold: 0.25}   # +25%
    - {metric: policy, type: python, path: "checks:policy", rule: max_value, threshold: 0}
  judge:
    model: gpt-4o-mini
    provider: openai            # openai | anthropic | litellm | fake
    max_retries: 3

experiment:
  equivalence_margin: 0.02
  confidence: 0.90
  min_repeats: 2
  max_repeats: 5
  max_combination_size: 3
  concurrency: 8
  budget_usd: 25.0
  seed: 42
  bootstrap_resamples: 10000
  mocking: record_replay        # record_replay | replay | off
  allow_live_reads: false

pricing:
  overrides:
    my-finetune: {input_per_mtok: 0.5, output_per_mtok: 1.5}

output:
  dir: .prune/
  formats: [md, html, json]
  share_examples: false         # prune push sends hashes of task inputs/outputs unless true
```

Unknown keys and bad values are reported with the line they are on:

```
prune.yaml:14: experiment.equivalence_margin: Input should be greater than 0
prune.yaml:9: workflow.protectd: unknown key
```

## Task files

One JSON object per line:

```json
{"id": "refund-1", "input": {"message": "Can I return this?"}, "expected": {"answer": "yes"}, "tags": ["refund"]}
```

`expected`, `tags`, `fixtures_id` and `reference_output` are optional.
