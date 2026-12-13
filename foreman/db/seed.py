from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from foreman.db.models import Employee, Entitlement, Role, RoleEntitlement
from foreman.db.session import session_scope
from foreman.policy.engine import EntitlementFact
from foreman.util import data_dir


def load_directory() -> dict[str, Any]:
    return json.loads((data_dir() / "directory.json").read_text())


def load_records(name: str) -> list[dict[str, Any]]:
    return json.loads((data_dir() / name).read_text())


def catalog_from_directory(directory: dict[str, Any] | None = None) -> dict[str, EntitlementFact]:
    directory = directory or load_directory()
    return {
        item["key"]: EntitlementFact(
            key=item["key"],
            system=item["system"],
            name=item["name"],
            privileged=bool(item["privileged"]),
        )
        for item in directory["entitlements"]
    }


def role_keys_from_directory(directory: dict[str, Any] | None = None) -> dict[str, set[str]]:
    directory = directory or load_directory()
    return {role["id"]: set(role["entitlements"]) for role in directory["roles"]}


def seed_if_empty() -> None:
    with session_scope() as session:
        existing = session.scalar(select(func.count()).select_from(Role))
        if existing:
            return
        directory = load_directory()
        try:
            for role in directory["roles"]:
                session.add(Role(id=role["id"], name=role["name"]))
            for item in directory["entitlements"]:
                session.add(
                    Entitlement(
                        key=item["key"],
                        system=item["system"],
                        name=item["name"],
                        privileged=bool(item["privileged"]),
                        description=item.get("description", ""),
                    )
                )
            session.flush()
            for role in directory["roles"]:
                for key in role["entitlements"]:
                    session.add(RoleEntitlement(role_id=role["id"], entitlement_key=key))
            for person in directory["employees"]:
                session.add(
                    Employee(
                        email=person["email"].lower(),
                        name=person["name"],
                        department=person["department"],
                        role_id=person["role"],
                        active=True,
                    )
                )
            session.flush()
        except IntegrityError:
            session.rollback()
