/* Algorithm visualiser: replays events recorded from the real implementations (see Tracer). */
(() => {
  "use strict";
  const A = window.AACP;
  const { $, $$, esc, el, api, toast, seg, setSeg, algoColor, fmtMs, fmtVal, ALGO_NAMES } = A;
  const ORDER = ["greedy", "matching", "nt_flow", "lp_round", "bnb", "td_dp", "ilp"];
  const W = 1000, H = 680;

  const THEORY = {
    greedy: { unit: "IV", bound: "ratio ≤ H(Δ) = O(log n)", watch: "Each step grabs the vertex touching the most uncovered edges (with costs: the most edges per unit cost). It never reconsiders a choice, which is exactly how Johnson's trap fools it.", cost: "O(m log n) with a heap." },
    matching: { unit: "IV", bound: "ratio ≤ 2", watch: "Every matched edge needs at least one of its endpoints in any cover, so |M| is a lower bound and taking both endpoints costs at most 2·OPT. With costs, the same idea becomes local ratio: each edge 'pays' from both endpoints' budgets.", cost: "O(m)." },
    lp_round: { unit: "VI", bound: "ratio ≤ 2", watch: "The LP relaxation's corners are half-integral (0, ½ or 1). Rounding every ½ up at most doubles the LP value, which is itself a lower bound on OPT.", cost: "Polynomial (one LP solve)." },
    nt_flow: { unit: "V", bound: "exact if bipartite, else ≤ 2", watch: "On a bipartite kernel, each augmenting path grows the matching by one; when none remain, König's theorem turns the min cut into a minimum vertex cover. Otherwise the same max-flow solves the LP exactly (Nemhauser–Trotter), fixing the 0s and 1s and leaving only the ½-kernel.", cost: "O(E√V) on unit networks (Dinic = Hopcroft–Karp)." },
    bnb: { unit: "IV", bound: "O*(1.4656^k), exact", watch: "Each node either takes the branching vertex v or all of its neighbours. Reductions settle forced vertices first; a node is pruned when partial + matching lower bound can no longer beat the incumbent. Count how few of the 2^n subsets are ever visited.", cost: "Exponential in the worst case; here the size of the tree is the cost." },
    td_dp: { unit: "III", bound: "O(2^tw · tw · n), exact", watch: "The graph is cut into overlapping bags arranged as a tree. Each bag's table lists every subset of the bag (2^|bag| entries) that covers the bag's edges, combined bottom-up with its children. A traceback then reads the optimal cover off the tables. Width, not size, sets the cost.", cost: "Linear in n, exponential only in the width." },
  };

  const V = { alg: "bnb", tr: null, key: null, step: 0, st: null, playing: false, timer: null, speed: 1, pos: [], names: [], loading: false, wanted: false };

  // ------------------------------------------------------------ helpers
  const k = (u, v) => (u < v ? `${u}-${v}` : `${v}-${u}`);
  const nm = (v) => `<b>${esc(V.names[v] ?? "v" + v)}</b>`;
  const list = (vs, max = 6) => vs.length ? vs.slice(0, max).map(nm).join(", ") + (vs.length > max ? ` … (+${vs.length - max})` : "") : "∅";
  const weighted = () => !!(V.tr && V.tr.kernel.weights);
  const wOf = (v) => (V.tr.kernel.weights ? V.tr.kernel.weights[v] : 1);

  function fresh() {
    return {
      cover: new Set(), focus: new Set(), faded: new Set(), hot: new Set(), matched: new Set(), dim: new Set(),
      x: null, narr: "Press <b>▶ Play</b> or step forward to start.", phase: "",
      picks: [], pays: [], lb: 0, lpValue: null, halves: [],
      tree: { nodes: new Map(), order: [], current: null, best: null, explored: 0, pruned: 0 },
      td: { bags: [], edges: [], width: 0, states: 0, budget: 0, order: [], parent: {}, done: new Set(), chosen: new Map(), current: null, processed: 0 },
      flow: { bip: false, nonbip: false, left: [], right: [], matchL: new Map(), path: [], phase: 0, value: 0, reachL: null, reachR: null },
    };
  }

  // ---------------------------------------------------------- reducers
  function apply(s, e) {
    s.focus = new Set(); s.hot = new Set();
    const t = V.tr, nv = t.kernel.n;
    switch (e.t) {
      case "pick": {
        s.cover.add(e.v); s.focus.add(e.v);
        for (const u of e.covers) s.dim.add(k(e.v, u));
        s.picks.push(e);
        const pre = s.flow.nonbip ? "Kernel greedy on the ½-vertices: " : "";
        s.narr = pre + (e.weight != null
          ? `Pick ${nm(e.v)}: it covers <b>${e.degree}</b> new edges for a cost of <b>${fmtVal(e.weight)}</b>, the best ratio (${e.score.toFixed(2)} edges per unit cost).`
          : `Pick ${nm(e.v)}: it touches <b>${e.degree}</b> uncovered edges, more than any other vertex.`);
        break;
      }
      case "match":
        s.matched.add(k(e.u, e.v)); s.hot.add(k(e.u, e.v)); s.cover.add(e.u); s.cover.add(e.v); s.lb += 1; s.focus = new Set([e.u, e.v]);
        s.pays.push(e);
        s.narr = `Edge ${nm(e.u)}–${nm(e.v)} has both ends free: match it and take <i>both</i> endpoints. Any cover needs one of them, so the lower bound grows to |M| = <b>${s.lb}</b>.`;
        break;
      case "skip":
        s.hot.add(k(e.u, e.v));
        s.narr = `Edge ${nm(e.u)}–${nm(e.v)} is already covered by ${list(e.blocked)}: skip it.`;
        break;
      case "pay":
        s.matched.add(k(e.u, e.v)); s.hot.add(k(e.u, e.v)); s.lb = e.paid; s.focus = new Set([e.u, e.v]);
        if (e.left_u <= 1e-9) s.cover.add(e.u);
        if (e.left_v <= 1e-9) s.cover.add(e.v);
        s.pays.push(e);
        s.narr = `Edge ${nm(e.u)}–${nm(e.v)}: both endpoints still have budget, so charge <b>${fmtVal(e.amount)}</b> to each. A vertex whose budget hits 0 joins the cover. Total paid (a lower bound on OPT): <b>${fmtVal(e.paid)}</b>.`;
        break;
      case "lp": {
        s.x = e.x.map(Number); s.lpValue = e.value;
        const c = [0, 0, 0]; s.x.forEach((x) => c[x < 0.25 ? 0 : x > 0.75 ? 2 : 1]++);
        s.narr = `Solve the LP relaxation (0 ≤ x ≤ 1, x<sub>u</sub> + x<sub>v</sub> ≥ 1): value <b>${fmtVal(+e.value.toFixed(3))}</b>, a lower bound on OPT. Every vertex lands on 0, ½ or 1 (here ${c[0]}, ${c[1]}, ${c[2]}): the LP's corners are half-integral.`;
        break;
      }
      case "round":
        s.cover = new Set(e.cover); s.halves = e.halves; s.focus = new Set(e.halves);
        s.narr = `Round up every x ≥ ½. The <b>${e.halves.length}</b> half-vertices (ringed) are where rounding pays extra, which is why the cover is at most 2× the LP value.`;
        break;
      case "bipartite":
        s.flow.bip = true; s.flow.left = e.left; s.flow.right = e.right;
        s.narr = `The kernel is <b>bipartite</b> (${e.left.length} + ${e.right.length} vertices), so König's theorem applies: maximum matching size = minimum vertex cover size. Build the network s → L → R → t and run max-flow (Dinic).`;
        break;
      case "phase":
        s.flow.phase = e.phase; s.flow.path = [];
        s.narr = `Phase ${e.phase}: a BFS from s builds the level graph of shortest augmenting paths.`;
        break;
      case "augment": {
        const p = e.path; s.flow.path = p; s.flow.value += e.push;
        for (let i = 0; i + 1 < p.length; i++) {
          const [sa, a] = p[i], [sb, b] = p[i + 1];
          s.hot.add(k(a, b));
          if (sa === "L" && sb === "R") s.flow.matchL.set(a, b);
        }
        s.matched = new Set([...s.flow.matchL].map(([a, b]) => k(a, b)));
        s.focus = new Set(p.map(([, v]) => v));
        const steps = p.map(([side, v]) => `${side === "L" ? "" : ""}${nm(v)}`).join(" → ");
        s.narr = `Augmenting path s → ${steps} → t. Edges entered forwards become matched and any edge crossed backwards is swapped out, so the matching (= flow) grows to <b>${fmtVal(s.flow.value)}</b>.`;
        break;
      }
      case "cut":
        s.flow.reachL = new Set(e.reach_left); s.flow.reachR = new Set(e.reach_right); s.cover = new Set(e.cover); s.flow.path = [];
        s.narr = `No augmenting path is left. Let Z be what s can still reach. The cover (L ∖ Z) ∪ (R ∩ Z) has <b>${fmtVal(e.flow)}</b> ${weighted() ? "weight" : "vertices"}, exactly the max flow, so it is <b>optimal</b>.`;
        break;
      case "nonbipartite":
        s.flow.nonbip = true; s.x = Array.from({ length: nv }, (_, v) => e.x[String(v)]); s.lpValue = e.lp_value;
        s.cover = new Set(e.ones); s.faded = new Set(e.zeros); s.focus = new Set(e.halves);
        s.narr = `Not bipartite. Max-flow on the <i>bipartite double cover</i> still solves the LP relaxation exactly (value ${fmtVal(+e.lp_value.toFixed(3))}). By Nemhauser–Trotter the ${e.ones.length} vertices at 1 belong to an optimal cover and the ${e.zeros.length} at 0 can be dropped, so only the <b>${e.halves.length}</b> ½-vertices (ringed) remain to decide.`;
        break;
      case "init":
        s.tree.best = e.value ?? e.incumbent.length;
        s.narr = `Start from the greedy cover (${weighted() ? "weight" : "size"} <b>${fmtVal(s.tree.best)}</b>) as the incumbent to beat.`;
        break;
      case "node": {
        const par = s.tree.nodes.get(e.parent);
        const node = { id: e.id, parent: e.parent || null, branch: e.branch, status: "open", depth: par ? par.depth + 1 : 0, via: par ? par.v : null, children: [] };
        s.tree.nodes.set(e.id, node); s.tree.order.push(e.id); s.tree.current = e.id; s.tree.explored++;
        if (par) par.children.push(e.id);
        s.cover = new Set(e.partial); s.faded = new Set();
        s.narr = !par ? "Root node: the whole kernel, nothing decided yet."
          : node.branch === "take" ? `Node #${e.id}: try putting ${nm(node.via)} into the cover.`
          : `Node #${e.id}: try leaving ${nm(node.via)} out, which forces all of its neighbours into the cover.`;
        break;
      }
      case "reduce": {
        s.focus = new Set(e.take);
        e.take.forEach((v) => s.cover.add(v));
        const why = { leaf: `${nm(e.via)} has a single neighbour, so some optimal cover takes the neighbour ${list(e.take)}.`,
          triangle: `${nm(e.via)} has degree 2 inside a triangle: at least two of the three are needed, and taking ${list(e.take)} is never worse.`,
          "high-degree": `${nm(e.via)} has too many neighbours to leave out (more than the remaining budget), so it must be in any better cover.` }[e.rule];
        s.narr = `Reduction (${e.rule}): ${why}`;
        break;
      }
      case "branch": {
        const node = s.tree.nodes.get(e.id); node.v = e.v;
        const alive = new Set(e.alive);
        s.faded = new Set([...Array(nv).keys()].filter((v) => !alive.has(v) && !s.cover.has(v)));
        s.focus = new Set([e.v]);
        s.narr = `Branch on ${nm(e.v)} (degree ${e.degree}). Current ${weighted() ? "weight" : "size"} ${fmtVal(e.value)} plus a matching lower bound of ${fmtVal(+e.lb.toFixed(3))} still beats the incumbent ${fmtVal(s.tree.best)}, so split: <i>take it</i> | <i>take its ${e.degree} neighbours</i>.`;
        break;
      }
      case "prune": {
        const node = s.tree.nodes.get(e.id); node.status = "pruned"; s.tree.pruned++;
        s.narr = e.reason === "bound"
          ? `Prune #${e.id}: ${fmtVal(e.value)} already chosen + at least ${fmtVal(+e.lb.toFixed(3))} more (matching bound) ≥ incumbent ${fmtVal(e.best)}. Nothing below here can be better.`
          : `Prune #${e.id}: ${fmtVal(e.value)} already chosen, so this branch cannot beat the incumbent ${fmtVal(e.best)}.`;
        break;
      }
      case "incumbent": {
        const node = s.tree.nodes.get(e.id); node.status = "best";
        s.tree.best = e.value ?? e.cover.length; s.cover = new Set(e.cover);
        s.narr = `Every edge is covered with ${weighted() ? "weight" : ""} <b>${fmtVal(s.tree.best)}</b>: a new best cover (incumbent).`;
        break;
      }
      case "leaf": {
        const node = s.tree.nodes.get(e.id); node.status = "leaf";
        s.narr = `Every edge covered, but ${fmtVal(e.value)} does not beat the incumbent ${fmtVal(e.best)}.`;
        break;
      }
      case "decomp":
        Object.assign(s.td, { bags: e.bags, edges: e.edges, width: e.width, states: e.states, budget: e.budget });
        s.narr = `Tree decomposition (min-fill): <b>${e.bags.length}</b> bags of at most <b>${e.width + 1}</b> vertices (width ${e.width}). Each bag gets a table with one entry per subset: <b>${e.states.toLocaleString()}</b> entries in total` +
          (e.states > e.budget ? `, more than the ${e.budget.toLocaleString()}-entry budget, so the DP stops here.` : ".");
        break;
      case "order":
        s.td.order = e.order; s.td.parent = e.parent;
        s.narr = `Tables are filled bottom-up: children before parents (post-order), ${e.order.length} bags in all.`;
        break;
      case "table": {
        const bag = s.td.bags[e.bag]; s.td.done.add(e.bag); s.td.current = e.bag; s.td.processed += e.size;
        s.focus = new Set(bag);
        s.narr = `Bag {${list(bag, 5)}}: try all 2<sup>${bag.length}</sup> = <b>${e.size}</b> subsets; <b>${e.valid}</b> cover every edge inside the bag${e.children.length ? ` and agree with the ${e.children.length} child table${e.children.length > 1 ? "s" : ""} below` : ""}.`;
        break;
      }
      case "choose": {
        const bag = s.td.bags[e.bag]; s.td.chosen.set(e.bag, e.take); s.td.current = e.bag;
        e.take.forEach((v) => s.cover.add(v)); s.focus = new Set(bag);
        s.narr = e.root
          ? `Traceback starts at the root: its cheapest entry (${weighted() ? "weight" : "size"} ${fmtVal(e.value)}) is the optimum. It takes {${list(e.take)}}.`
          : `Bag {${list(bag, 5)}}: choose the entry consistent with its parent's choice, taking {${list(e.take)}}.`;
        break;
      }
      case "done": {
        s.cover = new Set(e.cover); s.focus = new Set(); s.faded = new Set(); s.flow.path = [];
        const size = weighted() ? fmtVal(e.cover.reduce((a, v) => a + wOf(v), 0)) : e.cover.length;
        // built lazily: each algorithm's "done" event carries different fields
        const end = {
          greedy: () => `Greedy is done: a cover of ${size}. It carries no proof of optimality; its only guarantee is H(Δ).`,
          matching: () => `Done: a cover of ${size}, at most 2 × the lower bound ${fmtVal(+(+(e.lower_bound ?? s.lb)).toFixed(3))}.`,
          lp_round: () => `Done: a cover of ${size} against an LP lower bound of ${fmtVal(+(+e.lower_bound).toFixed(3))}${e.proved ? ": they meet, so it is <b>proved optimal</b>." : "."}`,
          nt_flow: () => `Done: a cover of ${size}${e.proved ? ", <b>proved optimal</b>" : `; lower bound ${fmtVal(+(+e.lower_bound).toFixed(3))}`}.`,
          bnb: () => `Search finished: <b>${e.nodes}</b> nodes explored, ${e.pruned} pruned. The incumbent (${size}) is <b>proved optimal</b>.`,
          td_dp: () => `DP finished after ${(e.states ?? 0).toLocaleString()} table entries: a cover of ${size}, <b>proved optimal</b>.`,
        }[V.alg];
        s.narr = end ? end() : `Done: a cover of ${size}.`;
        break;
      }
      default:
        s.narr = esc(e.t);
    }
  }

  function goTo(step) {
    const n = V.tr ? V.tr.events.length : 0;
    step = Math.max(0, Math.min(n, step));
    if (!V.st || step < V.step) { V.st = fresh(); V.step = 0; }
    while (V.step < step) apply(V.st, V.tr.events[V.step++]);
    render();
  }

  // ----------------------------------------------------------- loading
  async function load(force = false) {
    const body = window.Studio && window.Studio.body();
    const studio = window.Studio.state;
    if (!body || !body.n) { V.tr = null; renderEmpty(); return; }
    const key = `${studio.version}|${V.alg}`;
    if (!force && key === V.key && V.tr) return render();
    const seq = (V.seq = (V.seq || 0) + 1); // a newer request makes this one stale
    if (V.alg === "ilp") { V.tr = null; V.key = key; renderIlp(); return; }
    V.loading = true; $("#visNarr").innerHTML = '<span class="muted">Recording a run…</span>';
    try {
      const tr = await api("/api/trace", { ...body, algorithm: V.alg });
      if (seq !== V.seq) return;
      V.tr = tr; V.key = key;
      // place kernel vertices where the user drew them, rescaled to fill the canvas
      const orig = tr.kernel.to_orig.map((o) => studio.nodes[o]);
      const xs = orig.map((n) => n.x), ys = orig.map((n) => n.y);
      const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
      const sx = (W - 120) / Math.max(1, x1 - x0), sy = (H - 110) / Math.max(1, y1 - y0), sc = Math.min(sx, sy, 2.5);
      const ox = (W - (x1 - x0) * sc) / 2, oy = (H - (y1 - y0) * sc) / 2;
      V.pos = orig.map((n) => [ox + (n.x - x0) * sc, oy + (n.y - y0) * sc]);
      V.names = orig.map((n) => n.label);
      V.st = null; V.step = 0;
      const n = tr.events.length;
      V.speed = n > 400 ? 12 : n > 120 ? 4 : 1; $("#visSpeed").value = String(V.speed);
      goTo(0);
    } catch (e) {
      if (seq !== V.seq) return;
      V.tr = null; V.key = null;
      $("#visNarr").innerHTML = `<span class="err-text">${esc(e.message)}</span>`;
      $("#visGraph").innerHTML = ""; $("#visPanel").innerHTML = ""; $("#visStats").innerHTML = "";
      updateControls();
    } finally { if (seq === V.seq) V.loading = false; }
  }

  // ----------------------------------------------------------- rendering
  function renderEmpty() {
    stop();
    $("#visSource").textContent = "";
    $("#visNarr").innerHTML = `There is no problem to visualise yet. Define one in the <b>Problem studio</b>, or <button class="btn ghost tiny-btn" id="visLoadEx">load the exam-timetable scenario</button>.`;
    $("#visLoadEx").onclick = () => { window.Studio.loadScenario("exams"); setTimeout(() => load(true), 900); };
    $("#visGraph").innerHTML = ""; $("#visPanel").innerHTML = ""; $("#visStats").innerHTML = ""; renderTheory(); updateControls();
  }
  function renderIlp() {
    stop();
    $("#visNarr").innerHTML = "ILP is solved by <b>HiGHS</b>, a compiled branch-and-cut solver. Its internal steps cannot be recorded from Python, so there is nothing faithful to replay. Pick another algorithm to watch.";
    $("#visGraph").innerHTML = ""; $("#visPanel").innerHTML = ""; $("#visStats").innerHTML = ""; renderTheory(); updateControls();
  }
  function renderTheory() {
    const th = THEORY[V.alg];
    $("#visTheory").innerHTML = th
      ? `<h3 class="card-title">What to watch · ${esc(ALGO_NAMES[V.alg])} <span class="unit-badge">Unit ${th.unit}</span></h3>
         <p>${th.watch}</p><p class="tiny muted">Guarantee: ${th.bound} · Running time: ${th.cost}</p>`
      : `<h3 class="card-title">Integer LP</h3><p>Exact, but a black box here: see REPORT.md §4.3 for what drives its running time (the integrality gap).</p>`;
  }
  function updateControls() {
    const n = V.tr ? V.tr.events.length : 0;
    $("#visScrub").max = n; $("#visScrub").value = V.step;
    $("#visStep").textContent = `${V.step} / ${n}`;
    for (const id of ["#visFirst", "#visPrev", "#visPlay", "#visNext", "#visLast", "#visScrub"]) $(id).disabled = !n;
    $("#visPlay").textContent = V.playing ? "❚❚ Pause" : V.step >= n && n ? "↺ Replay" : "▶ Play";
  }
  function render() {
    if (!V.tr) return;
    const s = V.st, tr = V.tr, r = tr.reduction;
    $("#visSource").innerHTML = `${esc(r.label)}${r.kind !== "vertex_cover" ? " (solved as vertex cover)" : ""} → kernel <span class="mono">n = ${tr.kernel.n} · m = ${tr.kernel.edges.length}${weighted() ? " · weighted" : ""}</span>` +
      (tr.status !== "ok" ? ` · <span class="err-text">${esc(tr.message || "stopped")}</span>` : ` · recorded in ${fmtMs(tr.time_ms)}`) +
      (tr.truncated ? ` · <span class="err-text">first ${tr.max_events} events shown</span>` : "");
    $("#visNarr").innerHTML = s.narr;
    drawGraph(); drawPanel(); drawStats(); renderTheory(); updateControls();
  }
  function drawGraph() {
    const s = V.st, tr = V.tr, svg = $("#visGraph"); svg.innerHTML = "";
    const n = tr.kernel.n, r = Math.max(7, Math.min(15, 17 - n / 6));
    const eg = el("g", {}, svg), ng = el("g", {}, svg);
    for (const [a, b] of tr.kernel.edges) {
      const key = k(a, b);
      const cls = ["e"]; if (s.matched.has(key)) cls.push("matched"); if (s.hot.has(key)) cls.push("hot");
      if (s.dim.has(key) || (s.cover.has(a) || s.cover.has(b)) && !s.hot.has(key) && !s.matched.has(key)) cls.push("cov");
      if (s.faded.has(a) || s.faded.has(b)) cls.push("fade");
      el("line", { class: cls.join(" "), x1: V.pos[a][0], y1: V.pos[a][1], x2: V.pos[b][0], y2: V.pos[b][1] }, eg);
    }
    for (let v = 0; v < n; v++) {
      const [x, y] = V.pos[v];
      const cls = ["nd"]; if (s.cover.has(v)) cls.push("in"); if (s.focus.has(v)) cls.push("focus"); if (s.faded.has(v)) cls.push("fade");
      if (s.x && !s.cover.has(v)) cls.push(s.x[v] > 0.75 ? "x1" : s.x[v] > 0.25 ? "xh" : "x0");
      const g = el("g", { class: cls.join(" "), transform: `translate(${x.toFixed(1)} ${y.toFixed(1)})` }, ng);
      if (s.focus.has(v)) el("circle", { class: "halo", r: r + 6 }, g);
      el("circle", { class: "v", r }, g);
      if (s.x && s.x[v] > 0.25 && s.x[v] < 0.75 && !s.cover.has(v)) el("path", { class: "halfmark", d: `M0,${-r} A${r},${r} 0 0,1 0,${r} Z` }, g);
      if (s.x) el("text", { class: "xv", y: 4, "text-anchor": "middle" }, g).textContent = s.x[v] > 0.75 ? "1" : s.x[v] > 0.25 ? "½" : "0";
      if (n <= 45) el("text", { class: "lbl", y: r + 14, "text-anchor": "middle" }, g).textContent = V.names[v];
    }
    $("#visLegend").innerHTML = `<span><i class="lg-node"></i>undecided</span><span><i class="lg-node in"></i>in the cover</span><span><i class="lg-node foc"></i>this step</span>` +
      (s.x ? `<span><i class="lg-node half"></i>x = ½</span>` : "") + (s.faded.size ? `<span><i class="lg-node fadeL"></i>out of play</span>` : "") +
      (s.matched.size ? `<span><i class="lg-edge matched"></i>matched</span>` : "");
  }
  function drawStats() {
    const s = V.st, tr = V.tr, out = [];
    const coverVal = weighted() ? fmtVal([...s.cover].reduce((a, v) => a + wOf(v), 0)) : s.cover.size;
    out.push([weighted() ? "cover weight" : "cover size", coverVal]);
    if (V.alg === "bnb") out.push(["search nodes", s.tree.explored], ["pruned", s.tree.pruned], ["incumbent", s.tree.best == null ? "—" : fmtVal(s.tree.best)]);
    if (V.alg === "td_dp") out.push(["width", s.td.width], ["table entries", `${s.td.processed.toLocaleString()} / ${s.td.states.toLocaleString()}`], ["bags done", `${s.td.done.size} / ${s.td.bags.length}`]);
    if (V.alg === "matching") out.push([weighted() ? "paid (lower bound)" : "|M| (lower bound)", fmtVal(+(+s.lb).toFixed(3))]);
    if (V.alg === "lp_round" || (V.alg === "nt_flow" && s.flow.nonbip)) out.push(["LP value", s.lpValue == null ? "—" : fmtVal(+s.lpValue.toFixed(3))]);
    if (V.alg === "nt_flow" && s.flow.bip) out.push(["flow = matching", fmtVal(s.flow.value)], ["phase", s.flow.phase]);
    if (V.alg === "greedy") out.push(["picks", s.picks.length]);
    if (tr.result && V.step >= tr.events.length) out.push(["certified optimal", tr.result.proved ? "yes" : "no"]);
    $("#visStats").innerHTML = out.map(([a, b]) => `<div><b>${b}</b><span>${a}</span></div>`).join("");
  }

  // -------------------------------------------------------------- panels
  function drawPanel() {
    const s = V.st, box = $("#visPanel"), title = $("#visPanelTitle");
    box.innerHTML = "";
    if (V.alg === "bnb") { title.textContent = "Search tree"; return drawTree(box, s); }
    if (V.alg === "td_dp") { title.textContent = "Tree decomposition · one table per bag"; return drawBags(box, s); }
    if (V.alg === "nt_flow" && s.flow.bip) { title.textContent = "Flow network s → L → R → t"; return drawFlow(box, s); }
    if (V.alg === "lp_round" || (V.alg === "nt_flow" && s.flow.nonbip)) { title.textContent = "LP relaxation"; drawLp(box, s); if (s.flow.nonbip) drawPicks(box, s, "Greedy on the ½-kernel"); return; }
    if (V.alg === "matching") { title.textContent = weighted() ? "Local-ratio payments" : "Maximal matching"; return drawPays(box, s); }
    title.textContent = "Greedy picks"; drawPicks(box, s);
  }
  function drawPicks(box, s, heading) {
    if (heading) box.insertAdjacentHTML("beforeend", `<h4 class="mini-title">${heading}</h4>`);
    if (!s.picks.length) { box.insertAdjacentHTML("beforeend", '<p class="muted tiny">No picks yet.</p>'); return; }
    const rows = s.picks.map((p, i) => `<tr class="${i === s.picks.length - 1 ? "cur" : ""}"><td>${i + 1}</td><td>${nm(p.v)}</td><td>${p.degree}</td>${p.weight != null ? `<td>${fmtVal(p.weight)}</td><td>${p.score.toFixed(2)}</td>` : ""}</tr>`).join("");
    box.insertAdjacentHTML("beforeend", `<div class="vtable"><table><tr><th>#</th><th>vertex</th><th>new edges</th>${weighted() ? "<th>cost</th><th>ratio</th>" : ""}</tr>${rows}</table></div>`);
    box.querySelector("tr.cur")?.scrollIntoView({ block: "nearest" });
  }
  function drawPays(box, s) {
    const rows = s.pays.map((p, i) => p.t === "match"
      ? `<tr class="${i === s.pays.length - 1 ? "cur" : ""}"><td>${i + 1}</td><td>${nm(p.u)}–${nm(p.v)}</td><td>both taken</td></tr>`
      : `<tr class="${i === s.pays.length - 1 ? "cur" : ""}"><td>${i + 1}</td><td>${nm(p.u)}–${nm(p.v)}</td><td>pay ${fmtVal(+p.amount.toFixed(3))} · left ${fmtVal(+p.left_u.toFixed(3))} / ${fmtVal(+p.left_v.toFixed(3))}</td></tr>`).join("");
    box.innerHTML = s.pays.length ? `<div class="vtable"><table><tr><th>#</th><th>edge</th><th>action</th></tr>${rows}</table></div>` : '<p class="muted tiny">Edges are scanned in order; matched edges appear here.</p>';
    box.querySelector("tr.cur")?.scrollIntoView({ block: "nearest" });
  }
  function drawLp(box, s) {
    if (!s.x) { box.insertAdjacentHTML("beforeend", '<p class="muted tiny">The LP has not been solved yet.</p>'); return; }
    const c = [0, 0, 0]; s.x.forEach((x) => c[x < 0.25 ? 0 : x > 0.75 ? 2 : 1]++);
    const mx = Math.max(...c, 1);
    box.insertAdjacentHTML("beforeend", `<div class="lpbars">${["x = 0", "x = ½", "x = 1"].map((lab, i) => `<div class="lpb"><span>${lab}</span><div class="lpt"><i style="width:${(c[i] / mx) * 100}%" class="b${i}"></i></div><b>${c[i]}</b></div>`).join("")}</div>
      <p class="tiny">LP value <b>${fmtVal(+s.lpValue.toFixed(3))}</b> ≤ OPT ≤ rounded cover. Every vertex is 0, ½ or 1 because the vertex-cover polytope's corners are half-integral.</p>`);
  }
  function drawFlow(box, s) {
    const L = s.flow.left, R = s.flow.right, n = Math.max(L.length, R.length);
    const Wd = 600, row = Math.max(16, Math.min(30, 420 / Math.max(n, 1))), Hd = Math.max(200, n * row + 50);
    const svg = el("svg", { viewBox: `0 0 ${Wd} ${Hd}`, class: "flow-svg" }, box);
    const ly = (i, len) => 25 + (i + 0.5) * ((Hd - 50) / len);
    const P = {}; L.forEach((v, i) => (P["L" + v] = [200, ly(i, L.length)])); R.forEach((v, i) => (P["R" + v] = [400, ly(i, R.length)]));
    const S = [50, Hd / 2], T = [550, Hd / 2];
    const onPath = new Set(); const pth = s.flow.path || [];
    for (let i = 0; i + 1 < pth.length; i++) onPath.add(pth[i][0] + pth[i][1] + ">" + pth[i + 1][0] + pth[i + 1][1]);
    const matchedL = s.flow.matchL, matchedR = new Map([...matchedL].map(([a, b]) => [b, a]));
    for (const [a, b] of V.tr.kernel.edges) {
      const [la, rb] = P["L" + a] && P["R" + b] ? [a, b] : [b, a];
      if (!P["L" + la] || !P["R" + rb]) continue;
      const m = matchedL.get(la) === rb, hot = onPath.has(`L${la}>R${rb}`) || onPath.has(`R${rb}>L${la}`);
      el("line", { class: "fe" + (m ? " m" : "") + (hot ? " hot" : ""), x1: P["L" + la][0], y1: P["L" + la][1], x2: P["R" + rb][0], y2: P["R" + rb][1] }, svg);
    }
    L.forEach((v) => el("line", { class: "fe st" + (matchedL.has(v) ? " used" : ""), x1: S[0], y1: S[1], x2: P["L" + v][0], y2: P["L" + v][1] }, svg));
    R.forEach((v) => el("line", { class: "fe st" + (matchedR.has(v) ? " used" : ""), x1: P["R" + v][0], y1: P["R" + v][1], x2: T[0], y2: T[1] }, svg));
    if (pth.length) {
      el("line", { class: "fe hot", x1: S[0], y1: S[1], x2: P[pth[0][0] + pth[0][1]][0], y2: P[pth[0][0] + pth[0][1]][1] }, svg);
      const last = pth[pth.length - 1]; el("line", { class: "fe hot", x1: P[last[0] + last[1]][0], y1: P[last[0] + last[1]][1], x2: T[0], y2: T[1] }, svg);
    }
    const node = (xy, label, cls) => { const g = el("g", { class: "fn " + cls, transform: `translate(${xy[0]} ${xy[1]})` }, svg); el("circle", { r: 9 }, g); el("text", { x: cls.includes("R") ? 14 : -14, y: 4, "text-anchor": cls.includes("R") ? "start" : "end" }, g).textContent = label; };
    node(S, "s", "src"); node(T, "t", "R src");
    L.forEach((v) => node(P["L" + v], V.names[v], "L" + (s.cover.has(v) ? " in" : "") + (s.flow.reachL && s.flow.reachL.has(v) ? " z" : "")));
    R.forEach((v) => node(P["R" + v], V.names[v], "R" + (s.cover.has(v) ? " in" : "") + (s.flow.reachR && s.flow.reachR.has(v) ? " z" : "")));
    el("text", { class: "fcap", x: 200, y: 14, "text-anchor": "middle" }, svg).textContent = "L";
    el("text", { class: "fcap", x: 400, y: 14, "text-anchor": "middle" }, svg).textContent = "R";
    if (s.flow.reachL) box.insertAdjacentHTML("beforeend", '<p class="tiny">Shaded = reachable from s in the residual network (Z). Cover = L∖Z ∪ R∩Z.</p>');
  }
  function treeLayout(nodes, rootIds, childrenOf) {
    const pos = new Map(); let leaf = 0;
    const walk = (id, d) => {
      const ch = childrenOf(id);
      if (!ch.length) { pos.set(id, [leaf++, d]); return; }
      ch.forEach((c) => walk(c, d + 1));
      const xs = ch.map((c) => pos.get(c)[0]);
      pos.set(id, [(Math.min(...xs) + Math.max(...xs)) / 2, d]);
    };
    rootIds.forEach((r) => walk(r, 0));
    return { pos, leaves: Math.max(leaf, 1) };
  }
  function drawTree(box, s) {
    const T = s.tree;
    if (!T.order.length) { box.innerHTML = '<p class="muted tiny">The search tree grows here, one node per recursive call.</p>'; return; }
    const { pos, leaves } = treeLayout(T.nodes, [T.order[0]], (id) => T.nodes.get(id).children);
    const depth = Math.max(...[...pos.values()].map((p) => p[1]));
    const dx = 26, dy = 46, Wd = Math.max(560, leaves * dx + 40), Hd = depth * dy + 60;
    const wrap = document.createElement("div"); wrap.className = "tree-scroll"; box.appendChild(wrap);
    const svg = el("svg", { viewBox: `0 0 ${Wd} ${Hd}`, width: Wd, height: Hd, class: "bnb-svg" }, wrap);
    const step = Math.min(70, (Wd - 60) / Math.max(1, leaves - 1));  // centred, never wider than needed
    const X = (id) => Wd / 2 + (pos.get(id)[0] - (leaves - 1) / 2) * step, Y = (id) => 24 + pos.get(id)[1] * dy;
    for (const id of T.order) {
      const nd = T.nodes.get(id);
      if (!nd.parent) continue;
      el("line", { class: "tl" + (nd.branch === "take" ? " take" : " nb"), x1: X(nd.parent), y1: Y(nd.parent), x2: X(id), y2: Y(id) }, svg);
      if (leaves < 40 && nd.via != null) el("text", { class: "tlab", x: (X(nd.parent) + X(id)) / 2 + (nd.branch === "take" ? -4 : 4), y: (Y(nd.parent) + Y(id)) / 2, "text-anchor": nd.branch === "take" ? "end" : "start" }, svg).textContent = (nd.branch === "take" ? "+" : "N(") + (V.names[nd.via] ?? nd.via) + (nd.branch === "take" ? "" : ")");
    }
    for (const id of T.order) {
      const nd = T.nodes.get(id);
      const g = el("g", { class: "tn " + nd.status + (id === T.current ? " cur" : ""), transform: `translate(${X(id)} ${Y(id)})` }, svg);
      el("circle", { r: nd.status === "best" ? 9 : 7 }, g);
      if (nd.status === "pruned") el("path", { class: "x", d: "M-4,-4 L4,4 M4,-4 L-4,4" }, g);
      if (nd.status === "best") el("text", { class: "star", y: 4, "text-anchor": "middle" }, g).textContent = "★";
    }
    box.insertAdjacentHTML("beforeend", `<div class="legend-inline tiny"><span><i class="tlg take"></i>take v</span><span><i class="tlg nb"></i>take N(v)</span><span><i class="lg-node"></i>explored</span><span>✕ pruned</span><span>★ new incumbent</span></div>`);
    const cur = wrap.querySelector(".tn.cur"); if (cur) { const bb = X(T.current); wrap.scrollLeft = Math.max(0, bb - wrap.clientWidth / 2); }
  }
  function drawBags(box, s) {
    const td = s.td;
    if (!td.bags.length) { box.innerHTML = '<p class="muted tiny">The decomposition appears here.</p>'; return; }
    const parent = td.parent || {}; const kids = new Map(td.bags.map((_, i) => [i, []]));
    let roots = [];
    if (td.order.length) { for (const [c, p] of Object.entries(parent)) { if (p == null) roots.push(+c); else kids.get(p).push(+c); } }
    else { // before the DP fixes a root: root the tree at bag 0
      const adj = new Map(td.bags.map((_, i) => [i, []])); td.edges.forEach(([a, b]) => { adj.get(a).push(b); adj.get(b).push(a); });
      const seen = new Set([0]), q = [0]; roots = [0];
      while (q.length) { const u = q.shift(); for (const w of adj.get(u)) if (!seen.has(w)) { seen.add(w); kids.get(u).push(w); q.push(w); } }
    }
    const { pos, leaves } = treeLayout(null, roots, (id) => kids.get(id));
    const depth = Math.max(0, ...[...pos.values()].map((p) => p[1]));
    const bw = 104, dy = 70, Wd = Math.max(560, leaves * (bw + 12) + 20), Hd = depth * dy + 70;
    const wrap = document.createElement("div"); wrap.className = "tree-scroll"; box.appendChild(wrap);
    const svg = el("svg", { viewBox: `0 0 ${Wd} ${Hd}`, width: Wd, height: Hd, class: "bag-svg" }, wrap);
    const X = (id) => 10 + bw / 2 + pos.get(id)[0] * ((Wd - bw - 20) / Math.max(1, leaves - 1)), Y = (id) => 28 + pos.get(id)[1] * dy;
    for (const [p, cs] of kids) for (const c of cs) if (pos.has(p) && pos.has(c)) el("line", { class: "tl", x1: X(p), y1: Y(p), x2: X(c), y2: Y(c) }, svg);
    const maxB = Math.max(...td.bags.map((b) => b.length));
    for (const [id] of pos) {
      const bag = td.bags[id], st = td.chosen.has(id) ? "chosen" : td.done.has(id) ? "done" : "todo";
      const g = el("g", { class: `bag ${st}` + (id === td.current ? " cur" : ""), transform: `translate(${X(id)} ${Y(id)})` }, svg);
      el("rect", { x: -bw / 2, y: -18, width: bw, height: 36, rx: 7 }, g);
      el("rect", { class: "tbar", x: -bw / 2 + 4, y: 11, height: 4, rx: 2, width: (bw - 8) * (bag.length / Math.max(1, maxB)) }, g);
      const names = bag.map((v) => String(V.names[v] ?? v));
      let txt = ""; // fit the box: about 14 monospace characters
      for (const nmv of names) { const nxt = txt ? txt + "," + nmv : nmv; if (nxt.length > 14) { txt = (txt || nmv.slice(0, 13)) + "…"; break; } txt = nxt; }
      el("text", { class: "bt", y: -3, "text-anchor": "middle" }, g).textContent = txt;
      el("text", { class: "bs", y: 9, "text-anchor": "middle" }, g).textContent = `2^${bag.length} = ${1 << bag.length}`;
      const title = el("title", {}, g); title.textContent = `{${names.join(", ")}}`;
    }
    box.insertAdjacentHTML("beforeend", '<div class="legend-inline tiny"><span><i class="tlg todo"></i>not yet</span><span><i class="tlg done"></i>table filled</span><span><i class="tlg chosen"></i>traceback chose</span><span>bar = bag size (sets the 2^|bag| table)</span></div>');
  }

  // ------------------------------------------------------------ playback
  function stop() { V.playing = false; clearTimeout(V.timer); updateControls(); }
  function tick() {
    if (!V.playing || !V.tr) return;
    if (V.step >= V.tr.events.length) { stop(); return; }
    goTo(V.step + 1);
    V.timer = setTimeout(tick, 900 / V.speed);
  }
  function play() {
    if (!V.tr) return;
    if (V.playing) return stop();
    if (V.step >= V.tr.events.length) goTo(0);
    V.playing = true; updateControls(); tick();
  }

  function init(meta) {
    seg($("#visAlgo"), ORDER.map((a) => [a, a]), V.alg, (a) => { V.alg = a; stop(); load(); });
    $$("#visAlgo button").forEach((b) => { if (b.dataset.val === "ilp") { b.classList.add("blackbox"); b.title = "HiGHS is a compiled black box: not traceable"; } else b.title = ALGO_NAMES[b.dataset.val]; });
    $("#visFirst").onclick = () => { stop(); goTo(0); };
    $("#visPrev").onclick = () => { stop(); goTo(V.step - 1); };
    $("#visNext").onclick = () => { stop(); goTo(V.step + 1); };
    $("#visLast").onclick = () => { stop(); goTo(Infinity); };
    $("#visPlay").onclick = play;
    $("#visScrub").oninput = (e) => { stop(); goTo(+e.target.value); };
    $("#visSpeed").onchange = (e) => (V.speed = +e.target.value);
    document.addEventListener("keydown", (e) => {
      if (!$("#tab-visual").classList.contains("active")) return;
      const tag = (e.target.tagName || "").toLowerCase();
      if (["input", "textarea", "select"].includes(tag) && e.target.type !== "range") return;
      if (e.key === " ") { e.preventDefault(); play(); }
      else if (e.key === "ArrowRight") { e.preventDefault(); stop(); goTo(V.step + 1); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); stop(); goTo(V.step - 1); }
      else if (e.key === "Home") { stop(); goTo(0); }
      else if (e.key === "End") { stop(); goTo(Infinity); }
    });
    renderTheory(); updateControls();
  }
  function open(alg) {
    if (alg && alg !== V.alg) { V.alg = alg; setSeg($("#visAlgo"), alg); }
    stop(); load();
  }
  window.Visualiser = { init, open, state: V };
})();
