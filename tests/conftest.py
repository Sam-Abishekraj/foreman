import os

os.environ["LLM_PROVIDER"] = "mock"
os.environ["EMBEDDING_BACKEND"] = "hash"
os.environ["ANONYMIZED_TELEMETRY"] = "FALSE"
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["DEMO_SEED"] = "false"

import pytest
from langgraph.checkpoint.memory import MemorySaver

from foreman.db.seed import seed_if_empty
from foreman.db.session import init_db
from foreman.graph.builder import build_graph
from foreman.llm.provider import set_llm
from foreman.memory.store import MemoryStore, set_memory


@pytest.fixture(scope="session", autouse=True)
def _memory():
    store = MemoryStore(path=":memory:", backend="hash")
    store.ensure_seeded()
    set_memory(store)
    yield
    set_memory(None)


@pytest.fixture(autouse=True)
def _reset_llm():
    set_llm(None)
    yield
    set_llm(None)


@pytest.fixture
def db():
    init_db("sqlite://")
    seed_if_empty()
    yield


@pytest.fixture
def graph():
    return build_graph(MemorySaver())
