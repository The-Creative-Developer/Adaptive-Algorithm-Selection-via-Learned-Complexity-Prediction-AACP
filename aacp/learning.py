"""Learning from your races: turn Studio races into training data and retrain the selector.

REPORT.md §6.4 found that every live-selection miss was on a *weighted* problem,
because the benchmark only contains unit-cost graphs. This module closes the loop:

  1. Each complete race (all seven algorithms on one kernel) becomes a labelled
     example: the kernel's features plus every algorithm's time and result,
     from which per-goal costs are computed exactly as for the benchmark.
  2. ``WEIGHT_FEATURES`` describe the vertex costs (0 for unit-cost graphs), so a
     retrained model can *see* the difference that the structural features miss.
  3. ``Selector`` bundles the three voters (regret trees, empirical hardness
     model, nearest neighbours) and can be trained on any mix of benchmark rows
     and races, with an emphasis weight on the races.
  4. ``evaluate`` measures the retrained selector honestly: k-fold
     cross-validation over your races (each race is predicted by a model that
     never saw it), against the benchmark-only selector, by accuracy and regret,
     plus a check that the original benchmark did not get worse.
"""

from __future__ import annotations

import json
import math
import threading
import time
from collections import Counter
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
from scipy import stats
from sklearn.ensemble import RandomForestRegressor
from sklearn.model_selection import KFold

from . import selection as S
from .costtree import CostSensitiveTree
from .features import STRUCTURAL

TASKS = ("certified", "optimum", "budgeted")
ALGS = ["td_dp", "bnb", "ilp", "greedy", "matching", "lp_round", "nt_flow"]
WEIGHT_FEATURES = ["w_cv", "w_deg_corr", "w_max_ratio"]
LOG_FEATURES = {"n", "m", "avg_deg", "tw_ub", "degeneracy", "max_deg_ratio"}
PENALTY = 50.0          # PAR10 penalty of the benchmark (10 x its 5 s budget)
TAU = S.TAU             # 50 ms budget of the 'budgeted' goal
BUDGET_PENALTY = S.BUDGET_PENALTY


# ------------------------------------------------------------------ features
def weight_features(G: nx.Graph, weights) -> dict:
    """Describe vertex costs. All zero (ratio 1) for unit costs, as in the benchmark."""
    n = G.number_of_nodes()
    if weights is None or n == 0:
        return {"w_cv": 0.0, "w_deg_corr": 0.0, "w_max_ratio": 1.0}
    w = np.asarray([float(weights[v]) for v in range(n)])
    mean = w.mean()
    cv = float(w.std() / mean) if mean > 0 else 0.0
    deg = np.asarray([G.degree(v) for v in range(n)], dtype=float)
    corr = 0.0
    if cv > 1e-12 and deg.std() > 0:
        r = stats.spearmanr(w, deg)[0]
        corr = 0.0 if not np.isfinite(r) else float(r)
    return {"w_cv": cv, "w_deg_corr": corr, "w_max_ratio": float(w.max() / mean) if mean > 0 else 1.0}


# ------------------------------------------------------------- race -> costs
def record_costs(rec: dict) -> tuple[dict, dict]:
    """Per-goal costs and times (seconds) of one race, defined as for the benchmark.

    Returns ({task: {alg: cost} or None if the optimum is unknown}, {alg: seconds})."""
    R = rec["results"]
    times = {a: (R[a]["time_ms"] / 1000 if a in R else PENALTY) for a in ALGS}
    ok = {a: R[a] for a in ALGS if a in R and R[a]["status"] == "ok" and R[a].get("w") is not None}
    proved = [r["w"] for r in ok.values() if r.get("proved")]
    best = min(proved) if proved else None
    costs: dict = {}
    costs["certified"] = {a: (times[a] if a in ok and ok[a].get("proved") and ok[a]["w"] <= best + 1e-9 else PENALTY)
                          for a in ALGS}
    if best is None:  # optimum unknown: like the benchmark's 'best_known' rows, unusable for these goals
        costs["optimum"] = costs["budgeted"] = None
    else:
        costs["optimum"] = {a: (times[a] if a in ok and ok[a]["w"] <= best + 1e-9 else PENALTY) for a in ALGS}
        costs["budgeted"] = {a: ((ok[a]["w"] / best if best > 0 else 1.0) if a in ok and times[a] <= TAU
                                 else BUDGET_PENALTY) for a in ALGS}
    return costs, times


