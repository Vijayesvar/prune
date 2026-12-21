"""Report writers: Markdown, self-contained HTML, results.json and the lock file (spec 13)."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from jinja2 import Environment, PackageLoader, select_autoescape

from prune_core.models import AgentFinding, AuditResult, DowngradeVerdict, Interval, Verdict
from prune_core.stats import holdout_needed

VERDICT_LABEL = {
    Verdict.IMPROVES: "improves when removed",
    Verdict.SAFE_TO_CUT: "safe to cut",
    Verdict.KEEP: "keep",
    Verdict.INSUFFICIENT: "insufficient evidence",
    Verdict.NOT_REMOVABLE: "not removable",
    Verdict.NEVER_RAN: "never ran",
}


DOWNGRADE_LABELS = {
    DowngradeVerdict.SAFE: "safe to downgrade",
    DowngradeVerdict.KEEP: "keep current model",
    DowngradeVerdict.INSUFFICIENT: "not enough evidence",
    DowngradeVerdict.NOT_APPLIED: "could not switch",
    DowngradeVerdict.NOT_CHEAPER: "not cheaper",
}


def fmt_ci(ci: Interval | None, pct: bool = False, digits: int = 3) -> str:
    """``+0.012 [-0.004, +0.030]`` or ``-31.2% [-35.0%, -27.1%]``."""
    if ci is None:
        return "n/a"
    if pct:
        return f"{ci.point:+.1f}% [{ci.low:+.1f}%, {ci.high:+.1f}%]"
    return f"{ci.point:+.{digits}f} [{ci.low:+.{digits}f}, {ci.high:+.{digits}f}]"


def saving_of(f: AgentFinding) -> float | None:
    """Cost saving in percent (tokens when cost is unknown)."""
    ci = f.cost_delta if f.cost_delta is not None else f.token_delta
    return -ci.point if ci is not None else None


def saved_per_1k(result: AuditResult, saving_pct: float | None) -> float | None:
    """Dollars saved per 1,000 tasks at the baseline cost, or ``None`` when cost is unknown."""
    if saving_pct is None or not result.baseline.cost_known:
        return None
    return result.baseline.cost_per_task * saving_pct / 100 * 1000


def payback_tasks(result: AuditResult, saving_pct: float | None) -> float | None:
    """Tasks the slimmer team must run before the audit has paid for itself."""
    per_task = (saved_per_1k(result, saving_pct) or 0.0) / 1000
    return result.spend_usd / per_task if per_task > 0 else None


def fmt_tasks(n: float | None) -> str:
    """``~1,200 tasks``, or ``n/a``."""
    if n is None:
        return "n/a"
    rounded = int(float(f"{n:.2g}")) if n >= 100 else max(1, round(n))
    return f"~{rounded:,} tasks"


def _short(value: Any, limit: int = 160) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _env() -> Environment:
    env = Environment(
        loader=PackageLoader("prune_core.report", "templates"),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["ci"] = fmt_ci
    env.filters["short"] = _short
    env.filters["pct"] = lambda v: "n/a" if v is None else f"{v:.1f}%"
    env.filters["usd"] = lambda v: f"${v:,.4f}" if v < 1 else f"${v:,.2f}"
    env.filters["verdict"] = lambda v: VERDICT_LABEL.get(Verdict(v), str(v))
    env.filters["saving"] = saving_of
    env.filters["tasks"] = fmt_tasks
    return env


def context(result: AuditResult, branding: dict[str, Any] | None = None) -> dict[str, Any]:
    """Template variables shared by the Markdown and HTML reports."""
    rec = result.recommended
    agents = result.workflow.agent_ids
    kept = [a for a in agents if a not in rec.removed]
    cost_saving = rec.cost_saving_pct if result.baseline.cost_known else rec.token_saving_pct
    q = rec.quality_delta.point if rec.quality_delta else 0.0
    if rec.removed:
        what = "cost" if result.baseline.cost_known else "token use"
        change = (f"cuts {what} by about {cost_saving:.0f}%" if cost_saving >= 0
                  else f"raises {what} by about {-cost_saving:.0f}%")
        qd = rec.quality_delta
        if qd is not None and qd.low > 0:
            quality = f"improves quality by {q:+.3f} (interval {qd.low:+.3f} to {qd.high:+.3f})"
        else:
            quality = (f"with a quality change of {q:+.3f} (within the "
                       f"±{result.settings.get('equivalence_margin', 0):.2f} margin)")
        summary = (f"Removing {', '.join(sorted(rec.removed))} from the {len(agents)}-agent team {change} "
                   f"{'and ' if quality.startswith('improves') else ''}{quality}, and every constraint holds.")
        if not rec.validated:
            summary += " The combined cut has not passed final validation yet."
    else:
        summary = (
            f"No agent in the {len(agents)}-agent team can be removed without hurting results "
            "or breaking a constraint, given the evidence collected."
        )
    never_ran = [f.agent_id for f in result.findings if f.verdict is Verdict.NEVER_RAN]
    if never_ran and not result.baseline_failed:
        one = len(never_ran) == 1
        summary += (f" {', '.join(never_ran)} never ran in the baseline: {'it costs' if one else 'they cost'} "
                    f"nothing today, so Prune did not test removing {'it' if one else 'them'}. "
                    "Check the team routes work to {}.".format("it" if one else "them"))
    safe_dg = [d for d in result.downgrades if d.verdict is DowngradeVerdict.SAFE]
    if safe_dg and not result.baseline_failed:
        parts = []
        for d in safe_dg:
            pct = -d.cost_delta.point if d.cost_delta is not None else None
            parts.append(f"{d.agent_id} on {d.to_model}" + (f" (about {pct:.0f}% cheaper per task)"
                                                           if pct is not None and pct > 0 else ""))
        summary += (" On a cheaper model, tested one agent at a time, no measurable quality is lost for "
                    + "; ".join(parts) + ".")
    if result.stopped_by_budget:
        summary += " The audit stopped at its budget, so some verdicts are incomplete."
    if result.baseline_failed:
        summary = ("The audit stopped after the baseline: the full team's runs failed or could not be "
                   "scored, so no agent was tested. See the warnings for the reason.")
    share = result.baseline.cost_share
    max_share = max(share.values(), default=0.0) or 1.0
    return {
        "r": result,
        "summary": summary,
        "cost_saving": cost_saving,
        "quality_change": q,
        "quality_base": result.baseline.quality_mean,
        "quality_after": result.baseline.quality_mean + q,
        "never_ran": [f for f in result.findings if f.verdict is Verdict.NEVER_RAN],
        "downgrades": result.downgrades,
        "dg_label": DOWNGRADE_LABELS,
        "per_1k": lambda pct: saved_per_1k(result, pct),
        "payback": payback_tasks(result, cost_saving if rec.removed else None),
        "n_removed": len(rec.removed),
        "kept": kept,
        "share": share,
        "max_share": max_share,
        "unit": "cost" if result.baseline.cost_known else "tokens",
        "generated": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "brand": branding or {},
        "Verdict": Verdict,
        "accuracy_lines": accuracy_lines(result),
    }


def _any_safe(result: AuditResult) -> bool:
    return any(f.verdict.is_cuttable for f in result.findings)


LIMITS_NOTE = ("Prune only tests the tasks you gave it. Agents that matter for other kinds of request "
               "may still be needed.")


def evidence_line(n_tasks: int, drop: float | None, margin: float) -> str | None:
    """'With N tasks, Prune can rule out a drop of about X points, not Y.'"""
    if drop is None:
        return None
    pts, want = drop * 100, margin * 100
    if drop > margin:
        return (f"With {n_tasks} tasks, Prune can rule out a drop of about {pts:.0f} points, not {want:g}: "
                f"expect 'not enough evidence' where the effect is near zero. More tasks narrow this.")
    return (f"With {n_tasks} tasks, Prune can rule out a drop of about {pts:.1f} points, inside your "
            f"{want:g}-point margin.")


def final_check_line(n_total: int, n_holdout: int, needed: int, margin: float) -> str:
    """Which final check runs, and why."""
    pts = f"{margin * 100:g}-point margin"
    if n_holdout:
        return f"Final check: {n_holdout} held-out tasks (needs at least {needed} for a {pts})."
    return (f"Final check: on the search tasks with more runs. Held-out tasks need about {needed} tasks "
            f"for a {pts}; you have {n_total}.")


def accuracy_lines(result: AuditResult) -> list[str]:
    """How much evidence the audit had and what its verdicts can claim."""
    a = result.accuracy
    if a is None:
        return [LIMITS_NOTE]
    lines = []
    split = (f"{a.n_search_tasks} tasks for the search and {a.n_holdout_tasks} held out for the final check"
             if a.n_holdout_tasks else
             f"{a.n_search_tasks} tasks, none held out, so the final check reran the search tasks with more runs")
    lines.append(f"Tasks: {split}. Each verdict needs at least {a.min_tasks} tasks.")
    if a.agents_tested:
        lines.append(f"{a.agents_tested} agent{'s' if a.agents_tested != 1 else ''} tested; each verdict uses a "
                     f"{a.per_agent_confidence:.1%} range so the audit as a whole is {a.confidence:.0%}. "
                     f"Margin: a drop of up to {a.margin * 100:g} points counts as no change.")
    ev = evidence_line(a.n_search_tasks, a.detectable_drop, a.margin)
    if ev:
        lines.append(ev)
    if a.detectable_drop is not None and a.detectable_drop > a.margin and not _any_safe(result):
        need2 = holdout_needed(0.02, a.confidence)
        need5 = holdout_needed(0.05, a.confidence)
        lines.append(f"Nothing was called safe to cut. For a 2-point margin Prune needs about {need2} tasks; "
                     f"for 5 points, about {need5}.")
    lines.extend(savings_lines(result))
    lines.append(LIMITS_NOTE)
    return lines


def savings_lines(result: AuditResult) -> list[str]:
    """Runs the audit did not need, and why."""
    if not result.runs_saved:
        return []
    lines = [f"{result.runs_saved} runs saved."]
    early = [f"{f.agent_id} after {f.stopped_early_after} tasks" for f in result.findings
             if f.stopped_early_after is not None]
    if early:
        lines.append("Stopped early because the agent clearly matters: " + ", ".join(early)
                     + ". Testing only stops early toward keep, never toward safe to cut.")
    for f in result.findings:
        if f.unchanged_tasks:
            lines.append(f"{f.agent_id}: {f.unchanged_tasks} tasks counted as unchanged without running, because "
                         "it never ran on them in the full team (checked on 3 tasks first).")
    return lines


def render_markdown(result: AuditResult) -> str:
    """The Markdown report."""
    return _env().get_template("report.md.j2").render(**context(result))


def render_html(result: AuditResult, branding: dict[str, Any] | None = None) -> str:
    """The self-contained HTML report (no external assets)."""
    return _env().get_template("report.html.j2").render(**context(result, branding))


def results_json(result: AuditResult) -> str:
    """``results.json`` text."""
    return result.model_dump_json(indent=2)


def load_results(path: str | Path) -> AuditResult:
    """Read a ``results.json`` file."""
    return AuditResult.model_validate_json(Path(path).read_text(encoding="utf-8"))


def results_schema() -> dict[str, Any]:
    """JSON Schema of ``results.json`` (published as ``schemas/results.v1.json``)."""
    schema = AuditResult.model_json_schema(mode="serialization")
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = "https://raw.githubusercontent.com/Vijayesvar/prune/main/schemas/results.v1.json"
    return schema


def lock_data(result: AuditResult) -> dict[str, Any]:
    """Contents of ``prune.lock.yaml``."""
    return {
        "version": 1,
        "workflow": result.workflow.name,
        "excluded_agents": sorted(result.recommended.removed),
        "validated": result.recommended.validated,
        "config_hash": result.config_hash,
        "generated_by": f"prune {result.prune_version}",
    }


def write_lock(result: AuditResult, out_dir: Path) -> Path:
    """Write ``prune.lock.yaml``, which the user's factory reads."""
    p = out_dir / "prune.lock.yaml"
    header = "# Written by Prune. Your factory can read excluded_agents to build the slimmer team.\n"
    p.write_text(header + yaml.safe_dump(lock_data(result), sort_keys=False), encoding="utf-8")
    return p


