import json
import math
import subprocess
from pathlib import Path

import numpy as np
import pytest

from parlay.copula import both, hits, nearest_ok, tetrachoric
from parlay.fit import NODES, key

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("rho", [-0.6, -0.1, 0.2, 0.41, 0.77])
def test_both_matches_the_exact_answer_for_two_even_legs(rho):
    assert both(0.5, 0.5, rho) == pytest.approx(0.25 + math.asin(rho) / (2 * math.pi), abs=1e-6)


def test_unrelated_legs_multiply():
    assert both(0.3, 0.6, 0) == pytest.approx(0.18)


def test_tetrachoric_undoes_both():
    for rho in (-0.4, 0.05, 0.5):
        assert tetrachoric(0.45, 0.55, both(0.45, 0.55, rho)) == pytest.approx(rho, abs=1e-4)


def test_simulated_pair_agrees_with_the_formula():
    assert hits([0.5, 0.45], [[1, 0.4], [0.4, 1]])[2] == pytest.approx(both(0.5, 0.45, 0.4), abs=0.004)


def test_links_that_disagree_are_pulled_together():
    bad = [[1, 0.9, -0.9], [0.9, 1, 0.9], [-0.9, 0.9, 1]]
    m = nearest_ok(bad)
    assert np.linalg.eigvalsh(m).min() > 0 and np.allclose(np.diag(m), 1)
    assert np.array_equal(nearest_ok(np.eye(3)), np.eye(3))


def test_names_match_across_sources():
    assert key("Marvin Harrison Jr.") == key("marvin harrison") and key("Amon-Ra St. Brown") == "amon ra st brown"


def test_saved_model_is_sound():
    m = json.loads((ROOT / "data/parlay/model.json").read_text())
    same, opp = np.array(m["same"]), np.array(m["opp"])
    assert m["nodes"] == NODES and same.shape == opp.shape == (len(NODES), len(NODES))
    assert np.allclose(same, same.T) and np.allclose(np.diag(same), 1) and np.abs(opp).max() < 0.5
    ix = {n: i for i, n in enumerate(NODES)}
    # What everyone knows: a quarterback's yards go with his first receiver's, and against his own runner's carries.
    assert same[ix["QB|PASSY"], ix["WR1|RECY"]] > 0.25 and same[ix["QB|ATT"], ix["RB1|RUSH"]] < 0
    assert m["test"]["pair_loss"]["model"] < m["test"]["pair_loss"]["independent"]
    assert len(m["roles"]) == 32


def test_the_page_does_the_same_sums():
    js = """const M=require('./parlay-model.js');
    const c=[[1,.4,.3,0],[.4,1,.1,0],[.3,.1,1,-.2],[0,0,-.2,1]];
    console.log(JSON.stringify({both:M.both(.45,.55,.3),hits:M.hits([.5,.55,.45,.6],c),key:M.key('Marvin Harrison Jr.')}))"""
    out = json.loads(subprocess.run(["node", "-e", js], cwd=ROOT, capture_output=True, text=True, check=True).stdout)
    c = [[1, .4, .3, 0], [.4, 1, .1, 0], [.3, .1, 1, -.2], [0, 0, -.2, 1]]
    assert out["both"] == pytest.approx(both(.45, .55, .3), abs=1e-6)
    assert out["hits"] == pytest.approx(list(hits([.5, .55, .45, .6], c)), abs=0.006)
    assert out["key"] == key("Marvin Harrison Jr.")
