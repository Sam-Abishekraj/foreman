from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class EntitlementFact:
    key: str
    system: str
    name: str
    privileged: bool


@dataclass(frozen=True)
class Decision:
    action: Literal["grant", "needs-approval", "deny"]
    reason: str


def decide(
    entitlement_key: str,
    role_keys: set[str],
    already_granted: set[str],
    catalog: dict[str, EntitlementFact],
) -> Decision:
    """Decide a grant from the catalog and the requester's role.

    The model only proposes `entitlement_key`. This function is the policy.
    A privileged key is never returned as `grant`.
    """
    key = (entitlement_key or "").strip().lower()
    ent = catalog.get(key)
    if ent is None:
        return Decision("deny", "No matching entitlement")
    if key not in role_keys:
        return Decision("deny", f"Role does not include {key}")
    if key in already_granted:
        return Decision("deny", "Already granted")
    if ent.privileged:
        return Decision("needs-approval", f"{key} is privileged")
    return Decision("grant", f"Role includes {key}")
