"""Minimum-*weight* vertex cover versions of the portfolio.

Used for custom problems with vertex costs (``aacp.problems``). Each keeps its
paradigm and its guarantee in the weighted setting:

  td_dp     DP over a tree decomposition with weight sums          exact
  bnb       branch & bound, weighted reductions + local-ratio bound exact
  ilp       weighted objective                                      exact
  greedy    take argmax deg(v)/w(v)  (set-cover greedy)             ratio <= H(Delta)
  matching  Bar-Yehuda-Even local ratio (= Gavril when w = 1)       ratio <= 2
  lp_round  weighted LP, half-integral vertex rounding              ratio <= 2
  nt_flow   weighted König min-cut / weighted Nemhauser-Trotter     exact if bipartite, else <= 2

``solve(name, G, weights, deadline)`` dispatches: with ``weights`` None or all
equal to 1 it runs the original (benchmarked) unit-weight code path.
"""

from __future__ import annotations

import heapq
import math
import sys

import networkx as nx

from .common import Deadline, Result, Tracer
from .flow import Dinic, _augment_tracer, two_coloring
from .lp import ilp as _ilp
from .lp import lp_round as _lp_round
from .td_dp import td_dp as _td_dp

EPS = 1e-9


def cover_weight(cover, weights) -> float:
    return float(sum(weights[v] for v in cover)) if weights is not None else float(len(cover))


# --------------------------------------------------------------- greedy family
def greedy_order_weighted(adj: dict[int, set[int]], w, trace: Tracer | None = None) -> list[int]:
    """Repeatedly take the vertex with the largest deg(v)/w(v); ties -> smallest id."""
    deg = {v: len(nb) for v, nb in adj.items()}
    alive = {v: set(nb) for v, nb in adj.items()}
    key = lambda v: -deg[v] / max(float(w[v]), EPS)
    heap = [(key(v), v) for v in adj if deg[v] > 0]
    heapq.heapify(heap)
    order, taken = [], set()
    while heap:
        k, v = heapq.heappop(heap)
        if v in taken or deg[v] == 0 or abs(k - key(v)) > 1e-12:
            continue
        taken.add(v)
        order.append(v)
        if trace:
            trace("pick", v=v, degree=deg[v], weight=float(w[v]), score=deg[v] / max(float(w[v]), EPS),
                  covers=sorted(alive[v]))
        for u in alive[v]:
            alive[u].discard(v)
            deg[u] -= 1
            if deg[u] > 0:
                heapq.heappush(heap, (key(u), u))
        alive[v] = set()
        deg[v] = 0
    return order


def greedy_w(G: nx.Graph, w, deadline: Deadline | None = None, trace: Tracer | None = None) -> Result:
    cover = set(greedy_order_weighted({v: set(G[v]) for v in G}, w, trace))
    if trace:
        trace("done", cover=sorted(cover))
    return Result(cover=cover, ops=len(cover))


def local_ratio_w(G: nx.Graph, w, deadline: Deadline | None = None, trace: Tracer | None = None) -> Result:
    """Bar-Yehuda & Even: pay min residual on each edge; take vertices paid off.
    The payments are a feasible dual, so their sum is a lower bound on OPT."""
    r = {v: float(w[v]) for v in G}
    paid = 0.0
    for u, v in sorted((min(e), max(e)) for e in G.edges()):
        if r[u] > EPS and r[v] > EPS:
            d = min(r[u], r[v])
            r[u] -= d
            r[v] -= d
            paid += d
            if trace:
                trace("pay", u=u, v=v, amount=d, left_u=r[u], left_v=r[v], paid=paid)
        elif trace:
            trace("skip", u=u, v=v, blocked=[x for x in (u, v) if r[x] <= EPS])
    cover = {v for v in G if r[v] <= EPS and G.degree(v) > 0}
    if trace:
        trace("done", cover=sorted(cover), lower_bound=paid)
    return Result(cover=cover, lower_bound=paid, ops=G.number_of_edges(),
                  proved_optimal=cover_weight(cover, w) <= paid + 1e-7)


