"""The visualiser replays events recorded from the real algorithms. These tests pin
down that recording never changes a result and that traces account for the work."""

import random

import networkx as nx
import pytest

from aacp.algorithms.common import Deadline, Tracer
from aacp.algorithms.weighted import TRACEABLE, solve
from aacp.problems import ProblemError
from aacp.web.live import TRACE_MAX_NODES, trace_problem


def graphs(count=60):
    for s in range(count):
        r = random.Random(s)
        n = r.randint(2, 22)
        if s % 3 == 0:
            G = nx.convert_node_labels_to_integers(
                nx.bipartite.random_graph(n // 2 + 1, n - n // 2, r.uniform(0.1, 0.5), seed=s))
        else:
            G = nx.gnp_random_graph(n, r.uniform(0.05, 0.6), seed=s)
        yield s, G, [r.randint(1, 9) for _ in range(G.number_of_nodes())]


@pytest.mark.parametrize("alg", TRACEABLE)
def test_recording_never_changes_the_result(alg):
    for _s, G, w in graphs():
        for weights in (None, w):
            plain = solve(alg, G, weights, Deadline(30))
            tr = Tracer(cap=10**7)
            traced = solve(alg, G, weights, Deadline(30), trace=tr)
            assert set(plain.cover) == set(traced.cover)
            assert plain.ops == traced.ops and plain.proved_optimal == traced.proved_optimal
            if G.number_of_edges():
                assert tr.events[-1]["t"] == "done"
                assert set(tr.events[-1]["cover"]) == set(traced.cover)


def test_traces_account_for_the_work():
    for _s, G, _w in graphs(40):
        if not G.number_of_edges():
            continue
        tr = Tracer(cap=10**7)
        R = solve("bnb", G, None, trace=tr)
        assert sum(e["t"] == "node" for e in tr.events) == R.ops
        tr = Tracer(cap=10**7)
        R = solve("td_dp", G, None, trace=tr)
        decomp = next(e for e in tr.events if e["t"] == "decomp")
        assert sum(e["t"] == "table" for e in tr.events) == len(decomp["bags"])
        assert sum(e["t"] == "choose" for e in tr.events) == len(decomp["bags"])
        if nx.is_bipartite(G):
            tr = Tracer(cap=10**7)
            R = solve("nt_flow", G, None, trace=tr)
            augment = sum(e["t"] == "augment" for e in tr.events)
            assert augment == len(R.cover) == nx.max_weight_matching(G, maxcardinality=True).__len__()


def test_event_cap_truncates_but_does_not_change_the_run():
    G = nx.gnp_random_graph(40, 0.2, seed=3)
    full = solve("bnb", G)
    tr = Tracer(cap=5)
    capped = solve("bnb", G, trace=tr)
    assert tr.truncated and len(tr.events) == 5
    assert set(capped.cover) == set(full.cover) and capped.ops == full.ops


def test_trace_problem_endpoint_logic():
    G = nx.petersen_graph()
    body = {"kind": "independent_set", "n": 10, "edges": [list(e) for e in G.edges()]}
    for alg in TRACEABLE:
        out = trace_problem(dict(body, algorithm=alg), 300)
        assert out["status"] == "ok" and out["events"] and out["result"]["size"] >= 6
        assert out["kernel"]["n"] == 10 and out["reduction"]["kind"] == "independent_set"
    with pytest.raises(ProblemError, match="HiGHS"):
        trace_problem(dict(body, algorithm="ilp"), 300)
    big = nx.path_graph(TRACE_MAX_NODES + 5)
    with pytest.raises(ProblemError, match="at most"):
        trace_problem({"kind": "vertex_cover", "n": big.number_of_nodes(),
                       "edges": [list(e) for e in big.edges()], "algorithm": "greedy"}, 300)


def test_dp_over_budget_still_shows_the_decomposition():
    K = nx.complete_graph(30)
    out = trace_problem({"kind": "vertex_cover", "n": 30, "edges": [list(e) for e in K.edges()],
                         "algorithm": "td_dp"}, 300)
    assert out["status"] == "stopped" and "state budget" in out["message"]
    assert out["events"][0]["t"] == "decomp" and out["events"][0]["width"] == 29
    assert "result" not in out
