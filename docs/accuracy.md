# How often Prune is wrong

The goal: across a whole audit, a "safe to cut" verdict should be wrong no more than about 10% of
the time, and when your tasks cannot support that, Prune says "not enough evidence" instead of
guessing.

## Measured error rates

`tests/test_accuracy.py` plants agents with a known effect in a fake team with noisy scores, runs
the full audit (default settings, 2-point margin, 50 tasks) over 200 seeds, and counts wrong
answers. It runs nightly in CI ([`accuracy.yml`](https://github.com/Vijayesvar/prune/blob/main/.github/workflows/accuracy.yml)).

Measured on Prune 0.5.0, 2026-12-22. Wrong cuts:

| Planted agent | Wrong answer | Target | Measured | All verdicts over 200 runs |
|---|---|---|---|---|
| Does nothing | kept | ≤ 10% | **0.5%** | safe to cut 157, improves 11, not enough evidence 31, keep 1 |
| Needed on 10% of tasks (score drops to 0 there) | called safe to cut | ≤ 10% | **0.5%** | keep 137, not enough evidence 62, safe to cut 1 |
| 5 that do nothing + 1 needed on 10% of tasks | needed agent in the recommended cut | ≤ 10% | **0.0%** | cut sizes: none 20, one 21, two 47, three 112 |

Missed savings, same team of 5 useless agents and 1 needed:

| Recommended cut | Target | Measured | Cut sizes over 200 runs |
|---|---|---|---|
| At least one useless agent, 50 tasks | ≥ 80% | **90.0%** | none 20, one 21, two 47, three 112 |
| All 5 useless agents, 50 tasks | report only | 0.0% | a cut holds at most `max_combination_size` (3) agents |
| At least one useless agent, 20 tasks | report only | 51.5% | none 97, one 50, two 24, three 29 |

Both kinds of target are checked together every night. On 50 tasks with a 2-point margin nothing
is held out (see below), so the final check reruns the search tasks with more runs. On 20 tasks
Prune finds a saving about half the time and never cut the needed agent.

## What makes it hold

1. **Minimum evidence.** No agent is called safe to cut on fewer than `experiment.min_tasks`
   tasks (default 20). When every task scores exactly the same with and without an agent, the
   interval is not zero-width: seeing no change on n tasks only shows a change is rare, so the
   interval reaches `-ln(alpha) / n` either side (the rule of three, `3 / n`, at 90%). Twenty
   unchanged tasks cannot rule out a 15-point drop.
2. **Small samples.** Under 30 tasks the quality interval is a BCa bootstrap, which corrects the
   plain bootstrap's tendency to be too narrow on small, lumpy samples.
3. **Held-out tasks, when there are enough.** Tasks set aside before the search (see below) are
   never seen by leave-one-out, adaptive repeats or the combination search. The recommended cut
   is tested once on them, at `max_repeats`, against a fresh baseline. A pass recommends it; a
   clear loss recommends nothing. If the held-out tasks cannot decide, or none were held out,
   the final check reruns the search tasks at `max_repeats` and drops the last-added agent until
   a cut passes.
4. **Many agents.** Testing k agents at 90% each would let one of them be wrong far more often
   than 10%. Each agent's interval uses `1 - (1 - confidence) / k` instead: 5 agents at 90%
   overall means 98% each.

## When tasks are held out

Prune holds tasks back only when a held-out set could actually confirm a cut. If every held-out
task scores the same with and without the cut, the interval still reaches about `3 / n` either
side (at 90%), so a held-out set needs about 150 tasks before it can show "no change" within a
2-point margin, and about 60 for a 5-point margin. Prune holds out that many, or 20% of the tasks
if that is more, but only when the search keeps at least 70% of the tasks and at least
`min_tasks`. For example:

- 50 tasks with a 2-point margin: nothing is held out (150 would be needed).
- 300 tasks with a 5-point margin: 60 are held out and 240 used for the search.
- 600 tasks with a 2-point margin: 150 are held out.

The dry run and the start of every audit say which final check will run:

```
Final check: 60 held-out tasks (needs at least 60 for a 5-point margin).
Final check: on the search tasks with more runs. Held-out tasks need about 150 tasks for a 2-point margin; you have 50.
```

## How many tasks you need

With pass or fail scores, ruling out a 2-point drop takes roughly 150 tasks. `prune audit
--dry-run` prints what your task set can rule out:

```
With 30 tasks, Prune can rule out a drop of about 10 points, not 2: expect 'not enough evidence'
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

## `prune screen` (no labels)

Measured the same way, 200 screens per row, 30 inputs, on a noisy fake team that gives its usual
answer on about 95% of runs (it agrees with its own first answer about 90% of the time). A screen
verdict is weaker than an audit verdict: it never says "safe to cut".

| Planted agent | Wrong answer | Target | Measured |
|---|---|---|---|
| Does nothing | not reported as `no change seen` | at most 20% | 9.0% |
| Needed on 10% of inputs | reported as `no change seen` | at most 10% | 4.0% |
| Needed on 30% of inputs | reported as `no change seen` | at most 2% | 0.0% |

A team that agrees with itself less often gives more `unclear` verdicts; below 50% the screen stops.
