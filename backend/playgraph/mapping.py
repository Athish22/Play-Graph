"""Read a knowledge base's mapping onto the core ontology.

A mapping is ordinary RDF, usually a small mapping.ttl:

    ex:Movie  rdfs:subClassOf    core:Item .
    ex:genre  rdfs:subPropertyOf core:feature ; core:weight 1.0 ; core:infersInterest true .
    ex:likes  rdfs:subPropertyOf core:positive .
    <#m> a core:Mapping ; core:itemNoun "movie" ; core:eligibility [ ... ] .

The sub-class and sub-property axioms do the real work through the reasoner;
this module reads the settings the engine needs in Python (weights, nouns,
value path, eligibility pairs, display paths) and checks them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDFS
from rdflib.term import Node

from .namespaces import CORE

PATH_RE = re.compile(r"^[A-Za-z0-9_:\-/^|*+?()<>.#~ ]+$")


class MappingError(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class FeatureProp:
    uri: URIRef
    label: str
    weight: float
    infers_interest: bool
    family: bool
    order: float


@dataclass(frozen=True)
class EligibilityRule:
    label: str
    user_prop: URIRef
    item_prop: URIRef


@dataclass(frozen=True)
class PathSpec:
    label: str
    path: str
    order: float = 0.0
    higher_is_better: bool = True


@dataclass
class Mapping:
    name: str = "Knowledge base"
    description: str = ""
    item_noun: str = "item"
    item_plural: str = "items"
    user_noun: str = "user"
    user_plural: str = "users"
    positive_verb: str = "liked"
    negative_verb: str = "dismissed"
    positive_action: str = "I like this"
    negative_action: str = "Not for me"
    features: list[FeatureProp] = field(default_factory=list)
    interest_props: list[URIRef] = field(default_factory=list)
    positive_props: list[URIRef] = field(default_factory=list)
    negative_props: list[URIRef] = field(default_factory=list)
    item_classes: list[URIRef] = field(default_factory=list)
    user_classes: list[URIRef] = field(default_factory=list)
    eligibility: list[EligibilityRule] = field(default_factory=list)
    display: list[PathSpec] = field(default_factory=list)
    value: PathSpec | None = None
    description_path: str | None = None
    new_user_namespace: str | None = None

    @property
    def family_feature(self) -> FeatureProp | None:
        return next((f for f in self.features if f.family), self.features[0] if self.features else None)

    def weight_of(self, prop: URIRef) -> float:
        return next((f.weight for f in self.features if f.uri == prop), 1.0)

    def nouns(self) -> dict:
        return {
            "item": self.item_noun, "items": self.item_plural, "user": self.user_noun, "users": self.user_plural,
            "positive_verb": self.positive_verb, "negative_verb": self.negative_verb,
            "positive_action": self.positive_action, "negative_action": self.negative_action,
        }


def _lit(g: Graph, s: Node, p: URIRef, default=None):
    v = g.value(s, p)
    return v.toPython() if isinstance(v, Literal) else (v if v is not None else default)


def _subs(g: Graph, p: URIRef, target: URIRef) -> list[URIRef]:
    return sorted((s for s in g.subjects(p, target) if isinstance(s, URIRef) and s != target), key=str)


def _label(g: Graph, node: Node, default: str) -> str:
    v = g.value(node, RDFS.label)
    return str(v) if v is not None else default


def read_mapping(g: Graph, short) -> Mapping:
    """Read the mapping from the asserted graph. `short` turns a URI into a readable name."""
    m = Mapping()
    node = next(iter(g.subjects(None, CORE.Mapping)), None)
    problems: list[str] = []

    m.item_classes = _subs(g, RDFS.subClassOf, CORE.Item)
    m.user_classes = _subs(g, RDFS.subClassOf, CORE.User)
    m.interest_props = _subs(g, RDFS.subPropertyOf, CORE.interestedIn)
    m.positive_props = _subs(g, RDFS.subPropertyOf, CORE.positive)
    m.negative_props = _subs(g, RDFS.subPropertyOf, CORE.negative)

    for p in _subs(g, RDFS.subPropertyOf, CORE.feature):
        try:
            weight = float(_lit(g, p, CORE.weight, 1.0))
        except (TypeError, ValueError):
            problems.append(f"core:weight of {short(p)} must be a number")
            weight = 1.0
        if not 0 < weight <= 10:
            problems.append(f"core:weight of {short(p)} must be between 0 and 10")
        m.features.append(FeatureProp(
            uri=p, label=_label(g, p, short(p).split(":")[-1]), weight=weight,
            infers_interest=bool(_lit(g, p, CORE.infersInterest, True)),
            family=bool(_lit(g, p, CORE.family, False)),
            order=float(_lit(g, p, CORE.order, 99)),
        ))
    if not m.features and next(g.triples((None, CORE.feature, None)), None) is not None:
        # the data uses core:feature directly, without a mapping
        m.features.append(FeatureProp(CORE.feature, "feature", 1.0, True, True, 0))
    m.features.sort(key=lambda f: (f.order, -f.weight, str(f.uri)))

    if node is not None:
        def text(p, default):
            return str(_lit(g, node, p, default))
        m.name = text(RDFS.label, m.name)
        m.description = text(RDFS.comment, "")
        m.item_noun = text(CORE.itemNoun, m.item_noun)
        m.item_plural = text(CORE.itemNounPlural, m.item_noun + "s")
        m.user_noun = text(CORE.userNoun, m.user_noun)
        m.user_plural = text(CORE.userNounPlural, m.user_noun + "s")
        m.positive_verb = text(CORE.positiveVerb, m.positive_verb)
        m.negative_verb = text(CORE.negativeVerb, m.negative_verb)
        m.positive_action = text(CORE.positiveAction, m.positive_action)
        m.negative_action = text(CORE.negativeAction, m.negative_action)
        ns = g.value(node, CORE.newUserNamespace)
        m.new_user_namespace = str(ns) if ns is not None else None

        desc = g.value(node, CORE.descriptionPath)
        if desc is not None:
            m.description_path = str(desc)

        v = g.value(node, CORE.value)
        if v is not None:
            path = g.value(v, CORE.path)
            if path is None:
                problems.append("core:value needs a core:path")
            else:
                m.value = PathSpec(_label(g, v, "value"), str(path), 0,
                                   bool(_lit(g, v, CORE.higherIsBetter, True)))

        for d in g.objects(node, CORE.display):
            path = g.value(d, CORE.path)
            if path is None:
                problems.append("every core:display needs a core:path")
                continue
            m.display.append(PathSpec(_label(g, d, str(path)), str(path), float(_lit(g, d, CORE.order, 99))))
        m.display.sort(key=lambda d: (d.order, d.label))

        for e in g.objects(node, CORE.eligibility):
            up, ip = g.value(e, CORE.userProperty), g.value(e, CORE.itemProperty)
            if not isinstance(up, URIRef) or not isinstance(ip, URIRef):
                problems.append("every core:eligibility needs core:userProperty and core:itemProperty")
                continue
            m.eligibility.append(EligibilityRule(_label(g, e, short(ip).split(":")[-1]), up, ip))
        m.eligibility.sort(key=lambda r: r.label)

    for spec in [m.value, *m.display] + ([PathSpec("description", m.description_path)] if m.description_path else []):
        if spec is not None and not PATH_RE.match(spec.path):
            problems.append(f"path '{spec.path}' may only use prefixed names, <IRIs>, / | ^ * + ? and ( )")

    if problems:
        raise MappingError(problems)
    return m
