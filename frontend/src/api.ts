// Everything a knowledge base defines (nouns, verbs, eligibility rules, value) arrives in `Info`,
// so no view hard-codes a domain.

export type Lang = string;

export interface Concept {
  id: string;
  label: string;
  scheme: string;
  wikidata: string | null;
}

export interface Interest extends Concept {
  origin: "explicit" | "inferred";
}

export interface Facet {
  label: string;
  values: string[];
}

export interface User {
  id: string;
  uri: string;
  name: string;
  experienced: boolean;
  eligibility: Facet[];
  interests: Interest[];
  positive: { id: string; name: string }[];
  negative: { id: string; name: string }[];
}

export interface Item {
  id: string;
  uri: string;
  name: string;
  description: string;
  features: { property: string; label: string; concepts: Concept[] }[];
  family: string;
  value: number | null;
  eligibility: Facet[];
  attributes: Facet[];
}

export interface Triple {
  s: string;
  p: string;
  o: string;
  inferred: boolean;
  role: "interest" | "inferred" | "positive" | "broader" | "related" | "feature" | "peers";
}

export interface Reason {
  kind: "exact" | "broader" | "related" | "coplay";
  text: string;
  weight: number;
  concept: string | null;
  triples: Triple[];
}

export interface Ranked {
  rank: number;
  item: Item;
  score: number;
  components: { content: number; coplay: number; value: number };
  raw: { content: number; coplay: number; value: number };
  reasons: Reason[];
}

export interface Recs {
  user: User;
  weights: { content: number; coplay: number; value: number };
  cold_start: boolean;
  eligible: number;
  relevant: number;
  catalog: number;
  items: Ranked[];
  took_ms?: number;
  reasoning_ms?: number;
}

export interface AudienceRow {
  user: User;
  score: number;
  raw: { content: number; coplay: number };
  reasons: Reason[];
}

export interface Audience {
  item: Item;
  threshold: number;
  segment: {
    eligible_users: number;
    matching_users: number;
    core_users: number;
    dimensions: { label: string; counts: Record<string, number> }[];
    experienced: number;
    new: number;
    top_interests: [string, number][];
  };
  users: AudienceRow[];
  unreachable: { user: { id: string; name: string }; score: number; blocked_by: string }[];
  took_ms: number;
}

export interface TaxNode {
  id: string;
  label: string;
  wikidata: { id: string; match: string; label: string } | null;
  children: TaxNode[];
}

export interface Scheme {
  id: string;
  label: string;
  concepts: TaxNode[];
}

export interface QueryFile {
  name: string;
  kind: "rule" | "query";
  inferred: number | null;
  sparql: string;
}

export interface Nouns {
  item: string;
  items: string;
  user: string;
  users: string;
  positive_verb: string;
  negative_verb: string;
  positive_action: string;
  negative_action: string;
}

export interface Stats {
  asserted_triples: number;
  inferred_triples: number;
  concepts: number;
  items: number;
  users: number;
  positive_interactions: number;
  reasoning_rounds: number;
  wikidata_links: number;
  load_seconds: number;
}

export interface Info {
  slug: string;
  name: string;
  description: string;
  source: "builtin" | "rdf" | "csv" | null;
  files: string[];
  nouns: Nouns;
  languages: string[];
  features: { property: string; label: string; weight: number }[];
  eligibility: { index: number; label: string; options: { value: string; label: string }[] }[];
  value: { label: string; higher_is_better: boolean } | null;
  default_user: string | null;
  default_item: string | null;
  default_item_ref: string | null;
  examples: string[];
  stats: Stats;
  warnings: string[];
}

export interface WorkspaceMeta {
  slug: string;
  name: string;
  source: "builtin" | "rdf" | "csv";
  description: string;
  created?: string;
  files?: string[];
}

export interface WorkspaceList {
  workspaces: WorkspaceMeta[];
  limits: {
    upload_mb: number;
    triples: number;
    uploads_allowed: boolean;
    delete_allowed: boolean;
    persistent: boolean;
  };
}

export interface UploadReport {
  items: number;
  users: number;
  concepts: number;
  triples: number;
  inferred: number;
  load_seconds: number;
  features: { property: string; label: string; weight: number }[];
  eligibility: string[];
  value: string | null;
  warnings: string[];
}

/** An API error, with the structured detail an upload sends back (problems, a suggested mapping). */
export class ApiError extends Error {
  status: number;
  problems: string[];
  suggestedMapping: string | null;

