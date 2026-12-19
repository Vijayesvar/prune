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

## Realistic tasks on an open model (2026-12-19)

The `smoke` workflow ran each example's realistic task set (`prune.real.yaml`) on `qwen2.5:3b`
served by Ollama on CPU-only GitHub runners, with the same model as LLM judge. No API key, no
spend; the model was priced like gpt-4o-mini. Runs:
[50506675669](https://github.com/Vijayesvar/prune/actions/runs/50506675669) and, for the
plain-Python support team after a timeout fix,
[50521311834](https://github.com/Vijayesvar/prune/actions/runs/50521311834).

| Example | Tasks | Baseline quality | Recommended cut | Saving | Run time |
|---|---|---|---|---|---|
| coding_team (CrewAI) | 10 functions, hidden unit tests | 71% of tests pass | planner | 47.1% | 54 min |
| research_team (LangGraph) | 12 questions, two sources | 0.54 | none | — | 27 min |
| support_team (plain Python) | 16 emails, refund policy | 0.37 | none | — | 2 h 9 min |
| support_team (Agents SDK) | 16 emails, refund policy | 0.23 | none | — | 30 min |

Verdicts per agent (quality change when removed, 90% interval):

- **Coding:** planner *safe to cut* (+0.13 [−0.02, +0.30]); tester and critic *not enough
  evidence* (intervals about ±0.13 wide on 10 tasks). Planning adds nothing measurable for
  ten-line functions, and dropping it nearly halves the cost.
- **Research:** docs_researcher *keep* (−0.29 [−0.50, −0.10]); web_researcher, writer and reviewer
  *not enough evidence*. Both sources hold every fact and search returns it, but the 3B model often
  replies "nothing found" from the web results, so the docs researcher carries the team.
- **Support (plain Python):** researcher −0.10 [−0.19, −0.01], policy checker −0.04 [−0.14,
  +0.07], reviewer +0.03 [−0.02, +0.07]: all *not enough evidence*. The reviewer's quality holds,
  but a rise in policy violations could not be ruled out. On one email the team with the
  reviewer granted a refund the policy forbids while the team without it refused.
- **Support (Agents SDK):** all kept. The researcher often answers the customer itself instead of
  handing off, so the DECISION line is missing and quality is low; removing the reviewer (which
  ran on under 1% of cost) still clearly raised policy violations, because it also removes the
  writer's handoff tool and changes how the writer behaves.

What this shows:

- **Prune is conservative when the team is unreliable.** With a 3B model the agents disagree with
  themselves from run to run (Ollama is not deterministic at temperature 0 under batching), and
  Prune answers "not enough evidence" rather than guessing. Only the coding team, scored by unit
  tests, gave a confident cut.
- **The expected cuts (reviewer, critic, one researcher) were not confirmed on this model.** That
  needs a capable model (gpt-4o-mini or similar), more tasks or more repeats: run the workflow
  with `provider=openai`.
- **Bugs found and fixed along the way:** scorer weights were ignored; a combination that failed
  final validation was still shown as safe; agents that never run were not flagged; a baseline
  where 87.5% of runs timed out produced verdicts with no warning (reports now say so and name
  the error); and an inconclusive verdict caused by an unproven constraint was described as a
  wide quality interval.

An earlier run on `qwen2.5:1.5b` with placeholder tasks and a one-keyword score
([50500034419](https://github.com/Vijayesvar/prune/actions/runs/50500034419)) showed why the
realistic task sets were needed: removing a researcher *raised* the keyword score.

## Public audits on real models

None yet. Each entry should list the system, models, task count, configuration, every verdict
(including "keep" and "not enough evidence"), audit spend, and a link to the report. Run the
`smoke` workflow with `provider=openai` (needs the `OPENAI_API_KEY` secret, $5 cap) for a
full-size run on a hosted model.