def make_record(*, kind: str, weighted: bool, kernel: nx.Graph, kernel_weights, features: dict,
                results: list[dict], budget: float, source: str) -> dict:
    """A storable race record (kernel graph included, so features can be recomputed later)."""
    res = {}
    for r in results:
        res[r["algorithm"]] = {"status": r["status"], "time_ms": round(float(r["time_ms"]), 4),
                               "w": r.get("kernel_cover_weight"), "proved": bool(r.get("proved", False))}
    clean = {k: (float(v) if isinstance(v, (int, float, np.integer, np.floating)) else v)
             for k, v in features.items()}
    return {"id": f"{int(time.time() * 1000):x}{np.random.randint(1 << 16):04x}", "t": time.time(),
            "source": source, "kind": kind, "weighted": bool(weighted), "budget": budget,
            "kernel_n": kernel.number_of_nodes(), "kernel_m": kernel.number_of_edges(),
            "features": clean, "results": res,
            "kernel": {"edges": [[int(a), int(b)] for a, b in kernel.edges()],
                       "weights": None if kernel_weights is None else [float(x) for x in kernel_weights]}}


def is_complete(rec: dict) -> bool:
    return all(a in rec["results"] for a in ALGS) and rec.get("kernel_m", 0) > 0


# ------------------------------------------------------------- training data
def benchmark_table(data: S.Data, cols: list[str]):
    """Benchmark rows in the common layout. Weight features are 0 (unit costs)."""
    inst = data.inst
    X = pd.DataFrame(index=inst.index)
    for c in cols:
        X[c] = inst[c].astype(float) if c in inst.columns else (1.0 if c == "w_max_ratio" else 0.0)
    X = X.fillna(0.0)
    costs = {t: data.cost[t] for t in TASKS}
    meta = pd.DataFrame({"family": inst["family"], "n": inst["n"], "m": inst["m"],
                         "weighted": False, "source": "benchmark"}, index=inst.index)
    return X, costs, data.times.copy(), meta


def records_table(records: list[dict], cols: list[str]):
    recs = [r for r in records if is_complete(r)]
    idx = [f"race-{r['id']}" for r in recs]
    X = pd.DataFrame([[float(r["features"].get(c, 1.0 if c == "w_max_ratio" else 0.0)) for c in cols]
                      for r in recs], index=idx, columns=cols).fillna(0.0)
    costs = {t: {} for t in TASKS}
    times = {}
    for i, r in zip(idx, recs, strict=True):
        c, tm = record_costs(r)
        times[i] = tm
        for t in TASKS:
            if c[t] is not None:
                costs[t][i] = c[t]
    C = {t: pd.DataFrame.from_dict(costs[t], orient="index")[ALGS] if costs[t] else
         pd.DataFrame(columns=ALGS, dtype=float) for t in TASKS}
    T = pd.DataFrame.from_dict(times, orient="index")[ALGS] if times else pd.DataFrame(columns=ALGS, dtype=float)
    meta = pd.DataFrame({"family": [f"your {r['kind'].replace('_', ' ')}" for r in recs],
                         "n": [r["kernel_n"] for r in recs], "m": [r["kernel_m"] for r in recs],
                         "weighted": [r["weighted"] for r in recs], "source": [r["source"] for r in recs]},
                        index=idx)
    return X, C, T, meta


