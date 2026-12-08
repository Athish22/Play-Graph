"""Ranking: eligibility (SPARQL) -> content + co-play + value -> diversity rerank."""

from __future__ import annotations

import math
from dataclasses import dataclass

from rdflib import URIRef
from rdflib.namespace import RDF

from .coplay import CoPlay, coplay_for_user, user_counts
from .explain import Explainer
from .graph import Item, KnowledgeGraph
from .namespaces import CORE
from .scoring import ContentScore, Profile, item_profile, user_profile, weighted_jaccard


@dataclass(frozen=True)
class Weights:
    content: float = 0.65   # taxonomy match
    coplay: float = 0.25    # people like you
    value: float = 0.10     # the mapping's value (payout, rating...), log-scaled
    diversity: float = 0.85  # score multiplier per already-picked item from the same concept family
    min_content: float = 0.05  # relevance gate: need some taste match or a co-play link


@dataclass
class Scored:
    item: Item
    content: ContentScore
    coplay: CoPlay | None
    value: float
    score: float


class Recommender:
    def __init__(self, kg: KnowledgeGraph, weights: Weights = Weights()):
        self.kg = kg
        self.w = weights
        self._profiles: dict[str, Profile] = {}
        spec = kg.mapping.value
        vals = [it.value for it in kg.items.values() if it.value is not None and it.value > 0]
        self.has_value = bool(vals) and len(set(vals)) > 1
        self.higher_is_better = spec.higher_is_better if spec else True
        if self.has_value:
            self._log_min, self._log_max = math.log(min(vals)), math.log(max(vals))

    # ---------------------------------------------------------------- pieces

    def item_profile(self, item: Item) -> Profile:
        if item.id not in self._profiles:
            self._profiles[item.id] = item_profile(self.kg, item)
        return self._profiles[item.id]

    def value(self, item: Item) -> float:
        if not self.has_value or item.value is None or item.value <= 0:
            return 0.0
        v = (math.log(item.value) - self._log_min) / (self._log_max - self._log_min)
        return v if self.higher_is_better else 1.0 - v

    def eligible_items(self, user: URIRef) -> list[Item]:
        uris = {it for _, it in self.kg.eligible(user=user)}
        return [it for it in self.kg.items.values() if it.uri in uris]

    def eligible_users(self, item: Item) -> list[URIRef]:
        return sorted({u for u, _ in self.kg.eligible(item=item.uri)}, key=str)

    def active_weights(self, has_history: bool) -> dict[str, float]:
        w = {
            "content": self.w.content,
            "coplay": self.w.coplay if has_history else 0.0,
            "value": self.w.value if self.has_value else 0.0,
        }
        total = sum(w.values())
        return {k: v / total for k, v in w.items()}  # missing signals: their weight is shared out

    def score(self, item: Item, uprof: Profile, cp: CoPlay | None, weights: dict[str, float]) -> Scored:
        content = weighted_jaccard(uprof, self.item_profile(item))
        v = self.value(item)
        s = weights["content"] * content.score + weights["coplay"] * (cp.score if cp else 0.0) + weights["value"] * v
        return Scored(item, content, cp, v, s)

    def family(self, item: Item):
        return self.kg.family(item)

    def diversify(self, ranked: list[Scored], limit: int) -> list[tuple[Scored, float]]:
        """Greedy rerank: each pick from a concept family already shown is discounted."""
        pool, out, seen = list(ranked), [], {}
        while pool and len(out) < limit:
            def adjusted(s: Scored) -> float:
                return s.score * self.w.diversity ** seen.get(self.family(s.item), 0)
            best = max(pool, key=adjusted)
            pool.remove(best)
            out.append((best, adjusted(best)))
            fam = self.family(best.item)
            seen[fam] = seen.get(fam, 0) + 1
        return out

    # ---------------------------------------------------------------- public

    def recommend(self, user: URIRef, limit: int = 10, lang: str = "en") -> dict:
        kg = self.kg
        with kg.lock:
            uprof = user_profile(kg, user)
            has_history = bool(kg.positive(user))
            weights = self.active_weights(has_history)
            cps = coplay_for_user(kg, user, user_counts(kg)) if has_history else {}
            eligible = self.eligible_items(user)
            scored = [self.score(it, uprof, cps.get(it.uri), weights) for it in eligible]
        # value alone never earns a slot
        scored = [s for s in scored if s.content.score >= self.w.min_content or (s.coplay and s.coplay.shared)]
        scored.sort(key=lambda s: (-s.score, s.item.id))
        picks = self.diversify(scored, limit)

        ex = Explainer(kg, lang)
        rows = []
        for rank, (s, adjusted) in enumerate(picks, 1):
            reasons = ex.content_reasons(user, s.item, s.content.matches)
            cr = ex.coplay_reason(user, s.item, s.coplay)
            if cr:
                reasons.insert(0 if s.coplay.shared >= 2 else len(reasons), cr)
            rows.append({
                "rank": rank,
                "item": item_dict(kg, s.item, lang),
                "score": round(s.score, 4),
                "rank_score": round(adjusted, 4),
                "components": {
                    "content": round(weights["content"] * s.content.score, 4),
                    "coplay": round(weights["coplay"] * (s.coplay.score if s.coplay else 0.0), 4),
                    "value": round(weights["value"] * s.value, 4),
                },
                "raw": {
                    "content": round(s.content.score, 4),
                    "coplay": round(s.coplay.score, 4) if s.coplay else 0.0,
                    "value": round(s.value, 4),
                },
                "reasons": [r.to_dict() for r in reasons],
            })
        return {
            "user": user_dict(kg, user, lang),
            "weights": weights,
            "cold_start": not has_history,
            "eligible": len(eligible),
            "relevant": len(scored),
            "catalog": len(kg.items),
            "items": rows,
        }


