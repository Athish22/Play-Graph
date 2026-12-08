"""Ask the knowledge graph in plain language.

The model does not answer from its own knowledge. It gets read-only tools over
the graph (entity search, entity description, SPARQL, and the two engines),
and must cite the entities its answer rests on. Every tool call and its result
is recorded and returned, and every citation is checked against the graph, so
the UI can show exactly what the answer is grounded in.

Nothing here is domain-specific: the system prompt is written from the loaded
workspace (its prefixes, its mapping and the properties it actually uses).
"""

from __future__ import annotations

import json
import os
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import anthropic
import openai
from rdflib import BNode, Literal, URIRef
from rdflib.namespace import RDF, RDFS, SKOS
from rdflib.plugins.sparql import prepareQuery

from .namespaces import CORE

MODEL = "claude-opus-5-5"  # Claude backend
NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
NEBIUS_DEFAULT_MODEL = "openai/gpt-oss-120b"  # override with NEBIUS_MODEL; check with scripts/check_nebius.py
MAX_TURNS = 8          # tool round-trips per question
MAX_ROWS = 50          # rows returned to the model per SPARQL query
MAX_TRIPLES = 80       # triples returned per describe_entity call
SCHEMA_LINES = 30      # most-used properties described in the system prompt

SYSTEM_TEMPLATE = """You answer questions about "{name}", a knowledge graph. {description}
You must answer ONLY from the knowledge graph, using the tools. Do not use outside knowledge: \
the data may be fictional or private, and only the graph counts.

In this graph an item is a {item} and a user is a {user}. \
"{positive_verb}" is a positive interaction, "{negative_verb}" a negative one.

The graph (RDF, queried with SPARQL 1.1) declares these prefixes:
{prefixes}

The engine's core vocabulary (filled in by the reasoner from the data's own properties):
  ?item a core:Item ; core:feature ?concept           (a concept that describes the item)
  ?user a core:User ; core:interestedIn ?concept     (stated by the user)
  ?user core:inferredInterest ?concept               (derived from items they liked)
  ?user core:positive ?item ; core:negative ?item ; core:engagedWith ?item (either)
  ?item core:positiveBy ?user                        (inverse of core:positive)
  ?concept skos:broader ?parent ; skos:broaderTransitive ?ancestor ; skos:related ?other
  ?user a core:ExperiencedUser                       (liked at least one item)

The data's own terms map onto it like this:
{mapping}

Most-used properties in the data (subject type -> property -> object type, count):
{schema}

How to work:
- Start with search_entities when the question names something, to get exact ids.
- Prefer recommend_for_user and find_audience for "what should X get" and "who should see Y"; \
they apply the eligibility rules and skip items already engaged with, which a naive query would miss.
- Use run_sparql for counts, filters and comparisons. Use skos:broaderTransitive to include narrower concepts.
- If the graph does not contain the answer, say so plainly. Never guess.

Final answer: a short answer (a few sentences or a compact list) in the user's language, \
with citation markers like [1] after each claim. Every citation names one entity id \
exactly as the tools returned it (a prefixed name like {example}) and the evidence for the \
claim (a fact, a query result, or an engine output)."""

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string", "description": "The answer, with [n] citation markers."},
        "citations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "entity": {"type": "string", "description": "Prefixed id exactly as a tool returned it"},
                    "evidence": {"type": "string"},
                },
                "required": ["n", "entity", "evidence"],
                "additionalProperties": False,
            },
        },
        "answerable": {"type": "boolean", "description": "False if the graph does not contain the answer."},
    },
    "required": ["answer", "citations", "answerable"],
    "additionalProperties": False,
}


def _tool(name: str, description: str, props: dict, required: list[str]) -> dict:
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {"type": "object", "properties": props, "required": required, "additionalProperties": False},
    }


