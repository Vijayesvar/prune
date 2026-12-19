# Benchmarks

## Method

Each audit uses the configuration in the example's `prune.yaml`: paired bootstrap with 10,000
resamples, 90% intervals, an equivalence margin of 0.02, 2 to 3–4 repeats with adaptive repeats
on the noisiest half of tasks, the overlap check, greedy combinations up to size 3, and final
validation of the recommended team.

The three examples run on Prune's **fake provider**: each simulated agent adds a fixed amount of
quality (with optional overlap, noise, failure dependencies and policy guards) and "spends"
tokens priced at $1 / $2 per million. Results are therefore exact and reproducible, and show
what the method does on teams whose ground truth is known. They are not claims about real models.

Run them yourself:

```bash
cd examples/support_team && prune audit
cd examples/research_team && prune audit
cd examples/coding_team  && prune audit
```

## Results (Prune 0.1.0, 2026-12-19)

### support_team — plain Python, 5 agents, 30 tasks

Ground truth: `reviewer` adds nothing; `policy_checker` adds no quality but prevents policy
violations; `writer` sends email.

| Agent | Verdict | Quality change [90% CI] | Cost saving | Cost share | Note |
|---|---|---|---|---|---|
| manager | not removable | | | 7% | protected |
| researcher | keep | -0.300 [-0.300, -0.300] | 33.1% | 33% | |
| policy_checker | keep | +0.000 [+0.000, +0.000] | 13.9% | 14% | breaks `policy_violation` |
| writer | not removable | | | 22% | side-effect tool |
| reviewer | **safe to cut** | +0.000 [+0.000, +0.000] | 24.6% | 25% | |

Recommended: remove `reviewer`. 24.6% cheaper, quality +0.000, validated. Simulated spend $1.40.

### research_team — LangGraph, 5 agents, 20 tasks

Ground truth: `web_researcher` and `docs_researcher` cover for each other; `reviewer` adds nothing.

| Agent | Verdict | Quality change | Cost saving | Cost share |
|---|---|---|---|---|
| planner | not removable (protected) | | | 7% |
| web_researcher | safe to cut | +0.000 | 33.2% | 33% |
| docs_researcher | safe to cut | +0.000 | 23.8% | 24% |
| writer | keep | -0.250 | 19.9% | 20% |
| reviewer | safe to cut | +0.000 | 16.7% | 17% |

Combinations tested: {web_researcher, docs_researcher} → quality -0.500, **keep**;
{reviewer, web_researcher} → +0.000, safe. Recommended: remove `reviewer` and `web_researcher`.
49.9% cheaper, validated. A one-at-a-time analysis would have suggested removing both
researchers. Simulated spend $1.23.

### coding_team — CrewAI, 4 agents, 10 tasks

| Agent | Verdict | Quality change | Cost saving | Cost share |
|---|---|---|---|---|
| planner | keep | -0.150 | 10.2% | 10% |
| coder | not removable (protected) | | | 45% |
| tester | keep | -0.200 | 25.0% | 25% |
| critic | safe to cut | +0.000 | 20.1% | 20% |

Recommended: remove `critic`. 20.1% cheaper, validated. Simulated spend $0.44.

### When nothing can be cut

The engine test suite includes a three-agent team where every agent contributes
(`test_nothing_to_cut_when_every_agent_helps` in `tests/test_engine_cases.py`): every agent is
"keep" and the recommendation is to change nothing. Audits of real systems where nothing could be cut belong here too.

## Public audits on real models

None yet. Each entry should list the system, models, task count, configuration, every verdict
(including "keep" and "not enough evidence"), audit spend, and a link to the report. The manual
`smoke` workflow (`.github/workflows/smoke.yml`) runs the examples against a real model with a
$5 cap and is the place to start.
