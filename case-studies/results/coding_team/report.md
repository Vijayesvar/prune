# Prune audit: coding_team_real

_Generated 2026-12-20 10:46 UTC by prune 0.1.0 · config `a8f3146ebf2dc2ae`_

## Summary

Removing critic, planner, tester from the 4-agent team cuts cost by about 84% with a quality change of +0.033 (within the ±0.05 margin), and every constraint holds.

| Baseline quality | Quality after the cut [CI of the change] | Cost saving | Agents removed | Audit cost | Pays for itself after |
|---|---|---|---|---|---|
| 0.953 | 0.987 (+0.033 [+0.000, +0.100]) | 84.2%  | 3 of 4 | $0.0533 | ~120 tasks |

## Recommended team

- **Remove:** critic, planner, tester
- **Keep:** coder
- Quality delta: +0.033 [+0.000, +0.100]
- Cost saving: 84.2% · token saving: 86.1% · latency saving: 81.6%
- Final validation: passed

## Per-agent findings

Baseline quality is 0.953. "Without it" is the quality of the team with that agent removed.

| Agent | Verdict | Quality without it | Quality delta [CI] | Cost change [CI] | Saves per 1,000 tasks | Audit cost | Cost share | Trials | Notes |
|---|---|---|---|---|---|---|---|---|---|
| planner | safe to cut | 0.953 | +0.000 [+0.000, +0.000] | -38.8% [-44.3%, -33.1%] | $0.2075 | $0.0085 | 30% | 25 |  |
| coder | not removable | n/a | n/a | n/a | n/a | $0.0000 | 24% | 0 | coder is protected |
| tester | safe to cut | 0.980 | +0.027 [+0.000, +0.080] | -26.4% [-29.4%, -23.5%] | $0.1412 | $0.0079 | 22% | 20 |  |
| critic | safe to cut | 1.000 | +0.047 [+0.000, +0.140] | -25.7% [-27.4%, -24.0%] | $0.1375 | $0.0080 | 25% | 20 |  |

## Combinations tested

| Removed together | Verdict | Quality delta [CI] | Cost saving | Constraints | Note |
|---|---|---|---|---|---|
| planner + tester | safe to cut | -0.013 [-0.040, +0.000] | 65.9% | pass |  |
| critic + tester | safe to cut | +0.007 [+0.000, +0.020] | 46.4% | pass | overlapping pair tested together |
| critic + planner + tester | safe to cut | +0.033 [+0.000, +0.100] | 84.2% | pass |  |

Possibly overlapping agents (tested together): tester & critic.

## Constraint results

| Agent removed | Metric | Rule | Threshold | Delta [CI] | Result |
|---|---|---|---|---|---|
| planner | failure_rate | max_increase | 0.05 | +0.000 [+0.000, +0.000] | pass |
| tester | failure_rate | max_increase | 0.05 | +0.000 [+0.000, +0.000] | pass |
| critic | failure_rate | max_increase | 0.05 | +0.000 [+0.000, +0.000] | pass |

## Tasks most hurt by each cut

No task got worse by more than 0.2 when any single agent was removed.

## Cost share per agent

| Agent | Share of baseline cost |
|---|---|
| coder | 23.6% |
| critic | 25.1% |
| planner | 29.7% |
| tester | 21.6% |

## Method and settings

Every task ran with the full team (baseline) and with each removable agent taken out, 2 to 3 times. Quality deltas are paired by task and their 90% confidence intervals come from a bootstrap over tasks (10000 resamples). An agent is *safe to cut* when the lower bound of its quality delta is above −0.05 and every constraint passes.

- Tasks: 10 · baseline trials: 30 · baseline quality: 0.953
- Baseline cost per task: $0.0005 · tokens per task: 1779 · latency p95: 15459 ms · failure rate: 0.0%
- Adapter: crewai · seed: 42 · max combination size: 3 · pricing table: 2026-12-01

## Audit spend

- Workflow runs: $0.0533
- Judge calls: $0.0000
- Total: $0.0533 of a $0.6000 budget

## Warnings

None.
