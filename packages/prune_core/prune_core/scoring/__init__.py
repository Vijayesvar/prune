"""Scorers and constraint metrics (spec 8.2, 8.3). Every scorer returns 0..1 per trial."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable
from typing import Any, Protocol

from prune_core.config import ScorerConfig
from prune_core.models import Task


class Scorer(Protocol):
    """Turns a task and an output into a score from 0 to 1."""

    name: str

    def score(self, task: Task, output: Any) -> float:
        """Score one output."""
        ...


def get_field(value: Any, field: str | None) -> Any:
    """Read a dotted field from a dict/object; the value itself when ``field`` is None."""
    if field is None:
        return value
    cur = value
    for part in field.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit():
            idx = int(part)
            cur = cur[idx] if idx < len(cur) else None
        else:
            cur = getattr(cur, part, None)
        if cur is None:
            return None
    return cur


def _as_text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    return json.dumps(v, sort_keys=True, default=str)


def _expected(task: Task, field: str | None) -> Any:
    exp = task.expected
    if isinstance(exp, dict) and field is not None and field.split(".")[0] in exp:
        return get_field(exp, field)
    return exp


class _Base:
    def __init__(self, cfg: ScorerConfig) -> None:
        self.cfg = cfg
        self.name = cfg.name
        self.opts = cfg.options()
        self.case_sensitive = bool(self.opts.get("case_sensitive", False))

    def _norm(self, s: str) -> str:
        s = s.strip()
        return s if self.case_sensitive else s.lower()


class ExactScorer(_Base):
    """1 when the output field equals the expected value."""

    def score(self, task: Task, output: Any) -> float:
        """Exact match (whitespace-trimmed, case-insensitive unless set)."""
        got, exp = get_field(output, self.cfg.field), _expected(task, self.cfg.field)
        if exp is None:
            return 0.0
        if isinstance(got, str) or isinstance(exp, str):
            return float(self._norm(_as_text(got)) == self._norm(_as_text(exp)))
        return float(got == exp)


class ContainsScorer(_Base):
    """1 when the output contains the expected text (or all items of an expected list)."""

    def score(self, task: Task, output: Any) -> float:
        """Substring match; a list of expected strings gives the fraction found."""
        got = self._norm(_as_text(get_field(output, self.cfg.field)))
        exp = self.opts.get("value", _expected(task, self.cfg.field))
        if exp is None:
            return 0.0
        items = exp if isinstance(exp, list) else [exp]
        if not items:
            return 1.0
        return sum(self._norm(_as_text(i)) in got for i in items) / len(items)


class RegexScorer(_Base):
    """1 when the output matches ``pattern`` (or the expected value as a pattern)."""

    def score(self, task: Task, output: Any) -> float:
        """Regex search."""
        pattern = self.opts.get("pattern") or _as_text(_expected(task, self.cfg.field))
        flags = 0 if self.case_sensitive else re.IGNORECASE
        return float(re.search(pattern, _as_text(get_field(output, self.cfg.field)), flags) is not None)


class JsonMatchScorer(_Base):
    """Fraction of listed fields that match; other fields are ignored."""

    def score(self, task: Task, output: Any) -> float:
        """Compare ``fields`` (or ``field``) of output and expected."""
        fields: list[str] = list(self.opts.get("fields") or ([self.cfg.field] if self.cfg.field else []))
        out = output
        if isinstance(out, str):
            try:
                out = json.loads(out)
            except json.JSONDecodeError:
                return 0.0
        exp = task.expected
        if not fields:
            if isinstance(exp, dict):
                fields = list(exp)
            else:
                return float(out == exp)
        if not isinstance(exp, dict):
            exp = {fields[0]: exp}
        hits = 0
        for f in fields:
            g, e = get_field(out, f), get_field(exp, f)
            if isinstance(g, str) and isinstance(e, str):
                hits += self._norm(g) == self._norm(e)
            else:
                hits += g == e
        return hits / len(fields)


class NumericScorer(_Base):
    """1 when the number is within ``tolerance`` (absolute) or ``rel_tolerance``."""

    def score(self, task: Task, output: Any) -> float:
        """Numeric closeness."""
        got, exp = get_field(output, self.cfg.field), _expected(task, self.cfg.field)
        try:
            g = float(re.findall(r"-?\d+(?:\.\d+)?", got)[0]) if isinstance(got, str) else float(got)
            e = float(exp)
        except (TypeError, ValueError, IndexError):
            return 0.0
        tol = float(self.opts.get("tolerance", 0.0))
        rel = float(self.opts.get("rel_tolerance", 0.0))
        return float(math.isclose(g, e, abs_tol=tol, rel_tol=rel) or g == e)


class PythonScorer(_Base):
    """Calls ``def score(task, output) -> float`` from an import path."""

    def __init__(self, cfg: ScorerConfig) -> None:
        super().__init__(cfg)
        from prune_core.adapters import load_target

        path = self.opts.get("path") or self.opts.get("function")
        if not path:
            raise ValueError(f"scorer {cfg.name}: python scorers need 'path: module:function'")
        self.fn: Callable[[Task, Any], float] = load_target(str(path))

    def score(self, task: Task, output: Any) -> float:
        """Call the user's function and clamp to 0..1."""
        value = get_field(output, self.cfg.field) if self.cfg.field else output
        return max(0.0, min(1.0, float(self.fn(task, value))))


def build_scorer(cfg: ScorerConfig, judge: Any = None, base_dir: Any = None) -> Scorer:
    """Create a scorer from config. ``judge`` is a :class:`JudgeClient` for LLM scorers."""
    simple: dict[str, type[_Base]] = {
        "exact": ExactScorer,
        "contains": ContainsScorer,
        "regex": RegexScorer,
        "json_match": JsonMatchScorer,
        "numeric": NumericScorer,
        "python": PythonScorer,
    }
    if cfg.type in simple:
        return simple[cfg.type](cfg)  # type: ignore[return-value]
    from prune_core.scoring.judge import LLMJudgeScorer, ReferenceSimilarityScorer

    if judge is None:
        raise ValueError(f"scorer {cfg.name}: {cfg.type} needs a judge model")
    if cfg.type == "llm_judge":
        return LLMJudgeScorer(cfg, judge, base_dir)
    return ReferenceSimilarityScorer(cfg, judge, base_dir)
