import { useEffect, useMemo, useRef, useState } from "react";
import { api, fmt, type Info, type Lang, type Ranked, type Recs, type Scheme, type User } from "./api";
import { Route } from "./Route";

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function Recommend({ lang, info }: { lang: Lang; info: Info }) {
  const n = info.nouns;
  const [users, setUsers] = useState<User[]>([]);
  const [userId, setUserId] = useState<string | null>(info.default_user);
  const [recs, setRecs] = useState<Recs | null>(null);
  const [prevRanks, setPrevRanks] = useState<Record<string, number> | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(!info.default_user);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.users(lang).then(setUsers).catch((e) => setError(String(e.message ?? e)));
  }, [lang]);

  useEffect(() => {
    // clear first, so the old user's list can never be acted on for the new user
    let live = true;
    setRecs(null);
    setPrevRanks(null);
    setNotice(null);
    if (!userId) return;
    api
      .recommend(userId, lang)
      .then((r) => live && setRecs(r))
      .catch((e) => live && setError(String(e.message ?? e)));
    return () => {
      live = false;
    };
  }, [userId, lang]);

  async function act(type: "positive" | "negative", item: Ranked) {
    if (!recs) return;
    setBusy(true);
    const before = Object.fromEntries(recs.items.map((i) => [i.item.id, i.rank]));
    try {
      // record against the user whose list was clicked, not whoever is selected now
      const next = await api.event(recs.user.id, type, item.item.id, lang);
      setPrevRanks(before);
      setRecs(next);
      const verb = type === "positive" ? n.positive_verb : n.negative_verb;
      setNotice(
        `Saved: ${next.user.name} ${verb} ${item.item.name}. The graph was updated in ${next.reasoning_ms} ms and the list re-ranked.`,
      );
      setUsers((us) => us.map((u) => (u.id === next.user.id ? next.user : u)));
    } catch (e) {
      setError(String((e as Error).message ?? e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="players">
      <aside className="roster" aria-label={cap(n.users)}>
        <div className="roster-head">
          <h2>{cap(n.users)}</h2>
          <button className="btn btn-quiet" onClick={() => setCreating((c) => !c)}>
            {creating ? "Cancel" : `New ${n.user}`}
          </button>
        </div>
        {creating && (
          <NewUser
            lang={lang}
            info={info}
            onCreated={(u) => {
              setUsers((us) => [...us, u].sort((a, b) => a.id.localeCompare(b.id)));
              setUserId(u.id);
              setCreating(false);
            }}
          />
        )}
        <ul className="roster-list">
          {users.map((u) => (
            <li key={u.id}>
              <button
                className={`roster-item ${u.id === userId ? "is-active" : ""}`}
                onClick={() => setUserId(u.id)}
                aria-current={u.id === userId}
              >
                <span className="roster-name">{u.name}</span>
                <span className="roster-meta">
                  {u.eligibility.flatMap((e) => e.values).join(", ")}
                  {!u.experienced && <em className="tag-new">new</em>}
                </span>
                <span className="roster-likes">
                  {u.interests
                    .filter((i) => i.origin === "explicit")
                    .map((i) => i.label)
                    .join(", ")}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </aside>

      <section className="feed" aria-live="polite">
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {!userId && !error && (
          <p className="empty">
            This knowledge base has no {n.users} yet. Create one with “New {n.user}” to see what the graph recommends.
          </p>
        )}
        {recs && <Profile recs={recs} info={info} />}
        {notice && <p className="notice">{notice}</p>}
        {recs && (
          <ol className="offers">
            {recs.items.map((it) => (
              <Card
                key={it.item.id}
                ranked={it}
                info={info}
                prevRank={prevRanks ? prevRanks[it.item.id] : undefined}
                showDelta={prevRanks !== null}
                disabled={busy}
                onAct={act}
                maxScore={recs.items[0]?.score ?? 1}
              />
            ))}
          </ol>
        )}
        {recs && recs.items.length === 0 && (
          <p className="empty">
            Nothing available to {recs.user.name} matches these interests yet. Add an interest, or check the eligibility
            rules.
          </p>
        )}
      </section>
    </div>
  );
}

function where(u: User) {
  const parts = u.eligibility.filter((e) => e.values.length).map((e) => e.values.join(", "));
  return parts.join(", ");
}

function Profile({ recs, info }: { recs: Recs; info: Info }) {
  const u = recs.user;
  const n = info.nouns;
  const explicit = u.interests.filter((i) => i.origin === "explicit");
  const inferred = u.interests.filter((i) => i.origin === "inferred");
  const scope = where(u);
  return (
    <header className="profile">
      <h1>
        For {u.name}
        {scope && <span className="profile-where">{scope}</span>}
      </h1>
      <div className="chips" aria-label="Interests">
        {explicit.map((i) => (
          <span key={i.id} className="chip" title={`Chosen by the ${n.user}`}>
            {i.label}
          </span>
        ))}
        {inferred.map((i) => (
          <span key={i.id} className="chip chip-inferred" title={`Inferred from what they ${n.positive_verb}`}>
            {i.label}
          </span>
        ))}
      </div>
      <p className="profile-line">
        {recs.cold_start
          ? `New ${n.user}: ranked on chosen interests alone, from ${recs.eligible} ${n.items} available to them.`
          : `${cap(n.positive_verb)} ${u.positive.map((c) => c.name).join(", ")}. Ranked from ${recs.eligible} ${n.items} available to them.`}{" "}
        {recs.took_ms !== undefined && <>Took {recs.took_ms} ms with no model calls.</>}
      </p>
      <Legend weights={recs.weights} info={info} />
    </header>
  );
}

function Legend({ weights, info }: { weights: Recs["weights"]; info: Info }) {
  const pct = (x: number) => `${Math.round(x * 100)}%`;
  return (
    <p className="legend">
      <span className="key key-content" /> Taste match {pct(weights.content)}
      <span className="key key-coplay" /> {cap(info.nouns.users)} like you {pct(weights.coplay)}
      {weights.value > 0 && (
        <>
          <span className="key key-value" /> {cap(info.value?.label ?? "value")} {pct(weights.value)}
        </>
      )}
    </p>
  );
}

function Card(props: {
  ranked: Ranked;
  info: Info;
  prevRank?: number;
  showDelta: boolean;
  maxScore: number;
  disabled: boolean;
  onAct: (t: "positive" | "negative", i: Ranked) => void;
}) {
  const { ranked, info, prevRank, showDelta, maxScore, disabled, onAct } = props;
  const [open, setOpen] = useState(false);
  const g = ranked.item;
  const tags = g.features.flatMap((f) => f.concepts);
  const scale = (x: number) => `${(x / Math.max(maxScore, 0.0001)) * 100}%`;
  const delta = prevRank === undefined ? null : prevRank - ranked.rank;
  const rowRef = useRef<HTMLLIElement>(null);

  useEffect(() => {
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (!calm && showDelta && (prevRank === undefined || delta !== 0)) {
      rowRef.current?.animate([{ backgroundColor: "var(--flash)" }, { backgroundColor: "transparent" }], {
        duration: 1400,
        easing: "ease-out",
      });
    }
  }, [showDelta, prevRank, delta]);

  return (
    <li className={`offer ${g.value === null ? "no-value" : ""}`} ref={rowRef}>
      <div className="offer-rank" aria-label={`Rank ${ranked.rank}`}>
        {ranked.rank}
        {showDelta && (
          <span className="offer-delta">
            {prevRank === undefined ? "new" : delta! > 0 ? `up ${delta}` : delta! < 0 ? `down ${-delta!}` : ""}
          </span>
        )}
      </div>
      <div className="offer-body">
        <div className="offer-title">
          <h3>{g.name}</h3>
          {g.description && <p>{g.description}</p>}
        </div>
        <p className="offer-tags">
          {tags.map((t) => (
            <span key={t.id}>{t.label}</span>
          ))}
        </p>
        <p className="offer-lead">{ranked.reasons[0]?.text}</p>
        <div className="bar" role="img" aria-label={`Score ${ranked.score.toFixed(2)}`}>
          <span className="bar-content" style={{ width: scale(ranked.components.content) }} />
          <span className="bar-coplay" style={{ width: scale(ranked.components.coplay) }} />
          <span className="bar-value" style={{ width: scale(ranked.components.value) }} />
        </div>
        <div className="offer-actions">
          <button className="btn btn-link" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
            {open ? "Hide why" : `Why this ${info.nouns.item}`}
          </button>
          <button className="btn" disabled={disabled} onClick={() => onAct("positive", ranked)}>
            {info.nouns.positive_action}
          </button>
          <button className="btn btn-quiet" disabled={disabled} onClick={() => onAct("negative", ranked)}>
            {info.nouns.negative_action}
          </button>
        </div>
        {open && (
          <div className="why">
            {ranked.reasons.map((r, i) => (
              <div key={i} className="why-reason">
                <p>{r.text}</p>
                <Route reason={r} />
              </div>
            ))}
            {(g.attributes.length > 0 || g.eligibility.some((e) => e.values.length)) && (
              <dl className="attrs">
                {g.attributes.map((a) => (
                  <div key={a.label}>
                    <dt>{cap(a.label)}</dt>
                    <dd>{a.values.join(", ")}</dd>
                  </div>
                ))}
                {g.eligibility
                  .filter((e) => e.values.length)
                  .map((e) => (
                    <div key={e.label}>
                      <dt>{cap(e.label)}</dt>
                      <dd>{e.values.join(", ")}</dd>
                    </div>
                  ))}
              </dl>
            )}
          </div>
        )}
      </div>
      {g.value !== null && (
        <div className="offer-pay">
          <strong>{fmt(g.value)}</strong>
          <span>{info.value?.label}</span>
        </div>
      )}
    </li>
  );
}

function NewUser({ lang, info, onCreated }: { lang: Lang; info: Info; onCreated: (u: User) => void }) {
  const [schemes, setSchemes] = useState<Scheme[]>([]);
  const [name, setName] = useState("");
  const [choice, setChoice] = useState<Record<string, string>>(() =>
    Object.fromEntries(info.eligibility.filter((e) => e.options.length).map((e) => [String(e.index), e.options[0].value])),
  );
  const [picked, setPicked] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.taxonomy(lang).then(setSchemes);
  }, [lang]);

  const options = useMemo(
    () =>
      schemes.map((s) => ({
        scheme: s.label,
        groups: s.concepts.map((top) => ({
          top,
          items: [top, ...top.children, ...top.children.flatMap((c) => c.children)],
        })),
      })),
    [schemes],
  );

  const toggle = (id: string) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!picked.length) {
      setError("Pick at least one interest.");
      return;
    }
    try {
      onCreated(await api.createUser({ name: name || `New ${info.nouns.user}`, interests: picked, eligibility: choice }, lang));
    } catch (err) {
      setError(String((err as Error).message ?? err));
    }
  }

  return (
    <form className="newplayer" onSubmit={submit}>
      <label>
        Name
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Alex" maxLength={40} />
      </label>
      {info.eligibility.length > 0 && (
        <div className="newplayer-row">
          {info.eligibility
            .filter((e) => e.options.length)
            .map((e) => (
              <label key={e.index}>
                {cap(e.label)}
                <select
                  value={choice[String(e.index)]}
                  onChange={(ev) => setChoice((c) => ({ ...c, [String(e.index)]: ev.target.value }))}
                >
                  {e.options.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              </label>
            ))}
        </div>
      )}
      {options.map((s) => (
        <fieldset key={s.scheme}>
          <legend>{s.scheme}</legend>
          {s.groups.map((grp) => (
            <div key={grp.top.id} className="pick-group">
              {grp.items.map((c) => (
                <button
                  type="button"
                  key={c.id}
                  className={`pick ${picked.includes(c.id) ? "is-on" : ""} ${c.id === grp.top.id ? "pick-top" : ""}`}
                  aria-pressed={picked.includes(c.id)}
                  onClick={() => toggle(c.id)}
                >
                  {c.label}
                </button>
              ))}
            </div>
          ))}
        </fieldset>
      ))}
      {error && <p className="error">{error}</p>}
      <button className="btn" type="submit">
        Create {info.nouns.user} and show recommendations
      </button>
    </form>
  );
}
