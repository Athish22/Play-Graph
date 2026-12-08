"""HTTP API. Run:  uvicorn playgraph.api:app --reload  (from backend/)

Every knowledge-base route lives under /api/w/{workspace}/. The built-in demo
is the workspace "playgraph"; uploads add more.
"""

from __future__ import annotations

import os
import re
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

import anthropic
import openai
from fastapi import FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from rdflib import URIRef
from rdflib.namespace import SKOS
from rdflib.util import from_n3

from .ask import ConfigError, provider_config
from .graph import QUERY_DIR
from .mapping import MappingError
from .namespaces import CORE
from .recommend import item_dict, user_dict
from .workspace import BACKEND_DIR, BUILTIN, DATA_DIR, Engine, UploadError, Workspaces

TEMPLATES_DIR = BACKEND_DIR / "templates"
DEFAULT_STATIC = BACKEND_DIR.parent / "frontend" / "dist"


class State:
    ws: Workspaces


state = State()


def boot(events_path: Path | None = None, root: Path | None = None) -> None:
    events = events_path or Path(os.environ.get("PLAYGRAPH_EVENTS", DATA_DIR / "events.ttl"))
    root = root or Path(os.environ.get("WORKSPACES_DIR", BACKEND_DIR / "workspaces"))
    state.ws = Workspaces(root, events)
    state.ws.get(BUILTIN)  # warm the demo


@asynccontextmanager
async def lifespan(_: FastAPI):
    boot()
    yield


app = FastAPI(title="PlayGraph", version="0.2.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"], allow_headers=["*"])

Lang = Query("en", pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]+)?$")


def engine(ws: str) -> Engine:
    try:
        return state.ws.get(ws)
    except KeyError:
        raise HTTPException(404, f"unknown workspace '{ws}'")
    except MappingError as e:
        raise HTTPException(500, f"workspace '{ws}' no longer loads: {e}")


def user_or_404(e: Engine, user_id: str) -> URIRef:
    uri = e.kg.user_uri(user_id)
    if uri is None:
        raise HTTPException(404, f"unknown {e.kg.mapping.user_noun} '{user_id}'")
    return uri


def item_or_404(e: Engine, item_id: str):
    if item_id not in e.kg.items:
        raise HTTPException(404, f"unknown {e.kg.mapping.item_noun} '{item_id}'")
    return e.kg.items[item_id]


def flag(name: str, default: str) -> bool:
    return os.environ.get(name, default).lower() not in ("0", "false", "no", "")


# ------------------------------------------------------------------ workspaces

@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/workspaces")
def workspaces():
    lim = state.ws.limits
    return {
        "workspaces": state.ws.list(),
        "limits": {"upload_mb": lim.upload_bytes // (1024 * 1024), "triples": lim.triples,
                   "uploads_allowed": lim.uploads_allowed, "delete_allowed": flag("PLAYGRAPH_ALLOW_DELETE", "1"),
                   "persistent": flag("PLAYGRAPH_PERSISTENT", "1")},
    }


def upload_error(e: UploadError) -> HTTPException:
    return HTTPException(422, {"message": "; ".join(e.problems), "problems": e.problems, "suggested_mapping": e.suggestion})


@app.post("/api/workspaces/rdf", status_code=201)
async def upload_rdf(name: str = Form(..., min_length=1, max_length=60), files: list[UploadFile] = File(...)):
    data = [(f.filename or "data.ttl", await f.read(state.ws.limits.upload_bytes + 1)) for f in files]
    try:
        return state.ws.create_from_rdf(name.strip(), data)
    except UploadError as e:
        raise upload_error(e)


