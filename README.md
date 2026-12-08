---
title: PlayGraph
emoji: 🕸️
colorFrom: blue
colorTo: green
sdk: docker
app_port: 7860
pinned: false
---

# PlayGraph

Explainable recommendations built only on a knowledge graph, for any domain.
Ranking uses no machine learning and no LLM: RDF, a SKOS taxonomy, rules written in SPARQL, and Wikidata links.
The built-in demo is a rewarded game offerwall; upload your own knowledge base (CSV or RDF) and the same engine recommends courses, recipes, jobs or anything else that has features drawn from a taxonomy.
An optional **Ask** tab puts a language model on top of the graph (Nebius Token Factory or Claude) to answer plain-language questions, grounded in the graph and showing its sources.

It answers two questions with the same graph and the same scorer:

- **For users:** which items should this user see, and why? (In the demo: which game offers should this player see?)
- **Audience for an item:** which users fit this item, what does that audience look like, and who can't it reach yet? (In the demo: the advertiser's view.)

## Bring your own knowledge base

PlayGraph's engine is domain-free. Open **Your data** and upload either:

- **CSV**: `items.csv` (required), plus `concepts.csv`, `users.csv`, `interactions.csv`. Templates (an online-courses example) download from the page and live in `backend/templates/`.
- **RDF** (Turtle, N-Triples, JSON-LD with an inline context) plus a `mapping.ttl` that aligns your classes and properties to the core ontology (`core:Item`, `core:User`, `core:feature`, `core:positive`, ...). Upload without a mapping and PlayGraph suggests one. See `backend/templates/mapping-template.ttl`.

Each upload becomes a named workspace; the games offerwall stays as the built-in demo.

## Host it on Hugging Face Spaces

1. Create a Space with the **Docker** SDK and push this repository to it (the front matter above configures it).
2. In the Space settings, add the secrets `NEBIUS_API_KEY` and `NEBIUS_MODEL` (a model that passes `python scripts/check_nebius.py`).
3. Visitors get `ASK_RATE_PER_HOUR` questions (default 30) per IP, or can paste their own Nebius key in the Ask tab; it stays in their browser tab.
Uploads live in `/tmp` and disappear when the Space restarts.

## Run it

```bash
# backend (Python 3.11+)
cd backend
python -m venv .venv && .venv/Scripts/activate      # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
uvicorn playgraph.api:app --port 8000

# frontend (Node 20+)
cd frontend
npm install
npm run dev            # http://localhost:5173
```

**Ask tab (optional):** everything else works without it. It needs a model provider, set in the terminal that starts the API.

**Nebius Token Factory** (used automatically when `NEBIUS_API_KEY` is set). PowerShell:

```powershell
$env:NEBIUS_API_KEY = "<your key>"           # from tokenfactory.nebius.com; never commit it
python scripts/check_nebius.py               # lists your models and checks one can call tools
$env:NEBIUS_MODEL = "<a model marked [ok]>"  # default: Qwen/Qwen3-235B-A22B
uvicorn playgraph.api:app --port 8000
```

**Claude:** run `ant auth login`, or set `ANTHROPIC_API_KEY`. Set `ASK_PROVIDER=anthropic` if both keys are present.

Tests: `cd backend && pytest`. There are 71 tests, covering uploads and the API as well; one of them checks the rule engine against the full OWL-RL closure from `owlrl`.

Clicks in the demo are added to `backend/data/events.nt`. Set `PLAYGRAPH_EVENTS=/some/other.nt` to keep them elsewhere, or delete that file to reset the demo. Uploaded knowledge bases are stored under `backend/workspaces/` (`WORKSPACES_DIR`), each with its own events file.

| Setting | Default | What it does |
|---|---|---|
| `PLAYGRAPH_MAX_UPLOAD_MB` | 5 | largest upload |
| `PLAYGRAPH_MAX_TRIPLES` | 60000 | largest stated graph; inferred facts are capped at 4x this |
| `PLAYGRAPH_MAX_WORKSPACES` | 50 | how many uploads the server keeps |
| `PLAYGRAPH_ALLOW_UPLOADS` / `PLAYGRAPH_ALLOW_DELETE` | 1 / 1 | turn uploads or deletion off |
| `ASK_RATE_PER_HOUR` | 30 | Ask questions per visitor per hour (4x with their own key) |
| `PLAYGRAPH_TRUST_PROXY` | 0 | read the visitor's IP from `X-Forwarded-For` (set on Hugging Face) |

## Architecture

