"""Find the function that builds a user's team, for ``prune init``.

Reads source with ``ast`` only: nothing in the user's project is imported here.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SKIP_DIRS = {".venv", "venv", "site-packages", "tests", "node_modules", "__pycache__"}
PREFERRED_WORDS = ("graph", "build", "team", "crew")
LANGGRAPH_BUILDERS = {"StateGraph", "create_supervisor", "create_swarm", "create_react_agent"}
RUNNER_CALLS = {"run", "run_sync", "run_streamed"}
ANSWER_KEYS = ("answer", "output", "result", "response", "final")
TODO_VALUE = "TODO: a real example"


@dataclass(frozen=True)
class _Candidate:
    target: str
    rank: int  # lower is better within the same name preference
    order: int


def _call_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Call):
        f = node.func
        if isinstance(f, ast.Name):
            return f.id
        if isinstance(f, ast.Attribute):
            return f.attr
    return None


def _calls(tree: ast.AST) -> set[str]:
    return {n for n in (_call_name(x) for x in ast.walk(tree)) if n}


def _decorator_names(node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    names = set()
    for d in node.decorator_list:
        target = d.func if isinstance(d, ast.Call) else d
        if isinstance(target, ast.Name):
            names.add(target.id)
        elif isinstance(target, ast.Attribute):
            names.add(target.attr)
    return names


def _assigned_names(node: ast.stmt) -> tuple[list[str], ast.AST | None]:
    if isinstance(node, ast.Assign):
        return [t.id for t in node.targets if isinstance(t, ast.Name)], node.value
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return [node.target.id], node.value
    return [], None


def _source_files(root: Path) -> list[Path]:
    files = sorted(root.glob("*.py")) + sorted(root.glob("*/*.py"))
    out = []
    for p in files:
        rel = p.relative_to(root)
        if any(part in SKIP_DIRS or part.startswith(".") for part in rel.parts[:-1]):
            continue
        out.append(p)
    return out


def _module_path(root: Path, file: Path) -> str:
    parts = list(file.relative_to(root).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _scan_module(tree: ast.Module, framework: str) -> list[tuple[str, int]]:
    """Return (name, rank) pairs for one module."""
    found: list[tuple[str, int]] = []
    if framework == "langgraph":
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and _calls(node) & LANGGRAPH_BUILDERS:
                found.append((node.name, 0))
                continue
            names, value = _assigned_names(node)
            if not names or value is None:
                continue
            outer = _call_name(value)
            if outer == "compile":
                found.extend((n, 2) for n in names)
            elif outer == "StateGraph":
                found.extend((n, 1) for n in names)
    elif framework == "crewai":
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and "CrewBase" in _decorator_names(node):
                found.append((node.name, 0))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                returns = [r.value for r in ast.walk(node) if isinstance(r, ast.Return) and r.value is not None]
                if any(_call_name(v) == "Crew" for v in returns):
                    found.append((node.name, 1))
    elif framework == "openai_agents":
        run_args = set()
        for call in ast.walk(tree):
            if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                    and call.func.attr in RUNNER_CALLS and isinstance(call.func.value, ast.Name)
                    and call.func.value.id == "Runner"):
                first = call.args[0] if call.args else next(
                    (k.value for k in call.keywords if k.arg == "starting_agent"), None)
                if isinstance(first, ast.Name):
                    run_args.add(first.id)
        for node in tree.body:
            names, value = _assigned_names(node)
            if value is not None and _call_name(value) == "Agent":
                found.extend((n, 0 if n in run_args else 1) for n in names)
    return found


def find_targets(root: Path, framework: str) -> list[str]:
    """Candidate ``module:name`` targets for ``framework`` under ``root``, best first."""
    cands: list[_Candidate] = []
    for file in _source_files(root):
        try:
            tree = ast.parse(file.read_text(encoding="utf-8", errors="ignore"), filename=str(file))
        except (SyntaxError, ValueError, OSError):
            continue
        module = _module_path(root, file)
        if not module:
            continue
        for name, rank in _scan_module(tree, framework):
            cands.append(_Candidate(f"{module}:{name}", rank, len(cands)))

    def key(c: _Candidate) -> tuple[int, int, int]:
        name = c.target.split(":", 1)[1].lower()
        preferred = 0 if any(w in name for w in PREFERRED_WORDS) else 1
        return (c.rank, preferred, c.order) if framework == "openai_agents" else (preferred, c.rank, c.order)

    seen: set[str] = set()
    out = []
    for c in sorted(cands, key=key):
        if c.target not in seen:
            seen.add(c.target)
            out.append(c.target)
    return out


def langgraph_io_keys(target: Any) -> tuple[list[str], list[str]]:
    """Input and output state keys of a LangGraph target (a builder, a compiled graph or a factory)."""
    obj = target() if callable(target) and not hasattr(target, "get_input_jsonschema") \
        and not hasattr(target, "compile") else target
    graph = obj.compile() if hasattr(obj, "compile") and not hasattr(obj, "get_input_jsonschema") else obj
    ins = list((graph.get_input_jsonschema() or {}).get("properties", {}))
    outs = list((graph.get_output_jsonschema() or {}).get("properties", {}))
    return ins, outs


def pick_output_field(output_keys: list[str]) -> tuple[str, bool]:
    """The output key to score and whether the user should check it."""
    for k in ANSWER_KEYS:
        if k in output_keys:
            return k, False
    return (output_keys[-1] if output_keys else "answer"), True