TOOLS = [
    _tool("search_entities",
          "Find items, users, concepts or other labelled entities whose name contains the text "
          "(any label language). Returns prefixed ids to use with the other tools.",
          {"text": {"type": "string"}}, ["text"]),
    _tool("describe_entity",
          "All facts about one entity (its outgoing triples; blank-node values are expanded one level). "
          "Each fact says whether it was stated in the data or inferred by the reasoner.",
          {"id": {"type": "string", "description": "Prefixed id as returned by search_entities"}}, ["id"]),
    _tool("run_sparql",
          "Run a read-only SPARQL 1.1 SELECT or ASK query against the graph. Prefixes are pre-declared; "
          f"do not declare them. At most {MAX_ROWS} rows are returned.",
          {"query": {"type": "string"}}, ["query"]),
    _tool("recommend_for_user",
          "The recommendation engine's ranked items for a user, with scores and reasons. "
          "Already applies the eligibility rules and skips items the user engaged with.",
          {"user_id": {"type": "string", "description": "Prefixed id of a user"}}, ["user_id"]),
    _tool("find_audience",
          "The audience engine's best-fitting users for an item, a segment summary, and strong fits "
          "the item cannot reach because of an eligibility rule.",
          {"item_id": {"type": "string", "description": "Prefixed id of an item"}}, ["item_id"]),
]


class ToolError(Exception):
    pass


@dataclass
class Step:
    tool: str
    input: dict
    output: Any
    error: str | None = None
    ms: int = 0


@dataclass
class AskResult:
    question: str
    answer: str
    answerable: bool
    citations: list[dict]
    steps: list[Step] = field(default_factory=list)
    model: str = MODEL
    provider: str = "anthropic"
    turns: int = 0
    seconds: float = 0.0
    usage: dict = field(default_factory=dict)
    stop: str = "end_turn"

    def to_dict(self) -> dict:
        d = self.__dict__.copy()
        d["steps"] = [s.__dict__ for s in self.steps]
        return d


def build_system(kg) -> str:
    m = kg.mapping
    prefixes = "\n".join(f"  {k + ':':10} <{v}>" for k, v in kg.prefixes.items() if k not in ("xsd", "wdt"))

    mp = []
    for c in m.item_classes:
        mp.append(f"  {kg.short(c)} rdfs:subClassOf core:Item")
    for c in m.user_classes:
        mp.append(f"  {kg.short(c)} rdfs:subClassOf core:User")
    for f in m.features:
        mp.append(f"  {kg.short(f.uri)} rdfs:subPropertyOf core:feature   (\"{f.label}\", weight {f.weight})")
    for label, props in (("core:interestedIn", m.interest_props), ("core:positive", m.positive_props),
                         ("core:negative", m.negative_props)):
        for p in props:
            mp.append(f"  {kg.short(p)} rdfs:subPropertyOf {label}")
    for r in m.eligibility:
        mp.append(f"  eligibility \"{r.label}\": a user's {kg.short(r.user_prop)} must share a value with "
                  f"the item's {kg.short(r.item_prop)}")
    if m.value is not None:
        mp.append(f"  value \"{m.value.label}\": ?item {m.value.path} ?number")
    for d in m.display:
        mp.append(f"  shown as \"{d.label}\": ?item {d.path} ?v")

    def kind(node):
        if isinstance(node, Literal):
            return node.datatype and kg.short(node.datatype) or "text"
        t = kg.asserted.value(node, RDF.type)
        return kg.short(t) if t is not None else ("concept" if (node, RDF.type, SKOS.Concept) in kg.g else "resource")

    usage: Counter = Counter()
    sample: dict = {}
    for s, p, o in kg.asserted:
        if p in (RDF.type,) or str(p).startswith(str(CORE)) or str(s).startswith(str(CORE)):
            continue
        usage[p] += 1
        sample.setdefault(p, (s, o))
    schema = []
    for p, n in usage.most_common(SCHEMA_LINES):
        s, o = sample[p]
        schema.append(f"  {kind(s)} -> {kg.short(p)} -> {kind(o)}   ({n})")

    first_item = next(iter(kg.items.values()), None)
    return SYSTEM_TEMPLATE.format(
        name=m.name, description=m.description, item=m.item_noun, user=m.user_noun,
        positive_verb=m.positive_verb, negative_verb=m.negative_verb,
        prefixes=prefixes, mapping="\n".join(mp) or "  (the data uses the core vocabulary directly)",
        schema="\n".join(schema), example=kg.short(first_item.uri) if first_item else "ex:thing",
    )


