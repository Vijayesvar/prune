"""Test task loading and sampling (spec 8.1)."""

from __future__ import annotations

import json
import random
from collections import defaultdict
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from prune_core.models import Task


class DatasetError(Exception):
    """A task file could not be read."""


def load_jsonl(path: str | Path) -> list[Task]:
    """Load tasks from a JSONL file, one task per line. Errors name the line."""
    p = Path(path)
    if not p.exists():
        raise DatasetError(f"{p}: task file not found")
    tasks: list[Task] = []
    seen: set[str] = set()
    for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("//"):
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as e:
            raise DatasetError(f"{p}:{n}: invalid JSON: {e.msg}") from e
        if not isinstance(raw, dict):
            raise DatasetError(f"{p}:{n}: each line must be a JSON object")
        raw.setdefault("id", f"t{n}")
        raw["id"] = str(raw["id"])
        if "tags" in raw and isinstance(raw["tags"], list):
            raw["tags"] = tuple(str(t) for t in raw["tags"])
        try:
            task = Task.model_validate(raw)
        except ValidationError as e:
            raise DatasetError(f"{p}:{n}: {e.errors()[0]['loc']}: {e.errors()[0]['msg']}") from e
        if task.id in seen:
            raise DatasetError(f"{p}:{n}: duplicate task id {task.id!r}")
        seen.add(task.id)
        tasks.append(task)
    if not tasks:
        raise DatasetError(f"{p}: no tasks found")
    return tasks


def write_jsonl(tasks: list[Task], path: str | Path) -> Path:
    """Write tasks as JSONL."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8") as f:
        for t in tasks:
            f.write(json.dumps(t.model_dump(mode="json", exclude_defaults=True), ensure_ascii=False) + "\n")
    return p


def stratify_key(task: Task) -> str:
    """Stratum of a task: its first tag, or ``untagged``."""
    return task.tags[0] if task.tags else "untagged"


def sample_tasks(tasks: list[Task], n: int | None, seed: int = 42, key: Any = stratify_key) -> list[Task]:
    """Sample up to ``n`` tasks, stratified by ``key`` (proportional, at least one per stratum)."""
    if n is None or n >= len(tasks):
        return list(tasks)
    rng = random.Random(seed)
    groups: dict[str, list[Task]] = defaultdict(list)
    for t in tasks:
        groups[str(key(t))].append(t)
    for members in groups.values():
        rng.shuffle(members)
    names = sorted(groups)
    # Largest-remainder allocation, then guarantee one per stratum when n allows.
    total = len(tasks)
    quotas = {g: n * len(groups[g]) / total for g in names}
    alloc = {g: int(quotas[g]) for g in names}
    if n >= len(names):
        for g in names:
            alloc[g] = max(1, alloc[g])
    while sum(alloc.values()) > n:
        g = max((g for g in names if alloc[g] > 1), key=lambda g: alloc[g] - quotas[g])
        alloc[g] -= 1
    rest = sorted(names, key=lambda g: quotas[g] - int(quotas[g]), reverse=True)
    i = 0
    while sum(alloc.values()) < n and i < 10 * len(names):
        g = rest[i % len(rest)]
        if alloc[g] < len(groups[g]):
            alloc[g] += 1
        i += 1
    chosen = [t for g in names for t in groups[g][: alloc[g]]]
    order = {t.id: i for i, t in enumerate(tasks)}
    return sorted(chosen, key=lambda t: order[t.id])
