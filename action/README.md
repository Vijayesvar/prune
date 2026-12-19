# Prune check — GitHub Action

Runs `prune check` on pull requests that touch your agents, posts (or updates) one summary
comment with the findings table, uploads the report as a build artifact, and pushes results
to the hosted app when `PRUNE_API_KEY` is set. Model API keys come from your repository
secrets and are never sent to the hosted app.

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
      - uses: Vijayesvar/prune/action@main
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
          PRUNE_API_KEY: ${{ secrets.PRUNE_API_KEY }}   # optional
```

Exit codes of `prune check`: 0 fine, 1 config error, 2 budget stopped the audit, 3 something
to act on. The job fails on 1 and 2, and on 3 only when `fail-on-findings: true`.