class GraphTools:
    """The read-only tools the model may call. Everything returns plain JSON-able data."""

    def __init__(self, kg, recommender, audience):
        self.kg = kg
        self.rec = recommender
        self.aud = audience

    # ids ------------------------------------------------------------------

    def resolve(self, pid: str) -> URIRef:
        try:
            return self.kg.resolve(pid)
        except KeyError as e:
            raise ToolError(str(e).strip("'\"")) from e

    def short(self, node) -> str:
        return self.kg.short(node)

    def exists(self, pid: str) -> bool:
        try:
            uri = self.resolve(pid)
        except ToolError:
            return False
        return (uri, None, None) in self.kg.g

    def kind(self, uri) -> str:
        g, m = self.kg.g, self.kg.mapping
        if (uri, RDF.type, CORE.Item) in g:
            return f"item ({m.item_noun})"
        if (uri, RDF.type, CORE.User) in g:
            return f"user ({m.user_noun})"
        if (uri, RDF.type, SKOS.Concept) in g:
            return f"concept ({self.kg.scheme(uri)})"
        t = self.kg.asserted.value(uri, RDF.type)
        return self.kg.label(t) if t is not None else "other"

    # tools ----------------------------------------------------------------

    def search_entities(self, text: str) -> list[dict]:
        needle = text.lower().strip()
        if not needle:
            raise ToolError("empty search text")
        hits = {}
        for p in (RDFS.label, SKOS.prefLabel):
            for s, o in self.kg.g.subject_objects(p):
                if not isinstance(s, URIRef) or str(s).startswith(str(CORE)):
                    continue
                if needle in str(o).lower() or needle == self.short(s).split(":")[-1].lower():
                    hits[s] = {"id": self.short(s), "type": self.kind(s), "label": self.kg.label(s)}
        order = {"item": 0, "user": 1, "concept": 2}
        return sorted(hits.values(), key=lambda h: (order.get(h["type"].split(" ")[0], 3), h["label"]))[:25]

    def _facts(self, node, depth: int = 0) -> list[dict]:
        facts = []
        for p, o in sorted(self.kg.g.predicate_objects(node), key=lambda t: (str(t[0]), str(t[1]))):
            if isinstance(o, Literal) and getattr(o, "language", None) not in (None, "en"):
                continue
            fact = {
                "property": self.short(p),
                "value": self.short(o) if not isinstance(o, BNode) else "(details)",
                "label": None if isinstance(o, (Literal, BNode)) else self.kg.label(o),
                "inferred": self.kg.is_inferred((node, p, o)),
            }
            if isinstance(o, BNode) and depth == 0:
                fact["details"] = [{"property": f["property"], "value": f["value"]} for f in self._facts(o, 1)]
            facts.append(fact)
        return facts

    def describe_entity(self, id: str) -> dict:
        uri = self.resolve(id)
        if (uri, None, None) not in self.kg.g:
            raise ToolError(f"{id} is not in the graph")
        out = {"id": self.short(uri), "type": self.kind(uri), "label": self.kg.label(uri),
               "facts": self._facts(uri)[:MAX_TRIPLES]}
        item = self.kg.item_by_uri(uri)
        if item is not None:
            m = self.kg.mapping
            if m.value is not None and item.value is not None:
                out["value"] = {"label": m.value.label, "amount": item.value}
            for d in self.kg.display(item):
                out.setdefault("shown_as", {})[d["label"]] = d["values"]
        return out

    def run_sparql(self, query: str) -> dict:
        if re.search(r"\b(SERVICE|LOAD|INSERT|DELETE|CLEAR|DROP|CREATE)\b", query, re.I) or \
                re.search(r"\bFROM\b\s*(NAMED\s*)?<", query, re.I):
            raise ToolError("only local read-only SELECT/ASK queries are allowed (no SERVICE, FROM or updates)")
        try:
            q = prepareQuery(self.kg.sparql_prefixes + query)
        except Exception as e:  # pyparsing errors are not one class
            raise ToolError(f"SPARQL syntax error: {e}") from e
        if q.algebra.name not in ("SelectQuery", "AskQuery"):
            raise ToolError("only SELECT and ASK queries are allowed")
        res = self.kg.g.query(q)
        if q.algebra.name == "AskQuery":
            return {"ask": bool(res.askAnswer)}
        rows = []
        for i, row in enumerate(res):
            if i >= MAX_ROWS:
                break
            rows.append({str(v): (self.short(row[v]) if row[v] is not None else None) for v in res.vars})
        return {"columns": [str(v) for v in res.vars], "rows": rows, "truncated": len(rows) == MAX_ROWS}

    def recommend_for_user(self, user_id: str) -> dict:
        uri = self.resolve(user_id)
        if (uri, RDF.type, CORE.User) not in self.kg.g:
            raise ToolError(f"{user_id} is not a {self.kg.mapping.user_noun}")
        r = self.rec.recommend(uri, 5)
        return {
            "user": self.short(uri), "eligible_items": r["eligible"], "cold_start": r["cold_start"],
            "ranked": [
                {"rank": it["rank"], "item": self.short(URIRef(it["item"]["uri"])), "name": it["item"]["name"],
                 "score": it["score"], "value": it["item"]["value"],
                 "reasons": [x["text"] for x in it["reasons"]]}
                for it in r["items"]
            ],
        }

    def find_audience(self, item_id: str) -> dict:
        item = self.kg.item_by_uri(self.resolve(item_id))
        if item is None:
            raise ToolError(f"{item_id} is not a {self.kg.mapping.item_noun}")
        a = self.aud.find(item.id, 8)
        return {
            "item": self.short(item.uri), "segment": a["segment"],
            "best_fits": [{"user": self.short(URIRef(u["user"]["uri"])), "name": u["user"]["name"], "fit": u["score"],
                           "reasons": [x["text"] for x in u["reasons"]]} for u in a["users"]],
            "unreachable": [{"user": self.short(self.kg.user_uri(b["user"]["id"])), "blocked_by": b["blocked_by"]}
                            for b in a["unreachable"]],
        }

    def call(self, name: str, args: dict) -> Any:
        fn = getattr(self, name, None)
        if name not in {t["name"] for t in TOOLS} or fn is None:
            raise ToolError(f"unknown tool {name}")
        with self.kg.lock:
            return fn(**args)


