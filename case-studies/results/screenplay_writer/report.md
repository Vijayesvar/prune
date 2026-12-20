# Prune audit: screenplay_writer_crew

_Generated 2026-12-20 10:46 UTC by prune 0.1.0 · config `885fbbd8177990c7`_

## Summary

No agent in the 3-agent team can be removed without hurting results or breaking a constraint, given the evidence collected.

| Baseline quality | Quality after the cut [CI of the change] | Cost saving | Agents removed | Audit cost | Pays for itself after |
|---|---|---|---|---|---|
| 0.925 | 0.925 (no change) | 0.0%  | 0 of 3 | $0.0611 | n/a |

## Recommended team

Keep the whole team: analyse, scriptwriter, formatter. (nothing can be cut)

## Per-agent findings

Baseline quality is 0.925. "Without it" is the quality of the team with that agent removed.

| Agent | Verdict | Quality without it | Quality delta [CI] | Cost change [CI] | Saves per 1,000 tasks | Audit cost | Cost share | Trials | Notes |
|---|---|---|---|---|---|---|---|---|---|
| analyse | keep | 0.095 | -0.830 [-0.885, -0.775] | -88.8% [-89.7%, -88.0%] | $0.6963 | $0.0018 | 40% | 20 |  |
| scriptwriter | insufficient evidence | 0.835 | -0.090 [-0.173, -0.015] | -37.2% [-41.0%, -33.0%] | $0.2918 | $0.0148 | 28% | 30 | confidence interval spans the margin |
| formatter | keep | 0.462 | -0.463 [-0.488, -0.440] | -34.0% [-38.0%, -29.4%] | $0.2664 | $0.0104 | 32% | 20 |  |

## Combinations tested

No combinations were needed.

## Constraint results

| Agent removed | Metric | Rule | Threshold | Delta [CI] | Result |
|---|---|---|---|---|---|
| analyse | failure_rate | max_increase | 0.05 | +0.000 [+0.000, +0.000] | pass |
| scriptwriter | failure_rate | max_increase | 0.05 | +0.000 [+0.000, +0.000] | pass |
| formatter | failure_rate | max_increase | 0.05 | +0.000 [+0.000, +0.000] | pass |

## Tasks most hurt by each cut

### Without analyse

| Task | Quality drop | Input |
|---|---|---|
| s7 | -1.00 | {"discussion": "Newsgroup: comp.os.linux\n\nKenji: Rolling-release distros are … |
| s1 | -0.95 | {"discussion": "Newsgroup: rec.bicycles\n\nDana: Bike lanes on Elm Street were … |
| s6 | -0.90 | {"discussion": "Newsgroup: alt.education\n\nJonas: Homework in primary school d… |
| s9 | -0.90 | {"discussion": "Newsgroup: rec.gardening\n\nMei: Lawns are a waste of water. Re… |
| s3 | -0.85 | {"discussion": "Newsgroup: misc.consumers\n\nHana: Extended warranties are a wa… |
| s8 | -0.85 | {"discussion": "Newsgroup: misc.jobs\n\nInes: Four-day weeks should be standard… |
| s10 | -0.80 | {"discussion": "Newsgroup: soc.history\n\nFelix: Museums should return artifact… |
| s2 | -0.70 | {"discussion": "Newsgroup: comp.lang.python\n\nPriya: Type hints make Python co… |
| s5 | -0.70 | {"discussion": "Newsgroup: sci.space\n\nRavi: Sending people to Mars this decad… |
| s4 | -0.65 | {"discussion": "Newsgroup: rec.food.cooking\n\nSam: Cast iron is overrated. It'… |

### Without scriptwriter

| Task | Quality drop | Input |
|---|---|---|
| s9 | -0.40 | {"discussion": "Newsgroup: rec.gardening\n\nMei: Lawns are a waste of water. Re… |
| s8 | -0.32 | {"discussion": "Newsgroup: misc.jobs\n\nInes: Four-day weeks should be standard… |

### Without formatter

| Task | Quality drop | Input |
|---|---|---|
| s1 | -0.53 | {"discussion": "Newsgroup: rec.bicycles\n\nDana: Bike lanes on Elm Street were … |
| s5 | -0.53 | {"discussion": "Newsgroup: sci.space\n\nRavi: Sending people to Mars this decad… |
| s10 | -0.50 | {"discussion": "Newsgroup: soc.history\n\nFelix: Museums should return artifact… |
| s7 | -0.50 | {"discussion": "Newsgroup: comp.os.linux\n\nKenji: Rolling-release distros are … |
| s4 | -0.48 | {"discussion": "Newsgroup: rec.food.cooking\n\nSam: Cast iron is overrated. It'… |
| s2 | -0.45 | {"discussion": "Newsgroup: comp.lang.python\n\nPriya: Type hints make Python co… |
| s3 | -0.42 | {"discussion": "Newsgroup: misc.consumers\n\nHana: Extended warranties are a wa… |
| s8 | -0.42 | {"discussion": "Newsgroup: misc.jobs\n\nInes: Four-day weeks should be standard… |
| s6 | -0.40 | {"discussion": "Newsgroup: alt.education\n\nJonas: Homework in primary school d… |
| s9 | -0.40 | {"discussion": "Newsgroup: rec.gardening\n\nMei: Lawns are a waste of water. Re… |


## Cost share per agent

| Agent | Share of baseline cost |
|---|---|
| analyse | 40.1% |
| formatter | 32.2% |
| scriptwriter | 27.7% |

## Method and settings

Every task ran with the full team (baseline) and with each removable agent taken out, 2 to 3 times. Quality deltas are paired by task and their 90% confidence intervals come from a bootstrap over tasks (10000 resamples). An agent is *safe to cut* when the lower bound of its quality delta is above −0.05 and every constraint passes.

- Tasks: 10 · baseline trials: 30 · baseline quality: 0.925
- Baseline cost per task: $0.0008 · tokens per task: 2614 · latency p95: 17364 ms · failure rate: 0.0%
- Adapter: crewai · seed: 42 · max combination size: 3 · pricing table: 2026-12-01

## Audit spend

- Workflow runs: $0.0504
- Judge calls: $0.0107
- Total: $0.0611 of a $0.6000 budget

## Warnings

- LLM judge not calibrated: run `prune calibrate`
