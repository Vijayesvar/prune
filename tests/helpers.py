"""Shared helpers: build audits on the fake provider."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from prune_core.adapters.python import PythonAdapter
from prune_core.config import PruneConfig
from prune_core.engine import Audit
from prune_core.models import AuditResult, Task
from prune_core.store import Store
from prune_core.testing.fake_llm import FakeAgent, FakeWorld


def make_config(world: FakeWorld, tmp: Path, constraints: list[dict[str, Any]] | None = None,
                roles: dict[str, str] | None = None, protected: list[str] | None = None,
                **experiment: Any) -> PruneConfig:
    roles = roles or {}
    data = {
        "version": 1,
        "workflow": {
            "adapter": "python",
            "target": "tests.helpers:unused",
            "protected": protected or [],
            "agents": [{"id": a.id, "role": roles.get(a.id, a.role)} for a in world.agents],
        },
        "dataset": {"path": "tasks.jsonl"},
        "scoring": {
            "quality": [{"name": "quality", "type": "python", "path": "prune_core.testing.fake_llm:score"}],
            "constraints": constraints if constraints is not None else [
                {"metric": "failure_rate", "rule": "max_increase", "threshold": 0.02}],
        },
        "experiment": {"min_repeats": 2, "max_repeats": 5, "concurrency": 4, "budget_usd": 100.0,
                       "equivalence_margin": 0.1,
                       "bootstrap_resamples": 2000, **experiment},
        "output": {"dir": str(tmp / "out")},
    }
    cfg = PruneConfig.model_validate(data)
    return cfg.model_copy(update={"base_dir": tmp})


def make_tasks(n: int = 20) -> list[Task]:
    tags = ["refund", "billing", "shipping"]
    return [Task(id=f"t{i}", input={"q": f"question {i}"}, tags=(tags[i % 3],)) for i in range(n)]


def factory(world: FakeWorld):
    order = [a.id for a in world.agents]

    def build(excluded: set[str]):
        def run(inp: dict[str, Any]) -> dict[str, Any]:
            return world.run_pipeline(order, excluded, inp)
        return run

    return build


def make_audit(world: FakeWorld, tmp: Path, n_tasks: int = 150, store: Store | None = None,
               audit_kwargs: dict[str, Any] | None = None, **cfg_kwargs: Any) -> Audit:
    cfg = make_config(world, tmp, **cfg_kwargs)
    adapter = PythonAdapter(cfg.workflow)
    return Audit(config=cfg, adapter=adapter, target=factory(world), tasks=make_tasks(n_tasks),
                 store=store or Store(tmp / "store.sqlite"), **(audit_kwargs or {}))


def run_audit(world: FakeWorld, tmp: Path, **kw: Any) -> tuple[AuditResult, Audit]:
    audit = make_audit(world, tmp, **kw)
    return asyncio.run(audit.run()), audit


def support_world(name: str = "support") -> FakeWorld:
    """Five agents: manager (protected), two researchers, a writer and a redundant reviewer."""
    return FakeWorld(name=name, agents=[
        FakeAgent("manager", 0.1, tokens_per_call=50, role="manager"),
        FakeAgent("researcher", 0.3, tokens_per_call=300, role="research"),
        FakeAgent("writer", 0.2, tokens_per_call=200, role="writer"),
        FakeAgent("reviewer", 0.0, tokens_per_call=250, role="reviewer"),
    ])


VARIANT_CALLS: list[frozenset[str]] = []
VARIANT_WORLD: dict[str, FakeWorld] = {}


def variant(removed: frozenset[str]):
    """A ``workflow.variant`` factory: the team built without ``removed``, as a user would write it."""
    VARIANT_CALLS.append(removed)
    build = factory(VARIANT_WORLD["world"])
    return lambda excluded: build(set(excluded) | set(removed))


def make_screen(world: FakeWorld, tmp: Path, n_inputs: int = 30, judge: bool = False,
                field: str | None = "said", screen: dict[str, Any] | None = None, **cfg_kwargs: Any):
    """A ``prune screen`` run on the fake provider, comparing the ``said`` field by default."""
    from prune_core.engine.screen import Screen

    cfg = make_config(world, tmp, **cfg_kwargs)
    scoring = cfg.scoring.model_copy(update={
        "mode": "equivalence",
        "equivalence": cfg.scoring.equivalence.model_copy(update={"field": field, "judge": judge}),
    })
    cfg = cfg.model_copy(update={"scoring": scoring,
                                 "screen": cfg.screen.model_copy(update=screen or {})})
    tasks = [Task(id=t.id, input=t.input) for t in make_tasks(n_inputs)]
    return Screen(config=cfg, adapter=PythonAdapter(cfg.workflow), target=factory(world), tasks=tasks,
                  store=Store(tmp / "screen.sqlite"))
