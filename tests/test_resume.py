import os

import pytest

from foreman.db.seed import seed_if_empty
from foreman.db.session import init_db
from foreman.graph.builder import build_graph
from foreman.graph.runner import resume_ticket, run_ticket
from foreman.services.directory import current_grants, get_employee
from foreman.services.tickets import create_ticket, get_ticket, list_approvals
from foreman.util import checkpoint_dsn


def _privileged(graph, body="Please grant me AWS production admin"):
    ticket = create_ticket("meera.nair@example.com", body)
    assert run_ticket(ticket.id, graph=graph) == "waiting_approval"
    return ticket


def test_resume_after_approval_writes_the_grant(db, graph):
    ticket = _privileged(graph)
    employee = get_employee("meera.nair@example.com")
    assert employee is not None
    assert "aws-prod-admin" not in current_grants(employee.id)
    status = resume_ticket(
        ticket.id,
        {"status": "approved", "decided_by": "neha", "reason": "change window"},
        graph=graph,
    )
    assert status == "resolved"
    done = get_ticket(ticket.id)
    assert done is not None
    assert done.action == "grant"
    assert "aws-prod-admin" in current_grants(employee.id)
    assert list_approvals("approved")


def test_rejected_approval_does_not_grant(db, graph):
    ticket = _privileged(graph, "Add me as a GitHub organization admin")
    status = resume_ticket(
        ticket.id,
        {"status": "rejected", "decided_by": "neha", "reason": "not now"},
        graph=graph,
    )
    assert status == "denied"
    requester = get_employee("meera.nair@example.com")
    assert requester is not None
    assert "github-admin" not in current_grants(requester.id)


def test_resume_survives_a_new_postgres_connection():
    url = os.environ.get("TEST_DATABASE_URL", "")
    if not url.startswith("postgresql"):
        pytest.skip("TEST_DATABASE_URL is not set")
    from langgraph.checkpoint.postgres import PostgresSaver

    init_db(url)
    seed_if_empty()
    _clear_tickets()
    dsn = checkpoint_dsn(url)
    with PostgresSaver.from_conn_string(dsn) as first:
        first.setup()
        graph = build_graph(first)
        ticket = create_ticket(
            "priya.desai@example.com",
            "Please grant me payroll access",
            external_key=None,
        )
        assert run_ticket(ticket.id, graph=graph) == "waiting_approval"
        employee = get_employee("priya.desai@example.com")
        assert employee is not None
        assert "payroll-read" not in current_grants(employee.id)
        ticket_id = ticket.id
    with PostgresSaver.from_conn_string(dsn) as second:
        second.setup()
        graph = build_graph(second)
        status = resume_ticket(
            ticket_id,
            {"status": "approved", "decided_by": "controller", "reason": "ok"},
            graph=graph,
        )
    assert status == "resolved"
    assert "payroll-read" in current_grants(employee.id)


def _clear_tickets() -> None:
    from sqlalchemy import delete

    from foreman.db.models import Approval, AuditLog, EmployeeEntitlement, Escalation, Ticket
    from foreman.db.session import session_scope

    with session_scope() as session:
        for model in (AuditLog, Approval, Escalation, EmployeeEntitlement, Ticket):
            session.execute(delete(model))
