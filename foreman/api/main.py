from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from foreman import __version__
from foreman.db.seed import seed_if_empty
from foreman.db.session import init_db
from foreman.errors import ResumeError
from foreman.graph.runner import resume_ticket, setup_checkpoint
from foreman.services.directory import list_employees
from foreman.services.tickets import (
    create_ticket,
    get_approval,
    get_ticket,
    list_approvals,
    list_audit,
    list_escalations,
    list_tickets,
    update_ticket,
)
from foreman.worker.tasks import process_ticket


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    seed_if_empty()
    setup_checkpoint()
    yield


app = FastAPI(title="Foreman", version=__version__, lifespan=lifespan)


class TicketIn(BaseModel):
    requester_email: str = Field(min_length=3, max_length=255)
    body: str = Field(min_length=1, max_length=4000)


class DecisionIn(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    decided_by: str = Field(min_length=1, max_length=120)
    reason: str = Field(default="", max_length=500)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/employees")
def employees() -> list[dict]:
    return [_json(row) for row in list_employees()]


@app.get("/tickets")
def tickets() -> list[dict]:
    return [_json(row) for row in list_tickets()]


@app.get("/tickets/{ticket_id}")
def ticket_detail(ticket_id: str) -> dict:
    ticket = get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    payload = _json(ticket)
    payload["audit"] = [_json(row) for row in list_audit(ticket_id)]
    return payload


@app.post("/tickets", status_code=202)
def intake(body: TicketIn) -> dict:
    if "@" not in body.requester_email:
        raise HTTPException(status_code=422, detail="requester_email needs an @")
    ticket = create_ticket(body.requester_email, body.body)
    try:
        process_ticket.delay(ticket.id)
    except Exception as exc:
        update_ticket(ticket.id, status="failed", response=f"Queue unavailable: {exc}")
        raise HTTPException(status_code=503, detail="Queue unavailable") from exc
    return _json(get_ticket(ticket.id))


@app.get("/approvals")
def approvals(status: str = "pending") -> list[dict]:
    return [_json(row) for row in list_approvals(status or None)]


@app.post("/approvals/{approval_id}")
def decide(approval_id: str, body: DecisionIn) -> dict:
    approval = get_approval(approval_id)
    if approval is None:
        raise HTTPException(status_code=404, detail="Approval not found")
    if approval.status != "pending":
        raise HTTPException(status_code=409, detail=f"Approval is {approval.status}")
    try:
        resume_ticket(
            approval.ticket_id,
            {
                "status": body.decision,
                "decided_by": body.decided_by,
                "reason": body.reason,
            },
        )
    except ResumeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    updated = get_approval(approval_id)
    ticket = get_ticket(approval.ticket_id)
    return {"approval": _json(updated), "ticket": _json(ticket)}


@app.get("/escalations")
def escalations() -> list[dict]:
    return [_json(row) for row in list_escalations()]


def _json(row) -> dict:
    if row is None:
        return {}
    payload = asdict(row)
    for key, value in payload.items():
        if isinstance(value, datetime):
            payload[key] = value.isoformat()
    return payload
