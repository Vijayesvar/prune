# Prune audit: screenplay_writer_crew

_Generated 2026-12-22 04:57 UTC by prune 0.4.0 · config `b057c4b7a5baac50`_

## Summary

Removing scriptwriter from the 3-agent team cuts cost by about 34% with a quality change of -0.009 (within the ±0.05 margin), and every constraint holds.

| Baseline quality | Quality after the cut [CI of the change] | Cost saving | Agents removed | Audit cost | Pays for itself after |
|---|---|---|---|---|---|
| 0.951 | 0.942 (-0.009 [-0.044, +0.020]) | 34.0%  | 1 of 3 | $0.2362 | ~1,200 tasks |

## Recommended team

- **Remove:** scriptwriter
- **Keep:** analyse, formatter
- Quality delta: -0.009 [-0.044, +0.020]
- Cost saving: 34.0% · token saving: 41.0% · latency saving: 28.6%
- Final validation: passed (not validated on held-out tasks (a 5-point margin needs about 60 held out; you have 60 tasks))

## How sure this is

- Tasks: 60 tasks, none held out, so the final check reran the search tasks with more runs. Each verdict needs at least 20 tasks.
- 3 agents tested; each verdict uses a 96.7% range so the audit as a whole is 90%. Margin: a drop of up to 5 points counts as no change.
- With 60 tasks, Prune can rule out a drop of about 7 points, not 5: expect 'not enough evidence' where the effect is near zero. More tasks narrow this.
- 180 runs saved.
- Stopped early because the agent clearly matters: analyse after 15 tasks, formatter after 15 tasks. Testing only stops early toward keep, never toward safe to cut.
- Prune only tests the tasks you gave it. Agents that matter for other kinds of request may still be needed.
## Per-agent findings

Baseline quality is 0.951. "Without it" is the quality of the team with that agent removed.

| Agent | Verdict | Quality without it | Quality delta [CI] | Cost change [CI] | Saves per 1,000 tasks | Audit cost | Cost share | Tasks / runs | Notes |
|---|---|---|---|---|---|---|---|---|---|
| analyse | keep | 0.083 | -0.867 [-0.933, -0.763] | -75.3% [-86.1%, -62.1%] | $0.4509 | $0.0051 | 43% | 15 / 30 |  |
| scriptwriter | safe to cut | 0.942 | -0.009 [-0.044, +0.020] | -34.0% [-36.2%, -31.8%] | $0.2036 | $0.0711 | 27% | 60 / 180 |  |
| formatter | keep | 0.455 | -0.495 [-0.537, -0.457] | -31.6% [-34.5%, -28.9%] | $0.1889 | $0.0142 | 31% | 15 / 30 |  |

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
| s11 | -1.00 | {"discussion": "Newsgroup: rec.food.cooking\n\nAna: Cast iron is the only pan y… |
| s13 | -1.00 | {"discussion": "Newsgroup: rec.gardening\n\nEli: Mulching every bed saves hours… |
| s2 | -1.00 | {"discussion": "Newsgroup: comp.lang.python\n\nPriya: Type hints make Python co… |
| s4 | -1.00 | {"discussion": "Newsgroup: rec.food.cooking\n\nSam: Cast iron is overrated. It'… |
| s1 | -0.95 | {"discussion": "Newsgroup: rec.bicycles\n\nDana: Bike lanes on Elm Street were … |
| s12 | -0.95 | {"discussion": "Newsgroup: comp.os.linux\n\nChloe: Rolling-release distros keep… |
| s6 | -0.95 | {"discussion": "Newsgroup: alt.education\n\nJonas: Homework in primary school d… |
| s7 | -0.95 | {"discussion": "Newsgroup: comp.os.linux\n\nKenji: Rolling-release distros are … |
| s3 | -0.90 | {"discussion": "Newsgroup: misc.consumers\n\nHana: Extended warranties are a wa… |
| s8 | -0.90 | {"discussion": "Newsgroup: misc.jobs\n\nInes: Four-day weeks should be standard… |

### Without scriptwriter

| Task | Quality drop | Input |
|---|---|---|
| s2 | -0.47 | {"discussion": "Newsgroup: comp.lang.python\n\nPriya: Type hints make Python co… |
| s8 | -0.40 | {"discussion": "Newsgroup: misc.jobs\n\nInes: Four-day weeks should be standard… |
| s39 | -0.30 | {"discussion": "Newsgroup: misc.legal\n\nQuinn: Small claims court is easy with… |
| s9 | -0.23 | {"discussion": "Newsgroup: rec.gardening\n\nMei: Lawns are a waste of water. Re… |

### Without formatter

| Task | Quality drop | Input |
|---|---|---|
| s5 | -0.65 | {"discussion": "Newsgroup: sci.space\n\nRavi: Sending people to Mars this decad… |
| s13 | -0.57 | {"discussion": "Newsgroup: rec.gardening\n\nEli: Mulching every bed saves hours… |
| s2 | -0.57 | {"discussion": "Newsgroup: comp.lang.python\n\nPriya: Type hints make Python co… |
| s15 | -0.55 | {"discussion": "Newsgroup: rec.sport.soccer\n\nIvan: Video review has made matc… |
| s8 | -0.55 | {"discussion": "Newsgroup: misc.jobs\n\nInes: Four-day weeks should be standard… |
| s10 | -0.50 | {"discussion": "Newsgroup: soc.history\n\nFelix: Museums should return artifact… |
| s11 | -0.50 | {"discussion": "Newsgroup: rec.food.cooking\n\nAna: Cast iron is the only pan y… |
| s4 | -0.50 | {"discussion": "Newsgroup: rec.food.cooking\n\nSam: Cast iron is overrated. It'… |
| s14 | -0.48 | {"discussion": "Newsgroup: sci.astronomy\n\nGrace: Light pollution laws would h… |
| s1 | -0.45 | {"discussion": "Newsgroup: rec.bicycles\n\nDana: Bike lanes on Elm Street were … |


## Cost share per agent

| Agent | Share of baseline cost |
|---|---|
| analyse | 42.6% |
| formatter | 30.5% |
| scriptwriter | 26.9% |

## Method and settings

Every task ran with the full team (baseline) and with each removable agent taken out, 2 to 3 times. Quality deltas are paired by task and their 90% confidence intervals come from a bootstrap over tasks (10000 resamples). An agent is *safe to cut* when the lower bound of its quality delta is above −0.05 and every constraint passes.

- Tasks: 60 · baseline trials: 180 · baseline quality: 0.951
- Baseline cost per task: $0.0006 · tokens per task: 2089 · latency p95: 16659 ms · failure rate: 0.0%
- Adapter: crewai · seed: 42 · max combination size: 3 · pricing table: 2026-12-01

## Audit spend

- Workflow runs: $0.1981
- Judge calls: $0.0381
- Total: $0.2362 of a $0.4000 budget

## Warnings

- LLM judge not calibrated: run `prune calibrate` and check its disagreements before trusting verdicts that rest on the judge
- the judge (gpt-4o-mini) is the same model as one of your agents, so it may favour that agent's style of answer. Use a different judge model if you can
- your scorer or agents are noisy: 45% of tasks scored differently between repeats of the full team, so verdicts need more runs (raise experiment.max_repeats)
