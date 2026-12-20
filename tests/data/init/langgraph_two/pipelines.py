from langgraph.graph import START, StateGraph
from typing_extensions import TypedDict


class State(TypedDict):
    question: str
    result: str


def helper():
    """Not a team."""
    return 1


def make_small():
    g = StateGraph(State)
    g.add_node("solo", lambda s: {"result": "x"})
    g.add_edge(START, "solo")
    return g


builder = StateGraph(State)
builder.add_node("solo", lambda s: {"result": "y"})
builder.add_edge(START, "solo")
app = builder.compile()
