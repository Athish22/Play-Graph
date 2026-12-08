"""Guess a mapping for RDF that arrived without one.

The guess is only a starting point the uploader can accept or edit:

* feature properties: object properties whose values are shared by many
  subjects and look like categories (SKOS concepts, or resources with little
  more than a label);
* items: the class whose instances carry those properties;
* positive / negative interactions: properties from other resources to items
  (a name like dislike, skip or reject makes it negative);
* interests: properties from those users to the category values;
* eligibility pairs and a numeric value: offered as commented-out lines.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS

from .namespaces import CORE

SKIP_NS = (str(RDF), str(RDFS), str(OWL), str(SKOS), str(CORE))
NEGATIVE_NAME = re.compile(r"dislike|dismiss|skip|reject|negative|hate|block|thumbs?down", re.I)


def _short(g: Graph, uri) -> str:
    try:
        return g.namespace_manager.normalizeUri(uri)
    except Exception:
        return f"<{uri}>"


def suggest_mapping(g: Graph, name: str = "My knowledge base") -> str:
    types: dict = {}
    for s, t in g.subject_objects(RDF.type):
        if not str(t).startswith(SKIP_NS):
            types.setdefault(s, t)
    concepts = set(g.subjects(RDF.type, SKOS.Concept)) | set(g.subjects(SKOS.broader)) | set(g.objects(SKOS.broader))

    stats: dict = defaultdict(lambda: {"n": 0, "subjects": set(), "objects": Counter(), "stype": Counter(),
                                       "otype": Counter(), "literal": 0, "numeric": 0})
    for s, p, o in g:
        if str(p).startswith(SKIP_NS):
            continue
        st = stats[p]
        st["n"] += 1
        st["subjects"].add(s)
        st["stype"][types.get(s)] += 1
        if isinstance(o, Literal):
            st["literal"] += 1
            if isinstance(o.toPython(), (int, float)) and not isinstance(o.toPython(), bool):
                st["numeric"] += 1
        else:
            st["objects"][o] += 1
            st["otype"][types.get(o)] += 1

    def categorical(o) -> bool:
        if o in concepts:
            return True
        outgoing = [p for p in g.predicates(o, None) if p not in (RDF.type, RDFS.label, SKOS.prefLabel, RDFS.comment)]
        return len(outgoing) <= 1

    hierarchy = set(g.subjects(SKOS.broader)) | set(g.objects(SKOS.broader))
    skos_feats, other_feats = [], []
    for p, st in stats.items():
        objs = st["objects"]
        if len(objs) < 2 or st["literal"]:
            continue
        reuse = sum(objs.values()) / len(objs)
        in_skos = sum(1 for o in objs if o in concepts) / len(objs)
        structured = sum(1 for o in objs if o in hierarchy) / len(objs)
        if in_skos >= 0.8:
            skos_feats.append((structured, st["n"], p))  # taxonomy-backed: the strongest signal
        elif reuse >= 1.5 and sum(1 for o in objs if categorical(o)) / len(objs) >= 0.8:
            other_feats.append((0.0, st["n"], p))
    # with a SKOS taxonomy present, plain categories (country, platform...) are left for eligibility
    candidates = sorted(skos_feats or other_feats, reverse=True)

    # the item class is the subject class with the most concept-valued properties;
    # concept-valued properties of another class (users' interests) are not features
    def owner(p):
        top = stats[p]["stype"].most_common(1)
        return top[0][0] if top else None
    by_class: Counter = Counter(owner(p) for _, _, p in candidates)
    item_class = max(by_class, key=lambda c: (c is not None, by_class[c])) if by_class else None
    feature_props = [p for _, _, p in candidates if owner(p) == item_class][:6]
    items = {s for p in feature_props for s in stats[p]["subjects"]}

    interactions = []
    for p, st in stats.items():
        if p in feature_props or not st["objects"]:
            continue
        to_items = sum(c for o, c in st["objects"].items() if o in items)
        if to_items >= 0.8 * sum(st["objects"].values()) and not (st["subjects"] & items):
            interactions.append((st["n"], p))
    interactions.sort(reverse=True)
    positive = [p for _, p in interactions if not NEGATIVE_NAME.search(str(p))][:1]
    negative = [p for _, p in interactions if NEGATIVE_NAME.search(str(p))][:1]
    users = {s for p in positive + negative for s in stats[p]["subjects"]}
    user_counter: Counter = Counter()
    for p in positive + negative:
        user_counter.update({t: c for t, c in stats[p]["stype"].items() if t is not None})
    user_class = user_counter.most_common(1)[0][0] if user_counter else None

    category_values = {o for p in feature_props for o in stats[p]["objects"]}
    interest = []
    for p, st in stats.items():
        if p in feature_props or not st["objects"] or not (st["subjects"] & users):
            continue
        if sum(1 for o in st["objects"] if o in category_values) >= 0.6 * len(st["objects"]):
            interest.append((st["n"], p))
    interest.sort(reverse=True)

    eligibility = []
    for up, ust in stats.items():
        if not (ust["subjects"] & users) or up in positive + negative or up in [p for _, p in interest]:
            continue
        for ip, ist in stats.items():
            if ip in feature_props or not (ist["subjects"] & items):
                continue
            a, b = set(ust["objects"]), set(ist["objects"])
            if a and b and len(a & b) / len(a | b) >= 0.3:
                eligibility.append((up, ip))
    numeric = sorted(((st["numeric"], p) for p, st in stats.items() if st["numeric"] and st["subjects"] & items),
                      reverse=True)

    S = lambda u: _short(g, u)  # noqa: E731
    lines = ["@prefix core: <https://playgraph.dev/core#> .", "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> ."]
    for prefix, ns in g.namespaces():
        if prefix and prefix not in ("core", "rdfs", "rdf", "owl", "xsd", "xml", "skos") and \
                any(str(u).startswith(str(ns)) for u in feature_props + positive + negative + [item_class, user_class] if u):
            lines.append(f"@prefix {prefix}: <{ns}> .")
    lines += ["", "# Suggested by PlayGraph from your data. Check every line, then upload it with your files.", ""]
    if item_class is not None:
        lines.append(f"{S(item_class)} rdfs:subClassOf core:Item .")
    if user_class is not None:
        lines.append(f"{S(user_class)} rdfs:subClassOf core:User .")
    if not feature_props:
        lines.append("# No category-like property found. Map the property that links items to their")
        lines.append("# genres/topics/tags, e.g.:  ex:genre rdfs:subPropertyOf core:feature ; core:weight 1.0 .")
    for i, p in enumerate(feature_props, 1):
        weight = "1.0" if i == 1 else "0.7"
        family = " ; core:family true" if i == 1 else ""
        lines.append(f"{S(p)} rdfs:subPropertyOf core:feature ; core:weight {weight} ; "
                     f"core:infersInterest true{family} ; core:order {i} .")
    for p in positive:
        lines.append(f"{S(p)} rdfs:subPropertyOf core:positive .")
    for p in negative:
        lines.append(f"{S(p)} rdfs:subPropertyOf core:negative .")
    for _, p in interest[:1]:
        lines.append(f"{S(p)} rdfs:subPropertyOf core:interestedIn .")
    lines += ["", "<https://playgraph.dev/mapping> a core:Mapping ;", f'    rdfs:label "{name}" ;',
              '    core:itemNoun "item" ; core:userNoun "user" ;',
              '    core:positiveVerb "liked" ; core:negativeVerb "dismissed" .']
    if eligibility or numeric:
        lines += ["", "# Possible extras. Uncomment and add them to the core:Mapping above if they fit:"]
    for up, ip in eligibility[:3]:
        lines.append(f"#   core:eligibility [ rdfs:label \"{S(ip).split(':')[-1]}\" ; "
                     f"core:userProperty {S(up)} ; core:itemProperty {S(ip)} ] ;")
    for _, p in numeric[:1]:
        lines.append(f"#   core:value [ rdfs:label \"{S(p).split(':')[-1]}\" ; core:path \"{S(p)}\" ] ;")
    return "\n".join(lines) + "\n"
