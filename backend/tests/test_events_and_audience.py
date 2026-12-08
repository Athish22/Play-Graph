from rdflib.util import from_n3

from conftest import C, DEMO_FILES, FC, GAME, USER
from playgraph.graph import KnowledgeGraph
from playgraph.namespaces import CORE
from playgraph.recommend import Recommender


def test_a_positive_event_updates_graph_and_ranking(fresh_kg):
    rec = Recommender(fresh_kg)
    noah = fresh_kg.user_uri("noah")
    before = [it["item"]["id"] for it in rec.recommend(noah, 10)["items"]]
    fresh_kg.record_event(noah, "positive", GAME["merge-meadows"])

    # stated with the data's own property, lifted to core by incremental reasoning
    assert (USER.noah, FC.completed, GAME["merge-meadows"]) in fresh_kg.asserted
    assert (USER.noah, CORE.engagedWith, GAME["merge-meadows"]) in fresh_kg.inferred
    assert (USER.noah, CORE.inferredInterest, C.Farming) in fresh_kg.inferred
    assert (USER.noah, CORE.inferredInterest, C.Merge) not in fresh_kg.g  # already explicit

    after = rec.recommend(noah, 10)
    assert not after["cold_start"]
    assert "merge-meadows" not in [it["item"]["id"] for it in after["items"]]
    assert [it["item"]["id"] for it in after["items"]] != before
    assert "merge-meadows" in fresh_kg.events_path.read_text(encoding="utf-8")


def test_events_survive_restart(fresh_kg):
    fresh_kg.record_event(fresh_kg.user_uri("noah"), "negative", GAME.dropzone)
    again = KnowledgeGraph(DEMO_FILES, fresh_kg.events_path)
    assert (USER.noah, CORE.engagedWith, GAME.dropzone) in again.inferred


def test_new_user_gets_recommendations(fresh_kg):
    opts = {o["label"]: o for o in fresh_kg.eligibility_options()}
    de = next(x["value"] for x in opts["country"]["options"] if x["label"] == "Germany")
    android = next(x["value"] for x in opts["device"]["options"] if x["label"] == "Android")
    user = fresh_kg.create_user("Tester", [C.Slots], {opts["country"]["index"]: from_n3(de),
                                                      opts["device"]["index"]: from_n3(android)})
    assert fresh_kg.user_id(user) == "tester"
    res = Recommender(fresh_kg).recommend(user, 5)
    # German users cannot get US-only slot offers, but Bingo is Casino too
    assert res["items"] and res["cold_start"]
    for it in res["items"]:
        assert "Germany" in next(e["values"] for e in it["item"]["eligibility"] if e["label"] == "country")


def test_audience_for_puzzle_game_is_puzzle_fans(aud):
    res = aud.find("tile-kingdom", 5)
    assert res["users"][0]["user"]["id"] == "mia"
    assert res["segment"]["core_users"] >= 3
    assert "Match-3" in dict(res["segment"]["top_interests"])
    assert {d["label"] for d in res["segment"]["dimensions"]} == {"country", "device"}


def test_audience_shows_unreachable_users(aud):
    res = aud.find("realm-of-crowns")
    blocked = {b["user"]["id"]: b["blocked_by"] for b in res["unreachable"]}
    assert blocked.get("ben") == "not available for device PC"  # Ben plays on PC; the game is mobile-only


def test_audience_excludes_people_who_already_played(aud):
    res = aud.find("tile-kingdom", 50)
    assert "sofia" not in {r["user"]["id"] for r in res["users"]}
