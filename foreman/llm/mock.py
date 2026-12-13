from __future__ import annotations

import re

_HOWTO = (
    "how do i",
    "how to",
    "how can i",
    "where do i",
    "where can i",
    "what is the process",
    "walk me through",
    "steps to",
)
_HARD_OUTAGE = (
    "outage",
    "dropping",
    "degraded",
    "unavailable",
    "all users",
    "is down",
    "are down",
    "cannot connect",
    "can't connect",
    "data loss",
    "timing out",
    "timed out",
)
_ACCESS_PHRASES = (
    ("need access", 5),
    ("needs access", 5),
    ("request access", 4),
    ("can i get", 3),
    ("could i get", 3),
    ("grant me", 4),
    ("add me", 4),
    ("provision", 4),
    ("permission", 3),
    ("permissions", 3),
    ("access to", 4),
)
_INCIDENT_PHRASES = (
    ("outage", 5),
    ("dropping", 4),
    ("degraded", 4),
    ("unavailable", 4),
    ("is down", 4),
    ("are down", 4),
    ("can't connect", 4),
    ("cannot connect", 4),
    ("data loss", 5),
    ("all users", 3),
    ("timeout", 3),
    ("timed out", 3),
    ("timing out", 3),
    ("latency", 3),
    ("intermittent", 3),
    ("broken", 3),
    ("failing", 3),
    ("incident", 4),
    ("since this morning", 2),
    ("keeps", 2),
    ("slow", 2),
    ("error", 2),
)
_KNOWLEDGE_PHRASES = (
    ("how do i", 5),
    ("how to", 5),
    ("how can i", 5),
    ("where do i", 4),
    ("where can i", 4),
    ("what is the process", 4),
    ("walk me through", 4),
    ("steps to", 3),
    ("instructions", 2),
)
_SYSTEM_NOUNS = (
    "jira",
    "vpn",
    "github",
    "aws",
    "salesforce",
    "sfdc",
    "zoom",
    "slack",
    "payroll",
    "okta",
    "pagerduty",
    "database",
    "anyconnect",
)
_ASK = (
    "i need",
    "give me",
    "grant me",
    "add me",
    "provision",
    "can i get",
    "could i get",
    "access",
)
_SEV1 = (
    "complete outage",
    "total outage",
    "full outage",
    "all users",
    "nobody can",
    "data loss",
    "site is down",
    "production is down",
    "sev1",
    "sev 1",
)
_SEV2 = (
    "keeps dropping",
    "many users",
    "multiple users",
    "degraded",
    "widespread",
    "since this morning",
    "sev2",
    "sev 2",
)
_SEV3 = (
    "intermittent",
    "sometimes",
    "just me",
    "only me",
    "for me",
    "my laptop",
    "one user",
)
_COMPONENTS = (
    ("vpn", "vpn"),
    ("anyconnect", "vpn"),
    ("wireguard", "vpn"),
    ("okta", "okta"),
    ("mfa", "okta"),
    ("2fa", "okta"),
    ("sso", "okta"),
    ("jira", "jira"),
    ("github", "github"),
    ("wi-fi", "wifi"),
    ("wifi", "wifi"),
    ("wireless", "wifi"),
    ("outlook", "email"),
    ("gmail", "email"),
    ("email", "email"),
    ("payroll", "payroll"),
    ("payslip", "payroll"),
    ("slack", "slack"),
    ("zoom", "zoom"),
    ("aws", "aws"),
    ("postgres", "database"),
    ("database", "database"),
    ("salesforce", "salesforce"),
    ("sfdc", "salesforce"),
    ("laptop", "laptop"),
    ("macbook", "laptop"),
    ("printer", "printer"),
)
_STEPS = {
    "vpn": [
        "Check whether the drop is one person or the whole office",
        "Ask for the client error and the time it started",
        "If it is widespread, page the network on-call",
    ],
    "okta": [
        "Check the Okta system log for that user",
        "See whether sign-in is failing for one person or the tenant",
        "Have them try a private window before resetting MFA",
    ],
    "jira": [
        "Check the status page and whether it is one project or all of Jira",
        "Capture a request id from a failing page",
    ],
    "github": [
        "Check githubstatus.com and whether git or the web UI is affected",
        "If Actions is the only failure, say so in the ticket",
    ],
    "email": [
        "Check whether Outlook and webmail both fail",
        "Ask if mail is delayed or bouncing",
    ],
    "wifi": [
        "Ask which office and whether a cable works",
        "Have them forget the network and rejoin once",
    ],
    "aws": [
        "Check the AWS health dashboard for the account's region",
        "Note whether it is the console or a workload",
    ],
    "payroll": [
        "Say whether pay runs or only the portal is affected",
        "Do not ask the requester to share salary figures in the ticket",
    ],
    "slack": [
        "Check the Slack status page",
        "Ask if it is login, messages, or notifications",
    ],
    "zoom": [
        "Ask if the client or the browser is failing",
        "Have them rejoin the meeting once",
    ],
    "salesforce": [
        "Check the Salesforce trust site for the pod",
        "Ask which page is slow or blocked",
    ],
    "database": [
        "Note the database name and whether it is reads or writes",
        "Do not ask for a production password in the ticket",
    ],
    "laptop": [
        "Ask for the asset tag and what changed today",
        "Try a reboot before reimaging",
    ],
    "unknown": [
        "Ask when it started and whether anyone else sees it",
        "Get a screenshot before changing access",
    ],
}
_JIRA_BY_DEPT = {
    "engineering": "jira-eng",
    "finance": "jira-finance",
    "it": "jira-it",
    "support": "jira-support",
}
_ACCESS_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("aws", "prod"), "aws-prod-admin"),
    (("aws", "production"), "aws-prod-admin"),
    (("aws", "admin"), "aws-prod-admin"),
    (("production", "database"), "prod-db-read"),
    (("production", "db"), "prod-db-read"),
    (("prod", "database"), "prod-db-read"),
    (("prod", "db"), "prod-db-read"),
    (("okta", "admin"), "okta-admin"),
    (("vpn", "admin"), "vpn-admin"),
    (("vpn", "console"), "vpn-admin"),
    (("github", "admin"), "github-admin"),
    (("github", "owner"), "github-admin"),
    (("payroll",), "payroll-read"),
    (("payslip",), "payroll-read"),
    (("pagerduty",), "pagerduty-oncall"),
    (("on-call", "admin"), "pagerduty-oncall"),
    (("oncall",), "pagerduty-oncall"),
    (("finance", "jira"), "jira-finance"),
    (("finance", "board"), "jira-finance"),
    (("engineering", "jira"), "jira-eng"),
    (("support", "jira"), "jira-support"),
    (("salesforce",), "salesforce-sales"),
    (("sfdc",), "salesforce-sales"),
    (("engineering", "slack"), "slack-eng"),
    (("zoom",), "zoom"),
    (("aws",), "aws-read"),
    (("vpn",), "vpn-standard"),
    (("anyconnect",), "vpn-standard"),
    (("github",), "github-eng-write"),
    (("slack",), "slack-dept"),
    (("jira",), "jira-dept"),
)
ROUTE_REASON = {
    "access": "The message asks for a system or permission.",
    "incident": "The message reports something broken or degraded.",
    "knowledge": "The message asks how to do something.",
    "escalate": "Not enough signal to pick a specialist.",
}


