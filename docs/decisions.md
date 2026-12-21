# Design decisions

Choices made where the build spec left a detail open, as section 0 of the spec asks. Each one is
covered by tests unless noted.

## Core and engine

1. **Plain Python adapter: pipeline by default.** With `agents` but no `edges`, agents run in the
   listed order. The target is a factory `build(excluded: set[str]) -> callable`, so the user's
   code decides how to skip an agent; Prune does not try to rewrite plain Python.
2. **Store location.** The trial store is `output.dir/store.sqlite` (WAL mode, guarded by a lock so
   concurrent trials can write).
3. **Resume semantics.** `prune audit --resume` reuses trials whose `config_hash` matches. Without
   `--resume`, trials for that hash are deleted first so a fresh audit really is fresh. The hash
   covers the workflow, scoring and dataset, not budget, concurrency, repeats, margin, confidence,
   resamples or output, so changing those keeps cached trials usable.
4. **Dry run probe.** `--dry-run` runs one baseline trial when no cost data exists, so the cost
   range is based on a real number rather than a guess. Everything else is counted, not run.
5. **Adaptive repeats.** When a verdict is undecided after `min_repeats`, the noisiest half of the
   tasks (by variance of the paired difference) gets extra repeats, and the baseline gets matching
   repeats on those tasks.
6. **Overlap rule.** Two agents overlap when their normalised roles match or the correlation of
   their per-task effects exceeds 0.5. Overlapping safe agents are always tested together.
7. **Combinations.** Greedy by cost saving, largest first, up to `max_combination_size`.
   Final validation drops the last-added agent and retries when the combined team fails.
8. **Budget check.** Before each trial the engine reserves the running mean baseline cost per
   trial; when the reservation would exceed the budget it stops scheduling and reports
   `insufficient (budget)` for undecided agents. Exit code 2.
9. **`latency_p95` constraint** is relative: `threshold: 0.25` with `max_increase` allows +25%.
10. **Errors** count as quality 0 and as failures for `failure_rate`.
11. **Low confidence flag.** A finding is marked low confidence when more than 10% of the
    variant's tool calls had no fixture (they ran on stub data).
12. **Worst tasks.** Each finding lists tasks whose quality fell by more than 0.2.

## Mocking

13. **Record on the first baseline repeat only;** every other trial replays. Tasks with a
    `fixtures_id` (imported from traces) always replay.
14. **Imported fixtures match loosely:** a tool call recorded in a trace matches any arguments for
    that task and tool if no exact match exists, because traces rarely contain argument hashes
    that match a re-run exactly.
15. **Side-effect tools are always stubbed,** in every mode, and their callers are not removable
    unless `allow_side_effect_removal: true`.

## Adapters

16. **LangGraph:** nodes running a `ToolNode` are protected (removing a tool executor breaks the
    tool-call loop rather than testing an agent). Roles come from node metadata or the function
    docstring. Patches are produced with libcst on the module that defines the target.
17. **CrewAI:** a fresh crew is built for every trial because crews and their LLM objects keep
    state; sharing them across concurrent trials inflated savings in early tests. Hierarchical
    crews get a synthetic protected `manager` node.
18. **OpenAI Agents SDK:** Prune installs its own tracing processor for the audit (replacing the
    exporter for the run) to read usage per agent span.
19. **Example to adapter mapping:** `support_team` is plain Python (plus an Agents SDK variant),
    `research_team` is LangGraph, `coding_team` is CrewAI. All run on the fake provider unless
    `PRUNE_EXAMPLE_MODEL` is set.
20. **Client instrumentation is lazy:** OpenAI, Anthropic and LiteLLM clients are patched only if
    already imported, to keep start-up fast.

## Reports and CLI

21. **Lock file** `prune.lock.yaml` lists `excluded_agents`; `prune.excluded_agents()` and
    `prune.apply()` read it.
22. **Results schema** is versioned (`schema_version: "1"`); `schemas/results.v1.json` is generated
    from the models and a test checks it stays in sync.
