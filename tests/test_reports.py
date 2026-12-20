import json
from pathlib import Path

import jsonschema
from prune_core.report import (
    diff_results,
    hash_examples,
    load_results,
    render_diff_markdown,
    render_html,
    results_schema,
    write_outputs,
)

from tests.helpers import run_audit, support_world

ROOT = Path(__file__).resolve().parents[1]


def test_reports_render_and_validate(tmp_path):
    result, _ = run_audit(support_world("rep"), tmp_path, protected=["manager"])
    paths = write_outputs(result, tmp_path / "out")
    md = paths["md"].read_text(encoding="utf-8")
    order = ["## Summary", "## Recommended team", "## Per-agent findings", "## Combinations tested",
             "## Constraint results", "## Tasks most hurt by each cut", "## Cost share per agent",
             "## Method and settings", "## Audit spend", "## Warnings"]
    positions = [md.index(h) for h in order]
    assert positions == sorted(positions)
    assert "reviewer" in md and "safe to cut" in md
    html = paths["html"].read_text(encoding="utf-8")
    assert "<script" not in html and 'src="http' not in html and 'href="http' not in html
    assert 'class="bar"' in html and "Without researcher" in html
    data = json.loads(paths["json"].read_text())
    schema = json.loads((ROOT / "schemas" / "results.v1.json").read_text())
    jsonschema.validate(data, schema)
    assert schema == json.loads(json.dumps(results_schema()))  # published schema is current
    assert load_results(paths["json"]) == result
    lock = paths["lock"].read_text()
    assert "excluded_agents:\n- reviewer" in lock


def test_hash_examples_and_diff(tmp_path):
    result, _ = run_audit(support_world("rep2"), tmp_path)
    hashed = hash_examples(result)
    w = next(f for f in hashed.findings if f.worst_tasks).worst_tasks[0]
    assert str(w.input).startswith("sha256:") and str(w.variant_output).startswith("sha256:")
    d = diff_results(result, result)
    assert all(not r["verdict_changed"] for r in d["agents"])
    assert d["baseline"]["cost_change_pct"] == 0
    assert "| reviewer |" in render_diff_markdown(d)


def test_branded_html(tmp_path):
    result, _ = run_audit(support_world("rep3"), tmp_path)
    html = render_html(result, {"client_name": "Acme", "agency_name": "Agency", "primary_color": "#123456"})
    assert "Prepared for Acme" in html and "#123456" in html


def test_summary_words_cost_rises_and_quality_gains(tmp_path):
    """A cut that costs more but clearly helps says so, instead of "cuts cost by -7%"."""
    from prune_core.models import Interval
    from prune_core.report import context
    from prune_core.testing.fake_llm import FakeAgent, FakeWorld

    from tests.helpers import run_audit

    world = FakeWorld("words", [FakeAgent("a", 0.3), FakeAgent("b", 0.0)])
    result, _ = run_audit(world, tmp_path)
    rec = result.recommended.model_copy(update={
        "removed": frozenset({"b"}), "cost_saving_pct": -7.4,
        "quality_delta": Interval(point=0.25, low=0.083, high=0.5)})
    text = context(result.model_copy(update={"recommended": rec}))["summary"]
    assert "raises cost by about 7%" in text and "improves quality by +0.250" in text
    assert "-7%" not in text and "margin" not in text
