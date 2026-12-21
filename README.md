# Prune

**Find the agents your multi-agent system does not need, prove it, and get a smaller team.**

Prune takes each agent out of your team in turn, reruns your evaluation tasks, and compares
quality, cost and speed against the full team with paired bootstrap statistics. You get a
verdict per agent (*improves*, *safe to cut*, *keep*, *not enough evidence*, *not removable*),
a recommended smaller team that has been validated as a whole, and a report you can hand to
someone else. Prune never changes your live system: it only reads, runs experiments and writes
files into its own output folder.

Works with LangGraph, CrewAI, the OpenAI Agents SDK and plain Python. Website: <https://prune-agents.vercel.app>

## 60-second quickstart

```bash
pip install prune-agents
git clone https://github.com/Vijayesvar/prune && cd prune/examples/support_team
prune audit
```

The clone is only for the example team; on your own project, `pip install prune-agents` and
`prune init` are all you need.

The support example runs on Prune's built-in fake model provider, so it costs nothing and
needs no API key. In about 15 seconds you get:

```
Final check: 60 held-out tasks (needs at least 60 for a 5-point margin).
Prune audit: support_team
┏━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━┳━━━━━━━┳━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Agent          ┃ Verdict       ┃      Quality delta [CI] ┃ Cost saving ┃ Share ┃ Tasks / runs ┃ Notes                     ┃
┡━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━╇━━━━━━━╇━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ manager        │ not removable │                     n/a │         n/a │    7% │              │ manager is protected      │
│ researcher     │ keep          │ -0.300 [-0.368, -0.232] │       33.1% │   33% │     60 / 120 │                           │
│ policy_checker │ keep          │ +0.000 [-0.017, +0.017] │       13.9% │   14% │    240 / 480 │ breaks constraints:       │
│                │               │                         │             │       │              │ policy_violation          │
│ writer         │ not removable │                     n/a │         n/a │   22% │              │ writer calls tools with   │
│                │               │                         │             │       │              │ side effects (set         │
│                │               │                         │             │       │              │ allow_side_effect_remova… │
│                │               │                         │             │       │              │ true)                     │
│ reviewer       │ safe to cut   │ +0.000 [-0.017, +0.017] │       24.6% │   25% │    240 / 480 │                           │
└────────────────┴───────────────┴─────────────────────────┴─────────────┴───────┴──────────────┴───────────────────────────┘
Ranges are 96.7% intervals; margin ±5 points. Tasks / runs per agent.
Recommended cut: remove reviewer -> 24.6% cost saving, quality +0.000 [-0.050, +0.050] on 60 held-out tasks (validated)
  On the search tasks: quality +0.000 [-0.017, +0.017]
Tasks: 240 tasks for the search and 60 held out for the final check. Each verdict needs at least 20 tasks.
3 agents tested; each verdict uses a 96.7% range so the audit as a whole is 90%. Margin: a drop of up to 5 points counts as
no change.
With 240 tasks, Prune can rule out a drop of about 1.7 points, inside your 5-point margin.
360 runs saved.
Stopped early because the agent clearly matters: researcher after 60 tasks. Testing only stops early toward
keep, never toward safe to cut.
Prune only tests the tasks you gave it. Agents that matter for other kinds of request may still be needed.
Simulated spend: $8.15 (fake provider, nothing charged); 360 runs saved
```

(The fake provider prices its simulated tokens like a real model so the cost maths can be tested.)

