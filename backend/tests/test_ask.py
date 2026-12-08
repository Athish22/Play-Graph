"""Ask engine tests. A scripted fake client stands in for Claude: no network, no cost."""

import json
from types import SimpleNamespace as NS

import pytest

from playgraph.ask import MODEL, AskEngine, GraphTools, ToolError


def text(t):
    return NS(type="text", text=t)


def tool_use(i, name, args):
    return NS(type="tool_use", id=f"tu_{i}", name=name, input=args)


def response(stop, *blocks):
    return NS(stop_reason=stop, content=list(blocks),
              usage=NS(input_tokens=100, output_tokens=20, cache_read_input_tokens=0))


class FakeClient:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.script.pop(0)


@pytest.fixture(scope="module")
def tools(kg, rec, aud):
    return GraphTools(kg, rec, aud)


# ------------------------------------------------------------------ tools

def test_search_finds_games_and_concepts(tools):
    ids = {h["id"] for h in tools.search_entities("match")}
    assert {"game:manor-match", "c:Match3"} <= ids


def test_describe_marks_inferred_facts(tools):
    facts = tools.describe_entity("user:mia")["facts"]
    inferred = {f["property"] for f in facts if f["inferred"]}
    assert "core:inferredInterest" in inferred and "core:engagedWith" in inferred
    assert any(f["property"] == "fc:interestedIn" and not f["inferred"] for f in facts)


def test_describe_item_includes_value_and_display(tools):
    d = tools.describe_entity("game:tile-kingdom")
    assert d["value"] == {"label": "coins", "amount": 8000.0} and len(d["shown_as"]["milestones"]) == 3
    offer = next(f for f in d["facts"] if f["property"] == "fc:hasOffer")
    assert offer["value"] == "offer:tile-kingdom"


def test_system_prompt_is_written_from_the_workspace(tools):
    from playgraph.ask import build_system
    s = build_system(tools.kg)
    assert "an item is a game and a user is a player" in s
    assert "fc:hasGenre rdfs:subPropertyOf core:feature" in s and "game:" in s


def test_sparql_works_on_the_core_vocabulary(tools):
    r = tools.run_sparql("SELECT (COUNT(?i) AS ?n) WHERE { ?i a core:Item }")
    assert r["rows"][0]["n"] == "42"


def test_sparql_select_and_ask(tools):
    r = tools.run_sparql("SELECT ?g WHERE { ?g fc:hasGenre/skos:broaderTransitive c:Puzzle } ORDER BY ?g")
    assert "game:tile-kingdom" in [row["g"] for row in r["rows"]]
    assert tools.run_sparql("ASK { user:mia fc:completed game:gem-cascade }") == {"ask": True}


@pytest.mark.parametrize("q", [
    "INSERT DATA { user:x a fc:User }",
    "DELETE WHERE { ?s ?p ?o }",
    "SELECT * WHERE { SERVICE <https://query.wikidata.org/sparql> { ?s ?p ?o } }",
    "SELECT * FROM <http://example.com/x.ttl> WHERE { ?s ?p ?o }",
    "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }",
    "SELEKT nonsense",
])
def test_sparql_is_read_only_and_local(tools, q):
    with pytest.raises(ToolError):
        tools.run_sparql(q)


def test_engine_tools(tools):
    assert tools.recommend_for_user("user:mia")["ranked"][0]["item"] == "game:tile-kingdom"
    assert tools.find_audience("game:tile-kingdom")["best_fits"][0]["user"] == "user:mia"
    with pytest.raises(ToolError):
        tools.recommend_for_user("game:tile-kingdom")


# ------------------------------------------------------------------ loop + grounding

def test_ask_loop_records_steps_and_checks_citations(tools):
    final = {
        "answer": "Mia's top offer is Tile Kingdom [1]; she likes Match-3 [2]. Also Zelda [3].",
        "answerable": True,
        "citations": [
            {"n": 1, "entity": "game:tile-kingdom", "evidence": "rank 1 from recommend_for_user"},
            {"n": 2, "entity": "c:Match3", "evidence": "user:mia fc:interestedIn c:Match3"},
            {"n": 3, "entity": "game:zelda", "evidence": "made up"},
        ],
    }
    client = FakeClient([
        response("tool_use", tool_use(1, "search_entities", {"text": "Mia"})),
        response("tool_use", tool_use(2, "recommend_for_user", {"user_id": "user:mia"}),
                 tool_use(3, "run_sparql", {"query": "INSERT DATA { user:x a fc:User }"})),
        response("end_turn", text(json.dumps(final))),
    ])
    res = AskEngine(tools, client, provider="anthropic").ask("What should Mia play next?")

    assert res.turns == 3 and res.stop == "end_turn"
    assert [s.tool for s in res.steps] == ["search_entities", "recommend_for_user", "run_sparql"]
    assert res.steps[2].error  # the update was refused and reported back as an error result
    sent = client.calls[-1]["messages"]  # the engine appends to one list, so read the whole history
    results = [b for m in sent if m["role"] == "user" and isinstance(m["content"], list) for b in m["content"]]
    assert [b.get("is_error", False) for b in results] == [False, False, True]

    cites = {c["entity"]: c for c in res.citations}
    assert cites["game:tile-kingdom"]["in_graph"] and cites["game:tile-kingdom"]["seen_in_tools"]
    assert cites["c:Match3"]["in_graph"]
    assert not cites["game:zelda"]["in_graph"] and not cites["game:zelda"]["seen_in_tools"]

    first = client.calls[0]
    assert first["model"] == MODEL == "claude-opus-5-5"
    assert all(t["strict"] for t in first["tools"])
    assert first["output_config"]["format"]["type"] == "json_schema"
    assert first["fallbacks"] == "default"


