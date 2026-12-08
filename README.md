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

Game-offer recommendations for a rewarded offerwall, built only on a knowledge graph.
Ranking uses no machine learning and no LLM: RDF, a SKOS taxonomy, rules written in SPARQL, and Wikidata links.
An optional **Ask** tab puts a language model on top of the graph (Nebius Token Factory or Claude) to answer plain-language questions, grounded in the graph and showing its sources.

It answers two questions with the same graph and the same scorer:

- **For players (internal):** which game offers should this player see, and why?
- **For advertisers (clients):** which players fit this game, what does that audience look like, and who can't the offer reach yet?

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

Tests: `cd backend && pytest`. There are 36 tests, and one of them checks the rule engine against the full OWL-RL closure from `owlrl`.

Clicks in the demo are added to `backend/data/events.ttl`. Set `PLAYGRAPH_EVENTS=/some/other.ttl` to keep them elsewhere, or delete that file to reset the demo.

## Architecture

```
 data/*.ttl                      playgraph/                                    frontend/
 ─────────                       ──────────                                    ─────────
 ontology.ttl   OWL classes ─┐
 taxonomy.ttl   SKOS concepts│   graph.py ── asserted graph ─┐
 wikidata_links skos:exact/  ├─▶          (Turtle + events)  │
                closeMatch   │                               ▼
 wikidata_cache labels, P279 │   reasoning.py  queries/rules/*.rq  ── inferred graph
 games.ttl      42 offers    │   (OWL 2 RL subset + 2 domain rules,
 users.ttl      25 players  ─┘    run to a fixpoint; per-user incremental on events)
 events.ttl     clicks                         │
                                               ▼
                                 eligibility.rq   platform, country, not engaged  (hard filter)
                                 scoring.py       taxonomy match, weighted Jaccard  65%
                                 coplay.rq/.py    2-hop "players like you"          25%
                                 recommend.py     payout (log) 10%, diversity rerank
                                 explain.py       reasons + the triples behind them ─▶ For players
                                 audience.py      same scorer, reversed            ─▶ For advertisers
                                 api.py           FastAPI, Turtle / JSON-LD / TriG ─▶ How it works
```

### How the semantic score works

Each player and each game becomes a weighted bag of concepts from the taxonomy:

| Path from a seed concept | Weight |
|---|---|
| the concept itself | 1.0 |
| parent (`skos:broader`) | 0.5 |
| grandparent | 0.25 |
| `skos:related` neighbour | 0.4 |

- **Seeds on the player side:** interests the player chose count 1.0. Interests learned from finished games (rule `fc:inferredInterest`) count 0.7.
- **Seeds on the game side:** genre counts 1.0. Mechanics and themes count 0.7 each.
- **Comparison:** the two bags are compared with weighted Jaccard, Σmin / Σmax. Every concept the two sides share is a reason that can be explained, for example: *"Your Merge and Manor Match's Match-3 are both Puzzle."*

### The reasoner

`owlrl` computes the full OWL-RL closure in about 10 s, which is too slow to run on every click. So `queries/rules/` implements only the OWL 2 RL rules this ontology needs, as SPARQL CONSTRUCT rules named after the spec: `prp-spo1`, `prp-inv`, `prp-symp`, `prp-trp`, `prp-dom`, `prp-rng` and `cax-sco`. There are also two domain rules:
- a player is interested in the genres and themes of the games they finished;
- anyone who finished an offer is an `fc:ExperiencedPlayer`.

`test_rules_agree_with_full_owl_rl` checks that the rules derive everything `owlrl` derives for the properties the engine uses.

| Step | Time |
|---|---|
| Startup: full fixpoint | about 2–3 s |
| One click: rules re-run only for the affected player (valid because rules and events are monotonic) | about 0.1 s |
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
| `recommend_for_player`, `find_audience` | the same engines the other tabs use |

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

`playgraph/embedding.py` places all 141 entities (games, players and concepts) in 2D, in one of two spaces:
- **Taste space:** the same weighted concept vectors the recommender scores with, compared by cosine distance.
- **Graph distance:** shortest-path hops through stated links and the inferred interest links.

Both are flattened with classical MDS, which is closed-form and needs no training. The map says how much variance the two axes keep (about 16% for taste and 28% for graph). The neighbour list next to the map uses the full distances, not the 2D positions.

## Demo script (about 5 minutes)

1. **For players → Mia** (iOS, Germany, likes Match-3 and Decorating).
   - Tile Kingdom is first. Open "Why this game" and follow the route: three players who finished Gem Cascade also finished Tile Kingdom.
   - Point out Fantasy, shown as a dashed chip. Mia never said she likes Fantasy; the reasoner inferred it from Gem Cascade, and the route shows that.
2. Click **Mark as played** on Tile Kingdom.
   - One event triple is written, the reasoner runs for Mia only, and the list re-ranks in about 0.1 s.
   - The "up 3" and "new" markers show what moved.
3. **Noah**, or **New player** with Merge and Animals.
   - This is a cold start: there is no history, so co-play is switched off and its weight is shared out.
   - The results are still sensible, because the taxonomy covers the gap.
4. **For advertisers → Realm of Crowns.**
   - Shows the ranked players who fit and the segment (devices, countries, what they like).
   - Under "can't reach yet": Ben would fit, but the game isn't on PC. That is a launch decision the client can act on.
5. **Ask** "What should Mia play next, and why?" Open the trace: the model searched for Mia, ran the recommender, and cited the games it returned. Every source shows "Returned by a tool in this answer".
6. **Map → Taste space.** Click Tile Kingdom: its neighbours are Gem Cascade, Match-3 and puzzle players. Switch to graph distance to see the same entity by link hops.
7. **How it works.**
   - Show the rules with how many facts each one added, and the SPARQL itself.
   - Show the taxonomy with Wikidata IDs, switch to Deutsch, and download the graph as TriG.

## Talking points

- **No cost per request.** No model calls and no GPU. It answers in milliseconds on one CPU.
- **Explainable and auditable.** Every ranking carries the triples behind it. That helps support ("why did I see this?"), helps compliance, and helps advertisers trust the targeting.
- **Cold start is the normal case on an offerwall.** Many visitors arrive with no history. Collaborative filtering has nothing to work with for them; a taxonomy does.
- **Business rules are data.** Platform, country and "already engaged" are SPARQL constraints. They are not hidden in model features.
- **Open standards.** Turtle, JSON-LD and TriG export, SKOS, and Wikidata alignment, with German labels for the DACH market.

## Next steps at production scale

- **A real triple store:** move to Oxigraph, GraphDB or Neptune and use SPARQL 1.1 Update for events. The rule files work unchanged.
- **Event streaming:** stream offer events (install, milestone reached, churn) into the graph. Weight interests by how recent they are, and use milestone depth instead of a single "completed" flag.
- **Tune the weights:** A/B test the score weights (65 / 25 / 10) and the taxonomy decay values.
- **Optional learning:** learn those weights later from conversions, keeping the graph as the explainable layer.
- **Data quality:** validate client-supplied offer data with SHACL shapes before it goes live.

## Layout

```
backend/
  data/                 Turtle: ontology, taxonomy, Wikidata links + cache, games, users, events
  playgraph/            graph, reasoning, scoring, coplay, recommend, explain, audience, ask, embedding, api
  playgraph/queries/    SPARQL: rules/*.rq (inference), eligibility, coplay, players
  scripts/              seed_data.py (writes games/users .ttl), enrich_wikidata.py
  tests/                pytest
frontend/               Vite + React + TypeScript
```

All games, players and offers are fictional.
