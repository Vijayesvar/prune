# Prune audit: langgraph_supervisor_quickstart

_Generated 2026-12-22 04:57 UTC by prune 0.4.0 · config `6f1c3896b07897eb`_

## Summary

Removing math_expert from the 3-agent team raises cost by about 3% and improves quality by +0.294 (interval +0.178 to +0.417), and every constraint holds.

| Baseline quality | Quality after the cut [CI of the change] | Cost saving | Agents removed | Audit cost | Pays for itself after |
|---|---|---|---|---|---|
| 0.550 | 0.844 (+0.294 [+0.178, +0.417]) | -3.5%  | 1 of 3 | $0.0768 | n/a |

## Recommended team

- **Remove:** math_expert
- **Keep:** supervisor, research_expert
- Quality delta: +0.294 [+0.178, +0.417]
- Cost saving: -3.5% · token saving: -3.5% · latency saving: -2.1%
- Final validation: passed (not validated on held-out tasks (a 5-point margin needs about 60 held out; you have 60 tasks))

## How sure this is

- Tasks: 60 tasks, none held out, so the final check reran the search tasks with more runs. Each verdict needs at least 20 tasks.
- 2 agents tested; each verdict uses a 95.0% range so the audit as a whole is 90%. Margin: a drop of up to 5 points counts as no change.
- With 60 tasks, Prune can rule out a drop of about 6 points, not 5: expect 'not enough evidence' where the effect is near zero. More tasks narrow this.
- 90 runs saved.
- Stopped early because the agent clearly matters: research_expert after 15 tasks. Testing only stops early toward keep, never toward safe to cut.
- Prune only tests the tasks you gave it. Agents that matter for other kinds of request may still be needed.
## Per-agent findings

Baseline quality is 0.550. "Without it" is the quality of the team with that agent removed.

| Agent | Verdict | Quality without it | Quality delta [CI] | Cost change [CI] | Saves per 1,000 tasks | Audit cost | Cost share | Tasks / runs | Notes |
|---|---|---|---|---|---|---|---|---|---|
| supervisor | not removable | n/a | n/a | n/a | n/a | $0.0000 | 43% | 0 / 0 | supervisor is protected; supervisor is the entry agent and has no single successor |
| research_expert | keep | 0.000 | -0.750 [-0.938, -0.562] | -40.6% [-47.2%, -31.7%] | $0.0806 | $0.0039 | 50% | 16 / 31 |  |
| math_expert | improves when removed | 0.844 | +0.294 [+0.178, +0.417] | +3.5% [+0.2%, +7.7%] | $-0.0069 | $0.0370 | 7% | 60 / 180 |  |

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
| q13 | -1.00 | {"messages": [{"role": "user", "content": "What was the combined 2024 headcount… |
| q14 | -1.00 | {"messages": [{"role": "user", "content": "How many more employees did Apple ha… |
| q15 | -1.00 | {"messages": [{"role": "user", "content": "What was the combined 2024 headcount… |
| q2 | -1.00 | {"messages": [{"role": "user", "content": "What was the combined 2024 headcount… |
| q3 | -1.00 | {"messages": [{"role": "user", "content": "How many more employees did Amazon h… |
| q4 | -1.00 | {"messages": [{"role": "user", "content": "What was the average headcount of th… |
| q5 | -1.00 | {"messages": [{"role": "user", "content": "What was the combined 2024 headcount… |
| q6 | -1.00 | {"messages": [{"role": "user", "content": "How many more employees did Google h… |

### Without math_expert

| Task | Quality drop | Input |
|---|---|---|
| q4 | -0.33 | {"messages": [{"role": "user", "content": "What was the average headcount of th… |


## Cost share per agent

| Agent | Share of baseline cost |
|---|---|
| math_expert | 6.6% |
| research_expert | 50.4% |
| supervisor | 43.1% |

## Method and settings

Every task ran with the full team (baseline) and with each removable agent taken out, 2 to 3 times. Quality deltas are paired by task and their 90% confidence intervals come from a bootstrap over tasks (10000 resamples). An agent is *safe to cut* when the lower bound of its quality delta is above −0.05 and every constraint passes.

- Tasks: 60 · baseline trials: 180 · baseline quality: 0.550
- Baseline cost per task: $0.0002 · tokens per task: 894 · latency p95: 7167 ms · failure rate: 0.0%
- Adapter: langgraph · seed: 42 · max combination size: 3 · pricing table: 2026-12-01

## Audit spend

- Workflow runs: $0.0768
- Judge calls: $0.0000
- Total: $0.0768 of a $0.2000 budget

## Warnings

None.