def _xform(X: np.ndarray, cols: list[str]) -> np.ndarray:
    X = X.astype(float).copy()
    for j, c in enumerate(cols):
        if c in LOG_FEATURES:
            X[:, j] = np.log1p(np.maximum(X[:, j], 0))
    return X


def _penalty(task: str) -> float:
    return BUDGET_PENALTY if task == "budgeted" else PENALTY


def _labels(C: pd.DataFrame, T: pd.DataFrame, task: str) -> pd.Series:
    if C.empty:
        return pd.Series(dtype=object)
    return S.labels(C, T, _penalty(task))


# ------------------------------------------------------------------ selector
class Selector:
    """The three voters of the live analysis, trainable on benchmark rows plus races.

    With ``cols = STRUCTURAL`` and no races it reproduces the benchmark-only live
    selector exactly (same trees, same runtime model, same neighbour index)."""

    def __init__(self, X: pd.DataFrame, costs: dict, times: pd.DataFrame, meta: pd.DataFrame,
                 weight: pd.Series | None = None, *, name: str = "benchmark", n_races: int = 0,
                 n_weighted: int = 0, depth: int = 3, ehm_trees: int = 120, background: bool = True,
                 n_jobs: int = 1):
        self.name, self.n_races, self.n_weighted = name, n_races, n_weighted
        self.cols = list(X.columns)
        self.X, self.meta = X, meta
        self.weight = weight if weight is not None else pd.Series(1.0, index=X.index)
        self.costs, self.times = costs, times
        self.labels = {t: _labels(costs[t], times, t) for t in TASKS}
        self.trees = {}
        for t in TASKS:
            C = costs[t]
            Ct = S.train_costs(C, times).mul(self.weight.loc[C.index], axis=0)
            self.trees[t] = CostSensitiveTree(max_depth=depth, min_samples_leaf=5).fit(X.loc[C.index], Ct)
        self.leaf_stats = {}
        for t, tree in self.trees.items():
            leaves: dict[int, Counter] = {}
            for i in costs[t].index:
                leaf = tree.trace(X.loc[i, tree.feature_names_].to_numpy())["leaf"]
                leaves.setdefault(leaf, Counter())[self.labels[t][i]] += 1
            self.leaf_stats[t] = leaves
        Z = _xform(X.to_numpy(), self.cols)
        self.mu, self.sd = Z.mean(axis=0), Z.std(axis=0) + 1e-9
        self.Zs = (Z - self.mu) / self.sd
        self.lo, self.hi = X.min().to_dict(), X.max().to_dict()
        self.sorted_vals = {c: np.sort(X[c].to_numpy()) for c in self.cols}
        self.ehm: dict | None = None
        self.ehm_error: str | None = None
        self._ehm_args = (ehm_trees, n_jobs)
        if background:
            threading.Thread(target=self._train_ehm, daemon=True).start()
        else:
            self._train_ehm()

    @classmethod
    def from_benchmark(cls, data: S.Data, cols=None, **kw) -> Selector:
        X, C, T, meta = benchmark_table(data, list(cols or STRUCTURAL))
        return cls(X, C, T, meta, **kw)

    def _train_ehm(self):
        trees, n_jobs = self._ehm_args
        try:
            models = {}
            for t in TASKS:
                C = self.costs[t]
                X = self.X.loc[C.index]
                sw = self.weight.loc[C.index].to_numpy()
                models[t] = {}
                for a in C.columns:
                    y = C[a].replace(np.inf, 1e3)
                    y = np.log10(y.clip(lower=1e-5)) if t != "budgeted" else y
                    models[t][a] = RandomForestRegressor(
                        n_estimators=trees, min_samples_leaf=2, random_state=0, n_jobs=n_jobs
                    ).fit(X, y, sample_weight=None if np.allclose(sw, 1.0) else sw)
            self.ehm = models
        except Exception as e:  # pragma: no cover
            self.ehm_error = str(e)

    def wait_ready(self, timeout: float = 180.0) -> bool:
        t0 = time.time()
        while self.ehm is None and self.ehm_error is None and time.time() - t0 < timeout:
            time.sleep(0.05)
        return self.ehm is not None

    def predict(self, feats: dict, k: int = 7) -> dict:
        """Votes and consensus for each goal, from a feature dict (missing weight features = unit)."""
        x = np.array([float(feats.get(c, 1.0 if c == "w_max_ratio" else 0.0)) for c in self.cols])
        z = (_xform(x[None, :], self.cols)[0] - self.mu) / self.sd
        dist = np.sqrt(((self.Zs - z) ** 2).sum(axis=1))
        nn = np.argsort(dist)[:k]
        Xd = pd.DataFrame([x], columns=self.cols)
        out = {}
        for t in TASKS:
            tree = self.trees[t]
            tr = tree.trace(np.array([x[self.cols.index(c)] for c in tree.feature_names_]))
            leaf = self.leaf_stats[t].get(tr["leaf"], Counter())
            tr["purity"] = leaf.get(tr["choice"], 0) / (sum(leaf.values()) or 1)
            tr["leaf_winners"] = dict(leaf.most_common(4))
            neighbours = []
            for j in nn:
                name = self.X.index[j]
                lab = self.labels[t].get(name)
                neighbours.append({"instance": name, "family": self.meta.at[name, "family"],
                                   "n": int(self.meta.at[name, "n"]), "m": int(self.meta.at[name, "m"]),
                                   "winner": None if lab is None or lab == S.UNSOLVED else lab,
                                   "distance": float(dist[j])})
            votes_knn = Counter(nb["winner"] for nb in neighbours[:5] if nb["winner"])
            knn_choice = votes_knn.most_common(1)[0][0] if votes_knn else None
            ehm = None
            if self.ehm is not None:
                pred = {a: float(m.predict(Xd)[0]) for a, m in self.ehm[t].items()}
                if t != "budgeted":
                    pred = {a: 10 ** v for a, v in pred.items()}
                ehm = {"pred": pred, "choice": min(pred, key=pred.get)}
            votes = [{"source": "tree", "label": "Regret tree", "choice": tr["choice"]}]
            if ehm:
                votes.append({"source": "ehm", "label": "Runtime model", "choice": ehm["choice"]})
            if knn_choice:
                votes.append({"source": "knn", "label": "Similar graphs", "choice": knn_choice,
                              "support": votes_knn[knn_choice], "of": sum(votes_knn.values())})
            tally = Counter(v["choice"] for v in votes)
            top = max(tally.values())
            leaders = [a for a, c in tally.items() if c == top]
            choice = tr["choice"] if tr["choice"] in leaders else leaders[0]
            agreement = tally[choice] / len(votes)
            out[t] = {"tree": tr, "ehm": ehm, "neighbours": neighbours,
                      "consensus": {"choice": choice, "agreement": agreement, "votes": votes,
                                    "confidence": 0.65 * agreement + 0.35 * tr["purity"]}}
        return out

    def describe(self) -> dict:
        return {"name": self.name, "n_races": self.n_races, "n_weighted": self.n_weighted,
                "features": self.cols, "trees": {t: tr.export_text() for t, tr in self.trees.items()},
                "usage": {t: tr.feature_usage() for t, tr in self.trees.items()}}


