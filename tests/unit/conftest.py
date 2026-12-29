import pytest
from fastapi.testclient import TestClient

from app import main, mcp_server
from app import tools as factory_tools
from app.agent import AccountFactory
from app.config import Settings
from app.llm import OfflineModel
from app.seed import seed
from app.store import MemoryStore


class FakeClock:
    """Deterministic clock: every reading advances by one second."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        self.now += 1.0
        return self.now


@pytest.fixture
def settings():
    return Settings(model_provider="offline")


@pytest.fixture
def store():
    s = MemoryStore()
    seed(s)
    return s


@pytest.fixture
def landing(store):
    return factory_tools.SimulatedLandingZone(store)


@pytest.fixture
def factory(store, landing, settings):
    return AccountFactory(store, landing, settings, clock=FakeClock())


@pytest.fixture
def client(store, settings):
    landing = factory_tools.SimulatedLandingZone(store)
    main._state.update(store=store, settings=settings, landing=landing,
                       factory=AccountFactory(store, landing, settings), assistant_model=OfflineModel())
    mcp_server.bind(store, OfflineModel())
    return TestClient(main.app)
