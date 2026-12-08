"""Put items, users and concepts on a 2D map, with no machine learning.

Two notions of "close":

* taste space: every entity is the weighted concept vector the recommender
  already uses (a concept, its parents, its related concepts). Distance is
  cosine distance, so two things are close when they share concepts, directly
  or through the taxonomy.
* graph space: distance is the number of hops between two entities in the
  graph (user - liked - item - concept - broader - concept ...).

Both distance matrices are flattened to 2D with classical multidimensional
scaling (MDS), a closed-form eigen-decomposition. The 2D picture is an
approximation; neighbour lists are computed from the full distances, and the
share of variance the two axes keep is reported alongside the map.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np
from rdflib import URIRef
from rdflib.namespace import RDF, SKOS

from .graph import KnowledgeGraph
from .namespaces import CORE
from .scoring import Profile, expand, item_profile, user_profile

NEIGHBOURS = 6
SPACES = ("taste", "graph")
MAX_POINTS = 1200  # MDS is O(n^3); bigger knowledge bases are sampled evenly


@dataclass
class Entity:
    uri: URIRef
    id: str          # prefixed name, e.g. game:tile-kingdom
    type: str        # item | user | concept
    label: str
    group: str       # concept family for items, scheme for concepts, first eligibility value for users


def entities(kg: KnowledgeGraph, lang: str = "en") -> tuple[list[Entity], bool]:
    items, users, concepts = [], [], []
    for it in kg.items.values():
        fam = kg.family(it)
        items.append(Entity(it.uri, kg.short(it.uri), "item", it.name, kg.label(fam, lang) if fam is not None else ""))
    rule = kg.mapping.eligibility[0] if kg.mapping.eligibility else None
    for uid in kg.user_ids():
        u = kg.user_uri(uid)
        vals = kg.eligibility_values(u, rule, "user") if rule else []
        users.append(Entity(u, kg.short(u), "user", kg.label(u, lang), kg.label(vals[0], lang) if vals else ""))
    for c in kg.concepts:
        concepts.append(Entity(c, kg.short(c), "concept", kg.label(c, lang), kg.scheme(c, lang)))
    out = items + users + concepts
    if len(out) <= MAX_POINTS:
        return out, False
    share = MAX_POINTS / len(out)
    return [e for group in (items, users, concepts) for e in group[:: max(1, round(1 / share))]][:MAX_POINTS], True


# ---------------------------------------------------------------- distances

def taste_distances(kg: KnowledgeGraph, ents: list[Entity]) -> np.ndarray:
    profiles: list[Profile] = []
    for e in ents:
        if e.type == "item":
            profiles.append(item_profile(kg, kg.item_by_uri(e.uri)))
        elif e.type == "user":
            profiles.append(user_profile(kg, e.uri))
        else:
            profiles.append(expand({e.uri: (1.0, "self")}, kg))
    keys = sorted({k for p in profiles for k in p}, key=str)
    index = {k: i for i, k in enumerate(keys)}
    X = np.zeros((len(ents), len(keys)))
    for row, p in enumerate(profiles):
        for k, f in p.items():
            X[row, index[k]] = f.weight
    norms = np.linalg.norm(X, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    Xn = X / norms
    sim = np.clip(Xn @ Xn.T, -1.0, 1.0)
    return 1.0 - sim


def graph_edges(kg: KnowledgeGraph) -> list[tuple[URIRef, URIRef, str]]:
    edges = []
    for p, name in ((CORE.positive, "positive"), (CORE.interestedIn, "interest"),
                    (CORE.inferredInterest, "inferred interest"), (CORE.feature, "feature")):
        for s, o in kg.g.subject_objects(p):
            edges.append((s, o, name))
    for p, name in ((SKOS.broader, "broader"), (SKOS.related, "related")):
        for s, o in kg.asserted.subject_objects(p):
            edges.append((s, o, name))
    return edges


def graph_distances(kg: KnowledgeGraph, ents: list[Entity]) -> np.ndarray:
    idx = {e.uri: i for i, e in enumerate(ents)}
    adj: list[set[int]] = [set() for _ in ents]
    for s, o, _ in graph_edges(kg):
        if s in idx and o in idx and s != o:
            adj[idx[s]].add(idx[o])
            adj[idx[o]].add(idx[s])
    n = len(ents)
    D = np.full((n, n), np.inf)
    for start in range(n):
        D[start, start] = 0
        q = deque([start])
        while q:
            v = q.popleft()
            for w in adj[v]:
                if D[start, w] == np.inf:
                    D[start, w] = D[start, v] + 1
                    q.append(w)
    finite = D[np.isfinite(D)]
    D[~np.isfinite(D)] = (finite.max() if finite.size else 1) + 1  # unconnected: just beyond the farthest pair
    return D


# ---------------------------------------------------------------- projection

def classical_mds(D: np.ndarray, dims: int = 2) -> tuple[np.ndarray, float]:
    """Torgerson MDS. Returns (coords, share of positive variance kept by `dims` axes)."""
    n = D.shape[0]
    J = np.eye(n) - np.ones((n, n)) / n
    B = -0.5 * J @ (D ** 2) @ J
    vals, vecs = np.linalg.eigh(B)
    order = np.argsort(vals)[::-1]
    vals, vecs = vals[order], vecs[:, order]
    pos = vals[vals > 0]
    top = np.clip(vals[:dims], 0, None)
    coords = vecs[:, :dims] * np.sqrt(top)
    kept = float(top.sum() / pos.sum()) if pos.size else 0.0
    # deterministic orientation so the map does not flip between requests
    for k in range(dims):
        if coords[np.argmax(np.abs(coords[:, k])), k] < 0:
            coords[:, k] *= -1
    return coords, kept


def build_map(kg: KnowledgeGraph, space: str = "taste", lang: str = "en") -> dict:
    if space not in SPACES:
        raise ValueError(f"space must be one of {SPACES}")
    ents, sampled = entities(kg, lang)
    D = taste_distances(kg, ents) if space == "taste" else graph_distances(kg, ents)
    coords, kept = classical_mds(D)
    # scale to [-1, 1] on the larger axis so the client can draw without knowing units
    span = np.abs(coords).max() or 1.0
    coords = coords / span

    points = []
    for i, e in enumerate(ents):
        order = np.argsort(D[i])
        near = [j for j in order if j != i][:NEIGHBOURS]
        points.append({
            "id": e.id, "type": e.type, "label": e.label, "group": e.group,
            "x": round(float(coords[i, 0]), 4), "y": round(float(coords[i, 1]), 4),
            "neighbours": [
                {"id": ents[j].id, "label": ents[j].label, "type": ents[j].type,
                 "distance": round(float(D[i, j]), 3)}
                for j in near
            ],
        })
    edges = []
    if space == "graph":
        idx = {e.uri: e.id for e in ents}
        edges = [{"s": idx[s], "o": idx[o], "p": p} for s, o, p in graph_edges(kg) if s in idx and o in idx]
    return {
        "space": space,
        "metric": "cosine distance between concept profiles" if space == "taste" else "shortest path length (hops)",
        "variance_kept": round(kept, 3),
        "counts": {t: sum(1 for e in ents if e.type == t) for t in ("item", "user", "concept")},
        "sampled": sampled,
        "points": points,
        "edges": edges,
    }
