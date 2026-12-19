# Prune

Multi-agent systems grow. A reviewer gets added after one bad week, a second researcher after a
demo, and six months later nobody knows which agents still earn their tokens.

Prune answers that with experiments instead of opinions:

1. It runs your evaluation tasks through the full team (the **baseline**).
2. It removes one agent at a time, rewires the team around the gap, and runs the same tasks
   again, several times each where results are noisy.
3. It compares every variant to the baseline **on the same tasks** with a paired bootstrap, and
   gives each agent a verdict.
4. It tries cutting the safe agents together (agents that overlap are always tested as a pair),
   and validates the final smaller team with extra repeats.
5. It writes a report, a machine-readable `results.json`, a lock file your code can read, and a
   patch or config for frameworks where it can.

Prune never edits your code or your live system. It reads your workflow, runs experiments, and
writes files into its own output folder.

- New here? Start with the [quickstart](quickstart.md).
- Want to know what the verdicts mean? Read [concepts](concepts.md).
- Wondering what an audit costs? See the [FAQ](faq.md#what-does-an-audit-cost).
