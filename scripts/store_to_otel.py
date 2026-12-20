"""Write the full-team runs of a Prune trial store as OpenTelemetry JSON spans.

Used to build ``examples/support_team/traces/``: the case-study run kept Prune's trial store,
not an OTel export, so this turns each recorded baseline run into one trace. Every model call
becomes a ``chat`` span under an agent span carrying ``gen_ai.agent.name``, with its token
counts; tool calls become ``execute_tool`` spans; a failed run gets an error status. Nothing is
added that the store did not record. Handoff attempts are not in the store, so none appear.

    python scripts/store_to_otel.py store.sqlite results.json out.otel.json
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

from prune_core.models import variant_id_for


def convert(store: Path, results: Path) -> dict:
    config_hash = json.loads(results.read_text(encoding="utf-8"))["config_hash"]
    base = variant_id_for(frozenset())
    con = sqlite3.connect(store)
    rows = con.execute("select task_id, repeat_index, data from trials where config_hash = ? and variant_id = ? "
                       "order by task_id, repeat_index", (config_hash, base)).fetchall()
    spans = []
    for task_id, rep, data in rows:
        t = json.loads(data)
        trace = f"{task_id}-r{rep}"
        root = f"{trace}-root"
        spans.append({"trace_id": trace, "span_id": root, "parent_id": None, "name": "agent workflow",
                      "attributes": {"prune.task_id": task_id},
                      "status": {"code": "ERROR" if t.get("error") else "OK"}})
        agent_span: dict[str, str] = {}
        for i, c in enumerate(t.get("calls") or []):
            a = c["agent_id"]
            if a not in agent_span:
                agent_span[a] = f"{trace}-{a}"
                spans.append({"trace_id": trace, "span_id": agent_span[a], "parent_id": root, "name": "agent",
                              "attributes": {"gen_ai.agent.name": a}, "status": {"code": "OK"}})
            spans.append({"trace_id": trace, "span_id": f"{trace}-call{i}", "parent_id": agent_span[a],
                          "name": "chat", "attributes": {
                              "gen_ai.operation.name": "chat", "gen_ai.request.model": c.get("model"),
                              "gen_ai.usage.input_tokens": c.get("tokens_in", 0),
                              "gen_ai.usage.output_tokens": c.get("tokens_out", 0)},
                          "status": {"code": "OK"}})
        for a, tools in (t.get("tools_by_agent") or {}).items():
            for j, tool in enumerate(tools):
                spans.append({"trace_id": trace, "span_id": f"{trace}-{a}-tool{j}",
                              "parent_id": agent_span.get(a, root), "name": "execute_tool",
                              "attributes": {"gen_ai.tool.name": tool}, "status": {"code": "OK"}})
    return {"spans": spans}


if __name__ == "__main__":
    store, results, out = (Path(a) for a in sys.argv[1:4])
    data = convert(store, results)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(f"{len({s['trace_id'] for s in data['spans']})} traces, {len(data['spans'])} spans -> {out}")
