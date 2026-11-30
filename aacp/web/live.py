"""Live analysis of custom problems + a cancellable, streaming algorithm race.

``LiveModel.analyze(problem_json)`` answers "which algorithm should solve this?"
with three independent opinions, each trained on the 648-graph benchmark:

  tree   the regret-minimising decision tree (interpretable path + leaf purity)
  ehm    an empirical hardness model: one random forest per algorithm that
         predicts its cost from structural features (SATzilla style)
  knn    the most similar benchmark graphs (z-scored feature space) and which
         algorithm actually won on them

and combines them into a consensus with a confidence score. Every prediction
is made on the *kernel*, i.e. the instance left after reductions, since that is
what the solvers really face.
"""

from __future__ import annotations

import threading
import time
import uuid

import numpy as np
from networkx.algorithms.approximation import treewidth_min_degree

from .. import selection as S
from ..algorithms import EXACT, Deadline, Timeout
from ..algorithms.common import Tracer
from ..algorithms.weighted import TRACEABLE, cover_weight, solve
from ..features import compute_features
from ..learning import Selector, weight_features
from ..problems import Problem, ProblemError, lift, reduce

DEMO_TASKS = ("certified", "optimum", "budgeted")
RACE_ORDER = ["greedy", "matching", "nt_flow", "lp_round", "bnb", "td_dp", "ilp"]
SHOW_PCT = ["n", "m", "density", "avg_deg", "clustering", "assortativity", "deg_cv",
            "tw_ub", "lap_gap", "degeneracy"]
DP_TW_GUARD = 32       # min-degree width above which td_dp cannot fit its 2^23 state budget
TRACE_MAX_NODES = 80   # the visualiser draws the kernel; beyond this it stops being readable
TRACE_MAX_EVENTS = 3000
TRACE_BUDGET_S = 8.0


def trace_problem(body: dict, max_nodes: int) -> dict:
    """Run one algorithm on the problem's kernel with a recorder, for the visualiser."""
    alg = body.get("algorithm")
    if alg == "ilp":
        raise ProblemError("ILP is solved by HiGHS, a compiled solver whose internal steps cannot be "
                           "recorded. Pick another algorithm to watch.")
    if alg not in TRACEABLE:
        raise ProblemError(f"unknown algorithm {alg!r}")
    p = Problem.from_json(body, max_nodes)
    r = reduce(p)
    K, w = r.kernel, r.kernel_weights
    if K.number_of_nodes() > TRACE_MAX_NODES:
        raise ProblemError(f"the kernel has {K.number_of_nodes()} vertices; the visualiser draws at most "
                           f"{TRACE_MAX_NODES}. Use a smaller graph or add constraints to shrink the kernel.")
    tr = Tracer(cap=TRACE_MAX_EVENTS)
    t0 = time.perf_counter()
    status, message, res = "ok", None, None
    try:
        res = solve(alg, K, w, Deadline(TRACE_BUDGET_S), trace=tr)
    except Timeout as e:
        status, message = "stopped", str(e)
    elapsed = 1000 * (time.perf_counter() - t0)
    out = {"algorithm": alg, "status": status, "message": message, "time_ms": elapsed,
           "events": tr.events, "truncated": tr.truncated, "max_events": TRACE_MAX_EVENTS,
           "reduction": r.summary(),
           "kernel": {"n": K.number_of_nodes(), "edges": [[int(a), int(b)] for a, b in K.edges()],
                      "to_orig": [int(v) for v in r.kernel_to_orig], "weights": w}}
    if res is not None:
        out["result"] = {"cover": sorted(int(v) for v in res.cover), "size": len(res.cover),
                         "weight": cover_weight(res.cover, w), "proved": bool(res.proved_optimal),
                         "lower_bound": res.lower_bound, "ops": res.ops}
    return out


