# How often Prune is wrong

The goal: across a whole audit, a "safe to cut" verdict should be wrong no more than about 10% of
the time, and when your tasks cannot support that, Prune says "not enough evidence" instead of
guessing.

## Measured error rates

`tests/test_accuracy.py` plants agents with a known effect in a fake team with noisy scores, runs
the full audit (default settings, 2-point margin, 50 tasks) over 200 seeds, and counts wrong
answers. It runs nightly in CI ([`accuracy.yml`](../.github/workflows/accuracy.yml)).

Measured on Prune 0.4.0, 2026-12-21:

| Planted agent | Wrong answer | Target | Measured | All verdicts over 200 runs |
|---|---|---|---|---|
| Does nothing | kept | ≤ 10% | **0.0%** | safe to cut 174, improves 9, not enough evidence 17 |
| Needed on 10% of tasks (score drops to 0 there) | called safe to cut | ≤ 10% | **1.0%** | keep 118, not enough evidence 80, safe to cut 2 |
| 5 that do nothing + 1 needed on 10% of tasks | needed agent in the recommended cut | ≤ 10% | **0.0%** | cut sizes: none 129, one 12, two 13, three 46 |

The cost of that caution shows in the last two rows: on 50 tasks Prune often says "not enough
evidence" or recommends a smaller cut than it could. More tasks recover it.

## What makes it hold

1. **Minimum evidence.** No agent is called safe to cut on fewer than `experiment.min_tasks`
   tasks (default 20). When every task scores exactly the same with and without an agent, the
   interval is not zero-width: seeing no change on n tasks only shows a change is rare, so the
   interval reaches `-ln(alpha) / n` either side (the rule of three, `3 / n`, at 90%). Twenty
   unchanged tasks cannot rule out a 15-point drop.
2. **Small samples.** Under 30 tasks the quality interval is a BCa bootstrap, which corrects the
   plain bootstrap's tendency to be too narrow on small, lumpy samples.
3. **Held-out tasks.** From 30 tasks, 20% (at least 10) are set aside before the search. The
   search (leave-one-out, adaptive repeats, combinations) never sees them. The recommended cut
   is tested once, at `max_repeats`, against a fresh baseline on the held-out tasks, and only a
   pass there recommends it. Repeated looks during the search cannot inflate the final verdict.
4. **Many agents.** Testing k agents at 90% each would let one of them be wrong far more often
   than 10%. Each agent's interval uses `1 - (1 - confidence) / k` instead: 5 agents at 90%
   overall means 98% each.

## How many tasks you need

With pass or fail scores, ruling out a 2-point drop takes roughly 150 tasks. `prune audit
--dry-run` prints what your task set can rule out. With 30 tasks, 20 are used for the search:

```
With 20 tasks, Prune can rule out a drop of about 15 points, not 2: expect 'not enough evidence'
where the effect is near zero. More tasks narrow this.
```

Either add tasks (`prune dataset import` builds them from traces) or set
`experiment.equivalence_margin` to the drop you can accept. The verdicts always use your margin;
the report says what was achievable.

## Check the scorer too

- If more than 10% of tasks score differently between repeats of the full team, Prune warns that
  the scorer or agents are noisy and verdicts need more runs.
- If an LLM judge scores outputs, Prune asks you to run `prune calibrate` and warns when the judge
  is the same model as one of your agents.

## What Prune cannot see

Prune only tests the tasks you gave it. An agent that matters for a kind of request your tasks
do not include can still be needed. Every report says so.
