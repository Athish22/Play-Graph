from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
DATA = Path(__file__).resolve().parent.parent / "data"
W = "/api/w/playgraph"


@pytest.fixture(scope="module")
def client(tmp_path_factory, monkeypatch_module):
    tmp = tmp_path_factory.mktemp("api")
    monkeypatch_module.setenv("PLAYGRAPH_EVENTS", str(tmp / "events.nt"))
    monkeypatch_module.setenv("WORKSPACES_DIR", str(tmp / "workspaces"))
    from playgraph.api import app
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def test_info_describes_the_workspace(client):
    info = client.get(f"{W}/info").json()
    assert info["nouns"]["item"] == "game" and info["nouns"]["positive_action"] == "Mark as played"
    assert {e["label"] for e in info["eligibility"]} == {"country", "device"}
    assert info["value"]["label"] == "coins" and "de" in info["languages"]
    assert info["examples"] and info["default_user"]


def test_users_and_recommend(client):
    assert len(client.get(f"{W}/users").json()) >= 25
    r = client.get(f"{W}/recommend/mia?limit=5").json()
    assert len(r["items"]) == 5 and r["items"][0]["item"]["id"] == "tile-kingdom"


def test_create_user_and_event_flow(client):
    opts = {e["label"]: e for e in client.get(f"{W}/info").json()["eligibility"]}
    gb = next(o["value"] for o in opts["country"]["options"] if o["label"] == "United Kingdom")
    ios = next(o["value"] for o in opts["device"]["options"] if o["label"] == "iOS")
    u = client.post(f"{W}/users", json={"name": "Demo Dana", "interests": ["Puzzle", "Mystery"],
                                         "eligibility": {str(opts["country"]["index"]): gb,
                                                         str(opts["device"]["index"]): ios}})
    assert u.status_code == 201, u.text
    uid = u.json()["id"]
    assert uid == "demo-dana"
    first = client.get(f"{W}/recommend/{uid}").json()["items"][0]["item"]["id"]
    after = client.post(f"{W}/users/{uid}/events", json={"type": "positive", "item_id": first}).json()
    assert first not in [it["item"]["id"] for it in after["items"]]
    assert after["cold_start"] is False


def test_validation(client):
    assert client.get(f"{W}/recommend/nobody").status_code == 404
    assert client.get("/api/w/nope/info").status_code == 404
    bad = client.post(f"{W}/users", json={"name": "X", "interests": ["Puzzle"], "eligibility": {"0": '"Mars"'}})
    assert bad.status_code == 422
    bad = client.post(f"{W}/users", json={"name": "X", "interests": ["Knitting"]})
    assert bad.status_code == 422


def test_audience_taxonomy_queries(client):
    assert client.get(f"{W}/audience/tile-kingdom").json()["users"]
    tax = client.get(f"{W}/taxonomy?lang=de").json()
    assert [s["id"] for s in tax] == ["Genres", "Spielmechaniken", "Themen"]
    qs = client.get(f"{W}/queries").json()
    assert any(q["kind"] == "rule" for q in qs)
    elig = next(q for q in qs if q["name"].startswith("eligibility"))
    assert "fc:usesPlatform" in elig["sparql"] and "fc:onPlatform" in elig["sparql"]


@pytest.mark.parametrize("fmt,needle", [("ttl", "skos:exactMatch"), ("jsonld", "@id"), ("trig", "graph/inferred")])
def test_exports(client, fmt, needle):
    r = client.get(f"{W}/export.{fmt}")
    assert r.status_code == 200 and needle in r.text


def test_map_endpoint(client):
    for space in ("taste", "graph"):
        m = client.get(f"{W}/map/{space}").json()
        assert len(m["points"]) == sum(m["counts"].values())
    assert client.get(f"{W}/map/nope").status_code == 404


# ------------------------------------------------------------------ bring your own knowledge base

def csv_files(*names):
    return [("files", (n, (TEMPLATES / n).read_bytes(), "text/csv")) for n in names]


def test_csv_upload_creates_a_working_workspace(client):
    r = client.post("/api/workspaces/csv", data={"name": "Online courses", "item": "course", "user": "learner",
                                                 "positive_verb": "completed", "negative_verb": "dropped"},
                    files=csv_files("concepts.csv", "items.csv", "users.csv", "interactions.csv"))
    assert r.status_code == 201, r.text
    slug = r.json()["slug"]
    assert slug == "online-courses" and r.json()["report"]["items"] == 10
    assert slug in [w["slug"] for w in client.get("/api/workspaces").json()["workspaces"]]

    info = client.get(f"/api/w/{slug}/info").json()
    assert info["nouns"]["items"] == "courses" and [e["label"] for e in info["eligibility"]] == ["language"]
    rec = client.get(f"/api/w/{slug}/recommend/ana").json()
    assert rec["items"][0]["item"]["name"] == "Data analysis with pandas"
    # Cleo speaks German only, so English-only courses never reach her
    for it in client.get(f"/api/w/{slug}/recommend/cleo").json()["items"]:
        assert "German" in it["item"]["eligibility"][0]["values"]
    assert client.get(f"/api/w/{slug}/map/taste").status_code == 200
    mapping = client.get(f"/api/w/{slug}/files/mapping.ttl")
    assert mapping.status_code == 200 and "core:feature" in mapping.text