@app.post("/api/workspaces/csv", status_code=201)
async def upload_csv(
    name: str = Form(..., min_length=1, max_length=60),
    files: list[UploadFile] = File(...),
    description: str = Form("", max_length=300),
    item: str = Form("item", max_length=30), items: str = Form("", max_length=30),
    user: str = Form("user", max_length=30), users: str = Form("", max_length=30),
    positive_verb: str = Form("liked", max_length=30), negative_verb: str = Form("dismissed", max_length=30),
    positive_action: str = Form("", max_length=30), negative_action: str = Form("", max_length=30),
):
    nouns = {"description": description, "item": item, "items": items or item + "s", "user": user,
             "users": users or user + "s", "positive_verb": positive_verb, "negative_verb": negative_verb,
             "positive_action": positive_action or "I like this", "negative_action": negative_action or "Not for me"}
    data = {(f.filename or "").lower(): await f.read(state.ws.limits.upload_bytes + 1) for f in files}
    try:
        return state.ws.create_from_csv(name.strip(), nouns, data)
    except UploadError as e:
        raise upload_error(e)


@app.delete("/api/workspaces/{ws}", status_code=204)
def delete_workspace(ws: str):
    if not flag("PLAYGRAPH_ALLOW_DELETE", "1"):
        raise HTTPException(403, "deleting workspaces is turned off on this server")
    if not state.ws.exists(ws):
        raise HTTPException(404, f"unknown workspace '{ws}'")
    try:
        state.ws.delete(ws)
    except UploadError as e:
        raise HTTPException(403, e.problems[0])
    return Response(status_code=204)


@app.get("/api/templates/{name}")
def template(name: str):
    if not re.match(r"^[a-z\-]+\.(csv|ttl)$", name) or not (TEMPLATES_DIR / name).exists():
        raise HTTPException(404, "no such template")
    return FileResponse(TEMPLATES_DIR / name, filename=name)


@app.get("/api/w/{ws}/files/{name}")
def workspace_file(ws: str, name: str):
    """The stored RDF of an uploaded workspace (a CSV upload's converted Turtle and mapping)."""
    if ws == BUILTIN or not state.ws.exists(ws) or not re.match(r"^[\w.\-]+$", name):
        raise HTTPException(404, "no such file")
    files, _ = state.ws.files_of(ws)
    match = next((f for f in files if f.name == name), None)
    if match is None:
        raise HTTPException(404, "no such file")
    return FileResponse(match, filename=name, media_type="text/turtle")


# ------------------------------------------------------------------ meta

@app.get("/api/w/{ws}/info")
def info(ws: str, lang: str = Lang):
    e = engine(ws)
    kg, m = e.kg, e.kg.mapping
    meta = state.ws._meta(ws) or {}
    users = sorted(kg.user_ids(), key=lambda u: -len(kg.positive(kg.user_uri(u))))
    items = sorted(kg.items.values(), key=lambda it: -len(list(kg.g.objects(it.uri, CORE.positiveBy))))
    top_user = kg.label(kg.user_uri(users[0]), lang) if users else None
    top_item = items[0] if items else None
    fam = kg.family(top_item) if top_item else None
    examples = []
    if top_user:
        examples.append(f"What should {top_user} try next, and why?")
    if fam is not None:
        examples.append(f"Which {m.item_plural} are about {kg.label(fam, lang)}?")
    if top_item:
        examples.append(f"Who are the best {m.user_plural} to target for {top_item.name}, and who can't it reach?")
    if users:
        examples.append(f"Which {m.user_plural} have {m.positive_verb} the most {m.item_plural}?")
    examples.append(f"Which concepts have no {m.item_plural} yet?")
    return {
        "slug": ws, "name": meta.get("name", m.name), "description": meta.get("description") or m.description,
        "source": meta.get("source"), "files": meta.get("files", []),
        "nouns": m.nouns(), "languages": kg.languages,
        "features": [{"property": kg.short(f.uri), "label": f.label, "weight": f.weight} for f in m.features],
        "eligibility": kg.eligibility_options(lang),
        "value": {"label": m.value.label, "higher_is_better": m.value.higher_is_better} if m.value else None,
        "default_user": users[0] if users else None,
        "default_item": top_item.id if top_item else None,
        "default_item_ref": kg.short(top_item.uri) if top_item else None,  # the map's id for it
        "examples": examples[:5],
        "stats": {**kg.stats(), "load_seconds": e.load_seconds},
        "warnings": kg.warnings(),
    }