def test_ask_handles_refusal(tools):
    client = FakeClient([response("refusal")])
    res = AskEngine(tools, client, provider="anthropic").ask("question")
    assert res.stop == "refusal" and not res.answerable


# ------------------------------------------------------------------ Nebius (OpenAI-compatible)

from playgraph.ask import extract_json, provider_config  # noqa: E402


def oa_response(content=None, calls=(), finish="stop"):
    tool_calls = [NS(id=f"call_{i}", function=NS(name=n, arguments=a)) for i, (n, a) in enumerate(calls)] or None
    return NS(choices=[NS(message=NS(content=content, tool_calls=tool_calls), finish_reason=finish)],
              usage=NS(prompt_tokens=50, completion_tokens=10))


class FakeOpenAI:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.chat = NS(completions=NS(create=self.create))

    def create(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.script.pop(0)


def test_nebius_loop_with_tools_and_think_tags(tools):
    final = {"answer": "Mia should play Tile Kingdom [1].", "answerable": True,
             "citations": [{"n": 1, "entity": "game:tile-kingdom", "evidence": "rank 1"}]}
    client = FakeOpenAI([
        oa_response(calls=[("search_entities", '{"text": "Mia"}')], finish="tool_calls"),
        oa_response(calls=[("recommend_for_user", '{"user_id": "user:mia"}'),
                           ("run_sparql", "not json")], finish="tool_calls"),
        oa_response(content="<think>reasoning...</think>\n```json\n" + json.dumps(final) + "\n```"),
    ])
    res = AskEngine(tools, client, provider="nebius", model="test/model").ask("What should Mia play?")

    assert res.provider == "nebius" and res.model == "test/model" and res.stop == "end_turn"
    assert [s.tool for s in res.steps] == ["search_entities", "recommend_for_user", "run_sparql"]
    assert res.steps[2].error == "arguments were not valid JSON"
    assert res.citations[0]["seen_in_tools"] and res.usage["input_tokens"] == 150

    first, last = client.calls[0], client.calls[-1]
    assert first["model"] == "test/model" and first["tools"][0]["type"] == "function"
    assert first["messages"][0]["role"] == "system"
    tool_msgs = [m for m in last["messages"] if m["role"] == "tool"]
    assert len(tool_msgs) == 3 and tool_msgs[2]["content"].startswith("Error")


def test_nebius_prose_answer_is_restated_as_json(tools):
    restated = {"answer": "Tile Kingdom [1].", "answerable": True,
                "citations": [{"n": 1, "entity": "game:tile-kingdom", "evidence": "x"}]}
    client = FakeOpenAI([
        oa_response(content="I think Tile Kingdom is a great pick."),
        oa_response(content=json.dumps(restated)),
    ])
    res = AskEngine(tools, client, provider="nebius", model="m").ask("q?")
    assert res.answer == "Tile Kingdom [1]." and res.stop == "end_turn"
    assert client.calls[1]["response_format"]["type"] == "json_schema"
    # no tools ran, so the citation exists in the graph but was not retrieved in this answer
    assert res.citations[0]["in_graph"] and not res.citations[0]["seen_in_tools"]


def test_extract_json_variants():
    obj = {"answer": "a", "citations": [], "answerable": True}
    assert extract_json(json.dumps(obj)) == obj
    assert extract_json("Sure! " + json.dumps(obj) + " Hope that helps.") == obj
    assert extract_json("no json here") is None


def test_provider_selection(monkeypatch):
    monkeypatch.delenv("ASK_PROVIDER", raising=False)
    monkeypatch.setenv("NEBIUS_API_KEY", "test-not-a-real-key")
    monkeypatch.setenv("NEBIUS_MODEL", "some/model")
    cfg = provider_config()
    assert cfg["provider"] == "nebius" and cfg["model"] == "some/model" and cfg["configured"]
    assert "test-not-a-real-key" not in json.dumps(cfg)
    monkeypatch.setenv("ASK_PROVIDER", "anthropic")
    assert provider_config()["provider"] == "anthropic"
    monkeypatch.delenv("ASK_PROVIDER")
    monkeypatch.delenv("NEBIUS_API_KEY")
    assert provider_config()["provider"] == "anthropic"


def test_bring_your_own_key_uses_nebius_for_that_request(tools, monkeypatch):
    import playgraph.ask as ask_mod
    final = {"answer": "x", "answerable": True, "citations": []}
    seen = {}

    class FakeOpenAIFactory:
        def __init__(self, base_url, api_key):
            seen["key"], seen["url"] = api_key, base_url
            self.chat = NS(completions=NS(create=lambda **kw: (seen.setdefault("model", kw["model"]),
                                                              oa_response(content=json.dumps(final)))[1]))

    monkeypatch.setattr(ask_mod.openai, "OpenAI", FakeOpenAIFactory)
    engine = AskEngine(tools, FakeClient([]), provider="anthropic")
    res = engine.ask("q?", nebius_key="visitor-key", nebius_model="some/model")
    assert res.provider == "nebius" and seen == {"key": "visitor-key", "url": ask_mod.NEBIUS_BASE_URL, "model": "some/model"}