23. **Windows terminals:** the CLI forces UTF-8 output and uses ASCII arrows.
24. **Output folders:** each `prune audit` writes to `output.dir/<timestamp>/` (history is kept) and
    mirrors the run to `output.dir/latest/`, the stable path the docs, `prune push` and CI use.
25. **Package names:** `prune-cli` is already taken on PyPI by an unrelated project, so the
    sub-packages are published as `prune-agents-core`, `prune-agents-cli`,
    `prune-agents-langgraph`, `prune-agents-crewai` and `prune-agents-openai-agents` (import names
    are unchanged: `prune_core`, `prune_cli`, ...). `prune-agents` pins them to its own version.

## Hosted app

Design notes for the planned hosted app, which is not live (see `docs/hosted.md`).

26. **Auth:** the Next.js app (Auth.js) signs short-lived HS256 tokens for the API with a shared
    secret. Email magic links are issued and verified by the API (so the web app needs no email
    provider), then exchanged for a session by an Auth.js credentials provider.
27. **Onboarding:** a first sign-in creates a personal organisation (owner, Free plan).
28. **Organisation scoping:** every query filters by the caller's organisation, and lookups of
    another organisation's ids return 404, not 403, so ids do not leak.
29. **OTLP ingest** keeps only daily per-agent totals (`usage_daily`) and drops text attributes
    (`prompt`, `completion`, `input.value`, `output.value`, message contents). It runs inline by
    default and through the arq worker when `INGEST_INLINE=false`. Workflows beyond the plan limit
    are dropped and named in the response.
30. **Alert rules:** "cost share rise" compares each agent's share on the latest day with the first
    day in the window and fires when it rose by more than the threshold (relative %) and no audit
    since the window start rated the agent *keep*. Alerts are de-duplicated per rule, workflow,
    agent and day. The worker evaluates rules hourly.
31. **Billing:** Paddle by default (merchant of record), Stripe behind the same interface. Without
    provider keys, checkout returns a test URL so the flow can be exercised locally. Webhooks are
    verified with the provider's HMAC scheme and a 5-minute timestamp tolerance.
32. **PDF:** WeasyPrint renders the same HTML report with brand colour, logo and names; when
    WeasyPrint or its system libraries are missing the endpoint returns 503 instead of failing.
33. **Reports in the browser** are served with `default-src 'none'` CSP and shown in a sandboxed
    iframe without scripts.
34. **History limit:** Free sees 30 days of audits; older ones are kept, not deleted, and reappear
    on upgrade.
35. **Two task sets per example:** `prune.yaml` is the simulated demo with known ground truth;
    `prune.real.yaml` holds realistic tasks for real models. They are kept apart so the demo
    numbers stay exact and the real tasks can grow without changing them.
36. **Real-model scoring is mostly deterministic:** the decision and order facts (support), the
    facts in the answer (research) and hidden unit tests (coding) carry the weight; the LLM judge
    is one third of the score where it is used. Small or uncalibrated judges are noisy, and a
    deterministic check cannot be talked round.
37. **Scorer weights:** trial quality is the weighted mean of the quality scorers (`weight`,
    default 1). Trials stored before weights existed keep the plain mean.
38. **Accuracy (0.4.0):** a "safe to cut" verdict needs `min_tasks` (20) tasks; uniform deltas get
    a rule-of-three interval (`-ln(alpha)/n` either side) instead of a zero-width one; under 30
    tasks the quality interval is BCa. The floor applies to the quality interval only: applying it
    to constraints would make the default failure-rate constraint unpassable below ~150 tasks.
39. **Held-out tasks:** set aside by seed, spread across tags (sized by entry 42; first drafted as
    20% from 30 tasks up). The recommended cut gets one fixed test there at `max_repeats`, no
    adaptive repeats and no retry with a smaller cut on the held-out tasks. The held-out test
    needs `min(min_tasks, held-out size)` tasks; with the default `min_tasks` a 10-task holdout
    would otherwise never pass. Per-agent verdicts stay those of the search tasks.
40. **Multiple agents:** each search comparison uses Bonferroni confidence `1 - (1 - c) / k` over
    the k agents tested; the single held-out test uses `c`. Simulated error rates are measured
    nightly (`tests/test_accuracy.py`, `accuracy.yml`).
