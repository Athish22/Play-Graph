import owlrl
import pytest
from rdflib import Graph
from rdflib.namespace import RDF, SKOS

from conftest import C, FC, GAME, USER
from playgraph.namespaces import CORE


def test_broader_closure_reaches_grandparent(kg):
    assert (C.Match3, SKOS.broaderTransitive, C.Puzzle) in kg.inferred
    assert (C.Match3, SKOS.broaderTransitive, C.Casual) in kg.inferred
    assert (C.Casual, SKOS.narrowerTransitive, C.Match3) in kg.inferred


def test_ancestor_distances(kg):
    dist = {a: d for a, d, _ in kg.ancestors(C.Match3)}
    assert dist == {C.Puzzle: 1, C.Casual: 2}


def test_related_is_symmetric(kg):
    assert (C.Idle, SKOS.related, C.Tycoon) in kg.asserted
    assert (C.Tycoon, SKOS.related, C.Idle) in kg.inferred


def test_mapping_lifts_data_into_the_core_vocabulary(kg):
    # fc:completed rdfs:subPropertyOf core:positive, fc:Game rdfs:subClassOf core:Item
    assert (USER.mia, CORE.positive, GAME["gem-cascade"]) in kg.inferred
    assert (GAME["gem-cascade"], RDF.type, CORE.Item) in kg.inferred
    assert (GAME["gem-cascade"], CORE.feature, C.Match3) in kg.inferred
    assert (USER.mia, CORE.engagedWith, GAME.dropzone) in kg.inferred  # dismissed -> negative -> engagedWith


def test_inferred_interest_follows_the_mapping(kg):
    # Gem Cascade's theme is Fantasy and fc:hasTheme infers interests
    assert (USER.mia, CORE.inferredInterest, C.Fantasy) in kg.inferred
    # explicit interests are not duplicated as inferred
    assert (USER.mia, CORE.inferredInterest, C.Match3) not in kg.g
    # fc:hasMechanic is mapped with core:infersInterest false
    assert (USER.mia, CORE.inferredInterest, C.LevelProgression) not in kg.g


def test_experienced_user_class(kg):
    assert (USER.mia, RDF.type, CORE.ExperiencedUser) in kg.g
    assert (USER.noah, RDF.type, CORE.ExperiencedUser) not in kg.g


def test_inferred_graph_has_no_asserted_triples(kg):
    assert not any(t in kg.asserted for t in kg.inferred)


@pytest.mark.slow
def test_rules_agree_with_full_owl_rl(kg):
    """Our SPARQL rules must derive everything owlrl derives for the properties we use."""
    g = Graph()
    for t in kg.asserted:
        g.add(t)
    owlrl.DeductiveClosure(owlrl.OWLRL_Semantics, axiomatic_triples=False, datatype_axioms=False).expand(g)
    checked = [SKOS.broaderTransitive, SKOS.narrowerTransitive, SKOS.related, CORE.engagedWith, CORE.positive,
               CORE.positiveBy, CORE.feature, CORE.interestedIn, FC.hasConcept, FC.offerFor]
    for p in checked:
        expected = set(g.triples((None, p, None)))
        ours = set(kg.g.triples((None, p, None)))
        assert expected <= ours, f"{p}: missing {list(expected - ours)[:3]}"
    for cls in (CORE.Item, CORE.User, FC.Game, SKOS.Concept):
        assert set(g.subjects(RDF.type, cls)) <= set(kg.g.subjects(RDF.type, cls))
