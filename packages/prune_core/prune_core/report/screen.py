"""Files written by ``prune screen``: ``screen.json``, ``screen.html`` and ``screen_inputs.jsonl``."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from prune_core.models import ScreenFinding, ScreenResult, ScreenVerdict

VERDICT_TEXT = {
    ScreenVerdict.NO_CHANGE_SEEN: "no change seen",
    ScreenVerdict.CHANGES_ANSWERS: "changes answers",
    ScreenVerdict.UNCLEAR: "unclear",
    ScreenVerdict.NOT_REMOVABLE: "not removable",
    ScreenVerdict.NEVER_RAN: "never ran",
}


def agreement_line(result: ScreenResult, f: ScreenFinding) -> str:
    """'Without X, it agrees with the full team on 81%' in plain words."""
    if f.agreement is None:
        return f"{f.agent_id}: {VERDICT_TEXT[f.verdict]}" + (f" ({'; '.join(f.reasons)})" if f.reasons else "")
    return (f"Without {f.agent_id}, the team agrees with the full team on {f.agreement:.0%} of answers "
            f"(the full team agrees with itself on {f.floor or 0:.0%} of the same inputs): "
            f"{VERDICT_TEXT[f.verdict]}.")


def summary_lines(result: ScreenResult) -> list[str]:
    """The screen's headline lines, shared by the CLI and the HTML page."""
    lines = []
    if result.agreement_floor is not None:
        lines.append(f"The full team agrees with itself on {result.agreement_floor:.0%} of {result.n_inputs} inputs.")
    if result.stopped:
        lines.append(f"Stopped: {result.stopped}")
    return lines


def render_screen_html(result: ScreenResult) -> str:
    """A small self-contained page."""
    e = html.escape
    rows = []
    for f in result.findings:
        agree = "n/a" if f.agreement is None else f"{f.agreement:.0%}"
        floor = "n/a" if f.floor is None else f"{f.floor:.0%}"
        share = "n/a" if f.cost_share is None else f"{f.cost_share:.0%}"
        rows.append(f"<tr><td>{e(f.agent_id)}</td><td class='v-{e(f.verdict.value)}'>{e(VERDICT_TEXT[f.verdict])}</td>"
                    f"<td>{agree}</td><td>{floor}</td><td>{share}</td><td>{e('; '.join(f.reasons))}</td></tr>")
    items = "".join(f"<li>{e(x)}</li>" for x in [*summary_lines(result), *result.next_steps, *result.warnings])
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>Prune screen</title><style>"
        "body{font:15px/1.5 system-ui,sans-serif;max-width:960px;margin:2rem auto;padding:0 1rem;color:#1a1a1a}"
        "table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #ddd;padding:.4rem;text-align:left}"
        ".v-no_change_seen{color:#0a7d33}.v-changes_answers{color:#b3261e}.note{background:#f4f4f4;padding:.6rem}"
        "</style></head><body>"
        f"<h1>Prune screen: {e(result.workflow)}</h1>"
        f"<p class='note'>A screen is not an audit. {e(result.limits)}</p>"
        f"<ul>{items}</ul>"
        "<table><thead><tr><th>Agent</th><th>Verdict</th><th>Agrees with full team</th>"
        "<th>Full team agrees with itself</th><th>Cost share</th><th>Notes</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
        f"<p>{result.n_inputs} inputs from {e(result.input_source)}; {result.runs} runs; "
        f"spend ${result.spend_usd:.4f}; Prune {e(result.prune_version)}.</p></body></html>"
    )


def write_screen_outputs(result: ScreenResult, out_dir: Path,
                         references: list[dict[str, Any]] | None = None) -> dict[str, Path]:
    """Write the screen files into ``out_dir``. Never a lock file."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {"json": out_dir / "screen.json", "html": out_dir / "screen.html"}
    paths["json"].write_text(result.model_dump_json(indent=2), encoding="utf-8")
    paths["html"].write_text(render_screen_html(result), encoding="utf-8")
    if references is not None:
        paths["inputs"] = out_dir / "screen_inputs.jsonl"
        paths["inputs"].write_text("".join(json.dumps(r, default=str) + "\n" for r in references), encoding="utf-8")
    return paths
