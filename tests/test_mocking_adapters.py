import asyncio
from types import SimpleNamespace

import pytest
from prune_core.adapters import get_adapter, load_target
from prune_core.adapters.base import (
    RunContext,
    UsageCollector,
    current_seed,
    default_validate_removal,
    rewire,
    run_callable,
)
from prune_core.adapters.instrument import instrument_clients, read_usage, wrap
from prune_core.config import WorkflowConfig
from prune_core.cost import Pricer, normalise_model
from prune_core.mocking import NO_FIXTURE, FixtureKey, FixtureStore, ToolRegistry, args_hash, set_registry
from prune_core.models import END, AgentNode, Workflow

import prune


def wf(edges, entry="a", **flags):
    ids = sorted({n for e in edges for n in e} - {END})
    return Workflow(name="w", agents=[AgentNode(id=i, **flags.get(i, {})) for i in ids], edges=edges, entry=entry)


def test_rewire_fan_out_and_entry():
    w = wf([("a", "b"), ("b", "c"), ("b", "d"), ("c", END), ("d", END)])
    edges, entry = rewire(w, frozenset({"b"}))
    assert edges == [("a", "c"), ("a", "d"), ("c", END), ("d", END)]
    assert entry == "a"
    edges, entry = rewire(w, frozenset({"a"}))
    assert entry == "b"


def test_validate_removal_rules():
    w = wf([("a", "b"), ("a", "c"), ("b", END), ("c", END)], b={"protected": True}, c={"has_side_effects": True})
    assert "b is protected" in default_validate_removal(w, frozenset({"b"}))
    assert any("side effects" in r for r in default_validate_removal(w, frozenset({"c"})))
    assert default_validate_removal(w, frozenset({"c"}), allow_side_effect_removal=True) == []
    assert any("entry" in r for r in default_validate_removal(w, frozenset({"a"})))
    assert any("unknown" in r for r in default_validate_removal(w, frozenset({"zz"})))
    single = wf([("a", END)])
    assert any("nothing" in r for r in default_validate_removal(single, frozenset({"a"})))
    loop = Workflow(name="l", agents=[AgentNode(id="a"), AgentNode(id="b"), AgentNode(id="c")],
                    edges=[("a", "b"), ("a", "c"), ("c", "a")], entry="a")
    assert any("no path" in r for r in default_validate_removal(loop, frozenset({"b"})))


def test_tool_record_replay_and_side_effects():
    calls = []

    @prune.tool
    def lookup(x: int) -> int:
        calls.append(x)
        return x * 2

    @prune.tool(name="send")
    def send(to: str) -> str:
        raise AssertionError("never called")

    assert lookup(2) == 4  # no registry: call through
    store = FixtureStore()
    rec = ToolRegistry("t1", store, mode="record", side_effect_tools=frozenset({"send"}))
    tok = set_registry(rec)
    assert lookup(3) == 6 and send("x")["mocked_by_prune"]
    set_registry(None)
    rep = ToolRegistry("t1", store, mode="replay", side_effect_tools=frozenset({"send"}))
    set_registry(rep)
    calls.clear()
    assert lookup(3) == 6 and calls == []
    assert lookup(5)["code"] == NO_FIXTURE and rep.misses == 1
    assert send("y")["mocked_by_prune"]
    live = ToolRegistry("t1", store, mode="replay", allow_live_reads=True)
    set_registry(live)
    assert lookup(7) == 14
    off = ToolRegistry("t1", store, mode="off", side_effect_tools=frozenset({"send"}))
    set_registry(off)
    assert lookup(1) == 2 and send("z")["mocked_by_prune"]
    set_registry(None)
    del tok
    store.put(FixtureKey("t2", "lookup", "*"), 99)
    assert store.get(FixtureKey("t2", "lookup", args_hash({"x": 1}))) == (True, 99)
    assert len(store) >= 2


def test_async_tool():
    @prune.tool
    async def fetch(u: str) -> str:
        return u.upper()

    store = FixtureStore()

    async def go():
        set_registry(ToolRegistry("t", store, mode="record"))
        a = await fetch("x")
        set_registry(ToolRegistry("t", store, mode="replay"))
        return a, await fetch("x")

    assert asyncio.run(go()) == ("X", "X")


