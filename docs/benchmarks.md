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

## Smoke test on an open model (2026-12-19)

The `smoke` workflow ([run 50500034419](https://github.com/Vijayesvar/prune/actions/runs/50500034419))
ran every example against `qwen2.5:1.5b` served by Ollama on a CPU-only GitHub runner. No API
key, no spend. To fit the runner, each audit used 8 tasks, at most 3 repeats and replies capped at
160 tokens, and the model was priced like gpt-4o-mini. Quality is the examples' simple keyword
check, not a judge.

| Example | Recommended cut | Cost saving | Quality change | Run time |
|---|---|---|---|---|
| support_team (plain Python) | researcher | 8.9% | +0.458 | 14 min |
| support_team (OpenAI Agents SDK) | none | — | — | 3 min |
| research_team (LangGraph) | web_researcher | 18.4% | +0.167 | 36 min |
| coding_team (CrewAI) | critic | 30.2% | +0.167 | 13 min |

What it showed:

- **The pipeline works on a real model** in all four adapters: real token usage, real noise,
  adaptive repeats, overlap checks, combination search and final validation all ran, and every
  audit finished well inside its budget.
- **CrewAI and LangGraph verdicts are sensible.** `critic` is cut and `planner` kept. In the
  research team each researcher is safe alone, but removing both was not, so Prune kept one.
- **A small model can skip agents entirely.** In the Agents SDK example the model never called a
  handoff tool, so `triage` answered everything and the other three agents never ran. Prune now
  warns about agents that make no model call in the baseline.
- **Final validation can overturn a combination.** `web_researcher + reviewer` looked safe after
  2 repeats and failed at 3; Prune correctly fell back to `web_researcher` alone. The report used
  to keep showing the pair as "safe to cut, 40%"; it now shows the result with all trials and
  marks it "failed final validation".
- **The examples are not a quality benchmark.** In the plain-Python support team, removing the
  researcher *raised* the keyword score: the raw order data it adds pulls a 1.5B model off topic.
  Prune measured that correctly, but placeholder tasks scored by one keyword cannot tell whether
  Prune's cuts are good ones. That needs realistic tasks and a calibrated judge.

## Public audits on real models

None yet. Each entry should list the system, models, task count, configuration, every verdict
(including "keep" and "not enough evidence"), audit spend, and a link to the report. Run the
`smoke` workflow with `provider=openai` (needs the `OPENAI_API_KEY` secret, $5 cap) for a
full-size run on a hosted model.