def test_csv_upload_reports_problems(client):
    bad = b"id,label,topic\nx,X,python\n"
    r = client.post("/api/workspaces/csv", data={"name": "Broken"}, files=[("files", ("items.csv", bad, "text/csv"))])
    assert r.status_code == 422 and "feature:" in r.json()["detail"]["message"]


def test_rdf_upload_without_mapping_gets_a_suggestion(client):
    files = [("files", (n, (DATA / n).read_bytes(), "text/turtle"))
             for n in ("games.ttl", "users.ttl", "taxonomy.ttl", "ontology.ttl")]
    r = client.post("/api/workspaces/rdf", data={"name": "Raw games"}, files=files)
    assert r.status_code == 422
    suggestion = r.json()["detail"]["suggested_mapping"]
    assert "fc:hasGenre rdfs:subPropertyOf core:feature" in suggestion

    r = client.post("/api/workspaces/rdf", data={"name": "Raw games"},
                    files=files + [("files", ("mapping.ttl", suggestion.encode(), "text/turtle"))])
    assert r.status_code == 201, r.text
    slug = r.json()["slug"]
    assert client.get(f"/api/w/{slug}/recommend/mia").json()["items"][0]["item"]["id"] == "tile-kingdom"
    assert client.delete(f"/api/workspaces/{slug}").status_code == 204
    assert client.get(f"/api/w/{slug}/info").status_code == 404


def test_rdf_upload_refuses_remote_jsonld_context_and_unknown_formats(client):
    doc = b'{"@context": "https://example.org/context.jsonld", "@id": "https://x.org/a"}'
    r = client.post("/api/workspaces/rdf", data={"name": "Remote"}, files=[("files", ("a.jsonld", doc, "application/ld+json"))])
    assert r.status_code == 422 and "remote @context" in r.json()["detail"]["message"]
    r = client.post("/api/workspaces/rdf", data={"name": "XML"}, files=[("files", ("a.rdf", b"<rdf/>", "application/rdf+xml"))])
    assert r.status_code == 422


def test_templates_and_builtin_protection(client):
    assert "feature:topic" in client.get("/api/templates/items.csv").text
    assert "core:Mapping" in client.get("/api/templates/mapping-template.ttl").text
    assert client.get("/api/templates/..%2Fdata%2Fgames.ttl").status_code == 404
    assert client.delete("/api/workspaces/playgraph").status_code == 403


# ------------------------------------------------------------------ ask

def test_ask_without_credentials_explains_setup(client, monkeypatch):
    import playgraph.api as api
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("NEBIUS_API_KEY", raising=False)
    monkeypatch.delenv("ASK_PROVIDER", raising=False)
    asker = api.state.ws.get("playgraph").asker
    monkeypatch.setattr(asker, "_client", None)

    def no_creds():
        raise TypeError("Could not resolve authentication method. Expected one of api_key, auth_token")
    monkeypatch.setattr(type(asker), "client", property(lambda self: no_creds()))
    r = client.post(f"{W}/ask", json={"question": "What should Mia play?"})
    assert r.status_code == 503 and "ant auth login" in r.json()["detail"]
    assert client.post(f"{W}/ask", json={"question": "x"}).status_code == 422


def test_ask_is_rate_limited_per_client(client, monkeypatch):
    import playgraph.api as api
    monkeypatch.setenv("ASK_RATE_PER_HOUR", "1")
    monkeypatch.setattr(api, "limiter", api.RateLimiter())
    asker = api.state.ws.get("playgraph").asker
    monkeypatch.setattr(type(asker), "ask", lambda self, q, **kw: (_ for _ in ()).throw(api.ConfigError("no key")))
    assert client.post(f"{W}/ask", json={"question": "first question"}).status_code == 503
    r = client.post(f"{W}/ask", json={"question": "second question"})
    assert r.status_code == 429 and "own Nebius key" in r.json()["detail"]


def test_ask_status_never_exposes_key(client, monkeypatch):
    monkeypatch.setenv("NEBIUS_API_KEY", "test-secret-value")
    monkeypatch.delenv("ASK_PROVIDER", raising=False)
    r = client.get("/api/ask/status").json()
    assert r["provider"] == "nebius" and r["configured"] is True and r["bring_your_own_key"]
    assert "test-secret-value" not in str(r)