def test_run_callable_sync_async_errors_timeout():
    def ctx(timeout=5.0):
        return RunContext(tools=ToolRegistry("t", FixtureStore()), usage=UsageCollector(Pricer()),
                          timeout_s=timeout, seed=11)

    def sync_fn(x):
        prune.record_llm_call("gpt-4o-mini", 100, 10, agent_id="a")
        return {"seed": current_seed(), **x}

    async def async_fn(x):
        with prune.track("b"):
            prune.record_llm_call("unknown-model", 1, 1)
        return x

    def boom(x):
        raise ValueError("bad")

    async def slow(x):
        await asyncio.sleep(1)

    out = asyncio.run(run_callable(sync_fn, {"k": 1}, ctx()))
    assert out.output == {"seed": 11, "k": 1} and out.calls[0].cost_usd > 0
    out = asyncio.run(run_callable(async_fn, {}, ctx()))
    assert out.calls[0].agent_id == "b" and out.calls[0].cost_usd is None
    assert asyncio.run(run_callable(boom, {}, ctx())).error == "ValueError: bad"
    assert "timeout" in asyncio.run(run_callable(slow, {}, ctx(0.05))).error


def test_instrumentation_wrappers():
    resp = SimpleNamespace(model="gpt-4o", usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5))
    seen = {}

    def create(**kw):
        seen.update(kw)
        return resp

    async def acreate(**kw):
        return {"model": "claude-sonnet-4", "usage": {"input_tokens": 7, "output_tokens": 3}}

    w, aw = wrap(create, "openai"), wrap(acreate, "anthropic")
    assert wrap(w, "openai") is w
    col = UsageCollector(Pricer())
    ctx = RunContext(tools=ToolRegistry("t", FixtureStore()), usage=col, seed=5)

    async def go():
        with ctx.activate(), prune.track("x"):
            w(model="gpt-4o")
            await aw(model="m")

    asyncio.run(go())
    assert seen["seed"] == 5
    assert [(c.agent_id, c.tokens_in) for c in col.calls] == [("x", 10), ("x", 7)]
    assert read_usage({}, "openai") == (0, 0)
    assert read_usage({"usage": {"input_tokens": 2, "output_tokens": 1}}, "openai_responses") == (2, 1)
    instrument_clients(only_loaded=True)


def test_pricing():
    p = Pricer()
    assert p.cost("gpt-4o-mini", 1_000_000, 0) == pytest.approx(0.15)
    assert p.cost("openai/gpt-4o-mini-2024-07-18", 0, 1_000_000) == pytest.approx(0.6)
    assert p.cost("nope", 1, 1) is None and p.price(None) is None
    assert normalise_model("anthropic/claude-sonnet-4-20250514") == "claude-sonnet-4"
    from prune_core.cost import pricer_from_overrides

    o = pricer_from_overrides({"ft": {"input_per_mtok": 1, "output_per_mtok": 3}})
    assert o.cost("ft", 1_000_000, 1_000_000) == pytest.approx(4)


def test_fetch_pricing(tmp_path, monkeypatch):
    import httpx
    from prune_core.cost import fetch_pricing, load_pricing_table

    text = 'last_updated: "2099-01-01"\nmodels:\n  new-model: {input_per_mtok: 9, output_per_mtok: 9}\n'
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(200, text=text,
                                                                     request=httpx.Request("GET", "http://x")))
    monkeypatch.setenv("PRUNE_HOME", str(tmp_path))
    path = fetch_pricing("http://x")
    assert path.exists()
    date, table = load_pricing_table()
    assert date == "2099-01-01" and "new-model" in table and "gpt-4o" in table


def test_adapter_registry():
    a = get_adapter(WorkflowConfig(target="m:f", agents=[{"id": "x"}]))
    assert a.framework == "python"
    assert load_target("prune_core.testing.fake_llm:score").__name__ == "score"
    with pytest.raises(ValueError):
        a.discover(None) if not a.config.agents else get_adapter(WorkflowConfig(target="m:f")).discover(None)
    with pytest.raises(TypeError):
        a.build_variant(lambda ex: 5, frozenset())
    bad = get_adapter(WorkflowConfig(target="m:f", agents=["a"], edges=[("a", "zz")]))
    with pytest.raises(ValueError, match="unknown"):
        bad.discover(None)
