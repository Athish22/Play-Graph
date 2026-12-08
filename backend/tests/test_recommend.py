from playgraph.recommend import item_dict


def recs(rec, kg, uid, n=10, lang="en"):
    return rec.recommend(kg.user_uri(uid), n, lang)


def ids(result):
    return [it["item"]["id"] for it in result["items"]]


def elig(d, label):
    return next(e["values"] for e in d["eligibility"] if e["label"] == label)


def test_device_rule(kg, rec):
    ios_only = {i for i in kg.items if elig(item_dict(kg, kg.items[i]), "device") == ["iOS"]}
    assert ios_only, "seed data should contain an iOS-only game"
    for uid in kg.user_ids():
        res = recs(rec, kg, uid, 40)
        if elig(res["user"], "device") != ["iOS"]:
            assert not ios_only & set(ids(res)), uid


def test_country_rule(rec, kg):
    # Golden Jackpot is only offered in US, CA, AU; Mia lives in Germany
    assert "golden-jackpot" not in ids(recs(rec, kg, "mia", 40))


def test_engaged_items_are_excluded(rec, kg):
    got = set(ids(recs(rec, kg, "mia", 40)))
    assert not got & {"gem-cascade", "manor-match", "word-garden", "dropzone"}


def test_puzzle_fan_gets_puzzles(rec, kg):
    top3 = recs(rec, kg, "mia", 3)["items"]
    assert top3[0]["item"]["id"] == "tile-kingdom"
    assert all(it["item"]["family"] == "Casual" for it in top3)


def test_cold_start_works_from_interests_alone(rec, kg):
    res = recs(rec, kg, "noah", 5)
    assert res["cold_start"] and res["weights"]["coplay"] == 0
    assert ids(res)[0] == "merge-meadows"
    assert all(it["components"]["coplay"] == 0 for it in res["items"])


def test_every_recommendation_has_a_reason(rec, kg):
    for uid in kg.user_ids():
        for it in recs(rec, kg, uid)["items"]:
            assert it["reasons"], (uid, it["item"]["id"])
            assert all(r["triples"] for r in it["reasons"])


def test_reasons_name_the_data_properties_and_flag_inferred_facts(rec, kg):
    triples = [t for it in recs(rec, kg, "mia")["items"] for r in it["reasons"] for t in r["triples"]]
    assert any(t["role"] == "inferred" and t["inferred"] for t in triples)
    stated = [t for t in triples if t["role"] == "interest"]
    assert stated and not any(t["inferred"] for t in stated)          # mapped, but stated in the data
    assert {"has genre", "interested in"} <= {t["p"] for t in triples}   # the data's labels, not core's


def test_diversity_mixes_families(rec, kg):
    fams = [it["item"]["family"] for it in recs(rec, kg, "lena", 6)["items"]]
    assert len(set(fams)) >= 2


def test_score_components_add_up(rec, kg):
    for it in recs(rec, kg, "jake")["items"]:
        assert abs(sum(it["components"].values()) - it["score"]) < 1e-3


def test_value_and_display_come_from_mapping_paths(rec, kg):
    top = recs(rec, kg, "mia", 1)["items"][0]["item"]
    assert top["value"] == 8000
    attrs = {a["label"]: a["values"] for a in top["attributes"]}
    assert attrs["difficulty"] == ["Medium"] and len(attrs["milestones"]) == 3


def test_german_labels(rec, kg):
    res = recs(rec, kg, "lena", 5, lang="de")
    labels = {c["label"] for it in res["items"] for f in it["item"]["features"] for c in f["concepts"]}
    assert labels & {"4X", "Rollenspiel", "Echtzeitstrategie", "Ego-Shooter", "Städtebau", "Action-Rollenspiel", "Match-3"}
