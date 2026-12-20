# Prune audit: langgraph_supervisor_quickstart

_Generated 2026-12-20 10:44 UTC by prune 0.1.0 · config `8b7f423720c0c58d`_

## Summary

Removing math_expert from the 3-agent team cuts cost by about -7% with a quality change of +0.250 (within the ±0.05 margin), and every constraint holds.

| Baseline quality | Quality after the cut [CI of the change] | Cost saving | Agents removed | Audit cost | Pays for itself after |
|---|---|---|---|---|---|
| 0.750 | 1.000 (+0.250 [+0.083, +0.500]) | -7.4%  | 1 of 3 | $0.0197 | n/a |

## Recommended team

- **Remove:** math_expert
- **Keep:** supervisor, research_expert
- Quality delta: +0.250 [+0.083, +0.500]
- Cost saving: -7.4% · token saving: -5.1% · latency saving: -5.6%
- Final validation: passed

## Per-agent findings

Baseline quality is 0.750. "Without it" is the quality of the team with that agent removed.

| Agent | Verdict | Quality without it | Quality delta [CI] | Cost change [CI] | Saves per 1,000 tasks | Audit cost | Cost share | Trials | Notes |
|---|---|---|---|---|---|---|---|---|---|
| supervisor | not removable | n/a | n/a | n/a | n/a | $0.0000 | 42% | 0 | supervisor is protected; supervisor is the entry agent and has no single successor |
| research_expert | keep | 0.000 | -0.750 [-0.917, -0.500] | -42.9% [-49.3%, -34.3%] | $0.0955 | $0.0030 | 53% | 24 |  |
| math_expert | improves when removed | 1.000 | +0.250 [+0.083, +0.500] | +7.4% [-1.6%, +22.5%] | $-0.0164 | $0.0086 | 5% | 36 |  |

## Combinations tested

No combinations were needed.

## Constraint results

| Agent removed | Metric | Rule | Threshold | Delta [CI] | Result |
|---|---|---|---|---|---|
| research_expert | failure_rate | max_increase | 0.05 | +0.000 [+0.000, +0.000] | pass |
| math_expert | failure_rate | max_increase | 0.05 | +0.000 [+0.000, +0.000] | pass |

## Tasks most hurt by each cut

### Without research_expert

| Task | Quality drop | Input |
|---|---|---|
| q1 | -1.00 | {"messages": [{"role": "user", "content": "What's the combined headcount of the… |
| q10 | -1.00 | {"messages": [{"role": "user", "content": "What is the difference between the l… |
| q2 | -1.00 | {"messages": [{"role": "user", "content": "What was the combined 2024 headcount… |
| q3 | -1.00 | {"messages": [{"role": "user", "content": "How many more employees did Amazon h… |
| q4 | -1.00 | {"messages": [{"role": "user", "content": "What was the average headcount of th… |
| q5 | -1.00 | {"messages": [{"role": "user", "content": "What was the combined 2024 headcount… |
| q6 | -1.00 | {"messages": [{"role": "user", "content": "How many more employees did Google h… |
| q8 | -1.00 | {"messages": [{"role": "user", "content": "What was the combined 2024 headcount… |
| q9 | -1.00 | {"messages": [{"role": "user", "content": "What was the combined 2024 headcount… |


## Cost share per agent

| Agent | Share of baseline cost |
|---|---|
| math_expert | 4.9% |
| research_expert | 53.0% |
| supervisor | 42.1% |

## Method and settings

Every task ran with the full team (baseline) and with each removable agent taken out, 2 to 3 times. Quality deltas are paired by task and their 90% confidence intervals come from a bootstrap over tasks (10000 resamples). An agent is *safe to cut* when the lower bound of its quality delta is above −0.05 and every constraint passes.

- Tasks: 12 · baseline trials: 36 · baseline quality: 0.750
- Baseline cost per task: $0.0002 · tokens per task: 964 · latency p95: 8125 ms · failure rate: 0.0%
- Adapter: langgraph · seed: 42 · max combination size: 3 · pricing table: 2026-12-01

## Audit spend

- Workflow runs: $0.0197
- Judge calls: $0.0000
- Total: $0.0197 of a $0.6000 budget

## Warnings

None.
