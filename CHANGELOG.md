# Changelog

## 0.5.1 (2026-12-22)

### Added

- `prune push screen.json` uploads a screen to the hosted app (`/v1/screens`). An audit's
  `results.json` still goes to `/v1/audits`; the file's contents decide which. Screen results carry
  input ids only, no input text.

## 0.5.0 (2026-12-22)

A ladder: each step gives a useful answer for less than the next one needs. Traces alone find dead
agents for free; a screen needs only inputs; the full audit needs tasks and a scorer, and now
helps you build both.

### Added

- **`prune screen`**: removes each agent and compares the team's answers with the full team's own
  answers, so no expected answers or scorer are needed. Verdicts are `no change seen`, `changes
  answers` and `unclear`, judged against the team's run-to-run agreement. A screen never says
  "safe to cut" and never writes a lock file. Writes `screen.json`, `screen.html` and
  `screen_inputs.jsonl`.
- **`prune quick`**: the dead-agent check on your traces, then a screen of the other agents, in one
  command, with a cost estimate and a prompt before spending.
- **`prune promote`**: turns screened inputs and the full team's answers into draft audit tasks
  (`expected_source: full_team_draft`). `prune audit` refuses a task file made only of drafts unless you pass
  `--accept-drafts`.
- **Equivalence scoring** (`scoring.mode: equivalence`): exact match after normalising, then a
  structured comparison with `numeric_tolerance`, then an LLM judge that never sees agent names.
- **`prune init --suggest-scorer`**: reads sample outputs and proposes a scorer (rubric draft or a
  code stub). **`prune calibrate --interactive`**: you pick the better of two answers and Prune
  reports how often the judge agrees.
- `quality_without` on each finding: the team's measured quality without the agent, on the tasks
  it was tested on.
- Case studies on four public templates (adds the langgraph-swarm quickstart), 60 tasks each, with
  results on gpt-4o-mini in `case-studies/results/0.5/`. The workflow can audit a second model and
  start from an earlier run's trial store.
- Docs site at https://vijayesvar.github.io/prune/, a [stability policy](docs/stability.md),
  `CONTRIBUTING.md`, `SECURITY.md` and issue templates.

### Changed

- **Fewer runs, same guarantees.** Testing an agent stops early once it clearly matters (checked
  at 25% and 50% of tasks, at a stricter level, toward keep only). Tasks where the full team never
  called an agent are counted as unchanged after a check on three of them. Reports and the dry
  run show the runs saved. Measured error rates stay inside their targets (`docs/accuracy.md`).
- Screen accuracy is measured nightly alongside audit accuracy.

### Fixed

- "Quality without it" could show an impossible value, such as -0.200, for an agent whose testing
  stopped early.
- `prune calibrate --interactive` no longer imports `click`, which newer Typer releases do not
  install.

## 0.4.0 (2026-12-21)

Accuracy: a "safe to cut" verdict should be wrong no more than about 10% of the time across the
whole audit, and Prune says so when it cannot get there. Verdicts get stricter, so audits on few
tasks now say "not enough evidence" where they used to say "safe to cut".

### Changed

- **Minimum evidence.** A variant compared on fewer than `experiment.min_tasks` (default 20) tasks
  is never safe to cut or an improvement. When every task scores the same with and without an
  agent, the interval reaches `-ln(alpha)/n` either side (the rule of three) instead of zero
  width. Under 30 tasks the quality interval is a BCa bootstrap.
- **Held-out tasks, sized so they can pass.** Tasks are held out before the search only when a
  held-out set could confirm a cut: about 150 tasks for a 2-point margin and 60 for 5 points (or
  20% of tasks if more), and only if the search keeps 70% of the tasks and `min_tasks`. So 300
  tasks at 5 points hold out 60, and 50 tasks at 2 points hold out none. The recommended cut gets
  one fixed test against a fresh baseline on the held-out tasks: a pass recommends it, a clear
  loss recommends nothing. When the held-out tasks cannot decide, or none were held out, the
  search tasks are rerun at `max_repeats`, dropping the last-added agent until a cut passes. The
  dry run and the start of each audit say which final check will run, and the report shows the
  search and held-out results separately.
