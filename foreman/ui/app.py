from __future__ import annotations

import html
import os

import httpx
import streamlit as st

from foreman.config import get_settings

API = os.environ.get("API_URL") or get_settings().api_url

STATUS_COLORS = {
    "resolved": ("#e5f2ea", "#145c32"),
    "denied": ("#f8e6e6", "#8a1f1f"),
    "waiting_approval": ("#f8f1dc", "#7a5b10"),
    "escalated": ("#f3e6dc", "#8a3b12"),
    "queued": ("#e7eef6", "#1e3a5f"),
    "processing": ("#e7eef6", "#1e3a5f"),
    "failed": ("#f8e6e6", "#8a1f1f"),
    "pending": ("#f8f1dc", "#7a5b10"),
    "approved": ("#e5f2ea", "#145c32"),
    "rejected": ("#f8e6e6", "#8a1f1f"),
    "open": ("#f3e6dc", "#8a3b12"),
}


def _theme() -> None:
    st.markdown(
        """
        <style>
          header[data-testid="stHeader"] { display: none; }
          footer { display: none; }
          div[data-testid="stToolbar"] { display: none; }
          .block-container { padding-top: 1.4rem; max-width: 1080px; }
          .foreman-meta { color: #57534e; font-size: 0.92rem; }
          .chip {
            display: inline-block;
            padding: 2px 8px;
            border-radius: 999px;
            font-size: 0.82rem;
            font-weight: 600;
          }
          .trace {
            border-left: 3px solid #1f4e3d;
            padding: 0.2rem 0 0.6rem 0.8rem;
            margin: 0.2rem 0 0.4rem 0;
          }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _api(method: str, path: str, **kwargs):
    try:
        response = httpx.request(method, f"{API}{path}", timeout=30, **kwargs)
    except httpx.HTTPError as exc:
        st.error(f"API unavailable at {API}: {exc}")
        st.stop()
    if response.status_code >= 400:
        st.error(f"{response.status_code}: {response.text}")
        st.stop()
    return response.json()


def _chip(label: str, kind: str | None) -> str:
    bg, fg = STATUS_COLORS.get(kind or "", ("#eee", "#222"))
    return f"<span class='chip' style='background:{bg};color:{fg}'>{html.escape(label)}</span>"


def _stamp(value: str) -> str:
    return value.replace("T", " ")[:16] + " UTC"


def page_inbox() -> None:
    _theme()
    st.title("Foreman")
    st.caption("Internal IT desk. A supervisor routes each ticket to a specialist.")
    rows = _api("GET", "/tickets")
    counts = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Open queue", counts.get("queued", 0) + counts.get("processing", 0))
    c2.metric("Waiting approval", counts.get("waiting_approval", 0))
    c3.metric("Escalated", counts.get("escalated", 0))
    c4.metric("Resolved", counts.get("resolved", 0))
    st.subheader("Inbox")
    if not rows:
        st.info("No tickets yet.")
    for row in rows:
        left, mid, right = st.columns([2.2, 4.5, 1.6])
        left.markdown(f"**{html.escape(row['requester_name'])}**", unsafe_allow_html=True)
        left.markdown(
            f"<span class='foreman-meta'>{html.escape(row['requester_email'])}</span>",
            unsafe_allow_html=True,
        )
        mid.write(row["body"])
        bits = [_chip(row["status"].replace("_", " "), row["status"])]
        if row.get("route"):
            bits.append(_chip(row["route"], "queued"))
        if row.get("action"):
            bits.append(_chip(row["action"], row["status"]))
        right.markdown(" ".join(bits), unsafe_allow_html=True)
        st.caption(_stamp(row["created_at"]))
        st.divider()
    st.subheader("File a ticket")
    people = _api("GET", "/employees")
    labels = {f"{person['name']} ({person['email']})": person["email"] for person in people}
    with st.form("file"):
        who = st.selectbox("Requester", list(labels) or ["(no directory)"])
        body = st.text_area("What do you need?", height=80)
        submitted = st.form_submit_button("Submit")
    if submitted:
        if not body.strip() or not labels:
            st.warning("Write a request first.")
        else:
            _api(
                "POST",
                "/tickets",
                json={"requester_email": labels[who], "body": body.strip()},
            )
            st.success("Queued. The worker will pick it up.")
            st.rerun()


def page_ticket() -> None:
    _theme()
    st.title("Ticket")
    rows = _api("GET", "/tickets")
    if not rows:
        st.info("No tickets yet.")
        return
    rows = sorted(rows, key=lambda row: 0 if row.get("external_key") == "demo-vpn-sev2" else 1)
    options = {f"{row['requester_name']}: {row['body'][:72]}": row["id"] for row in rows}
    selected = st.selectbox("Open", list(options))
    detail = _api("GET", f"/tickets/{options[selected]}")
    st.markdown(f"### {html.escape(detail['body'])}", unsafe_allow_html=True)
    meta = [
        _chip(detail["status"].replace("_", " "), detail["status"]),
        _chip(detail.get("route") or "unrouted", "queued"),
    ]
    if detail.get("action"):
        meta.append(_chip(detail["action"], detail["status"]))
    if detail.get("severity"):
        kind = "escalated" if detail["severity"] in {"sev1", "sev2"} else "queued"
        meta.append(_chip(detail["severity"], kind))
    if detail.get("component"):
        meta.append(_chip(detail["component"], "queued"))
    st.markdown(" ".join(meta), unsafe_allow_html=True)
    st.markdown(
        f"<span class='foreman-meta'>{html.escape(detail['requester_name'])} · "
        f"{html.escape(detail['requester_email'])}</span>",
        unsafe_allow_html=True,
    )
    st.subheader("Outcome")
    st.write(detail.get("response") or "Still running.")
    st.subheader("Trace")
    for event in detail.get("audit") or []:
        st.markdown(
            f"<div class='trace'><strong>{html.escape(event['actor'])}</strong> "
            f"· {html.escape(event['event'])}<br>{html.escape(event['summary'])}</div>",
            unsafe_allow_html=True,
        )


def page_approvals() -> None:
    _theme()
    st.title("Approvals")
    st.caption("Privileged grants stop here until a person approves or rejects them.")
    rows = _api("GET", "/approvals?status=pending")
    if not rows:
        st.info("Nothing waiting.")
        return
    decided_by = st.text_input("Your name", value="it-oncall")
    for row in rows:
        st.markdown(f"**{html.escape(row['requester_name'])}**", unsafe_allow_html=True)
        st.write(row["body"])
        st.markdown(
            " ".join(
                [
                    _chip(row["entitlement_key"], "pending"),
                    _chip(row["system"], "queued"),
                    _chip("privileged", "escalated"),
                ]
            ),
            unsafe_allow_html=True,
        )
        st.caption(row["reason"])
        yes, no = st.columns(2)
        if yes.button("Approve", key=f"yes-{row['id']}"):
            _api(
                "POST",
                f"/approvals/{row['id']}",
                json={"decision": "approved", "decided_by": decided_by, "reason": "Approved"},
            )
            st.rerun()
        if no.button("Reject", key=f"no-{row['id']}"):
            _api(
                "POST",
                f"/approvals/{row['id']}",
                json={"decision": "rejected", "decided_by": decided_by, "reason": "Rejected"},
            )
            st.rerun()
        st.divider()


def page_escalations() -> None:
    _theme()
    st.title("Escalations")
    st.caption("sev1 and sev2 incidents, plus tickets the desk could not place.")
    rows = _api("GET", "/escalations")
    if not rows:
        st.info("No open escalations.")
        return
    for row in rows:
        st.markdown(f"**{html.escape(row['requester_name'])}**", unsafe_allow_html=True)
        st.write(row["body"])
        chips = [_chip(row["status"], row["status"])]
        if row.get("severity"):
            chips.append(_chip(row["severity"], "escalated"))
        if row.get("component"):
            chips.append(_chip(row["component"], "queued"))
        st.markdown(" ".join(chips), unsafe_allow_html=True)
        st.caption(_stamp(row["created_at"]))
        st.divider()


st.set_page_config(page_title="Foreman", layout="wide")
st.navigation(
    [
        st.Page(page_inbox, title="Inbox", default=True),
        st.Page(page_ticket, title="Ticket", url_path="ticket"),
        st.Page(page_approvals, title="Approvals", url_path="approvals"),
        st.Page(page_escalations, title="Escalations", url_path="escalations"),
    ]
).run()
