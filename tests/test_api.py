from fastapi.testclient import TestClient

from foreman.api.main import app


def test_intake_queues_and_returns(db, monkeypatch):
    called = {}

    def delay(ticket_id):
        called["id"] = ticket_id

    monkeypatch.setattr("foreman.api.main.process_ticket.delay", delay)
    with TestClient(app) as client:
        response = client.post(
            "/tickets",
            json={
                "requester_email": "arjun.shah@example.com",
                "body": "I need access to the finance Jira project",
            },
        )
        assert response.status_code == 202
        body = response.json()
        assert body["status"] == "queued"
        assert called["id"] == body["id"]
        listed = client.get("/tickets")
        assert listed.status_code == 200
        assert listed.json()[0]["id"] == body["id"]