def hash_examples(result: AuditResult) -> AuditResult:
    """Replace task inputs and outputs with hashes (what ``prune push`` sends by default)."""

    def h(v: Any) -> str | None:
        if v is None:
            return None
        return "sha256:" + hashlib.sha256(json.dumps(v, sort_keys=True, default=str).encode()).hexdigest()[:16]

    findings = []
    for f in result.findings:
        worst = [w.model_copy(update={"input": h(w.input), "baseline_output": h(w.baseline_output),
                                      "variant_output": h(w.variant_output)}) for w in f.worst_tasks]
        findings.append(f.model_copy(update={"worst_tasks": worst}))
    return result.model_copy(update={"findings": findings})


def write_outputs(result: AuditResult, out_dir: Path, formats: list[str] | None = None,
                  extra_files: dict[str, str] | None = None) -> dict[str, Path]:
    """Write every requested report format plus the lock file; returns paths by name."""
    formats = formats or ["md", "html", "json"]
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    if "json" in formats:
        paths["json"] = out_dir / "results.json"
        paths["json"].write_text(results_json(result), encoding="utf-8")
    if "md" in formats:
        paths["md"] = out_dir / "report.md"
        paths["md"].write_text(render_markdown(result), encoding="utf-8")
    if "html" in formats:
        paths["html"] = out_dir / "report.html"
        paths["html"].write_text(render_html(result), encoding="utf-8")
    paths["lock"] = write_lock(result, out_dir)
    for name, text in (extra_files or {}).items():
        p = out_dir / name
        p.write_text(text, encoding="utf-8")
        paths[name] = p
    return paths


