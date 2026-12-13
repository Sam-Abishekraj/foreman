from __future__ import annotations

from typing import TypedDict


class TicketState(TypedDict, total=False):
    ticket_id: str
    requester_email: str
    body: str
    attempt: int
    route: str
    active_route: str
    route_reason: str
    handoff_route: str
    entitlement_key: str
    justification: str
    policy_reason: str
    approval_id: str
    approval_status: str
    severity: str
    component: str
    summary: str
    next_steps: list[str]
    answer: str
    citations: list[str]
    confident: bool
    action: str
    final_response: str
