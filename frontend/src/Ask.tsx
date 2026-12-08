import { Fragment, useEffect, useState } from "react";
import { ask, askStatus, type AskResult, type AskStatus, type AskStep, type Citation, type Info } from "./api";

const TOOL_NAMES: Record<string, string> = {
  search_entities: "Searched entities",
  describe_entity: "Read entity",
  run_sparql: "Ran SPARQL",
  recommend_for_user: "Ran the recommender",
  find_audience: "Ran the audience finder",
};

const KEY_STORE = "playgraph.nebius";

function loadOwnKey(): { key: string; model: string } {
  try {
    return JSON.parse(sessionStorage.getItem(KEY_STORE) ?? "") as { key: string; model: string };
  } catch {
    return { key: "", model: "" };
  }
}

export function Ask({ info }: { info: Info }) {
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState<AskResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [focus, setFocus] = useState<number | null>(null);
  const [status, setStatus] = useState<AskStatus | null>(null);
  const [own, setOwn] = useState(loadOwnKey);
  const [showKey, setShowKey] = useState(false);

  function saveOwn(next: { key: string; model: string }) {
    setOwn(next);
    if (next.key) sessionStorage.setItem(KEY_STORE, JSON.stringify(next));
    else sessionStorage.removeItem(KEY_STORE);
  }

  useEffect(() => {
    askStatus().then(setStatus).catch(() => setStatus(null));
  }, []);

  useEffect(() => {
    if (!busy) return;
    const start = Date.now();
    const id = window.setInterval(() => setElapsed(Math.round((Date.now() - start) / 1000)), 500);
    return () => window.clearInterval(id);
  }, [busy]);

  async function submit(q: string) {
    const text = q.trim();
    if (text.length < 3 || busy) return;
    setQuestion(text);
    setBusy(true);
    setElapsed(0);
    setError(null);
    setResult(null);
    setFocus(null);
    try {
      setResult(await ask(text, own.key ? own : undefined));
    } catch (e) {
      setError(String(e).replace(/^Error: /, ""));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="ask">
      <header className="ask-head">
        <h1>Ask the graph</h1>
        <p>
          A language model answers from the knowledge graph only. It searches entities, reads facts, writes SPARQL and
          runs the two engines, then cites the entities its answer rests on. Every step and every citation is shown
          below the answer.
        </p>
        {own.key ? (
          <p className="ask-model">
            Answers by <strong>{own.model || status?.model || "the default model"}</strong> on Nebius Token Factory, with
            your own key.
          </p>
        ) : (
          status?.model && (
            <p className="ask-model">
              Answers by <strong>{status.model}</strong> on {status.label}
              {status.configured === false && <span className="ask-model-warn"> (no API key set on the server)</span>}
              {status.rate_per_hour > 0 && <>, up to {status.rate_per_hour} questions an hour</>}.
            </p>
          )
        )}
        <button className="btn btn-link" aria-expanded={showKey} onClick={() => setShowKey((v) => !v)}>
          {showKey ? "Hide key settings" : own.key ? "Change your Nebius key" : "Use your own Nebius key"}
        </button>
        {showKey && (
          <form
            className="own-key"
            onSubmit={(e) => {
              e.preventDefault();
              const d = new FormData(e.currentTarget);
              saveOwn({ key: String(d.get("key") ?? "").trim(), model: String(d.get("model") ?? "").trim() });
              setShowKey(false);
            }}
          >
            <label>
              Nebius API key
              <input name="key" type="password" autoComplete="off" defaultValue={own.key} placeholder="Paste your key" />
            </label>
            <label>
              Model (optional)
              <input name="model" defaultValue={own.model} placeholder={status?.model ?? "openai/gpt-oss-120b"} />
            </label>
            <button className="btn" type="submit">
              Save for this tab
            </button>
            {own.key && (
              <button type="button" className="btn btn-quiet" onClick={() => (saveOwn({ key: "", model: "" }), setShowKey(false))}>
                Forget key
              </button>
            )}
            <p className="upload-note">
              Kept only in this browser tab and sent with each question to this app's server, which passes it to Nebius
              and never stores it.
            </p>
          </form>
        )}
      </header>

      <form
        className="ask-form"
        onSubmit={(e) => {
          e.preventDefault();
          submit(question);
        }}
      >
        <label htmlFor="q" className="sr-only">
          Question
        </label>
        <textarea
          id="q"
          rows={2}
          value={question}
          maxLength={500}
          placeholder={`Ask about ${info.nouns.items}, ${info.nouns.users} or concepts`}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              submit(question);
            }
          }}
        />
        <button className="btn" type="submit" disabled={busy || question.trim().length < 3}>
          {busy ? `Asking… ${elapsed} s` : "Ask"}
        </button>
      </form>
      <div className="ask-examples" aria-label="Example questions">
        {info.examples.map((q) => (
          <button key={q} className="pick" disabled={busy} onClick={() => submit(q)}>
            {q}
          </button>
        ))}
      </div>

      {busy && <p className="ask-wait">The model is querying the graph. Answers usually take 10 to 40 seconds.</p>}
      {error && (
        <div className="error-box" role="alert">
          <p>{error}</p>
          {/NEBIUS_API_KEY|credential|ant auth|API key|own Nebius key/i.test(error) && (
            <p>
              Use your own Nebius key above, or set <code>NEBIUS_API_KEY</code> (and optionally{" "}
              <code>NEBIUS_MODEL</code>) where the API runs and restart it. Check a model first with{" "}
              <code>python scripts/check_nebius.py</code>.
            </p>
          )}
        </div>
      )}

      {result && (
        <div className="ask-result">
          <section className={`answer ${result.answerable ? "" : "is-unanswerable"}`} aria-label="Answer">
            {!result.answerable && <p className="answer-flag">The graph does not fully answer this.</p>}
            <p className="answer-text">
              <AnswerText text={result.answer} citations={result.citations} onCite={setFocus} />
            </p>
            <p className="answer-meta">
              {result.model} on {result.provider === "nebius" ? "Nebius Token Factory" : "Claude API"}, {result.turns} {result.turns === 1 ? "turn" : "turns"}, {result.seconds} s,{" "}
              {(result.usage.input_tokens + result.usage.output_tokens).toLocaleString()} tokens
              {result.usage.cache_read_input_tokens > 0 &&
                ` (${result.usage.cache_read_input_tokens.toLocaleString()} read from cache)`}
            </p>
          </section>

          {result.citations.length > 0 && (
            <section aria-label="Citations">
              <h2 className="sec-title">Sources in the graph</h2>
              <ol className="cites">
                {result.citations.map((c) => (
                  <CitationRow key={c.n} c={c} active={focus === c.n} />
                ))}
              </ol>
            </section>
          )}

          <section aria-label="How the answer was found">
            <h2 className="sec-title">How the answer was found</h2>
            {result.steps.length === 0 ? (
              <p className="empty">The model answered without calling any tool, so nothing here is grounded in the graph.</p>
            ) : (
              <ol className="steps">
                {result.steps.map((s, i) => (
                  <StepRow key={i} step={s} />
                ))}
              </ol>
            )}
          </section>
        </div>
      )}
    </div>
  );
}