Reports land in `.prune/latest/` (each run also keeps its own timestamped folder):
`report.html`, `report.md`, `results.json` (schema in
[`schemas/results.v1.json`](https://github.com/Vijayesvar/prune/blob/main/schemas/results.v1.json)) and `prune.lock.yaml`, which your code can
read to leave the cut agents out:

```python
import prune
skip = prune.excluded_agents(".prune/latest/prune.lock.yaml")   # {"reviewer"}
team = build_team(excluded=skip)
# OpenAI Agents SDK: agent = prune.apply(build_agent(), ".prune/latest/prune.lock.yaml")
```

A recording of this run is in [`docs/assets/quickstart.cast`](https://github.com/Vijayesvar/prune/raw/main/docs/assets/quickstart.cast)
(play it with `asciinema play`).

## Free first check: dead agents

Have traces? Compare the agents your code defines with the agents that actually ran:

```bash
pip install "prune-agents[langgraph]"      # or [crewai], [openai-agents]
prune init                                 # points prune.yaml at your team
prune traces traces.json --from langsmith  # or otel, opik
```

No eval set, no model calls, nothing charged. For each agent in your team definition you get the
runs it was called in, its errors and empty outputs, and its share of tokens. Agents with no call
in any run are flagged **dead**: *never routed* when nothing handed work to them, *routed, never
ran* when a handoff targeted them. A dead agent is a routing finding, not a saving, so check the
routing before you delete it. Names that differ between your code and your traces go in
`traces.agent_aliases` in `prune.yaml`. `--fail-on-idle` exits 3 when an agent is dead, for CI or
a nightly job, and `prune audit --traces traces.json --from langsmith` skips testing dead agents.

On the Agents SDK support team's 32 gpt-4o-mini runs, it finds the reviewer that never ran
([example](https://github.com/Vijayesvar/prune/tree/main/examples/support_team/traces)).

## No test set yet? `prune quick`

Most teams have traces but no eval set. `prune quick` gives two answers from one trace export, and
needs no expected answers or scorer:

1. **Dead agents**, free: the `prune traces` check above.
2. **A screen** of the other agents: each is removed in turn and the team's answers are compared
   with the full team's own answers on 30 inputs from your traces. The full team runs three times
   per input, so Prune knows how often it agrees with itself, and an agent only shows **no change
   seen** when the team without it agrees about as often.

```bash
prune quick --traces traces.json --from langsmith    # asks before spending
```

The support team example, on Prune's fake model (no API key):

```text
$ cd examples/support_team
$ prune quick -c prune.quick.yaml --traces traces/agents_sdk_gpt-4o-mini.otel.json --from otel --yes
dead: reviewer is in your team definition but made no call in 32 of 32 runs. ...
The full team agrees with itself on 97% of 30 inputs.
 Agent        Verdict           Agrees with full team   Full team with itself   Cost share
 triage       no change seen                      97%                     97%          11%
 researcher   changes answers                      0%                     97%          53%
 writer       changes answers                      0%                     97%          36%
 reviewer     never ran                           n/a                     n/a          n/a
Summary
  Dead in traces: reviewer
  No change seen: triage
  To confirm and get a lock file: prune promote, check the draft answers, add tasks up to
  about 60 for a 5-point margin, then prune audit.
```

A screen only shows whether removing an agent **changes the answers**. It cannot show that answers
get better, and it cannot tell whether the full team was right, so it never says "safe to cut" and
never writes a lock file. `prune screen` runs the screen alone, on traces (`--traces`), a file of
inputs (`--inputs`, one per line) or your task file. `prune promote` turns the screened inputs and
the full team's answers into draft tasks in `evals/tasks.promoted.jsonl`; check and fix them, then
run `prune audit`. Free-text answers are compared by a judge model that never sees agent names; set
`scoring.equivalence.field` to compare one field of a structured output instead.

## Audit your own team

```bash
pip install "prune-agents[langgraph]"      # or [crewai], [openai-agents], [all]
prune init                                 # finds your team, writes prune.yaml and TODO tasks in evals/tasks.jsonl
prune discover                             # shows the agents and edges Prune sees
# replace the TODO tasks with real examples (or import traces, below)
prune audit --dry-run                      # plan and cost estimate, nothing is run
prune audit
```

No evaluation set yet? Import production traces and build one:

```bash
prune dataset import traces.json --from langsmith   # or otel, opik
prune dataset build --size 50 --by agent
```

Tool calls in imported traces become replay fixtures, so audits do not hit your live tools.
Tools with side effects are always mocked.

Not sure how to score your team's answers? `prune init --suggest-scorer` looks at sample outputs
(from your latest screen, or `--sample 5` runs the team on 5 tasks) and adds a commented suggestion
to `prune.yaml`: a field-match scorer for structured output, a test-running stub for code, or the
LLM judge with a rubric drafted from your agents for free text. If you use the judge, check it in
five minutes with `prune calibrate --interactive`: you pick the better of 10 to 20 blind output
pairs from your last audit, and Prune reports how often the judge agreed with you (warning below 80%).

Some agents are worth keeping but not on an expensive model. Add a `downgrade` section and Prune
also runs each agent on a cheaper model, one at a time, and tells you which ones lose nothing:

```yaml
downgrade:
  to: gpt-4o-mini           # or per agent: {critic: gpt-4o-mini, writer: gpt-4.1-mini}
```

## Results on real models

Audits on `gpt-4o-mini` through the OpenAI API, December 2026. Three are public templates Prune
did not write; one is Prune's own example. Reports and `results.json` for each are committed in
[`case-studies/results/`](https://github.com/Vijayesvar/prune/tree/main/case-studies/results).

| Team | Source | Recommended cut | Cost change | Quality, full team → after the cut |
|---|---|---|---|---|
| Game builder (crewAI-examples) | public template | both QA engineers | −74% | 1.000 → 1.000 |
| LangGraph supervisor quickstart | public template | math expert | +7% | 9/12 → 12/12 correct |
| Screenplay writer (crewAI-examples) | public template | nothing cut | — | 0.925 |
| Coding crew (CrewAI) | Prune example | planner, tester, critic | −84% | unit tests 0.953 → 0.986 |

The supervisor result is a quality fix, not a saving: the supervisor sent 3 of 12 questions to the
math expert, which had no data to answer them. The game builder's tasks were easy enough that the
full crew scored 1.000 on every game, so treat that row as weak evidence. Method, intervals and
audit costs (all seven audits together: $0.35):
[`docs/benchmarks.md`](https://github.com/Vijayesvar/prune/blob/main/docs/benchmarks.md#gpt-4o-mini-examples-and-public-templates-2026-12-20).

## Results on the three examples (simulated)

All three run on the fake provider (simulated tokens and prices, nothing charged), so the numbers
are exact and reproducible. Since 0.4.0 each example has 300 tasks and a 5-point margin: its
simulated team has no noise, and that many tasks are needed to confirm a cut on held-out tasks. Full method and tables: [`docs/benchmarks.md`](https://github.com/Vijayesvar/prune/blob/main/docs/benchmarks.md).

| Example | Framework | Agents | Cut | Cost saving | Quality change |
|---|---|---|---|---|---|
| `support_team` | Python | 5 | reviewer | 24.6% | +0.000 |
| `research_team` | LangGraph | 5 | reviewer, web_researcher | 49.9% | +0.000 |
| `coding_team` | CrewAI | 4 | critic | 20.1% | +0.000 |

In `research_team` each researcher is safe to cut alone, but removing both drops quality by
0.5, so Prune keeps one. That is what the overlap check and combination search are for.

### On a real model

Each example also has a realistic task set for real models, in `prune.real.yaml`:

| Example | Tasks | Scored by | Expected outcome |
|---|---|---|---|
| `support_team` | 16 customer emails, an order database and a refund policy | right decision and order facts, plus an LLM judge; policy violations are a hard constraint | cut the reviewer; keep the researcher and policy checker |
| `research_team` | 12 questions about a fictional database, two sources holding the same facts | facts in the answer, plus an LLM judge | cut one researcher, never both |
| `coding_team` | 10 small Python functions | hidden unit tests run against the crew's code | cut the critic; keep the coder |

```bash
cd examples/support_team
PRUNE_EXAMPLE_MODEL=gpt-4o-mini OPENAI_API_KEY=sk-... prune audit -c prune.real.yaml
```

Set `PRUNE_EXAMPLE_BASE_URL` to use any OpenAI-compatible server instead, such as Ollama
(`http://localhost:11434/v1`). The `coding_team` scorer runs the model's code in a separate,
isolated Python process with a time limit. Results from the free open-model run are in
[`docs/benchmarks.md`](https://github.com/Vijayesvar/prune/blob/main/docs/benchmarks.md).

## How often it is wrong

Measured by simulation over 200 seeds (50 tasks, noisy scores, 2-point margin), run nightly in CI:

| Planted agent | Wrong answer | Target | Measured |
|---|---|---|---|
| Does nothing | kept | ≤ 10% | 0.5% |
| Needed on 10% of tasks | called safe to cut | ≤ 10% | 0.5% |
| 5 that do nothing + 1 needed | needed agent in the recommended cut | ≤ 10% | 0.0% |

And how often it finds the saving:

| 5 that do nothing + 1 needed | Target | Measured |
|---|---|---|
| At least one useless agent cut, 50 tasks | ≥ 80% | 90.0% |
| All 5 cut, 50 tasks | report only | 0.0% (a cut holds at most 3 agents by default, `max_combination_size`) |
| At least one cut, 20 tasks | report only | 51.5% |

Fewer tasks or a tighter margin means Prune says "not enough evidence" more often: a 2-point
margin needs about 150 tasks before an unchanged agent can be called safe, a 5-point margin about
60. Prune gets to 10% or less with a minimum of 20 tasks per verdict, a final check on held-out
tasks when there are enough, and wider intervals when it tests many agents. See [accuracy](https://github.com/Vijayesvar/prune/blob/main/docs/accuracy.md).

`prune screen` has its own targets, measured the same way on 30 inputs: a do-nothing agent missed
(not reported as "no change seen") in 9.0% of 200 screens, target 20%; an agent needed on 10% of
inputs wrongly reported as "no change seen" in 4.0%, target 10%; one needed on 30% in 0.0%, target 2%.

## In CI

```yaml
- uses: Vijayesvar/prune/action@v1
  with: { config: prune.yaml, max-cost-increase: 10%, min-saving: 10% }
  env: { OPENAI_API_KEY: "${{ secrets.OPENAI_API_KEY }}" }
```

`prune check` exits 3 when cost rose past your limit or an agent became safe to cut, and the
Action posts one comment on the pull request. See [`action/README.md`](https://github.com/Vijayesvar/prune/blob/main/action/README.md).

## Hosted app (planned)

A hosted app may add audit history and alerts on top of the CLI. It is not available yet, and the
CLI is complete without it. Follow [issue #2](https://github.com/Vijayesvar/prune/issues/2) for news.

## Docs

Read the docs at **[vijayesvar.github.io/prune](https://vijayesvar.github.io/prune/)**: quickstart,
concepts, [accuracy](https://vijayesvar.github.io/prune/accuracy/), adapters, datasets and replay,
scoring and calibration, CI, [stability](https://vijayesvar.github.io/prune/stability/) and the FAQ.
The source is in [`docs/`](docs/) (`mkdocs serve` to browse locally).

## Who built this

Prune is built by Vijay ([GitHub](https://github.com/Vijayesvar),
[X](https://x.com/Vijay_Nishanth7)). Questions and wrong verdicts are welcome as
[issues](https://github.com/Vijayesvar/prune/issues); see [CONTRIBUTING.md](CONTRIBUTING.md).

## Development

```bash
uv sync --all-packages --all-extras
uv run pytest                     # no paid model calls: everything uses the fake provider
uv run ruff check . && uv run mypy
```

## Licence

MIT. See [LICENSE](https://github.com/Vijayesvar/prune/blob/main/LICENSE). The planned hosted app would be a separate, closed-source service.
