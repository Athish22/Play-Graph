"""The knowledge graph of one workspace: loading, reasoning, lookups and writes.

Nothing here knows about a domain. Files are parsed, the core ontology is
added, the reasoner maps the knowledge base onto the core vocabulary
(core:Item, core:User, core:feature, core:positive...), and the engine reads
only that vocabulary from then on.

Two graphs are kept apart so every fact can be traced:
  * asserted - what the files (and user events) state
  * inferred - what the reasoner derived from it
`self.g` is their union and is what queries run against.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path

from rdflib import BNode, Dataset, Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS
from rdflib.plugins.sparql import prepareQuery
from rdflib.term import Node

from .mapping import EligibilityRule, Mapping, MappingError, read_mapping
from .namespaces import BASE_BINDINGS, CORE, PG, PREFIXES, local, prefix_block
from .reasoning import load_rules, materialize, materialize_for_user

ENGINE_DIR = Path(__file__).resolve().parent
CORE_ONTOLOGY = ENGINE_DIR / "core" / "core.ttl"
QUERY_DIR = ENGINE_DIR / "queries"
FORMATS = {".ttl": "turtle", ".nt": "nt", ".jsonld": "json-ld", ".json": "json-ld"}

# Triples the incremental reasoner needs besides the user's own: the axioms.
SCHEMA_PREDICATES = {RDFS.subPropertyOf, RDFS.subClassOf, RDFS.domain, RDFS.range, OWL.inverseOf, CORE.infersInterest}
SCHEMA_TYPES = {OWL.TransitiveProperty, OWL.SymmetricProperty}


@lru_cache(maxsize=None)
def load_query(name: str):
    """Parse one of the engine's .rq files once and reuse the compiled query."""
    return prepareQuery(PREFIXES + (QUERY_DIR / name).read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Item:
    id: str
    uri: URIRef
    name: str
    description: str
    features: tuple[tuple[URIRef, tuple[URIRef, ...]], ...]  # (feature property, concepts), mapping order
    value: float | None

    @property
    def concepts(self) -> list[URIRef]:
        return [c for _, cs in self.features for c in cs]


class IdIndex:
    """Short, unique, URL-safe ids for URIs (local name, de-duplicated)."""

    def __init__(self):
        self.by_id: dict[str, URIRef] = {}
        self.by_uri: dict[URIRef, str] = {}

    def add(self, uri: URIRef) -> str:
        if uri in self.by_uri:
            return self.by_uri[uri]
        base = re.sub(r"[^A-Za-z0-9_.\-]+", "-", local(uri)).strip("-") or "x"
        cand, n = base, 1
        while cand in self.by_id:
            n += 1
            cand = f"{base}-{n}"
        self.by_id[cand] = uri
        self.by_uri[uri] = cand
        return cand


def parse_into(graph: Graph, path: Path) -> None:
    fmt = FORMATS.get(path.suffix.lower())
    if fmt is None:
        raise ValueError(f"{path.name}: use .ttl, .nt or .jsonld")
    graph.parse(path, format=fmt)


class KnowledgeGraph:
    def __init__(self, files: list[Path], events_path: Path | None = None, max_inferred: int | None = None):
        self.files = list(files)
        self.events_path = events_path
        self.lock = threading.RLock()
        self.rules = load_rules()

        self.asserted = Graph(bind_namespaces="core")
        self.asserted.parse(CORE_ONTOLOGY, format="turtle")
        for f in self.files:
            parse_into(self.asserted, f)
        if events_path is not None and events_path.exists():
            self.asserted.parse(events_path, format="nt")

        self.prefixes = self._collect_prefixes()
        self.sparql_prefixes = prefix_block(self.prefixes)
        self.schema = self._schema_slice()
        self.inferred, self.report = materialize(self.asserted, self.rules, max_inferred=max_inferred)
        self.g = Graph(bind_namespaces="core")
        for t in self.asserted:
            self.g.add(t)
        for t in self.inferred:
            self.g.add(t)
        for k, v in self.prefixes.items():
            self.g.bind(k, v, override=True)

        self.mapping: Mapping = read_mapping(self.asserted, self.short)
        self._compiled: dict[str, object] = {}
        self.item_ids = IdIndex()
        self.user_index = IdIndex()
        self.concept_ids = IdIndex()
        for c in self.concepts:
            self.concept_ids.add(c)
        for u in sorted(self.g.subjects(RDF.type, CORE.User), key=str):
            if isinstance(u, URIRef):
                self.user_index.add(u)
        self.items  # build and validate now, not on the first request
        self.version = 0  # bumped on every write, used to invalidate caches

    # ------------------------------------------------------------------ setup

    def _collect_prefixes(self) -> dict[str, URIRef]:
        out = {k: URIRef(str(v)) for k, v in BASE_BINDINGS.items()}
        taken = {str(v) for v in out.values()}
        for prefix, ns in self.asserted.namespaces():
            if prefix and str(ns) not in taken and prefix not in out and re.match(r"^[A-Za-z][\w\-]*$", prefix):
                out[prefix] = URIRef(str(ns))
                taken.add(str(ns))
        return out

    def _schema_slice(self) -> Graph:
        schema = Graph()
        for p in SCHEMA_PREDICATES:
            for t in self.asserted.triples((None, p, None)):
                schema.add(t)
        for c in SCHEMA_TYPES:
            for t in self.asserted.triples((None, RDF.type, c)):
                schema.add(t)
        return schema

    # ------------------------------------------------------------------ names

    def short(self, node) -> str:
        """Prefixed name when a prefix fits (game:tile-kingdom), else the full IRI."""
        if isinstance(node, Literal):
            return str(node)
        s = str(node)
        best = None
        for prefix, ns in self.__dict__.get("prefixes", BASE_BINDINGS).items():
            ns = str(ns)
            if s.startswith(ns) and (best is None or len(ns) > len(best[1])):
                if re.match(r"^[\w\-.]*$", s[len(ns):]):
                    best = (prefix, ns)
        return f"{best[0]}:{s[len(best[1]):]}" if best else s

    def resolve(self, pid: str) -> URIRef:
        pid = pid.strip()
        if pid.startswith("<") and pid.endswith(">"):
            return URIRef(pid[1:-1])
        if re.match(r"^(https?|urn):", pid):
            return URIRef(pid)
        if ":" not in pid:
            raise KeyError(f"'{pid}' is not a prefixed name")
        prefix, name = pid.split(":", 1)
        if prefix not in self.prefixes:
            raise KeyError(f"unknown prefix '{prefix}'")
        return URIRef(str(self.prefixes[prefix]) + name)

    def sparql_term(self, uri: URIRef) -> str:
        s = self.short(uri)
        return s if s != str(uri) else f"<{uri}>"

    # ------------------------------------------------------------------ queries

    def query(self, name_or_sparql: str, **bindings):
        q = load_query(name_or_sparql) if name_or_sparql.endswith(".rq") else self.sparql_prefixes + name_or_sparql
        return self.g.query(q, initBindings=bindings or None)

    def compiled(self, sparql: str):
        """Compile SPARQL with this workspace's prefixes, once."""
        if sparql not in self._compiled:
            self._compiled[sparql] = prepareQuery(self.sparql_prefixes + sparql)
        return self._compiled[sparql]

    def path_values(self, spec_path: str, subject: URIRef) -> list[Node]:
        q = self.compiled(f"SELECT DISTINCT ?v WHERE {{ ?s {spec_path} ?v }}")
        return [r.v for r in self.g.query(q, initBindings={"s": subject})]

    def is_inferred(self, triple) -> bool:
        return triple in self.inferred and triple not in self.asserted

    @cached_property
    def subproperties(self) -> dict[URIRef, set[URIRef]]:
        """core property -> itself plus every property mapped onto it."""
        out: dict[URIRef, set[URIRef]] = {}
        for core_p in (CORE.feature, CORE.interestedIn, CORE.positive, CORE.negative):
            out[core_p] = {core_p} | set(self.g.transitive_subjects(RDFS.subPropertyOf, core_p))
        return out

    def stated_as(self, s, core_p: URIRef, o) -> tuple[URIRef, bool]:
        """Which property the data used to state (s, core_p, o), and whether it is inferred after all."""
        for p in sorted(self.subproperties.get(core_p, {core_p}), key=lambda x: x == core_p):
            if (s, p, o) in self.asserted:
                return p, False
        return core_p, True

    # ------------------------------------------------------------------ labels

    def label(self, node, lang: str = "en") -> str:
        if isinstance(node, Literal):
            return str(node)
        best = None
        for p in (SKOS.prefLabel, RDFS.label):
            for lit in self.g.objects(node, p):
                tag = getattr(lit, "language", None)
                if tag == lang:
                    return str(lit)
                if best is None or tag in (None, "en"):
                    best = str(lit)
        return best if best is not None else local(node)

    @cached_property
    def languages(self) -> list[str]:
        counts: dict[str, int] = {}
        for p in (SKOS.prefLabel, RDFS.label):
            for lit in self.asserted.objects(None, p):
                tag = getattr(lit, "language", None)
                if tag and re.match(r"^[a-z]{2,3}(-[A-Za-z0-9]+)?$", tag):
                    counts[tag] = counts.get(tag, 0) + 1
        langs = sorted(counts, key=lambda t: -counts[t])[:4]
        return sorted(set(langs) | {"en"}, key=lambda t: (t != "en", t))

    # ------------------------------------------------------------------ taxonomy

    @cached_property
    def concepts(self) -> list[URIRef]:
        return sorted((c for c in self.g.subjects(RDF.type, SKOS.Concept) if isinstance(c, URIRef)), key=str)

    @cached_property
    def parents(self) -> dict[URIRef, list[URIRef]]:
        """Direct skos:broader links (asserted, not the transitive closure)."""
        out: dict[URIRef, list[URIRef]] = {}
        for child, parent in self.asserted.subject_objects(SKOS.broader):
            out.setdefault(child, []).append(parent)
        for v in out.values():
            v.sort(key=str)
        return out

    @cached_property
    def related(self) -> dict[URIRef, set[URIRef]]:
        """skos:related, already made symmetric by the reasoner."""
        out: dict[URIRef, set[URIRef]] = {}
        for a, b in self.g.subject_objects(SKOS.related):
            out.setdefault(a, set()).add(b)
        return out

    def ancestors(self, concept: URIRef, max_depth: int = 2) -> list[tuple[URIRef, int, list[URIRef]]]:
        """[(ancestor, distance, path)] breadth-first up skos:broader. path starts at `concept`."""
        out, frontier, seen = [], [(concept, [concept])], {concept}
        for depth in range(1, max_depth + 1):
            nxt = []
            for node, path in frontier:
                for parent in self.parents.get(node, []):
                    if parent not in seen:
                        seen.add(parent)
                        out.append((parent, depth, path + [parent]))
                        nxt.append((parent, path + [parent]))
            frontier = nxt
        return out

    def root(self, concept: URIRef) -> URIRef:
        node, seen = concept, {concept}
        while self.parents.get(node) and self.parents[node][0] not in seen:
            node = self.parents[node][0]
            seen.add(node)
        return node

    def scheme(self, concept: URIRef, lang: str = "en") -> str:
        s = self.g.value(concept, SKOS.inScheme)
        if s is not None:
            return self.label(s, lang)
        for f in self.mapping.features:  # no scheme: name the group after the property that uses it
            if (None, f.uri, concept) in self.asserted:
                return f.label
        return "Concepts"

    def wikidata(self, uri: URIRef) -> tuple[str, URIRef] | None:
        for p in (SKOS.exactMatch, SKOS.closeMatch):
            for o in self.asserted.objects(uri, p):
                if str(o).startswith("http://www.wikidata.org/entity/"):
                    return local(p), o
        return None

    # ------------------------------------------------------------------ items

    @cached_property
    def items(self) -> dict[str, Item]:
        m = self.mapping
        uris = sorted((u for u in self.g.subjects(RDF.type, CORE.Item) if isinstance(u, URIRef)), key=str)
        problems = []
        if not uris:
            problems.append("no items found: map your item class with 'ex:YourClass rdfs:subClassOf core:Item'")
        if not m.features:
            problems.append("no feature properties: map at least one item-to-concept property with "
                            "'ex:prop rdfs:subPropertyOf core:feature'")
        if problems:
            raise MappingError(problems)
        values: dict[URIRef, float] = {}
        if m.value is not None:
            q = self.compiled(f"SELECT ?s ?v WHERE {{ ?s a core:Item . ?s {m.value.path} ?v }}")
            for r in self.g.query(q):
                try:
                    values[r.s] = max(values.get(r.s, float("-inf")), float(r.v.toPython()))
                except (TypeError, ValueError, AttributeError):
                    continue
        out = {}
        for uri in uris:
            feats = []
            for f in m.features:
                cs = tuple(sorted((c for c in self.asserted.objects(uri, f.uri) if isinstance(c, URIRef)), key=str))
                if cs:
                    feats.append((f.uri, cs))
            desc = ""
            if m.description_path:
                vals = self.path_values(m.description_path, uri)
                desc = str(vals[0]) if vals else ""
            iid = self.item_ids.add(uri)
            out[iid] = Item(iid, uri, self.label(uri), desc, tuple(feats), values.get(uri))
        return out

    def item_by_uri(self, uri: URIRef) -> Item | None:
        iid = self.item_ids.by_uri.get(uri)
        return self.items.get(iid) if iid else None

    def family_seed(self, item: Item) -> URIRef | None:
        fam = self.mapping.family_feature
        for p, cs in item.features:
            if fam is not None and p == fam.uri:
                return cs[0]
        return item.concepts[0] if item.concepts else None

    def family(self, item: Item) -> URIRef | None:
        seed = self.family_seed(item)
        return self.root(seed) if seed is not None else None

    # ------------------------------------------------------------------ users

    def user_ids(self) -> list[str]:
        return sorted(self.user_index.by_id)

    def user_uri(self, user_id: str) -> URIRef | None:
        return self.user_index.by_id.get(user_id)

    def user_id(self, uri: URIRef) -> str:
        return self.user_index.add(uri)

    def interests(self, user: URIRef) -> dict[URIRef, str]:
        """{concept: 'explicit' | 'inferred'}; explicit wins when both apply."""
        out = {c: "inferred" for c in self.g.objects(user, CORE.inferredInterest)}
        out.update({c: "explicit" for c in self.g.objects(user, CORE.interestedIn)})
        return out

    def positive(self, user: URIRef) -> list[URIRef]:
        return sorted(self.g.objects(user, CORE.positive), key=str)

    def negative(self, user: URIRef) -> list[URIRef]:
        return sorted(self.g.objects(user, CORE.negative), key=str)

    # ------------------------------------------------------------------ eligibility

    def eligibility_values(self, node: URIRef, rule: EligibilityRule, side: str) -> list[Node]:
        p = rule.user_prop if side == "user" else rule.item_prop
        return sorted(self.g.objects(node, p), key=str)

    def eligibility_options(self, lang: str = "en") -> list[dict]:
        """For each rule, the values items use (what a new user may pick)."""
        out = []
        for i, rule in enumerate(self.mapping.eligibility):
            vals = {o for _, o in self.g.subject_objects(rule.item_prop)}
            out.append({
                "index": i, "label": rule.label,
                "options": sorted(({"value": v.n3(), "label": self.label(v, lang)} for v in vals),
                                  key=lambda o: o["label"].lower()),
            })
        return out

    @cached_property
    def eligibility_sparql(self) -> str:
        lines = [
            "# Which items each user may be shown. Generated from the mapping's core:eligibility rules.",
            "# A rule is skipped when either side has no value for it.",
            "SELECT ?user ?item",
            "WHERE {",
            "  ?user a core:User .",
            "  ?item a core:Item .",
            "  FILTER NOT EXISTS { ?user core:engagedWith ?item }   # nothing they already liked or dismissed",
        ]
        for i, r in enumerate(self.mapping.eligibility):
            up, ip = self.sparql_term(r.user_prop), self.sparql_term(r.item_prop)
            lines.append(f"  # {r.label}: {self.short(r.user_prop)} must share a value with {self.short(r.item_prop)}")
            lines.append(f"  FILTER (NOT EXISTS {{ ?user {up} ?u{i} }} || NOT EXISTS {{ ?item {ip} ?i{i} }} ||")
            lines.append(f"          EXISTS {{ ?user {up} ?v{i} . ?item {ip} ?v{i} }})")
        lines.append("}")
        return "\n".join(lines)

    def eligible(self, user: URIRef | None = None, item: URIRef | None = None) -> list[tuple[URIRef, URIRef]]:
        b = {}
        if user is not None:
            b["user"] = user
        if item is not None:
            b["item"] = item
        return [(r.user, r.item) for r in self.g.query(self.compiled(self.eligibility_sparql), initBindings=b or None)]

    def blocked_by(self, user: URIRef, item: Item, lang: str = "en") -> str | None:
        if (user, CORE.engagedWith, item.uri) in self.g:
            return "already engaged"
        for r in self.mapping.eligibility:
            uv, iv = set(self.eligibility_values(user, r, "user")), set(self.eligibility_values(item.uri, r, "item"))
            if uv and iv and not uv & iv:
                return f"not available for {r.label} {', '.join(self.label(v, lang) for v in sorted(uv, key=str))}"
        return None

    # ------------------------------------------------------------------ display

    def display(self, item: Item, lang: str = "en") -> list[dict]:
        out = []
        for spec in self.mapping.display:
            vals = [self._show(v, lang) for v in self.path_values(spec.path, item.uri)]
            vals = [v for v in vals if v]
            if vals:
                out.append({"label": spec.label, "values": sorted(vals)})
        return out

    def _show(self, v: Node, lang: str) -> str:
        if isinstance(v, Literal):
            return str(v)
        if isinstance(v, BNode):
            return ""
        return self.label(v, lang)

    # ------------------------------------------------------------------ writes

    def _append_events(self, triples: list[tuple]) -> None:
        if self.events_path is None:
            return
        tmp = Graph()
        for t in triples:
            tmp.add(t)
        self.events_path.parent.mkdir(parents=True, exist_ok=True)
        with self.events_path.open("a", encoding="utf-8") as f:
            f.write(tmp.serialize(format="nt"))

    def _add_asserted(self, triples: list[tuple], user: URIRef) -> None:
        for t in triples:
            self.asserted.add(t)
            self.g.add(t)
        self._append_events(triples)
        # incremental reasoning: the user, the things they link to, and the axioms
        user_slice, linked = Graph(), Graph()
        for t in self.asserted.triples((user, None, None)):
            user_slice.add(t)
        for obj in set(self.asserted.objects(user, None)):
            if isinstance(obj, URIRef):
                for t in self.asserted.triples((obj, None, None)):
                    linked.add(t)
        for t in materialize_for_user(self.schema, user_slice, linked, self.rules):
            if t not in self.asserted:
                self.inferred.add(t)
                self.g.add(t)
        self.version += 1

    @staticmethod
    def _first(props: list[URIRef], fallback: URIRef) -> URIRef:
        return props[0] if props else fallback

    def create_user(self, name: str, interests: list[URIRef], eligibility: dict[int, Node]) -> URIRef:
        m = self.mapping
        with self.lock:
            base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or m.user_noun
            ns = m.new_user_namespace or "https://playgraph.dev/new-user/"
            uid, n = base, 1
            while self.user_uri(uid) is not None or (URIRef(ns + uid), None, None) in self.g:
                n += 1
                uid = f"{base}-{n}"
            user = URIRef(ns + uid)
            triples = [(user, RDF.type, self._first(m.user_classes, CORE.User)), (user, RDFS.label, Literal(name))]
            triples += [(user, self._first(m.interest_props, CORE.interestedIn), c) for c in interests]
            for i, value in eligibility.items():
                triples.append((user, m.eligibility[i].user_prop, value))
            self._add_asserted(triples, user)
            self.user_index.add(user)
            return user

    def record_event(self, user: URIRef, kind: str, item: URIRef) -> None:
        m = self.mapping
        if kind == "positive":
            p = self._first(m.positive_props, CORE.positive)
        elif kind == "negative":
            p = self._first(m.negative_props, CORE.negative)
        else:
            raise ValueError("kind must be 'positive' or 'negative'")
        with self.lock:
            self._add_asserted([(user, p, item)], user)

    # ------------------------------------------------------------------ export

    def dataset(self) -> Dataset:
        ds = Dataset()
        for k, v in self.prefixes.items():
            ds.bind(k, v)
        a = ds.graph(PG.asserted)
        for t in self.asserted:
            a.add(t)
        i = ds.graph(PG.inferred)
        for t in self.inferred:
            if t not in self.asserted:
                i.add(t)
        return ds

    def stats(self) -> dict:
        return {
            "asserted_triples": len(self.asserted),
            "inferred_triples": len(self.inferred),
            "concepts": len(self.concepts),
            "items": len(self.items),
            "users": len(self.user_ids()),
            "positive_interactions": len(set(self.g.subject_objects(CORE.positive))),
            "reasoning_rounds": self.report.rounds,
            "inferred_by_rule": self.report.added_by_rule,
            "wikidata_links": sum(1 for c in self.concepts if self.wikidata(c)),
        }

    def warnings(self) -> list[str]:
        m, out = self.mapping, []
        bare = sum(1 for it in self.items.values() if not it.features)
        if bare:
            out.append(f"{bare} of {len(self.items)} {m.item_plural} have no concepts, so only co-occurrence can recommend them.")
        if not self.user_ids():
            out.append(f"No {m.user_plural} yet. Create one in the Recommend tab to get recommendations.")
        if next(iter(self.g.subject_objects(CORE.positive)), None) is None:
            out.append(f"No positive interactions, so the 'people like you' signal is off until {m.user_plural} like something.")
        if not self.parents:
            out.append("The concepts have no skos:broader links, so only exact and related concept matches count.")
        if m.value is not None and not any(it.value is not None for it in self.items.values()):
            out.append(f"The value path '{m.value.path}' found no numbers on any {m.item_noun}.")
        return out
