# Changelog

All notable changes to this project. Versions follow [semantic versioning](https://semver.org).

## [Unreleased]

### Added
- **REPORT.md §6.7, Deployment:**
  - why the demo needs a container host;
  - packaging;
  - measured behaviour under 0.1, 1 and 2 CPU limits;
  - the hosting options tried (Render, Hugging Face Spaces, Azure VM);
  - the live Azure setup, caveats and security.

  §8 adds future work on read-only public deployments and faster cold starts, and §9
  adds the deploy and benchmark commands.
- **`scripts/bench_deployment.py`:** starts the image under a CPU and memory limit and
  times start-up, analysis, a race, practice races and a retrain, plus peak memory.
- **Linux VM deploy:** `scripts/vm_setup.sh` (swap on small VMs, Docker, build, run)
  and `scripts/vm_update.sh` (pull, build, swap the container with a few seconds of
  downtime, keep races in the `aacp-state` volume). README has step-by-step Azure for
  Students instructions, including the region-policy error and how to list the
  allowed regions.
- **Hugging Face Spaces deploy:**
  - `scripts/deploy_space.py` uploads the tracked files through the Hugging Face API,
    which handles binary files, and mirrors the repository. It adds the Spaces header
    to the Space's copy of the README only, and creates the Space if it doesn't exist.
  - The `.github/workflows/deploy-space.yml` workflow runs it after CI passes on
    `main`, or on demand. It is skipped until the `HF_SPACE` variable is set.
  - README *Deploy a public demo* now has step-by-step Spaces setup and measured
    start-up times for Spaces and Render.
- **REPORT.md §6.6:** a walkthrough of the Learning tab's five panels, engineering
  notes (one `Selector` class, which races are recorded, safe storage, background
  jobs), and Learning-evaluation threats to validity in §7.
- **`scripts/evaluate_learning.py`:** reproduces every §6.6 number from the committed
  practice races (`reports/learning_races.jsonl.gz`) into
  `reports/learning_eval.json`. `--collect N` races a fresh set.

### Changed
- **README *Deploy a public demo*:**
  - Recommends a VM.
  - Corrects the earlier claim that Hugging Face Spaces is free: Docker Spaces now
    need PRO, and free accounts get `402 Payment Required`.
  - Notes that the `HF_*` settings must be repository-level, not environment-level.

## [1.2.0] — 2026-11-30 — retrain on your races

### Added
- **Learning tab:** the selector can learn from the problems you race.
  - **Recording:** every Studio race of all seven algorithms is stored as a labelled
    example in `AACP_STATE_DIR` (default `.aacp-state/`). It can be switched off,
    exported as `.jsonl` (`GET /api/learning/export`) or forgotten.
  - **Practice races:** a background collector generates and races random problems
    (weighted, mixed or unit costs; one or all three problem kinds), with progress
    and cancel.
  - **Retraining:** benchmark plus races, with races weighted 1×, 3× or 10×, and three
    new vertex-cost features (`w_cv`, `w_deg_corr`, `w_max_ratio`).
  - **Honest evaluation:** before you switch, k-fold cross-validation on the races
    compares old and new selectors by accuracy, PAR10 cost, failed picks and gap
    closed (for all / weighted / unweighted races). A benchmark check confirms nothing
    was lost on the original data. Below 30 races the tab warns that results are noisy.
  - **Switching:** choose the active selector. The Studio marks retrained picks with a
    badge and stops discounting confidence on weighted problems once the selector has
    seen weighted races. The choice persists across restarts.
- **`aacp/learning.py`:** race records, label costs that match the benchmark's
  definitions, the retrainable `Selector` (it reproduces the previous live model
  exactly when there are no races), and the evaluation.
- **Endpoints:** `GET /api/learning` and `POST /api/learning/{settings,collect,
  collect/cancel,retrain,activate,forget}`. `/healthz` reports the active selector.
- **REPORT.md §6.6:** on 60 weighted practice races, retraining at 3× removed every
  failed pick (5 → 0 for "fastest optimum", 8 → 0 for "best in 50 ms") and closed
  71–98% of the gap to the oracle, with no loss on the benchmark. The gain comes from
  the runtime-model and similar-graphs votes, not the trees.
- **Tests** (`tests/test_learning.py`): weight features, label costs, the race store
  (including torn writes), selector equivalence and the full API flow. Tests now use a
  temporary state directory.

### Changed
- **Docker:** the image sets `AACP_STATE_DIR=/app/.aacp-state` and creates it, so a
  named volume (`-v aacp-state:/app/.aacp-state`) keeps races across restarts.
- **Tab numbering:** Learning is §3, and Findings, Selector, Trap and Portfolio are now
  §4–§7.

### Fixed
- **Visualiser:** a slow trace response for one algorithm could overwrite a newer one
  after a quick switch (for example, via a race row's "▶ watch" button). Only the
  latest request is now applied.

## [1.1.0] — 2026-11-30 — algorithm visualiser

### Added
- **Visualiser tab:** step through a real run of any traceable algorithm on the kernel
  of your Studio problem.
  - **Controls:** play, pause, step, scrub, speed and keyboard shortcuts.
  - **Narration:** every step is explained in plain language.
- **Panel for each algorithm:**
  - **branch & bound:** search tree with reductions, prunes and incumbents;
  - **tree-decomposition DP:** bag tree with 2^|bag| tables, then the traceback;
  - **König max-flow:** network with augmenting paths and the minimum cut;
  - **Nemhauser–Trotter:** LP values and the ½-kernel;
  - **greedy:** pick list;
  - **matching and local ratio:** matched edges and payments;
  - **LP rounding:** the 0 / ½ / 1 histogram.
- **"▶ watch" buttons** on finished race rows jump straight to the visualiser.
- **`Tracer` recorder** (`aacp/algorithms/common.py`) and **`POST /api/trace`**.
  Algorithms record events only when a tracer is passed, so the visualiser replays the
  real implementation rather than a re-implementation.
  - **Limits:** 80 kernel vertices and 3,000 events.
  - **ILP:** reported as a black box, since HiGHS cannot be traced.
- **Tests** (`tests/test_trace.py`):
  - recording never changes a result (unit and weighted, all six traceable algorithms);
  - traces account for the work (B&B nodes, DP tables, augmenting paths);
  - the event cap is safe;
  - edge cases of the endpoint.

## [1.0.0] — 2026-11-30 — production readiness

### Added
- **Continuous integration** (`.github/workflows/ci.yml`):
  - ruff lint;
  - the test suite on Python 3.10–3.13 (Linux) and 3.12 (macOS);
  - a Docker job that builds the image, waits for it to become healthy, and checks
    that it stops cleanly.
- **Docker image:** slim, non-root (UID 1000), with a `/healthz` health check and clean
  shutdown on SIGTERM.
- **Deployment:** a `render.yaml` blueprint and Hugging Face Spaces instructions.
- **`aacp` command line**, installed by `pip install -e .`, with `aacp --version`.
- **Configuration through environment variables:** `AACP_HOST`, `PORT`/`AACP_PORT`,
  `AACP_DATA`, `AACP_MAX_NODES`, `AACP_MAX_RACES`, `AACP_MAX_BUDGET`.
- **`GET /healthz`** reporting status, version, uptime, runtime-model readiness and
  running races; `HEAD` support for uptime monitors.
- **Security headers:** Content-Security-Policy, `X-Content-Type-Options`,
  `Referrer-Policy`.
- **Version** shown in the UI footer and in the `Server` header.
- **Licensing:** an MIT `LICENSE`, and `OFL.txt` for the bundled fonts.
- **Housekeeping:** `requirements-dev.txt` and this changelog.

### Changed
- `requirements.txt` now lists runtime dependencies only; test and lint tools moved to
  `requirements-dev.txt`.
- The version is single-sourced from `aacp/__init__.py`.
- A clear start-up error appears when the benchmark data cannot be found.

### Fixed
- Lint clean-ups:
  - unused variables;
  - an implicit exception chain in the edge-list parser;
  - `lru_cache` on server methods replaced by explicit caching;
  - explicit `zip(strict=...)`.

## [0.3.0] — Problem Studio

- Custom problems: vertex cover, maximum independent set and maximum clique, with
  vertex weights and must-choose / must-not constraints, solved by exact reduction.
- Weighted versions of all seven algorithms.
- Live analysis:
  - regret tree, runtime model and nearest-benchmark votes, combined into a consensus;
  - percentiles and out-of-distribution warnings.
- Streaming, cancellable races; verified solutions with exports; run history.
- `REPORT.md` §6, with an evaluation on 68 new problems (`scripts/evaluate_studio.py`).

## [0.2.0] — Interactive demo

- `aacp serve` web demo:
  - Playground;
  - theory-vs-practice charts;
  - selector tree;
  - greedy-trap animation;
  - portfolio cards.
- Notebook and blueprint themes; fonts bundled so the demo works offline.

## [0.1.0] — Research study

- Minimum vertex cover portfolio of seven algorithms across Units III–VI.
- 9 structurally controlled instance families and 25 instance features.
- A benchmark of 648 instances.
- Selectors: CART, random forest, EHM, and regret-minimising trees and forests.
- `REPORT.md` with the theory-vs-practice findings.
