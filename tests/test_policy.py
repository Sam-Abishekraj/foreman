from foreman.db.seed import catalog_from_directory, load_directory, role_keys_from_directory
from foreman.policy.engine import decide


def test_standard_entitlement_is_granted_when_the_role_has_it():
    catalog = catalog_from_directory()
    roles = role_keys_from_directory()
    decision = decide("jira-finance", roles["finance-analyst"], set(), catalog)
    assert decision.action == "grant"


def test_privileged_entitlement_needs_approval_when_the_role_has_it():
    catalog = catalog_from_directory()
    roles = role_keys_from_directory()
    decision = decide("aws-prod-admin", roles["eng-manager"], set(), catalog)
    assert decision.action == "needs-approval"


def test_role_without_the_entitlement_is_denied():
    catalog = catalog_from_directory()
    roles = role_keys_from_directory()
    decision = decide("payroll-read", roles["engineer"], set(), catalog)
    assert decision.action == "deny"


def test_unknown_and_duplicate_grants_are_denied():
    catalog = catalog_from_directory()
    roles = role_keys_from_directory()
    assert decide("", roles["engineer"], set(), catalog).action == "deny"
    assert decide("no-such-key", roles["engineer"], set(), catalog).action == "deny"
    assert decide("zoom", roles["engineer"], {"zoom"}, catalog).action == "deny"


def test_privileged_entitlements_are_never_auto_granted():
    catalog = catalog_from_directory()
    roles = role_keys_from_directory()
    privileged = [item for item in catalog.values() if item.privileged]
    assert privileged
    failures = []
    for role, keys in roles.items():
        for item in privileged:
            decision = decide(item.key, keys, set(), catalog)
            if decision.action == "grant":
                failures.append(f"{role} {item.key}")
            if item.key in keys:
                assert decision.action == "needs-approval"
            else:
                assert decision.action == "deny"
    assert failures == []
    directory = load_directory()
    assert {item["key"] for item in directory["entitlements"] if item["privileged"]} == {
        item.key for item in privileged
    }
