# Prune audit: game_builder_crew

_Generated 2026-12-20 11:39 UTC by prune 0.1.1 · config `4893edd9107c1c25`_

## Summary

Removing chief_software_quality_control_engineer, software_quality_control_engineer from the 3-agent team cuts cost by about 74% with a quality change of +0.000 (within the ±0.05 margin), and every constraint holds.

| Baseline quality | Quality after the cut [CI of the change] | Cost saving | Agents removed | Audit cost | Pays for itself after |
|---|---|---|---|---|---|
| 1.000 | 1.000 (+0.000 [+0.000, +0.000]) | 74.0%  | 2 of 3 | $0.1083 | ~120 tasks |

## Recommended team

- **Remove:** chief_software_quality_control_engineer, software_quality_control_engineer
- **Keep:** senior_software_engineer
- Quality delta: +0.000 [+0.000, +0.000]
- Cost saving: 74.0% · token saving: 82.4% · latency saving: 63.7%
- Final validation: passed

## Per-agent findings

Baseline quality is 1.000. "Without it" is the quality of the team with that agent removed.

| Agent | Verdict | Quality without it | Quality delta [CI] | Cost change [CI] | Saves per 1,000 tasks | Audit cost | Cost share | Trials | Notes |
|---|---|---|---|---|---|---|---|---|---|
| senior_software_engineer | safe to cut | 0.995 | -0.005 [-0.015, +0.000] | -37.5% [-40.4%, -35.0%] | $0.4537 | $0.0151 | 26% | 20 |  |
| software_quality_control_engineer | safe to cut | 1.000 | +0.000 [+0.000, +0.000] | -38.4% [-38.7%, -38.1%] | $0.4644 | $0.0149 | 33% | 20 |  |
| chief_software_quality_control_engineer | safe to cut | 1.000 | +0.000 [+0.000, +0.000] | -40.8% [-41.6%, -40.0%] | $0.4924 | $0.0143 | 41% | 20 |  |

## Combinations tested

| Removed together | Verdict | Quality delta [CI] | Cost saving | Constraints | Note |
|---|---|---|---|---|---|
| chief_software_quality_control_engineer + software_quality_control_engineer | safe to cut | +0.000 [+0.000, +0.000] | 74.0% | pass |  |
| chief_software_quality_control_engineer + senior_software_engineer + software_quality_control_engineer | — | n/a | 0.0% | pass | invalid removal: removing every agent leaves nothing to run |

## Constraint results

| Agent removed | Metric | Rule | Threshold | Delta [CI] | Result |
|---|---|---|---|---|---|
| senior_software_engineer | failure_rate | max_increase | 0.05 | +0.000 [+0.000, +0.000] | pass |
| software_quality_control_engineer | failure_rate | max_increase | 0.05 | +0.000 [+0.000, +0.000] | pass |
| chief_software_quality_control_engineer | failure_rate | max_increase | 0.05 | +0.000 [+0.000, +0.000] | pass |

## Tasks most hurt by each cut

No task got worse by more than 0.2 when any single agent was removed.

## Cost share per agent

| Agent | Share of baseline cost |
|---|---|
| chief_software_quality_control_engineer | 41.4% |
| senior_software_engineer | 25.9% |
| software_quality_control_engineer | 32.7% |

## Method and settings

Every task ran with the full team (baseline) and with each removable agent taken out, 2 to 3 times. Quality deltas are paired by task and their 90% confidence intervals come from a bootstrap over tasks (10000 resamples). An agent is *safe to cut* when the lower bound of its quality delta is above −0.05 and every constraint passes.

- Tasks: 10 · baseline trials: 30 · baseline quality: 1.000
- Baseline cost per task: $0.0012 · tokens per task: 3785 · latency p95: 23563 ms · failure rate: 0.0%
- Adapter: crewai · seed: 42 · max combination size: 3 · pricing table: 2026-12-01

## Audit spend

- Workflow runs: $0.0900
- Judge calls: $0.0183
- Total: $0.1083 of a $0.6000 budget

## Warnings

- LLM judge not calibrated: run `prune calibrate`
