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

The support example takes about 15 seconds. The CrewAI one takes several minutes: CrewAI adds
overhead to each of its ~5,000 simulated runs.

## Results (Prune 0.1.0, 2026-12-19)

These ran on 30, 20 and 10 tasks with Prune 0.1.0, which gave zero-width intervals when every
task scored the same. Prune 0.4.0 would call none of these cuts on that many tasks (see
[accuracy](accuracy.md)), so the examples now have 300 tasks and a 5-point margin. On 0.4.0 the
support example cuts the same reviewer, 24.6% cheaper, with quality +0.000 [-0.050, +0.050] on
60 held-out tasks.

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

## gpt-4o-mini, examples and public templates (2026-12-20)

All seven audits ran on `gpt-4o-mini` through the OpenAI API, with gpt-4o-mini also as the LLM
judge, each capped at $0.60. Total spend for the seven results below: **$0.35**. No run failed and no audit
reached its cap. Runs: examples
[50614594488](https://github.com/Vijayesvar/prune/actions/runs/50614594488), public templates
[50614598677](https://github.com/Vijayesvar/prune/actions/runs/50614598677); reruns with stricter scoring for the game builder
[50619474600](https://github.com/Vijayesvar/prune/actions/runs/50619474600) and the plain-Python support team
[50619478719](https://github.com/Vijayesvar/prune/actions/runs/50619478719). The three public
templates are described in [`case-studies/`](https://github.com/Vijayesvar/prune/blob/main/case-studies/README.md).

| Audit | Scored by | Quality: full team → after the cut (change, 90% interval) | Recommended cut | Cost change | Audit cost |
|---|---|---|---|---|---|
| coding_team (CrewAI) | hidden unit tests | 0.953 → 0.986 (+0.033, +0.000 to +0.100) | planner, tester, critic | −84% | $0.053 |
| game builder (crewAI-examples) | runs the game + strict judge | 1.000 → 1.000 (0.000, 0.000 to 0.000) | both QA engineers | −74% | $0.108 |
| supervisor (langgraph-supervisor quickstart) | exact numeric answer | 0.750 → 1.000 (+0.250, +0.083 to +0.500) | math expert | **+7%** | $0.020 |
| research_team (LangGraph) | facts + judge | 1.000 → 1.000 (0.000) | web researcher, writer | −46% | $0.025 |
| screenplay writer (crewAI-examples) | format + judge | 0.925, no cut | none | — | $0.061 |
| support_team (plain Python) | decision, policy, judge on the reply | 0.927 → 0.938 (+0.010, −0.017 to +0.042) | reviewer | −27% | $0.059 |
| support_team (Agents SDK) | decision, policy, judge | 0.927, no cut | none; reviewer **never ran** | — | $0.027 |

Notes:

- **Supervisor:** on 3 of 12 questions, on all 3 repeats, the supervisor sent the question
  straight to the math expert, which has no company data and asked the user for the number.
  Without the math expert the supervisor goes to the research expert, which looks the number up
  and does the arithmetic, and all 12 answers are right. This is a routing failure that removing
  the agent fixes; a better supervisor prompt might fix it too.
- **Research team:** gpt-4o-mini answers every task perfectly with or without any one agent, so
  these tasks are too easy to separate the agents. Treat this row as weak evidence.
- **Game builder:** all ten games, with a judge that lists the request's rules and checks each. The
  full crew scored 1.000 on every game, so the games are too easy to show what the reviewers add:
  weak evidence. The first run (six games, lenient judge) cut only the chief QA engineer: 0.994 →
  0.988, 42% cheaper, $0.073.
- **Screenplay writer:** the analyst is the only agent whose task receives the discussion, so
  without it the crew never sees its input. Nothing is redundant; the template's structure makes
  the analyst load-bearing.
- **Support teams:** the plain-Python reviewer is a validated cut on gpt-4o-mini (−27%) and on
  qwen2.5:7b (−25%). The first gpt-4o-mini run said not enough evidence (−0.031, −0.087 to +0.017),
  but its judge scored the whole output, including the `ran` list naming the agents; it now scores
  only the reply. The
  Agents SDK reviewer made no model or tool call in 32 baseline runs and is reported as
  *never ran*, not as a saving.

### Checking the judge

The headline cuts do not rest on the LLM judge: the coding team is scored by unit tests, the
supervisor by exact answers, and the game builder mostly by running the game (weight 2 of 3).

**No human check yet.** A first comparison of 20 pairs (full team against the team without one
agent, in random order, built by [`scripts/judge_pairs.py`](https://github.com/Vijayesvar/prune/blob/main/scripts/judge_pairs.py)) was
scored by a second model, Claude, not by a person. It agreed with the judge on 15 of 20, but it
is not counted as evidence, for two reasons:

- It was not a human judgement, which is what the check is for.
- It was not blind: 6 of the 20 pairs, from the plain-Python support team, included the `ran`
  list naming the agents, which shows which output came from the full team. The same example's
  judge was also scoring the whole output, `ran` list included; its config now scores only the
  answer.

No human check has been done. The pair builder now hides those fields, and the game rubric is
stricter, so a later check can start from [`scripts/judge_pairs.py`](https://github.com/Vijayesvar/prune/blob/main/scripts/judge_pairs.py).

## Cheaper models: gpt-4o to gpt-4o-mini (2026-12-20)

The cheaper-model test (`downgrade` in `prune.yaml`) on two examples run on gpt-4o, each agent
tried alone on gpt-4o-mini. To keep the cost down each audit used 6 tasks and a $0.40 cap; the
two cost $0.51 together. Cost change is per task, against the full team on gpt-4o.

| Team | Agent | Quality change [90% CI] | Cost change | Result |
|---|---|---|---|---|
| research_team (LangGraph) | planner | +0.000 [+0.000, +0.000] | −17.9% | safe to downgrade |
| research_team (LangGraph) | web_researcher | +0.000 [+0.000, +0.000] | −16.9% | safe to downgrade |
| research_team (LangGraph) | reviewer | +0.000 [+0.000, +0.000] | −21.0% | safe to downgrade |
| support_team (Agents SDK) | triage | −0.009 [−0.042, +0.028] | −22.6% | safe to downgrade |
| support_team (Agents SDK) | researcher | −0.065 [−0.194, +0.065] | −31.9% | not enough evidence |
| support_team (Agents SDK) | writer | +0.000 [−0.167, +0.185] | −46.1% | not enough evidence |

Limits: 6 tasks is few, so two of the support agents stay undecided. The research tasks are too
easy to separate the models (every run scored 1.0), so those three results are weak evidence.
Agents the recommended cut removes are not tried. Runs:
[research_team](https://github.com/Vijayesvar/prune/actions/runs/50633154016),
[support_team](https://github.com/Vijayesvar/prune/actions/runs/50633141021).

A first attempt targeted gpt-4.1-nano, which OpenAI has retired: every run on it failed. Prune
now reports that case with the provider's error instead of a verdict.

## Public audits on real models

The three public templates above. Each entry lists the system, models, task count,
configuration, every verdict (including "keep" and "not enough evidence"), audit spend, and a
link to the run.
