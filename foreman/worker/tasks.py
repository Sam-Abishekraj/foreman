from __future__ import annotations

from foreman.errors import TransientError
from foreman.graph.runner import run_ticket
from foreman.services.tickets import update_ticket
from foreman.worker.celery_app import celery_app


@celery_app.task(bind=True, max_retries=3, name="foreman.process_ticket")
def process_ticket(self, ticket_id: str) -> str:
    try:
        return run_ticket(ticket_id)
    except TransientError as exc:
        if self.request.retries >= (self.max_retries or 0):
            update_ticket(
                ticket_id,
                status="failed",
                response=f"Failed after retries: {exc}",
            )
            raise
        countdown = 0 if self.request.is_eager else min(2**self.request.retries, 30)
        raise self.retry(exc=exc, countdown=countdown) from exc
    except Exception as exc:
        update_ticket(ticket_id, status="failed", response=f"Failed: {exc}")
        raise