def build_selector(data: S.Data, records: list[dict], emphasis: float = 3.0, *,
                   with_weight_features: bool = True, **kw) -> Selector:
    """Benchmark + race rows. Races count ``emphasis`` times in every cost sum."""
    cols = list(STRUCTURAL) + (WEIGHT_FEATURES if with_weight_features else [])
    Xb, Cb, Tb, Mb = benchmark_table(data, cols)
    Xr, Cr, Tr, Mr = records_table(records, cols)
    X = pd.concat([Xb, Xr]) if len(Xr) else Xb
    C = {t: pd.concat([Cb[t], Cr[t]]) if len(Cr[t]) else Cb[t] for t in TASKS}
    T = pd.concat([Tb, Tr]) if len(Tr) else Tb
    M = pd.concat([Mb, Mr]) if len(Mr) else Mb
    w = pd.Series(1.0, index=X.index)
    w.loc[Xr.index] = float(emphasis)
    n_races = len(Xr)
    return Selector(X, C, T, M, w, name="retrained" if n_races else "benchmark", n_races=n_races,
                    n_weighted=int(Mr["weighted"].sum()) if n_races else 0, **kw)


# ---------------------------------------------------------------- evaluation
def _score(rows: list[dict], key: str) -> dict:
    """Accuracy and mean cost of the choices stored under ``key``."""
    if not rows:
        return {"n": 0}
    acc = float(np.mean([r[key] == r["winner"] for r in rows]))
    cost = float(np.mean([r["costs"][r[key]] for r in rows]))
    return {"n": len(rows), "accuracy": acc, "mean_cost": cost,
            "failures": int(sum(r["costs"][r[key]] >= r["penalty"] - 1e-9 for r in rows))}


