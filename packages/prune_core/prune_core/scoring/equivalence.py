"""No-label scoring: does an output say the same thing as the full team's own output?

The full team's output on a task is the reference, so no expected answer is needed. Two outputs
are compared in this order, and the first rule that applies decides:

1. Exact match after normalising whitespace, case and key order.
2. Field-by-field comparison when both outputs are JSON (or dicts and lists), with numbers equal
   within ``numeric_tolerance``.
3. A judge model asked one narrow question: would a user acting on one output do the same thing
   as a user acting on the other? It answers ``same``, ``different`` or ``unsure``; ``unsure``
   counts as different, the cautious side for a cut.

The judge never sees which agents ran: agent names and run metadata are removed from both outputs
first, and the order of the two outputs is shuffled on every call so a preference for the first
or second one cancels out.

This can only show that removing an agent changes nothing. It cannot show that answers get better,
and it cannot tell whether the full team was right in the first place.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import threading
from dataclasses import dataclass, field
from typing import Any

from prune_core.config import EquivalenceConfig, JudgeConfig
from prune_core.cost import Pricer
from prune_core.scoring import get_field
from prune_core.scoring.judge import PROVIDERS, Completion, JudgeCache, MemoryJudgeCache

RUN_METADATA_KEYS = frozenset({
    "ran", "agents", "agent", "agent_id", "agent_name", "sender", "handoffs", "route", "routed_to",
    "run_id", "trace_id", "span_id", "metadata", "usage", "timestamp", "latency_ms", "downgraded",
})
"""Keys that describe how a run went rather than what it answered; never shown to the judge."""

EQUIVALENCE_SYSTEM = (
    "You compare two outputs that a system gave for the same request. Ignore wording, order and "
    "style. Decide only whether a user acting on OUTPUT 1 would do the same thing as a user "
    "acting on OUTPUT 2. "
    'Reply with JSON only: {"verdict": "same" | "different" | "unsure", "reason": "<one sentence>"}.'
)

LIMITS = ("Equivalence scoring only shows whether removing an agent changes the team's answers. It "
          "cannot show that answers get better, and it cannot tell whether the full team was right.")


@dataclass(frozen=True)
class Equivalence:
    """Whether two outputs say the same thing, and which rule decided."""

    same: bool
    rule: str
    """``exact``, ``structured``, ``judge`` or ``no_judge`` (a difference with the judge off)."""
    reason: str = ""


def _parse(value: Any) -> Any:
    if isinstance(value, str):
        text = value.strip()
        if text[:1] in "{[":
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return value
    return value


def drop_fields(value: Any, ignore: frozenset[str] | set[str]) -> Any:
    """``value`` with every dict key in ``ignore`` removed, at any depth."""
    if isinstance(value, dict):
        return {k: drop_fields(v, ignore) for k, v in value.items() if str(k) not in ignore}
    if isinstance(value, (list, tuple)):
        return [drop_fields(v, ignore) for v in value]
    return value


def normalise(value: Any) -> Any:
    """Whitespace collapsed, case folded and keys sorted, so trivial differences disappear."""
    value = _parse(value)
    if isinstance(value, str):
        return " ".join(value.split()).casefold()
    if isinstance(value, dict):
        return {str(k).casefold(): normalise(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [normalise(v) for v in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _structured(value: Any) -> bool:
    return isinstance(value, (dict, list))


def structured_equal(a: Any, b: Any, tolerance: float = 0.0) -> bool:
    """Field-by-field equality of normalised values, numbers within ``tolerance``."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(float(a), float(b), rel_tol=0.0, abs_tol=tolerance) or a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(structured_equal(a[k], b[k], tolerance) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(structured_equal(x, y, tolerance) for x, y in zip(a, b, strict=True))
    return bool(a == b)


def strip_agents(value: Any, agent_names: list[str], ignore: frozenset[str] | set[str] = frozenset()) -> Any:
    """``value`` with run metadata keys removed and every agent name replaced by ``an agent``."""
    value = drop_fields(_parse(value), set(RUN_METADATA_KEYS) | set(ignore))
    names = sorted({n for n in agent_names if n}, key=len, reverse=True)
    if not names:
        return value
    pattern = re.compile(r"(?<![\w])(" + "|".join(re.escape(n) for n in names) + r")(?![\w])", re.IGNORECASE)

    def scrub(v: Any) -> Any:
        if isinstance(v, str):
            return pattern.sub("an agent", v)
        if isinstance(v, dict):
            return {pattern.sub("an agent", str(k)): scrub(x) for k, x in v.items()}
        if isinstance(v, list):
            return [scrub(x) for x in v]
        return v

    return scrub(value)


