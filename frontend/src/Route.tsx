import type { Reason, Triple } from "./api";

/* Draws a reason as a route through the graph:
     Mia ──likes──▶ Match-3 ──is a kind of──▶ Puzzle ◀──is a kind of── Merge ◀──has genre── Merge Meadows
   Solid edges are stated in the data; dashed edges were inferred by the reasoner.
   Edge names come from the knowledge base (its property labels), so any domain reads naturally. */

function edgeLabel(t: Triple): string {
  switch (t.role) {
    case "interest":
      return "likes";
    case "inferred":
      return "into (inferred)";
    case "broader":
      return "is a kind of";
    case "related":
      return "related to";
    default:
      return t.p;
  }
}

interface Step {
  node: string;
  edge?: { label: string; inferred: boolean; dir: "fwd" | "back" };
  role: "end" | "concept" | "group";
}

function toSteps(reason: Reason): Step[] {
  const t = reason.triples;
  if (!t.length) return [];
  if (reason.kind === "coplay") {
    // You ─liked▶ Via ◀liked─ N people ─liked▶ Item
    const [you, peersVia, peersItem] = t;
    return [
      { node: you.s, role: "end" },
      { node: you.o, role: "concept", edge: { label: you.p, inferred: you.inferred, dir: "fwd" } },
      { node: peersVia.s, role: "group", edge: { label: peersVia.p, inferred: false, dir: "back" } },
      { node: peersItem.o, role: "end", edge: { label: peersItem.p, inferred: false, dir: "fwd" } },
    ];
  }
  const steps: Step[] = [{ node: t[0].s, role: "end" }];
  let i = 0;
  // An inferred interest starts with the item it was learned from:  Mia ─finished▶ Gem Cascade ┄suggests┄▶ Fantasy
  if (t[0].role === "positive" && t[1]?.role === "inferred") {
    steps.push({ node: t[0].o, role: "concept", edge: { label: t[0].p, inferred: t[0].inferred, dir: "fwd" } });
    steps.push({ node: t[1].o, role: "concept", edge: { label: "suggests interest", inferred: true, dir: "fwd" } });
    i = 2;
  } else {
    steps.push({ node: t[0].o, role: "concept", edge: { label: edgeLabel(t[0]), inferred: t[0].inferred, dir: "fwd" } });
    i = 1;
  }
  // the user's side climbs the taxonomy until the item's feature triple
  while (i < t.length && t[i].role !== "feature") {
    steps.push({ node: t[i].o, role: "concept", edge: { label: edgeLabel(t[i]), inferred: t[i].inferred, dir: "fwd" } });
    i++;
  }
  // the item side: item ─feature▶ seed ─broader▶ ... ▶ shared concept; drawn backwards so the route ends at the item
  const itemSide = t.slice(i);
  const rev = [...itemSide].reverse();
  for (let k = 0; k < rev.length; k++) {
    const tr = rev[k];
    if (k === 0 && tr.o !== steps[steps.length - 1].node) {
      steps.push({ node: tr.o, role: "concept", edge: { label: "=", inferred: false, dir: "fwd" } });
    }
    steps.push({
      node: tr.s,
      role: k === rev.length - 1 ? "end" : "concept",
      edge: { label: edgeLabel(tr), inferred: tr.inferred, dir: "back" },
    });
  }
  return steps;
}

export function Route({ reason }: { reason: Reason }) {
  const steps = toSteps(reason);
  return (
    <figure className="route" aria-label={reason.text}>
      <ol className="route-line">
        {steps.map((s, i) => (
          <li key={i} className="route-step">
            {s.edge && (
              <span className={`route-edge ${s.edge.inferred ? "is-inferred" : ""} dir-${s.edge.dir}`}>
                <span className="route-edge-label">{s.edge.label}</span>
              </span>
            )}
            <span className={`route-node role-${s.role}`}>{s.node}</span>
          </li>
        ))}
      </ol>
    </figure>
  );
}
