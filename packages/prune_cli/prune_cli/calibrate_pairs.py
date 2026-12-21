"""``prune calibrate --interactive``: you compare blind output pairs; Prune checks the judge agrees.

Pairs come from the last audit: the full team's output and the team without one agent, on the same
task, where the two differ. Agent names are removed and the order is shuffled, so neither you nor the
judge know which is which. The judge's pick is the output it scored higher (a difference under 0.1
counts as the same).
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SAME_WITHIN = 0.1
CHOICES = ("1", "2", "same")


@dataclass(frozen=True)
class Pair:
    """One blind comparison."""

    task_id: str
    request: Any
    first: Any
    second: Any


def judge_pick(score_first: float, score_second: float) -> str:
    """``1``, ``2`` or ``same`` from the judge's two scores."""
    if abs(score_first - score_second) < SAME_WITHIN:
        return "same"
    return "1" if score_first > score_second else "2"


def read_labels(path: Path) -> list[str]:
    """Answers for non-interactive runs: one of 1, 2 or same per line."""
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        v = line.strip().lower()
        if not v or v.startswith("#"):
            continue
        if v not in CHOICES:
            raise ValueError(f"{path}: '{v}' is not 1, 2 or same")
        out.append(v)
    return out


def build_pairs(trials: list[Any], tasks: dict[str, Any], n: int, seed: int,
                agent_names: list[str]) -> list[tuple[Pair, Any, Any]]:
    """Up to ``n`` blind pairs ``(pair, output shown first, output shown second)`` with raw outputs."""
    from prune_core.models import Variant
    from prune_core.scoring.equivalence import strip_agents

    base_id = Variant.of().id
    base = {t.task_id: t for t in trials if t.variant_id == base_id and t.repeat_index == 0 and t.error is None}
    seen: set[tuple[str, str]] = set()
    cands = []
    for t in trials:
        if t.variant_id == base_id or t.repeat_index != 0 or t.error is not None \
                or getattr(t, "copied_from_baseline", False):
            continue
        b = base.get(t.task_id)
        if b is None or t.task_id not in tasks:
            continue
        if json.dumps(b.output, sort_keys=True, default=str) == json.dumps(t.output, sort_keys=True, default=str):
            continue
        key = (t.task_id, json.dumps(t.output, sort_keys=True, default=str))
        if key in seen:
            continue
        seen.add(key)
        cands.append((b, t))
    rng = random.Random(seed)
    rng.shuffle(cands)
    out = []
    for b, v in cands[:n]:
        first, second = (b, v) if rng.random() < 0.5 else (v, b)
        req = tasks[b.task_id].input
        out.append((Pair(b.task_id, strip_agents(req, agent_names), strip_agents(first.output, agent_names),
                         strip_agents(second.output, agent_names)), first.output, second.output))
    return out
