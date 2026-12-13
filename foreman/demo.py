from __future__ import annotations

import logging

from foreman.db.seed import load_records, seed_if_empty
from foreman.db.session import init_db
from foreman.graph.builder import build_graph
from foreman.graph.runner import checkpointer_scope, run_ticket, setup_checkpoint
from foreman.memory.store import get_memory
from foreman.services.tickets import TERMINAL, create_ticket


def seed_demo() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    init_db()
    seed_if_empty()
    setup_checkpoint()
    get_memory().ensure_seeded()
    items = load_records("demo_tickets.json")
    with checkpointer_scope() as saver:
        graph = build_graph(saver)
        for item in items:
            ticket = create_ticket(item["email"], item["body"], item["external_key"])
            if ticket.status in TERMINAL or ticket.status == "waiting_approval":
                logging.info("skip %s (%s)", item["external_key"], ticket.status)
                continue
            status = run_ticket(ticket.id, graph=graph)
            logging.info("%s -> %s", item["external_key"], status)


if __name__ == "__main__":
    seed_demo()
