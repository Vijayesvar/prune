"""How often ``prune screen`` verdicts are wrong, measured by simulation.

Each case plants one agent with a known effect in a noisy fake team: the full team gives its usual
answer on about 95% of runs, so it agrees with its own first answer about 90% of the time. 30
inputs per screen. Targets: a do-nothing agent is not reported as "no change seen" in at most 20%
of screens; an agent needed on 10% of inputs is reported as "no change seen" in at most 10%; one
needed on 30% of inputs in at most 2%.

Slow: run with PRUNE_SLOW=1 (nightly in CI). PRUNE_ACCURACY_SEEDS sets the number of screens.
"""

from __future__ import annotations

import asyncio
import os
from collections import Counter

import pytest
from prune_core.models import ScreenVerdict
from prune_core.testing.fake_llm import FakeAgent, FakeWorld

from tests.helpers import make_screen

pytestmark = pytest.mark.slow
SEEDS = int(os.environ.get("PRUNE_ACCURACY_SEEDS", "200"))
FLIP = 0.05


def _rate(tmp_path, name: str, planted: FakeAgent) -> tuple[Counter[str], float]:
    verdicts: Counter[str] = Counter()
    for seed in range(SEEDS):
        world = FakeWorld(f"{name}-{seed}", [FakeAgent("lead", 0.3), planted], base_quality=0.5, answer_flip=FLIP)
        sc = make_screen(world, tmp_path / f"{name}{seed}", protected=["lead"], seed=seed,
                         bootstrap_resamples=1000, concurrency=8)
        res = asyncio.run(sc.run())
        verdicts[res.findings[1].verdict.value] += 1
    return verdicts, verdicts[ScreenVerdict.NO_CHANGE_SEEN.value] / SEEDS


def test_do_nothing_agent_is_usually_seen_as_no_change(tmp_path):
    verdicts, quiet = _rate(tmp_path, "scr1", FakeAgent("idle", 0.0, tokens_per_call=300))
    missed = 1 - quiet
    print(f"\nscreen, do-nothing agent over {SEEDS} seeds: {dict(verdicts)}; not 'no change seen' {missed:.1%}")
    assert missed <= 0.20


def test_agent_needed_on_10pct_is_rarely_seen_as_no_change(tmp_path):
    verdicts, quiet = _rate(tmp_path, "scr2", FakeAgent("niche", 0.0, tokens_per_call=300, zeroes_without=0.1))
    print(f"\nscreen, agent needed on 10% over {SEEDS} seeds: {dict(verdicts)}; 'no change seen' {quiet:.1%}")
    assert quiet <= 0.10


def test_agent_needed_on_30pct_is_almost_never_seen_as_no_change(tmp_path):
    verdicts, quiet = _rate(tmp_path, "scr3", FakeAgent("half", 0.0, tokens_per_call=300, zeroes_without=0.3))
    print(f"\nscreen, agent needed on 30% over {SEEDS} seeds: {dict(verdicts)}; 'no change seen' {quiet:.1%}")
    assert quiet <= 0.02
