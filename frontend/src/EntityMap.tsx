import { useEffect, useMemo, useRef, useState } from "react";
import { entityMap, type EntityMap as MapData, type EntityType, type Info, type Lang, type MapPoint, type Space } from "./api";

const W = 1000;
const H = 640;
const PAD = 36;
const HIT = 24; // px: the hover target is bigger than the mark

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

function typeLabels(info: Info): { id: EntityType; label: string }[] {
  return [
    { id: "item", label: cap(info.nouns.items) },
    { id: "user", label: cap(info.nouns.users) },
    { id: "concept", label: "Concepts" },
  ];
}

function spaceText(info: Info): Record<Space, { title: string; body: string }> {
  const n = info.nouns;
  return {
    taste: {
      title: "Taste space",
      body: `Each ${n.item}, ${n.user} and concept is the weighted concept vector the recommender scores with: its features plus their parents and related concepts. Things are close when they share taste, directly or through the taxonomy.`,
    },
    graph: {
      title: "Graph distance",
      body: `Distance is the number of hops between two entities in the graph: ${n.user} to ${n.item}, ${n.item} to concept, concept to parent concept. Things are close when few links separate them.`,
    },
  };
}

function Mark({ p, size, cls }: { p: { type: EntityType }; size: number; cls?: string }) {
  if (p.type === "item") return <circle r={size} className={`mark mark-game ${cls ?? ""}`} />;
  if (p.type === "user")
    return (
      <rect
        x={-size}
        y={-size}
        width={size * 2}
        height={size * 2}
        transform="rotate(45)"
        className={`mark mark-player ${cls ?? ""}`}
      />
    );
  const s = size * 1.1;
  return <polygon points={`0,${-s} ${s},${s * 0.8} ${-s},${s * 0.8}`} className={`mark mark-concept ${cls ?? ""}`} />;
}

