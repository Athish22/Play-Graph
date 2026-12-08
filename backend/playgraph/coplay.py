"""Collaborative signal computed with SPARQL only: people who liked what you
liked also liked X. No model and no training, just a two-hop graph walk."""

from __future__ import annotations

from dataclasses import dataclass

from rdflib import URIRef

from .graph import KnowledgeGraph

# Shrinkage: pretend every pair of items has PRIOR extra non-shared users.
# With small samples, "1 of 1 users" should not count as a perfect overlap.
PRIOR = 2


@dataclass(frozen=True)
class CoPlay:
    score: float          # shrunk Jaccard of the two items' user sets, best over the user's history
    via: URIRef | None    # the liked item that links the user to the candidate
    shared: int           # users who liked both


def user_counts(kg: KnowledgeGraph) -> dict[URIRef, int]:
    return {row.item: int(row.users) for row in kg.query("players.rq")}


def coplay_for_user(kg: KnowledgeGraph, user: URIRef, counts: dict[URIRef, int] | None = None) -> dict[URIRef, CoPlay]:
    counts = counts if counts is not None else user_counts(kg)
    best: dict[URIRef, CoPlay] = {}
    for row in kg.query("coplay.rq", user=user):
        shared = int(row.shared)
        # |A ∩ B| / |A ∪ B|, with the user removed from the via item's users
        union = (counts.get(row.via, 0) - 1) + counts.get(row.candidate, 0) - shared
        score = shared / (union + PRIOR) if union >= 0 else 0.0
        cur = best.get(row.candidate)
        if cur is None or (score, shared) > (cur.score, cur.shared):
            best[row.candidate] = CoPlay(score, row.via, shared)
    return best