# -------------------------------------------------------------------- views

def concept_dict(kg: KnowledgeGraph, c: URIRef, lang: str) -> dict:
    wd = kg.wikidata(c)
    return {
        "id": kg.concept_ids.add(c),
        "label": kg.label(c, lang),
        "scheme": kg.scheme(c, lang),
        "wikidata": str(wd[1]) if wd else None,
    }


def item_dict(kg: KnowledgeGraph, it: Item, lang: str = "en") -> dict:
    m = kg.mapping
    fam = kg.family(it)
    return {
        "id": it.id,
        "uri": str(it.uri),
        "name": it.name,
        "description": it.description,
        "features": [
            {"property": kg.short(p), "label": kg.label(p, lang), "concepts": [concept_dict(kg, c, lang) for c in cs]}
            for p, cs in it.features
        ],
        "family": kg.label(fam, lang) if fam is not None else "",
        "value": it.value,
        "eligibility": [
            {"label": r.label, "values": [kg.label(v, lang) for v in kg.eligibility_values(it.uri, r, "item")]}
            for r in m.eligibility
        ],
        "attributes": kg.display(it, lang),
    }


def user_dict(kg: KnowledgeGraph, user: URIRef, lang: str = "en") -> dict:
    interests = kg.interests(user)

    def items(uris):
        out = []
        for u in uris:
            it = kg.item_by_uri(u)
            out.append({"id": it.id if it else kg.short(u), "name": kg.label(u, lang)})
        return out

    return {
        "id": kg.user_id(user),
        "uri": str(user),
        "name": kg.label(user, lang),
        "experienced": (user, RDF.type, CORE.ExperiencedUser) in kg.g,
        "eligibility": [
            {"label": r.label, "values": [kg.label(v, lang) for v in kg.eligibility_values(user, r, "user")]}
            for r in kg.mapping.eligibility
        ],
        "interests": [
            {**concept_dict(kg, c, lang), "origin": origin}
            for c, origin in sorted(interests.items(), key=lambda kv: (kv[1] != "explicit", kg.label(kv[0])))
        ],
        "positive": items(kg.positive(user)),
        "negative": items(kg.negative(user)),
    }