41. **Bundled examples** use 300 generated tasks and a 5-point margin, so the simulated teams
    (which have no noise) can still show a validated cut under the rules above.
42. **Held-out sizing (0.4.0, before release):** a fixed 20% holdout from 30 tasks gave 10 held-out
    tasks on a 50-task audit, which can never confirm a cut within 2 points, so audits of normal
    size almost never recommended one. Now `holdout_size()` holds out
    `max(holdout_needed, 20%)` only when the search keeps 70% of tasks and `min_tasks`;
    `holdout_needed` is the smallest n whose zero-variance bound fits inside the margin (150 at 2
    points, 60 at 5, at 90%). The draft spec's `ceil(ln(1/alpha)/margin)` (116 and 47) assumed a
    one-sided `alpha = 1 - confidence`, but the floor in use is `-ln((1 - c)/2)/n`, and at 116
    tasks it is still wider than 2 points, so the needed size follows the floor actually applied.
    When the held-out test is inconclusive (not a loss, not a broken constraint), the cut falls
    back to the search-task check at `max_repeats` instead of being dropped.

## Open for Vijay (spec section 21)

- **Name:** decided 2026-12-20. Version 0.1.0 is on PyPI as `prune-agents`, with
  `prune-agents-core`, `-cli`, `-langgraph`, `-crewai` and `-openai-agents`. Each package publishes
  from its own GitHub environment (`pypi`, `pypi-core`, ...) because PyPI needs every pending
  trusted publisher to differ. No custom domain yet.
- **Licence:** decided 2026-12-20. This repository is MIT and holds only the open-source tool.
  The hosted app lives in the private repository `Vijayesvar/prune-hosted` and the landing page in
  the public repository `Vijayesvar/prune-site`. Earlier commits of this repository still contain
  `hosted/` and `site/`.
- **Billing provider:** Paddle is the default; set `BILLING_PROVIDER=stripe` to switch.
- **Accounts needed** for the steps that could not be done here: GitHub repository (Action and
  CI), PyPI trusted publishing (`publish.yml`), a model API key with a small budget (`smoke.yml`),
  Fly.io or Render for the API, Vercel for the web app, Resend for email, and Paddle or Stripe.

## 43. Screen verdicts without labels

`prune screen` compares each answer with the full team's first answer instead of an expected one. The full team runs 3 times per input (one reference, two to measure how often it agrees with itself) and the team without each agent runs 3 times. An agent shows **no change** when the lower end of the 90% interval of the per-input change in agreement is above -10 points and no input changed every time while the full team was consistent. It **changes answers** when the upper end is below -10 points. No Bonferroni correction: a screen verdict never leads to a cut on its own, and the audit that confirms it applies the correction.

A simulation before building chose these defaults. With 30 inputs on a team that repeats its answer about 95% of the time, the mean-change rule alone reported an agent needed on 10% of inputs as unchanged in about 11% of runs. The added check for an input that changed every time brings that to about 6% and keeps a do-nothing agent reported as unchanged in about 89% of runs. Two repeats instead of three missed the do-nothing target.

## 44. Early stopping and skipped tasks

Leave-one-out looks at an agent after 25% and 50% of the search tasks (only when a look has at least 10 tasks). An agent stops early when the upper end of its quality interval is below `-margin` at a stricter confidence: an extra one-sided error of 1%, split by Bonferroni over the looks and the agents tested. This is alpha spending with equal shares rather than an anytime-valid confidence sequence: with two fixed looks it is simple, valid under stopping at either look, and costs little power, because the agents it is meant for (such as a research agent at -0.30) clear any reasonable bound. A useless agent can be wrongly kept at most 1 point more often. Testing never stops early toward safe to cut, so the wrong-cut guarantees are unchanged.

A task is counted as unchanged for an agent, without running it, when every full-team run on that task recorded calls, none by that agent, and all gave the same output. Before trusting this, Prune runs the removal on 3 such tasks and requires identical output; otherwise nothing is skipped for that agent. Removing an agent can change behaviour even where it never runs (a router that lists the agents it may call), and noisy teams never give identical outputs, so in both cases no task is skipped.