def diff_results(old: AuditResult, new: AuditResult) -> dict[str, Any]:
    """Agent-by-agent comparison of two audits."""
    agents = list(dict.fromkeys([*old.workflow.agent_ids, *new.workflow.agent_ids]))
    rows = []
    for a in agents:
        fo = next((f for f in old.findings if f.agent_id == a), None)
        fn = next((f for f in new.findings if f.agent_id == a), None)
        rows.append({
            "agent": a,
            "status": "added" if fo is None else "removed" if fn is None else "same",
            "old_verdict": fo.verdict.value if fo else None,
            "new_verdict": fn.verdict.value if fn else None,
            "verdict_changed": (fo.verdict if fo else None) != (fn.verdict if fn else None),
            "old_share": fo.cost_share if fo else None,
            "new_share": fn.cost_share if fn else None,
            "old_quality_delta": fo.quality_delta.point if fo and fo.quality_delta else None,
            "new_quality_delta": fn.quality_delta.point if fn and fn.quality_delta else None,
        })
    ob, nb = old.baseline, new.baseline
    cost_change = ((nb.cost_per_task / ob.cost_per_task - 1) * 100) if ob.cost_per_task > 0 else None
    token_change = ((nb.tokens_per_task / ob.tokens_per_task - 1) * 100) if ob.tokens_per_task > 0 else None
    return {
        "agents": rows,
        "baseline": {
            "quality_old": ob.quality_mean, "quality_new": nb.quality_mean,
            "quality_change": nb.quality_mean - ob.quality_mean,
            "cost_per_task_old": ob.cost_per_task, "cost_per_task_new": nb.cost_per_task,
            "cost_change_pct": cost_change, "token_change_pct": token_change,
        },
        "recommended_old": sorted(old.recommended.removed),
        "recommended_new": sorted(new.recommended.removed),
    }


