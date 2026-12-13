from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from foreman.db.models import (
    Approval,
    AuditLog,
    Employee,
    EmployeeEntitlement,
    Entitlement,
    Escalation,
    Ticket,
)
from foreman.db.session import session_scope
from foreman.util import utcnow

TERMINAL = {"resolved", "denied", "escalated", "failed"}


@dataclass(frozen=True)
class TicketView:
    id: str
    external_key: str | None
    requester_email: str
    requester_name: str
    body: str
    status: str
    route: str | None
    action: str | None
    severity: str | None
    component: str | None
    response: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class AuditView:
    id: int
    actor: str
    event: str
    summary: str
    payload: dict
    created_at: datetime


@dataclass(frozen=True)
class ApprovalView:
    id: str
    ticket_id: str
    requester_email: str
    requester_name: str
    body: str
    entitlement_key: str
    entitlement_name: str
    system: str
    privileged: bool
    status: str
    reason: str
    requested_by: str
    decided_by: str | None
    created_at: datetime


@dataclass(frozen=True)
class EscalationView:
    id: str
    ticket_id: str
    requester_email: str
    requester_name: str
    body: str
    severity: str | None
    component: str | None
    reason: str
    status: str
    created_at: datetime


def create_ticket(email: str, body: str, external_key: str | None = None) -> TicketView:
    with session_scope() as session:
        if external_key:
            existing = session.scalar(select(Ticket).where(Ticket.external_key == external_key))
            if existing is not None:
                return _ticket_view(session, existing)
        now = utcnow()
        row = Ticket(
            id=str(uuid4()),
            external_key=external_key,
            requester_email=email.strip().lower(),
            body=body.strip(),
            status="queued",
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        session.flush()
        return _ticket_view(session, row)


def get_ticket(ticket_id: str) -> TicketView | None:
    with session_scope() as session:
        row = session.get(Ticket, ticket_id)
        if row is None:
            return None
        return _ticket_view(session, row)


def update_ticket(ticket_id: str, **fields: object) -> None:
    with session_scope() as session:
        row = session.get(Ticket, ticket_id)
        if row is None:
            raise KeyError(ticket_id)
        for key, value in fields.items():
            setattr(row, key, value)
        row.updated_at = utcnow()


def list_tickets() -> list[TicketView]:
    with session_scope() as session:
        rows = session.scalars(select(Ticket).order_by(Ticket.created_at.desc())).all()
        return [_ticket_view(session, row) for row in rows]


def audit(ticket_id: str, actor: str, event: str, dedupe_key: str, **payload: object) -> None:
    with session_scope() as session:
        existing = session.scalar(
            select(AuditLog).where(
                AuditLog.ticket_id == ticket_id,
                AuditLog.dedupe_key == dedupe_key,
            )
        )
        if existing is not None:
            return
        session.add(
            AuditLog(
                ticket_id=ticket_id,
                actor=actor,
                event=event,
                dedupe_key=dedupe_key,
                payload=payload,
                created_at=utcnow(),
            )
        )


def list_audit(ticket_id: str) -> list[AuditView]:
    with session_scope() as session:
        rows = session.scalars(
            select(AuditLog).where(AuditLog.ticket_id == ticket_id).order_by(AuditLog.id)
        ).all()
        views = []
        for row in rows:
            payload = row.payload if isinstance(row.payload, dict) else {}
            views.append(
                AuditView(
                    id=row.id,
                    actor=row.actor,
                    event=row.event,
                    summary=str(payload.get("summary") or row.event),
                    payload=payload,
                    created_at=row.created_at,
                )
            )
        return views


def ensure_approval(ticket_id: str, entitlement_key: str, requested_by: str, reason: str) -> str:
    with session_scope() as session:
        existing = session.scalar(select(Approval).where(Approval.ticket_id == ticket_id))
        if existing is not None:
            return existing.id
        approval_id = str(uuid4())
        session.add(
            Approval(
                id=approval_id,
                ticket_id=ticket_id,
                entitlement_key=entitlement_key,
                status="pending",
                requested_by=requested_by,
                reason=reason,
                created_at=utcnow(),
            )
        )
        try:
            session.flush()
        except IntegrityError:
            session.rollback()
            existing = session.scalar(select(Approval).where(Approval.ticket_id == ticket_id))
            if existing is None:
                raise
            return existing.id
        return approval_id


def record_approval(approval_id: str, status: str, decided_by: str, reason: str) -> None:
    with session_scope() as session:
        row = session.get(Approval, approval_id)
        if row is None:
            raise KeyError(approval_id)
        if row.status in {"approved", "rejected"}:
            return
        row.status = status
        row.decided_by = decided_by
        row.reason = reason or row.reason
        row.decided_at = utcnow()


def get_approval(approval_id: str) -> ApprovalView | None:
    with session_scope() as session:
        row = session.get(Approval, approval_id)
        if row is None:
            return None
        return _approval_view(session, row)


def list_approvals(status: str | None = None) -> list[ApprovalView]:
    with session_scope() as session:
        query = select(Approval).order_by(Approval.created_at.desc())
        if status:
            query = query.where(Approval.status == status)
        return [_approval_view(session, row) for row in session.scalars(query).all()]


def ensure_escalation(
    ticket_id: str,
    severity: str | None,
    component: str | None,
    reason: str,
) -> str:
    with session_scope() as session:
        existing = session.scalar(select(Escalation).where(Escalation.ticket_id == ticket_id))
        if existing is not None:
            return existing.id
        escalation_id = str(uuid4())
        session.add(
            Escalation(
                id=escalation_id,
                ticket_id=ticket_id,
                severity=severity,
                component=component,
                reason=reason,
                status="open",
                created_at=utcnow(),
            )
        )
        try:
            session.flush()
        except IntegrityError:
            session.rollback()
            existing = session.scalar(select(Escalation).where(Escalation.ticket_id == ticket_id))
            if existing is None:
                raise
            return existing.id
        return escalation_id


def list_escalations() -> list[EscalationView]:
    with session_scope() as session:
        rows = session.scalars(select(Escalation).order_by(Escalation.created_at.desc())).all()
        views = []
        for row in rows:
            ticket = session.get(Ticket, row.ticket_id)
            name = _name(session, ticket.requester_email if ticket else "")
            views.append(
                EscalationView(
                    id=row.id,
                    ticket_id=row.ticket_id,
                    requester_email=ticket.requester_email if ticket else "",
                    requester_name=name,
                    body=ticket.body if ticket else "",
                    severity=row.severity,
                    component=row.component,
                    reason=row.reason,
                    status=row.status,
                    created_at=row.created_at,
                )
            )
        return views


def delete_by_external_prefix(prefix: str) -> None:
    """Remove a previous eval run so grants do not leak into the next one."""
    with session_scope() as session:
        rows = session.scalars(select(Ticket).where(Ticket.external_key.startswith(prefix))).all()
        ids = [row.id for row in rows]
        if not ids:
            return
        for model in (AuditLog, Approval, Escalation):
            for child in session.scalars(select(model).where(model.ticket_id.in_(ids))).all():
                session.delete(child)
        for grant in session.scalars(
            select(EmployeeEntitlement).where(EmployeeEntitlement.ticket_id.in_(ids))
        ).all():
            session.delete(grant)
        for row in rows:
            session.delete(row)


def _ticket_view(session, row: Ticket) -> TicketView:
    return TicketView(
        id=row.id,
        external_key=row.external_key,
        requester_email=row.requester_email,
        requester_name=_name(session, row.requester_email),
        body=row.body,
        status=row.status,
        route=row.route,
        action=row.action,
        severity=row.severity,
        component=row.component,
        response=row.response,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _approval_view(session, row: Approval) -> ApprovalView:
    ticket = session.get(Ticket, row.ticket_id)
    ent = session.get(Entitlement, row.entitlement_key)
    email = ticket.requester_email if ticket else row.requested_by
    return ApprovalView(
        id=row.id,
        ticket_id=row.ticket_id,
        requester_email=email,
        requester_name=_name(session, email),
        body=ticket.body if ticket else "",
        entitlement_key=row.entitlement_key,
        entitlement_name=ent.name if ent else row.entitlement_key,
        system=ent.system if ent else "",
        privileged=bool(ent.privileged) if ent else False,
        status=row.status,
        reason=row.reason,
        requested_by=row.requested_by,
        decided_by=row.decided_by,
        created_at=row.created_at,
    )


def _name(session, email: str) -> str:
    row = session.scalar(select(Employee).where(Employee.email == email))
    return row.name if row else email
