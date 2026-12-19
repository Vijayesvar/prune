"""Pricing table and cost math (spec section 12)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

DEFAULT_PRICING_URL = (
    "https://raw.githubusercontent.com/Vijayesvar/prune/main/"
    "packages/prune_core/prune_core/cost/pricing.yaml"
)


def user_pricing_path() -> Path:
    """Where ``prune pricing update`` stores a refreshed table."""
    base = os.environ.get("PRUNE_HOME") or str(Path.home() / ".prune")
    return Path(base) / "pricing.yaml"


@dataclass(frozen=True)
class Price:
    """USD per million input and output tokens."""

    input_per_mtok: float
    output_per_mtok: float


def _parse_table(data: dict[str, Any]) -> tuple[str, dict[str, Price]]:
    models = {
        str(k): Price(float(v["input_per_mtok"]), float(v["output_per_mtok"]))
        for k, v in (data.get("models") or {}).items()
    }
    return str(data.get("last_updated", "unknown")), models


def load_pricing_table() -> tuple[str, dict[str, Price]]:
    """Load the shipped table, or the user's refreshed copy if it is newer."""
    shipped = yaml.safe_load(resources.files("prune_core.cost").joinpath("pricing.yaml").read_text("utf-8"))
    date, table = _parse_table(shipped)
    user = user_pricing_path()
    if user.exists():
        try:
            udate, utable = _parse_table(yaml.safe_load(user.read_text("utf-8")))
            if udate >= date:
                return udate, {**table, **utable}
        except (yaml.YAMLError, KeyError, TypeError, ValueError):
            pass
    return date, table


_DATE_SUFFIX = re.compile(r"(-\d{4}-?\d{2}-?\d{2}|-\d{8}|-latest)$")


def normalise_model(name: str) -> str:
    """Strip provider prefixes and date suffixes: ``openai/gpt-4o-2024-08-06`` -> ``gpt-4o``."""
    n = name.strip().lower()
    if "/" in n:
        n = n.rsplit("/", 1)[1]
    n = _DATE_SUFFIX.sub("", n)
    return n


@dataclass
class Pricer:
    """Turns token counts into dollars. Unknown models give ``None``."""

    overrides: dict[str, Price] = field(default_factory=dict)
    table: dict[str, Price] | None = None
    last_updated: str = "unknown"

    def __post_init__(self) -> None:
        if self.table is None:
            self.last_updated, self.table = load_pricing_table()

    def price(self, model: str | None) -> Price | None:
        """Price for ``model``, trying overrides, exact name, then normalised name and prefixes."""
        if not model:
            return None
        assert self.table is not None
        for source in (self.overrides, self.table):
            if model in source:
                return source[model]
        norm = normalise_model(model)
        for source in (self.overrides, self.table):
            if norm in source:
                return source[norm]
        # Longest known prefix, e.g. "gpt-4o-mini-2024..." -> "gpt-4o-mini".
        best: Price | None = None
        best_len = 0
        for k, v in self.table.items():
            if norm.startswith(k) and len(k) > best_len:
                best, best_len = v, len(k)
        return best

    def cost(self, model: str | None, tokens_in: int, tokens_out: int) -> float | None:
        """Dollar cost of one call, or ``None`` when the model is unknown."""
        p = self.price(model)
        if p is None:
            return None
        return (tokens_in * p.input_per_mtok + tokens_out * p.output_per_mtok) / 1_000_000


def pricer_from_overrides(overrides: dict[str, Any]) -> Pricer:
    """Build a pricer from the ``pricing.overrides`` config mapping."""
    out: dict[str, Price] = {}
    for k, v in overrides.items():
        if isinstance(v, Price):
            out[k] = v
        elif isinstance(v, dict):
            out[k] = Price(float(v["input_per_mtok"]), float(v["output_per_mtok"]))
        else:
            out[k] = Price(float(v.input_per_mtok), float(v.output_per_mtok))
    return Pricer(overrides=out)


def fetch_pricing(url: str = DEFAULT_PRICING_URL, dest: Path | None = None, timeout: float = 20.0) -> Path:
    """Download the latest pricing table into the user's Prune folder."""
    import httpx

    resp = httpx.get(url, timeout=timeout, follow_redirects=True)
    resp.raise_for_status()
    data = yaml.safe_load(resp.text)
    _parse_table(data)  # validate before writing
    target = dest or user_pricing_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(resp.text, encoding="utf-8")
    return target
