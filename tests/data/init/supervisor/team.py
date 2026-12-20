from langgraph.prebuilt import create_react_agent
from langgraph_supervisor import create_supervisor


def make_supervisor(model):
    research = create_react_agent(model, tools=[], name="research_expert")
    math = create_react_agent(model, tools=[], name="math_expert")
    return create_supervisor([research, math], model=model)
