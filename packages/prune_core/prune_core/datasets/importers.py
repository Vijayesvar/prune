"""Turn exported traces into tasks and tool fixtures (spec 8.1).

Supported: LangSmith datasets or run exports (JSON list), OpenTelemetry / OpenInference
JSON as exported from Arize Phoenix, and Opik dataset exports.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from prune_core.datasets import DatasetError
from prune_core.mocking import FixtureKey, args_hash
from prune_core.models import Task


@dataclass
class Imported:
    """Tasks plus tool fixtures keyed by ``(task_id, tool, hash(args))``."""

    tasks: list[Task] = field(default_factory=list)
    fixtures: dict[FixtureKey, Any] = field(default_factory=dict)


def _read(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # JSONL export.
        try:
            return [json.loads(line) for line in text.splitlines() if line.strip()]
        except json.JSONDecodeError as e:
            raise DatasetError(f"{path}: not JSON or JSONL: {e.msg}") from e


def _as_dict(v: Any) -> dict[str, Any]:
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            parsed = json.loads(v)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return {"input": v}


def _maybe_json(v: Any) -> Any:
    if isinstance(v, str):
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            return v
    return v


def _tool_args(v: Any) -> dict[str, Any]:
    v = _maybe_json(v)
    return v if isinstance(v, dict) else {"input": v}


# ------------------------------------------------------------------ LangSmith


def import_langsmith(data: Any) -> Imported:
    """LangSmith dataset examples or a list of runs (with ``child_runs``)."""
    if isinstance(data, dict):
        data = data.get("examples") or data.get("runs") or [data]
    out = Imported()
    for i, item in enumerate(data):
        tid = str(item.get("id") or f"ls{i + 1}")
        inputs = _as_dict(item.get("inputs", {}))
        outputs = item.get("outputs")
        tags = tuple(str(t) for t in (item.get("tags") or (item.get("metadata") or {}).get("tags") or []))
        is_run = "run_type" in item or "child_runs" in item
        first_agent = None
        for child in _walk_children(item):
            if child.get("run_type") == "tool":
                key = FixtureKey(tid, str(child.get("name")), args_hash(_tool_args(child.get("inputs", {}))))
                out.fixtures[key] = _unwrap_output(child.get("outputs"))
            elif first_agent is None and child.get("run_type") in ("chain", "llm") and child is not item:
                first_agent = child.get("name")
        if first_agent:
            inputs = {**inputs, "_first_agent": first_agent}
        out.tasks.append(Task(
            id=tid, input=inputs, tags=tags,
            expected=None if is_run else outputs,
            reference_output=outputs if is_run else None,
            fixtures_id=tid,
        ))
    return out


def _walk_children(run: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    stack = list(run.get("child_runs") or [])
    while stack:
        c = stack.pop(0)
        found.append(c)
        stack.extend(c.get("child_runs") or [])
    return found


def _unwrap_output(v: Any) -> Any:
    if isinstance(v, dict) and set(v) == {"output"}:
        return v["output"]
    return v


# ------------------------------------------------------------------ OpenTelemetry / OpenInference


def _attrs(span: dict[str, Any]) -> dict[str, Any]:
    a = span.get("attributes") or {}
    if isinstance(a, list):  # OTLP key/value list
        out: dict[str, Any] = {}
        for kv in a:
            val = kv.get("value", {})
            out[kv["key"]] = next(iter(val.values()), None) if isinstance(val, dict) else val
        return out
    flat: dict[str, Any] = {}

    def walk(prefix: str, v: Any) -> None:
        if isinstance(v, dict):
            for k, x in v.items():
                walk(f"{prefix}.{k}" if prefix else k, x)
        else:
            flat[prefix] = v

    walk("", a)
    return flat


def _spans(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict) and "resourceSpans" in data:
        spans = []
        for rs in data["resourceSpans"]:
            for ss in rs.get("scopeSpans", []):
                spans.extend(ss.get("spans", []))
        return spans
    if isinstance(data, dict):
        data = data.get("spans") or data.get("data") or [data]
    return list(data)


def _sid(span: dict[str, Any], *names: str) -> str | None:
    for n in names:
        v = span.get(n)
        if v is None and isinstance(span.get("context"), dict):
            v = span["context"].get(n)
        if v:
            return str(v)
    return None


def import_otel(data: Any) -> Imported:
    """Root span input becomes the task; tool spans become fixtures."""
    spans = _spans(data)
    by_trace: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for s in spans:
        by_trace[_sid(s, "trace_id", "traceId") or "trace"].append(s)
    out = Imported()
    for n, (trace_id, group) in enumerate(by_trace.items()):
        roots = [s for s in group if not _sid(s, "parent_id", "parentSpanId", "parent_span_id")]
        root = roots[0] if roots else group[0]
        ra = _attrs(root)
        tid = trace_id if trace_id != "trace" else f"otel{n + 1}"
        inputs = _as_dict(_maybe_json(ra.get("input.value", ra.get("gen_ai.prompt", {}))))
        ref = _maybe_json(ra.get("output.value"))
        first_agent = None
        for s in group:
            a = _attrs(s)
            kind = str(a.get("openinference.span.kind", a.get("gen_ai.operation.name", ""))).upper()
            if kind in ("TOOL", "EXECUTE_TOOL"):
                name = str(a.get("tool.name") or a.get("gen_ai.tool.name") or s.get("name"))
                args = _tool_args(a.get("tool.parameters", a.get("input.value", {})))
                out.fixtures[FixtureKey(tid, name, args_hash(args))] = _maybe_json(a.get("output.value"))
            elif kind in ("AGENT", "CHAIN") and s is not root and first_agent is None:
                first_agent = a.get("agent.name") or s.get("name")
        if first_agent:
            inputs = {**inputs, "_first_agent": first_agent}
        out.tasks.append(Task(id=tid, input=inputs, reference_output=ref, fixtures_id=tid))
    return out


# ------------------------------------------------------------------ Opik


def import_opik(data: Any) -> Imported:
    """Opik dataset export: items with ``input``/``expected_output`` (or ``data``)."""
    if isinstance(data, dict):
        data = data.get("items") or data.get("dataset_items") or [data]
    out = Imported()
    for i, item in enumerate(data):
        body = item.get("data", item)
        tid = str(item.get("id") or f"opik{i + 1}")
        inp = body.get("input", {k: v for k, v in body.items() if k not in ("expected_output", "id")})
        out.tasks.append(Task(id=tid, input=_as_dict(inp), expected=body.get("expected_output"),
                              tags=tuple(item.get("tags") or ())))
    return out


IMPORTERS = {"langsmith": import_langsmith, "otel": import_otel, "opik": import_opik}


def import_file(source: str, path: str | Path) -> Imported:
    """Import ``path`` with the named importer."""
    if source not in IMPORTERS:
        raise DatasetError(f"unknown source {source!r}")
    p = Path(path)
    if not p.exists():
        raise DatasetError(f"{p}: file not found")
    result = IMPORTERS[source](_read(p))
    if not result.tasks:
        raise DatasetError(f"{p}: no tasks found")
    return result