def evaluate(data: S.Data, records: list[dict], base: Selector, emphasis: float = 3.0,
             k: int = 5, seed: int = 0, progress=None) -> dict:
    """Cross-validated before/after comparison on the user's races (plus a benchmark check)."""
    recs = [r for r in records if is_complete(r)]
    if len(recs) < 6:
        return {"error": f"need at least 6 complete races to evaluate (have {len(recs)})", "n": len(recs)}
    k = min(k, len(recs))
    folds = list(KFold(k, shuffle=True, random_state=seed).split(recs))
    rows = {t: [] for t in TASKS}
    for fi, (tr_idx, te_idx) in enumerate(folds, 1):
        if progress:
            progress(f"cross-validation fold {fi} of {k}", fi / (k + 2))
        sel = build_selector(data, [recs[i] for i in tr_idx], emphasis, background=False, ehm_trees=60, n_jobs=2)
        for i in te_idx:
            r = recs[i]
            costs, times = record_costs(r)
            after, before = sel.predict(r["features"]), base.predict(r["features"])
            for t in TASKS:
                if costs[t] is None:
                    continue
                c = costs[t]
                lab = min(ALGS, key=lambda a: (c[a] + 1e-4 * times[a]))
                if c[lab] >= _penalty(t) - 1e-9:
                    continue  # nobody reached the goal: no choice matters
                rows[t].append({"winner": lab, "costs": c, "penalty": _penalty(t), "weighted": r["weighted"],
                                "before": before[t]["consensus"]["choice"], "after": after[t]["consensus"]["choice"],
                                "before_tree": before[t]["tree"]["choice"], "after_tree": after[t]["tree"]["choice"],
                                "sbs": "bnb"})
    result = {"n_races": len(recs), "k": k, "emphasis": emphasis, "tasks": {}}
    for t in TASKS:
        out = {}
        for subset, rs in (("all", rows[t]), ("weighted", [r for r in rows[t] if r["weighted"]]),
                           ("unweighted", [r for r in rows[t] if not r["weighted"]])):
            if not rs:
                out[subset] = {"n": 0}
                continue
            oracle = float(np.mean([r["costs"][r["winner"]] for r in rs]))
            sbs = _score(rs, "sbs")
            entry = {"n": len(rs), "oracle_cost": oracle, "always_bnb": sbs,
                     "before": _score(rs, "before"), "after": _score(rs, "after"),
                     "before_tree": _score(rs, "before_tree"), "after_tree": _score(rs, "after_tree")}
            for key in ("before", "after"):
                denom = sbs["mean_cost"] - oracle
                entry[key]["gap_closed"] = ((sbs["mean_cost"] - entry[key]["mean_cost"]) / denom
                                            if denom > 1e-9 else None)
            out[subset] = entry
        result["tasks"][t] = out
    if progress:
        progress("benchmark check", (k + 1) / (k + 2))
    result["benchmark_check"] = benchmark_check(data, recs, emphasis, seed)
    return result


