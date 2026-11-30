"""Does retraining the selector on weighted races help? (REPORT.md §6.6)

Evaluates the Learning tab's retraining on a set of recorded races, at each
emphasis (1x, 3x, 10x): 5-fold cross-validation over the races (before = the
benchmark-only selector, after = retrained on benchmark + the other races) and
the benchmark check. It also reports what the retrained selector learned: the
regret trees' feature usage, how many nearest neighbours of a held-out race are
races, and which algorithms win the races.

    python scripts/evaluate_learning.py                       # the committed 60 races
    python scripts/evaluate_learning.py --collect 60          # race 60 fresh ones first
    python scripts/evaluate_learning.py --races my.jsonl      # e.g. a Learning-tab export

The committed races (reports/learning_races.jsonl.gz) were collected with the
tab's practice collector: weighted costs, all three problem kinds, 2 s budget.
Given the same races the evaluation is deterministic; collecting new races is
not (wall-clock timings), so fresh numbers will differ somewhat.
"""
import argparse
import gzip
import json
import os
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from aacp import selection as S  # noqa: E402
from aacp.learning import (  # noqa: E402
    ALGS,
    WEIGHT_FEATURES,
    Selector,
    _winner,
    build_selector,
    evaluate,
    is_complete,
)

RACES = Path("reports/learning_races.jsonl.gz")
OUT = Path("reports/learning_eval.json")


def read_races(path: Path) -> list[dict]:
    opener = gzip.open if path.suffix == ".gz" else open
    out = []
    with opener(path, "rt") as f:
        for line in f:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return [r for r in out if is_complete(r)]


def collect(n: int, path: Path) -> list[dict]:
    os.environ["AACP_STATE_DIR"] = tempfile.mkdtemp(prefix="aacp-learn-")
    from aacp.web.server import App

    app = App(Path("data"))
    app.live.wait_ready()
    app.learning.collect({"count": n, "weights": "weighted", "kinds": "all", "budget": 2})
    t0 = time.time()
    while app.learning.collect_job["status"] == "running":
        time.sleep(1)
    recs = app.learning.store.load()
    print(f"collected {len(recs)} races in {time.time() - t0:.0f}s", flush=True)
    with gzip.open(path, "wt") as f:
        f.writelines(json.dumps(r) + "\n" for r in recs)
    return [r for r in recs if is_complete(r)]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--races", type=Path, default=RACES, help="races to evaluate (.jsonl or .jsonl.gz)")
    ap.add_argument("--collect", type=int, default=0, help="collect this many fresh races into --races first")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()

    data = S.load(Path("data"))
    recs = collect(args.collect, args.races) if args.collect else read_races(args.races)
    print(f"{len(recs)} complete races from {args.races}", flush=True)
    base = Selector.from_benchmark(data, background=False)

    kinds = Counter(r["kind"] for r in recs)
    wins = Counter(w for r in recs if (w := _winner(r, "certified")))
    C = data.cost["certified"]
    y = S.labels(C, data.times)
    pen = S.penalty_of("certified", data)
    solved = C.min(axis=1) < pen
    bench_wins = y[solved].value_counts(normalize=True)
    result = {
        "races": {"n": len(recs), "weighted": sum(r["weighted"] for r in recs), "by_kind": dict(kinds),
                  "budget_s": sorted({r["budget"] for r in recs})},
        "certified_winner_share": {
            "races": {a: round(wins[a] / max(1, sum(wins.values())), 3) for a in ALGS if wins[a]},
            "benchmark": {a: round(float(v), 3) for a, v in bench_wins.items()},
        },
        "emphasis": {},
    }

    for emph in (1.0, 3.0, 10.0):
        t0 = time.time()
        ev = evaluate(data, recs, base, emph)
        sel = build_selector(data, recs, emphasis=emph, background=False)
        usage = sel.describe()["usage"]
        # nearest neighbours of a held-out race: fit on 4/5 of the races, look at the other 1/5
        held = recs[::5]
        part = build_selector(data, [r for i, r in enumerate(recs) if i % 5], emphasis=emph,
                              background=False, ehm_trees=20)
        bench = set(data.inst.index)
        share = [sum(nb["instance"] not in bench for nb in part.predict(r["features"])["certified"]["neighbours"][:5]) / 5
                 for r in held]
        ev["retrained_on_all"] = {
            "tree_usage": usage,
            "weight_feature_share": {t: round(sum(v for f, v in u.items() if f in WEIGHT_FEATURES), 4)
                                     for t, u in usage.items()},
            "heldout_neighbours_that_are_races": round(sum(share) / len(share), 3),
        }
        result["emphasis"][str(emph)] = ev
        line = []
        for t in ("certified", "optimum", "budgeted"):
            a = ev["tasks"][t]["all"]
            if a.get("n"):
                line.append(f"{t}: acc {a['before']['accuracy']:.3f}->{a['after']['accuracy']:.3f} "
                            f"gap {a['before']['gap_closed']:.3f}->{a['after']['gap_closed']:.3f} "
                            f"fail {a['before']['failures']}->{a['after']['failures']}")
        bc = ev["benchmark_check"]
        print(f"emphasis {emph:g} ({time.time() - t0:.0f}s) | " + " | ".join(line)
              + f" | benchmark gap {bc['gap_closed_without']:.5f}->{bc['gap_closed_with']:.5f}"
              + f" | weight-feature share {ev['retrained_on_all']['weight_feature_share']}"
              + f" | neighbours that are races {ev['retrained_on_all']['heldout_neighbours_that_are_races']}",
              flush=True)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=1, default=float))
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