def _has(text: str, phrase: str) -> bool:
    if " " in phrase or "-" in phrase:
        return phrase in text
    return re.search(rf"\b{re.escape(phrase)}\b", text) is not None


def _score(text: str, phrases: tuple[tuple[str, int], ...]) -> int:
    return sum(weight for phrase, weight in phrases if _has(text, phrase))


def classify(text: str) -> str:
    """Rules baseline used when LLM_PROVIDER=mock. Not a trained model."""
    lowered = text.lower().strip()
    if not lowered:
        return "escalate"
    howto = any(_has(lowered, phrase) for phrase in _HOWTO)
    hard = any(_has(lowered, phrase) for phrase in _HARD_OUTAGE)
    access_score = _score(lowered, _ACCESS_PHRASES)
    incident_score = _score(lowered, _INCIDENT_PHRASES)
    knowledge_score = _score(lowered, _KNOWLEDGE_PHRASES)
    noun = any(_has(lowered, item) for item in _SYSTEM_NOUNS)
    asked = any(phrase in lowered for phrase in _ASK)
    accessish = access_score >= 3 or (noun and asked)
    if howto and not hard:
        return "knowledge"
    if hard or (incident_score >= 3 and incident_score >= access_score):
        return "incident"
    if accessish:
        return "access"
    if knowledge_score >= 3:
        return "knowledge"
    if incident_score >= 2 and incident_score > access_score:
        return "incident"
    return "escalate"


def parse_access(text: str, department: str) -> dict[str, str]:
    lowered = text.lower()
    key = ""
    for tokens, entitlement in _ACCESS_RULES:
        if all(_has(lowered, token) for token in tokens):
            key = entitlement
            break
    if key == "jira-dept":
        key = _JIRA_BY_DEPT.get(department, "")
    elif key == "slack-dept":
        key = "slack-eng" if department == "engineering" else "slack-general"
    justification = text.strip()[:300] or "Access request"
    return {"entitlement_key": key, "justification": justification}


def assess_incident(text: str) -> dict:
    lowered = text.lower()
    if any(phrase in lowered for phrase in _SEV1):
        severity = "sev1"
    elif any(phrase in lowered for phrase in _SEV2):
        severity = "sev2"
    elif any(phrase in lowered for phrase in _SEV3):
        severity = "sev3"
    else:
        severity = "sev3"
    component = "unknown"
    for needle, name in _COMPONENTS:
        if _has(lowered, needle):
            component = name
            break
    steps = list(_STEPS.get(component, _STEPS["unknown"]))
    summary = text.strip().replace("\n", " ")[:240]
    return {
        "severity": severity,
        "component": component,
        "summary": summary or "Incident report",
        "next_steps": steps[:3],
    }


def answer_from_passages(user: str) -> dict:
    citations = re.findall(r"^CITATION: (.+)$", user, re.M)
    bodies = re.findall(r"^BODY: (.+)$", user, re.M)
    if not citations or not bodies:
        return {"answer": "", "citations": [], "confident": False}
    return {"answer": bodies[0], "citations": citations[:3], "confident": True}
