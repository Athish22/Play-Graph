# Bring your own knowledge base

PlayGraph's engine knows only a small core ontology (`backend/playgraph/core/core.ttl`, namespace `https://playgraph.dev/core#`). A knowledge base becomes usable once a **mapping** aligns its own classes and properties with the core ones. The reasoner then copies its facts into the core vocabulary, and everything else (ranking, explanations, audience, Ask, the map) works unchanged.

There are two ways in, both from the **Your data** tab or the API.

## Option 1: CSV

Upload up to four files. Only `items.csv` is required. Lists inside a cell are separated with `;`. Templates (an online-courses example) are in `backend/templates/` and can be downloaded from the page.

| File | Columns |
|---|---|
| `items.csv` | `id`, `label`, `description`, then any of the column types below |
| `concepts.csv` | `id`, `label`, `broader`, `related`, `scheme`, `wikidata` |
| `users.csv` | `id`, `label`, `interests`, and the same `match:` columns as items |
| `interactions.csv` | `user`, `item`, `type` (`positive` or `negative`) |

Column types in `items.csv`:

| Column | Meaning |
|---|---|
| `feature:topic` | concepts the item has; ranked on. Add `@0.7` (`feature:format@0.7`) for a lighter weight. Features weighted 0.8 or more also teach the user new interests when they engage positively. |
| `match:language` | a hard rule when `users.csv` has the same column: a user only sees items that share a value. In items only, it is shown on the card. |
| `value:rating` | a number that nudges the ranking (10%, log-scaled). Add `@low` when lower is better. |
| `attr:level` | shown on the card only |

Concepts named in items or users but missing from `concepts.csv` are created for you. A hierarchy (`broader`) is what lets "you like Statistics" match an item tagged "Hypothesis testing", so it is worth adding.

The upload is converted to RDF (`data.ttl`) plus a mapping (`mapping.ttl`). Both can be downloaded from the report and reused as a starting point for an RDF upload.

## Option 2: RDF

Upload Turtle (`.ttl`), N-Triples (`.nt`) or JSON-LD (`.jsonld`, with its `@context` inline: the server never fetches remote files), plus a `mapping.ttl`. If you upload without a mapping, the response contains a suggested one built from your data. Read it, correct it, and upload again.

Concepts should be `skos:Concept`s, ideally linked with `skos:broader` / `skos:related` and grouped with `skos:inScheme`. Labels in several languages (`rdfs:label` / `skos:prefLabel` with language tags) switch on the language toggle.

### The mapping

Start from [`backend/templates/mapping-template.ttl`](../backend/templates/mapping-template.ttl). The parts:

**1. Classes (required).**

```turtle
ex:Course  rdfs:subClassOf core:Item .
ex:Learner rdfs:subClassOf core:User .
```

**2. Feature properties (at least one required).** Item to concept. Annotations on the property tune it:

| Annotation | Default | Meaning |
|---|---|---|
| `core:weight` | 1.0 | how much a match on this property counts (above 0, at most 10) |
| `core:infersInterest` | true | a positive interaction teaches the user these concepts; set false for properties like format or mechanic |
| `core:family` | false | the top-level concept of this property groups items (used for diversity); if no property sets it, the first feature is used |
| `core:order` | | display order |

**3. Users (optional).** `rdfs:subPropertyOf core:interestedIn` (user to concept), `core:positive` and `core:negative` (user to item). Without them every user is a cold start, which still works.

**4. Settings (optional),** on one node typed `core:Mapping`:

| Property | Example | Meaning |
|---|---|---|
| `core:itemNoun`, `core:itemNounPlural`, `core:userNoun`, `core:userNounPlural` | course, learners | the words the UI uses |
| `core:positiveVerb`, `core:negativeVerb` | completed, dropped | used in explanations |
| `core:positiveAction`, `core:negativeAction` | Mark as completed | button labels |
| `core:descriptionPath` | `"ex:summary"` | SPARQL property path to a short description |
| `core:value` | `[ rdfs:label "rating" ; core:path "ex:rating" ; core:higherIsBetter true ]` | a number that nudges ranking |
| `core:eligibility` (repeatable) | `[ rdfs:label "language" ; core:userProperty ex:speaks ; core:itemProperty ex:taughtIn ]` | hard rule: shown only when user and item share a value. If either side has no value, the rule is skipped. |
| `core:display` (repeatable) | `[ rdfs:label "level" ; core:path "ex:level" ; core:order 1 ]` | extra facts on each card |
| `core:newUserNamespace` | `"https://example.org/learner/"` | URIs for users created in the UI |

Paths are SPARQL 1.1 property paths written with your prefixes, for example `"ex:hasOffer/ex:payout"`.

## Limits

Uploads are capped at 5 MB and 60,000 stated triples by default (inferred triples at four times that). The server checks the file types, parses everything before saving, and refuses a knowledge base with no items or no features, listing what is missing. See the settings table in the README to change the limits.

## Why this works

Declaring `ex:topic rdfs:subPropertyOf core:feature` is ordinary OWL/RDFS alignment. Rule `prp-spo1` derives `?course core:feature ?concept` for every `?course ex:topic ?concept`, and `cax-sco` makes every `ex:Course` a `core:Item`. The engine reads only the core terms, so it never needs to know your schema. Explanations still use your property's own label, because the engine remembers which property stated each fact.
