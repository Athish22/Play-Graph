import numpy as np
import pytest

from playgraph.embedding import build_map, classical_mds


def test_mds_recovers_a_line():
    pts = np.array([[0.0], [1.0], [3.0]])
    D = np.abs(pts - pts.T)
    coords, kept = classical_mds(D, 1)
    rec = np.abs(coords[:, 0] - coords[:, 0][:, None])
    assert np.allclose(rec, D) and kept == pytest.approx(1.0)


@pytest.mark.parametrize("space", ["taste", "graph"])
def test_map_has_every_entity_and_sane_neighbours(kg, space):
    m = build_map(kg, space)
    assert m["counts"] == {"item": len(kg.items), "user": len(kg.user_ids()), "concept": len(kg.concepts)}
    assert not m["sampled"]
    pts = {p["id"]: p for p in m["points"]}
    assert all(-1.0001 <= p["x"] <= 1.0001 and -1.0001 <= p["y"] <= 1.0001 for p in pts.values())
    near = [n["id"] for n in pts["game:tile-kingdom"]["neighbours"]]
    assert "game:tile-kingdom" not in near
    # puzzle things sit near a match-3 game in both spaces
    assert {"c:Match3", "game:gem-cascade", "user:emma", "user:lukas", "user:sofia"} & set(near)
    assert 0 < m["variance_kept"] <= 1


def test_taste_space_separates_families(kg):
    pts = {p["id"]: p for p in build_map(kg, "taste")["points"]}
    def d(a, b):
        return np.hypot(pts[a]["x"] - pts[b]["x"], pts[a]["y"] - pts[b]["y"])
    assert d("game:gem-cascade", "game:sweet-swap") < d("game:gem-cascade", "game:dropzone")
