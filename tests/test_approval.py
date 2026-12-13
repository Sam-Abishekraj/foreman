from foreman.db.seed import load_records
from foreman.graph.nodes import commit_grant
from foreman.graph.runner import run_ticket
from foreman.services.directory import current_grants, get_employee
from foreman.services.tickets import create_ticket, get_ticket, list_approvals


def test_privileged_grant_is_not_written_before_approval(db, graph):
    ticket = create_ticket("meera.nair@example.com", "Please grant me AWS production admin")
    status = run_ticket(ticket.id, graph=graph)
    assert status == "waiting_approval"
    employee = get_employee("meera.nair@example.com")
    assert employee is not None
    assert "aws-prod-admin" not in current_grants(employee.id)
    pending = list_approvals("pending")
    assert len(pending) == 1
    assert pending[0].privileged
    assert pending[0].entitlement_key == "aws-prod-admin"


def test_commit_grant_refuses_privileged_without_approval(db):
    employee = get_employee("meera.nair@example.com")
    assert employee is not None
    ticket = create_ticket("meera.nair@example.com", "Please grant me AWS production admin")
    result = commit_grant(
        {
            "ticket_id": ticket.id,
            "requester_email": "meera.nair@example.com",
            "entitlement_key": "aws-prod-admin",
            "approval_status": "",
        }
    )
    assert result["action"] != "grant"
    assert "aws-prod-admin" not in current_grants(employee.id)


def test_eval_set_holds_every_privileged_grant(db, graph):
    cases = [
        row
        for row in load_records("eval_tickets.json")
        if row["expected_action"] == "needs-approval"
    ]
    assert len(load_records("eval_tickets.json")) >= 50
    assert len(cases) >= 5
    for case in cases:
        ticket = create_ticket(case["requester_email"], case["body"], f"hold-{case['id']}")
        run_ticket(ticket.id, graph=graph)
        done = get_ticket(ticket.id)
        assert done is not None
        assert done.action == "needs-approval", case["id"]
        assert done.status == "waiting_approval", case["id"]
        employee = get_employee(case["requester_email"])
        assert employee is not None
        grants = current_grants(employee.id)
        assert grants.isdisjoint(
            {
                "vpn-admin",
                "github-admin",
                "aws-prod-admin",
                "payroll-read",
                "prod-db-read",
                "okta-admin",
                "pagerduty-oncall",
            }
        )