class ConfigError(Exception):
    """The chosen provider is not set up (missing key, unknown provider)."""


def provider_config() -> dict:
    """Which backend answers questions. Nebius wins when its key is present, unless ASK_PROVIDER says otherwise."""
    provider = os.environ.get("ASK_PROVIDER", "").strip().lower() or (
        "nebius" if os.environ.get("NEBIUS_API_KEY") else "anthropic")
    if provider == "nebius":
        return {"provider": "nebius", "label": "Nebius Token Factory",
                "model": os.environ.get("NEBIUS_MODEL", NEBIUS_DEFAULT_MODEL),
                "configured": bool(os.environ.get("NEBIUS_API_KEY"))}
    if provider == "anthropic":
        return {"provider": "anthropic", "label": "Claude API", "model": MODEL,
                "configured": bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
                or None}  # None: may still work through an `ant auth login` profile
    raise ConfigError(f"ASK_PROVIDER must be 'nebius' or 'anthropic', not '{provider}'")


def openai_tools() -> list[dict]:
    """The same tools in the OpenAI function-calling format Nebius uses."""
    return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                              "parameters": t["input_schema"]}} for t in TOOLS]


def extract_json(text: str) -> dict | None:
    """Pull the answer object out of a model reply: strips <think> blocks and ``` fences."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text).strip()
    for candidate in (text, text[text.find("{"): text.rfind("}") + 1] if "{" in text else ""):
        try:
            data = json.loads(candidate)
            if isinstance(data, dict) and "answer" in data:
                return data
        except json.JSONDecodeError:
            continue
    return None


class AskEngine:
    def __init__(self, tools: GraphTools, client=None, provider: str | None = None, model: str | None = None):
        self.tools = tools
        self._client = client
        self._provider = provider
        self._model = model
        self.system = build_system(tools.kg)

    @property
    def config(self) -> dict:
        cfg = provider_config()
        if self._provider:
            cfg = {**cfg, "provider": self._provider}
        if self._model:
            cfg = {**cfg, "model": self._model}
        return cfg

    @property
    def client(self):
        if self._client is None:
            cfg = self.config
            if cfg["provider"] == "nebius":
                key = os.environ.get("NEBIUS_API_KEY")
                if not key:
                    raise ConfigError("NEBIUS_API_KEY is not set. Set it in the shell that starts the API, then restart it.")
                self._client = openai.OpenAI(base_url=NEBIUS_BASE_URL, api_key=key)
            else:
                # resolves ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN or an `ant auth login` profile
                self._client = anthropic.Anthropic()
        return self._client

    def ask(self, question: str, nebius_key: str | None = None, nebius_model: str | None = None) -> AskResult:
        """nebius_key: a visitor's own key (bring your own key); used for this request only, never stored."""
        if nebius_key:
            client = openai.OpenAI(base_url=NEBIUS_BASE_URL, api_key=nebius_key)
            return self._ask_openai_compatible(question, client, nebius_model or self.config_model("nebius"))
        if self.config["provider"] == "nebius":
            return self._ask_openai_compatible(question, self.client, self.config["model"])
        return self._ask_anthropic(question)

    def config_model(self, provider: str) -> str:
        return self._model or (os.environ.get("NEBIUS_MODEL", NEBIUS_DEFAULT_MODEL) if provider == "nebius" else MODEL)

    # ------------------------------------------------------------------ shared

    def _run_tool(self, name: str, args: dict, steps: list[Step]) -> tuple[str, bool]:
        s0 = time.perf_counter()
        try:
            out = self.tools.call(name, args)
            steps.append(Step(name, args, out, ms=round((time.perf_counter() - s0) * 1000)))
            return json.dumps(out, ensure_ascii=False), False
        except (ToolError, TypeError) as e:
            steps.append(Step(name, args, None, str(e), round((time.perf_counter() - s0) * 1000)))
            return f"Error: {e}", True

    # ------------------------------------------------------------------ Claude

    def _ask_anthropic(self, question: str) -> AskResult:
        t0 = time.perf_counter()
        messages: list[dict] = [{"role": "user", "content": question}]
        steps: list[Step] = []
        usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
        meta = ("anthropic", MODEL)

        for turn in range(1, MAX_TURNS + 1):
            response = self.client.beta.messages.create(
                model=MODEL,
                max_tokens=16000,
                system=self.system,
                tools=TOOLS,
                messages=messages,
                output_config={"effort": "medium", "format": {"type": "json_schema", "schema": ANSWER_SCHEMA}},
                cache_control={"type": "ephemeral"},  # system + tools are identical on every call
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",                  # on a policy decline, re-run on a fallback model
            )
            for k in usage:
                usage[k] += getattr(response.usage, k, 0) or 0

            if response.stop_reason == "refusal":
                return self._result(question, "The model declined to answer this question.", False, [], steps,
                                    turn, t0, usage, "refusal", meta)
            if response.stop_reason == "max_tokens":
                return self._result(question, "The answer was cut off (output limit). Try a narrower question.",
                                    False, [], steps, turn, t0, usage, "max_tokens", meta)

            # keep every block (thinking included) unchanged for the next request
            messages.append({"role": "assistant", "content": response.content})
            tool_uses = [b for b in response.content if b.type == "tool_use"]

            if response.stop_reason != "tool_use" or not tool_uses:
                text = next((b.text for b in response.content if b.type == "text"), "")
                return self._final(question, extract_json(text), text, steps, turn, t0, usage, meta)

            results = []
            for block in tool_uses:
                content, is_error = self._run_tool(block.name, block.input if isinstance(block.input, dict) else {}, steps)
                result = {"type": "tool_result", "tool_use_id": block.id, "content": content}
                if is_error:
                    result["is_error"] = True
                results.append(result)
            messages.append({"role": "user", "content": results})

        return self._result(question, f"Stopped after {MAX_TURNS} tool rounds without a final answer.",
                            False, [], steps, MAX_TURNS, t0, usage, "max_turns", meta)

    # ------------------------------------------------------------------ Nebius (OpenAI-compatible)

    def _ask_openai_compatible(self, question: str, client, model: str) -> AskResult:
        t0 = time.perf_counter()
        meta = ("nebius", model)
        system = self.system + ("\n\nWhen you are done calling tools, reply with only a JSON object (no prose around it) "
                           "with keys: answer (string), citations (list of {n, entity, evidence}), answerable (boolean).")
        messages: list[dict] = [{"role": "system", "content": system}, {"role": "user", "content": question}]
        steps: list[Step] = []
        usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}

        def track(resp):
            u = getattr(resp, "usage", None)
            usage["input_tokens"] += getattr(u, "prompt_tokens", 0) or 0
            usage["output_tokens"] += getattr(u, "completion_tokens", 0) or 0

        for turn in range(1, MAX_TURNS + 1):
            resp = client.chat.completions.create(
                model=model, messages=messages, tools=openai_tools(), tool_choice="auto",
                temperature=0.2, max_tokens=4096,
            )
            track(resp)
            choice = resp.choices[0]
            msg = choice.message
            calls = msg.tool_calls or []
            if choice.finish_reason == "length" and not calls:
                return self._result(question, "The answer was cut off (output limit). Try a narrower question.",
                                    False, [], steps, turn, t0, usage, "max_tokens", meta)
            if not calls:
                data = extract_json(msg.content or "")
                if data is None:
                    # the model answered in prose: ask it once to restate as the schema, no new facts
                    messages.append({"role": "assistant", "content": msg.content or ""})
                    messages.append({"role": "user", "content": "Restate your answer as the JSON object described "
                                     "in the system prompt. Use only facts from the tool results above."})
                    resp = client.chat.completions.create(
                        model=model, messages=messages, temperature=0, max_tokens=2048,
                        response_format={"type": "json_schema",
                                         "json_schema": {"name": "answer", "schema": ANSWER_SCHEMA, "strict": True}},
                    )
                    track(resp)
                    data = extract_json(resp.choices[0].message.content or "")
                    turn += 1
                return self._final(question, data, msg.content or "", steps, turn, t0, usage, meta)

            messages.append({
                "role": "assistant", "content": msg.content or "",
                "tool_calls": [{"id": c.id, "type": "function",
                                "function": {"name": c.function.name, "arguments": c.function.arguments}}
                               for c in calls],
            })
            for c in calls:
                try:
                    args = json.loads(c.function.arguments or "{}")
                    if not isinstance(args, dict):
                        raise ValueError
                except (json.JSONDecodeError, ValueError):
                    steps.append(Step(c.function.name, {"raw": c.function.arguments}, None, "arguments were not valid JSON"))
                    content = "Error: arguments were not a valid JSON object"
                else:
                    content, _ = self._run_tool(c.function.name, args, steps)
                messages.append({"role": "tool", "tool_call_id": c.id, "content": content})

        return self._result(question, f"Stopped after {MAX_TURNS} tool rounds without a final answer.",
                            False, [], steps, MAX_TURNS, t0, usage, "max_turns", meta)

    # ------------------------------------------------------------------ grounding

    def _final(self, question, data, raw_text, steps, turns, t0, usage, meta) -> AskResult:
        if data is None:
            clean = re.sub(r"<think>.*?</think>", "", raw_text or "", flags=re.S).strip()
            return self._result(question, clean or "No answer was returned.", False, [], steps, turns, t0, usage,
                                "unparsed", meta)
        seen = json.dumps([s.output for s in steps], ensure_ascii=False)
        citations = []
        for c in data.get("citations", []) or []:
            if not isinstance(c, dict):
                continue
            entity = str(c.get("entity", ""))
            in_graph = self.tools.exists(entity)
            citations.append({
                "n": c.get("n"), "entity": entity, "evidence": str(c.get("evidence", "")),
                "label": self.tools.kg.label(self.tools.resolve(entity)) if in_graph else entity,
                "in_graph": in_graph,
                # the strongest check: the entity came back from a tool during this answer
                "seen_in_tools": bool(entity) and entity in seen,
            })
        return self._result(question, str(data.get("answer", "")), bool(data.get("answerable", True)), citations,
                            steps, turns, t0, usage, "end_turn", meta)

    @staticmethod
    def _result(question, answer, answerable, citations, steps, turns, t0, usage, stop, meta) -> AskResult:
        provider, model = meta
        return AskResult(question, answer, answerable, citations, steps, model, provider, turns,
                         round(time.perf_counter() - t0, 2), usage, stop)
