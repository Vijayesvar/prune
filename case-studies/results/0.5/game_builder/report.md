# Prune audit: game_builder_crew

_Generated 2026-12-22 04:57 UTC by prune 0.4.0 · config `463ed96e7c0c0baa`_

## Summary

Removing chief_software_quality_control_engineer, senior_software_engineer from the 3-agent team cuts cost by about 75% with a quality change of -0.008 (within the ±0.05 margin), and every constraint holds.

| Baseline quality | Quality after the cut [CI of the change] | Cost saving | Agents removed | Audit cost | Pays for itself after |
|---|---|---|---|---|---|
| 0.975 | 0.967 (-0.008 [-0.044, +0.023]) | 74.7%  | 2 of 3 | $0.5942 | ~730 tasks |

## Recommended team

- **Remove:** chief_software_quality_control_engineer, senior_software_engineer
- **Keep:** software_quality_control_engineer
- Quality delta: -0.008 [-0.044, +0.023]
- Cost saving: 74.7% · token saving: 81.3% · latency saving: 68.7%
- Final validation: passed (not validated on held-out tasks (a 5-point margin needs about 60 held out; you have 60 tasks))

## How sure this is

- Tasks: 60 tasks, none held out, so the final check reran the search tasks with more runs. Each verdict needs at least 20 tasks.
- 3 agents tested; each verdict uses a 96.7% range so the audit as a whole is 90%. Margin: a drop of up to 5 points counts as no change.
- With 60 tasks, Prune can rule out a drop of about 7 points, not 5: expect 'not enough evidence' where the effect is near zero. More tasks narrow this.
- Prune only tests the tasks you gave it. Agents that matter for other kinds of request may still be needed.
## Per-agent findings

Baseline quality is 0.975. "Without it" is the quality of the team with that agent removed.

| Agent | Verdict | Quality without it | Quality delta [CI] | Cost change [CI] | Saves per 1,000 tasks | Audit cost | Cost share | Tasks / runs | Notes |
|---|---|---|---|---|---|---|---|---|---|
| senior_software_engineer | safe to cut | 0.970 | -0.006 [-0.031, +0.021] | -40.8% [-42.8%, -38.8%] | $0.4425 | $0.0770 | 26% | 60 / 120 |  |
| software_quality_control_engineer | insufficient evidence | 0.961 | -0.014 [-0.050, +0.017] | -38.1% [-39.6%, -35.6%] | $0.4131 | $0.1011 | 33% | 60 / 150 | confidence interval spans the margin; looked safe to cut with fewer repeats, but not after final validation |
| chief_software_quality_control_engineer | safe to cut | 0.974 | -0.001 [-0.037, +0.029] | -41.8% [-42.6%, -41.1%] | $0.4529 | $0.0758 | 42% | 60 / 120 |  |

## Combinations tested

| Removed together | Verdict | Quality delta [CI] | Cost saving | Constraints | Note |
|---|---|---|---|---|---|
| chief_software_quality_control_engineer + senior_software_engineer | safe to cut | -0.008 [-0.044, +0.023] | 74.7% | pass |  |
| chief_software_quality_control_engineer + senior_software_engineer + software_quality_control_engineer | — | n/a | 0.0% | pass | invalid removal: removing every agent leaves nothing to run |

Possibly overlapping agents (tested together): senior_software_engineer & software_quality_control_engineer, senior_software_engineer & chief_software_quality_control_engineer.

## Constraint results

| Agent removed | Metric | Rule | Threshold | Delta [CI] | Result |
|---|---|---|---|---|---|
| senior_software_engineer | failure_rate | max_increase | 0.05 | +0.000 [+0.000, +0.000] | pass |
| software_quality_control_engineer | failure_rate | max_increase | 0.05 | +0.000 [+0.000, +0.000] | pass |
| chief_software_quality_control_engineer | failure_rate | max_increase | 0.05 | +0.000 [+0.000, +0.000] | pass |

## Tasks most hurt by each cut

### Without senior_software_engineer

| Task | Quality drop | Input |
|---|---|---|
| g19 | -0.36 | {"game": "A text game for the terminal, using only the Python standard library.… |
| g56 | -0.33 | {"game": "A text game for the terminal, using only the Python standard library.… |

### Without software_quality_control_engineer

| Task | Quality drop | Input |
|---|---|---|
| g19 | -0.68 | {"game": "A text game for the terminal, using only the Python standard library.… |
| g41 | -0.29 | {"game": "A text game for the terminal, using only the Python standard library.… |
| g38 | -0.22 | {"game": "A text game for the terminal, using only the Python standard library.… |
| g35 | -0.21 | {"game": "A text game for the terminal, using only the Python standard library.… |

### Without chief_software_quality_control_engineer

| Task | Quality drop | Input |
|---|---|---|
| g56 | -0.67 | {"game": "A text game for the terminal, using only the Python standard library.… |
| g44 | -0.33 | {"game": "A text game for the terminal, using only the Python standard library.… |


## Cost share per agent

| Agent | Share of baseline cost |
|---|---|
| chief_software_quality_control_engineer | 41.6% |
| senior_software_engineer | 25.7% |
| software_quality_control_engineer | 32.7% |

## Method and settings

Every task ran with the full team (baseline) and with each removable agent taken out, 2 to 3 times. Quality deltas are paired by task and their 90% confidence intervals come from a bootstrap over tasks (10000 resamples). An agent is *safe to cut* when the lower bound of its quality delta is above −0.05 and every constraint passes.

- Tasks: 60 · baseline trials: 180 · baseline quality: 0.975
- Baseline cost per task: $0.0011 · tokens per task: 3426 · latency p95: 31254 ms · failure rate: 0.0%
- Adapter: crewai · seed: 42 · max combination size: 3 · pricing table: 2026-12-01

## Audit spend

- Workflow runs: $0.4985
- Judge calls: $0.0957
- Total: $0.5942 of a $0.9700 budget

## Warnings

- LLM judge not calibrated: run `prune calibrate` and check its disagreements before trusting verdicts that rest on the judge
- the judge (gpt-4o-mini) is the same model as one of your agents, so it may favour that agent's style of answer. Use a different judge model if you can
- your scorer or agents are noisy: 27% of tasks scored differently between repeats of the full team, so verdicts need more runs (raise experiment.max_repeats)