# ---------------------------------------------------------------- flow family
def konig_weighted(left, right, edges, w, deadline=None, trace: Tracer | None = None):
    """Minimum-weight vertex cover of a bipartite graph = minimum s-t cut."""
    li = {v: i + 1 for i, v in enumerate(left)}
    ri = {v: i + 1 + len(left) for i, v in enumerate(right)}
    s, t = 0, len(left) + len(right) + 1
    big = sum(float(w[v]) for v in list(left) + list(right)) + 1.0
    D = Dinic(t + 1, eps=1e-9)
    for v in left:
        D.add_edge(s, li[v], float(w[v]))
    for v in right:
        D.add_edge(ri[v], t, float(w[v]))
    for u, v in edges:
        D.add_edge(li[u], ri[v], big)
    f = D.max_flow(s, t, deadline, _augment_tracer(trace, left, right))
    Z = D.reachable(s)
    cover = [v for v in left if li[v] not in Z] + [v for v in right if ri[v] in Z]
    if trace:
        trace("cut", reach_left=[v for v in left if li[v] in Z], reach_right=[v for v in right if ri[v] in Z],
              cover=list(cover), flow=f)
    return cover, f, D.phases


def nt_flow_w(G: nx.Graph, w, deadline: Deadline | None = None, trace: Tracer | None = None) -> Result:
    if G.number_of_edges() == 0:
        return Result(cover=set(), proved_optimal=True)
    col = two_coloring(G)
    if col is not None:
        left = [v for v in G if col[v] == 0]
        right = [v for v in G if col[v] == 1]
        edges = [(u, v) if col[u] == 0 else (v, u) for u, v in G.edges()]
        if trace:
            trace("bipartite", left=left, right=right)
        cover, f, phases = konig_weighted(left, right, edges, w, deadline, trace)
        if trace:
            trace("done", cover=sorted(cover), lower_bound=f, proved=True)
        return Result(cover=set(cover), proved_optimal=True, ops=phases, lower_bound=f,
                      extra={"bipartite": True})
    V = list(G)
    wd = {("L", v): w[v] for v in V} | {("R", v): w[v] for v in V}
    E = [(("L", u), ("R", v)) for u, v in G.edges()] + [(("L", v), ("R", u)) for u, v in G.edges()]
    cover, f, phases = konig_weighted([("L", v) for v in V], [("R", v) for v in V], E, wd, deadline)
    cs = set(cover)
    x = {v: ((("L", v) in cs) + (("R", v) in cs)) / 2 for v in V}
    V1 = {v for v, xv in x.items() if xv == 1.0}
    Vh = [v for v, xv in x.items() if xv == 0.5]
    lp_val = f / 2.0
    if trace:
        trace("nonbipartite", x={str(v): xv for v, xv in x.items()}, lp_value=lp_val, phases=phases,
              ones=sorted(V1), halves=sorted(Vh), zeros=sorted(v for v, xv in x.items() if xv == 0.0))
    K = G.subgraph(Vh)
    kernel = set(greedy_order_weighted({v: set(K[v]) for v in K}, w, trace))
    cover = V1 | kernel
    if trace:
        trace("done", cover=sorted(cover), lower_bound=lp_val, proved=cover_weight(cover, w) <= lp_val + 1e-7)
    return Result(cover=cover, proved_optimal=cover_weight(cover, w) <= lp_val + 1e-7,
                  ops=phases, lower_bound=lp_val,
                  extra={"bipartite": False, "lp_value": lp_val, "n_half": len(Vh)})