export function EntityMap({ lang, info }: { lang: Lang; info: Info }) {
  const TYPES = typeLabels(info);
  const SPACE_TEXT = spaceText(info);
  const [space, setSpace] = useState<Space>("taste");
  const [data, setData] = useState<MapData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState<Record<EntityType, boolean>>({ item: true, user: true, concept: true });
  const [selected, setSelected] = useState<string | null>(info.default_item_ref);
  const [hover, setHover] = useState<MapPoint | null>(null);
  const [labels, setLabels] = useState(false);
  const svgRef = useRef<SVGSVGElement>(null);

  useEffect(() => {
    setData(null);
    setError(null);
    entityMap(space, lang).then(setData).catch((e) => setError(String(e)));
  }, [space, lang]);

  const byId = useMemo(() => new Map((data?.points ?? []).map((p) => [p.id, p])), [data]);
  const sx = (x: number) => PAD + ((x + 1) / 2) * (W - 2 * PAD);
  const sy = (y: number) => H - PAD - ((y + 1) / 2) * (H - 2 * PAD);

  const visible = (data?.points ?? []).filter((p) => shown[p.type]);
  const sel = selected ? byId.get(selected) : undefined;
  const near = new Set(sel?.neighbours.map((n) => n.id) ?? []);
  const selEdges =
    data && sel && space === "graph" ? data.edges.filter((e) => e.s === sel.id || e.o === sel.id) : [];

  function nearest(evt: { clientX: number; clientY: number }): MapPoint | null {
    const svg = svgRef.current;
    if (!svg) return null;
    const r = svg.getBoundingClientRect();
    const scale = r.width / W;
    const px = (evt.clientX - r.left) / scale;
    const py = (evt.clientY - r.top) / scale;
    let best: MapPoint | null = null;
    let bestD = HIT / scale;
    for (const p of visible) {
      const d = Math.hypot(sx(p.x) - px, sy(p.y) - py);
      if (d < bestD) {
        bestD = d;
        best = p;
      }
    }
    return best;
  }

  const labelled = (p: MapPoint) =>
    p.id === selected || near.has(p.id) || (labels && p.type !== "concept") || p.id === hover?.id;

  return (
    <div className="emap">
      <header className="emap-head">
        <div>
          <h1>Where everything sits</h1>
          <p>{SPACE_TEXT[space].body}</p>
        </div>
        <div className="seg" role="group" aria-label="Distance">
          {(["taste", "graph"] as Space[]).map((s) => (
            <button key={s} aria-pressed={space === s} onClick={() => setSpace(s)}>
              {SPACE_TEXT[s].title}
            </button>
          ))}
        </div>
      </header>

      {error && <p className="error">{error}</p>}

      <div className="emap-body">
        <figure className="emap-figure">
          <div className="emap-controls">
            <div className="legend-row" role="group" aria-label="Show entity types">
              {TYPES.map((t) => (
                <label key={t.id} className="legend-item">
                  <input
                    type="checkbox"
                    checked={shown[t.id]}
                    onChange={(e) => setShown((s) => ({ ...s, [t.id]: e.target.checked }))}
                  />
                  <svg width="18" height="18" viewBox="-9 -9 18 18" aria-hidden="true">
                    <Mark p={{ type: t.id }} size={5} />
                  </svg>
                  {t.label} {data && <span className="legend-n">{data.counts[t.id]}</span>}
                </label>
              ))}
            </div>
            <label className="legend-item">
              <input type="checkbox" checked={labels} onChange={(e) => setLabels(e.target.checked)} />
              Name every {info.nouns.item} and {info.nouns.user}
            </label>
            <label className="emap-find">
              <span>Find</span>
              <input
                list="emap-entities"
                placeholder={`A ${info.nouns.item}, ${info.nouns.user} or concept`}
                onChange={(e) => {
                  const hit = data?.points.find((p) => p.label.toLowerCase() === e.target.value.toLowerCase());
                  if (hit) setSelected(hit.id);
                }}
              />
              <datalist id="emap-entities">
                {data?.points.map((p) => <option key={p.id} value={p.label} />)}
              </datalist>
            </label>
          </div>

          <svg
            ref={svgRef}
            className="emap-svg"
            viewBox={`0 0 ${W} ${H}`}
            role="img"
            aria-label={`${SPACE_TEXT[space].title} map of ${data?.points.length ?? 0} entities. The neighbour table lists the closest entities to the selected one.`}
            onPointerMove={(e) => setHover(nearest(e))}
            onPointerLeave={() => setHover(null)}
            onClick={(e) => {
              const p = nearest(e);
              if (p) setSelected(p.id);
            }}
          >
            <line x1={PAD} x2={W - PAD} y1={H / 2} y2={H / 2} className="axis" />
            <line y1={PAD} y2={H - PAD} x1={W / 2} x2={W / 2} className="axis" />

            {sel &&
              selEdges.map((e, i) => {
                const a = byId.get(e.s)!;
                const b = byId.get(e.o)!;
                return <line key={`e${i}`} x1={sx(a.x)} y1={sy(a.y)} x2={sx(b.x)} y2={sy(b.y)} className="edge" />;
              })}
            {sel &&
              sel.neighbours.map((n) => {
                const b = byId.get(n.id);
                if (!b || !shown[b.type]) return null;
                return <line key={n.id} x1={sx(sel.x)} y1={sy(sel.y)} x2={sx(b.x)} y2={sy(b.y)} className="near-line" />;
              })}

            {visible.map((p) => {
              const isSel = p.id === selected;
              const dim = sel && !isSel && !near.has(p.id);
              const size = p.type === "concept" ? 4 : 6;
              return (
                <g key={p.id} transform={`translate(${sx(p.x)},${sy(p.y)})`} className={dim ? "is-dim" : ""}>
                  {isSel && <circle r={14} className="sel-halo" />}
                  <Mark p={p} size={isSel ? size + 2 : size} />
                </g>
              );
            })}

            {visible.filter(labelled).map((p) => (
              <text
                key={`l-${p.id}`}
                x={sx(p.x) + 9}
                y={sy(p.y) + 4}
                className={`map-label ${p.id === selected ? "is-sel" : ""}`}
              >
                {p.label}
              </text>
            ))}
          </svg>

          {hover && (
            <div
              className="map-tip"
              style={{
                left: `${(sx(hover.x) / W) * 100}%`,
                top: `${(sy(hover.y) / H) * 100}%`,
              }}
              role="status"
            >
              <strong>{hover.label}</strong>
              <span>
                {hover.type === "concept" ? hover.group : hover.type === "item" ? `${cap(info.nouns.item)}, ${hover.group}` : `${cap(info.nouns.user)}, ${hover.group}`}
              </span>
              <span>Nearest: {hover.neighbours[0]?.label}</span>
            </div>
          )}

          {data && (
            <figcaption className="emap-caption">
              Flattened to two dimensions with classical MDS, which keeps {Math.round(data.variance_kept * 100)}% of the
              variance in the full {data.metric}. Positions are approximate; the neighbour list uses the full distances.
              Built in {data.took_ms} ms.
            </figcaption>
          )}
        </figure>

        <aside className="emap-side" aria-label="Closest entities">
          {sel ? (
            <>
              <h2>{sel.label}</h2>
              <p className="emap-kind">
                {sel.type === "concept" ? `Concept in ${sel.group}` : sel.type === "item" ? `${cap(info.nouns.item)}, ${sel.group}` : `${cap(info.nouns.user)}, ${sel.group}`}
                <code>{sel.id}</code>
              </p>
              <table className="near-table">
                <caption>Closest in {SPACE_TEXT[space].title.toLowerCase()}</caption>
                <thead>
                  <tr>
                    <th>Entity</th>
                    <th className="num">{space === "taste" ? "Distance" : "Hops"}</th>
                  </tr>
                </thead>
                <tbody>
                  {sel.neighbours.map((n) => (
                    <tr key={n.id}>
                      <td>
                        <button className="near-pick" onClick={() => setSelected(n.id)}>
                          <svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true">
                            <Mark p={{ type: n.type }} size={4} />
                          </svg>
                          {n.label}
                        </button>
                      </td>
                      <td className="num">{space === "taste" ? n.distance.toFixed(2) : n.distance}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="emap-note">
                {space === "taste"
                  ? "0 means identical concept profiles, 1 means nothing in common."
                  : "1 hop is a direct link in the graph."}
              </p>
            </>
          ) : (
            <p className="empty">Click a point, or use Find, to see what sits closest to it.</p>
          )}
        </aside>
      </div>
    </div>
  );
}