function AnswerText({
  text,
  citations,
  onCite,
}: {
  text: string;
  citations: Citation[];
  onCite: (n: number) => void;
}) {
  const known = new Set(citations.map((c) => c.n));
  const parts = text.split(/(\[\d+\])/g);
  return (
    <>
      {parts.map((part, i) => {
        const m = part.match(/^\[(\d+)\]$/);
        if (m && known.has(Number(m[1]))) {
          const n = Number(m[1]);
          return (
            <button key={i} className="cite-mark" onClick={() => onCite(n)} aria-label={`Source ${n}`}>
              {n}
            </button>
          );
        }
        return <Fragment key={i}>{part}</Fragment>;
      })}
    </>
  );
}

function CitationRow({ c, active }: { c: Citation; active: boolean }) {
  const status = c.seen_in_tools
    ? { cls: "is-seen", text: "Returned by a tool in this answer" }
    : c.in_graph
      ? { cls: "is-graph", text: "In the graph, but not retrieved in this answer" }
      : { cls: "is-missing", text: "Not found in the graph" };
  return (
    <li className={`cite ${active ? "is-active" : ""}`} id={`cite-${c.n}`}>
      <span className="cite-n">{c.n}</span>
      <div>
        <p className="cite-entity">
          <strong>{c.label}</strong> <code>{c.entity}</code>
        </p>
        <p className="cite-evidence">{c.evidence}</p>
      </div>
      <span className={`cite-status ${status.cls}`}>{status.text}</span>
    </li>
  );
}

function StepRow({ step }: { step: AskStep }) {
  const [open, setOpen] = useState(false);
  const query = typeof step.input.query === "string" ? step.input.query : null;
  const arg = query ? null : Object.values(step.input).join(", ");
  return (
    <li className={`step ${step.error ? "is-error" : ""}`}>
      <div className="step-head">
        <strong>{TOOL_NAMES[step.tool] ?? step.tool}</strong>
        {arg && <code>{arg}</code>}
        <span className="step-ms">{step.ms} ms</span>
        {!step.error && (
          <button className="btn btn-link" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
            {open ? "Hide result" : "Show result"}
          </button>
        )}
      </div>
      {query && <pre className="sparql">{query.trim()}</pre>}
      {step.error && <p className="step-error">Refused: {step.error}</p>}
      {open && <StepOutput step={step} />}
    </li>
  );
}

function StepOutput({ step }: { step: AskStep }) {
  const out = step.output as Record<string, unknown> | null;
  if (step.tool === "run_sparql" && out && Array.isArray(out.rows)) {
    const cols = out.columns as string[];
    const rows = out.rows as Record<string, string | null>[];
    if (rows.length === 0) return <p className="empty">No rows.</p>;
    return (
      <div className="table-wrap">
        <table className="rows">
          <thead>
            <tr>
              {cols.map((c) => (
                <th key={c}>{c}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                {cols.map((c) => (
                  <td key={c}>{r[c] ?? ""}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {Boolean(out.truncated) && <p className="empty">Only the first 50 rows were returned to the model.</p>}
      </div>
    );
  }
  return <pre className="json">{JSON.stringify(step.output, null, 2)}</pre>;
}
