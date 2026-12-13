from __future__ import annotations

from celery import Celery
from celery.signals import worker_process_init

from foreman.config import get_settings

settings = get_settings()
celery_app = Celery("foreman", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    broker_connection_retry_on_startup=True,
    worker_prefetch_multiplier=1,
    imports=("foreman.worker.tasks",),
)


@worker_process_init.connect
def _init_worker(**_kwargs) -> None:
    from foreman.db.seed import seed_if_empty
    from foreman.db.session import init_db
    from foreman.graph.runner import setup_checkpoint
    from foreman.memory.store import get_memory

    init_db()
    seed_if_empty()
    setup_checkpoint()
    get_memory().ensure_seeded()
