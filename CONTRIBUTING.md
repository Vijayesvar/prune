# Contributing to Prune

Thanks for helping. Issues and pull requests are welcome.

## Set up

```bash
git clone https://github.com/Vijayesvar/prune && cd prune
uv sync --all-packages --group dev
uv run pytest            # all tests use Prune's fake model: no API key, nothing charged
uv run ruff check .
uv run mypy packages/prune_core
```

## Rules for changes

- Tests never call a paid model. Use the fake provider in `prune_core.testing.fake_llm`.
- Prune never changes a user's live system. It reads, runs experiments and writes files into its own
  output folder.
- Keep `mypy --strict` passing on `prune_core` and coverage at 85% or more.
- A change to how verdicts are decided needs the accuracy simulation to stay inside its targets:
  `PRUNE_SLOW=1 uv run pytest tests/test_accuracy.py tests/test_screen_accuracy.py -s`
  (set `PRUNE_ACCURACY_SEEDS=50` for a quicker check). Record the reason in `docs/decisions.md`.
- New fields in `results.json` are optional, so older results still validate. See
  [stability](docs/stability.md).
- Write docs and messages in plain words: short sentences, no hype.

## Pull requests

Keep one change per pull request, with a test. CI runs the tests on Python 3.11 and 3.12. Describe
what changed for users; add a line under "Unreleased" in `CHANGELOG.md`.

## Reporting a wrong verdict

Use the "Accuracy report" issue template. A verdict that cut an agent your team needed is the most
important kind of bug report Prune can get.
