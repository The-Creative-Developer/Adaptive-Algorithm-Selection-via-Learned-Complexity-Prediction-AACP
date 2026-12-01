# Adaptive Algorithm Selection via Learned Complexity Prediction
### An empirical study of worst-case bounds vs. instance structure for Minimum Vertex Cover

*DAA course project. All numbers below come from the committed run in `data/`
(648 instances × 7 algorithms). The full auto-generated tables are in
[`reports/results.md`](reports/results.md).*

---

## Abstract

Textbook analysis ranks algorithms by their worst-case bounds. In practice, which
algorithm is best depends on the *instance*. We study this gap for Minimum Vertex
Cover (MVC) using a seven-algorithm portfolio: tree-decomposition DP, branch & bound,
ILP, greedy, maximal matching, LP rounding, and a max-flow (König / Nemhauser–Trotter)
method. We run it on 648 graphs from nine families, each family built to vary one
structural property (density, degree heterogeneity, clustering, treewidth,
bipartiteness, community structure, and an adversarial greedy gadget).

We find three things:

1. **Effort tracks structural "gap" parameters, not the parameters in the textbook
   bounds.** B&B effort follows the above-LP gap *k* − LP\* (Spearman ρ = 0.64), not
   *n* (ρ = 0.00) and only weakly *k* (ρ = 0.37). ILP time follows the integrality gap
   (ρ = 0.84), not *n* (ρ = 0.30).
2. **Greedy fails in the opposite regime from the one commonly assumed.** Greedy is
   *most* reliable at high clustering. It fails on degree-homogeneous, assortative
   graphs. Its tight logarithmic worst case is extremely fragile: 1–3% random edges
   remove it entirely.
3. **The selector's training objective matters more than its model class.** A single
   depth-4 decision tree trained to minimise regret instead of misclassification
   closes 80% of the gap between the single best solver and the per-instance oracle.
   When misclassification costs are asymmetric, accuracy-trained trees do *worse* than
   no selection at all. Learned selectors, however, do not transfer reliably to graph
   families absent from training.

We also turn the selector into a tool (§6). A **Problem Studio** accepts custom problems:
vertex cover, maximum independent set or maximum clique, with vertex costs and
must-choose / must-not constraints. It solves them by exact reduction to weighted vertex
cover, and recommends an algorithm live from three votes: the regret tree, a runtime
model and the nearest benchmark graphs. On 68 fresh problems, the live consensus closes
99.96% of the gap to a per-problem oracle on the "prove optimal" goal, with no failed
picks. All of its errors occur on weighted problems, which the unit-cost training data
does not cover. Retraining on 60 weighted practice races (§6.6) removes every
failed pick and raises the gap closed on those races to 71–98%, with no loss on the
benchmark.

---

## 1. Problem and portfolio

MVC: given *G* = (*V*, *E*), find the smallest *C* ⊆ *V* that touches every edge. It is
NP-hard, and it can be solved or approximated with every paradigm in the syllabus.

| algorithm | paradigm (unit) | guarantee | implementation notes |
|---|---|---|---|
| `td_dp` | DP on a tree decomposition (III) | O(2^tw · tw · n), exact | min-fill decomposition; tables f_t(S) over bag subsets, vectorised bitmasks; state budget 2^23 |
| `bnb` | backtracking + B&B (IV) | O*(1.4656^k), exact | branch v / N(v); degree-0/1/triangle and Buss rules; maximal-matching lower bound; greedy incumbent |
| `ilp` | integer programming (VI) | exponential, exact | HiGHS branch & cut via `scipy.optimize.milp` |
| `greedy` | greedy (IV) | ratio ≤ H(Δ) | repeatedly take a max-degree vertex |
| `matching` | greedy matching (IV) | ratio ≤ 2 | Gavril: both endpoints of a maximal matching |
| `lp_round` | LP relaxation (VI) | ratio ≤ 2 | dual simplex → half-integral vertex; round x ≥ ½ |
| `nt_flow` | max-flow (V) | exact if bipartite, else ≤ 2 | own Dinic; König cover from the min cut; otherwise the LP optimum via König on the bipartite double cover (Nemhauser–Trotter), keep V₁, greedy on the ½-kernel |

`nt_flow` connects Units V and VI. The VC LP relaxation equals half the minimum
vertex cover of the bipartite double cover, so the LP is solved *combinatorially* by
max-flow, without a simplex solver.

All algorithms are checked against brute force on random small graphs (`tests/`).
In the benchmark, every returned cover is verified, and all exact solvers that finish
must agree on OPT (enforced by an assertion).

## 2. Instances and features

**Nine families, each varying one knob.** All graphs have n ∈ [30, 200] and are
randomly relabelled, so that index-based tie-breaking cannot exploit construction order.

| family | knob | median n / m | median clustering | median tw bound |
|---|---|---|---|---|
| `er` Erdős–Rényi | density p ∈ [0.03, 0.6] | 111 / 586 | 0.14 | 50.5 |
| `ba` Barabási–Albert | power-law degree tail | 120 / 277 | 0.12 | 18 |
| `ws` Watts–Strogatz | clustering via rewiring β | 116 / 264 | 0.31 | 18 |
| `plc` Holme–Kim | clustering at fixed power-law degrees | 121 / 299 | 0.37 | 13.5 |
| `rgg` random geometric | spatial locality | 95 / 404 | 0.64 | 13 |
| `ktree` partial k-trees | treewidth ≤ k ∈ {2, …, 14} | 112 / 483 | 0.71 | 7 |
| `bipartite` | König applies | 100 / 289 | 0 | 23.5 |
| `sbm` stochastic block model | communities ("network segments") | 96 / 509 | 0.24 | 32 |
| `trap` Johnson gadget | adversarial for greedy, plus noise | 67 / 350 | 0 | 20 |

**Features** (`aacp/features.py`):
- 21 *structural* features: size, density, degree CV / skew / max-ratio, clustering,
  transitivity, assortativity, components, degeneracy, a min-degree treewidth bound,
  the normalised-Laplacian spectral gap λ₂ (`lap_gap`), a spectral bipartiteness
  measure 2 − λ_max, the adjacency λ₁ ratio, and a bipartite flag.
- 4 *probing* features (SATzilla-style: run a cheap polynomial algorithm and record
  what it saw): LP\*/n, the half-integral and integral fractions of the NT solution,
  and the `sandwich_gap` = greedy cover / max(maximal matching, ⌈LP\*⌉).

Median feature cost is 14.5 ms (structural) plus 3.0 ms (probing).

## 3. Setup

