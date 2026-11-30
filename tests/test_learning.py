import json
from pathlib import Path

import networkx as nx
import pytest

from aacp import selection as S
from aacp.learning import (
    ALGS,
    PENALTY,
    RaceStore,
    Selector,
    build_selector,
    is_complete,
    make_record,
    record_costs,
    weight_features,
)

DATA = Path(__file__).resolve().parents[1] / "data"
needs_data = pytest.mark.skipif(not (DATA / "runs.csv").exists(), reason="benchmark data missing")


def _rows(times, weights, proved):
    return [{"algorithm": a, "status": "ok" if times[a] is not None else "timeout",
             "time_ms": 1000 * (times[a] if times[a] is not None else 3.0),
             "kernel_cover_weight": weights.get(a), "proved": proved.get(a, False)} for a in ALGS]


def _record(times, weights, proved, weighted=False):
    G = nx.path_graph(4)
    return make_record(kind="vertex_cover", weighted=weighted, kernel=G, kernel_weights=None,
                       features={"n": 4, "m": 3}, results=_rows(times, weights, proved), budget=3, source="test")


def test_weight_features():
    G = nx.star_graph(5)
    assert weight_features(G, None) == {"w_cv": 0.0, "w_deg_corr": 0.0, "w_max_ratio": 1.0}
    assert weight_features(G, [1] * 6)["w_cv"] == 0.0
    f = weight_features(G, [10, 1, 1, 1, 1, 1])  # the hub is expensive
    assert f["w_cv"] > 0 and f["w_deg_corr"] > 0.5 and f["w_max_ratio"] > 2


def test_record_costs_follow_the_benchmark_definitions():
    times = {"td_dp": 0.02, "bnb": 0.001, "ilp": None, "greedy": 0.0002, "matching": 0.0001,
             "lp_round": 0.004, "nt_flow": 0.002}
    weights = {"td_dp": 5, "bnb": 5, "greedy": 6, "matching": 8, "lp_round": 5, "nt_flow": 5}
    proved = {"td_dp": True, "bnb": True, "lp_round": True}
    rec = _record(times, weights, proved)
    c, t = record_costs(rec)
    assert c["certified"]["bnb"] == pytest.approx(0.001) and c["certified"]["nt_flow"] == PENALTY
    assert c["certified"]["ilp"] == PENALTY  # timed out
    assert c["optimum"]["nt_flow"] == pytest.approx(0.002) and c["optimum"]["greedy"] == PENALTY
    assert c["budgeted"]["greedy"] == pytest.approx(6 / 5) and c["budgeted"]["td_dp"] == pytest.approx(1.0)
    assert c["budgeted"]["ilp"] == S.BUDGET_PENALTY
    # nobody proved anything: the optimum is unknown, as for the benchmark's best-known rows
    c2, _ = record_costs(_record(times, weights, {}))
    assert c2["optimum"] is None and c2["budgeted"] is None and set(c2["certified"].values()) == {PENALTY}


def test_store_roundtrip_and_torn_lines(tmp_path):
    store = RaceStore(tmp_path / "races.jsonl")
    assert store.load() == []
    rec = _record({a: 0.01 for a in ALGS}, {a: 3 for a in ALGS}, {"bnb": True})
    store.append(rec)
    with open(store.path, "a") as f:
        f.write('{"broken": ')  # an interrupted write must not break loading
    assert [r["id"] for r in store.load()] == [rec["id"]] and is_complete(store.load()[0])
    assert json.loads(store.text().splitlines()[0])["kind"] == "vertex_cover"
    store.clear()
    assert store.load() == []


@needs_data
def test_build_selector_without_races_is_the_benchmark_selector():
    data = S.load(DATA)
    a = Selector.from_benchmark(data, background=False, ehm_trees=20)
    b = build_selector(data, [], with_weight_features=False, background=False, ehm_trees=20)
    assert b.name == "benchmark" and b.n_races == 0
    for t in a.trees:
        assert a.trees[t].export_text() == b.trees[t].export_text()


@needs_data
def test_learning_api_end_to_end(tmp_path, monkeypatch):
    import time

    from aacp.web.server import App
    monkeypatch.setenv("AACP_STATE_DIR", str(tmp_path))
    app = App(DATA)
    L = app.learning
    with pytest.raises(ValueError, match="no complete races"):
        L.retrain({"emphasis": 3})
    L.collect({"count": 7, "weights": "weighted", "kinds": "all", "budget": 1})
    while L.collect_job["status"] == "running":
        time.sleep(0.1)
    st = L.status()
    assert st["summary"]["complete"] == 7 and st["summary"]["weighted"] == 7
    L.retrain({"emphasis": 3, "activate": True})
    while L.train_job["status"] == "running":
        time.sleep(0.2)
    st = L.status()
    assert st["train"]["status"] == "done", st["train"]
    assert st["active"] == {"name": "retrained", "n_races": 7, "n_weighted": 7}
    ev = st["evaluation"]
    assert ev["n_races"] == 7 and set(ev["tasks"]) == {"certified", "optimum", "budgeted"}
    assert 0 <= ev["tasks"]["certified"]["all"]["after"]["accuracy"] <= 1
    assert ev["benchmark_check"]["gap_closed_with"] is not None
    G = nx.gnp_random_graph(30, 0.15, seed=2)
    a = app.analyze({"kind": "vertex_cover", "n": 30, "edges": [list(e) for e in G.edges()],
                     "weights": [1 + i % 5 for i in range(30)]})
    assert a["selector"]["name"] == "retrained" and "w_cv" in a["features"]
    assert not any("trained on unit-cost" in w for w in a["warnings"])
    # settings persist; switching back and forgetting work
    assert json.loads((tmp_path / "settings.json").read_text())["active"] == "retrained"
    L.activate({"selector": "benchmark"})
    assert app.analyze({"kind": "vertex_cover", "n": 3, "edges": [[0, 1], [1, 2]]})["selector"]["name"] == "benchmark"
    L.forget({})
    assert L.status()["summary"]["total"] == 0 and L.status()["retrained"] is None
