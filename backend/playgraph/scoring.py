"""Semantic content score: how close a user's interests are to an item, via the taxonomy.

Each side becomes a weighted bag of concepts:
  * the concept itself            weight w
  * its parent / grandparent      w * 0.5 / w * 0.25   (skos:broader, distance 1 and 2)
  * concepts skos:related to it   w * 0.4
Each concept keeps its strongest weight. The two bags are compared with
weighted Jaccard: sum(min) / sum(max) over all concepts. That gives 0..1,
symmetric, and every shared concept is a reason we can show the user.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rdflib import URIRef

from .graph import Item, KnowledgeGraph

DECAY = 0.5          # per skos:broader step
MAX_DEPTH = 2        # parent and grandparent; beyond that concepts get too broad to mean much
RELATED = 0.4        # skos:related neighbour
USER_WEIGHT = {"explicit": 1.0, "inferred": 0.7}
# Item-side weights come from the mapping: core:weight on each feature property.


@dataclass(frozen=True)
class Source:
    """Why a concept is in a profile: which seed concept put it there, and how."""
    seed: URIRef            # the concept the user picked / the item is tagged with
    origin: str             # user side: explicit | inferred; item side: the feature property URI
    kind: str               # self | ancestor | related
    path: tuple[URIRef, ...]  # seed ... concept, following broader (or the related link)

    @property
    def distance(self) -> int:
        return len(self.path) - 1


@dataclass(frozen=True)
class Feature:
    weight: float
    source: Source


Profile = dict[URIRef, Feature]


@dataclass(frozen=True)
class Match:
    concept: URIRef
    weight: float          # min(user, item): what this concept contributes
    user: Source
    item: Source


@dataclass
class ContentScore:
    score: float
    matches: list[Match] = field(default_factory=list)


def expand(seeds: dict[URIRef, tuple[float, str]], kg: KnowledgeGraph) -> Profile:
    profile: Profile = {}

    def put(concept: URIRef, weight: float, source: Source) -> None:
        cur = profile.get(concept)
        if cur is None or weight > cur.weight:
            profile[concept] = Feature(weight, source)

    for seed, (w, origin) in seeds.items():
        put(seed, w, Source(seed, origin, "self", (seed,)))
        for anc, dist, path in kg.ancestors(seed, MAX_DEPTH):
            put(anc, w * DECAY ** dist, Source(seed, origin, "ancestor", tuple(path)))
        for rel in kg.related.get(seed, ()):
            put(rel, w * RELATED, Source(seed, origin, "related", (seed, rel)))
    return profile


def user_profile(kg: KnowledgeGraph, user: URIRef) -> Profile:
    seeds = {c: (USER_WEIGHT[origin], origin) for c, origin in kg.interests(user).items()}
    return expand(seeds, kg)


def item_profile(kg: KnowledgeGraph, item: Item) -> Profile:
    seeds: dict[URIRef, tuple[float, str]] = {}
    m = kg.mapping
    # lightest property first, so the heaviest one wins when a concept appears under two
    for prop, concepts in sorted(item.features, key=lambda pc: m.weight_of(pc[0])):
        for c in concepts:
            seeds[c] = (m.weight_of(prop), str(prop))
    return expand(seeds, kg)


def weighted_jaccard(user: Profile, item: Profile) -> ContentScore:
    keys = user.keys() | item.keys()
    if not keys:
        return ContentScore(0.0)
    num = den = 0.0
    matches = []
    for k in keys:
        u = user[k].weight if k in user else 0.0
        g = item[k].weight if k in item else 0.0
        num += min(u, g)
        den += max(u, g)
        if u and g:
            matches.append(Match(k, min(u, g), user[k].source, item[k].source))
    matches.sort(key=lambda m: (-m.weight, str(m.concept)))
    return ContentScore(num / den if den else 0.0, matches)