```
 your knowledge base             playgraph/                                    frontend/
 ───────────────────             ──────────                                    ─────────
 data (RDF, or CSV        ─┐     core/core.ttl   core:Item, core:User, core:feature,
   converted to RDF)       │                     core:positive / negative, SKOS axioms
 mapping.ttl  ex:Course ⊑  ├─▶   graph.py ── asserted graph ─┐
   core:Item, ex:topic ⊑   │     mapping.py  nouns, weights, eligibility, value
   core:feature, ...       │                                 ▼
 events.nt    clicks      ─┘     reasoning.py  queries/rules/*.rq  ── inferred graph
                                 (OWL 2 RL subset lifts your data into the core vocabulary;
                                  run to a fixpoint; per-user incremental on events)
                                               │
                                               ▼
                                 eligibility     SPARQL generated from the mapping   (hard filter)
                                 scoring.py      taxonomy match, weighted Jaccard  65%
                                 coplay.py       2-hop "users like you"            25%
                                 recommend.py    value (log) 10%, diversity rerank
                                 explain.py      reasons + the triples behind them ─▶ For users
                                 audience.py     same scorer, reversed            ─▶ Audience
                                 ask.py          LLM tools over the graph         ─▶ Ask
                                 embedding.py    MDS of taste / hop distances     ─▶ Map
                                 workspace.py    named knowledge bases, uploads   ─▶ Your data
                                 api.py          FastAPI under /api/w/{workspace}/
```

The engine never names a domain class or property. A knowledge base declares its own terms as `rdfs:subClassOf` / `rdfs:subPropertyOf` the core ones, which is ordinary ontology alignment, and the reasoner copies its facts into the core vocabulary. The scorer, eligibility filter, explanations and the Ask tools only read core terms, so they work on any domain. Explanations still show the data's own property names ("has genre", "has topic"), because each core fact remembers which property stated it. See [docs/MAPPING.md](docs/MAPPING.md).

### How the semantic score works

Each user and each item becomes a weighted bag of concepts from the taxonomy:

| Path from a seed concept | Weight |
|---|---|
| the concept itself | 1.0 |
| parent (`skos:broader`) | 0.5 |
| grandparent | 0.25 |
| `skos:related` neighbour | 0.4 |

- **Seeds on the user side:** interests the user chose count 1.0. Interests learned from items they engaged with positively (rule `core:inferredInterest`) count 0.7.
- **Seeds on the item side:** each feature property has a `core:weight` in the mapping. In the demo, genre counts 1.0 and mechanics and themes 0.7 each.
- **Comparison:** the two bags are compared with weighted Jaccard, Σmin / Σmax. Every concept the two sides share is a reason that can be explained, for example: *"Your Merge and Manor Match's Match-3 are both Puzzle."*

### The reasoner

`owlrl` computes the full OWL-RL closure in about 10 s, which is too slow to run on every click. So `queries/rules/` implements only the OWL 2 RL rules the core ontology and mappings need, as SPARQL CONSTRUCT rules named after the spec: `prp-spo1`, `prp-inv`, `prp-symp`, `prp-trp`, `prp-dom`, `prp-rng` and `cax-sco`. There are also two domain rules:
- a user is interested in the concepts of items they engaged with positively, for every feature property the mapping marks `core:infersInterest true`;
- anyone with a positive interaction is a `core:ExperiencedUser`.

`test_rules_agree_with_full_owl_rl` checks that the rules derive everything `owlrl` derives for the properties the engine uses.

| Step | Time |
|---|---|
| Startup: full fixpoint | about 2–3 s |
| One click: rules re-run only for the affected user (valid because rules and events are monotonic) | about 0.1 s |
| One recommendation request | about 20 ms |

Stated and inferred facts live in separate graphs, so:
- the UI can show inferred links dashed;
- `/api/export.trig` publishes them as two named graphs.

### Wikidata

- **Links:** 38 concepts and countries have `skos:exactMatch` or `skos:closeMatch` links to Wikidata entities. Each QID was looked up on query.wikidata.org; none is made up.
- **Enrichment:** `scripts/enrich_wikidata.py` pulls English and German labels and Wikidata's own `P279` (subclass of) hierarchy into `wikidata_cache.ttl`, so the app runs offline.
- **Alignment check:** the script also reports how far our taxonomy agrees with Wikidata. Right now 14 of 25 of our `broader` links are confirmed. Most of the differences are deliberate business choices, such as treating Puzzle as Casual.

### Ask: questions in plain language, grounded in the graph

`playgraph/ask.py` gives the model read-only tools over the graph. Two backends share the tools and the grounding checks:
- **Nebius Token Factory:** OpenAI-compatible function calling at `https://api.tokenfactory.nebius.com/v1/`, with the model from `NEBIUS_MODEL`.
- **Claude:** `claude-opus-5-5`.

The tools:

| Tool | What it does |
|---|---|
| `search_entities` | finds ids by name (English or German) |
| `describe_entity` | every fact about one entity, each marked stated or inferred |
| `run_sparql` | SELECT/ASK only; no updates, no `SERVICE`, no `FROM`; at most 50 rows |
| `recommend_for_user`, `find_audience` | the same engines the other tabs use |

The model must answer only from these tools and return structured JSON: an answer with `[n]` markers, plus citations. The server then checks each citation:
- is the entity in the graph?
- did a tool return it while this answer was being made?

The UI shows the answer, each source with its check result, and the full trace of tool calls, including the SPARQL Claude wrote and the rows it got back. A write query is refused and shown as refused.

On Nebius:
- the model calls tools in OpenAI format;
- `<think>` blocks and code fences are stripped from its final JSON;
- if it answers in prose, one follow-up asks it to restate the answer in the JSON schema, using only facts from the tool results.