- When no cut is recommended but agents looked safe on their own, the report names them ("reviewer
  and router each looked safe to cut, but removing them together failed the final check").
- **Many agents.** Each agent's interval uses `1 - (1 - confidence) / k` for k agents tested, so
  the audit as a whole holds at `confidence`.
- `prune audit --dry-run` prints the smallest drop your task set can rule out.
- Reports and the terminal summary show tasks and runs per verdict, the interval and margin, a
  "How sure this is" section and what Prune cannot see.
- Warnings when the scorer is noisy (over 10% of tasks scoring differently between repeats) and
  when the judge model is one of the agents' models.
- The bundled examples have 300 tasks, a 5-point margin and a $50 simulated budget.

### Added

- `tests/test_accuracy.py`: simulated error rates over 200 seeds, run nightly (`accuracy.yml`).
- `results.json` gains `accuracy`; cut sets gain `holdout`, `n_tasks`, `n_trials` and
  `search_quality_delta` (additive).

## 0.3.0 (2026-12-21)

### Added

- **`prune traces`: find dead agents from your traces, free.** Reads a LangSmith, OpenTelemetry
  or Opik export and checks it against the agents in your team definition (from the adapter, as
  `prune discover` does; never from the traces). For each agent: runs called, errored, returned
  nothing, its token share, and handoffs that targeted it without it running. Statuses: dead,
  rare, errors, empty, ok, and "not enough traces" under `--min-runs` (default 20). No eval set,
  no model or network calls. Writes `traces.json` (new schema `schemas/traces.v1.json`) and
  `traces.md` to `.prune/traces/<timestamp>/` and `.prune/latest/`. `--fail-on-idle` exits 3
  when an agent is dead.
- `traces.agent_aliases` in `prune.yaml` maps trace names onto agent ids.
- `prune audit --traces <file> --from <format>` runs the check first, reports dead agents as
  *never ran* and does not test their removal.
- `prune init` ends with a pointer to `prune traces`.
- `scripts/store_to_otel.py` writes a trial store's full-team runs as OpenTelemetry spans.

## 0.2.1 (2026-12-21)

Fixes from a review of a stranger's first run on their own LangGraph app. No new features.

### Fixed

- **`prune init` finds your team.** It reads your code with `ast` (nothing is imported for this
  step) and writes the function or graph that builds your team as `workflow.target`, instead of the
  placeholder `my_app.team:build`. Other candidates are listed as comments under `target:`. If it
  finds nothing it says so and keeps the placeholder. `--target` still wins.
- **`prune init` no longer writes tasks that make the first audit fail.** For LangGraph it reads the
  graph's input and output state keys, writes three `TODO` tasks with those keys, and scores an
  answer-like output key. CrewAI and Agents SDK projects get `TODO` tasks too. `prune audit`,
  `prune audit --dry-run` and `prune check` stop with exit 1 before any model call while the task
  file still has `TODO` placeholders. `init` ends with three numbered next steps.
- **Error text with square brackets is printed as written.** `pip install 'prune-agents[langgraph]'`
  was shown as `pip install 'prune-agents'`, and a message containing `[/...]` could crash the
  CLI. Text Prune did not write is now escaped wherever it is printed.
- **`prune push` and `prune login` have no default server.** The default pointed at a domain Prune
  does not own, so an upload with your API key could have gone to whoever registered it. The URL
  now comes only from `--api-url` or `PRUNE_API_URL`; without one, both exit 1 and send nothing.
  The Action pushes only when both `PRUNE_API_KEY` and `PRUNE_API_URL` are set. The results schema
  `$id` now points at the file on GitHub (schema still v1).
- **A failed baseline prints its reason once**, with no table of "insufficient evidence" rows.
  Reports keep their full content.
- **Readable at 80 columns.** Narrow terminals get point values instead of intervals, no share
  column, and notes as numbered footnotes; agent names are never cut.
- **Simulated spend is labelled.** With the fake provider the CLI and reports say
  `Simulated spend: $1.40 (fake provider, nothing charged)`. `results.json` has a new `simulated`
  flag (schema v1, additive).
- The LangGraph adapter accepts a compiled graph as the target, read through the builder it keeps.

## 0.2.0 (2026-12-20)

### Added

- **Cheaper-model test.** A new `downgrade` section in `prune.yaml` runs each agent on a cheaper
  model, one at a time, with the rest of the team unchanged, and gives each a result: safe to
  downgrade, keep current model, not enough evidence, could not switch, or not cheaper. It uses
  the same paired statistics and constraints as a removal, and shows the quality change with its
  interval, the cost change and what the test spent. Works with CrewAI, the OpenAI Agents SDK,
  LangGraph and plain Python. Prune checks the recorded calls and never reports a result for an
  agent whose model it could not switch. `--dry-run` counts these runs. See
  [docs/configuration.md](docs/configuration.md#cheaper-models).
- `results.json` has a new `downgrades` list (schema v1, additive).

## 0.1.2 (2026-12-20)

Fixes found by installing Prune from PyPI into a new project, as a first-time user would.

### Fixed

- **An audit that cannot score its outputs now stops.** If a quality scorer reads a field that no
  output of the full team has, or every baseline run scores 0, every agent showed a change of 0
  and looked safe to cut. Prune now stops after the baseline with an error that names the field
  and the keys the outputs do have, and exits with the baseline-failure code.
- **`prune init` scores the right field.** CrewAI configs score `raw` and Agents SDK configs score
  `final_output`, the fields those adapters return, instead of `answer`. Sample tasks use plain
  expected strings, so they work with any field.
- **`prune init` docs link** pointed at a domain that does not exist; it now points to the
  configuration docs on GitHub.

## 0.1.1 (2026-12-20)

Fixes and features from running Prune on real models (gpt-4o-mini and qwen2.5:7b) and on three
public templates: CrewAI's game builder and screenplay writer, and the `langgraph-supervisor`
quickstart. Results are in [docs/benchmarks.md](docs/benchmarks.md).

### Added

- **`never_ran` verdict.** An agent that made no model or tool call in any baseline run is
  reported in its own report section, found from the traces alone. Prune no longer runs extra
  variants for it and never counts it as a saving.
- **Supervisor teams.** `workflow.variant` names a factory that builds the team without given
  agents. LangGraph handoffs (`Command(goto=...)`) are read as edges, and an agent reached only
  through a handoff explains that it needs a variant to be removed.
- **Clearer result rows.** Reports and PR comments show the quality of the full team and of the
  team without each agent, the change with its interval, the saving per 1,000 tasks and what the
  audit spent testing each agent. The summary shows audit cost and how many tasks it takes to
  pay for itself.
- `scripts/judge_pairs.py` builds blind pairs for checking the LLM judge by hand.

### Fixed

- **CrewAI costs when agents share one model object.** Tokens were split by step counts, which
  credited one agent with the whole cost. Each agent now runs on its own copy of a shared model.
- **LangGraph supervisor graphs** failed on every run (`InvalidUpdateError`): the full team is now
  compiled as built instead of deep-copied.
- **Model calls inside subgraphs** are credited to the top-level agent that made them.
- **Final validation:** an agent that looked safe with fewer repeats but failed final validation
  kept its "safe to cut" verdict. Findings are now recomputed, and an empty cut names the agents
  that failed.
- **Summary wording** for a cut that raises cost but clearly improves quality.

## 0.1.0 (2026-12-20)

First release.
