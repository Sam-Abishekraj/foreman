from __future__ import annotations

from langgraph.types import interrupt

from foreman.errors import OutputError
from foreman.graph.state import TicketState
from foreman.llm.provider import get_llm
from foreman.llm.schemas import (
    AccessParse,
    Handoff,
    IncidentAssessment,
    KnowledgeAnswer,
    RouteDecision,
)
from foreman.policy.engine import decide
from foreman.services import directory, tickets

ROUTE_SYSTEM = """TASK: route
You route internal IT tickets for Foreman.
Choose one route:
- access: the person wants a system, role, or permission
- incident: something is broken, slow, or unavailable
- knowledge: they ask how to do something
- escalate: the message is too thin to choose
A how-to is knowledge even if it mentions access, unless they also report an outage.
Return JSON {"route": "access|incident|knowledge|escalate", "reason": "short"}.
"""

HANDOFF_SYSTEM = """TASK: handoff
No knowledge article matched. Say where the ticket should go next.
Return JSON {"route": "access|incident|escalate", "reason": "short"}.
Do not choose knowledge.
"""

ACCESS_SYSTEM = """TASK: access
Extract the entitlement being requested. Use only a key from the catalog summary.
If nothing matches, use an empty entitlement_key.
Return JSON {"entitlement_key": "key-or-empty", "justification": "short"}.
"""

INCIDENT_SYSTEM = """TASK: incident
Rate the incident. sev1 is a full outage or data loss. sev2 is widespread or blocking
a team. sev3 is one person or intermittent. sev4 is cosmetic.
Return JSON {"severity": "sev1|sev2|sev3|sev4", "component": "short",
"summary": "one sentence", "next_steps": ["...", "..."]}.
"""

KNOWLEDGE_SYSTEM = """TASK: knowledge
Answer only from the passages. Cite a passage title. If the passages do not answer
the question, set confident to false.
Return JSON {"answer": "...", "citations": ["title"], "confident": true}.
"""

CATALOG_SUMMARY = (
    "jira-eng, jira-finance, jira-it, jira-support, vpn-standard, vpn-admin, "
    "github-eng-write, github-admin, aws-read, aws-prod-admin, salesforce-sales, "
    "payroll-read, prod-db-read, slack-eng, slack-general, zoom, okta-admin, "
    "pagerduty-oncall"
)


def supervisor(state: TicketState) -> dict:
    attempt = int(state.get("attempt") or 0) + 1
    hinted = state.get("handoff_route") or ""
    if hinted in {"access", "incident", "knowledge", "escalate"}:
        chosen = hinted
        reason = state.get("route_reason") or "Specialist handed this ticket back."
    elif attempt > 3:
        chosen = "escalate"
        reason = "Stopped after three routing attempts."
    else:
        try:
            decision = get_llm().complete(RouteDecision, ROUTE_SYSTEM, _request(state["body"]))
        except OutputError as exc:
            return _bad_output(state, attempt, exc)
        chosen = decision.route
        reason = decision.reason
    if attempt > 3:
        chosen = "escalate"
        reason = "Stopped after three routing attempts."
    tickets.audit(
        state["ticket_id"],
        "supervisor",
        "routed",
        f"supervisor:{attempt}",
        summary=f"Route {chosen}. {reason}",
        route=chosen,
        reason=reason,
        attempt=attempt,
    )
    update = {
        "attempt": attempt,
        "active_route": chosen,
        "route_reason": reason,
        "handoff_route": "",
    }
    if not state.get("route"):
        update["route"] = chosen
    if chosen == "escalate" and not state.get("action"):
        update["action"] = "escalate"
    return update


def access(state: TicketState) -> dict:
    employee = directory.get_employee(state["requester_email"])
    attempt = int(state.get("attempt") or 1)
    if employee is None or not employee.active:
        tickets.audit(
            state["ticket_id"],
            "directory",
            "lookup",
            f"directory:{attempt}",
            summary=f"No active employee for {state['requester_email']}.",
            email=state["requester_email"],
        )
        return {
            "action": "deny",
            "policy_reason": "Unknown requester",
            "final_response": "Denied: unknown requester.",
        }
    tickets.audit(
        state["ticket_id"],
        "directory",
        "lookup",
        f"directory:{attempt}",
        summary=f"{employee.name}, {employee.role_name}, {employee.department}.",
        email=employee.email,
        role=employee.role_id,
        department=employee.department,
    )
    user = (
        f"department: {employee.department}\n"
        f"role: {employee.role_id}\n"
        f"catalog: {CATALOG_SUMMARY}\n"
        f"request: {state['body']}"
    )
    try:
        parsed = get_llm().complete(AccessParse, ACCESS_SYSTEM, user)
    except OutputError as exc:
        return _bad_output(state, attempt, exc)
    key = parsed.entitlement_key.strip().lower()
    tickets.audit(
        state["ticket_id"],
        "access",
        "parsed",
        f"access:{attempt}",
        summary=f"Parsed entitlement {key or '(none)'}.",
        entitlement_key=key,
        justification=parsed.justification,
    )
    facts = directory.catalog()
    decision = decide(
        key,
        directory.role_entitlements(employee.role_id),
        directory.current_grants(employee.id),
        facts,
    )
    name = facts[key].name if key in facts else key or "unknown"
    tickets.audit(
        state["ticket_id"],
        "policy",
        "decided",
        f"policy:{attempt}",
        summary=f"{decision.action} for {name}. {decision.reason}",
        action=decision.action,
        entitlement_key=key,
        reason=decision.reason,
    )
    if decision.action == "needs-approval":
        message = f"Waiting for approval to grant {name}. {decision.reason}."
    elif decision.action == "grant":
        message = f"Grant {name} to {employee.email}."
    else:
        message = f"Denied: {decision.reason}."
    return {
        "entitlement_key": key,
        "justification": parsed.justification,
        "action": decision.action,
        "policy_reason": decision.reason,
        "final_response": message,
    }


