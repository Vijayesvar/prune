"""LLM judge scorers, judge caching and calibration (spec 8.2)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from prune_core.config import JudgeConfig, ScorerConfig
from prune_core.cost import Pricer
from prune_core.models import Task

JUDGE_SYSTEM = (
    "You are a strict evaluator. Read the rubric, the task, the output and any reference. "
    'Reply with JSON only: {"score": <number from 0 to 1>, "reason": "<one sentence>"}.'
)


class JudgeCache(Protocol):
    """Where judge results are cached (the SQLite store implements this)."""

    def get_judgement(self, key: str) -> dict[str, Any] | None:
        """Cached result or ``None``."""
        ...

    def put_judgement(self, key: str, value: dict[str, Any]) -> None:
        """Store a result."""
        ...


class MemoryJudgeCache:
    """Dict-backed judge cache."""

    def __init__(self) -> None:
        self.data: dict[str, dict[str, Any]] = {}

    def get_judgement(self, key: str) -> dict[str, Any] | None:
        """Cached result or ``None``."""
        return self.data.get(key)

    def put_judgement(self, key: str, value: dict[str, Any]) -> None:
        """Store a result."""
        self.data[key] = value


Completion = Callable[[str, str, str], tuple[str, int, int]]
"""``(model, system, user) -> (text, tokens_in, tokens_out)``."""


def _openai_completion(model: str, system: str, user: str) -> tuple[str, int, int]:
    from openai import OpenAI

    resp = OpenAI().chat.completions.create(
        model=model,
        temperature=0,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        response_format={"type": "json_object"},
    )
    u = resp.usage
    return resp.choices[0].message.content or "", (u.prompt_tokens if u else 0), (u.completion_tokens if u else 0)


def _anthropic_completion(model: str, system: str, user: str) -> tuple[str, int, int]:
    import anthropic

    resp = anthropic.Anthropic().messages.create(
        model=model, max_tokens=300, temperature=0, system=system, messages=[{"role": "user", "content": user}]
    )
    text = "".join(getattr(b, "text", "") for b in resp.content)
    return text, resp.usage.input_tokens, resp.usage.output_tokens


def _litellm_completion(model: str, system: str, user: str) -> tuple[str, int, int]:
    import litellm

    resp = litellm.completion(
        model=model, temperature=0,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
    )
    u = resp.get("usage") or {}
    return resp["choices"][0]["message"]["content"], int(u.get("prompt_tokens", 0)), int(u.get("completion_tokens", 0))


def fake_completion(model: str, system: str, user: str) -> tuple[str, int, int]:
    """Deterministic judge for tests: scores fake-world outputs, else word overlap with the reference."""
    from prune_core.testing.fake_llm import score as fake_score
    from prune_core.testing.fake_llm import violation

    payload = json.loads(user.split("\n\nDATA:\n", 1)[1]) if "\n\nDATA:\n" in user else {}
    output = payload.get("output")
    rubric = payload.get("rubric", "")
    if isinstance(output, dict) and "world" in output:
        value = violation(None, output) if "violation" in rubric.lower() else fake_score(None, output)
    else:
        ref = payload.get("reference")
        ref_words = set(re.findall(r"\w+", str(ref).lower())) if ref is not None else set()
        out_words = set(re.findall(r"\w+", str(output).lower()))
        value = len(ref_words & out_words) / len(ref_words) if ref_words else 0.5
    return json.dumps({"score": round(value, 4), "reason": "fake judge"}), len(user) // 4, 20


PROVIDERS: dict[str, Completion] = {
    "openai": _openai_completion,
    "anthropic": _anthropic_completion,
    "litellm": _litellm_completion,
    "fake": fake_completion,
}


def parse_judgement(text: str) -> dict[str, Any]:
    """Parse ``{"score":..,"reason":..}`` from model text. Raises ``ValueError``."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError("no JSON object in judge reply")
    data = json.loads(match.group(0))
    s = float(data["score"])
    if not 0.0 <= s <= 1.0:
        raise ValueError(f"score {s} outside 0..1")
    return {"score": s, "reason": str(data.get("reason", ""))}


