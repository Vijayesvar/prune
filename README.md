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
needs no API key. In about two seconds you get:

```
Prune audit: team
┏━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━┳━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Agent          ┃ Verdict       ┃      Quality delta [CI] ┃ Cost saving ┃ Share ┃ Notes                                    ┃
┡━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━╇━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ manager        │ not removable │                     n/a │         n/a │    7% │ manager is protected                     │
│ researcher     │ keep          │ -0.300 [-0.300, -0.300] │       33.1% │   33% │                                          │
│ policy_checker │ keep          │ +0.000 [+0.000, +0.000] │       13.9% │   14% │ breaks constraints: policy_violation     │
│ writer         │ not removable │                     n/a │         n/a │   22% │ writer calls tools with side effects     │
│                │               │                         │             │       │ (set allow_side_effect_removal: true)    │
│ reviewer       │ safe to cut   │ +0.000 [+0.000, +0.000] │       24.6% │   25% │                                          │
└────────────────┴───────────────┴─────────────────────────┴─────────────┴───────┴──────────────────────────────────────────┘
Recommended cut: remove reviewer -> 24.6% cost saving, quality +0.000 [+0.000, +0.000] (validated)
Audit spend: $1.4015
```

(The fake provider prices its simulated tokens like a real model so cost maths can be tested;
no money is spent.)

Reports land in `.prune/latest/` (each run also keeps its own timestamped folder):
`report.html`, `report.md`, `results.json` (schema in
[`schemas/results.v1.json`](schemas/results.v1.json)) and `prune.lock.yaml`, which your code can
read to leave the cut agents out:

```python
import prune
skip = prune.excluded_agents(".prune/latest/prune.lock.yaml")   # {"reviewer"}
team = build_team(excluded=skip)
# OpenAI Agents SDK: agent = prune.apply(build_agent(), ".prune/latest/prune.lock.yaml")
```

A recording of this run is in [`docs/assets/quickstart.cast`](https://github.com/Vijayesvar/prune/raw/main/docs/assets/quickstart.cast)
(play it with `asciinema play`).

## Audit your own team

```bash
pip install "prune-agents[langgraph]"      # or [crewai], [openai-agents], [all]
prune init                                 # detects the framework, writes prune.yaml and evals/tasks.jsonl
prune discover                             # shows the agents and edges Prune sees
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

Some agents are worth keeping but not on an expensive model. Add a `downgrade` section and Prune
also runs each agent on a cheaper model, one at a time, and tells you which ones lose nothing:

```yaml
downgrade:
  to: gpt-4.1-nano          # or per agent: {critic: gpt-4.1-nano, writer: gpt-4o-mini}
```

## Results on the three examples

All three run on the fake provider (simulated tokens and prices), so the numbers are exact
and reproducible. Full method and tables: [`docs/benchmarks.md`](https://github.com/Vijayesvar/prune/blob/main/docs/benchmarks.md).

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

## In CI

```yaml
- uses: Vijayesvar/prune/action@v1
  with: { config: prune.yaml, max-cost-increase: 10%, min-saving: 10% }
  env: { OPENAI_API_KEY: "${{ secrets.OPENAI_API_KEY }}" }
```

`prune check` exits 3 when cost rose past your limit or an agent became safe to cut, and the
Action posts one comment on the pull request. See [`action/README.md`](https://github.com/Vijayesvar/prune/blob/main/action/README.md).

## Hosted app (optional)

`prune push` sends metrics, verdicts and the report (task inputs and outputs are hashed unless
you opt in) to the hosted app for history, diffs, live cost share from OpenTelemetry traces,
alerts, and PDF reports. The hosted app never holds your model keys and never runs your agents.

## Docs

Quickstart, concepts, adapters, datasets and replay, scoring and calibration, CI, hosted app
and FAQ live in [`docs/`](https://github.com/Vijayesvar/prune/tree/main/docs/) (`mkdocs serve` to browse).

## Development

```bash
uv sync --all-packages --all-extras
uv run pytest                     # no paid model calls: everything uses the fake provider
uv run ruff check . && uv run mypy
```

## Licence

MIT. See [LICENSE](LICENSE). The optional hosted app is a separate, closed-source service.
