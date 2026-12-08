"""The other direction: the same graph and scorer, used to find people for an item.

Given an item (an advertiser's offer, a new course, a product), rank the users
who fit it best, summarise that audience as a segment, and show strong-fit
users the item cannot reach yet (eligibility rules). That last list tells the
owner where to launch next.
"""

from __future__ import annotations

from collections import Counter

from rdflib import URIRef

from .coplay import coplay_for_user, user_counts
from .explain import Explainer
from .graph import Item, KnowledgeGraph
from .recommend import Recommender, item_dict, user_dict
from .scoring import user_profile, weighted_jaccard

CORE_THRESHOLD = 0.12  # fit score above which a user counts as core audience


class AudienceFinder:
    def __init__(self, kg: KnowledgeGraph, recommender: Recommender):
        self.kg = kg
        self.rec = recommender

    def fit(self, user: URIRef, item: Item, counts) -> tuple[float, float, float, object, object]:
        w = self.rec.w
        content = weighted_jaccard(user_profile(self.kg, user), self.rec.item_profile(item))
        cp = coplay_for_user(self.kg, user, counts).get(item.uri) if self.kg.positive(user) else None
        cps = cp.score if cp else 0.0
        total = (w.content * content.score + w.coplay * cps) / (w.content + w.coplay)
        return total, content.score, cps, content, cp

    def find(self, item_id: str, limit: int = 15, lang: str = "en") -> dict:
        kg = self.kg
        item = kg.items[item_id]
        ex = Explainer(kg, lang)
        with kg.lock:
            counts = user_counts(kg)
            eligible = set(self.rec.eligible_users(item))
            rows, blocked = [], []
            for uid in kg.user_ids():
                user = kg.user_uri(uid)
                total, c, p, content, cp = self.fit(user, item, counts)
                if user in eligible and total > 0:
                    reasons = ex.content_reasons(user, item, content.matches)[:2]
                    cr = ex.coplay_reason(user, item, cp)
                    if cr:
                        reasons.insert(0 if cp.shared >= 2 else len(reasons), cr)
                    rows.append({
                        "user": user_dict(kg, user, lang),
                        "score": round(total, 4),
                        "raw": {"content": round(c, 4), "coplay": round(p, 4)},
                        "reasons": [r.to_dict() for r in reasons],
                    })
                elif total >= CORE_THRESHOLD and user not in eligible:
                    why = kg.blocked_by(user, item, lang)
                    if why and why != "already engaged":
                        blocked.append({"user": {"id": uid, "name": kg.label(user, lang)},
                                        "score": round(total, 4), "blocked_by": why})
        rows.sort(key=lambda r: (-r["score"], r["user"]["id"]))
        blocked.sort(key=lambda r: -r["score"])
        core = [r for r in rows if r["score"] >= CORE_THRESHOLD]

        interest_counts: Counter[str] = Counter()
        for r in core:
            for i in r["user"]["interests"]:
                interest_counts[i["label"]] += 1
        dimensions = []
        for idx, rule in enumerate(kg.mapping.eligibility):
            mix: Counter[str] = Counter()
            for r in core:
                for v in r["user"]["eligibility"][idx]["values"] or ["unknown"]:
                    mix[v] += 1
            dimensions.append({"label": rule.label, "counts": dict(mix)})
        return {
            "item": item_dict(kg, item, lang),
            "threshold": CORE_THRESHOLD,
            "segment": {
                "eligible_users": len(eligible),
                "matching_users": len(rows),
                "core_users": len(core),
                "dimensions": dimensions,
                "experienced": sum(r["user"]["experienced"] for r in core),
                "new": sum(not r["user"]["experienced"] for r in core),
                "top_interests": interest_counts.most_common(6),
            },
            "users": rows[:limit],
            "unreachable": blocked,
        }
