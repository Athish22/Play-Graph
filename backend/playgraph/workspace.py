"""Workspaces: one knowledge base each, loaded on demand.

The built-in demo (PlayGraph offerwall, backend/data) is always there. Uploaded
knowledge bases live in WORKSPACES_DIR/<slug>/ as plain files:

    workspace.json     name, source, created
    files/*.ttl|.nt|.jsonld   the data and its mapping (a CSV upload is stored converted)
    events.nt          users created and interactions recorded in the UI

Limits keep a public deployment safe: upload size, triples, inferred triples,
number of workspaces, and how many stay loaded in memory at once.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from rdflib import Graph
from rdflib.namespace import RDF

from .ask import AskEngine, GraphTools
from .audience import AudienceFinder
from .csv_import import CsvError, convert
from .graph import FORMATS, KnowledgeGraph
from .mapping import MappingError
from .namespaces import CORE
from .reasoning import ReasoningLimit
from .recommend import Recommender
from .suggest import suggest_mapping

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data"
BUILTIN = "playgraph"
BUILTIN_FILES = ["ontology.ttl", "taxonomy.ttl", "wikidata_links.ttl", "wikidata_cache.ttl",
                 "games.ttl", "users.ttl", "mapping.ttl"]
CSV_NAMES = ("concepts.csv", "items.csv", "users.csv", "interactions.csv")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass
class Limits:
    upload_bytes: int = _env_int("PLAYGRAPH_MAX_UPLOAD_MB", 5) * 1024 * 1024
    triples: int = _env_int("PLAYGRAPH_MAX_TRIPLES", 60_000)
    workspaces: int = _env_int("PLAYGRAPH_MAX_WORKSPACES", 50)
    loaded: int = _env_int("PLAYGRAPH_MAX_LOADED", 6)
    uploads_allowed: bool = os.environ.get("PLAYGRAPH_ALLOW_UPLOADS", "1") not in ("0", "false", "no")


class UploadError(ValueError):
    def __init__(self, problems: list[str], suggestion: str | None = None):
        super().__init__("; ".join(problems))
        self.problems = problems
        self.suggestion = suggestion


@dataclass
class Engine:
    slug: str
    kg: KnowledgeGraph
    rec: Recommender
    aud: AudienceFinder
    asker: AskEngine
    load_seconds: float
    maps: dict = field(default_factory=dict)


def build_engine(slug: str, files: list[Path], events: Path | None, max_inferred: int | None = None) -> Engine:
    t = time.perf_counter()
    kg = KnowledgeGraph(files, events, max_inferred=max_inferred)
    rec = Recommender(kg)
    aud = AudienceFinder(kg, rec)
    asker = AskEngine(GraphTools(kg, rec, aud))
    return Engine(slug, kg, rec, aud, asker, round(time.perf_counter() - t, 2))


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "workspace"


def check_jsonld(text: str, name: str) -> None:
    """JSON-LD may pull remote @context documents; refuse them so uploads never make the server fetch URLs."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise UploadError([f"{name}: not valid JSON ({e.msg})"]) from e

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k in ("@context", "@import") and _has_remote(v):
                    raise UploadError([f"{name}: remote @context is not allowed; put the context inline"])
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)


def _has_remote(v) -> bool:
    if isinstance(v, str):
        return True
    if isinstance(v, list):
        return any(_has_remote(x) for x in v)
    if isinstance(v, dict):
        return "@import" in v and isinstance(v["@import"], str)
    return False


