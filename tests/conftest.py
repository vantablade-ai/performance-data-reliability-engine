import pytest

from engine.bootstrap import seed
from engine.models import DeliveryEvent
from engine.repository import Repository
from engine.services.analytics import Analytics
from engine.services.ingestion import Ingestion


@pytest.fixture
def repo(tmp_path):
    repository = Repository(tmp_path / "test.db")
    seed(repository)
    return repository


@pytest.fixture
def send(repo):
    def ingest(payload, delivery="d1", provider="forge", tenant="demo"):
        return Ingestion(repo).ingest(
            tenant, provider, DeliveryEvent(delivery=delivery, payload=payload)
        )

    return ingest


@pytest.fixture
def summary(repo):
    return lambda: Analytics(repo).summary("demo", "session-01")