How it calls Claude:
- **A loop in our own code:** a manual tool loop on the Messages API, so every call can be logged.
- **Fixed settings:** effort `medium`, strict tool schemas, and prompt caching for the fixed system prompt and tools.
- **Refusal fallback:** if the model declines on policy grounds, the request is re-run on a fallback model (`fallbacks: "default"`).

The tests use scripted fake clients for both backends, so they need no credentials and cost nothing.

### Map: how close things are

`playgraph/embedding.py` places every item, user and concept in 2D (141 in the demo; large graphs are sampled to 1,200), in one of two spaces:
- **Taste space:** the same weighted concept vectors the recommender scores with, compared by cosine distance.
- **Graph distance:** shortest-path hops through stated links and the inferred interest links.

Both are flattened with classical MDS, which is closed-form and needs no training. The map says how much variance the two axes keep (about 16% for taste and 28% for graph). The neighbour list next to the map uses the full distances, not the 2D positions.

## Demo script (about 6 minutes)

1. **For players → Mia** (iOS, Germany, likes Match-3 and Decorating).
   - Tile Kingdom is first. Open "Why this game" and follow the route: three players who finished Gem Cascade also finished Tile Kingdom.
   - Point out Fantasy, shown as a dashed chip. Mia never said she likes Fantasy; the reasoner inferred it from Gem Cascade, and the route shows that.
2. Click **Mark as played** on Tile Kingdom.
   - One event triple is written, the reasoner runs for Mia only, and the list re-ranks in about 0.1 s.
   - The "up 3" and "new" markers show what moved.
3. **Noah**, or **New player** with Merge and Animals.
   - This is a cold start: there is no history, so co-play is switched off and its weight is shared out.
   - The results are still sensible, because the taxonomy covers the gap.
4. **Audience for a game → Realm of Crowns.**
   - Shows the ranked players who fit and the segment (devices, countries, what they like).
   - Under "can't reach yet": Ben would fit, but the game isn't on PC. That is a launch decision the client can act on.
5. **Ask** "What should Mia play next, and why?" Open the trace: the model searched for Mia, ran the recommender, and cited the games it returned.
6. **Map → Taste space.** Click Tile Kingdom: its neighbours are Gem Cascade, Match-3 and puzzle players.
7. **Your data.** Upload the four CSV templates from `backend/templates/` as "Online courses" (item: course, user: learner).
   - Every tab now speaks courses and learners. Dev gets Deep learning first; Cleo, who reads only German, never sees English-only courses.
   - Point out that no code changed: the CSV became RDF plus a ten-line mapping, downloadable from the report.
8. **How it works.** Show the rules with how many facts each one added, the eligibility SPARQL generated from the mapping, and download the graph as TriG.

## Talking points

- **No cost per request.** No model calls and no GPU. It answers in milliseconds on one CPU.
- **Explainable and auditable.** Every ranking carries the triples behind it. That helps support ("why did I see this?"), helps compliance, and helps advertisers trust the targeting.
- **Cold start is the normal case on an offerwall.** Many visitors arrive with no history. Collaborative filtering has nothing to work with for them; a taxonomy does.
- **Business rules are data.** Platform, country and "already engaged" are SPARQL constraints. They are not hidden in model features.
- **Not tied to one domain.** The engine reads a small core ontology; a mapping aligns any knowledge base to it. The same code ranks game offers and online courses.
- **Open standards.** Turtle, JSON-LD and TriG export, SKOS, and Wikidata alignment, with German labels for the DACH market.

## Next steps at production scale

- **A real triple store:** move to Oxigraph, GraphDB or Neptune and use SPARQL 1.1 Update for events. The rule files work unchanged.
- **Event streaming:** stream offer events (install, milestone reached, churn) into the graph. Weight interests by how recent they are, and use milestone depth instead of a single "completed" flag.
- **Tune the weights:** A/B test the score weights (65 / 25 / 10) and the taxonomy decay values.
- **Optional learning:** learn those weights later from conversions, keeping the graph as the explainable layer.
- **Data quality:** validate client-supplied offer data with SHACL shapes before it goes live.

## Layout

```
Dockerfile              one image for Hugging Face Spaces: builds the UI, serves it and the API on 7860
backend/
  data/                 demo knowledge base: ontology, taxonomy, Wikidata links + cache, games, users, mapping.ttl
  templates/            CSV templates (online-courses example) and an annotated RDF mapping template
  playgraph/            graph, mapping, reasoning, scoring, coplay, recommend, explain, audience,
                        ask, embedding, csv_import, suggest, workspace, api
  playgraph/core/       core.ttl: the domain-free core ontology
  playgraph/queries/    SPARQL: rules/*.rq (inference), coplay, players
  scripts/              seed_data.py, enrich_wikidata.py, check_nebius.py
  tests/                pytest
docs/MAPPING.md         how to map your own knowledge base
frontend/               Vite + React + TypeScript
```

All games, players, offers, courses and learners are fictional.
