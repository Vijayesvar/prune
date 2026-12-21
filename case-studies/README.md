# Case studies

Prune on public multi-agent templates that other people wrote, not on Prune's own examples. Each
audit loads the upstream code as published, swaps in the model under test, and scores it on tasks
written for the template's purpose. Results and their write-ups are in
[docs/benchmarks.md](../docs/benchmarks.md). The reports and `results.json` of each gpt-4o-mini run
are committed in [results/](results/), with the run link, commit, model and date, so they can be
read without a GitHub sign-in and outlive the 90-day artifact limit.

| Case study | Upstream | Agents | Tasks | Quality |
|---|---|---|---|---|
| `game_builder` | [crewAI-examples / game-builder-crew](https://github.com/crewAIInc/crewAI-examples/tree/da94a91e691e1cf5b3151416bb15b5b62729bea8/crews/game-builder-crew) | senior engineer → QA engineer → chief QA engineer | 60 terminal games | the game plays through scripted input without crashing (weight 2), LLM judge on the rules (weight 1) |
| `screenplay_writer` | [crewAI-examples / screenplay_writer](https://github.com/crewAIInc/crewAI-examples/tree/da94a91e691e1cf5b3151416bb15b5b62729bea8/crews/screenplay_writer) | analyst → scriptwriter → formatter | 60 two-person forum discussions | format checks (weight 1), LLM judge on keeping both sides' points (weight 1) |
| `langgraph_supervisor` | [langgraph-supervisor-py](https://github.com/langchain-ai/langgraph-supervisor-py) quickstart (0.0.31) | supervisor, research expert, math expert | 60 questions on the search tool's 2024 FAANG headcounts | the final answer contains the right number |
| `langgraph_swarm` | [langgraph-swarm-py](https://github.com/langchain-ai/langgraph-swarm-py) quickstart (0.1.0) | Alice (addition expert, entry), Bob (pirate) | 60 additions, a third asking for Bob first | the final answer contains the right sum |

## What was changed upstream

Nothing in the agents, tasks, tools or prompts. In each case:

- **The model** is the one under test, for every agent.
- **game_builder:** none beyond the model. The crew class is imported from the upstream repo.
- **screenplay_writer:** the upstream script uses CrewAI APIs that have since been removed
  (`task.execute()`, `verbose=2`), so the crew is rebuilt from the upstream YAML with today's API.
  The script also calls `kickoff()` without inputs, so its agents never receive the discussion; the
  audit passes it as the `discussion` input. The spam filter and scorer run outside the crew
  upstream and are not audited.
- **langgraph_supervisor:** the README's quickstart code is copied into `graph.py` (MIT licence)
  and a `build_without` factory builds the same supervisor over fewer agents, because the
  supervisor hands off through tools that Prune cannot rewire (`workflow.variant`).
- **langgraph_swarm:** the README's quickstart code is copied into `graph.py` (MIT licence);
  `build_without` drops Bob and Alice's handoff tool to him. Alice is the entry agent, so only Bob
  can be removed.

Each task set has 60 tasks, enough to rule out a 5-point drop. The first 10 or 12 are the original
hand-written ones; `make_tasks.py` generates the rest from fixed lists, so the sets can be rebuilt
and checked.

The crewAI-examples repo has no licence file, so its code is not copied here:
`fetch_upstream.sh` clones it at a pinned commit into `_upstream/` (git-ignored) and the audits
load it from there.

## Run them

```bash
pip install "prune-agents[crewai,langgraph]" langchain-openai langgraph-supervisor==0.0.31 langgraph-swarm==0.1.0
bash case-studies/fetch_upstream.sh
cd case-studies/game_builder
PRUNE_EXAMPLE_MODEL=gpt-4o-mini OPENAI_API_KEY=... prune audit
```

For an OpenAI-compatible server such as Ollama, also set
`PRUNE_EXAMPLE_BASE_URL=http://localhost:11434/v1`. On GitHub, run the `case-studies` workflow:
by default it serves the free open model qwen2.5:7b with Ollama inside the runner, uses it as the
judge too, and prices it like gpt-4o-mini so savings and the budget cap are realistic. Set
`model2` (and `provider2` if it runs elsewhere) to audit a second model in parallel jobs; its
artifacts end in `-m2`. Set `budget` to cap the spend of each audit.