def approval(state: TicketState) -> dict:
    approval_id = tickets.ensure_approval(
        state["ticket_id"],
        state.get("entitlement_key") or "",
        state["requester_email"],
        state.get("policy_reason") or "",
    )
    tickets.audit(
        state["ticket_id"],
        "approval",
        "requested",
        "approval.requested",
        summary=f"Approval requested for {state.get('entitlement_key')}.",
        approval_id=approval_id,
        entitlement_key=state.get("entitlement_key"),
    )
    # Side effects above this line run again on resume. The grant stays in a later node.
    decision = interrupt(
        {
            "approval_id": approval_id,
            "ticket_id": state["ticket_id"],
            "entitlement_key": state.get("entitlement_key"),
        }
    )
    status = decision.get("status") if isinstance(decision, dict) else None
    if status not in {"approved", "rejected"}:
        status = "rejected"
    if isinstance(decision, dict):
        decided_by = str(decision.get("decided_by") or "unknown")
        reason = str(decision.get("reason") or "")
    else:
        decided_by = "unknown"
        reason = ""
    tickets.record_approval(approval_id, status, decided_by, reason)
    tickets.audit(
        state["ticket_id"],
        "approval",
        "decided",
        "approval.decided",
        summary=f"{decided_by} {status}.",
        status=status,
        decided_by=decided_by,
        reason=reason,
    )
    if status == "approved":
        return {"approval_id": approval_id, "approval_status": "approved"}
    return {
        "approval_id": approval_id,
        "approval_status": "rejected",
        "action": "deny",
        "final_response": f"Denied: approval rejected by {decided_by}.",
    }


def commit_grant(state: TicketState) -> dict:
    """Write the grant. Privileged keys require approval_status=approved."""
    employee = directory.get_employee(state["requester_email"])
    key = (state.get("entitlement_key") or "").strip().lower()
    if employee is None:
        return {"action": "deny", "final_response": "Denied: unknown requester."}
    facts = directory.catalog()
    decision = decide(
        key,
        directory.role_entitlements(employee.role_id),
        directory.current_grants(employee.id),
        facts,
    )
    ent = facts.get(key)
    privileged = bool(ent.privileged) if ent else False
    approved = state.get("approval_status") == "approved"
    if decision.action == "deny" or (privileged and not approved):
        reason = decision.reason if decision.action == "deny" else "Privileged grant blocked"
        tickets.audit(
            state["ticket_id"],
            "directory",
            "grant_blocked",
            "directory.grant",
            summary=f"Grant blocked. {reason}.",
            entitlement_key=key,
            reason=reason,
        )
        action = "deny" if decision.action == "deny" else "needs-approval"
        return {"action": action, "final_response": f"Not granted: {reason}."}
    wrote = directory.grant(employee.id, key, state["ticket_id"])
    name = ent.name if ent else key
    tickets.audit(
        state["ticket_id"],
        "directory",
        "granted",
        "directory.grant",
        summary=f"Granted {name} to {employee.email}.",
        entitlement_key=key,
        wrote=wrote,
    )
    via = " after approval" if approved else ""
    return {
        "action": "grant",
        "final_response": f"Granted {name} to {employee.email}{via}.",
    }


def incident(state: TicketState) -> dict:
    attempt = int(state.get("attempt") or 1)
    try:
        assessment = get_llm().complete(
            IncidentAssessment, INCIDENT_SYSTEM, _request(state["body"])
        )
    except OutputError as exc:
        return _bad_output(state, attempt, exc)
    from foreman.memory.store import get_memory

    similar = get_memory().search_incidents(state["body"])
    similar_text = (
        ", ".join(f"{item.get('title')} ({item.get('severity')})" for item in similar)
        or "none close"
    )
    tickets.audit(
        state["ticket_id"],
        "incident",
        "assessed",
        f"incident:{attempt}",
        summary=(f"{assessment.severity} on {assessment.component}. {assessment.summary}"),
        severity=assessment.severity,
        component=assessment.component,
        next_steps=assessment.next_steps,
    )
    tickets.audit(
        state["ticket_id"],
        "memory",
        "incidents",
        f"memory.incidents:{attempt}",
        summary=f"Similar incidents: {similar_text}.",
        hits=similar,
    )
    steps = "\n".join(f"- {step}" for step in assessment.next_steps)
    message = f"{assessment.summary}\n\nNext steps:\n{steps}"
    if similar:
        lines = "\n".join(f"- {item.get('title')} ({item.get('severity')})" for item in similar)
        message += f"\n\nSimilar incidents:\n{lines}"
    action = "escalate" if assessment.severity in {"sev1", "sev2"} else "answer"
    return {
        "severity": assessment.severity,
        "component": assessment.component,
        "summary": assessment.summary,
        "next_steps": list(assessment.next_steps),
        "action": action,
        "final_response": message,
        "route_reason": f"{assessment.severity} {assessment.component}",
    }