def benchmark_check(data: S.Data, records: list[dict], emphasis: float, seed: int = 0) -> dict:
    """Does adding the races hurt the original benchmark? 5-fold CV of the regret tree
    ('certified'), trained without vs with the races, scored on held-out benchmark rows."""
    cols = list(STRUCTURAL) + WEIGHT_FEATURES
    Xb, Cb, Tb, _ = benchmark_table(data, cols)
    Xr, Cr, Tr, _ = records_table(records, cols)
    C, X = Cb["certified"], Xb.loc[Cb["certified"].index]
    out = {"without": [], "with": [], "sbs": [], "vbs": []}
    for tr_idx, te_idx in KFold(5, shuffle=True, random_state=seed).split(X):
        itr, ite = X.index[tr_idx], X.index[te_idx]
        sbs = C.loc[itr].mean().idxmin()
        for key, extra in (("without", False), ("with", True)):
            Xt, Ct, Tt = X.loc[itr], C.loc[itr], Tb.loc[itr]
            wt = pd.Series(1.0, index=itr)
            if extra and len(Xr):
                Xt = pd.concat([Xt, Xr.loc[Cr["certified"].index]])
                Ct = pd.concat([Ct, Cr["certified"]])
                Tt = pd.concat([Tt, Tr.loc[Cr["certified"].index]])
                wt = pd.concat([wt, pd.Series(float(emphasis), index=Cr["certified"].index)])
            tree = CostSensitiveTree(max_depth=3, min_samples_leaf=5).fit(
                Xt, S.train_costs(Ct, Tt).mul(wt, axis=0))
            pick = tree.predict(X.loc[ite])
            out[key].append(float(np.mean([C.at[i, a] for i, a in zip(ite, pick, strict=True)])))
        out["sbs"].append(float(C.loc[ite, sbs].mean()))
        out["vbs"].append(float(C.loc[ite].min(axis=1).mean()))
    m = {k: float(np.mean(v)) for k, v in out.items()}
    gap = lambda c: (m["sbs"] - c) / (m["sbs"] - m["vbs"]) if m["sbs"] > m["vbs"] else None
    return {"gap_closed_without": gap(m["without"]), "gap_closed_with": gap(m["with"]),
            "mean_cost_without": m["without"], "mean_cost_with": m["with"]}


# --------------------------------------------------------------------- store
class RaceStore:
    """Append-only JSON-lines store of race records (one file, thread-safe)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.lock = threading.Lock()

    def append(self, rec: dict) -> None:
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a") as f:
                f.write(json.dumps(rec, allow_nan=False) + "\n")

    def load(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        with self.lock, self.path.open() as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue  # a torn line from an interrupted write
        return out

    def clear(self) -> None:
        with self.lock:
            if self.path.exists():
                self.path.write_text("")

    def text(self) -> str:
        with self.lock:
            return self.path.read_text() if self.path.exists() else ""


def summarise(records: list[dict]) -> dict:
    comp = [r for r in records if is_complete(r)]
    return {"total": len(records), "complete": len(comp),
            "weighted": sum(r["weighted"] for r in comp),
            "by_kind": dict(Counter(r["kind"] for r in comp)),
            "by_source": dict(Counter(r["source"] for r in comp)),
            "certified_winners": dict(Counter(_winner(r, "certified") for r in comp))}


def _winner(rec: dict, task: str) -> str | None:
    c, t = record_costs(rec)
    if c[task] is None:
        return None
    a = min(ALGS, key=lambda x: c[task][x] + 1e-4 * t[x])
    return a if c[task][a] < _penalty(task) - 1e-9 else None


def finite(x):
    return None if x is None or (isinstance(x, float) and not math.isfinite(x)) else x
