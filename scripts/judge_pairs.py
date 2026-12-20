"""Build blind pairs for checking the LLM judge by hand.

For each audit, takes the full team's output and the output without one agent on the same task,
both scored by the judge, and writes them in random order with the judge's scores kept apart.
A person then picks the better output (or a tie) without seeing the scores, and the agreement
with the judge says whether the judge notices what each cut agent contributed.

    python scripts/judge_pairs.py --audit NAME STORE RESULTS CONFIG [--audit ...] --n 20 --out pairs.json

STORE is the audit's ``store.sqlite``, RESULTS its ``results.json`` and CONFIG the ``prune.yaml``
it ran with (for the tasks, the rubric and the judged field).
"""

from __future__ import annotations

import argparse
import json
import random
import sqlite3
from pathlib import Path
from typing import Any

from prune_core.config import load_config
from prune_core.datasets import load_jsonl
from prune_core.models import Trial, Variant
from prune_core.report import load_results
from prune_core.scoring import get_field

TIE = 0.1
"""Judge score differences up to this count as a tie."""

HIDDEN = {"ran", "agents", "agents_run", "calls", "steps", "trace"}
"""Output fields that name the agents that ran: shown, they reveal which output is the full team."""


def _trials(store: Path) -> list[Trial]:
    con = sqlite3.connect(store)
    try:
        return [Trial.model_validate_json(r[0]) for r in con.execute("SELECT data FROM trials")]
    finally:
        con.close()


def _text(value: Any) -> str:
    """Readable text with the same content: a dict of fields becomes one section per field."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return "\n\n".join(f"[{k}]\n{v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)}"
                           for k, v in value.items() if k not in HIDDEN)
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


def candidates(name: str, store: Path, results: Path, config: Path) -> list[dict[str, Any]]:
    """Every judged (full team, without one agent) pair on the same task, first repeats only."""
    cfg = load_config(config)
    judge = next((s for s in cfg.scoring.quality if s.type == "llm_judge"), None)
    if judge is None:
        return []
    rubric = cfg.resolve(judge.rubric).read_text(encoding="utf-8") if judge.rubric else ""
    tasks = {t.id: t for t in load_jsonl(cfg.resolve(cfg.dataset.path))}
    res = load_results(results)
    trials = _trials(store)
    by: dict[tuple[str, str], Trial] = {}
    for t in trials:
        if t.error is None and judge.name in t.scores:
            by.setdefault((t.variant_id, t.task_id), t)
    base_id = Variant.of().id
    out = []
    for f in res.findings:
        if f.n_trials == 0:
            continue
        vid = Variant.of(frozenset({f.agent_id})).id
        for task_id, task in tasks.items():
            full, cut = by.get((base_id, task_id)), by.get((vid, task_id))
            if full is None or cut is None:
                continue
            field = judge.field
            out.append({
                "audit": name, "agent_removed": f.agent_id, "verdict": f.verdict.value, "task_id": task_id,
                "input": _text(task.input), "rubric": rubric.strip(),
                "full": _text(get_field(full.output, field) if field else full.output),
                "without": _text(get_field(cut.output, field) if field else cut.output),
                "judge_full": full.scores[judge.name], "judge_without": cut.scores[judge.name],
            })
    return out


def pick(cands: list[dict[str, Any]], n: int, rng: random.Random) -> list[dict[str, Any]]:
    """Up to ``n`` pairs spread over audits and agents, each task used once per audit."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for c in cands:
        groups.setdefault((c["audit"], c["agent_removed"]), []).append(c)
    for g in groups.values():
        rng.shuffle(g)
    chosen: list[dict[str, Any]] = []
    used: set[tuple[str, str]] = set()
    keys = sorted(groups)
    while len(chosen) < n and any(groups.values()):
        for k in keys:
            while groups[k]:
                c = groups[k].pop()
                if (c["audit"], c["task_id"]) not in used:
                    used.add((c["audit"], c["task_id"]))
                    chosen.append(c)
                    break
            if len(chosen) >= n:
                break
        if not any(groups[k] for k in keys):
            break
    return chosen


def blind(pairs: list[dict[str, Any]], rng: random.Random) -> list[dict[str, Any]]:
    """Put each pair in random order as A and B; the key stays in the same record for scoring."""
    out = []
    for i, p in enumerate(pairs, 1):
        a_is_full = rng.random() < 0.5
        diff = p["judge_full"] - p["judge_without"]
        judge_pick = "tie" if abs(diff) <= TIE else ("full" if diff > 0 else "without")
        out.append({
            "id": i, "audit": p["audit"], "task_id": p["task_id"], "input": p["input"], "rubric": p["rubric"],
            "a": p["full"] if a_is_full else p["without"], "b": p["without"] if a_is_full else p["full"],
            "key": {"a": "full" if a_is_full else "without", "agent_removed": p["agent_removed"],
                    "verdict": p["verdict"], "judge_full": p["judge_full"],
                    "judge_without": p["judge_without"], "judge_pick": judge_pick},
        })
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--audit", nargs=4, action="append", required=True,
                    metavar=("NAME", "STORE", "RESULTS", "CONFIG"))
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    cands = [c for name, s, r, c in a.audit for c in candidates(name, Path(s), Path(r), Path(c))]
    pairs = blind(pick(cands, a.n, rng), rng)
    a.out.write_text(json.dumps(pairs, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(pairs)} pairs from {len(cands)} candidates -> {a.out}")


if __name__ == "__main__":
    main()