class Workspaces:
    def __init__(self, root: Path, builtin_events: Path | None = None, limits: Limits | None = None):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.builtin_events = builtin_events
        self.limits = limits or Limits()
        self.loaded: OrderedDict[str, Engine] = OrderedDict()
        self.lock = threading.RLock()

    # ------------------------------------------------------------------ listing

    def _meta(self, slug: str) -> dict | None:
        if slug == BUILTIN:
            return {"slug": BUILTIN, "name": "PlayGraph offerwall (demo)", "source": "builtin",
                    "description": "Fictional mobile and PC games on a rewarded offerwall, linked to Wikidata."}
        f = self.root / slug / "workspace.json"
        if not f.exists():
            return None
        return json.loads(f.read_text(encoding="utf-8"))

    def list(self) -> list[dict]:
        out = [self._meta(BUILTIN)]
        uploads = []
        for d in self.root.iterdir() if self.root.exists() else []:
            if d.is_dir() and not d.name.startswith(".") and (d / "workspace.json").exists():
                uploads.append(self._meta(d.name))
        uploads.sort(key=lambda m: m.get("created", ""), reverse=True)
        return out + uploads

    def exists(self, slug: str) -> bool:
        return self._meta(slug) is not None

    # ------------------------------------------------------------------ loading

    def files_of(self, slug: str) -> tuple[list[Path], Path | None]:
        if slug == BUILTIN:
            return [DATA_DIR / f for f in BUILTIN_FILES], self.builtin_events
        d = self.root / slug
        files = sorted(p for p in (d / "files").iterdir() if p.suffix.lower() in FORMATS)
        return files, d / "events.nt"

    def get(self, slug: str) -> Engine:
        with self.lock:
            if slug in self.loaded:
                self.loaded.move_to_end(slug)
                return self.loaded[slug]
            if not self.exists(slug):
                raise KeyError(slug)
            files, events = self.files_of(slug)
            engine = build_engine(slug, files, events, max_inferred=None if slug == BUILTIN else self.limits.triples * 4)
            self.loaded[slug] = engine
            while len(self.loaded) > self.limits.loaded:
                old = next(iter(self.loaded))
                if old == BUILTIN and len(self.loaded) > 1:
                    self.loaded.move_to_end(old)  # keep the demo warm
                    old = next(iter(self.loaded))
                self.loaded.pop(old)
            return engine

    # ------------------------------------------------------------------ uploads

    def _check_allowed(self, total_bytes: int) -> None:
        if not self.limits.uploads_allowed:
            raise UploadError(["uploads are turned off on this server"])
        if total_bytes > self.limits.upload_bytes:
            raise UploadError([f"upload is {total_bytes / 1e6:.1f} MB; the limit is {self.limits.upload_bytes / 1e6:.0f} MB"])
        if len(self.list()) - 1 >= self.limits.workspaces:
            raise UploadError([f"this server already holds {self.limits.workspaces} workspaces"])

    def _new_slug(self, name: str) -> str:
        base, n = slugify(name), 1
        slug = base
        while slug == BUILTIN or (self.root / slug).exists():
            n += 1
            slug = f"{base}-{n}"
        return slug

    def _finish(self, slug: str, name: str, source: str, staging: Path, description: str = "") -> dict:
        """Load the staged files; keep the workspace only if the engine accepts them."""
        files = sorted(p for p in (staging / "files").iterdir() if p.suffix.lower() in FORMATS)
        probe = Graph()
        for f in files:
            try:
                probe.parse(f, format=FORMATS[f.suffix.lower()])
            except Exception as e:  # parser errors are not one class
                raise UploadError([f"{f.name}: could not be parsed ({str(e).splitlines()[0][:200]})"]) from e
            if len(probe) > self.limits.triples:
                raise UploadError([f"more than {self.limits.triples:,} triples; the limit on this server"])
        has_mapping = (None, RDF.type, CORE.Mapping) in probe or \
            next(probe.triples((None, None, CORE.feature)), None) is not None
        try:
            engine = build_engine(slug, files, staging / "events.nt", max_inferred=self.limits.triples * 4)
        except (MappingError, ReasoningLimit) as e:
            problems = e.problems if isinstance(e, MappingError) else [str(e)]
            raise UploadError(problems, None if has_mapping else suggest_mapping(probe, name)) from e
        meta = {"slug": slug, "name": name, "source": source, "description": description or engine.kg.mapping.description,
                "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "files": [f.name for f in files]}
        (staging / "workspace.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        with self.lock:
            final = self.root / slug
            shutil.move(str(staging), str(final))
            engine.kg.events_path = final / "events.nt"
            self.loaded[slug] = engine
        return {**meta, "report": self.report(engine)}

    def _staging(self) -> Path:
        d = Path(tempfile.mkdtemp(prefix=".upload-", dir=self.root))
        (d / "files").mkdir()
        return d

    def create_from_rdf(self, name: str, uploads: list[tuple[str, bytes]]) -> dict:
        self._check_allowed(sum(len(b) for _, b in uploads))
        if not uploads:
            raise UploadError(["add at least one .ttl, .nt or .jsonld file"])
        staging = self._staging()
        try:
            for i, (fname, data) in enumerate(uploads):
                ext = Path(fname).suffix.lower()
                if ext not in FORMATS:
                    raise UploadError([f"{fname}: use .ttl, .nt or .jsonld (RDF/XML is not accepted)"])
                try:
                    text = data.decode("utf-8-sig")
                except UnicodeDecodeError as e:
                    raise UploadError([f"{fname}: must be UTF-8 text"]) from e
                if FORMATS[ext] == "json-ld":
                    check_jsonld(text, fname)
                safe = re.sub(r"[^A-Za-z0-9_.\-]+", "-", Path(fname).stem)[:60] or "file"
                clean = text.replace("\r\n", "\n")  # Windows would otherwise turn CRLF into CR CR LF
                (staging / "files" / f"{i:02d}-{safe}{ext}").write_text(clean, encoding="utf-8", newline="\n")
            return self._finish(self._new_slug(name), name, "rdf", staging)
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)

    def create_from_csv(self, name: str, nouns: dict, uploads: dict[str, bytes]) -> dict:
        self._check_allowed(sum(len(b) for b in uploads.values()))
        unknown = [n for n in uploads if n not in CSV_NAMES]
        if unknown:
            raise UploadError([f"unexpected file {', '.join(unknown)}; name files {', '.join(CSV_NAMES)}"])
        texts = {}
        for fname, data in uploads.items():
            try:
                texts[fname] = data.decode("utf-8-sig")
            except UnicodeDecodeError as e:
                raise UploadError([f"{fname}: must be UTF-8 text (in Excel: Save As, CSV UTF-8)"]) from e
        slug = self._new_slug(name)
        try:
            data_ttl, mapping_ttl, _ = convert(slug, name, nouns, texts)
        except CsvError as e:
            raise UploadError(e.problems) from e
        staging = self._staging()
        try:
            (staging / "files" / "data.ttl").write_text(data_ttl, encoding="utf-8", newline="\n")
            (staging / "files" / "mapping.ttl").write_text(mapping_ttl, encoding="utf-8", newline="\n")
            return self._finish(slug, name, "csv", staging, nouns.get("description", ""))
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)

    def delete(self, slug: str) -> None:
        if slug == BUILTIN:
            raise UploadError(["the built-in demo cannot be deleted"])
        with self.lock:
            self.loaded.pop(slug, None)
            d = self.root / slug
            if d.exists() and (d / "workspace.json").exists():
                shutil.rmtree(d)

    # ------------------------------------------------------------------ report

    @staticmethod
    def report(engine: Engine) -> dict:
        kg, m = engine.kg, engine.kg.mapping
        return {
            "items": len(kg.items), "users": len(kg.user_ids()), "concepts": len(kg.concepts),
            "triples": len(kg.asserted), "inferred": len(kg.inferred), "load_seconds": engine.load_seconds,
            "features": [{"property": kg.short(f.uri), "label": f.label, "weight": f.weight} for f in m.features],
            "eligibility": [r.label for r in m.eligibility],
            "value": m.value.label if m.value else None,
            "warnings": kg.warnings(),
        }


def temp_root() -> Path:
    return Path(tempfile.gettempdir()) / f"playgraph-{uuid.uuid4().hex[:8]}"
