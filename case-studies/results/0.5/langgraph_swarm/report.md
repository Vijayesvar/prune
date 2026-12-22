# Prune audit: langgraph_swarm_quickstart

_Generated 2026-12-22 04:57 UTC by prune 0.4.0 · config `e23b59e3bf3412a1`_

## Summary

No agent in the 2-agent team can be removed without hurting results or breaking a constraint, given the evidence collected. Bob never ran in the baseline: it costs nothing today, so Prune did not test removing it. Check the team routes work to it.

| Baseline quality | Quality after the cut [CI of the change] | Cost saving | Agents removed | Audit cost | Pays for itself after |
|---|---|---|---|---|---|
| 1.000 | 1.000 (no change) | 0.0%  | 0 of 2 | $0.0060 | n/a |

## Recommended team

Keep the whole team: Alice, Bob. (nothing can be cut)

## How sure this is

- Tasks: 60 tasks, none held out, so the final check reran the search tasks with more runs. Each verdict needs at least 20 tasks.
- With 60 tasks, Prune can rule out a drop of about 5.0 points, inside your 5-point margin.
- Prune only tests the tasks you gave it. Agents that matter for other kinds of request may still be needed.
## Per-agent findings

Baseline quality is 1.000. "Without it" is the quality of the team with that agent removed.

| Agent | Verdict | Quality without it | Quality delta [CI] | Cost change [CI] | Saves per 1,000 tasks | Audit cost | Cost share | Tasks / runs | Notes |
|---|---|---|---|---|---|---|---|---|---|
| Alice | not removable | n/a | n/a | n/a | n/a | $0.0000 | 100% | 0 / 0 | Alice is protected |
| Bob | never ran | n/a | n/a | n/a | n/a | $0.0000 | 0% | 0 / 0 | made no model or tool call in 120 baseline runs, so removing it was not tested. It costs nothing today; check the team actually routes work to it |

## Agents that never ran

These made no model or tool call in any baseline run. Prune found them from the traces alone, without extra runs, and did not test removing them: removing an agent that never runs saves nothing today. Check that the team routes work to them, or delete them as dead code.

- **Bob**: made no model or tool call in 120 baseline runs, so removing it was not tested. It costs nothing today; check the team actually routes work to it

## Combinations tested

No combinations were needed.

## Constraint results

| Agent removed | Metric | Rule | Threshold | Delta [CI] | Result |
|---|---|---|---|---|---|

## Tasks most hurt by each cut

No task got worse by more than 0.2 when any single agent was removed.

## Cost share per agent

| Agent | Share of baseline cost |
|---|---|
| Alice | 100.0% |

## Method and settings

Every task ran with the full team (baseline) and with each removable agent taken out, 2 to 3 times. Quality deltas are paired by task and their 90% confidence intervals come from a bootstrap over tasks (10000 resamples). An agent is *safe to cut* when the lower bound of its quality delta is above −0.05 and every constraint passes.

- Tasks: 60 · baseline trials: 120 · baseline quality: 1.000
- Baseline cost per task: $0.0001 · tokens per task: 222 · latency p95: 3283 ms · failure rate: 0.0%
- Adapter: langgraph · seed: 42 · max combination size: 3 · pricing table: 2026-12-01

## Audit spend

- Workflow runs: $0.0060
- Judge calls: $0.0000
- Total: $0.0060 of a $0.2000 budget

## Warnings

None.
