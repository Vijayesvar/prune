# Prune check — GitHub Action

Runs `prune check` on pull requests that touch your agents, posts (or updates) one summary
comment with the findings table, and uploads the report as a build artifact. Model API keys come
from your repository secrets. (A push step for the planned hosted app runs only when both
`PRUNE_API_KEY` and `PRUNE_API_URL` are set; the hosted app is not available yet.)

```yaml
name: prune
on:
  pull_request:
permissions:
  contents: read
  pull-requests: write
jobs:
  prune:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }
      - uses: Vijayesvar/prune/action@v1
        with:
          config: prune.yaml
          paths: |
            src/agents/**
            prune.yaml
          max-cost-increase: 10%
          min-saving: 10%
          extra-install: -r requirements.txt
        env:
          OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
          # PRUNE_API_KEY + PRUNE_API_URL: only for the planned hosted app (not available yet)
```

Exit codes of `prune check`: 0 fine, 1 config error, 2 budget stopped the audit, 3 something
to act on. The job fails on 1 and 2, and on 3 only when `fail-on-findings: true`.
