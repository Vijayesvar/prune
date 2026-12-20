# CI

## `prune check`

```bash
prune check --max-cost-increase 10% --min-saving 10% --baseline .prune/latest/results.json --summary summary.md
```

A quick audit (fewer repeats, cached trials reused) that exits:

- `3` when baseline cost per task rose more than `--max-cost-increase` against `--baseline`, or an
  agent became safe to cut with a saving above `--min-saving`;
- `2` when the budget stopped it, `1` on configuration errors, `0` otherwise.

`--summary` writes a Markdown table for a pull request comment.

## GitHub Action

```yaml
name: prune
on: pull_request
permissions: { contents: read, pull-requests: write }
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
        env:
          OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
          # PRUNE_API_KEY and PRUNE_API_URL: only for the planned hosted app; the push step runs
          # only when both are set.
```

The Action only runs when the pull request touches `paths`, posts one comment (and updates it on
later pushes), uploads the reports as an artifact and fails the job on exit codes 1, 2 and 4 (and 3
with `fail-on-findings: true`).

## `prune diff`

```bash
prune diff old/results.json new/results.json          # Markdown
prune diff old/results.json new/results.json --json
```
