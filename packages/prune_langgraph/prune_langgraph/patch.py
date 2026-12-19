"""Write a patch removing nodes from the user's graph module with libcst (spec 13)."""

from __future__ import annotations

import difflib
import importlib.util
from pathlib import Path
from typing import Any

import libcst as cst
from prune_core.config import PruneConfig
from prune_core.models import END, AuditResult, Workflow

_END_NAMES = {"END", "__end__"}


def _lit(node: cst.BaseExpression) -> str | None:
    if isinstance(node, cst.SimpleString):
        v = node.evaluated_value
        return v if isinstance(v, str) else None
    if isinstance(node, cst.Name) and node.value in ("START", "END"):
        return "__start__" if node.value == "START" else END
    return None


def _expr(name: str) -> cst.BaseExpression:
    return cst.Name("END") if name == END else cst.SimpleString(repr(name).replace("'", '"'))


def resolve(workflow: Workflow, removed: frozenset[str], node: str) -> list[str]:
    """Nodes that take a removed node's place, following chains of removed nodes."""
    out: list[str] = []
    stack = [node]
    seen: set[str] = set()
    while stack:
        n = stack.pop(0)
        if n in seen:
            continue
        seen.add(n)
        if n not in removed:
            out.append(n)
            continue
        nxt = [b for a, b in workflow.edges if a == n] or [END]
        stack.extend(nxt)
    return out


class _Rewriter(cst.CSTTransformer):
    def __init__(self, workflow: Workflow, removed: frozenset[str]) -> None:
        self.wf = workflow
        self.removed = removed
        self.changed = False

    def _call(self, stmt: cst.SimpleStatementLine) -> tuple[str, cst.Call] | None:
        if len(stmt.body) != 1 or not isinstance(stmt.body[0], cst.Expr):
            return None
        call = stmt.body[0].value
        if isinstance(call, cst.Call) and isinstance(call.func, cst.Attribute):
            return call.func.attr.value, call
        return None

    def leave_SimpleStatementLine(self, original: cst.SimpleStatementLine,
                                  updated: cst.SimpleStatementLine) -> Any:
        found = self._call(updated)
        if found is None:
            return updated
        method, call = found
        args = list(call.args)
        if not args:
            return updated
        first = _lit(args[0].value)
        if method == "add_node" and first in self.removed:
            self.changed = True
            return cst.RemoveFromParent()
        if method in ("set_entry_point", "set_finish_point") and first in self.removed:
            self.changed = True
            repl = resolve(self.wf, self.removed, first)[0]
            if repl == END:
                return cst.RemoveFromParent()
            return updated.with_changes(body=[cst.Expr(call.with_changes(
                args=[args[0].with_changes(value=_expr(repl))]))])
        if method == "add_edge" and len(args) >= 2:
            src, dst = first, _lit(args[1].value)
            if src in self.removed:
                self.changed = True
                return cst.RemoveFromParent()
            if dst in self.removed:
                self.changed = True
                lines = []
                for repl in resolve(self.wf, self.removed, dst):
                    if repl == src:
                        continue
                    lines.append(updated.with_changes(body=[cst.Expr(call.with_changes(
                        args=[args[0], args[1].with_changes(value=_expr(repl))]))]))
                return cst.FlattenSentinel(lines) if lines else cst.RemoveFromParent()
        if method == "add_conditional_edges":
            if first in self.removed:
                self.changed = True
                return cst.RemoveFromParent()
            if len(args) >= 3 and isinstance(args[2].value, cst.Dict):
                d = args[2].value
                elements = []
                for el in d.elements:
                    if isinstance(el, cst.DictElement) and _lit(el.value) in self.removed:
                        repl = resolve(self.wf, self.removed, _lit(el.value) or "")[0]
                        el = el.with_changes(value=_expr(repl))
                        self.changed = True
                    elements.append(el)
                new_args = [*args[:2], args[2].with_changes(value=d.with_changes(elements=elements)), *args[3:]]
                return updated.with_changes(body=[cst.Expr(call.with_changes(args=new_args))])
        return updated


def rewrite_source(source: str, workflow: Workflow, removed: frozenset[str]) -> str | None:
    """Rewritten module source, or ``None`` when no literal graph calls were found."""
    module = cst.parse_module(source)
    rw = _Rewriter(workflow, removed)
    new = module.visit(rw)
    return new.code if rw.changed else None


def graph_patch(cfg: PruneConfig, result: AuditResult) -> str | None:
    """Unified diff for the recommended cut, or ``None`` (the lock file is the fallback)."""
    removed = result.recommended.removed
    if not removed:
        return None
    module_name = cfg.workflow.target.split(":")[0]
    spec = importlib.util.find_spec(module_name)
    if spec is None or spec.origin is None:
        return None
    path = Path(spec.origin)
    source = path.read_text(encoding="utf-8")
    new = rewrite_source(source, result.workflow, removed)
    if new is None:
        return None
    try:
        rel = path.relative_to(cfg.base_dir)
    except ValueError:
        rel = Path(path.name)
    name = rel.as_posix()
    return "".join(difflib.unified_diff(source.splitlines(keepends=True), new.splitlines(keepends=True),
                                        fromfile=f"a/{name}", tofile=f"b/{name}"))
