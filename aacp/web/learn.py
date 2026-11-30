"""Learning tab backend: record races, collect practice races, retrain and evaluate.

State lives in ``AACP_STATE_DIR`` (default ``./.aacp-state``):
  races.jsonl       one record per complete race (see aacp.learning.make_record)
  settings.json     {"recording": bool, "active": "benchmark" | "retrained", "emphasis": float}
  evaluation.json   the last before/after evaluation
"""

from __future__ import annotations

import json
import random
import threading
import time
from pathlib import Path

import numpy as np

from .. import selection as S
from ..features import compute_features
from ..graphs import default_specs, make
from ..learning import (
    ALGS,
    RaceStore,
    _winner,
    build_selector,
    evaluate,
    finite,
    is_complete,
    make_record,
    summarise,
    weight_features,
)
from ..problems import Problem, ProblemError, reduce
from .live import RACE_ORDER, LiveModel, run_algorithms

KIND_MODES = {"vertex_cover": ["vertex_cover"], "all": ["vertex_cover", "independent_set", "clique"]}
WEIGHT_MODES = ("weighted", "mixed", "unit")


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return finite(float(o))
    if isinstance(o, np.integer):
        return int(o)
    return o


class LearningManager:
    def __init__(self, data: S.Data, live: LiveModel, state_dir: Path, max_nodes: int):
        self.data, self.live, self.max_nodes = data, live, max_nodes
        self.dir = Path(state_dir)
        self.store = RaceStore(self.dir / "races.jsonl")
        self.settings_path = self.dir / "settings.json"
        self.eval_path = self.dir / "evaluation.json"
        self.settings = {"recording": True, "active": "benchmark", "emphasis": 3.0}
        try:
            self.settings.update(json.loads(self.settings_path.read_text()))
        except (OSError, ValueError):
            pass
        try:
            self.evaluation = json.loads(self.eval_path.read_text())
        except (OSError, ValueError):
            self.evaluation = None
        self.retrained = None
        self.collect_job: dict | None = None
        self.train_job: dict | None = None
        self.lock = threading.Lock()
        if self.settings.get("active") == "retrained":  # rebuild what the user had switched on
            self._start_train(self.settings.get("emphasis", 3.0), evaluate_too=False, activate=True,
                              reason="restoring the retrained selector after a restart")

    # ------------------------------------------------------------ persistence
    def _save_settings(self):
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            self.settings_path.write_text(json.dumps(self.settings))
        except OSError:  # read-only deployments still work, settings just do not persist
            pass

    # -------------------------------------------------------------- recording
    def record_race(self, job: dict, r) -> None:
        """RaceManager hook: store a finished Studio race if it ran the full portfolio."""
        if not self.settings.get("recording", True):
            return
        if set(job["algorithms"]) != set(ALGS) or r.kernel.number_of_edges() == 0:
            return
        self._store(r, job["results"], job["budget"], "studio")

    def _store(self, r, results, budget, source) -> dict:
        feats = compute_features(r.kernel)
        feats.update(weight_features(r.kernel, r.kernel_weights))
        p = r.problem
        rec = make_record(kind=p.kind, weighted=p.weights is not None and len(set(p.weights)) > 1,
                          kernel=r.kernel, kernel_weights=r.kernel_weights, features=feats,
                          results=results, budget=budget, source=source)
        self.store.append(rec)
        return rec

    # ---------------------------------------------------------------- status
    def status(self) -> dict:
        recs = self.store.load()
        recent = []
        for rec in reversed(recs[-12:]):
            recent.append({"t": rec["t"], "kind": rec["kind"], "weighted": rec["weighted"], "source": rec["source"],
                           "n": rec["kernel_n"], "m": rec["kernel_m"], "complete": is_complete(rec),
                           "winner": _winner(rec, "certified") if is_complete(rec) else None})
        active = self.live.active
        return _clean({
            "settings": self.settings, "summary": summarise(recs), "recent": recent,
            "collect": self._public(self.collect_job), "train": self._public(self.train_job),
            "evaluation": self.evaluation,
            "active": {"name": active.name, "n_races": active.n_races, "n_weighted": active.n_weighted},
            "retrained": None if self.retrained is None else self.retrained.describe(),
            "state_dir": str(self.dir.resolve()),
        })

    @staticmethod
    def _public(job):
        return None if job is None else {k: v for k, v in job.items() if k != "cancel"}

    def set_settings(self, body: dict) -> dict:
        if "recording" in body:
            self.settings["recording"] = bool(body["recording"])
        self._save_settings()
        return self.status()

    # -------------------------------------------------------------- collector
    def collect(self, body: dict) -> dict:
        count = int(np.clip(int(body.get("count", 20)), 1, 100))
        wmode = body.get("weights", "weighted")
        kmode = body.get("kinds", "vertex_cover")
        if wmode not in WEIGHT_MODES or kmode not in KIND_MODES:
            raise ProblemError("unknown collection mode")
        budget = float(np.clip(float(body.get("budget", 2.0)), 0.5, 5.0))
        with self.lock:
            if self.collect_job and self.collect_job["status"] == "running":
                raise ProblemError("a collection is already running")
            job = {"status": "running", "done": 0, "count": count, "current": None, "last": None,
                   "started": time.time(), "weights": wmode, "kinds": kmode, "budget": budget,
                   "cancel": threading.Event()}
            self.collect_job = job
        threading.Thread(target=self._collect, args=(job,), daemon=True).start()
        return self.status()

    def _collect(self, job):
        rng = random.Random(int(time.time() * 1000) & 0xFFFFFFFF)
        specs = [s for s in default_specs(scale=1, seed=rng.randrange(1 << 30), n_range=(25, 80))
                 if s.family != "trap"]
        try:
            while job["done"] < job["count"] and not job["cancel"].is_set():
                spec = rng.choice(specs)
                G = make(spec)
                kind = rng.choice(KIND_MODES[job["kinds"]])
                weighted = job["weights"] == "weighted" or (job["weights"] == "mixed" and rng.random() < 0.5)
                n = G.number_of_nodes()
                body = {"kind": kind, "n": n, "edges": [list(e) for e in G.edges()],
                        "weights": [rng.randint(1, 10) for _ in range(n)] if weighted else None}
                job["current"] = f"{kind.replace('_', ' ')} on {spec.family}, n = {n}{', weighted' if weighted else ''}"
                try:
                    r = reduce(Problem.from_json(body, self.max_nodes))
                except ProblemError:
                    continue
                if r.kernel.number_of_edges() == 0:
                    continue
                rows = run_algorithms(r, RACE_ORDER, job["budget"], job["cancel"])
                if job["cancel"].is_set():
                    break
                rec = self._store(r, rows, job["budget"], "collector")
                job["done"] += 1
                job["last"] = {"kind": kind, "family": spec.family, "n": rec["kernel_n"], "m": rec["kernel_m"],
                               "weighted": rec["weighted"], "winner": _winner(rec, "certified")}
            job["status"] = "cancelled" if job["cancel"].is_set() else "done"
        except Exception as e:  # pragma: no cover
            job["status"], job["error"] = "error", f"{type(e).__name__}: {e}"
        job["current"] = None

    def cancel_collect(self) -> dict:
        if self.collect_job:
            self.collect_job["cancel"].set()
        return self.status()

    # -------------------------------------------------------------- retraining
    def retrain(self, body: dict) -> dict:
        emphasis = float(body.get("emphasis", self.settings.get("emphasis", 3.0)))
        if emphasis not in (1.0, 3.0, 10.0):
            raise ProblemError("emphasis must be 1, 3 or 10")
        complete = [r for r in self.store.load() if is_complete(r)]
        if not complete:
            raise ProblemError("no complete races recorded yet: race some problems or collect practice races first")
        self._start_train(emphasis, evaluate_too=True, activate=bool(body.get("activate", False)),
                          reason="retraining on your races")
        return self.status()

    def _start_train(self, emphasis, evaluate_too, activate, reason):
        with self.lock:
            if self.train_job and self.train_job["status"] == "running":
                raise ProblemError("retraining is already running")
            job = {"status": "running", "stage": "loading races", "progress": 0.0, "started": time.time(),
                   "emphasis": emphasis, "reason": reason}
            self.train_job = job
        threading.Thread(target=self._train, args=(job, emphasis, evaluate_too, activate), daemon=True).start()

    def _train(self, job, emphasis, evaluate_too, activate):
        def progress(stage, frac):
            job["stage"], job["progress"] = stage, frac
        try:
            recs = [r for r in self.store.load() if is_complete(r)]
            if evaluate_too:
                self.live.base.wait_ready()
                ev = evaluate(self.data, recs, self.live.base, emphasis, progress=progress)
                ev["finished"] = time.time()
                self.evaluation = _clean(ev)
                try:
                    self.dir.mkdir(parents=True, exist_ok=True)
                    self.eval_path.write_text(json.dumps(self.evaluation))
                except OSError:
                    pass
            progress("training the final model on all your races", 0.95)
            sel = build_selector(self.data, recs, emphasis, background=False, ehm_trees=120, n_jobs=2)
            self.retrained = sel
            self.settings["emphasis"] = emphasis
            if activate:
                self.live.set_active(sel)
                self.settings["active"] = "retrained"
            self._save_settings()
            job["status"], job["stage"], job["progress"] = "done", "done", 1.0
        except Exception as e:  # pragma: no cover
            job["status"], job["error"] = "error", f"{type(e).__name__}: {e}"
        job["finished"] = time.time()

    def activate(self, body: dict) -> dict:
        want = body.get("selector", "benchmark")
        if want == "retrained":
            if self.retrained is None:
                raise ProblemError("retrain first: there is no retrained selector yet")
            self.live.set_active(self.retrained)
        elif want == "benchmark":
            self.live.set_active(self.live.base)
        else:
            raise ProblemError("selector must be 'benchmark' or 'retrained'")
        self.settings["active"] = want
        self._save_settings()
        return self.status()

    def forget(self, body: dict) -> dict:
        for job in (self.collect_job,):
            if job and job["status"] == "running":
                job["cancel"].set()
        self.store.clear()
        self.retrained = None
        self.evaluation = None
        try:
            self.eval_path.unlink(missing_ok=True)
        except OSError:
            pass
        self.live.set_active(self.live.base)
        self.settings["active"] = "benchmark"
        self._save_settings()
        return self.status()

    def export(self) -> str:
        return self.store.text()
