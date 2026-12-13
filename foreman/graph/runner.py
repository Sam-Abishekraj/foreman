from __future__ import annotations

from contextlib import contextmanager

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from foreman.config import get_settings
from foreman.errors import ResumeError, TransientError
from foreman.graph.builder import build_graph
from foreman.graph.state import TicketState
from foreman.services.tickets import TERMINAL, get_ticket, update_ticket
from foreman.util import checkpoint_dsn

_STATUS = {
    "grant": "resolved",
    "deny": "denied",
    "answer": "resolved",
    "escalate": "escalated",
    "needs-approval": "waiting_approval",
}


@contextmanager
def checkpointer_scope():
    url = get_settings().database_url
    if url.startswith("sqlite"):
        yield MemorySaver()
        return
    from langgraph.checkpoint.postgres import PostgresSaver

    with PostgresSaver.from_conn_string(checkpoint_dsn(url)) as saver:
        saver.setup()
        yield saver


def setup_checkpoint() -> None:
    url = get_settings().database_url
    if url.startswith("sqlite"):
        return
    with checkpointer_scope():
        return


def run_ticket(ticket_id: str, graph=None) -> str:
    if graph is not None:
        return _run(ticket_id, graph)
    with checkpointer_scope() as saver:
        return _run(ticket_id, build_graph(saver))


def resume_ticket(ticket_id: str, decision: dict, graph=None) -> str:
    if graph is not None:
        return _resume(ticket_id, decision, graph)
    with checkpointer_scope() as saver:
        return _resume(ticket_id, decision, build_graph(saver))


def _run(ticket_id: str, graph) -> str:
    from sqlalchemy.exc import OperationalError

    try:
        return _run_inner(ticket_id, graph)
    except OperationalError as exc:
        raise TransientError(str(exc)) from exc


def _run_inner(ticket_id: str, graph) -> str:
    ticket = get_ticket(ticket_id)
    if ticket is None:
        raise KeyError(ticket_id)
    if ticket.status in TERMINAL or ticket.status == "waiting_approval":
        return ticket.status
    config = _config(ticket_id)
    snap = graph.get_state(config)
    if _interrupted(snap):
        _mark_waiting(ticket_id, snap.values)
        return "waiting_approval"
    if snap.values and snap.next:
        graph.invoke(None, config, durability="sync")
    elif snap.values and not snap.next and snap.values.get("action"):
        return _persist(ticket_id, snap.values)
    else:
        update_ticket(ticket_id, status="processing")
        graph.invoke(_initial(ticket), config, durability="sync")
    snap = graph.get_state(config)
    if _interrupted(snap):
        _mark_waiting(ticket_id, snap.values)
        return "waiting_approval"
    return _persist(ticket_id, snap.values)


def _resume(ticket_id: str, decision: dict, graph) -> str:
    ticket = get_ticket(ticket_id)
    if ticket is None:
        raise KeyError(ticket_id)
    if ticket.status != "waiting_approval":
        raise ResumeError(f"{ticket_id} is {ticket.status}, not waiting for approval")
    config = _config(ticket_id)
    snap = graph.get_state(config)
    if not _interrupted(snap):
        raise ResumeError("checkpoint has no approval interrupt")
    graph.invoke(Command(resume=decision), config, durability="sync")
    snap = graph.get_state(config)
    if _interrupted(snap):
        _mark_waiting(ticket_id, snap.values)
        return "waiting_approval"
    return _persist(ticket_id, snap.values)


def _initial(ticket) -> TicketState:
    return {
        "ticket_id": ticket.id,
        "requester_email": ticket.requester_email,
        "body": ticket.body,
        "attempt": 0,
    }


def _config(ticket_id: str) -> dict:
    return {"configurable": {"thread_id": ticket_id}, "recursion_limit": 15}


def _interrupted(snap) -> bool:
    return bool(getattr(snap, "interrupts", None))


def _persist(ticket_id: str, values: dict) -> str:
    action = values.get("action") or "escalate"
    status = _STATUS.get(action, "failed")
    update_ticket(
        ticket_id,
        status=status,
        route=values.get("route"),
        action=action,
        severity=values.get("severity"),
        component=values.get("component"),
        response=values.get("final_response") or "",
    )
    return status


def _mark_waiting(ticket_id: str, values: dict) -> None:
    update_ticket(
        ticket_id,
        status="waiting_approval",
        route=values.get("route"),
        action="needs-approval",
        severity=values.get("severity"),
        component=values.get("component"),
        response=values.get("final_response") or "Waiting for approval.",
    )