class LiveModel:
    """Serves the live analysis from the *active* selector.

    ``base`` is the benchmark-only selector; a retrained one (see aacp.learning and
    the Learning tab) can be swapped in with ``set_active`` and back out again."""

    def __init__(self, data: S.Data, trees: dict | None = None):
        self.data = data
        self.base = Selector.from_benchmark(data)  # trains its runtime model in the background
        self.active = self.base

    @property
    def ehm(self):
        return self.active.ehm

    @property
    def ehm_error(self):
        return self.active.ehm_error

    def wait_ready(self, timeout=180.0) -> bool:
        return self.active.wait_ready(timeout)

    def set_active(self, selector: Selector) -> None:
        self.active = selector

    # ------------------------------------------------------------- analysis
    def analyze(self, body: dict, max_nodes: int) -> dict:
        t0 = time.perf_counter()
        sel = self.active
        p = Problem.from_json(body, max_nodes)
        r = reduce(p)
        out = {"reduction": r.summary(), "warnings": [],
               "selector": {"name": sel.name, "n_races": sel.n_races, "n_weighted": sel.n_weighted}}
        K = r.kernel
        varying = False
        if p.weights is not None:
            w = np.array(p.weights)
            out["weights"] = {"min": float(w.min()), "max": float(w.max()),
                              "cv": float(w.std() / w.mean())}
            varying = out["weights"]["cv"] > 1e-9
            if varying and not ("w_cv" in sel.cols and sel.n_weighted):
                out["warnings"].append("Vertex costs vary: the selector was trained on unit-cost graphs, "
                                       "so treat its pick as a structural estimate and let the race decide. "
                                       "Retrain it on weighted races in the Learning tab.")
        if K.number_of_edges() == 0:
            out.update(trivial=True, analysis_ms=1000 * (time.perf_counter() - t0),
                       consensus={"choice": None, "confidence": 1.0, "votes": [],
                                  "message": "Trivial: after reductions no edge is left to decide, "
                                             "so every algorithm answers instantly."})
            return out
        feats = compute_features(K)
        feats.update(weight_features(K, r.kernel_weights))
        out["features"] = feats
        out["percentiles"] = {c: float(np.searchsorted(sel.sorted_vals[c], feats[c], side="right")
                                       / len(sel.sorted_vals[c])) for c in SHOW_PCT}
        ood = [c for c in sel.cols if feats[c] < sel.lo[c] - 1e-9 or feats[c] > sel.hi[c] + 1e-9]
        out["ood"] = ood
        if ood:
            out["warnings"].append("Outside the training range on " + ", ".join(ood[:4]) +
                                   (" …" if len(ood) > 4 else "") + ": the model is extrapolating.")
        out["tasks"] = sel.predict(feats)
        for t in DEMO_TASKS:
            c = out["tasks"][t]["consensus"]
            if ood:
                c["confidence"] *= 0.75
            if varying and not ("w_cv" in sel.cols and sel.n_weighted):
                c["confidence"] *= 0.85
        out["ehm_ready"] = sel.ehm is not None
        out["analysis_ms"] = 1000 * (time.perf_counter() - t0)
        return out


# ------------------------------------------------------------------ racing
class CancellableDeadline(Deadline):
    def __init__(self, seconds, cancel: threading.Event):
        super().__init__(seconds)
        self.cancel = cancel

    def check(self):
        if self.cancel.is_set():
            raise Timeout("cancelled")
        super().check()