# ------------------------------------------------------------- branch & bound
def bnb_w(G: nx.Graph, w, deadline: Deadline | None = None, trace: Tracer | None = None) -> Result:
    """Weighted B&B. Reductions (each preserves some optimal cover):
       leaf v with neighbour u and w(v) >= w(u): take u;
       degree-2 v in a triangle {v,a,b} with w(v) >= max(w(a), w(b)): take a, b;
       if partial + w(N(v)) >= incumbent, v must be taken (Buss-style).
    Bound: partial + local-ratio dual of the residual graph."""
    deadline = deadline or Deadline(None)
    sys.setrecursionlimit(max(10000, 4 * G.number_of_nodes() + 100))
    W = {v: float(w[v]) for v in G}
    adj0 = {v: set(G[v]) for v in G if G.degree(v) > 0}
    g = greedy_order_weighted(adj0, W)
    best = {"set": set(g), "w": sum(W[v] for v in g)}
    stats = {"nodes": 0, "pruned": 0}
    if trace:
        trace("init", incumbent=sorted(best["set"]), value=best["w"], note="weighted greedy cover as the first incumbent")

    def remove(adj, v):
        for u in adj.pop(v):
            adj[u].discard(v)

    def dual(adj) -> float:
        r = {v: W[v] for v in adj}
        paid = 0.0
        for u in adj:
            for x in adj[u]:
                if u < x and r[u] > EPS and r[x] > EPS:
                    d = min(r[u], r[x])
                    r[u] -= d; r[x] -= d; paid += d
        return paid

    def solve(adj, partial: list, pw: float, parent: int = 0, branch: str = "root"):
        stats["nodes"] += 1
        me = stats["nodes"]
        if trace:
            trace("node", id=me, parent=parent, branch=branch, partial=list(partial), value=pw)
        if stats["nodes"] % 128 == 0:
            deadline.check()
        changed = True
        while changed:
            changed = False
            if pw >= best["w"] - 1e-9:
                stats["pruned"] += 1
                if trace:
                    trace("prune", id=me, reason="incumbent", value=pw, best=best["w"])
                return
            for v in list(adj):
                if v not in adj:
                    continue
                d = len(adj[v])
                if d == 0:
                    del adj[v]; changed = True
                elif d == 1:
                    (u,) = adj[v]
                    if W[v] >= W[u]:
                        partial.append(u); pw += W[u]; remove(adj, u); changed = True
                        if trace:
                            trace("reduce", id=me, rule="leaf", via=v, take=[u])
                elif d == 2:
                    a, b = adj[v]
                    if b in adj[a] and W[v] >= max(W[a], W[b]):
                        partial.extend((a, b)); pw += W[a] + W[b]
                        remove(adj, a); remove(adj, b); changed = True
                        if trace:
                            trace("reduce", id=me, rule="triangle", via=v, take=[a, b])
                if not changed and v in adj and adj[v] and pw + sum(W[u] for u in adj[v]) >= best["w"] - 1e-9:
                    partial.append(v); pw += W[v]; remove(adj, v); changed = True
                    if trace:
                        trace("reduce", id=me, rule="high-degree", via=v, take=[v])
                if changed:
                    break
        adj = {v: nb for v, nb in adj.items() if nb}
        if not adj:
            if pw < best["w"] - 1e-9:
                best["set"], best["w"] = set(partial), pw
                if trace:
                    trace("incumbent", id=me, cover=sorted(partial), value=pw)
            elif trace:
                trace("leaf", id=me, value=pw, best=best["w"])
            return
        lb = dual(adj)
        if pw + lb >= best["w"] - 1e-9:
            stats["pruned"] += 1
            if trace:
                trace("prune", id=me, reason="bound", value=pw, lb=lb, best=best["w"])
            return
        v = max(adj, key=lambda x: (len(adj[x]) / max(W[x], EPS), -x))
        if trace:
            trace("branch", id=me, v=v, degree=len(adj[v]), alive=sorted(adj), lb=lb, value=pw)
        a1 = {u: set(nb) for u, nb in adj.items()}
        remove(a1, v)
        solve(a1, partial + [v], pw + W[v], me, "take")
        a2 = {u: set(nb) for u, nb in adj.items()}
        nbrs = list(a2[v])
        for u in nbrs:
            remove(a2, u)
        a2.pop(v, None)
        solve(a2, partial + nbrs, pw + sum(W[u] for u in nbrs), me, "neighbours")

    solve({v: set(nb) for v, nb in adj0.items()}, [], 0.0)
    if trace:
        trace("done", cover=sorted(best["set"]), value=best["w"], nodes=stats["nodes"], pruned=stats["pruned"])
    return Result(cover=best["set"], proved_optimal=True, ops=stats["nodes"], extra=dict(stats))


# --------------------------------------------------------------- dispatcher
WEIGHTED = {
    "td_dp": lambda G, w, d, trace=None: _td_dp(G, d, weights=w, trace=trace),
    "bnb": bnb_w,
    "ilp": lambda G, w, d: _ilp(G, d, weights=w),
    "greedy": greedy_w,
    "matching": local_ratio_w,
    "lp_round": lambda G, w, d, trace=None: _lp_round(G, d, weights=w, trace=trace),
    "nt_flow": nt_flow_w,
}
TRACEABLE = ("greedy", "matching", "lp_round", "nt_flow", "bnb", "td_dp")  # ILP (HiGHS) is a black box


def is_unit(weights) -> bool:
    return weights is None or all(math.isclose(float(x), 1.0) for x in
                                  (weights.values() if isinstance(weights, dict) else weights))


def solve(name: str, G: nx.Graph, weights=None, deadline: Deadline | None = None,
          trace: Tracer | None = None) -> Result:
    """Run ``name`` on G (unit or weighted). ``trace`` records the run for the visualiser."""
    from . import PORTFOLIO
    d = deadline or Deadline(None)
    kw = {"trace": trace} if trace is not None and name in TRACEABLE else {}
    if is_unit(weights):
        return PORTFOLIO[name][0](G, d, **kw)
    return WEIGHTED[name](G, weights, d, **kw)
