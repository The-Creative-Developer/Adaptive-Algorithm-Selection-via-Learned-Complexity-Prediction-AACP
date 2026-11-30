/* Learning tab: record races, collect practice races, retrain, evaluate, switch selectors. */
(() => {
  "use strict";
  const { $, $$, esc, api, toast, busy, seg, setSeg, algoColor, fmtMs, fmtVal, TASKS } = window.AACP;
  const L = { st: null, timer: null, task: "certified", inited: false };
  const KIND = { vertex_cover: "vertex cover", independent_set: "independent set", clique: "clique" };
  const WFEAT = new Set(["w_cv", "w_deg_corr", "w_max_ratio"]);
  const pct = (x) => (x == null ? "—" : (100 * x).toFixed(0) + "%");
  const pct1 = (x) => (x == null ? "—" : (100 * x).toFixed(2) + "%");

  async function refresh() {
    try { L.st = await api("/api/learning"); } catch (e) { toast(e.message, "err"); return; }
    render();
    const running = (L.st.collect && L.st.collect.status === "running") || (L.st.train && L.st.train.status === "running");
    clearTimeout(L.timer);
    if (running) L.timer = setTimeout(refresh, 900);
  }

  function render() {
    const s = L.st, sm = s.summary;
    $("#lnKpis").innerHTML = [[sm.complete, "complete races"], [sm.weighted, "weighted"],
      [Object.entries(sm.by_kind).map(([k, v]) => `${v} ${KIND[k] || k}`).join(" · ") || "—", "by problem"]]
      .map(([v, l], i) => `<div${i === 2 ? ' class="wide"' : ""}><b>${esc(String(v))}</b><span>${l}</span></div>`).join("");
    $("#lnRecord").checked = !!s.settings.recording;
    $("#lnDir").textContent = s.state_dir;
    $("#lnRecent").innerHTML = s.recent.length
      ? "<tr><th>when</th><th>problem</th><th>kernel</th><th>winner (prove optimal)</th></tr>" + s.recent.map((r) =>
          `<tr><td class="mono">${new Date(r.t * 1000).toLocaleTimeString()}</td><td>${esc(KIND[r.kind] || r.kind)}${r.weighted ? " · w" : ""}<span class="muted"> · ${r.source === "studio" ? "Studio" : "practice"}</span></td>
           <td class="mono">${r.n} / ${r.m}</td><td style="color:${r.winner ? algoColor(r.winner) : "inherit"}">${r.winner || (r.complete ? "none in budget" : "partial race")}</td></tr>`).join("")
      : `<tr><td class="muted">No races yet. Race a problem in the Studio (all seven algorithms selected), or collect practice races.</td></tr>`;

    const c = s.collect, cbusy = c && c.status === "running";
    $("#lnCollect").disabled = cbusy; $("#lnCollectCancel").hidden = !cbusy;
    $("#lnCollectProg").hidden = !c;
    if (c) {
      $("#lnCollectProg i").style.width = `${(100 * c.done) / c.count}%`;
      const last = c.last ? ` Last: ${esc(KIND[c.last.kind])} on ${esc(c.last.family)} (n ${c.last.n}) → ${esc(c.last.winner || "no proof in budget")}.` : "";
      $("#lnCollectText").innerHTML = cbusy ? `Racing ${c.done + 1} of ${c.count}: ${esc(c.current || "…")}.${last}`
        : c.status === "done" ? `Collected ${c.done} races.${last}` : c.status === "cancelled" ? `Cancelled after ${c.done} races.` : `Error: ${esc(c.error || "")}`;
    }

    const t = s.train, tbusy = t && t.status === "running";
    $("#lnRetrain").disabled = tbusy || !sm.complete;
    $("#lnTrainProg").hidden = !t || t.status === "done";
    if (t) {
      $("#lnTrainProg i").style.width = `${Math.round(100 * (t.progress || 0))}%`;
      $("#lnTrainText").textContent = tbusy ? `${t.reason}: ${t.stage}…` : t.status === "error" ? `Error: ${t.error}` : "";
    }
    setSeg($("#lnEmph"), String(s.settings.emphasis ?? 3));

    const act = s.active, has = !!s.retrained;
    $$("#lnActive button").forEach((b) => {
      b.disabled = b.dataset.val === "retrained" && !has;
      if (b.dataset.val === "retrained") b.textContent = has ? `Retrained (${s.retrained.n_races} races)` : tbusy ? "Retrained (training…)" : "Retrained (none yet)";
    });
    setSeg($("#lnActive"), act.name);
    $("#lnActiveNote").innerHTML = act.name === "retrained"
      ? `Live analysis in the Studio now uses the selector retrained on <b>${act.n_races}</b> of your races (${act.n_weighted} weighted), with three extra features describing vertex costs.`
      : "Live analysis uses the original benchmark-only selector." + (has ? " Switch to compare." : "");
    renderEval(); renderModel();
  }

  function cell(before, after, fmt, higherBetter) {
    if (before == null || after == null) return `<td class="mono">${fmt(before)} → ${fmt(after)}</td>`;
    const d = after - before, better = higherBetter ? d > 1e-9 : d < -1e-9, worse = higherBetter ? d < -1e-9 : d > 1e-9;
    return `<td class="mono">${fmt(before)} → <b class="${better ? "up" : worse ? "down" : ""}">${fmt(after)}</b></td>`;
  }
  function renderEval() {
    const ev = L.st.evaluation, box = $("#lnEvalBody");
    if (!ev) { box.innerHTML = `<p class="muted">Retrain to see a before/after comparison. It needs at least 6 complete races.</p>`; return; }
    if (ev.error) { box.innerHTML = `<p class="muted">${esc(ev.error)}</p>`; return; }
    const T = ev.tasks[L.task], isRatio = L.task === "budgeted";
    const costFmt = (v) => (v == null ? "—" : isRatio ? "×" + v.toFixed(3) : fmtMs(v * 1000));
    const rows = ["all", "weighted", "unweighted"].map((k) => {
      const e = T[k];
      if (!e || !e.n) return `<tr><td>${k}</td><td colspan="5" class="muted">no races</td></tr>`;
      return `<tr><td>${k}</td><td class="mono">${e.n}</td>${cell(e.before.accuracy, e.after.accuracy, pct, true)}${cell(e.before.mean_cost, e.after.mean_cost, costFmt, false)}
        ${cell(e.before.failures, e.after.failures, (x) => (x == null ? "—" : x), false)}${cell(e.before.gap_closed, e.after.gap_closed, pct, true)}
        <td class="mono muted">${costFmt(e.always_bnb.mean_cost)} / ${costFmt(e.oracle_cost)}</td></tr>`;
    }).join("");
    const all = T.all, bc = ev.benchmark_check;
    let verdict = "";
    if (all && all.n) {
      const dA = all.after.accuracy - all.before.accuracy, dC = all.after.mean_cost - all.before.mean_cost;
      verdict = Math.abs(dA) < 1e-9 && Math.abs(dC) < 1e-12
        ? `Retraining changed <b>none</b> of the ${all.n} held-out picks. With ${ev.n_races} races the trees cannot split on them yet (every leaf needs ≥ 5 examples), so collect more races or raise their weight.`
        : `On races it never saw, the retrained selector's accuracy went <b>${pct(all.before.accuracy)} → ${pct(all.after.accuracy)}</b> and its mean ${isRatio ? "ratio" : "PAR10 time"} ${costFmt(all.before.mean_cost)} → ${costFmt(all.after.mean_cost)} (${dC < 0 ? "better" : dC > 0 ? "worse" : "unchanged"}).${ev.n_races < 30 ? ` With only ${ev.n_races} races these numbers are noisy: one race is ${(100 / all.n).toFixed(0)} points of accuracy.` : ""}`;
    }
    const bcLine = bc ? `Benchmark check (5-fold CV of the regret tree, "prove optimal"): gap closed <b>${pct1(bc.gap_closed_without)} → ${pct1(bc.gap_closed_with)}</b> ${bc.gap_closed_with + 1e-9 < bc.gap_closed_without ? "<span class='down'>(adding your races cost some benchmark performance)</span>" : "(no loss on the original benchmark)"}.` : "";
    box.innerHTML = `<p class="ln-verdict">${verdict}</p>
      <div class="hist-wrap"><table class="hist ln-eval"><tr><th>races</th><th>n</th><th>picks the winner</th><th>mean ${isRatio ? "ratio" : "PAR10 time"}</th><th>failed picks</th><th>gap closed</th><th>always bnb / oracle</th></tr>${rows}</table></div>
      <p class="tiny">${bcLine}</p>
      <p class="tiny muted">${ev.k}-fold cross-validation over ${ev.n_races} races, each predicted by a model trained without it (benchmark + the other races, weight ${ev.emphasis}×). "Before" is the benchmark-only selector. Gap closed compares against always running bnb (0%) and the per-race oracle (100%). Races where no algorithm reached the goal are skipped. Times are wall-clock and vary slightly between runs.</p>`;
  }
  function renderModel() {
    const r = L.st.retrained, box = $("#lnModel");
    if (!r) { box.innerHTML = `<p class="muted">Nothing yet. Retrain first.</p>`; return; }
    const u = r.usage[L.task] || {};
    const chips = Object.entries(u).filter(([, v]) => v >= 0.005).slice(0, 8).map(([f, v]) => `<span class="schip${WFEAT.has(f) ? " wf" : ""}">${esc(f)} ${(100 * v).toFixed(0)}%</span>`).join("");
    const usesW = Object.keys(u).some((f) => WFEAT.has(f));
    box.innerHTML = `<p>${usesW ? "The retrained tree <b>does split on vertex-cost features</b> (highlighted): it has learned that costs change which algorithm wins." : "The retrained tree does not split on the vertex-cost features (yet): with the current races, structure alone still explains the winners best."}</p>
      <div class="schips">${chips}</div><p class="tiny muted">Share of the tree's total regret reduction contributed by each feature, for the “${esc(TASKS[L.task].label)}” goal.</p>
      <pre class="ln-tree">${esc(r.trees[L.task])}</pre>`;
  }

  function init() {
    if (L.inited) return; L.inited = true;
    seg($("#lnWeights"), [["weighted", "weighted"], ["mixed", "mixed"], ["unit", "unit"]], "weighted", () => {});
    seg($("#lnKinds"), [["vertex_cover", "vertex cover"], ["all", "all three"]], "all", () => {});
    seg($("#lnEmph"), [["1", "1×"], ["3", "3×"], ["10", "10×"]], "3", () => {});
    seg($("#lnActive"), [["benchmark", "Benchmark selector"], ["retrained", "Retrained"]], "benchmark", (v) =>
      busy($("#lnActive"), async () => { L.st = await api("/api/learning/activate", { selector: v }); render(); window.dispatchEvent(new Event("aacp:selector")); }));
    seg($("#lnEvalTask"), Object.entries(TASKS).map(([k, t]) => [k, t.label]), L.task, (t) => { L.task = t; renderEval(); renderModel(); });
    $("#lnCount").oninput = (e) => ($("#lnCountOut").textContent = e.target.value);
    $("#lnRecord").onchange = async (e) => { try { L.st = await api("/api/learning/settings", { recording: e.target.checked }); render(); } catch (err) { toast(err.message, "err"); } };
    $("#lnForget").onclick = () => {
      if (!confirm("Delete every recorded race and the retrained selector? This cannot be undone.")) return;
      busy($("#lnForget"), async () => { L.st = await api("/api/learning/forget", {}); render(); window.dispatchEvent(new Event("aacp:selector")); });
    };
    $("#lnCollect").onclick = (e) => busy(e.currentTarget, async () => {
      L.st = await api("/api/learning/collect", { count: +$("#lnCount").value, budget: +$("#lnBudget").value,
        weights: $("#lnWeights [aria-checked=true]").dataset.val, kinds: $("#lnKinds [aria-checked=true]").dataset.val });
      render(); refresh();
    });
    $("#lnCollectCancel").onclick = async () => { try { L.st = await api("/api/learning/collect/cancel", {}); render(); } catch (e) { toast(e.message, "err"); } };
    $("#lnRetrain").onclick = (e) => busy(e.currentTarget, async () => {
      L.st = await api("/api/learning/retrain", { emphasis: +$("#lnEmph [aria-checked=true]").dataset.val });
      render(); refresh();
    });
  }
  function open() { init(); refresh(); }
  window.Learning = { open, refresh };
})();