  constructor(status: number, message: string, problems: string[] = [], suggestedMapping: string | null = null) {
    super(message);
    this.status = status;
    this.problems = problems;
    this.suggestedMapping = suggestedMapping;
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const isForm = init?.body instanceof FormData;
  const res = await fetch(path, {
    ...init,
    headers: { ...(isForm ? {} : { "Content-Type": "application/json" }), ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    let message = res.statusText;
    let problems: string[] = [];
    let suggestion: string | null = null;
    try {
      const body = await res.json();
      const d = body.detail;
      if (typeof d === "string") message = d;
      else if (d && typeof d === "object" && "message" in d) {
        message = d.message;
        problems = d.problems ?? [];
        suggestion = d.suggested_mapping ?? null;
      } else message = JSON.stringify(d);
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, message, problems, suggestion);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

let WS = "playgraph";
export const setWorkspace = (slug: string) => {
  WS = slug;
};
const w = (path: string) => `/api/w/${encodeURIComponent(WS)}${path}`;
const enc = encodeURIComponent;

export const api = {
  workspaces: () => call<WorkspaceList>("/api/workspaces"),
  uploadRdf: (form: FormData) =>
    call<WorkspaceMeta & { report: UploadReport }>("/api/workspaces/rdf", { method: "POST", body: form }),
  uploadCsv: (form: FormData) =>
    call<WorkspaceMeta & { report: UploadReport }>("/api/workspaces/csv", { method: "POST", body: form }),
  deleteWorkspace: (slug: string) => call<void>(`/api/workspaces/${enc(slug)}`, { method: "DELETE" }),

  info: (lang: Lang) => call<Info>(w(`/info?lang=${lang}`)),
  users: (lang: Lang) => call<User[]>(w(`/users?lang=${lang}`)),
  items: (lang: Lang) => call<Item[]>(w(`/items?lang=${lang}`)),
  taxonomy: (lang: Lang) => call<Scheme[]>(w(`/taxonomy?lang=${lang}`)),
  queries: () => call<QueryFile[]>(w("/queries")),
  recommend: (userId: string, lang: Lang) => call<Recs>(w(`/recommend/${enc(userId)}?lang=${lang}&limit=10`)),
  event: (userId: string, type: "positive" | "negative", itemId: string, lang: Lang) =>
    call<Recs>(w(`/users/${enc(userId)}/events?lang=${lang}&limit=10`), {
      method: "POST",
      body: JSON.stringify({ type, item_id: itemId }),
    }),
  createUser: (body: { name: string; interests: string[]; eligibility: Record<string, string> }, lang: Lang) =>
    call<User>(w(`/users?lang=${lang}`), { method: "POST", body: JSON.stringify(body) }),
  audience: (itemId: string, lang: Lang) => call<Audience>(w(`/audience/${enc(itemId)}?lang=${lang}&limit=12`)),
  exportUrl: (fmt: "ttl" | "jsonld" | "trig") => w(`/export.${fmt}`),
  fileUrl: (name: string) => w(`/files/${enc(name)}`),
};

export const fmt = (n: number) => n.toLocaleString("en-US", { maximumFractionDigits: 2 });

// ------------------------------------------------------------------ ask

export interface AskStep {
  tool: string;
  input: Record<string, unknown>;
  output: unknown;
  error: string | null;
  ms: number;
}

export interface Citation {
  n: number;
  entity: string;
  evidence: string;
  label: string;
  in_graph: boolean;
  seen_in_tools: boolean;
}

export interface AskResult {
  question: string;
  answer: string;
  answerable: boolean;
  citations: Citation[];
  steps: AskStep[];
  model: string;
  provider: "nebius" | "anthropic";
  turns: number;
  seconds: number;
  usage: { input_tokens: number; output_tokens: number; cache_read_input_tokens: number };
  stop: string;
}

export interface AskStatus {
  provider: "nebius" | "anthropic" | null;
  label: string | null;
  model: string | null;
  configured: boolean | null;
  rate_per_hour: number;
  bring_your_own_key: boolean;
  error?: string;
}

export const askStatus = () => call<AskStatus>("/api/ask/status");

/** A visitor's own Nebius key stays in this browser tab (sessionStorage) and goes only to this app's API. */
export const ask = (question: string, own?: { key: string; model: string }) =>
  call<AskResult>(w("/ask"), {
    method: "POST",
    body: JSON.stringify({ question }),
    headers: own?.key ? { "X-Nebius-Key": own.key, ...(own.model ? { "X-Nebius-Model": own.model } : {}) } : {},
  });

// ------------------------------------------------------------------ map

export type Space = "taste" | "graph";
export type EntityType = "item" | "user" | "concept";

export interface MapPoint {
  id: string;
  type: EntityType;
  label: string;
  group: string;
  x: number;
  y: number;
  neighbours: { id: string; label: string; type: EntityType; distance: number }[];
}

export interface EntityMap {
  space: Space;
  metric: string;
  variance_kept: number;
  counts: Record<EntityType, number>;
  sampled: boolean;
  points: MapPoint[];
  edges: { s: string; o: string; p: string }[];
  took_ms: number;
}

export const entityMap = (space: Space, lang: Lang) => call<EntityMap>(w(`/map/${space}?lang=${lang}`));