- Budget: 5 s per (instance, algorithm). The deadlines are cooperative, the DP also
  has a state budget, and HiGHS uses its own time limit. Runs under 50 ms are repeated
  3× and the minimum is kept. Three parallel workers were used.
- OPT is known for 628/648 instances: 613 from the portfolio and 15 from a 60 s ILP
  reference run. The remaining 20 (dense ER/SBM) have only a best-known value. They
  are excluded from every metric that needs OPT.
- **Selection tasks.**
  - `certified`: PAR10 time until an optimum is *proved*.
  - `optimum`: PAR10 time until the cover *is* optimal, proved or not, so a lucky
    heuristic wins.
  - `budgeted`: |C|/OPT achieved within 50 ms (penalty 3).
  - `approx`: |C|/OPT among the four polynomial algorithms.
- **Selectors.**
  - CART tree (depth 4) and random forest trained on the oracle label.
  - **Regret-minimising tree** (`aacp/costtree.py`): each split minimises the total
    cost of the chosen algorithm, and each leaf runs the cheapest algorithm for its
    region.
  - A bagged forest of such trees.
  - An empirical hardness model (EHM): one random-forest regressor of log-cost per
    algorithm; run the argmin (SATzilla-style).
- **Metrics.**
  - SBS = single best solver, chosen on the training folds.
  - VBS = per-instance oracle.
  - Gap closed = (SBS − AS)/(SBS − VBS).
  - Two protocols: stratified 5-fold CV, and leave-one-family-out (LOFO).

## 4. Theory vs. practice

### 4.1 Tree-decomposition DP: the exponent is in tw, but the constant hides it
*Figure: `reports/figures/A_td_dp_width.png`*

- **State count.** It grows as 2^(0.73·w) (R² = 0.89), not 2^w. Only a few bags reach
  the maximum width; the rest are smaller. The O(2^tw · n) bound is a sum dominated by
  its largest terms.
- **Wall time.** It grows much more slowly at small width: slope 0.32 per unit of w
  overall, 0.55 for w ≥ 8. Time correlates better with *m* (ρ = 0.84) than with *w*
  (ρ = 0.63). Below w ≈ 8, the *polynomial* cost of building the min-fill
  decomposition dominates, and the exponential term only takes over later. Big-O
  hides exactly this cross-over.
- **Cliff.** Every instance with heuristic treewidth ≤ 19 was solved. Failures start at
  tw = 20 (median failing tw = 37). This cliff is the 2^w term meeting our 2^23 state
  budget, i.e. memory. It is the bound itself, made visible.
- **The cheap min-degree treewidth feature is a faithful proxy** for the min-fill
  width the DP actually uses (ρ = 0.99).
- **Cheeger link.** The normalised-Laplacian spectral gap correlates with treewidth/n
  (ρ = 0.63). Below λ₂ = 0.154 the DP succeeds 79% of the time; above it, 50%.
  Expanders (large λ₂) have linear treewidth, and Cheeger's inequality ties a small λ₂
  to sparse cuts, i.e. small separators. This is why the learned selector's **root
  split is on λ₂** (§5.3), even though the DP's bound is stated in tw.

### 4.2 Branch & bound: the worst-case parameter is the wrong parameter
*Figure: `reports/figures/B_bnb_nodes.png`*

- **Worst case vs. observed.** The worst case is 1.4656^k nodes. Fitting log-nodes
  against *k* gives an empirical base of 1.05 per unit of k, and with R² = 0.21 *k*
  explains little.
- **Correlates of search-tree size.**

  | variable | Spearman ρ with #nodes |
  |---|---|
  | n | **0.00** |
  | density | 0.12 |
  | k (cover size, the FPT parameter) | 0.37 |
  | **k − LP\*** (above-LP gap) | **0.64** |

  This matches the parameterized-complexity literature: VC parameterised *above the
  LP bound* is FPT (Lokshtanov et al.), so the gap above LP, not k, measures how much
  combinatorial search is really needed.
- **Reductions do most of the work.** 47% of solved instances never branch: reductions
  plus the matching bound settle them at the root.
- **A testable prediction.** On the `trap` family k − LP\* = 0 (bipartite, so LP is
  integral), yet B&B still explores up to about 10³ nodes. Our bound is the *maximal*
  matching, which is weaker than LP, and the greedy incumbent is bad by construction
  there. Using the LP (or `nt_flow`) bound at each node should collapse these trees.
  The data points to the specific engineering fix.

### 4.3 ILP: hardness is the integrality gap
*Figure: `reports/figures/C_ilp_gap.png`*

- ILP time correlates with OPT − LP\* (ρ = 0.84), much less with *n* (ρ = 0.30), and
  not with density (ρ = 0.06).
- 94% of the ILPs HiGHS solves close at the root node. Solved instances average an
  integrality gap of 6.6, timeouts 41.9. (For the 20 timeouts without a proven OPT,
  this gap is an upper bound.)
- ILP is the exact solver of choice exactly when the LP is tight. This is also why
  `lp_ratio` and `sandwich_gap` are useful probing features.

### 4.4 Greedy: the clustering hypothesis is refuted, and the worst case is fragile
*Figure: `reports/figures/D_greedy.png`*

Our starting hypothesis was that greedy "degrades when clustering exceeds X". The
data says the opposite. On non-trap instances:

| clustering | mean ratio | P(greedy suboptimal) |
|---|---|---|
| ≤ 0.05 | 1.041 | 0.56 |
| 0.05–0.2 | 1.036 | 0.86 |
| 0.2–0.4 | 1.032 | 0.77 |
| 0.4–0.6 | 1.029 | 0.67 |
| **> 0.6** | **1.008** | **0.27** |

The features that really drive greedy's error are degree heterogeneity and
assortativity:

| degree CV | P(subopt) | | assortativity | P(subopt) |
|---|---|---|---|---|
| ≤ 0.2 | 0.98 | | ≤ −0.3 | 0.09 |
| 0.2–0.4 | 0.92 | | −0.3 to −0.15 | 0.54 |
| 0.4–1.0 | ≈0.51 | | −0.15 to 0 | 0.91 |
| > 1.0 | 0.20 | | > 0 | ≈0.9 |

Spearman correlations with the ratio: assortativity +0.64, degree CV −0.60, clustering
−0.28. A depth-2 regression tree on the ratio splits on assortativity first.

