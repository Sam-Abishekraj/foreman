from __future__ import annotations

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from foreman.graph.nodes import (
    access,
    after_access,
    after_approval,
    after_incident,
    after_knowledge,
    approval,
    choose_route,
    commit_grant,
    escalate,
    finish,
    incident,
    knowledge,
    supervisor,
)
from foreman.graph.state import TicketState


def build_graph(checkpointer) -> CompiledStateGraph:
    graph = StateGraph(TicketState)
    graph.add_node("supervisor", supervisor)
    graph.add_node("access", access)
    graph.add_node("approval", approval)
    graph.add_node("commit_grant", commit_grant)
    graph.add_node("incident", incident)
    graph.add_node("knowledge", knowledge)
    graph.add_node("escalate", escalate)
    graph.add_node("finish", finish)
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges(
        "supervisor",
        choose_route,
        {
            "access": "access",
            "incident": "incident",
            "knowledge": "knowledge",
            "escalate": "escalate",
        },
    )
    graph.add_conditional_edges(
        "access",
        after_access,
        {
            "approval": "approval",
            "commit_grant": "commit_grant",
            "escalate": "escalate",
            "finish": "finish",
        },
    )
    graph.add_conditional_edges(
        "approval",
        after_approval,
        {"commit_grant": "commit_grant", "finish": "finish"},
    )
    graph.add_conditional_edges(
        "incident",
        after_incident,
        {"escalate": "escalate", "finish": "finish"},
    )
    graph.add_conditional_edges(
        "knowledge",
        after_knowledge,
        {"finish": "finish", "supervisor": "supervisor", "escalate": "escalate"},
    )
    graph.add_edge("commit_grant", "finish")
    graph.add_edge("escalate", "finish")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)