def fake_equivalence_completion(model: str, system: str, user: str) -> tuple[str, int, int]:
    """Deterministic judge for tests: ``same`` when the two outputs are equal once normalised."""
    payload = json.loads(user.split("\n\nDATA:\n", 1)[1])
    same = normalise(payload["output_1"]) == normalise(payload["output_2"])
    reply = {"verdict": "same" if same else "different", "reason": "fake equivalence judge"}
    return json.dumps(reply), len(user) // 4, 15


def parse_verdict(text: str) -> tuple[str, str]:
    """``(verdict, reason)`` from the judge's reply. Raises ``ValueError``."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError("no JSON object in judge reply")
    data = json.loads(match.group(0))
    verdict = str(data.get("verdict", "")).strip().lower()
    if verdict not in ("same", "different", "unsure"):
        raise ValueError(f"verdict {verdict!r} is not same, different or unsure")
    return verdict, str(data.get("reason", ""))


@dataclass
class EquivalenceJudge:
    """Asks a judge model whether two outputs would lead a user to do the same thing."""

    config: JudgeConfig
    cache: JudgeCache = field(default_factory=MemoryJudgeCache)
    pricer: Pricer | None = None
    completion: Completion | None = None
    seed: int = 0
    spend_usd: float = 0.0
    calls: int = 0
    prompts: list[str] = field(default_factory=list)
    """Every prompt sent, kept so tests can check what the judge saw."""
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        if self.completion is None:
            fake = os.environ.get("PRUNE_FAKE_JUDGE") or self.config.provider == "fake"
            self.completion = fake_equivalence_completion if fake else PROVIDERS[self.config.provider]

    def compare(self, request: Any, a: Any, b: Any) -> tuple[str, str]:
        """``(same|different|unsure, reason)``; cached regardless of the order of ``a`` and ``b``."""
        pair = sorted(json.dumps(x, sort_keys=True, default=str) for x in (a, b))
        key = hashlib.sha256(
            json.dumps(["equivalence", self.config.model, request, pair], sort_keys=True, default=str).encode()
        ).hexdigest()
        cached = self.cache.get_judgement(key)
        if cached is not None:
            return str(cached["verdict"]), str(cached.get("reason", ""))
        flip = random.Random(f"{self.seed}|{key}").random() < 0.5
        first, second = (b, a) if flip else (a, b)
        payload = {"request": request, "output_1": first, "output_2": second}
        user = ("Would a user acting on OUTPUT 1 do the same thing as a user acting on OUTPUT 2?"
                "\n\nDATA:\n" + json.dumps(payload, default=str))
        assert self.completion is not None
        last: Exception | None = None
        for _ in range(max(1, self.config.max_retries)):
            text, tin, tout = self.completion(self.config.model, EQUIVALENCE_SYSTEM, user)
            with self._lock:
                self.calls += 1
                self.prompts.append(EQUIVALENCE_SYSTEM + "\n" + user)
                if self.pricer is not None:
                    self.spend_usd += self.pricer.cost(self.config.model, tin, tout) or 0.0
            try:
                verdict, reason = parse_verdict(text)
                break
            except (ValueError, json.JSONDecodeError) as e:
                last = e
        else:
            raise RuntimeError(f"equivalence judge returned bad JSON {self.config.max_retries} times: {last}")
        self.cache.put_judgement(key, {"verdict": verdict, "reason": reason})
        return verdict, reason


@dataclass
class EquivalenceScorer:
    """Scores an output 1 when it says the same thing as the reference output, else 0."""

    config: EquivalenceConfig
    agent_names: list[str] = field(default_factory=list)
    judge: EquivalenceJudge | None = None

    def compare(self, reference: Any, output: Any, request: Any = None) -> Equivalence:
        """Apply the rules in order; the first that applies decides."""
        ignore = set(self.config.ignore_fields)
        ref = drop_fields(_parse(get_field(reference, self.config.field)), ignore)
        out = drop_fields(_parse(get_field(output, self.config.field)), ignore)
        nr, no = normalise(ref), normalise(out)
        if nr == no:
            return Equivalence(True, "exact")
        if _structured(nr) and _structured(no):
            same = structured_equal(nr, no, self.config.numeric_tolerance)
            return Equivalence(same, "structured")
        if self.judge is None or not self.config.judge:
            return Equivalence(False, "no_judge", "outputs differ and the judge is off")
        clean_request = strip_agents(request, self.agent_names, ignore) if request is not None else None
        verdict, reason = self.judge.compare(
            clean_request, strip_agents(ref, self.agent_names, ignore), strip_agents(out, self.agent_names, ignore)
        )
        return Equivalence(verdict == "same", "judge", f"{verdict}: {reason}" if reason else verdict)

    def score(self, reference: Any, output: Any, request: Any = None) -> float:
        """1.0 when equivalent, else 0.0."""
        return 1.0 if self.compare(reference, output, request).same else 0.0
