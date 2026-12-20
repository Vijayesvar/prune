from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict


class State(TypedDict, total=False):
    question: str
    notes: str
    answer: str


def research(state: State) -> State:
    return {"notes": "notes on " + state["question"]}


def write(state: State) -> State:
    return {"answer": state.get("notes", "")}


def build_graph() -> StateGraph:
    g = StateGraph(State)
    g.add_node("researcher", research)
    g.add_node("writer", write)
    g.add_edge(START, "researcher")
    g.add_edge("researcher", "writer")
    g.add_edge("writer", END)
    return g