@app.get("/api/w/{ws}/queries")
def queries(ws: str):
    """The SPARQL behind the engine, so it can be shown, not just described."""
    e = engine(ws)
    out = []
    for p in sorted(QUERY_DIR.rglob("*.rq")):
        out.append({
            "name": p.stem,
            "kind": "rule" if p.parent.name == "rules" else "query",
            "inferred": e.kg.report.added_by_rule.get(p.stem),
            "sparql": p.read_text(encoding="utf-8"),
        })
    out.append({"name": "eligibility (generated from the mapping)", "kind": "query", "inferred": None,
                "sparql": e.kg.eligibility_sparql})
    return out


@app.get("/api/w/{ws}/taxonomy")
def taxonomy(ws: str, lang: str = Lang):
    kg = engine(ws).kg

    def node(c, seen):
        wd = kg.wikidata(c)
        children = sorted((ch for ch in kg.asserted.subjects(SKOS.broader, c) if ch not in seen),
                          key=lambda x: kg.label(x, lang))
        return {
            "id": kg.concept_ids.add(c),
            "label": kg.label(c, lang),
            "wikidata": {"id": str(wd[1]).rsplit("/", 1)[-1], "match": wd[0], "label": kg.label(wd[1], lang)} if wd else None,
            "children": [node(ch, seen | {ch}) for ch in children],
        }

    groups: dict[str, list] = {}
    for c in kg.concepts:
        sch = kg.scheme(c, lang)
        if not any(kg.scheme(p, lang) == sch for p in kg.parents.get(c, [])):
            groups.setdefault(sch, []).append(c)
    return [{"id": sch, "label": sch, "concepts": [node(c, {c}) for c in sorted(tops, key=lambda x: kg.label(x, lang))]}
            for sch, tops in sorted(groups.items())]


# ------------------------------------------------------------------ users

@app.get("/api/w/{ws}/users")
def users(ws: str, lang: str = Lang):
    e = engine(ws)
    return [user_dict(e.kg, e.kg.user_uri(u), lang) for u in e.kg.user_ids()]


@app.get("/api/w/{ws}/users/{user_id}")
def user(ws: str, user_id: str, lang: str = Lang):
    e = engine(ws)
    return user_dict(e.kg, user_or_404(e, user_id), lang)