def run_algorithms(r, algorithms, budget: float, cancel: threading.Event, on_start=None, on_row=None) -> list[dict]:
    """Race ``algorithms`` one after another on the kernel of the reduced problem ``r``.
    Shared by Studio races and the practice-race collector, so both measure identically."""
    K, w = r.kernel, r.kernel_weights
    try:
        tw = treewidth_min_degree(K)[0] if K.number_of_edges() else 0
    except Exception:  # pragma: no cover
        tw = 0
    rows = []
    for a in algorithms:
        if cancel.is_set():
            break
        if on_start:
            on_start(a)
        row = {"algorithm": a, "exact": a in EXACT}
        if a == "td_dp" and tw > DP_TW_GUARD:
            row.update(status="skipped", time_ms=0.0,
                       reason=f"treewidth bound {tw} > {DP_TW_GUARD}: the 2^tw table cannot fit its budget")
        else:
            t0 = time.perf_counter()
            try:
                res = solve(a, K, w, CancellableDeadline(budget, cancel))
                status = "ok"
            except Timeout as e:
                res, status = None, ("cancelled" if "cancel" in str(e) else "timeout")
            except Exception as e:  # pragma: no cover
                res, status = None, "error"
                row["reason"] = f"{type(e).__name__}: {e}"
            t = time.perf_counter() - t0
            if status == "ok" and t > budget * 1.05:
                status = "timeout"  # overran inside a non-interruptible library call
            row.update(status=status, time_ms=1000 * t)
            if res is not None and status == "ok":
                L = lift(r, res.cover)
                row.update(L, proved=bool(res.proved_optimal), ops=res.ops,
                           kernel_cover_weight=cover_weight(res.cover, w))
        rows.append(row)
        if on_row:
            on_row(row)
    return rows


class RaceManager:
    TTL = 900

    def __init__(self, max_nodes: int, max_running: int = 2, max_budget: float = 30.0, on_complete=None):
        self.on_complete = on_complete  # called as on_complete(job, reduced) after a finished race
        self.max_nodes = max_nodes
        self.max_running = max_running
        self.max_budget = max_budget
        self.jobs: dict[str, dict] = {}
        self.lock = threading.Lock()

    def start(self, body: dict) -> dict:
        p = Problem.from_json(body, self.max_nodes)
        r = reduce(p)
        algs = [a for a in RACE_ORDER if a in set(body.get("algorithms") or RACE_ORDER)]
        if not algs:
            raise ProblemError("select at least one algorithm to race")
        budget = float(np.clip(float(body.get("budget", 3.0)), 0.1, self.max_budget))
        with self.lock:
            now = time.time()
            for k in [k for k, j in self.jobs.items() if now - j["created"] > self.TTL]:
                del self.jobs[k]
            running = sum(1 for j in self.jobs.values() if j["status"] == "running")
            if running >= self.max_running:
                raise ProblemError(f"{running} races are already running (the limit): "
                                   "wait for one to finish or cancel it")
            jid = uuid.uuid4().hex[:12]
            job = {"id": jid, "status": "running", "created": now, "results": [], "current": None,
                   "algorithms": algs, "budget": budget, "cancel": threading.Event(),
                   "reduction": r.summary(), "best": None}
            self.jobs[jid] = job
        threading.Thread(target=self._run, args=(job, r), daemon=True).start()
        return self.public(job)

    def _run(self, job, r):
        def on_start(a):
            job["current"] = a
        run_algorithms(r, job["algorithms"], job["budget"], job["cancel"],
                       on_start=on_start, on_row=job["results"].append)
        job["current"] = None
        ok = [x for x in job["results"] if x.get("status") == "ok" and x.get("feasible")]
        if ok:
            b = min(ok, key=lambda x: (x["cover_weight"], x["time_ms"]))
            proved = [x for x in ok if x.get("proved")]
            job["best"] = {"algorithm": b["algorithm"], "objective": b["objective"],
                           "cover_weight": b["cover_weight"], "solution": b["solution"],
                           "size": b["size"], "certified": bool(proved) and
                           min(x["cover_weight"] for x in proved) <= b["cover_weight"] + 1e-9}
        job["status"] = "cancelled" if job["cancel"].is_set() else "done"
        if self.on_complete and job["status"] == "done":
            try:
                self.on_complete(job, r)
            except Exception as e:  # pragma: no cover - recording must never break a race
                job["record_error"] = str(e)

    def get(self, jid: str) -> dict:
        job = self.jobs.get(jid)
        if job is None:
            raise ProblemError("unknown or expired race")
        return self.public(job)

    def cancel(self, jid: str) -> dict:
        job = self.jobs.get(jid)
        if job is None:
            raise ProblemError("unknown or expired race")
        job["cancel"].set()
        return self.public(job)

    @staticmethod
    def public(job) -> dict:
        return {k: v for k, v in job.items() if k != "cancel"}
