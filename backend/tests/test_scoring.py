import pytest

from playgraph.scoring import expand, weighted_jaccard
from conftest import C


def prof(kg, *concepts, w=1.0):
    return expand({c: (w, "explicit") for c in concepts}, kg)


def score(kg, user, game):
    return weighted_jaccard(prof(kg, *user), prof(kg, *game)).score


def test_exact_beats_parent_beats_related_beats_nothing(kg):
    exact = score(kg, [C.Match3], [C.Match3])
    sibling = score(kg, [C.Match3], [C.Merge])          # share parent Puzzle
    related = score(kg, [C.Idle], [C.Tycoon])           # skos:related (and siblings)
    cousin = score(kg, [C.Match3], [C.Solitaire])       # share grandparent Casual only
    nothing = score(kg, [C.Match3], [C.BattleRoyale])
    assert exact == pytest.approx(1.0)
    assert exact > related > sibling > cousin > nothing == 0.0


def test_related_link_adds_score(kg):
    # Casino and Card & Board sit in different branches; only skos:related connects them
    assert score(kg, [C.Casino], [C.CardBoard]) > 0
    assert score(kg, [C.Slots], [C.Shooter]) == 0


def test_jaccard_is_symmetric(kg):
    a, b = prof(kg, C.Match3, C.Fantasy), prof(kg, C.Merge, C.Medieval, C.Guilds)
    assert weighted_jaccard(a, b).score == pytest.approx(weighted_jaccard(b, a).score)


def test_matches_are_sorted_and_explain_overlap(kg):
    res = weighted_jaccard(prof(kg, C.Match3), prof(kg, C.Merge))
    assert [m.concept for m in res.matches][:1] == [C.Puzzle]
    assert all(a.weight >= b.weight for a, b in zip(res.matches, res.matches[1:]))


def test_profile_keeps_strongest_path(kg):
    p = prof(kg, C.Match3, C.Puzzle)
    assert p[C.Puzzle].weight == 1.0 and p[C.Puzzle].source.kind == "self"