**Why.** A vertex of degree > *k* must be in every cover of size *k* (Buss' rule).
In heterogeneous, disassortative graphs, hubs attach to low-degree vertices, so
"take the max-degree vertex" is usually a *forced* move, and greedy is near-optimal.
In high-clustering graphs, the cover is dominated by local cliques (a clique of size
*s* needs *s* − 1 vertices), and greedy's local choices are consistent with that.
Greedy fails when degrees are homogeneous: its decisions become tie-breaks, and an
early mistake cannot be undone. Johnson's trap is the extreme case. It is bipartite
(clustering 0), with degrees engineered so that greedy's preference is wrong at
every step.

**The worst case is real but fragile.**
- **Tightness.** On the exact trap, greedy's ratio follows the H(k) − 1 curve:
  1.50, 1.92, 2.13, 2.50, 2.72, 2.95 for k = 8 … 40. This is the largest ratio in the
  whole study.
- **Bound never violated.** Greedy never exceeds H(Δ); the largest observed ratio is
  0.69 × H(Δ).
- **Fragility.** Adding each possible L–R edge with probability 1% drops the ratio to
  1.00 for k ≥ 32. With 3% noise, the trap is gone for k ≥ 16. The trap depends on a
  knife-edge degree ordering (R_i has degree i, L-vertices ≤ i − 1), and random edges
  destroy it. This is a smoothed-analysis-style observation: the logarithmic worst
  case occupies a vanishing neighbourhood of instance space.

### 4.5 The 2-approximations: the bound is 2, the reality is structural
*Figure: `reports/figures/E_two_approx.png`*

- **`matching`** (mean 1.62, max 2.00, never optimal). Its ratio is 2|M|/τ.
  - On König graphs τ = ν, and a greedy maximal matching is nearly maximum, so the
    ratio approaches 2: 1.92 on `bipartite`, 2.00 on `trap`.
  - On dense graphs τ → n, and since 2|M| ≤ n the ratio approaches 1: 1.24 at
    density > 0.3.
  - The property that matters is König–Egerváry-ness, not density itself
    (ρ(ratio, density) = −0.02 across all families).
- **`lp_round`** (mean 1.25, max 1.95).
  - The ratio is driven by the half-integral fraction of the LP vertex (ρ = 0.83). The
    bound (|V₁| + |V_½|)/OPT becomes tight as V_½ grows.
  - It is exact on every bipartite instance: the incidence matrix is totally
    unimodular, so simplex returns an integral vertex.
  - In 36% of instances it certifies its own optimality via ⌈LP\*⌉.
- **`nt_flow`** (mean 1.017, max 1.10).
  - It was never worse than greedy, and strictly better on 19% of instances. It
    certifies optimality on 41%.
  - The NT theorem puts V₁ in some optimal cover, so greedy only ever acts on the
    smaller, harder ½-kernel.
  - Consequence: the `approx` task has **no selection problem**. The single best
    approximation (`nt_flow`) is within 0.01% of the oracle, so gap closed is
    undefined there.

## 5. Learned algorithm selection

### 5.1 Main results (gap closed; 1 = oracle, 0 = always run the SBS, < 0 = worse than the SBS)

| selector | certified CV | optimum CV | budgeted CV | certified LOFO | optimum LOFO | budgeted LOFO |
|---|---|---|---|---|---|---|
| CART tree, accuracy objective | 0.53 | −0.60 | −2.32 | −2.02 | −2.03 | −0.69 |
| random forest, accuracy objective | **1.00** | −0.13 | 0.36 | −1.28 | −2.42 | 0.41 |
| **regret-minimising tree** (depth 4) | 0.80 | 0.66 | 0.62 | −0.96 | −2.69 | −0.42 |
| regret-minimising forest | 0.93 | **0.99** | 0.64 | −0.03 | 0.04 | **0.81** |
| EHM (runtime regression, SATzilla) | 0.92 | 0.80 | **0.72** | **0.52** | 0.00 | 0.60 |

*All features. With structural features only, the CV numbers are: certified 0.52 /
0.93 / 0.80 / 0.93 / 0.80; optimum −1.80 / −1.13 / 0.33 / 0.93 / 0.66; budgeted
−2.41 / 0.25 / 0.56 / 0.62 / 0.73 (same row order as the table).*

**Absolute numbers, certified task (CV).**

| | PAR10 [s] | instances certified |
|---|---|---|
| SBS (always `bnb`) | 3.93 | 92.4% |
| oracle (VBS) | 2.78 | 94.6% |
| best selector (random forest, all features) | 2.78 | 94.6% |
| regret-minimising tree | 3.01 | 94.1% |

Charging feature computation to the selector adds only about 0.03 s per instance.

**Absolute numbers, optimum task (CV).** SBS 2.47 s, VBS 1.27 s, regret-minimising
forest 1.28 s.

### 5.2 Finding: accuracy is the wrong objective when errors are asymmetric

In the `optimum` task the two dominant labels are nearly balanced: greedy 244, bnb
242. Their errors are not.

- Running `bnb` where greedy would have sufficed costs about **1 ms**.
- Running `greedy` where it is suboptimal costs the **50 s** PAR10 penalty.

A classifier that maximises accuracy treats these two errors as equal. So the
accuracy-trained CART tree (77% label accuracy) and forest (86%) are both *worse than
never selecting at all* (gap −0.60 and −0.13). The regret-minimising tree has *lower*
accuracy (74%) but closes 66% of the gap, and its bagged version closes 99%.

The same pattern is even stronger in `budgeted`: CART reaches 73% accuracy and a
−2.32 gap.

The `certified` task is different. Its cost asymmetry is mild: picking the "wrong"
exact solver usually costs milliseconds, and the one catastrophic error, `nt_flow` on
a non-bipartite graph, is trivially separable by `is_bipartite`. There, accuracy-trained
models work too (forest 1.00, CART 0.53).

**Lesson:** an algorithm selector must be trained on the selection objective. The
regret-minimising tree does this while staying a single readable tree.

### 5.3 What the interpretable selector learned (certified task, depth 3, structural features)

```
lap_gap <= 0.154                        (poorly connected: small separators)
|  avg_deg <= 5.67
|  |  deg_skew <= -0.098 -> ilp      (n=5)
|  |  deg_skew >  -0.098 -> bnb      (n=145)    sparse: reductions + bounds win
|  avg_deg > 5.67
|  |  tw_ub <= 18.5   -> td_dp       (n=34)     O(2^tw n) pays off exactly here
|  |  tw_ub >  18.5   -> ilp         (n=44)     too wide for DP, LP still tight-ish
lap_gap > 0.154                         (expander-like)
|  clustering <= 0.0044
|  |  assortativity <= -0.332 -> bnb     (n=60)
|  |  assortativity >  -0.332 -> nt_flow (n=83) bipartite: König max-flow is exact
|  clustering > 0.0044 -> bnb         (n=277)
```

Every split corresponds to a theoretical statement:

- **Root split on λ₂.** A spectral proxy for treewidth, via Cheeger (§4.1).
- **DP leaf at tw ≤ 18.5.** This learned threshold sits just below the empirical DP
  cliff at tw = 20 (§4.1), and it is selected only where the graph is too dense for B&B.
- **Max-flow leaf.** Clustering ≈ 0 combined with non-extreme assortativity identifies
  the bipartite/trap instances, where König makes a Unit-V polynomial algorithm *exact*
  for an NP-hard problem.

In contrast, the accuracy-trained CART tree of the same depth predicts `bnb` in 7 of
its 8 leaves.

For the `budgeted` task, the regret-minimising tree's first split is clustering > 0.593,
and its large high-clustering, assortative leaf runs `greedy`. This independently
rediscovers the §4.4 finding that greedy is reliable at high clustering.

### 5.4 Finding: probing features are the most informative

`sandwich_gap` (greedy cover over the best cheap lower bound) has the highest
permutation importance in **every** task. Adding the four probing features (about 3 ms)
improves the optimum-task regret-minimising tree from 0.33 to 0.66 gap closed, and the
EHM from 0.66 to 0.80.

Running a cheap polynomial algorithm is the best predictor of how an expensive one
will behave. This is the "learned complexity prediction" in practice: the sandwich
between a 2-approximation's lower bound and greedy's upper bound directly measures
how much search remains.

### 5.5 Finding: selection does not generalise to unseen structure

Under leave-one-family-out, most selectors are worse than the SBS on the `certified`
and `optimum` tasks. The EHM is the exception on `certified` (0.52), and the cost
forest roughly matches the SBS. Selectors learn family-specific regions of feature
space. A held-out family (e.g. `trap` or `bipartite`) can sit in a region where the
training data recommends the wrong solver.

The `budgeted` task transfers better (cost forest 0.81, EHM 0.60). Whether an
algorithm finishes within 50 ms depends mostly on generic size features (*m*, *n*),
not on family-specific structure.

Practical implication: a deployed selector needs training data that covers the target
distribution, or a fallback to the SBS when an instance is out of distribution.

## 6. From study to tool: the Problem Studio

The selector is only useful if someone can hand it *their* problem. The interactive demo
(`python -m aacp serve`) therefore includes a **Problem Studio**. In it you define a
custom problem, by drawing, generating, writing text or loading JSON. The system then
reduces the problem, recommends an algorithm live with an explanation, races the
portfolio, and verifies the result. This section describes the design and evaluates the
live recommendation on problems that are not in the benchmark. A **Learning** tab then
feeds those races back into the selector, and §6.6 measures whether that helps. §6.7
describes how the tool is deployed as a public web service.

### 6.1 Custom problems by exact reduction (`aacp/problems.py`)

Three problem types are supported, each with optional vertex weights:

| problem | objective | reduction to (weighted) vertex cover |
|---|---|---|
| vertex cover | min w(C), every edge touched | none |
| maximum independent set | max w(S), no edge inside S | S independent ⇔ V∖S is a cover, so the best S is V minus a minimum cover |
| maximum clique | max w(K), K pairwise adjacent | K is a clique of G ⇔ K is independent in the complement Ḡ ⇔ V∖K covers Ḡ |

These are the textbook NP-completeness reductions, run forwards as solvers. Weights
carry over because w(S) = w(V) − w(C). As a result, the whole portfolio, and the whole
learned selector, applies to all three problems without modification.

**Constraints as kernelisation.**
- Users mark vertices *must choose* or *must not*, in terms of their own problem.
  These are translated into cover constraints and applied as exact pre-reductions:
  - a vertex forced into the cover is deleted and paid for;
  - a vertex forced out forces all its neighbours in, and is then deleted.
- What remains is the **kernel**, the only part a solver actually has to decide.
  Constraints can shrink it dramatically. In the *team builder* scenario, requiring one
  person reduces a 16-vertex clique problem to a 6-vertex kernel. In the *security
  patch plan*, one required and one forbidden host reduce 16 vertices and 22 edges to
  11 and 10.
- The only way constraints can contradict each other is two adjacent cover-forbidden
  vertices (or the equivalent for the other problems). This is detected and reported
  in the user's terms, e.g. "infeasible: a and b are both required in the set, but they
  are adjacent".
- In a brute-force test of 300 random problems, no feasible problem was ever rejected.

**Verification.** Every solution is mapped back to the original problem and re-verified
from scratch (every edge, every constraint) before it is shown. It is never trusted
from the kernel alone.

### 6.2 A weighted portfolio (`aacp/algorithms/weighted.py`)

Every algorithm got a minimum-*weight* version with the same paradigm and guarantee:

| algorithm | weighted version | guarantee |
|---|---|---|
| `td_dp` | bag tables store weight sums instead of cardinalities | exact |
| `bnb` | weighted reductions (leaf rule if w(v) ≥ w(u); triangle rule if w(v) ≥ max of its neighbours; Buss-style forcing) and a local-ratio lower bound | exact |
| `ilp` | weighted objective | exact |
| `greedy` | take argmax deg(v)/w(v) (set-cover greedy) | ≤ H(Δ) |
| `matching` | Bar-Yehuda–Even local ratio (identical to Gavril when w = 1) | ≤ 2 |
| `lp_round` | weighted LP, half-integral vertex rounding | ≤ 2 |
| `nt_flow` | weighted König min-cut on bipartite graphs; weighted Nemhauser–Trotter (min-cut on the bipartite double cover) otherwise | exact if bipartite, else ≤ 2 |

All seven were checked against brute force on random weighted graphs: exactness, valid
lower bounds and the 2-approximation guarantees. Unit-weight problems still dispatch
to the original, benchmarked code paths, so §§4–5 remain reproducible bit for bit.

### 6.3 Live analysis: three votes and a consensus (`aacp/web/live.py`)

On every edit (debounced), the Studio reduces the problem and analyses the **kernel**.
It then asks three independent models, each trained on the 648-graph benchmark:

1. **Regret tree** (§5.3). It gives its rule path and the *leaf purity*: how often its
   choice actually won among the training graphs in that leaf.
2. **Empirical hardness model.** One random forest per algorithm predicts that
   algorithm's cost from structural features, and the cheapest prediction is the vote.
   It is trained in a background thread at server start-up, in about 8 s.
3. **Nearest benchmark graphs.** The vote is the majority winner among the 5 nearest
   training graphs in z-scored (partly log-transformed) feature space.

The consensus is the majority vote, with ties going to the tree. Its *confidence* is
0.65 × (vote agreement) + 0.35 × (leaf purity). This is multiplied by 0.75 when any
feature lies outside the benchmark's range, and by 0.85 when vertex costs vary, since
all three models were trained on unit costs. This formula is a hand-set heuristic, not
a calibrated probability. §6.4 tests how informative it is.

The panel also shows:
- the reduction pipeline (problem → vertex cover → constraints → kernel);
- predicted costs for all seven algorithms;
- the tree's path, drawn as number lines;
- the nearest benchmark graphs;
- feature percentiles, with warnings when the model is extrapolating.

### 6.4 Evaluation on fresh custom problems

I evaluated the live recommendation on **68 problems that are not in the benchmark**
(`scripts/evaluate_studio.py`, results in `reports/studio_eval.json`):
- the 8 demo presets, each generated with 2 new seeds;
- each posed as vertex cover and as maximum clique;
- each with unit weights and with random integer weights 1–10;
- plus the 4 demo scenarios.

For each problem, all seven algorithms were raced with a 3 s budget. Every vote was then
compared with the actual winner, by accuracy and by PAR10 regret. Following §5.2,
regret is the metric that matters.

**Goal "prove optimal"** (66 problems with a certified winner; both *dense & hard*
vertex-cover instances had none within 3 s):

| policy | picks the winner | mean PAR10 time | failed picks (PAR10 penalty) |
|---|---|---|---|
| always `bnb` (the benchmark's single best solver) | 63.6% | 5.554 s | 12 |
| similar-graphs vote | 83.3% | 0.564 s | 1 |
| runtime-model vote | 86.4% | 1.009 s | 2 |
| regret-tree vote | 89.4% | 0.100 s | 0 |
| **consensus** | **92.4%** | **0.099 s** | **0** |
| oracle (per-problem winner) | 100% | 0.097 s | 0 |

The consensus closes **99.96%** of the gap between always running `bnb` and the
oracle. Combining the votes helps accuracy over the best single vote, the tree, by 3
points. The regret improvement over the tree alone is negligible: the tree already
avoids every catastrophic pick.

**Goal "fastest optimum"** (68 problems): the consensus picks the winner 67.6% of the
time, against 39.7% for always running `bnb`. It closes 85.7% of the gap (mean PAR10
time 0.98 s vs 6.27 s; oracle 0.09 s). Accuracy is lower here because many races are
decided by sub-millisecond differences between `greedy` and `bnb` when both reach the
optimum. Most of the remaining regret comes from 2 failed picks.

**Where it errs.**
- **Weights cause every miss.** All five "prove optimal" misses are *weighted*
  problems. Accuracy is 100% on all 34 unit-cost problems, 94% on weighted cliques
  and 73% on weighted vertex covers.
- **The max-flow method wins more on weighted problems.** In 3 of the 5 misses the
  winner was `nt_flow`, which on those problems certified optimality itself. A
  plausible explanation, *untested here*, is that random weights break the symmetries
  that make the vertex-cover LP half-integral. A unique, integral LP optimum lets the
  flow-based LP method certify its answer. The unit-cost training data cannot show
  this effect.
- **The out-of-distribution flag did not predict errors.** It fired on 35 problems,
  mostly cliques, whose complements are much denser than any benchmark graph, yet
  accuracy there was 97%. The cost-variation flag is the informative one.
- **Confidence is informative for one goal only.** For "prove optimal", picks with
  confidence ≥ 0.6 were right 95% of the time (n = 60), against 67% below it (n = 6).
  For "fastest optimum" the score is uninformative: 67% vs 68%.

**Caveats.**
- These problems come from the same 8 generator families as the training data (with
  new seeds, sizes and problem kinds). They are closer to the 5-fold CV setting of §5.1
  than to leave-one-family-out (§5.5), which remains the honest estimate for genuinely
  new kinds of graphs.
- Wall-clock races vary between runs: a second run of the same 68 problems moved
  accuracy by about 1.5 points.

### 6.5 Engineering for robustness

- **Streaming, cancellable races.** Races run as background jobs and the client polls
  them, so results appear as each algorithm finishes. Each race has its own deadline
  and cancel flag, and at most 2 races run at once. Cancellation stops cooperative
  solvers within milliseconds. It cannot interrupt a HiGHS solve or the DP's min-fill
  decomposition step, which stop at their time limit instead.
- **Pre-flight guard.** `td_dp` is skipped, with the reason shown, when the cheap
  treewidth bound exceeds 32, where its 2^tw table cannot fit the state budget (§4.1).
- **Faithful visualisation.** The demo's visualiser lets you step through a run on the
  kernel. It replays events that the portfolio code itself records through an optional
  `Tracer`:
  - B&B nodes, reductions and prunes;
  - DP bags and tables;
  - augmenting paths and minimum cuts.

  It is not a separate re-enactment. Tests check that recording never changes a cover,
  a work count or a certificate, and that the recorded events account for the work,
  e.g. one node event per B&B node. On the exam-timetable scenario the visualiser
  shows B&B proving a 9-vertex optimum after exploring 9 of the 2^16 subsets, while
  greedy stops at 10.
- **Input validation.** Size limits, positive finite weights, conflicting constraints
  and complement-graph size are checked, all with readable errors. Static files are
  protected against path traversal, and user-supplied labels are HTML-escaped.
- **Testing.**
  - 55 automated tests, including brute-force checks of every weighted algorithm and
    every problem reduction, and server tests for analysis, streaming, cancellation and
    parsing.
  - A 21-step headless-browser walkthrough of the Studio. This walkthrough found two
    UI bugs, both now fixed: an overlay that blocked clicks on an empty canvas, and a
    header reflow that moved the canvas under the cursor while drawing.
  - A 16-check walkthrough of the Learning tab: a Studio race is recorded, practice
    races are collected, retraining runs, the evaluation and model panels appear, the
    selector is switched, the Studio badge appears and disappears, the export downloads,
    and the layout has no horizontal overflow on a phone-width screen. Re-running the
    visualiser suite alongside it exposed a race condition. A slow trace response for
    one algorithm could overwrite a newer one after a quick switch, and only the
    latest request is now applied.

### 6.6 Learning from your races (`aacp/learning.py`, `aacp/web/learn.py`)

§6.4 found that every live miss was on a weighted problem, a case the unit-cost
benchmark never shows. The demo's **Learning** tab closes that loop. Every complete
Studio race, where all seven algorithms ran, is stored as a labelled example, and the
selector can be retrained on the benchmark plus those races.

**The tab.** It is laid out as five panels, in the order you use them:

1. **Your race dataset.** Counts of complete and weighted races and the mix of problem
   kinds, the twelve most recent races with their kernel size and winner, and where
   the races are stored. A switch turns recording of Studio races on or off. **Export**
   downloads every race as JSON Lines, and **Forget** deletes the races and the
   retrained selector after a confirmation.
2. **Collect practice races.** How many (5–100); vertex costs *weighted*, *mixed* or
   *unit*; problem kinds *vertex cover* or *all three*; a budget of 1, 2 or 4 s per
   algorithm. A progress bar names the race in progress and the last winner, and the
   run can be cancelled. Races land in the dataset as they finish.
3. **Retrain & evaluate.** The emphasis choice (1×, 3×, 10×) and one button. Training
   runs in the background with a progress bar that names the stage, e.g.
   "cross-validation fold 3 of 5". Below it is the switch that sets which selector the
   Studio uses, *Benchmark selector* or *Retrained (N races)*, with a sentence saying
   what live analysis is currently using.
4. **Did it help?** A one-sentence verdict, then a table for the chosen goal: picks of
   the winner, mean cost, failed picks and gap closed. Each cell reads before → after,
   coloured green when better and red when worse, with rows for all, weighted and
   unweighted races and the always-`bnb` and oracle references. The benchmark check
   follows on one line. The verdict states plainly when retraining changed none of
   the held-out picks, and warns that results are noisy below 30 races.
5. **What the retrained selector learned.** For each goal, the features the retrained
   regret tree splits on, with their share of its total regret reduction. Weight
   features are highlighted, and a sentence says whether the tree uses them at all.
   The full tree is printed below.

Once the retrained selector is active, the Studio's consensus label carries a
*retrained* badge, and analysis refreshes immediately. The Studio also stops
discounting confidence on weighted problems (×0.85, §6.3), and drops its "trained on
unit-cost graphs" warning, because the active selector has now seen weighted races.
The choice survives a restart: the server retrains the selector from the stored races
at start-up.

**Design.**
- **Labels.** `record_costs` applies the benchmark's own cost definitions to a race:
  - **prove optimal:** the time if the algorithm proved optimality, else the 50 s
    PAR10 penalty;
  - **fastest optimum:** the time if it reached the proven optimal weight;
  - **best in 50 ms:** the ratio to the optimum, with penalty 3 for no answer.

  Races where nothing was proved optimal in the budget give no "optimum" or "ratio"
  label, exactly as for the benchmark's best-known rows.
- **Features.** Three weight features describe the kernel's vertex costs:
  - `w_cv`, the coefficient of variation;
  - `w_deg_corr`, the cost–degree correlation;
  - `w_max_ratio`, max/mean.

  On unit-cost graphs they are 0, 0 and 1, so the benchmark rows need no rerun.
- **Emphasis.** Each race counts 1, 3 or 10 times as much as a benchmark graph. The
  weight applies in the regret trees' cost sums and as a sample weight in the runtime
  model.
- **Practice races.** Racing dozens of problems by hand is slow. A background collector
  generates random problems from the structural families (excluding the trap; n 25–80;
  vertex cover, independent set or clique; costs 1–10) and races all seven algorithms
  on each.
- **Evaluation.** Retraining always reports two checks before you switch to the new
  selector:
  1. **k-fold cross-validation over the races.** Each race is predicted by a selector
     trained on the benchmark plus the *other* races, so no race is predicted by a
     model that saw it. "Before" is the benchmark-only selector.
  2. **A benchmark check.** This is the §5.1 5-fold CV of the regret tree on the
     benchmark, with the races added to every training fold. It confirms that
     retraining did not cost performance on the original data.

**Engineering.**
- **One selector class.** The live model and the retrained model are the same
  `Selector`. It is built from the benchmark alone, or from the benchmark plus races.
  Built without races, it reproduces the earlier live model exactly: zero differences
  in votes and confidence on 25 test graphs. Switching selectors therefore changes
  only the training data.
- **Only full races count.** A Studio race is recorded only if all seven algorithms
  ran on a non-empty kernel. Otherwise the race would miss labels for the algorithms
  that were left out.
- **Safe storage.** Races are appended to a JSON Lines file under `AACP_STATE_DIR`
  (default `.aacp-state/`; the Docker image uses a volume-ready `/app/.aacp-state`).
  Writes are serialised by a lock. A line cut short by a crash is skipped on load, not
  fatal. If the directory is read-only, the demo still works, but nothing persists.
  Recording runs after a race has finished, and any error in it is caught, so it can
  never break a race.
- **Background jobs.** Collection and retraining run in threads, one of each at a
  time, and the tab polls their progress. Live analysis keeps using the current
  selector until the new one is fully trained, then switches at once.

**Experiment.** I collected 60 weighted practice races (22 vertex cover, 25 independent
set, 13 clique; 2 s budget per algorithm) and evaluated them with 5-fold CV at each
emphasis. The races are committed as `reports/learning_races.jsonl.gz`, and
`scripts/evaluate_learning.py` reproduces every number in this section from them, to
`reports/learning_eval.json`. Costs are the mean PAR10 time ("prove optimal", "fastest
optimum") or the mean ratio to the optimum ("best in 50 ms"):

| goal | policy | picks the winner | mean cost | failed picks | gap closed |
|---|---|---|---|---|---|
| prove optimal | always `bnb` | 51.7% | 38.1 ms | 0 | 0% |
| | benchmark selector | 65.0% | 21.0 ms | 0 | 58.6% |
| | retrained, 1× | 73.3% | 16.9 ms | 0 | 72.7% |
| | **retrained, 3×** | 70.0% | 17.5 ms | 0 | 70.7% |
| | retrained, 10× | 70.0% | 17.5 ms | 0 | 70.7% |
| | oracle | 100% | 8.9 ms | 0 | 100% |
| fastest optimum | always `bnb` | 40.0% | 38.1 ms | 0 | 0% |
| | benchmark selector | 51.7% | 4,186 ms | 5 | −14,126% |
| | retrained, 1× | 60.0% | 851 ms | 1 | −2,768% |
| | **retrained, 3×** | 61.7% | 16.9 ms | **0** | **72.2%** |
| | retrained, 10× | 60.0% | 851 ms | 1 | −2,768% |
| | oracle | 100% | 8.8 ms | 0 | 100% |
| best in 50 ms | always `bnb` | 36.7% | ×1.267 | 8 | 0% |
| | benchmark selector | 43.3% | ×1.269 | 8 | −0.9% |
| | retrained, 1× | 46.7% | ×1.041 | 1 | 85.1% |
| | **retrained, 3×** | 55.0% | ×1.009 | **0** | **97.5%** |
| | retrained, 10× | 51.7% | ×1.040 | 1 | 85.7% |
| | oracle | 100% | ×1.002 | 0 | 100% |

The benchmark check stayed at 86.41% of the gap closed for 1× and 3×, and fell
slightly to 86.38% at 10×.

**Findings.**
- **The benchmark selector is dangerous on weighted "fastest optimum" problems.** Its
  5 failed picks (of 60) chose algorithms that stop at a non-optimal cover once costs
  vary. Each failure costs the 50 s penalty, so the selector does about 110× worse than
  simply always running `bnb`. This is the §5.2 lesson again: a few asymmetric errors
  dominate.
- **Retraining removes the failures.** At 3× no pick failed under any goal, and the
  gap closed rose to 71–98%, without costing anything on the benchmark.
- **The gain does not come from the trees.** The weight features contribute under 1%
  of the retrained trees' regret reduction, and the tree vote's accuracy alone did not
  rise (70.0% → 68.3% for "prove optimal"). The improvement comes from the two votes
  that see the races directly:
  - the runtime model, which is refit with the races;
  - the similar-graphs vote. For a held-out weighted race, 92% of its five nearest
    neighbours are other races, because the weight features separate weighted problems
    from the unit-cost benchmark.

  A depth-3 tree trained mostly on 648 unit-cost graphs has too few weighted examples
  per leaf to split on cost.
- **The flow-based LP method wins somewhat more often with weights.** `nt_flow` won
  20% of these races on "prove optimal", against 14.7% on the benchmark. This is
  consistent with the §6.4 hypothesis, but at n = 60 and with different sizes it is
  weak evidence, not a test.

**Caveats.**
- **The emphasis comparison is not significant.** With 60 races one failed pick moves
  the mean "fastest optimum" cost by about 0.83 s. 1× and 10× differ from 3× by exactly
  one such race, so 3× is the default because it never hurt, not because it is proven
  best.
- **Small samples are noisy.** With 11–12 races, repeated runs of the same evaluation
  ranged from no change at all to a 9-point accuracy drop. The tab shows a noise
  warning below 30 races, and the verdict says when retraining changed nothing.
- **The races are not new kinds of graph.** They come from the benchmark's generator
  families, with weights added, so this measures adaptation to weights, not to new
  graph families (§5.5).

### 6.7 Deployment

A tool is only useful if people can reach it. The demo therefore runs as a public
web service, not just on a laptop. This section records what that requires, how the
options compare on measured numbers, and how the live deployment is set up.

**What the server needs.** The demo is a single long-running process:
- the selector is trained into memory at start-up;
- races, the practice collector and retraining run as background threads;
- the browser polls those jobs for progress.

So it needs a host that keeps one container running. Serverless platforms such as
Vercel or Netlify stop each function once it has answered, and spread requests over
fresh instances. Background jobs would be killed and in-memory state would vanish.
Fitting them would mean rebuilding the backend around an external database and job
queue.

**Packaging.** One Docker image (`Dockerfile`, about 816 MB, mostly NumPy, SciPy,
scikit-learn and HiGHS) runs everywhere. The same image is built in CI on every pull
request.
- It runs as an unprivileged user (UID 1000).
- It has a health check on `/healthz`.
- It is configured through environment variables (`PORT`, `AACP_MAX_NODES`,
  `AACP_MAX_RACES`, `AACP_MAX_BUDGET`, `AACP_STATE_DIR`).
- Recorded races live in one volume-ready directory, so they can outlive the
  container (§6.6).

**How small can the host be?** `scripts/bench_deployment.py` starts the image under a
CPU and memory limit and times a fixed workload. The workload covers start-up, a live
analysis and a race on a 40-vertex weighted vertex cover, 6 practice races, and a
retrain on the resulting 7 races (§6.6):

| limit (resembles) | server up | runtime model ready | analysis | race | 6 practice races | retrain | peak memory |
|---|---|---|---|---|---|---|---|
| 0.1 CPU, 512 MB (Render free plan) | 47.5 s | 152.8 s | 2.2 s | 0.9 s | 11.0 s | 642 s | 226 MB |
| 1 CPU, 1 GB (Azure B1s) | 3.7 s | 11.8 s | 0.18 s | 0.3 s | 2.1 s | 46.8 s | 208 MB |
| 2 CPU, 4 GB (Azure B2als_v2) | 3.5 s | 12.5 s | 0.25 s | 0.3 s | 1.1 s | 34.7 s | 210 MB |

Memory is not the constraint: peaks are 208–226 MB in every row, against 512 MB on
Render's free plan and 1 GB on the smallest VM. CPU is. A tenth of a CPU stretches
start-up from seconds to minutes, and a retrain by about 14×. Each row is a single
run, with memory sampled once a second.
- **At 1 CPU** a repeat run differed by under 4% in retrain time.
- **At 0.1 CPU** an earlier run retrained in 535 s against 642 s here, so expect about
  20% variation. Analysis takes milliseconds of compute, so its wall-clock time is mostly
polling and HTTP overhead.

**Hosting options, as tried.**

| host | outcome |
|---|---|
| Render, free plan (`render.yaml`) | Works, at the 0.1-CPU row above. It sleeps after 15 minutes idle, so the first visit takes about a minute, and recorded races reset on every restart. |
| Hugging Face Spaces (`scripts/deploy_space.py` and a GitHub workflow) | Docker Spaces now need a PRO subscription. Creating one on a free account returns `402 Payment Required`. The tooling is kept for PRO accounts. |
| Linux VM: Azure for Students (`scripts/vm_setup.sh`, `scripts/vm_update.sh`) | **The live deployment.** Always on, with races kept on the VM's disk. |

**The live deployment.**
- **VM:** an Azure for Students virtual machine running Ubuntu 24.04 LTS (x64) in
  the East Asia region, a B-series (burstable) size.
- **Region:** student subscriptions may deploy only to a fixed list of regions.
  Others fail validation with `RequestDisallowedByAzure`. Central India, the closest
  region, was not on the list.
- **Address:** a static public IP with an Azure DNS name label
  (`<label>.eastasia.cloudapp.azure.com`).
- **Setup:** `scripts/vm_setup.sh` adds swap on small VMs, installs Docker, builds
  the image, and runs it on port 80 with `--restart unless-stopped` and the
  `aacp-state` volume.
- **Updates:** `scripts/vm_update.sh` pulls `main` and builds the new image *before*
  replacing the running container. Updates cost a few seconds of downtime, and
  recorded races survive them. A test of the two scripts confirmed that state
  persists across an update.
- **Cost:** while the VM is *Stopped (deallocated)*, only its disk is billed.

**Caveats.**
- **Burstable VMs.** B-series VMs get full CPU only while they have CPU credits.
  Below that, they run at a fraction of a vCPU. A demo that is idle most of the time
  builds up credits, so it matches the 1–2 CPU rows. Sustained load, such as
  collecting hundreds of practice races, drains the credits and moves the VM towards
  the slow row.
- **A false "unhealthy" at 0.1 CPU.** During the 0.1-CPU retrain, Docker marked the
  container *unhealthy*. Its health check starts a fresh Python interpreter inside the
  container, which cannot start within the 5 s timeout while the container's tenth
  of a CPU is saturated. Meanwhile `/healthz` answered external requests in under
  0.2 s. Render probes `/healthz` over HTTP from outside, so it is unaffected, and on
  plain Docker the flag changes nothing.
- **The table is a proxy.** It is measured on the development machine under Docker
  CPU limits, not on the cloud hosts themselves. A cloud vCPU may be slower, so read
  the rows as orders of magnitude.

**Security.**
- **Container:** runs unprivileged. Every response carries a strict
  Content-Security-Policy, and inputs are size-limited (§6.5).
- **Network:** the VM exposes only port 80 to everyone. SSH (port 22) uses key-only
  login, restricted to the owner's IP address.
- **No HTTPS.** The demo has no accounts and no secrets, so plain HTTP is acceptable
  for a course demo, but traffic is not encrypted.
- **The Learning tab is open to every visitor.** Anyone who can open the demo can
  collect practice races, retrain, switch the active selector, or *Forget* every
  recorded race. Collection is capped at 100 races per job and one job at a time,
  but there is no access control. Export the races before a public demo if they
  matter.

## 7. Threats to validity

- **Implementation constant factors.** HiGHS (ILP/LP) is compiled C++; everything else
  is Python. Wall-clock labels therefore reflect *these implementations*. This is why
  §4 also reports machine-independent work (`ops`: DP states, B&B nodes, MIP nodes,
  flow phases).
- **Timing noise.** Runs used three parallel workers. Sub-50 ms runs take the minimum
  of 3 repeats. Each instance was benchmarked once.
- **Synthetic, small instances.** n ≤ 200, nine generator families. Real-world graphs
  may occupy other regions of feature space, and §5.5 shows that this matters.
- **Heuristic treewidth.** The DP width is an upper bound (min-fill), so "treewidth"
  means "heuristic width" throughout.
- **Budget artefacts.** The DP cliff in §4.1 is partly by design (state budget 2^23),
  and PAR10 results depend on the 5 s budget.
- **Unknown OPT.** 20 instances have no proven optimum. They are excluded from the
  OPT-based tasks but kept in `certified`, where no solver succeeds on them, so they
  are labelled `unsolved` and excluded from classifier training.
- **Studio evaluation (§6.4).**
  - The 68 problems reuse the training generator families, so they are not a test of
    transfer to new kinds of graphs.
  - The confidence formula is hand-set rather than learned.
  - The benchmark selector has never seen a weighted instance. The weighted results
    measure how far unit-cost structure carries over, not a model trained for weights.
    §6.6 retrains it on weighted races.
- **Learning evaluation (§6.6).**
  - **Same generators.** The 60 practice races come from the benchmark's generator
    families with random costs added. They test adaptation to costs, not to new kinds
    of graph.
  - **Machine-specific labels.** Races are labelled by wall-clock time with a 2 s
    budget on one machine, so the winners of close races would differ elsewhere.
    Races recorded in the tab inherit this: they describe the machine they ran on.
  - **Mostly the neighbour and runtime votes.** Most of the gain comes from those two
    votes. 92% of a held-out race's nearest neighbours are other races, so the
    retrained neighbour vote is close to a vote of past races alone. That works when
    new problems resemble past races, but is not evidence that the trees learned the
    effect of costs.

## 8. Future work

- **LP-bounded B&B.** Replace the matching bound with the NT/LP bound and test the
  §4.2 prediction that the search-tree size should then scale with k − LP\*.
- **Security angle.** In a vulnerability or attack graph, a vertex cover is a minimum
  set of hosts to patch or monitor so that every exploit edge is covered. Enterprise
  networks look like SBM segments with hubs (high degree-CV, disassortative). §4.4
  predicts that greedy and reduction-based B&B are strong in that regime, while
  König/NT methods win on two-tier (bipartite) topologies. Validating on real attack
  graphs (e.g. generated with MulVAL) is a natural paper extension.
- **Out-of-distribution detection.** Detect when an instance lies outside the
  training families and fall back to the SBS, motivated by §5.5. The Studio's
  feature-range check (§6.4) proved a poor error predictor. A density-based detector,
  e.g. distance to the k-th nearest benchmark graph, is the natural next step.
- **Weighted training data.** §6.6 adds weight features and learns from weighted
  races, but the trees still cannot split on cost with so few weighted examples. A
  weighted benchmark of comparable size would let them, and would test the §6.4
  hypothesis directly by measuring how often random weights make the LP relaxation
  integral.
- **Safer public deployments.** Make the Learning tab read-only for visitors, with an
  owner token for collecting, retraining and forgetting (§6.7). Serve over HTTPS with
  a reverse proxy such as Caddy.
- **Faster cold starts on small hosts.** Train the benchmark selector when the image
  is built and load it at start-up. On a 0.1-CPU host this would remove the roughly
  105 s between the server answering and the runtime model being ready (§6.7). The
  first ~48 s, mostly spent loading Python libraries, would remain.
- **Learned confidence.** Replace the hand-set consensus confidence with a calibrated
  probability, e.g. a classifier predicting "the pick will be within 10% of the
  oracle".

## 9. Reproduce

```bash
pip install -r requirements.txt
```

```bash
python -m pytest -q
```

```bash
python -m aacp benchmark --scale 2 --budget 5 --jobs 3
```

```bash
python -m aacp analyze
```

```bash
python scripts/evaluate_studio.py
```

```bash
python scripts/evaluate_learning.py
```

The last command evaluates the committed races. Add `--collect 60` to race a fresh
set first; its numbers will differ somewhat, because race timings vary.

```bash
python -m aacp serve --open
```

To deploy the demo, and to measure how it behaves on a small host (§6.7):

```bash
docker build -t aacp .
```

```bash
python scripts/bench_deployment.py --cpus 1 --memory 1g
```

Step-by-step VM, Render and Hugging Face instructions are in the README, under
*Deploy a public demo*.
