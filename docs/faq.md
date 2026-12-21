# FAQ

## Do I need my own API key? Who pays for the model calls?

Prune uses your own model API key. An audit runs your agents on your tasks, so you pay your provider directly. Run `--dry-run` first to see the estimate.
The bundled example needs no key: it runs on a simulated model.

## What does an audit cost?

Roughly:

```
trials ≈ tasks × repeats × (1 + agents + combinations tested + final validation)
cost   ≈ trials × your cost per task
```

For a five-agent team, 50 tasks, 2 to 5 repeats and $0.01 per task, expect 600 to 1,500 trials:
about $6 to $15, plus judge calls if you use an LLM judge (cached, and usually on a cheaper
model). `prune audit --dry-run` prints the trial count and a cost range for your setup, running
one probe task if it has no cost data yet. `experiment.budget_usd` is a hard cap.

Ways to spend less: fewer tasks to start (30 is often enough to find a clearly redundant agent),
`max_repeats: 3`, `mocking: replay`, and a cheaper judge model.

## Is 30 tasks enough?

Enough to keep agents that clearly matter, but not to prove a small loss is impossible. With pass
or fail scores, ruling out a 2-point drop takes roughly 150 tasks, and a 5-point drop roughly 60;
30 tasks rule out about 10 points. `prune audit --dry-run` prints what your task set can rule out. Either add tasks or set
`experiment.equivalence_margin` to the drop you can accept; below that, Prune says "not enough
evidence" rather than guessing. See [accuracy](accuracy.md).

## Will Prune change my code?

No. It writes reports, a lock file and, where it can, a patch or config files into its output
folder. Applying them is up to you.

## My agents are non-deterministic. Does that break the statistics?

No; that is why trials repeat and comparisons are paired. Prune passes a seed where the provider
supports one, and repeats noisy tasks more.

## What if removing an agent changes which tools get called?

Replayed tools return what they returned for the baseline. Calls with new arguments have no
fixture: they return a stub and count as fixture misses, which the report shows per agent. Use
`allow_live_reads: true` to call read-only tools live in that case.

## Does it work with my framework?

LangGraph, CrewAI and the OpenAI Agents SDK have adapters. Anything else works through the plain
Python adapter: write a factory that builds your team without the excluded agents.

## Do my prompts leave my machine?

Only to the model providers you already use. Nothing else is sent: the hosted app is planned,
not available, and `prune push` has no default server.
