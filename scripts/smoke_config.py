"""Write a smaller copy of an example's prune.yaml for the real-model smoke test.

A small open model on a CPU-only CI runner is slow, so the smoke run audits fewer
tasks with fewer repeats. It can also price a model that is not in the pricing
table (for example a local Ollama model) so cost savings and the budget cap are
exercised with realistic numbers.

Usage:
    python scripts/smoke_config.py IN.yaml OUT.yaml [--sample N] [--max-repeats N]
        [--concurrency N] [--timeout SECONDS] [--judge-model MODEL]
        [--price MODEL=INPUT_PER_MTOK,OUTPUT_PER_MTOK]

A ``--sample`` of 0 keeps every task.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import yaml


def shrink(cfg: dict[str, Any], sample: int | None, max_repeats: int | None,
           concurrency: int | None, prices: dict[str, tuple[float, float]],
           judge_model: str | None = None, timeout_s: float | None = None) -> dict[str, Any]:
    """Return ``cfg`` with a smaller sample, fewer repeats, a judge model, a run timeout and prices."""
    out = dict(cfg)
    if timeout_s:
        out["workflow"] = {**(out.get("workflow") or {}), "timeout_s": timeout_s}
    if judge_model:
        scoring = dict(out.get("scoring") or {})
        scoring["judge"] = {**(scoring.get("judge") or {}), "model": judge_model}
        out["scoring"] = scoring
    if sample:
        out["dataset"] = {**out.get("dataset", {}), "sample": sample}
    exp = dict(out.get("experiment", {}))
    if max_repeats is not None:
        exp["max_repeats"] = max_repeats
        exp["min_repeats"] = min(int(exp.get("min_repeats", 2)), max_repeats)
    if concurrency is not None:
        exp["concurrency"] = concurrency
    out["experiment"] = exp
    if prices:
        pricing = dict(out.get("pricing") or {})
        overrides = dict(pricing.get("overrides") or {})
        for model, (inp, outp) in prices.items():
            overrides[model] = {"input_per_mtok": inp, "output_per_mtok": outp}
        pricing["overrides"] = overrides
        out["pricing"] = pricing
    return out


def _price(arg: str) -> tuple[str, tuple[float, float]]:
    model, _, nums = arg.rpartition("=")
    inp, outp = (float(x) for x in nums.split(","))
    return model, (inp, outp)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("src", type=Path)
    ap.add_argument("dest", type=Path)
    ap.add_argument("--sample", type=int)
    ap.add_argument("--max-repeats", type=int)
    ap.add_argument("--concurrency", type=int)
    ap.add_argument("--timeout", type=float)
    ap.add_argument("--judge-model")
    ap.add_argument("--price", action="append", default=[], type=_price)
    ap.add_argument("--downgrade", help="also try each agent on this cheaper model (the downgrade section)")
    a = ap.parse_args()
    cfg = yaml.safe_load(a.src.read_text(encoding="utf-8"))
    new = shrink(cfg, a.sample, a.max_repeats, a.concurrency, dict(a.price), a.judge_model, a.timeout)
    if a.downgrade:
        new["downgrade"] = {"to": a.downgrade}
    a.dest.write_text(yaml.safe_dump(new, sort_keys=False), encoding="utf-8")
    print(f"wrote {a.dest}")


if __name__ == "__main__":
    main()
