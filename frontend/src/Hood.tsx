import { useEffect, useState } from "react";
import { api, type Info, type Lang, type QueryFile, type Scheme, type TaxNode } from "./api";

export function Hood({ lang, info }: { lang: Lang; info: Info }) {
  const stats = info.stats;
  const n = info.nouns;
  const [queries, setQueries] = useState<QueryFile[]>([]);
  const [schemes, setSchemes] = useState<Scheme[]>([]);
  const [open, setOpen] = useState<string | null>("coplay");

  useEffect(() => {
    api.queries().then(setQueries);
  }, []);
  useEffect(() => {
    api.taxonomy(lang).then(setSchemes);
  }, [lang]);

  const rules = queries.filter((q) => q.kind === "rule");
  const others = queries.filter((q) => q.kind === "query");

  return (
    <div className="hood">
      <section className="hood-intro">
        <h1>How the ranking works</h1>
        <p>
          Everything is RDF. This knowledge base's {n.items}, {n.users} and SKOS concepts are stored as triples, next to
          a small core ontology (core:Item, core:User, core:feature, core:positive). The mapping declares its own
          classes and properties as sub-classes and sub-properties of the core ones, and a rule engine written in
          SPARQL derives the rest. Scoring walks the resulting graph, so every recommendation can point to the exact
          links it used.
        </p>
        <p>
          This knowledge base ranks {n.items} on{" "}
          {info.features.map((f) => `${f.label} (${f.property}, weight ${f.weight})`).join(", ")}
          {info.eligibility.length > 0 && <>, and only shows what matches a {n.user}'s {info.eligibility.map((e) => e.label).join(" and ")}</>}.
        </p>
        {stats && (
          <dl className="facts">
            <div>
              <dt>Stated triples</dt>
              <dd>{stats.asserted_triples.toLocaleString()}</dd>
            </div>
            <div>
              <dt>Inferred triples</dt>
              <dd>{stats.inferred_triples.toLocaleString()}</dd>
            </div>
            <div>
              <dt>Taxonomy concepts</dt>
              <dd>{stats.concepts}</dd>
            </div>
            <div>
              <dt>Linked to Wikidata</dt>
              <dd>{stats.wikidata_links}</dd>
            </div>
            <div>
              <dt>
                {n.items.charAt(0).toUpperCase() + n.items.slice(1)} and {n.users}
              </dt>
              <dd>
                {stats.items} and {stats.users}
              </dd>
            </div>
            <div>
              <dt>Startup with reasoning</dt>
              <dd>{stats.load_seconds} s</dd>
            </div>
          </dl>
        )}
        <p className="exports">
          Download the graph: <a href={api.exportUrl("ttl")}>Turtle</a>, <a href={api.exportUrl("jsonld")}>JSON-LD</a>, or{" "}
          <a href={api.exportUrl("trig")}>TriG</a> (keeps stated and inferred facts in separate named graphs).
        </p>
      </section>

      <section>
        <h2 className="sec-title">Inference rules, run until nothing new appears</h2>
        <QueryList items={rules} open={open} setOpen={setOpen} />
        <h2 className="sec-title">Queries used at request time</h2>
        <QueryList items={others} open={open} setOpen={setOpen} />
      </section>

      <section>
        <h2 className="sec-title">Concepts{stats.wikidata_links > 0 ? ", with Wikidata links" : ""}</h2>
        <div className="tax">
          {schemes.map((s) => (
            <div key={s.id} className="tax-scheme">
              <h3>{s.label}</h3>
              <ul>
                {s.concepts.map((c) => (
                  <TaxItem key={c.id} node={c} />
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

function QueryList({
  items,
  open,
  setOpen,
}: {
  items: QueryFile[];
  open: string | null;
  setOpen: (s: string | null) => void;
}) {
  return (
    <ul className="queries">
      {items.map((q) => (
        <li key={q.name}>
          <button className="query-head" aria-expanded={open === q.name} onClick={() => setOpen(open === q.name ? null : q.name)}>
            <span>{q.name}.rq</span>
            {q.inferred !== null && <span className="query-count">{q.inferred} facts added</span>}
          </button>
          {open === q.name && <pre className="sparql">{q.sparql}</pre>}
        </li>
      ))}
    </ul>
  );
}

function TaxItem({ node }: { node: TaxNode }) {
  return (
    <li>
      <span className="tax-label">{node.label}</span>
      {node.wikidata && (
        <a
          className="tax-wd"
          href={`https://www.wikidata.org/wiki/${node.wikidata.id}`}
          target="_blank"
          rel="noreferrer"
          title={`${node.wikidata.match}: ${node.wikidata.label}`}
        >
          {node.wikidata.id}
        </a>
      )}
      {node.children.length > 0 && (
        <ul>
          {node.children.map((c) => (
            <TaxItem key={c.id} node={c} />
          ))}
        </ul>
      )}
    </li>
  );
}
