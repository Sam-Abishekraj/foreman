from foreman.graph.runner import run_ticket
from foreman.llm.provider import LLM, get_llm, set_llm
from foreman.llm.schemas import RouteDecision
from foreman.services.directory import current_grants
from foreman.services.tickets import create_ticket, get_ticket, list_audit


def _run(db, graph, email, body):
    ticket = create_ticket(email, body)
    run_ticket(ticket.id, graph=graph)
    return get_ticket(ticket.id)


def test_access_grant(db, graph):
    ticket = _run(db, graph, "arjun.shah@example.com", "I need access to the finance Jira project")
    assert ticket.route == "access"
    assert ticket.action == "grant"
    assert ticket.status == "resolved"


def test_privileged_request_waits(db, graph):
    ticket = _run(db, graph, "meera.nair@example.com", "Please grant me AWS production admin")
    assert ticket.route == "access"
    assert ticket.action == "needs-approval"
    assert ticket.status == "waiting_approval"


def test_access_deny(db, graph):
    ticket = _run(db, graph, "ananya.iyer@example.com", "Can I get payroll access?")
    assert ticket.action == "deny"
    assert ticket.status == "denied"


def test_sev1_escalates_and_sev3_does_not(db, graph):
    outage = _run(
        db,
        graph,
        "vikram.rao@example.com",
        "The VPN is a complete outage. All users are down.",
    )
    assert outage.route == "incident"
    assert outage.severity == "sev1"
    assert outage.action == "escalate"
    wifi = _run(db, graph, "divya.pillai@example.com", "My laptop is sometimes slow to join wifi")
    assert wifi.severity == "sev3"
    assert wifi.action == "answer"
    assert wifi.status == "resolved"


def test_knowledge_answers_with_a_citation(db, graph):
    ticket = _run(db, graph, "lena.hoffman@example.com", "How do I reset my MFA?")
    assert ticket.route == "knowledge"
    assert ticket.action == "answer"
    audit = list_audit(ticket.id)
    assert any(event.event == "answered" for event in audit)
    assert "MFA" in (ticket.response or "")


def test_unknown_howto_escalates(db, graph):
    ticket = _run(db, graph, "neha.kapoor@example.com", "How do I configure the coffee machine?")
    assert ticket.route == "knowledge"
    assert ticket.action == "escalate"


def test_thin_message_escalates(db, graph):
    ticket = _run(db, graph, "owen.brooks@example.com", "Hello")
    assert ticket.route == "escalate"
    assert ticket.action == "escalate"


def test_validation_retries_then_accepts():
    class Scripted:
        def __init__(self):
            self.calls = 0

        def complete_json(self, system, user):
            self.calls += 1
            if self.calls == 1:
                return {"route": "sideways"}
            return {"route": "access", "reason": "asking for a system"}

    scripted = Scripted()
    set_llm(LLM(scripted, attempts=2))
    decision = get_llm().complete(RouteDecision, "TASK: route\n", "request: jira")
    assert decision.route == "access"
    assert scripted.calls == 2


def test_validation_failure_raises():
    from foreman.errors import OutputError

    class Scripted:
        def complete_json(self, system, user):
            return {"route": "nope"}

    set_llm(LLM(Scripted(), attempts=2))
    try:
        get_llm().complete(RouteDecision, "TASK: route\n", "request: jira")
    except OutputError:
        return
    raise AssertionError("expected OutputError")


def test_supervisor_follows_a_handoff(db, graph):
    class Scripted:
        def __init__(self):
            self.outputs = [
                {"route": "knowledge", "reason": "phrased as a question"},
                {"route": "incident", "reason": "it is an outage"},
                {
                    "severity": "sev2",
                    "component": "vpn",
                    "summary": "VPN down for the office",
                    "next_steps": ["Check the concentrator"],
                },
            ]

        def complete_json(self, system, user):
            return self.outputs.pop(0)

    set_llm(LLM(Scripted(), attempts=2))
    ticket = _run(
        db,
        graph,
        "rahul.menon@example.com",
        "How do I fix the badge reader, it is down for all users",
    )
    assert ticket.route == "knowledge"
    assert ticket.action == "escalate"
    assert ticket.severity == "sev2"
    events = [event.event for event in list_audit(ticket.id)]
    assert events.count("routed") == 2


def test_grant_is_recorded(db, graph):
    ticket = _run(db, graph, "kabir.joshi@example.com", "Please provision Salesforce for me")
    from foreman.services.directory import get_employee

    employee = get_employee("kabir.joshi@example.com")
    assert employee is not None
    assert "salesforce-sales" in current_grants(employee.id)
    assert ticket.status == "resolved"