class NewUser(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    interests: list[str] = Field(min_length=1, max_length=12)
    eligibility: dict[str, str] = Field(default_factory=dict)


@app.post("/api/w/{ws}/users", status_code=201)
def create_user(ws: str, body: NewUser, lang: str = Lang):
    e = engine(ws)
    kg = e.kg
    unknown = [i for i in body.interests if i not in kg.concept_ids.by_id]
    if unknown:
        raise HTTPException(422, f"unknown interests {unknown}")
    chosen = {}
    options = kg.eligibility_options(lang)
    for key, value in body.eligibility.items():
        if not key.isdigit() or int(key) >= len(options):
            raise HTTPException(422, f"unknown eligibility rule {key}")
        if value not in {o["value"] for o in options[int(key)]["options"]}:
            raise HTTPException(422, f"'{value}' is not a known {options[int(key)]['label']}")
        chosen[int(key)] = from_n3(value)
    uri = kg.create_user(body.name.strip(), [kg.concept_ids.by_id[i] for i in body.interests], chosen)
    return user_dict(kg, uri, lang)


class Event(BaseModel):
    type: str = Field(pattern="^(positive|negative)$")
    item_id: str


@app.post("/api/w/{ws}/users/{user_id}/events")
def record_event(ws: str, user_id: str, body: Event, lang: str = Lang, limit: int = Query(10, ge=1, le=40)):
    e = engine(ws)
    user = user_or_404(e, user_id)
    item = item_or_404(e, body.item_id)
    t = time.perf_counter()
    e.kg.record_event(user, body.type, item.uri)
    reason_ms = round((time.perf_counter() - t) * 1000)
    return {**e.rec.recommend(user, limit, lang), "reasoning_ms": reason_ms}


# ------------------------------------------------------------------ recommendations

@app.get("/api/w/{ws}/recommend/{user_id}")
def recommend(ws: str, user_id: str, lang: str = Lang, limit: int = Query(10, ge=1, le=40)):
    e = engine(ws)
    user = user_or_404(e, user_id)
    t = time.perf_counter()
    result = e.rec.recommend(user, limit, lang)
    return {**result, "took_ms": round((time.perf_counter() - t) * 1000)}


@app.get("/api/w/{ws}/items")
def items(ws: str, lang: str = Lang):
    e = engine(ws)
    return [item_dict(e.kg, it, lang) for it in e.kg.items.values()]


@app.get("/api/w/{ws}/audience/{item_id}")
def audience(ws: str, item_id: str, lang: str = Lang, limit: int = Query(15, ge=1, le=100)):
    e = engine(ws)
    item_or_404(e, item_id)
    t = time.perf_counter()
    result = e.aud.find(item_id, limit, lang)
    return {**result, "took_ms": round((time.perf_counter() - t) * 1000)}


# ------------------------------------------------------------------ export

EXPORTS = {
    "ttl": ("turtle", "text/turtle", False),
    "jsonld": ("json-ld", "application/ld+json", False),
    "trig": ("trig", "application/trig", True),  # keeps the asserted / inferred named graphs
}


@app.get("/api/w/{ws}/export.{fmt}")
def export(ws: str, fmt: str, inferred: bool = True):
    if fmt not in EXPORTS:
        raise HTTPException(404, "use .ttl, .jsonld or .trig")
    kg = engine(ws).kg
    rdf_format, mime, named = EXPORTS[fmt]
    with kg.lock:
        if named:
            data = kg.dataset().serialize(format=rdf_format)
        else:
            data = (kg.g if inferred else kg.asserted).serialize(format=rdf_format)
    return Response(data, media_type=mime, headers={"Content-Disposition": f'inline; filename="{ws}.{fmt}"'})


# ------------------------------------------------------------------ map

@app.get("/api/w/{ws}/map/{space}")
def entity_map(ws: str, space: str, lang: str = Lang):
    from .embedding import SPACES, build_map
    if space not in SPACES:
        raise HTTPException(404, f"space must be one of {list(SPACES)}")
    e = engine(ws)
    key = (space, lang, e.kg.version)  # user positions move after events
    if key not in e.maps:
        with e.kg.lock:
            t = time.perf_counter()
            if len(e.maps) > 8:
                e.maps.clear()
            e.maps[key] = {**build_map(e.kg, space, lang), "took_ms": round((time.perf_counter() - t) * 1000)}
    return e.maps[key]


# ------------------------------------------------------------------ ask (an LLM, grounded in the graph)

class RateLimiter:
    """Sliding one-hour window per client, so a public deployment cannot drain the server's key."""

    def __init__(self):
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, client: str, per_hour: int) -> bool:
        if per_hour <= 0:
            return True
        now = time.time()
        with self.lock:
            q = self.hits[client]
            while q and now - q[0] > 3600:
                q.popleft()
            if len(q) >= per_hour:
                return False
            q.append(now)
            return True


limiter = RateLimiter()


def client_id(request: Request) -> str:
    if flag("PLAYGRAPH_TRUST_PROXY", "0"):
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit() -> int:
    try:
        return int(os.environ.get("ASK_RATE_PER_HOUR", "30"))
    except ValueError:
        return 30


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=500)


