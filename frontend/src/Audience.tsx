import { useEffect, useMemo, useState } from "react";
import { api, fmt, type Audience as AudienceData, type Info, type Item, type Lang } from "./api";
import { Route } from "./Route";

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function Audience({ lang, info }: { lang: Lang; info: Info }) {
  const n = info.nouns;
  const [items, setItems] = useState<Item[]>([]);
  const [itemId, setItemId] = useState<string | null>(info.default_item);
  const [aud, setAud] = useState<AudienceData | null>(null);
  const [openUser, setOpenUser] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.items(lang).then(setItems).catch((e) => setError(String(e.message ?? e)));
  }, [lang]);
  useEffect(() => {
    setOpenUser(null);
    if (!itemId) return;
    api.audience(itemId, lang).then(setAud).catch((e) => setError(String(e.message ?? e)));
  }, [itemId, lang]);

  const byFamily = useMemo(() => {
    const m = new Map<string, Item[]>();
    for (const g of items) m.set(g.family || "Other", [...(m.get(g.family || "Other") ?? []), g]);
    return [...m.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [items]);

  const it = aud?.item;
  const facts = it
    ? [
        it.description,
        it.features.flatMap((f) => f.concepts.map((c) => c.label)).join(", "),
        it.value !== null && info.value ? `${fmt(it.value)} ${info.value.label}` : "",
        ...it.eligibility.filter((e) => e.values.length).map((e) => `${cap(e.label)}: ${e.values.join(", ")}`),
      ].filter(Boolean)
    : [];

  return (
    <div className="advertisers">
      {error && <p className="error" role="alert">{error}</p>}
      <header className="adv-head">
        <label className="adv-pick">
          <span>{cap(n.item)}</span>
          <select value={itemId ?? ""} onChange={(e) => setItemId(e.target.value)}>
            {byFamily.map(([fam, gs]) => (
              <optgroup key={fam} label={fam}>
                {gs.map((g) => (
                  <option key={g.id} value={g.id}>
                    {g.name}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>
        {aud && it && (
          <div className="adv-game">
            <h1>Who should see {it.name}?</h1>
            <p>{facts.join(". ")}.</p>
          </div>
        )}
      </header>

      {aud && (
        <>
          <section className="segment" aria-label="Audience segment">
            <div className="segment-big">
              <strong>{aud.segment.core_users}</strong>
              <span>
                strong fits out of {aud.segment.eligible_users} {n.users} this {n.item} can reach today
              </span>
            </div>
            {aud.segment.dimensions.map((d) => (
              <Mix key={d.label} title={cap(d.label)} data={d.counts} total={aud.segment.core_users} />
            ))}
            <div className="mix">
              <h3>What they like</h3>
              <ul className="likes">
                {aud.segment.top_interests.map(([label, count]) => (
                  <li key={label}>
                    {label} <span>{count}</span>
                  </li>
                ))}
              </ul>
              <p className="mix-note">
                {aud.segment.experienced} have {n.positive_verb} something before, {aud.segment.new} are new.
              </p>
            </div>
          </section>

          <section aria-label={`Ranked ${n.users}`}>
            <h2 className="sec-title">Best-fitting {n.users}</h2>
            {aud.users.length === 0 && <p className="empty">No {n.users} fit this {n.item} yet.</p>}
            <ol className="fits">
              {aud.users.map((r) => {
                const open = openUser === r.user.id;
                return (
                  <li key={r.user.id} className={`fit ${r.score >= aud.threshold ? "" : "is-weak"}`}>
                    <div className="fit-row">
                      <span className="fit-name">{r.user.name}</span>
                      <span className="fit-meta">{r.user.eligibility.flatMap((e) => e.values).join(", ")}</span>
                      <span className="fit-bar" aria-label={`Fit ${r.score.toFixed(2)}`}>
                        <span style={{ width: `${(r.score / (aud.users[0]?.score || 1)) * 100}%` }} />
                      </span>
                      <span className="fit-reason">{r.reasons[0]?.text ?? "Weak overlap only."}</span>
                      {r.reasons.length > 0 && (
                        <button className="btn btn-link" aria-expanded={open} onClick={() => setOpenUser(open ? null : r.user.id)}>
                          {open ? "Hide" : "Why"}
                        </button>
                      )}
                    </div>
                    {open && (
                      <div className="why">
                        {r.reasons.map((reason, i) => (
                          <div key={i} className="why-reason">
                            <p>{reason.text}</p>
                            <Route reason={reason} />
                          </div>
                        ))}
                      </div>
                    )}
                  </li>
                );
              })}
            </ol>
          </section>

          {info.eligibility.length > 0 && (
            <section aria-label={`Unreachable ${n.users}`} className="unreach">
              <h2 className="sec-title">Strong fits this {n.item} can't reach yet</h2>
              {aud.unreachable.length === 0 ? (
                <p className="empty">Every strong fit can already be reached.</p>
              ) : (
                <ul>
                  {aud.unreachable.map((b) => (
                    <li key={b.user.id}>
                      <strong>{b.user.name}</strong> would fit (score {b.score.toFixed(2)}) but it is {b.blocked_by}.
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}
          <p className="foot-note">Computed in {aud.took_ms} ms from the graph with no model calls.</p>
        </>
      )}
    </div>
  );
}

function Mix({ title, data, total }: { title: string; data: Record<string, number>; total: number }) {
  const rows = Object.entries(data).sort((a, b) => b[1] - a[1]);
  return (
    <div className="mix">
      <h3>{title}</h3>
      {rows.length === 0 && <p className="mix-note">No strong fits yet.</p>}
      {rows.map(([k, v]) => (
        <div key={k} className="mix-row">
          <span>{k}</span>
          <span className="mix-bar">
            <span style={{ width: `${(v / Math.max(total, 1)) * 100}%` }} />
          </span>
          <span className="num">{v}</span>
        </div>
      ))}
    </div>
  );
}
