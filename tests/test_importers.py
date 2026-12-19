import json
from pathlib import Path

import pytest
from prune_core.datasets import DatasetError
from prune_core.datasets.importers import import_file
from prune_core.mocking import FixtureKey, FixtureStore, ToolRegistry, args_hash

DATA = Path(__file__).parent / "data"


def test_langsmith_runs_become_tasks_and_fixtures():
    imp = import_file("langsmith", DATA / "langsmith_runs.json")
    assert [t.id for t in imp.tasks] == ["run-1", "run-2"]
    t = imp.tasks[0]
    assert t.reference_output["answer"].startswith("Your order") and t.expected is None
    assert t.input["_first_agent"] == "manager" and t.tags == ("refund",)
    key = FixtureKey("run-1", "lookup_order", args_hash({"order_id": "1002"}))
    assert imp.fixtures[key]["days_since_purchase"] == 45
    # Replaying the fixture gives the recorded result.
    reg = ToolRegistry(t.fixtures_id, FixtureStore(imp.fixtures), mode="replay")
    assert reg.resolve("lookup_order", {"order_id": "1002"})[1]["status"] == "delivered"


def test_langsmith_dataset():
    imp = import_file("langsmith", DATA / "langsmith_dataset.json")
    assert imp.tasks[1].input == {"question": "capital of France"}
    assert imp.tasks[0].expected == {"answer": "4"} and imp.tasks[0].tags == ("math",)


def test_otel_phoenix_export():
    imp = import_file("otel", DATA / "phoenix_spans.json")
    assert [t.id for t in imp.tasks] == ["tr1", "tr2"]
    assert imp.tasks[0].input["message"] == "Where is order 1001?"
    assert imp.tasks[0].input["_first_agent"] == "researcher"
    assert imp.tasks[0].reference_output == {"answer": "shipped"}
    assert imp.fixtures[FixtureKey("tr1", "lookup_order", args_hash({"order_id": "1001"}))] == {"status": "shipped"}
    assert imp.tasks[1].input == {"input": "hello"}


def test_otlp_json_resource_spans(tmp_path):
    data = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "abc", "spanId": "1", "name": "root", "attributes": [
            {"key": "input.value", "value": {"stringValue": "{\"q\": 1}"}}]}]}]}]}
    p = tmp_path / "otlp.json"
    p.write_text(json.dumps(data))
    imp = import_file("otel", p)
    assert imp.tasks[0].input == {"q": 1}


def test_opik_and_errors(tmp_path):
    imp = import_file("opik", DATA / "opik_dataset.json")
    assert imp.tasks[0].input == {"question": "hi"} and imp.tasks[0].expected == "hello"
    assert imp.tasks[1].input == {"input": "plain text"}
    with pytest.raises(DatasetError):
        import_file("nope", DATA / "opik_dataset.json")
    with pytest.raises(DatasetError):
        import_file("opik", tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(DatasetError):
        import_file("opik", bad)
    jl = tmp_path / "x.jsonl"
    jl.write_text('{"id": "a", "input": {"q": 1}}\n')
    assert import_file("opik", jl).tasks[0].id == "a"