@app.get("/api/ask/status")
def ask_status():
    """Which model answers questions, and whether its key is set (never the key itself)."""
    try:
        cfg = provider_config()
    except ConfigError as e:
        cfg = {"provider": None, "label": None, "model": None, "configured": False, "error": str(e)}
    return {**cfg, "rate_per_hour": rate_limit(), "bring_your_own_key": True}


NEBIUS_SETUP = "Set NEBIUS_API_KEY where the API runs (and optionally NEBIUS_MODEL), then restart it."
CLAUDE_SETUP = "Run `ant auth login` or set ANTHROPIC_API_KEY, then restart the API."
MODEL_RE = re.compile(r"^[\w.\-/:]{1,100}$")


@app.post("/api/w/{ws}/ask")
def ask(ws: str, body: Question, request: Request,
        x_nebius_key: str | None = Header(None), x_nebius_model: str | None = Header(None)):
    e = engine(ws)
    own_key = (x_nebius_key or "").strip() or None
    if x_nebius_model and not MODEL_RE.match(x_nebius_model):
        raise HTTPException(422, "that model id is not valid")
    per_hour = rate_limit() * (4 if own_key else 1)
    if not limiter.allow(client_id(request), per_hour):
        raise HTTPException(429, f"Question limit reached ({per_hour} per hour). Try again later"
                                 + ("." if own_key else ", or add your own Nebius key."))
    try:
        return e.asker.ask(body.question.strip(), nebius_key=own_key, nebius_model=x_nebius_model).to_dict()
    except ConfigError as err:
        raise HTTPException(503, str(err))
    # --- Nebius Token Factory (OpenAI-compatible SDK)
    except openai.AuthenticationError:
        raise HTTPException(503, "Nebius rejected the API key." + ("" if own_key else f" {NEBIUS_SETUP}"))
    except openai.NotFoundError:
        model = x_nebius_model or provider_config()["model"]
        raise HTTPException(503, f"Nebius does not serve the model '{model}'. "
                                 "Use a model id from scripts/check_nebius.py.")
    except openai.RateLimitError:
        raise HTTPException(429, "Nebius is rate limiting requests. Wait a moment and ask again.")
    except openai.BadRequestError as err:
        raise HTTPException(502, f"Nebius refused the request (the model may not support tool calling): {err.message}")
    except openai.APIConnectionError:
        raise HTTPException(503, "Could not reach Nebius Token Factory. Check the internet connection.")
    except openai.APIStatusError as err:
        raise HTTPException(502, f"Nebius API error {err.status_code}: {err.message}")
    # --- Claude API
    except anthropic.AuthenticationError:
        raise HTTPException(503, f"Claude credentials were rejected. {CLAUDE_SETUP}")
    except anthropic.PermissionDeniedError:
        raise HTTPException(503, "These Claude credentials are not allowed to use this model.")
    except anthropic.RateLimitError:
        raise HTTPException(429, "Claude is rate limiting requests. Wait a moment and ask again.")
    except anthropic.APIConnectionError:
        raise HTTPException(503, "Could not reach the Claude API. Check the internet connection.")
    except anthropic.APIStatusError as err:
        raise HTTPException(502, f"Claude API error {err.status_code}: {err.message}")
    except TypeError as err:  # the Anthropic SDK raises this when no credentials can be found at all
        if "auth" in str(err).lower() or "api_key" in str(err).lower():
            raise HTTPException(503, f"No AI credentials found. {NEBIUS_SETUP} Or, for Claude: {CLAUDE_SETUP}")
        raise


# ------------------------------------------------------------------ the built UI (one URL in production)

_static = Path(os.environ.get("STATIC_DIR", DEFAULT_STATIC))
if (_static / "index.html").exists():
    app.mount("/", StaticFiles(directory=_static, html=True), name="ui")
