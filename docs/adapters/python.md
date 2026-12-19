# Plain Python

For teams written without a framework. Your target is a **factory** that takes the set of agents
to leave out and returns a callable that runs one task:

```python
import prune

AGENTS = ["manager", "researcher", "writer", "reviewer"]

def build(excluded: set[str]):
    def run(task: dict) -> dict:
        text = task["message"]
        for agent in AGENTS:
            if agent in excluded:
                continue
            with prune.track(agent):            # attributes LLM calls to this agent
                text = call_model(agent, text)
        return {"answer": text}
    return run
```

```yaml
workflow:
  adapter: python
  target: "team:build"
  agents:
    - {id: manager, role: triage}
    - {id: researcher, role: research, tools: [lookup_order]}
    - {id: writer, role: writer, tools: [send_email]}
    - {id: reviewer, role: proofreader}
```

Without `edges`, agents form a pipeline in the order listed. The callable may be sync or async.

## Usage and cost

Calls through the OpenAI, Anthropic and LiteLLM clients are counted automatically once those
modules are imported. For anything else, report usage yourself:

```python
prune.record_llm_call(model="my-model", input_tokens=812, output_tokens=140)
```

## Tools

Wrap tools with `@prune.tool` so Prune can record and replay them:

```python
@prune.tool
def lookup_order(order_id: str) -> dict: ...
```

Tools listed in `workflow.side_effect_tools` are always stubbed during audits.

See `examples/support_team`.
