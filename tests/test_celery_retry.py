import os
import subprocess
import sys

import pytest

from foreman.errors import TransientError
from foreman.services.tickets import create_ticket, get_ticket
from foreman.worker.celery_app import celery_app
from foreman.worker.tasks import process_ticket


@pytest.fixture
def eager():
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = False
    yield
    celery_app.conf.task_always_eager = False


def test_worker_entrypoint_registers_the_task():
    env = os.environ.copy()
    env["PYTHONPATH"] = os.getcwd() + os.pathsep + env.get("PYTHONPATH", "")
    code = (
        "from foreman.worker.celery_app import celery_app\n"
        "celery_app.loader.import_default_modules()\n"
        "assert 'foreman.process_ticket' in celery_app.tasks\n"
    )
    subprocess.check_call([sys.executable, "-c", code], env=env)


def test_transient_errors_are_retried(monkeypatch, eager):
    calls = {"n": 0}

    def flaky(_ticket_id):
        calls["n"] += 1
        if calls["n"] < 3:
            raise TransientError("db blip")
        return "resolved"

    monkeypatch.setattr("foreman.worker.tasks.run_ticket", flaky)
    assert process_ticket.apply(args=["t-1"]).get() == "resolved"
    assert calls["n"] == 3


def test_retries_stop_at_the_cap_and_fail_the_ticket(monkeypatch, db, eager):
    calls = {"n": 0}

    def always(_ticket_id):
        calls["n"] += 1
        raise TransientError("still down")

    monkeypatch.setattr("foreman.worker.tasks.run_ticket", always)
    ticket = create_ticket("arjun.shah@example.com", "I need access to the finance Jira project")
    with pytest.raises(TransientError):
        process_ticket.apply(args=[ticket.id]).get()
    assert calls["n"] == 4
    done = get_ticket(ticket.id)
    assert done is not None
    assert done.status == "failed"


def test_other_exceptions_are_not_retried(monkeypatch, db, eager):
    calls = {"n": 0}

    def boom(_ticket_id):
        calls["n"] += 1
        raise RuntimeError("bug")

    monkeypatch.setattr("foreman.worker.tasks.run_ticket", boom)
    celery_app.conf.task_eager_propagates = True
    ticket = create_ticket("arjun.shah@example.com", "Hello")
    with pytest.raises(RuntimeError):
        process_ticket.apply(args=[ticket.id]).get()
    assert calls["n"] == 1
    done = get_ticket(ticket.id)
    assert done is not None
    assert done.status == "failed"
