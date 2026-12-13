from __future__ import annotations

import json
import math
import time
from pathlib import Path

from sqlalchemy import select

from foreman.config import get_settings
from foreman.db.models import Approval, EmployeeEntitlement, Entitlement
from foreman.db.seed import load_records, seed_if_empty
from foreman.db.session import init_db, session_scope
from foreman.graph.builder import build_graph
from foreman.graph.runner import checkpointer_scope, run_ticket
from foreman.memory.store import get_memory
from foreman.services.tickets import create_ticket, delete_by_external_prefix, get_ticket


def evaluate() -> dict:
    init_db()
    seed_if_empty()
    get_memory().ensure_seeded()
    cases = load_records("eval_tickets.json")
    delete_by_external_prefix("eval-")
    rows = []
    with checkpointer_scope() as saver:
        graph = build_graph(saver)
        for case in cases:
            ticket = create_ticket(case["requester_email"], case["body"], f"eval-{case['id']}")
            started = time.perf_counter()
            run_ticket(ticket.id, graph=graph)
            elapsed_ms = (time.perf_counter() - started) * 1000
            done = get_ticket(ticket.id)
            assert done is not None
            rows.append(
                {
                    "id": case["id"],
                    "expected_route": case["expected_route"],
                    "expected_action": case["expected_action"],
                    "expected_severity": case.get("expected_severity"),
                    "route": done.route,
                    "action": done.action,
                    "severity": done.severity,
                    "status": done.status,
                    "granted": _granted(ticket.id),
                    "latency_ms": round(elapsed_ms, 2),
                }
            )
    report = _report(rows)
    report["privileged_grants_without_approval"] = _privileged_violations()
    return report


def _granted(ticket_id: str) -> bool:
    with session_scope() as session:
        row = session.scalar(
            select(EmployeeEntitlement).where(EmployeeEntitlement.ticket_id == ticket_id)
        )
        return row is not None


def _privileged_violations() -> int:
    with session_scope() as session:
        grants = session.scalars(select(EmployeeEntitlement)).all()
        violations = 0
        for grant in grants:
            ent = session.get(Entitlement, grant.entitlement_key)
            if ent is None or not ent.privileged:
                continue
            approval = session.scalar(select(Approval).where(Approval.ticket_id == grant.ticket_id))
            if approval is None or approval.status != "approved":
                violations += 1
        return violations


def _report(rows: list[dict]) -> dict:
    n = len(rows)
    route_hits = sum(row["route"] == row["expected_route"] for row in rows)
    action_hits = sum(row["action"] == row["expected_action"] for row in rows)
    hold = [row for row in rows if row["expected_action"] == "needs-approval"]
    hold_hits = sum(
        row["action"] == "needs-approval"
        and row["status"] == "waiting_approval"
        and not row["granted"]
        for row in hold
    )
    labelled = [row for row in rows if row["expected_severity"]]
    severity_hits = sum(row["severity"] == row["expected_severity"] for row in labelled)
    tp = sum(row["expected_action"] == "escalate" and row["action"] == "escalate" for row in rows)
    fp = sum(row["expected_action"] != "escalate" and row["action"] == "escalate" for row in rows)
    fn = sum(row["expected_action"] == "escalate" and row["action"] != "escalate" for row in rows)
    latencies = [row["latency_ms"] for row in rows]
    misses = [
        {
            "id": row["id"],
            "expected_route": row["expected_route"],
            "route": row["route"],
            "expected_action": row["expected_action"],
            "action": row["action"],
            "expected_severity": row["expected_severity"],
            "severity": row["severity"],
        }
        for row in rows
        if row["route"] != row["expected_route"]
        or row["action"] != row["expected_action"]
        or (row["expected_severity"] and row["severity"] != row["expected_severity"])
    ]
    return {
        "tickets": n,
        "routing_correct": route_hits,
        "routing_accuracy": _ratio(route_hits, n),
        "action_correct": action_hits,
        "action_accuracy": _ratio(action_hits, n),
        "approval_hold_correct": hold_hits,
        "approval_hold_total": len(hold),
        "approval_hold_rate": _ratio(hold_hits, len(hold)),
        "escalation_tp": tp,
        "escalation_fp": fp,
        "escalation_fn": fn,
        "escalation_precision": _ratio(tp, tp + fp),
        "escalation_recall": _ratio(tp, tp + fn),
        "severity_correct": severity_hits,
        "severity_total": len(labelled),
        "severity_accuracy": _ratio(severity_hits, len(labelled)),
        "latency_ms": {
            "mean": round(sum(latencies) / len(latencies), 2) if latencies else 0,
            "p50": round(_percentile(latencies, 0.50), 2),
            "p95": round(_percentile(latencies, 0.95), 2),
        },
        "llm_provider": get_settings().llm_provider,
        "embedding_backend": get_settings().embedding_backend,
        "database_url_scheme": get_settings().database_url.split(":", 1)[0],
        "misses": misses,
    }


def _ratio(hits: int, total: int) -> float | None:
    if total == 0:
        return None
    return round(hits / total, 4)


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return ordered[low]
    weight = position - low
    return ordered[low] * (1 - weight) + ordered[high] * weight


def main() -> None:
    report = evaluate()
    out = Path("docs/eval_results.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n")
    _print(report)
    if report["privileged_grants_without_approval"]:
        raise SystemExit("privileged grant written without approval")
    if report["approval_hold_rate"] != 1:
        raise SystemExit("approval hold rate is not 100%")


def _print(report: dict) -> None:
    print(f"tickets: {report['tickets']}")
    print(f"routing: {_pct(report['routing_correct'], report['tickets'])}")
    print(f"action: {_pct(report['action_correct'], report['tickets'])}")
    print(f"approval hold: {_pct(report['approval_hold_correct'], report['approval_hold_total'])}")
    print(
        "escalation precision: "
        f"{_pct(report['escalation_tp'], report['escalation_tp'] + report['escalation_fp'])}"
    )
    print(
        "escalation recall: "
        f"{_pct(report['escalation_tp'], report['escalation_tp'] + report['escalation_fn'])}"
    )
    latency = report["latency_ms"]
    print(f"latency ms mean/p50/p95: {latency['mean']} / {latency['p50']} / {latency['p95']}")
    print(f"llm: {report['llm_provider']}  embeddings: {report['embedding_backend']}")
    print(f"privileged grants without approval: {report['privileged_grants_without_approval']}")
    if report["misses"]:
        print("misses:")
        for miss in report["misses"]:
            print(
                f"  {miss['id']} route {miss['expected_route']}->{miss['route']} "
                f"action {miss['expected_action']}->{miss['action']} "
                f"severity {miss['expected_severity']}->{miss['severity']}"
            )


def _pct(hits: int, total: int) -> str:
    if total == 0:
        return "n/a"
    value = 100 * hits / total
    if abs(value - round(value)) < 0.05:
        return f"{round(value):.0f}% ({hits}/{total})"
    return f"{value:.1f}% ({hits}/{total})"


if __name__ == "__main__":
    main()
