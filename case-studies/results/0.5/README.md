# Case-study results, Prune 0.5 rules, gpt-4o-mini

Four public templates, 60 tasks each, run on gpt-4o-mini (model and LLM judge) by the
`case-studies` workflow. Intervals are 90% for the audit as a whole. Every number below comes from
the reports in these folders.

| Study | Agents | Result | Quality: full team → after the cut | Cost change | Audit cost |
|---|---|---|---|---|---|
| [LangGraph supervisor](langgraph_supervisor/report.md) | supervisor, research expert, math expert | **remove the math expert: quality improves** | 0.550 → 0.844 (+0.294 [+0.178, +0.417]) | +3.5% | $0.077 |
| [CrewAI screenplay writer](screenplay_writer/report.md) | analyst, scriptwriter, formatter | **scriptwriter safe to cut** | 0.951 → 0.942 (−0.009 [−0.044, +0.020]) | −34.0% | $0.236 |
| [CrewAI game builder](game_builder/report.md) | senior engineer, QA engineer, chief QA engineer | **remove the senior engineer and the chief QA engineer** | 0.975 → 0.967 (−0.008 [−0.044, +0.023]) | −74.7% | $0.70 |
| [LangGraph swarm](langgraph_swarm/report.md) | Alice (entry), Bob | **Bob never ran** in 120 runs | 1.000, nothing to cut | — | $0.006 |

All four audits together cost about $1.02.

## Runs

- Supervisor, screenplay writer and swarm: [run 50873589810](https://github.com/Vijayesvar/prune/actions/runs/50873589810).
- Game builder: its first audit in the same run reached its $0.60 budget before the final check of
  the combined cut. [Run 50882872839](https://github.com/Vijayesvar/prune/actions/runs/50882872839)
  started from that run's trial store (`reuse_run`), reused every finished run and paid only for
  the final check (about $0.10). Its audit cost above counts both runs.

## What these show and what they don't

- **Supervisor:** on 60 questions the team gets more answers right without its math agent. Why is
  not measured here; the worst tasks in the report show the answers on each side.
- **Screenplay writer:** with 60 discussions the scriptwriter shows no measurable effect; the
  formatter and analyst clearly matter. On the earlier 10-task run nothing could be cut.
- **Game builder:** the crew with only the QA engineer's step left produces games that pass as
  often as the full three-agent crew on these 60 games. The grading checks that the game runs through scripted input and an LLM
  judge reads the rules; it does not check code quality.
- **Swarm:** asked "I'd like to speak to Bob", gpt-4o-mini's Alice answers the sum herself and only
  offers to transfer. Bob is dead weight on this model; a different model may route to him.
- One model only. Results may differ on larger models. The grading is automatic: unit-style checks
  plus an LLM judge that has not been checked against people on these tasks.
- Task sets: the original 10 to 12 hand-written tasks, then tasks generated from fixed lists by
  [`make_tasks.py`](../../make_tasks.py).

The reports here were re-rendered with `prune report` after
[a fix](https://github.com/Vijayesvar/prune/pull/15) to the "quality without it" column for agents
whose testing stopped early: `quality_without` was added to each finding from the run's trial store.
Only that column changed (the supervisor's research expert, −0.200 → 0.000, and two screenplay
values by 0.001); verdicts, intervals and costs are as the runs wrote them.
