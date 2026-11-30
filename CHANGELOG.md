# Changelog

All notable changes to this project. Versions follow [semantic versioning](https://semver.org).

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