@dataclass
class JudgeClient:
    """Calls the judge model with caching, retries and separate spend tracking."""

    config: JudgeConfig
    cache: JudgeCache = field(default_factory=MemoryJudgeCache)
    pricer: Pricer | None = None
    completion: Completion | None = None
    spend_usd: float = 0.0
    calls: int = 0
    decisions: list[dict[str, Any]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        if self.completion is None:
            provider = "fake" if os.environ.get("PRUNE_FAKE_JUDGE") else self.config.provider
            self.completion = PROVIDERS[provider]

    def judge(self, rubric: str, task: Task, output: Any, reference: Any = None,
              mode: str = "rubric") -> dict[str, Any]:
        """Return ``{"score", "reason"}``; cached by hash of all inputs."""
        payload = {
            "mode": mode,
            "rubric": rubric,
            "task": task.input,
            "output": output,
            "reference": reference,
        }
        key = hashlib.sha256(
            json.dumps([self.config.model, payload], sort_keys=True, default=str).encode()
        ).hexdigest()
        cached = self.cache.get_judgement(key)
        if cached is not None:
            result = cached
        else:
            user = (
                f"RUBRIC:\n{rubric}\n\nScore the OUTPUT for the TASK."
                + (" Compare it with the REFERENCE: 1 means as good or better." if reference is not None else "")
                + "\n\nDATA:\n" + json.dumps(payload, default=str)
            )
            assert self.completion is not None
            last_err: Exception | None = None
            result = {}
            for _ in range(max(1, self.config.max_retries)):
                text, tin, tout = self.completion(self.config.model, JUDGE_SYSTEM, user)
                with self._lock:
                    self.calls += 1
                    if self.pricer is not None:
                        self.spend_usd += self.pricer.cost(self.config.model, tin, tout) or 0.0
                try:
                    result = parse_judgement(text)
                    break
                except (ValueError, KeyError, json.JSONDecodeError) as e:
                    last_err = e
            else:
                raise RuntimeError(f"judge returned bad JSON {self.config.max_retries} times: {last_err}")
            self.cache.put_judgement(key, result)
        with self._lock:
            self.decisions.append({"task_id": task.id, "output": output, "reference": reference, **result})
        return result


class LLMJudgeScorer:
    """Scores with a rubric file and a judge model."""

    def __init__(self, cfg: ScorerConfig, judge: JudgeClient, base_dir: Path | None = None) -> None:
        self.cfg = cfg
        self.name = cfg.name
        self.judge = judge
        opts = cfg.options()
        rubric = opts.get("rubric")
        text = opts.get("rubric_text")
        if text is None and rubric:
            p = Path(str(rubric))
            if not p.is_absolute() and base_dir is not None:
                p = base_dir / p
            text = p.read_text(encoding="utf-8") if p.exists() else str(rubric)
        self.rubric = str(text or "Score 1 if the output fully and correctly completes the task, else lower.")

    def score(self, task: Task, output: Any) -> float:
        """Ask the judge."""
        from prune_core.scoring import get_field

        value = get_field(output, self.cfg.field) if self.cfg.field else output
        return float(self.judge.judge(self.rubric, task, value, task.expected)["score"])


class ReferenceSimilarityScorer(LLMJudgeScorer):
    """For replayed traces: is the output as good as the recorded original?"""

    def score(self, task: Task, output: Any) -> float:
        """Compare with ``task.reference_output`` (or ``expected``)."""
        from prune_core.scoring import get_field

        ref = task.reference_output if task.reference_output is not None else task.expected
        value = get_field(output, self.cfg.field) if self.cfg.field else output
        return float(self.judge.judge(self.rubric, task, value, ref, mode="reference")["score"])


@dataclass
class CalibrationResult:
    """Outcome of ``prune calibrate``."""

    agreed: int
    total: int

    @property
    def rate(self) -> float:
        """Agreement rate 0..1."""
        return self.agreed / self.total if self.total else 0.0


def save_calibration(path: Path, result: CalibrationResult) -> None:
    """Persist calibration so the report can show the agreement rate."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"agreed": result.agreed, "total": result.total, "rate": result.rate}))


def load_calibration(path: Path) -> float | None:
    """Agreement rate recorded by ``prune calibrate``, if any."""
    if not path.exists():
        return None
    try:
        return float(json.loads(path.read_text())["rate"])
    except (ValueError, KeyError, json.JSONDecodeError):
        return None
