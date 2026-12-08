"""Turn matched graph paths into short, readable reasons.

Every reason carries the triples it was built from, each flagged as stated
or inferred, so the UI can show the evidence and not just the sentence.
Triples name the property the data actually used (fc:hasGenre, ex:likes),
not the core property it was mapped to.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from rdflib import URIRef
from rdflib.namespace import SKOS

from .coplay import CoPlay
from .graph import Item, KnowledgeGraph
from .namespaces import CORE
from .scoring import Match, Source

MAX_CONTENT_REASONS = 3


def poss(name: str) -> str:
    """English possessive: Gem Cascade's, Realm of Crowns'."""
    return name + ("'" if name.endswith("s") else "'s")


@dataclass
class Triple:
    s: str
    p: str          # label of the property as the data states it
    o: str
    inferred: bool
    role: str       # interest | inferred | positive | broader | related | feature | peers


@dataclass
class Reason:
    kind: str                 # exact | broader | related | coplay
    text: str
    weight: float
    concept: str | None = None
    triples: list[Triple] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class Explainer:
    def __init__(self, kg: KnowledgeGraph, lang: str = "en"):
        self.kg = kg
        self.lang = lang
        self.m = kg.mapping

    def L(self, uri) -> str:
        return self.kg.label(uri, self.lang)

    def P(self, prop: URIRef) -> str:
        return self.kg.label(prop, self.lang)

    def _triple(self, s, p, o, role: str) -> Triple:
        return Triple(self.L(s), self.P(p), self.L(o), self.kg.is_inferred((s, p, o)), role)

    def _core_triple(self, s, core_p, o, role: str) -> Triple:
        p, inferred = self.kg.stated_as(s, core_p, o)
        return Triple(self.L(s), self.P(p), self.L(o), inferred, role)

    def _path_triples(self, src: Source) -> list[Triple]:
        if src.kind == "related":
            return [self._triple(a, SKOS.related, b, "related") for a, b in zip(src.path, src.path[1:])]
        return [self._triple(a, SKOS.broader, b, "broader") for a, b in zip(src.path, src.path[1:])]

    def _learned_from(self, user: URIRef, concept: URIRef) -> URIRef | None:
        """For an inferred interest: a liked item that carries the concept."""
        infer = [f.uri for f in self.m.features if f.infers_interest]
        for it in self.kg.positive(user):
            if any((it, p, concept) in self.kg.g for p in infer):
                return it
        return None

    def content_reasons(self, user: URIRef, item: Item, matches: list[Match]) -> list[Reason]:
        reasons: list[Reason] = []
        seen_pairs = set()
        for m in matches:
            u, g = m.user, m.item
            pair = (u.seed, g.seed)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)

            us, gs, shared, G = self.L(u.seed), self.L(g.seed), self.L(m.concept), item.name
            if u.seed == g.seed:
                kind, text = "exact", f"You like {us}, and {G} is {gs}."
            elif "related" in (u.kind, g.kind):
                kind, text = "related", f"Your {us} is related to {poss(G)} {gs}."
            elif u.kind == "self":
                kind, text = "broader", f"You like {us}, and {poss(G)} {gs} is a kind of {shared}."
            elif g.kind == "self":
                kind, text = "broader", f"Your {us} belongs to {shared}, and {G} is {gs}."
            else:
                kind, text = "broader", f"Your {us} and {poss(G)} {gs} are both {shared}."

            if u.origin == "explicit":
                triples = [self._core_triple(user, CORE.interestedIn, u.seed, "interest")]
            else:
                triples = [Triple(self.L(user), self.P(CORE.inferredInterest), self.L(u.seed), True, "inferred")]
                src = self._learned_from(user, u.seed)
                if src is not None:
                    text += f" (Inferred because you {self.m.positive_verb} {self.L(src)}.)"
                    triples.insert(0, self._core_triple(user, CORE.positive, src, "positive"))
            triples += self._path_triples(u)
            triples.append(self._triple(item.uri, URIRef(g.origin), g.seed, "feature"))
            triples += self._path_triples(g)
            reasons.append(Reason(kind, text, round(m.weight, 3), self.kg.concept_ids.add(m.concept), triples))
            if len(reasons) == MAX_CONTENT_REASONS:
                break
        return reasons

    def coplay_reason(self, user: URIRef, item: Item, cp: CoPlay | None) -> Reason | None:
        if cp is None or cp.shared == 0 or cp.via is None:
            return None
        who = self.m.user_noun if cp.shared == 1 else self.m.user_plural
        verb = self.m.positive_verb
        text = f"{cp.shared} {who} who {verb} {self.L(cp.via)} also {verb} {item.name}."
        triples = [
            self._core_triple(user, CORE.positive, cp.via, "positive"),
            Triple(f"{cp.shared} {who}", verb, self.L(cp.via), False, "peers"),
            Triple(f"{cp.shared} {who}", verb, item.name, False, "peers"),
        ]
        return Reason("coplay", text, round(cp.score, 3), None, triples)
