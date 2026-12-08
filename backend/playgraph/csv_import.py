"""Turn four simple CSV files into RDF plus a mapping, so a spreadsheet becomes a knowledge base.

    concepts.csv      id, label, broader, related, scheme, wikidata   (optional)
    items.csv         id, label, description, feature:<name>[@weight], match:<name>, value:<name>[@low], attr:<name>
    users.csv         id, label, interests, match:<name>                (optional)
    interactions.csv  user, item, type (positive | negative)             (optional)

Lists inside a cell are separated with ';'. A concept named in items.csv or
users.csv but missing from concepts.csv is created on the fly. The output is
ordinary Turtle (data.ttl, mapping.ttl) that the RDF path loads, so the CSV
route ends up exactly where an RDF upload does.
"""

from __future__ import annotations

import csv
import io
import re

from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS, XSD

from .namespaces import CORE, WD

POSITIVE = {"positive", "like", "liked", "1", "yes", "true", "completed", "watched", "bought", "+"}
NEGATIVE = {"negative", "dislike", "disliked", "0", "no", "false", "dismissed", "skipped", "-"}


class CsvError(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def slug(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", text.strip()).strip("-")
    return s or "x"


def cells(value: str | None) -> list[str]:
    return [v.strip() for v in (value or "").split(";") if v.strip()]


def read(text: str, name: str) -> list[dict]:
    text = text.lstrip(chr(0xFEFF))  # a byte-order mark from Excel
    sample = text[:2048]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.DictReader(io.StringIO(text), dialect=dialect))
    if not rows:
        raise CsvError([f"{name} has no rows"])
    return [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in rows]


def columns(rows: list[dict], kind: str) -> list[tuple[str, str, str]]:
    """[(header, name, modifier)] for headers like 'feature:genre@0.7'."""
    out = []
    for h in rows[0].keys():
        m = re.match(rf"^{kind}:([^@]+)(?:@(.+))?$", h)
        if m:
            out.append((h, m.group(1).strip(), (m.group(2) or "").strip()))
    return out


def convert(ws_slug: str, name: str, nouns: dict, files: dict[str, str]) -> tuple[str, str, dict]:
    """Return (data_ttl, mapping_ttl, summary). `files` maps file name to its text."""
    if "items.csv" not in files:
        raise CsvError(["items.csv is required"])
    base = f"https://playgraph.dev/ws/{ws_slug}/"
    ITEM, USER, C, V, EX = (Namespace(base + p) for p in ("item/", "user/", "concept/", "value/", "schema#"))
    g = Graph()
    for k, v in (("item", ITEM), ("user", USER), ("c", C), ("v", V), ("ex", EX), ("skos", SKOS),
                 ("core", CORE), ("wd", WD), ("xsd", XSD)):
        g.bind(k, v)
    problems: list[str] = []

    # ---------------------------------------------------------------- concepts
    by_key: dict[str, URIRef] = {}
    schemes: dict[str, URIRef] = {}

    def scheme(label: str) -> URIRef:
        if label not in schemes:
            s = C["scheme-" + slug(label)]
            g.add((s, RDF.type, SKOS.ConceptScheme))
            g.add((s, SKOS.prefLabel, Literal(label)))
            schemes[label] = s
        return schemes[label]

    def concept(token: str, scheme_label: str) -> URIRef:
        key = token.lower()
        if key in by_key:
            return by_key[key]
        c = C[slug(token)]
        g.add((c, RDF.type, SKOS.Concept))
        g.add((c, SKOS.prefLabel, Literal(token)))
        g.add((c, SKOS.inScheme, scheme(scheme_label)))
        by_key[key] = c
        return c

    if "concepts.csv" in files:
        rows = read(files["concepts.csv"], "concepts.csv")
        if "id" not in rows[0] and "label" not in rows[0]:
            problems.append("concepts.csv needs an id or a label column")
        else:
            for r in rows:
                cid = r.get("id") or r.get("label")
                if not cid:
                    continue
                c = C[slug(cid)]
                label = r.get("label") or cid
                g.add((c, RDF.type, SKOS.Concept))
                g.add((c, SKOS.prefLabel, Literal(label)))
                g.add((c, SKOS.inScheme, scheme(r.get("scheme") or "Concepts")))
                by_key[cid.lower()] = c
                by_key[label.lower()] = c
            for r in rows:
                c = by_key[(r.get("id") or r.get("label")).lower()]
                for col, prop in (("broader", SKOS.broader), ("related", SKOS.related)):
                    for tok in cells(r.get(col)):
                        target = by_key.get(tok.lower())
                        if target is None:
                            problems.append(f"concepts.csv: {col} '{tok}' of '{r.get('id') or r.get('label')}' is not a concept id")
                        else:
                            g.add((c, prop, target))
                qid = (r.get("wikidata") or "").strip()
                if qid:
                    if re.match(r"^Q\d+$", qid):
                        g.add((c, SKOS.exactMatch, WD[qid]))
                    else:
                        problems.append(f"concepts.csv: wikidata '{qid}' should look like Q12345")

    # ---------------------------------------------------------------- items
    items = read(files["items.csv"], "items.csv")
    if "id" not in items[0] and "label" not in items[0]:
        raise CsvError(["items.csv needs an id or a label column"])
    feats = columns(items, "feature")
    if not feats:
        raise CsvError(["items.csv needs at least one 'feature:<name>' column, e.g. feature:genre"])
    matches_i = columns(items, "match")
    values = columns(items, "value")
    attrs = columns(items, "attr")
    item_ids: dict[str, URIRef] = {}
    ItemClass, UserClass = EX["Item"], EX["User"]

    def match_value(col: str, tok: str) -> URIRef:
        v = V[slug(col) + "-" + slug(tok)]
        g.add((v, RDFS.label, Literal(tok)))
        return v

    for n, r in enumerate(items, 2):
        iid = r.get("id") or r.get("label")
        if not iid:
            problems.append(f"items.csv row {n}: no id or label")
            continue
        it = ITEM[slug(iid)]
        item_ids[iid.lower()] = it
        g.add((it, RDF.type, ItemClass))
        g.add((it, RDFS.label, Literal(r.get("label") or iid)))
        if r.get("description"):
            g.add((it, EX["description"], Literal(r["description"])))
        for h, col, _ in feats:
            for tok in cells(r.get(h)):
                g.add((it, EX[slug(col)], concept(tok, col.title())))
        for h, col, _ in matches_i:
            for tok in cells(r.get(h)):
                g.add((it, EX["match-" + slug(col)], match_value(col, tok)))
        for h, col, _ in values:
            raw = (r.get(h) or "").replace(",", "")
            if raw:
                try:
                    g.add((it, EX["value-" + slug(col)], Literal(float(raw), datatype=XSD.decimal)))
                except ValueError:
                    problems.append(f"items.csv row {n}: {h} '{r.get(h)}' is not a number")
        for h, col, _ in attrs:
            for tok in cells(r.get(h)):
                g.add((it, EX["attr-" + slug(col)], Literal(tok)))

    # ---------------------------------------------------------------- users
    user_ids: dict[str, URIRef] = {}
    matches_u: list = []
    if "users.csv" in files:
        users = read(files["users.csv"], "users.csv")
        matches_u = columns(users, "match")
        for n, r in enumerate(users, 2):
            uid = r.get("id") or r.get("label")
            if not uid:
                problems.append(f"users.csv row {n}: no id or label")
                continue
            u = USER[slug(uid)]
            user_ids[uid.lower()] = u
            g.add((u, RDF.type, UserClass))
            g.add((u, RDFS.label, Literal(r.get("label") or uid)))
            for tok in cells(r.get("interests")):
                g.add((u, EX["interestedIn"], concept(tok, "Concepts")))
            for h, col, _ in matches_u:
                for tok in cells(r.get(h)):
                    g.add((u, EX["match-" + slug(col)], match_value(col, tok)))

    # ---------------------------------------------------------------- interactions
    n_pos = n_neg = 0
    if "interactions.csv" in files:
        rows = read(files["interactions.csv"], "interactions.csv")
        if not {"user", "item"} <= set(rows[0]):
            problems.append("interactions.csv needs user and item columns (and optionally type)")
        else:
            for n, r in enumerate(rows, 2):
                u, it = user_ids.get(r["user"].lower()), item_ids.get(r["item"].lower())
                if u is None or it is None:
                    if len(problems) < 20:
                        problems.append(f"interactions.csv row {n}: unknown {'user' if u is None else 'item'} "
                                        f"'{r['user'] if u is None else r['item']}'")
                    continue
                kind = (r.get("type") or "positive").lower()
                if kind in POSITIVE:
                    g.add((u, EX["liked"], it))
                    n_pos += 1
                elif kind in NEGATIVE:
                    g.add((u, EX["dismissed"], it))
                    n_neg += 1
                else:
                    problems.append(f"interactions.csv row {n}: type '{kind}' should be positive or negative")

    if problems:
        raise CsvError(problems[:20])

    # ---------------------------------------------------------------- mapping
    mp = Graph()
    for k, v in (("ex", EX), ("core", CORE), ("rdfs", RDFS), ("owl", OWL)):
        mp.bind(k, v)
    mp.add((ItemClass, RDFS.subClassOf, CORE.Item))
    mp.add((ItemClass, RDFS.label, Literal(nouns.get("item", "item"))))
    mp.add((UserClass, RDFS.subClassOf, CORE.User))
    mp.add((UserClass, RDFS.label, Literal(nouns.get("user", "user"))))
    for order, (h, col, mod) in enumerate(feats, 1):
        p = EX[slug(col)]
        try:
            weight = float(mod) if mod else 1.0
        except ValueError:
            raise CsvError([f"items.csv: weight in '{h}' must be a number, e.g. feature:{col}@0.7"])
        # liking an item makes its main concepts an interest; light properties (format, tags) don't
        for t in ((p, RDFS.subPropertyOf, CORE.feature), (p, RDFS.label, Literal(col)),
                  (p, CORE.weight, Literal(weight)), (p, CORE.infersInterest, Literal(weight >= 0.8)),
                  (p, CORE.order, Literal(order))):
            mp.add(t)
        if order == 1:
            mp.add((p, CORE.family, Literal(True)))
    for p, sup, label in ((EX["interestedIn"], CORE.interestedIn, "interested in"),
                          (EX["liked"], CORE.positive, nouns.get("positive_verb", "liked")),
                          (EX["dismissed"], CORE.negative, nouns.get("negative_verb", "dismissed"))):
        mp.add((p, RDFS.subPropertyOf, sup))
        mp.add((p, RDFS.label, Literal(label)))

    node = URIRef(base + "mapping")
    mp.add((node, RDF.type, CORE.Mapping))
    mp.add((node, RDFS.label, Literal(name)))
    for key, prop in (("description", RDFS.comment), ("item", CORE.itemNoun), ("items", CORE.itemNounPlural),
                      ("user", CORE.userNoun), ("users", CORE.userNounPlural),
                      ("positive_verb", CORE.positiveVerb), ("negative_verb", CORE.negativeVerb),
                      ("positive_action", CORE.positiveAction), ("negative_action", CORE.negativeAction)):
        if nouns.get(key):
            mp.add((node, prop, Literal(nouns[key])))
    mp.add((node, CORE.newUserNamespace, Literal(str(USER))))
    if (None, EX["description"], None) in g:
        mp.add((node, CORE.descriptionPath, Literal("ex:description")))
    if values:
        _, col, mod = values[0]
        v = BNode()
        mp.add((node, CORE.value, v))
        mp.add((v, RDFS.label, Literal(col)))
        mp.add((v, CORE.path, Literal(f"ex:value-{slug(col)}")))
        mp.add((v, CORE.higherIsBetter, Literal(mod.lower() != "low")))
    user_match_cols = {col for _, col, _ in matches_u}
    for _, col, _ in matches_i:
        if col in user_match_cols:
            e = BNode()
            p = EX["match-" + slug(col)]
            mp.add((node, CORE.eligibility, e))
            mp.add((e, RDFS.label, Literal(col)))
            mp.add((e, CORE.userProperty, p))
            mp.add((e, CORE.itemProperty, p))
        else:
            attrs.append((f"match:{col}", col, ""))  # one-sided match column: just show it
    for order, (h, col, _) in enumerate(attrs, 1):
        d = BNode()
        mp.add((node, CORE.display, d))
        mp.add((d, RDFS.label, Literal(col)))
        path = f"ex:attr-{slug(col)}" if h.startswith("attr:") else f"ex:match-{slug(col)}"
        mp.add((d, CORE.path, Literal(path)))
        mp.add((d, CORE.order, Literal(order)))

    summary = {"items": len(item_ids), "users": len(user_ids), "concepts": len(set(by_key.values())),
               "positive": n_pos, "negative": n_neg, "features": [c for _, c, _ in feats],
               "eligibility": [c for _, c, _ in matches_i if c in user_match_cols]}
    header = f"# {name}: converted from CSV by PlayGraph. Load it anywhere that reads Turtle.\n"
    return (header + g.serialize(format="turtle"),
            "# How this knowledge base maps onto the PlayGraph core. Edit and re-upload as RDF to change it.\n"
            + mp.serialize(format="turtle"), summary)
