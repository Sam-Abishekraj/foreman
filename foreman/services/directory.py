from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select

from foreman.db.models import Employee, EmployeeEntitlement, Entitlement, Role, RoleEntitlement
from foreman.db.session import session_scope
from foreman.policy.engine import EntitlementFact
from foreman.util import utcnow


@dataclass(frozen=True)
class EmployeeView:
    id: int
    email: str
    name: str
    department: str
    role_id: str
    role_name: str
    active: bool


def get_employee(email: str) -> EmployeeView | None:
    with session_scope() as session:
        row = session.scalar(select(Employee).where(Employee.email == email.strip().lower()))
        if row is None:
            return None
        role = session.get(Role, row.role_id)
        return EmployeeView(
            id=row.id,
            email=row.email,
            name=row.name,
            department=row.department,
            role_id=row.role_id,
            role_name=role.name if role else row.role_id,
            active=row.active,
        )


def list_employees() -> list[EmployeeView]:
    with session_scope() as session:
        rows = session.scalars(select(Employee).order_by(Employee.name)).all()
        roles = {role.id: role.name for role in session.scalars(select(Role)).all()}
        return [
            EmployeeView(
                id=row.id,
                email=row.email,
                name=row.name,
                department=row.department,
                role_id=row.role_id,
                role_name=roles.get(row.role_id, row.role_id),
                active=row.active,
            )
            for row in rows
        ]


def role_entitlements(role_id: str) -> set[str]:
    with session_scope() as session:
        rows = session.scalars(
            select(RoleEntitlement.entitlement_key).where(RoleEntitlement.role_id == role_id)
        ).all()
        return set(rows)


def current_grants(employee_id: int) -> set[str]:
    with session_scope() as session:
        rows = session.scalars(
            select(EmployeeEntitlement.entitlement_key).where(
                EmployeeEntitlement.employee_id == employee_id
            )
        ).all()
        return set(rows)


def catalog() -> dict[str, EntitlementFact]:
    with session_scope() as session:
        rows = session.scalars(select(Entitlement)).all()
        return {
            row.key: EntitlementFact(
                key=row.key,
                system=row.system,
                name=row.name,
                privileged=row.privileged,
            )
            for row in rows
        }


def grant(employee_id: int, entitlement_key: str, ticket_id: str) -> bool:
    """Write a grant. Returns False if that grant already exists."""
    with session_scope() as session:
        existing = session.get(EmployeeEntitlement, (employee_id, entitlement_key))
        if existing is not None:
            return False
        session.add(
            EmployeeEntitlement(
                employee_id=employee_id,
                entitlement_key=entitlement_key,
                granted_at=utcnow(),
                ticket_id=ticket_id,
            )
        )
        return True
