import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, setWorkspace, type Info, type Lang, type WorkspaceMeta } from "./api";
import { Ask } from "./Ask";
import { Audience } from "./Audience";
import { Data } from "./Data";
import { EntityMap } from "./EntityMap";
import { Hood } from "./Hood";
import { Recommend } from "./Recommend";
import "./styles.css";

type Tab = "recommend" | "audience" | "ask" | "map" | "hood" | "data";
const TAB_IDS: Tab[] = ["recommend", "audience", "ask", "map", "hood", "data"];
const LANG_NAMES: Record<string, string> = { en: "English", de: "Deutsch", fr: "Français", es: "Español", it: "Italiano", nl: "Nederlands", pt: "Português" };
const WS_KEY = "playgraph.workspace";
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

function currentTab(): Tab {
  const h = window.location.hash.replace("#", "") as Tab;
  return TAB_IDS.includes(h) ? h : "recommend";
}

function initialWorkspace(): string {
  const fromUrl = new URLSearchParams(window.location.search).get("ws");
  return fromUrl || localStorage.getItem(WS_KEY) || "playgraph";
}

function App() {
  const [tab, setTab] = useState<Tab>(currentTab);
  const [lang, setLang] = useState<Lang>("en");
  const [ws, setWs] = useState<string>(initialWorkspace);
  const [info, setInfo] = useState<Info | null>(null);
  const [spaces, setSpaces] = useState<WorkspaceMeta[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const on = () => setTab(currentTab());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  useEffect(() => {
    api.workspaces().then((l) => setSpaces(l.workspaces)).catch(() => setSpaces([]));
  }, [ws, tab]);

  useEffect(() => {
    let live = true;
    setWorkspace(ws);
    setInfo(null);
    setError(null);
    api
      .info(lang)
      .then((i) => {
        if (!live) return;
        setInfo(i);
        if (!i.languages.includes(lang)) setLang(i.languages[0] ?? "en");
        localStorage.setItem(WS_KEY, ws);
        const url = new URL(window.location.href);
        if (ws === "playgraph") url.searchParams.delete("ws");
        else url.searchParams.set("ws", ws);
        window.history.replaceState(null, "", url);
      })
      .catch((e) => {
        if (!live) return;
        if (ws !== "playgraph" && e.status === 404) {
          localStorage.removeItem(WS_KEY);
          setWs("playgraph"); // a workspace from an old session that this server no longer has
        } else setError(String(e.message ?? e));
      });
    return () => {
      live = false;
    };
  }, [ws, lang]);

  function open(slug: string) {
    setWs(slug);
    window.location.hash = "recommend";
  }

  const n = info?.nouns;
  const tabs: { id: Tab; label: string }[] = [
    { id: "recommend", label: n ? `For ${n.users}` : "Recommend" },
    { id: "audience", label: n ? `Audience for a ${n.item}` : "Audience" },
    { id: "ask", label: "Ask" },
    { id: "map", label: "Map" },
    { id: "hood", label: "How it works" },
    { id: "data", label: "Your data" },
  ];
  const langs = info?.languages ?? ["en"];

  return (
    <>
      <nav className="top">
        <a className="brand" href="#recommend">
          <svg viewBox="0 0 32 32" aria-hidden="true">
            <circle cx="6" cy="16" r="4" />
            <circle cx="26" cy="7" r="4" />
            <circle cx="26" cy="25" r="4" />
            <path d="M9.5 14.2 22.5 8.8M9.5 17.8l13 5.4" />
          </svg>
          PlayGraph
        </a>
        <label className="ws-switch">
          <span className="sr-only">Knowledge base</span>
          <select value={ws} onChange={(e) => setWs(e.target.value)}>
            {spaces.length === 0 && <option value={ws}>{info?.name ?? ws}</option>}
            {spaces.map((s) => (
              <option key={s.slug} value={s.slug}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
        <ul className="tabs" role="tablist">
          {tabs.map((t) => (
            <li key={t.id}>
              <a href={`#${t.id}`} role="tab" aria-selected={tab === t.id} className={tab === t.id ? "is-active" : ""}>
                {t.label}
              </a>
            </li>
          ))}
        </ul>
        {langs.length > 1 && (
          <div className="lang" role="group" aria-label="Label language">
            {langs.map((l) => (
              <button key={l} aria-pressed={lang === l} onClick={() => setLang(l)}>
                {LANG_NAMES[l] ?? l.toUpperCase()}
              </button>
            ))}
          </div>
        )}
      </nav>
      <main>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {tab === "data" && <Data current={ws} onOpen={open} />}
        {tab !== "data" && !info && !error && <p className="empty">Loading {cap(ws)}…</p>}
        {tab !== "data" && info && (
          <div key={ws}>
            {info.warnings.length > 0 && tab === "recommend" && (
              <ul className="warnings">
                {info.warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            )}
            {tab === "recommend" && <Recommend lang={lang} info={info} />}
            {tab === "audience" && <Audience lang={lang} info={info} />}
            {tab === "ask" && <Ask info={info} />}
            {tab === "map" && <EntityMap lang={lang} info={info} />}
            {tab === "hood" && <Hood lang={lang} info={info} />}
          </div>
        )}
      </main>
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
