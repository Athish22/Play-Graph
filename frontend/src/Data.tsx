import { useEffect, useState } from "react";
import { api, ApiError, type UploadReport, type WorkspaceList, type WorkspaceMeta } from "./api";

type Kind = "csv" | "rdf";

export function Data({ current, onOpen }: { current: string; onOpen: (slug: string) => void }) {
  const [list, setList] = useState<WorkspaceList | null>(null);
  const [kind, setKind] = useState<Kind>("csv");
  const [created, setCreated] = useState<(WorkspaceMeta & { report: UploadReport }) | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = () => api.workspaces().then(setList).catch((e) => setError(String(e.message ?? e)));
  useEffect(() => {
    refresh();
  }, []);

  async function remove(ws: WorkspaceMeta) {
    if (!window.confirm(`Delete “${ws.name}” and everything recorded in it? This cannot be undone.`)) return;
    try {
      await api.deleteWorkspace(ws.slug);
      if (ws.slug === current) onOpen("playgraph");
      refresh();
    } catch (e) {
      setError(String((e as Error).message ?? e));
    }
  }

  const lim = list?.limits;
  return (
    <div className="data">
      <header className="data-head">
        <h1>Knowledge bases</h1>
        <p>
          The engine knows nothing about games. Each knowledge base brings its own items, users and concepts, plus a
          short mapping that says which of its classes and properties play which role. Reasoning, ranking,
          explanations, the audience finder, the map and Ask all work the same on every one.
        </p>
      </header>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      <ul className="ws-list">
        {list?.workspaces.map((ws) => (
          <li key={ws.slug} className={`ws ${ws.slug === current ? "is-current" : ""}`}>
            <div>
              <h2>{ws.name}</h2>
              <p>{ws.description || "No description."}</p>
              <p className="ws-meta">
                {ws.source === "builtin" ? "Built in" : ws.source === "csv" ? "From CSV" : "From RDF"}
                {ws.created && <>, added {new Date(ws.created).toLocaleDateString()}</>}
              </p>
            </div>
            <div className="ws-actions">
              {ws.slug === current ? (
                <span className="ws-open">Open now</span>
              ) : (
                <button className="btn" onClick={() => onOpen(ws.slug)}>
                  Open
                </button>
              )}
              {ws.source !== "builtin" && lim?.delete_allowed && (
                <button className="btn btn-quiet" onClick={() => remove(ws)}>
                  Delete
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>

      <section className="upload" aria-labelledby="add-title">
        <div className="upload-head">
          <h2 id="add-title">Add your own</h2>
          <div className="seg" role="group" aria-label="Format">
            <button aria-pressed={kind === "csv"} onClick={() => setKind("csv")}>
              Spreadsheet (CSV)
            </button>
            <button aria-pressed={kind === "rdf"} onClick={() => setKind("rdf")}>
              RDF (Turtle, JSON-LD)
            </button>
          </div>
        </div>
        {lim && !lim.uploads_allowed ? (
          <p className="empty">Uploads are turned off on this server.</p>
        ) : (
          <>
            <p className="upload-limits">
              Up to {lim?.upload_mb ?? 5} MB and {(lim?.triples ?? 60000).toLocaleString()} triples.{" "}
              {lim && !lim.persistent && "This server forgets uploads when it restarts, so keep your files."}
            </p>
            {kind === "csv" ? <CsvForm onDone={(r) => (setCreated(r), refresh())} /> : <RdfForm onDone={(r) => (setCreated(r), refresh())} />}
          </>
        )}
      </section>

      {created && <Report created={created} onOpen={onOpen} />}
    </div>
  );
}

function Report({ created, onOpen }: { created: WorkspaceMeta & { report: UploadReport }; onOpen: (s: string) => void }) {
  const r = created.report;
  return (
    <section className="report" aria-live="polite">
      <h2>“{created.name}” is ready</h2>
      <dl className="facts">
        <div>
          <dt>Items</dt>
          <dd>{r.items}</dd>
        </div>
        <div>
          <dt>Users</dt>
          <dd>{r.users}</dd>
        </div>
        <div>
          <dt>Concepts</dt>
          <dd>{r.concepts}</dd>
        </div>
        <div>
          <dt>Stated / inferred triples</dt>
          <dd>
            {r.triples.toLocaleString()} / {r.inferred.toLocaleString()}
          </dd>
        </div>
      </dl>
      <p>
        Ranked on {r.features.map((f) => `${f.label} (weight ${f.weight})`).join(", ")}
        {r.eligibility.length > 0 && <>, with eligibility rules for {r.eligibility.join(", ")}</>}
        {r.value && <>, nudged by {r.value}</>}. Reasoning took {r.load_seconds} s.
      </p>
      {r.warnings.length > 0 && (
        <ul className="warnings">
          {r.warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
      <div className="report-actions">
        <button className="btn" onClick={() => onOpen(created.slug)}>
          Open it
        </button>
        {created.source === "csv" && (
          <span>
            Your spreadsheet as RDF: <a href={`/api/w/${created.slug}/files/data.ttl`}>data.ttl</a> and{" "}
            <a href={`/api/w/${created.slug}/files/mapping.ttl`}>mapping.ttl</a>
          </span>
        )}
      </div>
    </section>
  );
}

function Problems({ err }: { err: ApiError | null }) {
  if (!err) return null;
  const list = err.problems.length ? err.problems : [err.message];
  return (
    <div className="error-box" role="alert">
      <p>That didn't load.</p>
      <ul>
        {list.map((p) => (
          <li key={p}>{p}</li>
        ))}
      </ul>
    </div>
  );
}

function asApiError(e: unknown): ApiError {
  return e instanceof ApiError ? e : new ApiError(0, String((e as Error).message ?? e));
}

function CsvForm({ onDone }: { onDone: (r: WorkspaceMeta & { report: UploadReport }) => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiError | null>(null);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget; // React clears currentTarget once the handler awaits
    setBusy(true);
    setErr(null);
    try {
      onDone(await api.uploadCsv(new FormData(form)));
      form.reset();
    } catch (x) {
      setErr(asApiError(x));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="upload-form" onSubmit={submit}>
      <div className="upload-guide">
        <p>
          Four files, named exactly like this. Only <code>items.csv</code> is required. Lists inside a cell use{" "}
          <code>;</code>.
        </p>
        <table className="rows">
          <tbody>
            <tr>
              <th>
                <a href="/api/templates/items.csv">items.csv</a>
              </th>
              <td>
                <code>id, label, description</code>, then <code>feature:genre</code> (concepts; add <code>@0.7</code> for a
                lighter weight), <code>match:language</code> (must match the user), <code>value:rating</code> (add{" "}
                <code>@low</code> if lower is better), <code>attr:level</code> (shown only)
              </td>
            </tr>
            <tr>
              <th>
                <a href="/api/templates/concepts.csv">concepts.csv</a>
              </th>
              <td>
                <code>id, label, broader, related, scheme, wikidata</code>. Optional: concepts named in items are created
                for you, but a hierarchy makes matches smarter.
              </td>
            </tr>
            <tr>
              <th>
                <a href="/api/templates/users.csv">users.csv</a>
              </th>
              <td>
                <code>id, label, interests</code> and the same <code>match:</code> columns as items
              </td>
            </tr>
            <tr>
              <th>
                <a href="/api/templates/interactions.csv">interactions.csv</a>
              </th>
              <td>
                <code>user, item, type</code> with type <code>positive</code> or <code>negative</code>
              </td>
            </tr>
          </tbody>
        </table>
        <p className="upload-note">The four template files form a small online-courses example you can upload as is.</p>
      </div>
      <div className="upload-fields">
        <label>
          Name
          <input name="name" required maxLength={60} placeholder="Online courses" />
        </label>
        <label>
          What it's about (optional)
          <input name="description" maxLength={300} placeholder="Courses recommended to learners by topic" />
        </label>
        <div className="upload-row">
          <label>
            An item is a
            <input name="item" defaultValue="item" maxLength={30} />
          </label>
          <label>
            A user is a
            <input name="user" defaultValue="user" maxLength={30} />
          </label>
        </div>
        <div className="upload-row">
          <label>
            Positive verb
            <input name="positive_verb" defaultValue="liked" maxLength={30} />
          </label>
          <label>
            Negative verb
            <input name="negative_verb" defaultValue="dismissed" maxLength={30} />
          </label>
        </div>
        <label>
          CSV files
          <input name="files" type="file" accept=".csv,text/csv" multiple required />
        </label>
        <Problems err={err} />
        <button className="btn" type="submit" disabled={busy}>
          {busy ? "Building the graph…" : "Build the knowledge base"}
        </button>
      </div>
    </form>
  );
}

function RdfForm({ onDone }: { onDone: (r: WorkspaceMeta & { report: UploadReport }) => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiError | null>(null);
  const [suggestion, setSuggestion] = useState<string | null>(null);
  const [last, setLast] = useState<{ name: string; files: File[] } | null>(null);

  async function send(name: string, files: File[], mapping?: string) {
    setBusy(true);
    setErr(null);
    const form = new FormData();
    form.append("name", name);
    for (const f of files) form.append("files", f);
    if (mapping) form.append("files", new File([mapping], "mapping.ttl", { type: "text/turtle" }));
    try {
      onDone(await api.uploadRdf(form));
      setSuggestion(null);
      setLast(null);
    } catch (x) {
      const e = asApiError(x);
      setErr(e);
      if (e.suggestedMapping) setSuggestion(e.suggestedMapping);
    } finally {
      setBusy(false);
    }
  }

  function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const files = data.getAll("files").filter((f): f is File => f instanceof File && f.size > 0);
    const name = String(data.get("name") ?? "");
    setLast({ name, files });
    setSuggestion(null);
    send(name, files);
  }

  return (
    <form className="upload-form" onSubmit={submit}>
      <div className="upload-guide">
        <p>
          Upload your data as Turtle, N-Triples or JSON-LD, together with a mapping onto the PlayGraph core. The
          mapping is a few lines of RDF:
        </p>
        <pre className="sparql">{`ex:Course  rdfs:subClassOf    core:Item .
ex:topic   rdfs:subPropertyOf core:feature ; core:weight 1.0 .
ex:likes   rdfs:subPropertyOf core:positive .`}</pre>
        <p>
          Start from the <a href="/api/templates/mapping-template.ttl">mapping template</a>, which also shows nouns,
          eligibility rules, a value and display paths. No mapping yet? Upload without one and PlayGraph will suggest
          one from your data.
        </p>
        <p className="upload-note">JSON-LD must carry its @context inline; the server never fetches remote files.</p>
      </div>
      <div className="upload-fields">
        <label>
          Name
          <input name="name" required maxLength={60} placeholder="My knowledge base" />
        </label>
        <label>
          RDF files
          <input name="files" type="file" accept=".ttl,.nt,.jsonld,.json" multiple required />
        </label>
        <Problems err={err} />
        {suggestion && last && (
          <div className="suggestion">
            <p>
              <strong>Suggested mapping.</strong> Read it, edit anything that's wrong, then upload again with it.
            </p>
            <label className="sr-only" htmlFor="suggested">
              Suggested mapping
            </label>
            <textarea id="suggested" value={suggestion} onChange={(e) => setSuggestion(e.target.value)} rows={14} spellCheck={false} />
            <div className="report-actions">
              <button type="button" className="btn" disabled={busy} onClick={() => send(last.name, last.files, suggestion)}>
                {busy ? "Building the graph…" : "Upload with this mapping"}
              </button>
              <a href={`data:text/turtle;charset=utf-8,${encodeURIComponent(suggestion)}`} download="mapping.ttl">
                Download mapping.ttl
              </a>
            </div>
          </div>
        )}
        {!suggestion && (
          <button className="btn" type="submit" disabled={busy}>
            {busy ? "Building the graph…" : "Build the knowledge base"}
          </button>
        )}
      </div>
    </form>
  );
}
