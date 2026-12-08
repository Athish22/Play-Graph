"""Namespaces the engine itself knows. Everything domain-specific comes from the loaded files."""

from rdflib import Namespace
from rdflib.namespace import OWL, RDF, RDFS, SKOS, XSD

CORE = Namespace("https://playgraph.dev/core#")
PG = Namespace("https://playgraph.dev/graph/")  # named graphs: pg:asserted, pg:inferred
WD = Namespace("http://www.wikidata.org/entity/")
WDT = Namespace("http://www.wikidata.org/prop/direct/")

BASE_BINDINGS = {
    "core": CORE, "skos": SKOS, "owl": OWL, "rdf": RDF, "rdfs": RDFS, "xsd": XSD, "wd": WD, "wdt": WDT,
}


def prefix_block(bindings: dict) -> str:
    return "".join(f"PREFIX {k}: <{v}>\n" for k, v in bindings.items())


# Prepended to the engine's own .rq files, which only use the core vocabulary.
PREFIXES = prefix_block(BASE_BINDINGS)


def local(uri) -> str:
    """Short name of a URI: https://example.org/game/gem-cascade -> gem-cascade."""
    s = str(uri)
    return s.rsplit("#", 1)[-1].rsplit("/", 1)[-1]
