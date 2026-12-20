# Concepts

## Baseline, variants and trials

- **Baseline**: the full team as it is today.
- **Variant**: the team with one or more agents removed. Prune rewires around the gap: whatever
  sent work to the removed agent now sends it to the agent's successors.
- **Trial**: one task run once through one variant. Every trial records the output, scores,
  tokens, cost, latency, errors and tool calls, in a SQLite store under the output folder, so an
  interrupted audit can resume with `prune audit --resume`.

## Paired comparisons

Every variant runs on the **same tasks** as the baseline. For each task Prune takes the mean
score over repeats, subtracts the baseline's mean on that task, and bootstraps the mean of those
differences (10,000 resamples by default). Pairing removes most task-to-task noise, so small
datasets still give useful intervals.

Cost, token and latency changes use a bootstrap of the ratio of means (latency also of p95).

## The equivalence margin

`experiment.equivalence_margin` (default 0.02) is how much quality you are willing to lose for a
cheaper team. It is on the scale of your quality score (usually 0 to 1). Removing an agent is
**safe** when the lower end of the confidence interval for the quality change is above
`-margin`: even in the pessimistic case, quality drops by less than the margin.

## Verdicts

| Verdict | Rule |
|---|---|
| **improves** | CI lower bound above 0 and all constraints pass: quality goes *up* without the agent |
| **safe to cut** | CI lower bound above `-margin` and all constraints pass |
| **keep** | CI upper bound below `-margin` (clearly worse), or a constraint clearly fails |
| **not enough evidence** | none of the above after `max_repeats`, or the budget ran out |
| **not removable** | protected, calls a side-effect tool, or removing it would disconnect the workflow |
| **never ran** | made no model or tool call in any baseline run. Found from the traces alone; Prune does not test removing it, because cutting an agent that never runs saves nothing today. Check the team routes work to it, or delete it as dead code |

`confidence` (default 0.90) sets the interval width.

The optional cheaper-model test (`downgrade` in `prune.yaml`) uses the same rules on a team where
one agent runs on a cheaper model instead of being removed: **safe to downgrade** when the lower
bound is above `-margin` and all constraints pass, **keep current model** when quality is clearly
worse or a constraint clearly fails. See [configuration](configuration.md#cheaper-models).

Every result row shows the quality of the full team and of the team without the agent, the change with its interval, what the cut saves per 1,000 tasks at baseline cost, and what the audit spent testing it. The summary says how many tasks the slimmer team must run before the audit has paid for itself.

## Adaptive repeats

Every task runs `min_repeats` times. When a verdict is still undecided, Prune re-runs the half of
the tasks with the most variance, up to `max_repeats`, and the baseline gets the same extra
repeats so comparisons stay paired.

## Constraints

Constraints are hard limits that quality cannot buy back: a failure rate, p95 latency, a policy
check, a cost ceiling. Rules are `max_increase` (relative to baseline), `max_value` and
`min_value`. An agent whose removal **clearly** breaks a constraint is kept, whatever its quality
effect; one that might break it is "not enough evidence".

## Overlap and combinations

Agents that are each safe to cut alone can still be needed together: two researchers that cover
for each other are the classic case. Prune flags agents as **overlapping** when they share a
role or their per-task effects are correlated (r > 0.5), and always tests overlapping pairs
together. It then adds safe agents greedily, largest saving first, up to
`max_combination_size`, keeping each addition only if the combined team still passes.

## Final validation

The recommended team runs again with `max_repeats` on every task. If it fails, the last-added
agent is put back and the smaller set is validated again. Reports mark the recommendation
*validated* only when this passes.

## Budget

`experiment.budget_usd` caps the audit's model spend (the LLM judge is tracked separately). Prune
checks before each trial using the baseline's mean cost per trial; when the budget runs out it
stops cleanly, marks undecided agents "not enough evidence (budget)", writes the reports and
exits with code 2.

## Exit codes

`0` done, `1` configuration error, `2` stopped by budget, `3` (`prune check` only) something to
act on, `4` stopped because more than half the baseline runs failed (a bad API key, no credit, a
broken team): nothing was tested and nothing is recommended.