def render_diff_markdown(d: dict[str, Any]) -> str:
    """Markdown table for ``prune diff``."""
    b = d["baseline"]
    lines = ["## Prune audit diff", ""]
    cc = b["cost_change_pct"]
    lines.append(f"- Baseline quality: {b['quality_old']:.3f} → {b['quality_new']:.3f} ({b['quality_change']:+.3f})")
    lines.append(f"- Baseline cost per task: {b['cost_per_task_old']:.5f} → {b['cost_per_task_new']:.5f}"
                 + (f" ({cc:+.1f}%)" if cc is not None else ""))
    lines.append(f"- Recommended cut: {', '.join(d['recommended_old']) or 'none'} → "
                 f"{', '.join(d['recommended_new']) or 'none'}")
    lines += ["", "| Agent | Change | Old verdict | New verdict | Cost share |", "|---|---|---|---|---|"]
    for r in d["agents"]:
        share = ("n/a" if r["old_share"] is None else f"{r['old_share']:.0%}") + " → " + (
            "n/a" if r["new_share"] is None else f"{r['new_share']:.0%}")
        change = r["status"] if r["status"] != "same" else ("verdict changed" if r["verdict_changed"] else "—")
        lines.append(f"| {r['agent']} | {change} | {r['old_verdict'] or '—'} | {r['new_verdict'] or '—'} | {share} |")
    return "\n".join(lines) + "\n"
