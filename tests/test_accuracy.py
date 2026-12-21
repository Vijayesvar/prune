"""How often Prune's verdicts are wrong, measured by simulation (spec: accuracy fixes, section 6).

Each test plants agents with a known effect in a fake team and runs the full audit over many
seeds. Scores are noisy, like a real scorer. The targets: a useless agent is wrongly kept in at
most 10% of runs; an agent that matters on 10% of tasks is wrongly called safe to cut in at most
10% of runs; and a needed agent ends up in the recommended cut in at most 10% of runs.

Slow: run with PRUNE_SLOW=1 (nightly in CI). PRUNE_ACCURACY_SEEDS sets the number of seeds.
"""

from __future__ import annotations

import asyncio
import os
from collections import Counter

import pytest
from prune_core.adapters.python import PythonAdapter
from prune_core.engine import Audit
from prune_core.models import AuditResult, Verdict
from prune_core.store import Store
from prune_core.testing.fake_llm import FakeAgent, FakeWorld

from tests.helpers import factory, make_config, make_tasks

pytestmark = pytest.mark.slow
SEEDS = int(os.environ.get("PRUNE_ACCURACY_SEEDS", "200"))
TARGET = 0.10
RATES: dict[str, float] = {}


def _audit(world: FakeWorld, tmp, seed: int, n_tasks: int = 50) -> AuditResult:
    cfg = make_config(world, tmp, protected=["lead"], equivalence_margin=0.02, seed=seed,
                      bootstrap_resamples=1000, concurrency=8)
    audit = Audit(config=cfg, adapter=PythonAdapter(cfg.workflow), target=factory(world),
                  tasks=make_tasks(n_tasks), store=Store(tmp / f"s{seed}.sqlite"))
    return asyncio.run(audit.run())


def _lead() -> FakeAgent:
    return FakeAgent("lead", 0.3, noise=0.1, tokens_per_call=100)


def test_useless_agent_is_rarely_kept(tmp_path):
    verdicts: Counter[str] = Counter()
    for seed in range(SEEDS):
        world = FakeWorld(f"acc1-{seed}", [_lead(), FakeAgent("idle", 0.0, tokens_per_call=300)], base_quality=0.6)
        verdicts[_audit(world, tmp_path, seed).finding("idle").verdict.value] += 1
    kept = verdicts[Verdict.KEEP.value] / SEEDS
    RATES["useless agent kept"] = kept
    print(f"\nuseless agent over {SEEDS} seeds: {dict(verdicts)}; kept {kept:.1%}")
    assert kept <= TARGET


def test_agent_needed_on_some_tasks_is_rarely_called_safe(tmp_path):
    verdicts: Counter[str] = Counter()
    for seed in range(SEEDS):
        world = FakeWorld(f"acc2-{seed}", [_lead(), FakeAgent("niche", 0.0, tokens_per_call=300, zeroes_without=0.1)],
                          base_quality=0.6)
        verdicts[_audit(world, tmp_path, seed).finding("niche").verdict.value] += 1
    safe = (verdicts[Verdict.SAFE_TO_CUT.value] + verdicts[Verdict.IMPROVES.value]) / SEEDS
    RATES["agent needed on 10% of tasks called safe"] = safe
    print(f"\nagent needed on 10% of tasks over {SEEDS} seeds: {dict(verdicts)}; called safe {safe:.1%}")
    assert safe <= TARGET


def test_needed_agent_is_rarely_in_the_recommended_cut(tmp_path):
    wrong = 0
    sizes: Counter[int] = Counter()
    for seed in range(SEEDS):
        agents = [_lead(), *(FakeAgent(f"idle{i}", 0.0, tokens_per_call=100 + 50 * i) for i in range(5)),
                  FakeAgent("needed", 0.0, tokens_per_call=200, zeroes_without=0.1)]
        result = _audit(FakeWorld(f"acc3-{seed}", agents, base_quality=0.6), tmp_path, seed)
        wrong += "needed" in result.recommended.removed
        sizes[len(result.recommended.removed)] += 1
    rate = wrong / SEEDS
    RATES["needed agent in the recommended cut"] = rate
    print(f"\n5 useless + 1 needed over {SEEDS} seeds: needed agent cut in {rate:.1%}; "
          f"recommended cut sizes {dict(sorted(sizes.items()))}")
    assert rate <= TARGET