def knowledge(state: TicketState) -> dict:
    attempt = int(state.get("attempt") or 1)
    from foreman.memory.store import get_memory

    store = get_memory()
    hits = store.search_articles(state["body"])
    close = [hit for hit in hits if float(hit["distance"]) <= store.max_distance]
    titles = ", ".join(hit["title"] for hit in close) or "none"
    tickets.audit(
        state["ticket_id"],
        "memory",
        "articles",
        f"memory.articles:{attempt}",
        summary=f"KB hits: {titles}.",
        hits=[{"title": hit["title"], "distance": hit["distance"]} for hit in hits],
    )
    if not close:
        try:
            handoff = get_llm().complete(Handoff, HANDOFF_SYSTEM, _request(state["body"]))
            hop = handoff.route
            reason = handoff.reason
        except OutputError as exc:
            return _bad_output(state, attempt, exc)
        return {
            "confident": False,
            "handoff_route": hop,
            "route_reason": reason,
        }
    passages = []
    for hit in close:
        body = " ".join(str(hit.get("body") or "").split())
        passages.append(f"CITATION: {hit['title']}\nBODY: {body}")
    user = _request(state["body"]) + "\n\nPASSAGES:\n" + "\n".join(passages)
    try:
        answer = get_llm().complete(KnowledgeAnswer, KNOWLEDGE_SYSTEM, user)
    except OutputError as exc:
        return _bad_output(state, attempt, exc)
    matched = [hit for hit in close if hit["title"] in answer.citations]
    if not answer.confident or not matched:
        return {
            "confident": False,
            "handoff_route": "escalate",
            "route_reason": "The answer was not grounded in a retrieved article.",
        }
    chosen = matched[0]
    citations = [hit["title"] for hit in matched]
    text = str(chosen.get("body") or answer.answer)
    source_lines = "\n".join(f"- {title}" for title in citations)
    tickets.audit(
        state["ticket_id"],
        "knowledge",
        "answered",
        f"knowledge:{attempt}",
        summary=f"Answered from {', '.join(citations)}.",
        citations=citations,
    )
    return {
        "confident": True,
        "answer": text,
        "citations": citations,
        "action": "answer",
        "final_response": f"{text}\n\nSources:\n{source_lines}",
    }


def escalate(state: TicketState) -> dict:
    reason = state.get("final_response") or state.get("route_reason") or "Escalated to on-call."
    if state.get("severity") in {"sev1", "sev2"}:
        reason = state.get("final_response") or reason
    tickets.ensure_escalation(
        state["ticket_id"],
        state.get("severity"),
        state.get("component"),
        reason[:2000],
    )
    tickets.audit(
        state["ticket_id"],
        "escalation",
        "opened",
        "escalation",
        summary="Opened an on-call escalation.",
        severity=state.get("severity"),
        component=state.get("component"),
    )
    return {"action": "escalate", "final_response": reason}


def finish(state: TicketState) -> dict:
    if state.get("final_response"):
        return {}
    return {"final_response": "Closed."}


def choose_route(state: TicketState) -> str:
    return state.get("active_route") or state.get("route") or "escalate"


def after_access(state: TicketState) -> str:
    action = state.get("action")
    if action == "needs-approval":
        return "approval"
    if action == "grant":
        return "commit_grant"
    if action == "escalate":
        return "escalate"
    return "finish"


def after_approval(state: TicketState) -> str:
    if state.get("approval_status") == "approved":
        return "commit_grant"
    return "finish"


def after_incident(state: TicketState) -> str:
    if state.get("action") == "escalate" or state.get("severity") in {"sev1", "sev2"}:
        return "escalate"
    return "finish"


def after_knowledge(state: TicketState) -> str:
    if state.get("confident"):
        return "finish"
    hop = state.get("handoff_route") or "escalate"
    if hop in {"access", "incident"} and int(state.get("attempt") or 0) < 2:
        return "supervisor"
    return "escalate"


def _request(body: str) -> str:
    return f"request: {body.strip()}"


def _bad_output(state: TicketState, attempt: int, exc: OutputError) -> dict:
    message = f"Model output failed validation: {exc}"
    tickets.audit(
        state["ticket_id"],
        "supervisor",
        "invalid_output",
        f"invalid:{attempt}",
        summary=message[:500],
    )
    update: dict = {
        "active_route": "escalate",
        "handoff_route": "escalate",
        "action": "escalate",
        "route_reason": message[:400],
        "final_response": "Escalated because the model output failed validation.",
    }
    if not state.get("route"):
        update["route"] = "escalate"
    return update
