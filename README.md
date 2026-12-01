# AACP — Adaptive Algorithm Selection via Learned Complexity Prediction

[![CI](https://github.com/The-Creative-Developer/Adaptive-Algorithm-Selection-via-Learned-Complexity-Prediction-AACP/actions/workflows/ci.yml/badge.svg)](https://github.com/The-Creative-Developer/Adaptive-Algorithm-Selection-via-Learned-Complexity-Prediction-AACP/actions/workflows/ci.yml)
![Python 3.10–3.13](https://img.shields.io/badge/python-3.10%E2%80%933.13-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
![Docker](https://img.shields.io/badge/docker-ready-2496ED)

Given a **problem instance** (not just a problem type), predict which algorithmic
strategy — exact DP, branch & bound, ILP, greedy, LP rounding, or a max-flow
method — will perform best on it, and explain *why* in terms of the
algorithms' theoretical bounds.

The case study is **Minimum Vertex Cover (MVC)**. It is NP-hard, and it can be
attacked with every paradigm in the DAA syllabus:

| algorithm  | paradigm                                    | unit | worst-case guarantee                 |
|------------|---------------------------------------------|------|--------------------------------------|
| `td_dp`    | DP over a tree decomposition                | III  | O(2^tw · tw · n), exact              |
| `bnb`      | backtracking + branch & bound + reductions  | IV   | O*(1.4656^k), exact                  |
| `greedy`   | max-degree greedy                           | IV   | ratio ≤ H(Δ) = O(log n)              |
| `matching` | maximal matching (Gavril)                   | IV   | ratio ≤ 2                            |
| `ilp`      | integer program (HiGHS branch & cut)        | VI   | exponential, exact                   |
| `lp_round` | LP relaxation + half-integral rounding      | VI   | ratio ≤ 2                            |
| `nt_flow`  | Dinic max-flow: König (bipartite) / Nemhauser–Trotter via bipartite double cover | V | exact on bipartite, else ≤ 2 |

Max-flow, the König construction, the tree-decomposition DP, B&B and greedy are
implemented from scratch. Only the ILP/LP solves call a library (SciPy's HiGHS).

📄 **Research write-up: [`REPORT.md`](REPORT.md)** (what we found and why it matters)
📊 Auto-generated numbers: [`reports/results.md`](reports/results.md), figures in [`reports/figures/`](reports/figures)

## Headline results (648 instances, 9 structural families, 5 s budget)

* **Worst-case bounds are poor predictors; structural "gap" parameters are good ones.**
  B&B search-tree size barely depends on *n* (ρ = 0.00) and only weakly on *k*
  (ρ = 0.37), but strongly on the *above-LP gap* k − LP\* (ρ = 0.64). ILP time
  tracks the integrality gap (ρ = 0.84), not *n* (ρ = 0.30). The tree-decomposition
  DP's state count grows as 2^(0.73·w).
* **The suggested hypothesis "greedy fails at high clustering" is refuted by the data.**
  Greedy is *best* at high clustering (mean ratio 1.008 when C > 0.6). It degrades on
  low-clustering, degree-homogeneous, assortative graphs. Its tight H(k) worst case
  (Johnson's trap, ratio 2.95 at k = 40) disappears after adding just 1–3% random edges.
* **When errors are asymmetric, training the selector on accuracy is the wrong
  objective.** In the "time-to-optimum" task, running greedy where it is suboptimal
  costs 50 s while the reverse mistake costs 1 ms. There, an accuracy-trained CART tree
  (77% accuracy) and random forest (86%) are *worse* than always running the single
  best solver. A regret-minimising decision tree (new here; still a single readable
  tree) closes 66% of the gap to the oracle, and a bagged version closes 99%. On the
  certified-optimum task the regret tree closes 80% (accuracy-trained CART: 53%).
* **Selection does not transfer to unseen graph families.** Under
  leave-one-family-out evaluation only the SATzilla-style runtime-regression model
  (EHM) still beats the single best solver.

## Interactive demo

```bash
aacp serve --open
```

This opens <http://localhost:8000> (install first: see [Quick start](#quick-start), or
use [Docker](#docker)). The demo has no extra dependencies and no build
step, and the fonts are bundled, so it works offline in a classroom. It has seven
sections:

| § | section | what it shows |
|---|---|---|
| 1 | **Problem studio** | Define your own problem and get a live recommendation (details below). |
| 2 | **Visualiser** | Step through a real run of any algorithm on your problem, with plain-language narration (details below). |
| 3 | **Learning** | Record your races, collect practice races, retrain the selector on them, and see an honest before/after evaluation (details below). |
| 4 | **Findings** | Interactive versions of the theory-vs-practice figures, with switchable x-axes and family filters. |
| 5 | **The selector** | The learned regret tree, with your problem's path traced through it, and gap-closed results for every selector. |
| 6 | **Greedy's trap** | A step-by-step animation of greedy falling into Johnson's construction, and how a little noise breaks the trap. |
| 7 | **Portfolio** | The textbook guarantee next to the measured performance for each algorithm. |

### Problem studio: custom problems, live analysis

**Defining the problem**
- **Problem type:** *vertex cover*, *maximum independent set* or *maximum clique*. The
  last two are solved by exact reduction to vertex cover: S is independent ⇔ V∖S is a
  cover, and K is a clique ⇔ V∖K covers the complement graph. They therefore use the
  whole portfolio (see `aacp/problems.py`).
- **Costs and values:** optional per-vertex weights. Every algorithm has a weighted
  version with the same guarantee (`aacp/algorithms/weighted.py`). Examples are
  weighted greedy, Bar-Yehuda–Even local ratio, weighted König min-cut and a weighted
  tree-decomposition DP.
- **Constraints:** mark any vertex *must choose* or *must not*. These are applied as
  exact pre-reductions that fix vertices and shrink the instance to a *kernel*.
  Contradictory constraints are detected and explained.
- **Input:** draw it in the graph editor (add / connect / erase tools, drag to move,
  undo/redo, keyboard shortcuts), generate it from 8 structural families, write it as
  text (`u v` edges, `name: 5 require` vertex lines), or open/save a `.json` file.
- **Scenarios:**
  - *network monitoring*
  - *security patch plan* (weighted, with constraints)
  - *exam timetable* (independent set)
  - *team builder* (weighted clique)

**Live analysis**, re-run on every edit:
- The reduction pipeline: your problem → vertex cover → constraints → kernel.
- **Three independent votes:**
  - the regret tree, with its rule and leaf purity;
  - an empirical-hardness runtime model, which predicts every algorithm's cost;
  - the most similar benchmark graphs.
- These are combined into a **consensus pick with a confidence score**.
- Feature percentiles against the benchmark, and out-of-distribution warnings when
  the model is extrapolating.

**Race, solution and history**
- **Streaming race:** results appear as each algorithm finishes. It can be cancelled,
  you choose which algorithms take part, and a pre-flight guard skips hopeless DP runs.
- **Verified solution:** checked against the *original* problem. It can be copied, or
  exported as a JSON report or CSV race table.
- **Run history:** shows how often the live pick actually won.

### Visualiser: watch an algorithm think

Pick an algorithm and step through it on the kernel of your Studio problem: play,
pause, step and scrub, or use <kbd>Space</kbd> and the arrow keys. A plain-language
narration explains every step. The "▶ watch" button on a race row jumps straight here.

| algorithm | what you see |
|---|---|
| `bnb` | the search tree growing: reductions, the branching vertex, prunes by the matching bound, new incumbents |
| `td_dp` | the tree decomposition, each bag's 2^\|bag\| table filled bottom-up, then the traceback |
| `nt_flow` | bipartite: the s → L → R → t network with each augmenting path, then König's minimum cut. Otherwise: the LP values from max-flow and the ½-kernel |
| `greedy` / `matching` / `lp_round` | the pick order, the matched edges or local-ratio payments, the 0 / ½ / 1 LP values and the rounding |

These are not animations of a re-implementation. The real algorithms record events
through an optional `Tracer`, and tests check that recording never changes a result.
ILP is shown as a black box because HiGHS, a compiled solver, cannot be traced. The
visualiser draws kernels of up to 80 vertices.

### Learning: retrain the selector on your races

The selector learned from 648 unit-cost benchmark graphs, so it is weakest on weighted
problems (REPORT.md §6.4). The Learning tab lets it learn from yours:

1. **Record.** Every Studio race that runs all seven algorithms is saved as a labelled
   example, on your machine only. Recording can be switched off, and races can be
   exported as `.jsonl` or forgotten.
2. **Collect.** *Collect practice races* generates random problems (weighted, mixed or
   unit costs; vertex cover only or all three kinds) and races them in the background.
3. **Retrain and evaluate.** The selector is retrained on the benchmark plus your races,
   which count 1×, 3× or 10× as much as a benchmark graph. Three vertex-cost features
   are added. Before you switch, it reports cross-validated results on races the model
   did not see, against the old selector, plus a check that nothing was lost on the
   original benchmark.
4. **Switch.** Choose which selector the Studio's live analysis uses. A "retrained"
   badge marks its picks.

On 60 weighted practice races, retraining at 3× removed every failed pick and closed
71–98% of the gap to the oracle, with no benchmark loss (REPORT.md §6.6). With a dozen
races it usually changes nothing, and the tab says so.

There is a *Notebook / Blueprint* theme switch in the top-right corner.

| | |
|---|---|
| ![Visualiser: branch & bound](docs/screenshots/visualiser.jpg) | ![Visualiser: max-flow, blueprint theme](docs/screenshots/visualiser-flow-blueprint.jpg) |
| ![Problem studio](docs/screenshots/studio.jpg) | ![Studio, blueprint theme](docs/screenshots/studio-blueprint.jpg) |
| ![Findings](docs/screenshots/findings.jpg) | ![Selector, blueprint theme](docs/screenshots/selector-blueprint.jpg) |

Demo tips: in **Generate**, *Geometric clusters* → `td_dp`, *Two-tier* → `nt_flow`,
and *Wide & clustered* → `ilp`; the *Team builder* scenario → `bnb`. Hit **Race** (or
<kbd>R</kbd>) each time to check the pick. Then try adding a *must choose* constraint and
watch the kernel shrink.

## Quick start

Python 3.10–3.13 on macOS, Linux or Windows:

```bash
git clone https://github.com/The-Creative-Developer/Adaptive-Algorithm-Selection-via-Learned-Complexity-Prediction-AACP.git
```

```bash
cd Adaptive-Algorithm-Selection-via-Learned-Complexity-Prediction-AACP
```

```bash
python3 -m venv .venv && source .venv/bin/activate
```

```bash
pip install -e .
```

```bash
aacp serve --open
```

`pip install -e .` installs the dependencies and the `aacp` command (`python -m aacp`
works too). Run the server from the repository root so it finds the benchmark data in
`data/`, or point it elsewhere with `--data` / `AACP_DATA`.

| command | what it does |
|---|---|
| `aacp serve [--open]` | the interactive demo |
| `aacp select --graph g.edgelist --task certified` | pick and run an algorithm for one graph, printing the decision path |
| `aacp benchmark --scale 2 --budget 5` | regenerate `data/` (about 13 min on 3 cores; `--scale 0.3` is a quick run) |
| `aacp analyze` | regenerate `reports/` (about 12 min, mostly cross-validation) |
| `python scripts/evaluate_studio.py` | regenerate the Problem Studio evaluation (REPORT.md §6.4) |
| `aacp --version` | print the version |

The committed `data/` is the exact run that `REPORT.md` describes. Wall-clock timings
are machine-dependent; the `ops` column gives machine-independent work counts (DP
states, search nodes, MIP nodes, flow phases).

## Docker

No Python setup needed:

```bash
docker build -t aacp .
```

```bash
docker run --rm -p 8000:8000 aacp
```

To keep recorded races and the retrained selector across container restarts, mount a
volume at the state directory:

```bash
docker run --rm -p 8000:8000 -v aacp-state:/app/.aacp-state aacp
```

Then open <http://localhost:8000>. The image runs as an unprivileged user, has a health
check on `/healthz`, and shuts down cleanly on `docker stop`.

## Deploy a public demo

The demo is a long-running server with background jobs and in-memory state, so it
needs a host that keeps a container running. Serverless platforms such as Vercel or
Netlify would need a different architecture.

| host | cost | notes |
|---|---|---|
| **A Linux VM** (recommended), e.g. Azure for Students | student credits; a small VM | Always on, fast, and recorded races persist. |
| Render | free plan | Works, but slow on 0.1 CPU, sleeps after 15 min idle, and races reset. |
| Hugging Face Spaces | Docker Spaces need a PRO subscription | Fast. A deploy workflow is included. |

### A virtual machine (Azure for Students)

1. **Create the VM.** In the Azure portal, choose *Create a virtual machine* and set:
   - **Image:** Ubuntu Server 24.04 LTS, x64.
   - **Region:** one your subscription allows. Student subscriptions can only deploy
     to a fixed list. To see it, run the command below in Cloud Shell, or look under
     *Policy → Assignments*. Other regions fail validation with
     `RequestDisallowedByAzure`.

     ```bash
     az policy assignment list --query "[].{policy:displayName, regions:parameters}" -o json
     ```
   - **Size:**
     - **B1s** (1 vCPU, 1 GiB) is enough. It costs almost nothing if it is marked
       *Free services eligible*.
     - A 2 vCPU / 4 GiB B-series size, such as B2als_v2, is faster but bills against
       your credits.
   - **Authentication:** SSH public key. Download the `.pem` file when offered.
   - **Inbound ports:** SSH (22) and HTTP (80).
   - **Networking:** tick *Delete public IP and NIC when VM is deleted*.
2. **Name it (optional).** Open the VM's public IP resource, go to *Configuration*, and
   set a *DNS name label*, e.g. `aacp`. Click **Save**. The demo then also answers at
   `http://aacp.<region>.cloudapp.azure.com/`.
3. **Set it up.** Connect from your computer:

   ```bash
   chmod 400 ~/Downloads/your-key.pem
   ```

   ```bash
   ssh -i ~/Downloads/your-key.pem azureuser@YOUR_PUBLIC_IP
   ```

   Then run this on the VM:

   ```bash
   git clone https://github.com/The-Creative-Developer/Adaptive-Algorithm-Selection-via-Learned-Complexity-Prediction-AACP.git aacp && cd aacp && ./scripts/vm_setup.sh
   ```

   `scripts/vm_setup.sh` adds swap on small VMs, installs Docker, builds the image,
   and starts the app on port 80. The container restarts with the VM and keeps races
   in the `aacp-state` volume. When the script prints `up`, open
   `http://YOUR_PUBLIC_IP/`. Use `http://`: there is no certificate.

   If the repository is private, `git clone` asks you to sign in. Use your GitHub
   username, with a personal access token as the password.
4. **Update after a merge:**

   ```bash
   cd ~/aacp && ./scripts/vm_update.sh
   ```

   This pulls `main` and builds the new image before replacing the running
   container, so the demo is down for only a few seconds. Recorded races are kept.

**Housekeeping.**
- **Lock down SSH.** Under *VM → Networking*, set the port 22 rule's source to
  *My IP address*. Keep port 80 open to everyone. If you get locked out, edit the
  rule again, or use *VM → Run command*.
- **Save credits.** On a paid size, click **Stop** in the portal when you are not
  using it, and wait for *Stopped (deallocated)*. The app comes back on its own when
  you start the VM, and a static public IP keeps its address.
- **If the browser can't connect** but `curl -s localhost/healthz` works on the VM,
  add an inbound rule for TCP port 80. To see what the app is doing:

  ```bash
  sudo docker logs aacp --tail 30
  ```

### Render

*New → Blueprint*, then pick this repository. `render.yaml` configures everything,
including the health check. The free plan works but is slow: under a minute to
start, about 2.5 minutes until the runtime model is ready, and about 9–11 minutes for
a retrain (REPORT.md §6.7). It sleeps after 15 minutes idle, and the next visit takes about a minute to
wake it. Recorded races reset whenever it restarts.

### Hugging Face Spaces (PRO)

Hugging Face now runs Docker Spaces only for PRO subscribers. Creating one on a free
account fails with `402 Payment Required`. With PRO, deploys are automatic:

1. Create a **Write** access token under Hugging Face *Settings → Access Tokens*.
2. In this repository, go to *Settings → Secrets and variables → Actions* and add:
   - a repository secret `HF_TOKEN` with the token;
   - a repository variable `HF_SPACE`, e.g. `your-username/aacp`.

   Repository-level is required: environment-level values are not visible to the
   workflow.
3. On the *Actions* tab, run **Deploy to Hugging Face Space**.

After that, every merge to `main` redeploys once CI passes. Without `HF_SPACE` the
workflow is skipped. To deploy from your own machine instead, run
`HF_TOKEN=hf_... python scripts/deploy_space.py your-username/aacp` (after
`pip install huggingface_hub`); `--dry-run` shows what would be uploaded. The script
uploads through the Hugging Face API, which accepts the fonts and images that a plain
`git push` to a Space rejects. Races reset when the Space restarts.

## Configuration

Command-line flags win over environment variables.

| variable | default | meaning |
|---|---|---|
| `AACP_HOST` | `127.0.0.1` (Docker: `0.0.0.0`) | bind address |
| `PORT` or `AACP_PORT` | `8000` | port; hosting platforms set `PORT` |
| `AACP_DATA` | `./data` | benchmark data the selector trains on at start-up |
| `AACP_MAX_NODES` | `300` | largest problem the API accepts |
| `AACP_MAX_RACES` | `2` | races allowed to run at once |
| `AACP_MAX_BUDGET` | `30` | cap on the per-algorithm race budget, in seconds |
| `AACP_STATE_DIR` | `./.aacp-state` | where recorded races, Learning settings and the last evaluation are kept |

`GET /healthz` reports the status, version, uptime, whether the runtime model has
finished training, the number of running races, and which selector is active. Responses carry a strict
Content-Security-Policy and related security headers.

## Development

```bash
pip install -r requirements-dev.txt && pip install -e .
```

```bash
pytest -q
```

```bash
ruff check .
```

CI (`.github/workflows/ci.yml`) runs the same lint and tests on Python 3.10–3.13
(Linux) and 3.12 (macOS), then builds the Docker image and checks that it becomes
healthy and stops cleanly. Release notes are in [`CHANGELOG.md`](CHANGELOG.md).

## Layout

```
aacp/
  algorithms/      portfolio (td_dp, bnb, lp [ilp, lp_round], greedy [greedy, matching], flow [Dinic, König, NT])
  graphs.py        instance families with controlled structure (incl. Johnson greedy trap, partial k-trees)
  features.py      structural + probing features (spectral gap, treewidth bound, LP half-integrality, ...)
  benchmark.py     runs the portfolio with cooperative deadlines -> data/{instances,runs}.csv
  selection.py     selection tasks, selectors (CART, RF, cost tree, cost forest, EHM), CV / LOFO evaluation
  costtree.py      regret-minimising decision tree and forest
  analysis.py      theory-vs-practice analysis, figures, reports/results.md
  selector.py      deployable selector with explanations
  learning.py      race records, weight features, retrainable selector, cross-validated evaluation
  problems.py      custom problems: vertex cover / independent set / clique, weights, constraints -> kernel
  algorithms/weighted.py  minimum-weight versions of all 7 algorithms + dispatcher
  web/             demo server (stdlib http.server), live.py (analysis + race manager),
                   learn.py (race recording, practice collector, retraining),
                   scenarios.py, static/ front end (vanilla JS/SVG, vendored fonts)
docs/screenshots/  demo screenshots
scripts/           evaluate_studio.py (REPORT.md §6.4), evaluate_learning.py (§6.6),
                   vm_setup.sh / vm_update.sh (Linux VM), deploy_space.py (Hugging Face Spaces),
                   bench_deployment.py (§6.7)
tests/             brute-force correctness, LP half-integrality, flow, trap tightness, cost tree
```

## License

[MIT](LICENSE). The bundled fonts (Fraunces, IBM Plex) are under the SIL Open Font
License; see [`aacp/web/static/fonts/OFL.txt`](aacp/web/static/fonts/OFL.txt).
