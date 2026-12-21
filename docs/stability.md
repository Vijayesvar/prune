# Stability

What you can build on, and how versions change from 0.5 on.

## Versioning

Prune uses `MAJOR.MINOR.PATCH`. Before 1.0:

- A **minor** version (0.5, 0.6) ships a meaningful release: new commands, new verdicts, changed
  defaults. One minor version per release, not one per feature.
- A **patch** version (0.5.1) only fixes bugs. It never changes a verdict rule or a default.
- Anything marked stable below changes only in a minor version, and only after a release that warns
  about it. Removed flags keep working with a warning for one minor version.
- All six packages (`prune-agents`, `prune-agents-core`, `prune-agents-cli` and the three adapters)
  share one version number.
- The GitHub Action's `v1` tag points at the latest release.

## Stable

**Commands and flags**

| Command | Stable flags |
|---|---|
| `prune init` | `--dir`, `--adapter`, `--target`, `--force` |
| `prune discover` | `-c/--config` |
| `prune traces` | `--from`, `--min-runs`, `--fail-on-idle`, `--out` |
| `prune audit` | `-c`, `--dry-run`, `--resume`, `--budget`, `--out`, `--traces`, `--from` |
| `prune check` | `-c`, `--budget` and exit codes |
| `prune report`, `prune diff` | their file arguments |

Exit codes: 0 done, 1 your input is wrong, 2 the budget stopped the run, 3 a check failed (`check`,
`traces --fail-on-idle`), 4 the full team's own runs failed.

**`prune.yaml`**: the sections `version`, `workflow`, `dataset`, `scoring`, `experiment`, `pricing`,
`output`, `downgrade` and `traces`, and every key documented in [Configuration](configuration.md).
`version: 1` stays readable by every 0.x release.

**`results.json`** (schema `schemas/results.v1.json`): `schema_version`, `workflow`, `config_hash`,
`baseline`, `findings`, `recommended`, `alternatives`, `combinations_tested`, `overlapping_pairs`,
`spend_usd`, `judge_spend_usd`, `simulated`, `started_at`, `finished_at`, `prune_version`,
`warnings`, `stopped_by_budget`, `baseline_failed`, `downgrades` and `accuracy`. New fields are
always optional, so a file written by an older release still validates. A field is never renamed or
removed within schema version 1.

**`prune.lock.yaml`** and `prune.excluded_agents()`: the list of removed agents.

**Verdict names**: `improves`, `safe_to_cut`, `keep`, `insufficient`, `not_removable`, `never_ran`.

## Not stable yet

These may change in any minor version while they settle:

- `prune screen`, `prune quick`, `prune promote`, the `screen` section of `prune.yaml`,
  `scoring.mode: equivalence` and `screen.json` (verdicts `no_change_seen`, `changes_answers`,
  `unclear`).
- `prune init --suggest-scorer` and `prune calibrate --interactive`.
- The `settings` and `fixture_miss_rates` fields of `results.json`, the HTML report's layout and the
  wording of every printed line.
- `prune push`, `prune login` and anything about the hosted app.
- Python APIs other than `prune.excluded_agents()`.
