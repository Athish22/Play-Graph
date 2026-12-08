import pytest
from rdflib import Namespace

from playgraph.audience import AudienceFinder
from playgraph.graph import KnowledgeGraph
from playgraph.recommend import Recommender
from playgraph.workspace import BUILTIN_FILES, DATA_DIR

# The demo knowledge base's own namespaces. The engine never imports these.
FC = Namespace("https://playgraph.dev/ontology#")
C = Namespace("https://playgraph.dev/concept/")
GAME = Namespace("https://playgraph.dev/game/")
USER = Namespace("https://playgraph.dev/user/")
DEMO_FILES = [DATA_DIR / f for f in BUILTIN_FILES]


@pytest.fixture(scope="session")
def kg(tmp_path_factory) -> KnowledgeGraph:
    """Read-only demo graph shared by most tests (events go to a temp file, never data/)."""
    return KnowledgeGraph(DEMO_FILES, tmp_path_factory.mktemp("events") / "events.nt")


@pytest.fixture()
def fresh_kg(tmp_path) -> KnowledgeGraph:
    """A private graph for tests that write."""
    return KnowledgeGraph(DEMO_FILES, tmp_path / "events.nt")


@pytest.fixture(scope="session")
def rec(kg) -> Recommender:
    return Recommender(kg)


@pytest.fixture(scope="session")
def aud(kg, rec) -> AudienceFinder:
    return AudienceFinder(kg, rec)
