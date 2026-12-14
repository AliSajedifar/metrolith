/* Read-only display. The Python engine supplies the decisions and paired bounds. */
(() => {
  "use strict";
  const get = id => document.getElementById(id);
  const study = JSON.parse(get("evidence").textContent);
  if (!study) return;
  const {metrics} = study.settings;
  const groups = study.summary.groups;
  const paired = metrics.length > 1;
  const fmt = n => n == null ? "—" : n.toFixed(2);
  const signed = n => (n > 0 ? "+" : "") + fmt(n);
  const pct = n => n == null ? "—" : (100 * n).toFixed(1) + "%";
  const range = (l, h, show = fmt) => l === h ? show(l) : show(l) + " to " + show(h);
  const text = s => s.replaceAll("_", " ");
  function mobileLabels(tr, labels) {
    Array.from(tr.children).forEach((cell, i) => { cell.dataset.label = labels[i]; });
  }
  const brief = i => study.commits[i][0].slice(0, 10);
  const date = i => {
    const seconds = study.commits[i][1];
    const d = new Date(seconds * 1000);
    return seconds == null || Number.isNaN(d.valueOf()) ? "Date unavailable" : d.toISOString().slice(0, 10);
  };
  function el(tag, value, cls) {
    const e = document.createElement(tag);
    if (value != null) e.textContent = value;
    if (cls) e.className = cls;
    return e;
  }
  function options(id, entries, value) {
    const box = get(id);
    box.replaceChildren();
    for (const [k, label] of entries) {
      const o = el("option", label);
      o.value = String(k);
      box.append(o);
    }
    box.value = String(value);
  }
  function action(label, cls, current, onClick) {
    const button = el("button", null, cls);
    button.type = "button";
    button.title = label;
    button.setAttribute("aria-label", label);
    button.setAttribute("aria-pressed", String(current));
    button.addEventListener("click", onClick);
    return button;
  }
  let group = groups.find(g => g.scored_windows) || groups[0];
  let left = metrics.includes("cognitive") ? "cognitive" : metrics[0];
  let right = metrics.includes("past-edits") && left !== "past-edits" ? "past-edits" : metrics.find(m => m !== left);
  let budget = Math.max(0, study.budgets.findIndex(b => b.k === 10));
  let windows, cut = 0, page = 0;
  const pageSize = 15;

  function gap(result) {
    if (!result) return null;
    if (!paired) {
      const p = result.policies[left];
      return {difference: p.hits_low, low: p.hits_low, high: p.hits_high, difference_mcse: p.hits_mcse};
    }
    const r = result.pairs.find(x => (x.left === left && x.right === right) || (x.right === left && x.left === right));
    return r.left === left ? r : {
      difference: -r.difference, low: -r.high, high: -r.low, difference_mcse: r.difference_mcse,
      wins: r.losses, losses: r.wins, ties: r.ties, unresolved: r.unresolved
    };
  }
  function mark(r, scale) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 300 24");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("aria-hidden", "true");
    function stroke(x1, y1, x2, y2, color, width) {
      const line = document.createElementNS(ns, "line");
      for (const [k, v] of Object.entries({x1, y1, x2, y2, stroke: color, "stroke-width": width})) {
        line.setAttribute(k, String(v));
      }
      svg.append(line);
    }
    const zero = paired ? 150 : 3;
    const pos = n => zero + n / scale * (297 - zero);
    stroke(0, 12, 300, 12, "#dce6e8", 1);
    stroke(zero, 0, zero, 24, "#8ca2a7", 1);
    if (!r) return svg;
    stroke(zero, 12, pos(r.difference), 12, r.difference < 0 ? "#cb773f" : "#11937c", 13);
    if (r.high !== r.low || r.difference === 0) {
      stroke(pos(r.low), 12, pos(r.high), 12, "#132d36", 2);
      for (const end of [r.low, r.high]) stroke(pos(end), 5, pos(end), 19, "#132d36", 1.8);
    }
    return svg;
  }
  function maximum(values) {
    return values.reduce((n, r) => r ? Math.max(n, Math.abs(r.low), Math.abs(r.high)) : n, 0) || 1;
  }
  function sync(id, selected) {
    Array.from(get(id).children).forEach((node, i) => {
      if (node.tagName === "BUTTON") node.setAttribute("aria-pressed", String(i === selected));
    });
  }
  function comparison() {
    get("comparison-title").textContent = paired ? "Which ranking found more edits?" : "Expected hits by budget";
    const subject = paired ? left + " minus " + right : left;
    get("compare-hint").textContent = `Mean hits for ${subject} across ${group.scored_windows} nonempty windows. Choose a bar to inspect its budget.`;
    const results = group.results.map(gap);
    const scale = maximum(results);
    const axis = el("div");
    const bSide = el("span", paired ? "← B" : "0", "b");
    const aSide = el("span", "A →", "a");
    if (paired) bSide.append(el("span", " · " + right, "wide"));
    aSide.prepend(el("span", left + " · ", "wide"));
    axis.append(bSide, aSide);
    get("axis").replaceChildren(el("span", "Budget"), axis, el("span", paired ? "Gap" : "Hits"));
    const chart = get("chart");
    chart.replaceChildren();
    if (!results.length) chart.append(el("p", "No eligible functions in this population."));
    results.forEach((r, i) => {
      const label = study.budgets[i].label;
      const title = `${label}, ${paired ? "gap" : "hits"} ${signed(r.difference)}, bounds ${range(r.low, r.high)}`;
      const button = action(title, "mark", i === budget, () => chooseBudget(i));
      button.append(el("span", label), mark(r, scale), el("strong", paired ? signed(r.difference) : fmt(r.difference), r.difference < 0 ? "b" : "a"));
      chart.append(button);
    });
    get("chart-key").textContent = `Bars show observed hits${paired ? " as a difference" : ""}. Dark whiskers bound unknown outcomes. Each side spans ${fmt(scale)} hits.`;
  }
  function focus() {
    get("focus-label").textContent = study.budgets[budget].label;
    const result = group.results[budget];
    const r = gap(result);
    get("focus-value").textContent = r ? (paired ? signed(r.difference) : fmt(r.difference)) : "—";
    get("focus-value").className = r && r.difference < 0 ? "b" : "a";
    const facts = get("focus-facts");
    facts.replaceChildren();
    if (!r) {
      get("focus-note").textContent = "No eligible observations.";
      return;
    }
    let note = "Mean observed hits";
    if (paired) {
      if (r.low > 0) note = "More hits for " + left;
      else if (r.high < 0) note = "More hits for " + right;
      else if (r.low === r.high) note = "Equal expected hits";
      else note = "Unknown outcomes could change the result";
    }
    get("focus-note").textContent = `${note}. Bounds ${range(r.low, r.high)}.`;
    for (const m of paired ? [left, right] : [left]) {
      const s = result.policies[m];
      const block = el("div", null, "fact");
      block.append(el("strong", `${m} · ${fmt(s.hits_low)} hits`, m === left ? "a" : "b"),
        el("span", `${fmt(s.selected)} functions · ${fmt(s.nloc)} NLOC`));
      facts.append(block);
    }
    if (paired) facts.append(el("p", `A wins ${r.wins} · B wins ${r.losses} · Ties ${r.ties} · Unresolved ${r.unresolved}`, "caption"));
    const sampled = [left, right].some(m => result.policies[m]?.sampled_windows);
    if (sampled) {
      const error = r.difference_mcse == null ? "unavailable with one draw" : r.difference_mcse.toFixed(4) + " hits";
      facts.append(el("p", `Monte Carlo standard error · ${error} from tie sampling alone.`, "caption"));
    }
  }
  function rankings() {
    const body = get("rankings");
    body.replaceChildren();
    const result = group.results[budget];
    get("policy-note").textContent = `${study.budgets[budget].label} · Means across nonempty windows. Cost used is a percentage of the entire eligible cohort.`;
    if (!result) {
      get("policy-note").textContent = "No eligible observations.";
      return;
    }
    const ordered = metrics.slice().sort((x, y) => result.policies[y].hits_low - result.policies[x].hits_low);
    for (const m of ordered) {
      const p = result.policies[m];
      const tr = el("tr");
      const label = el("td", m, m === left ? "a" : m === right ? "b" : "");
      const error = p.hits_mcse == null ? "n/a" : p.hits_mcse.toFixed(4);
      label.append(el("small", p.sampled_windows ? `Sampled · MCSE ${error}` : "Exact ties"));
      tr.append(label);
      for (const value of [
        fmt(p.selected), fmt(p.nloc), fmt(p.cost_pct) + "%", range(p.hits_low, p.hits_high),
        range(p.precision_low, p.precision_high, pct), pct(p.observed_recall)
      ]) tr.append(el("td", value));
      mobileLabels(tr, ["", "Functions", "NLOC", "Cost used", "Expected hits", "Precision", "Observed recall"]);
      body.append(tr);
    }
  }
  function timeline() {
    const line = get("timeline");
    line.replaceChildren();
    const results = windows.map(w => gap(w.results[budget]));
    const scale = maximum(results);
    results.forEach((r, i) => {
      const sha = brief(windows[i].cut);
      const value = r ? (paired ? signed(r.difference) : fmt(r.difference)) : "—";
      const title = `${sha} · ${date(windows[i].cut)} · ${value}`;
      const button = action(title, "cut", i === cut, () => chooseCut(i));
      button.append(el("code", sha), mark(r, scale), el("strong", value, r && r.difference < 0 ? "b" : "a"));
      line.append(button);
    });
  }

  function probability(w, index, m) {
    if (!m || !w.results[budget] || !w.rows[index].scores) return null;
    const p = w.results[budget].policies[m];
    return p.counts[index] / p.denominator;
  }
  function details(row) {
    const cell = el("td");
    const more = el("details");
    const title = el("summary", row.name + row.signature);
    title.append(el("small", `${row.path}:${row.line} · ${row.language}`));
    more.append(title);
    more.append(el("p", text(row.reason)), el("code", study.commits[row.step][0]));
    if (row.basis) more.append(el("p", `Last link · ${text(row.basis)}`));
    if (row.gap) more.append(el("p", `${brief(row.gap.revision)} · ${text(row.gap.reason)}`));
    for (const move of row.moves) {
      more.append(el("p", `${brief(move.step)} · ${text(move.basis)} · ${move.from} → ${move.to}`));
    }
    more.append(el("p", "Cutoff row ID"), el("code", row.id));
    cell.append(more);
    return cell;
  }
  function functions() {
    const w = windows[cut];
    const term = get("search").value.trim().toLowerCase();
    const state = get("state").value;
    const mode = get("membership").value;
    const visible = [];
    w.rows.forEach((r, i) => {
      if (term && ![r.name, r.path, r.signature].some(t => t.toLowerCase().includes(term))) return;
      if (state && r.state !== state) return;
      const a = probability(w, i, left), b = probability(w, i, right);
      if ((mode === "different" && a === b) || (mode === "either" && !a && !b)
          || (mode === "a" && !a) || (mode === "b" && !b)) return;
      visible.push({r, a, b, delta: Math.abs((a || 0) - (b || 0))});
    });
    visible.sort((x, y) => y.delta - x.delta || (y.a || 0) - (x.a || 0));
    const total = visible.length;
    const start = page * pageSize;
    const body = get("functions");
    body.replaceChildren();
    get("a-column").textContent = left;
    get("b-column").textContent = right || "—";
    get("b-column").hidden = !paired;
    for (const {r, a, b} of visible.slice(start, start + pageSize)) {
      const tr = el("tr");
      tr.append(details(r), el("td", r.nloc ?? "—"));
      for (const [m, p] of paired ? [[left, a], [right, b]] : [[left, a]]) {
        const cell = el("td", r.scores ? r.scores[m] : "—");
        cell.append(el("small", p == null ? "Excluded" : pct(p) + " selected"));
        tr.append(cell);
      }
      const stateCell = el("td");
      stateCell.append(el("span", r.state, "pill " + r.state));
      const evidence = el("td");
      const hash = el("code", brief(r.step));
      hash.title = study.commits[r.step][0];
      evidence.append(hash, el("small", date(r.step)));
      tr.append(stateCell, evidence);
      const labels = paired ? [left, right] : [left];
      mobileLabels(tr, ["", "NLOC", ...labels, "Outcome", "Evidence"]);
      body.append(tr);
    }
    get("prev").disabled = page === 0;
    get("next").disabled = start + pageSize >= total;
    get("page-info").textContent = total ? `${start+1}–${Math.min(start+pageSize, total)} of ${total} functions` : "No matching functions";
  }
  function chooseCut(i) {
    cut = i;
    page = 0;
    get("cutoff").value = String(cut);
    sync("timeline", cut);
    const w = windows[cut];
    const period = get("period");
    period.replaceChildren();
    for (const [title, pos] of [["Lookback start", w.start], ["Cutoff", w.cut], ["Follow-up end", w.end]]) {
      const part = el("div", title);
      const code = el("code", `${date(pos)} · ${brief(pos)}`);
      code.title = study.commits[pos][0];
      part.append(code);
      period.append(part);
    }
    get("decision").textContent = w.decision_sha256;
    const c = w.coverage;
    const label = study.budgets[budget].label;
    const g = gap(w.results[budget]);
    const interval = g ? ` · ${paired ? "Paired bounds" : "Hit bounds"} ${range(g.low, g.high)}` : "";
    get("window-note").textContent = `${label} · ${c.eligible} eligible · ${c.edited} edited · ${c.stable} stable · ${c.unknown} unknown · ${c.excluded} excluded${interval}.`
      + (study.filtered ? " Detail filters were applied at export." : "");
    functions();
  }
  function chooseBudget(i) {
    budget = i;
    get("budget").value = String(i);
    sync("chart", i);
    focus();
    rankings();
    timeline();
    chooseCut(cut);
  }
  function refresh() {
    comparison();
    chooseBudget(budget);
  }
  function chooseGroup(i) {
    group = groups[i];
    windows = study.windows.filter(w => w.language === group.language);
    cut = 0;
    options("cutoff", windows.map((w, j) => [j, `${date(w.cut)} · ${brief(w.cut)}`]), cut);
    refresh();
  }
  options("left", metrics.map(m => [m, m]), left);
  options("right", metrics.map(m => [m, m]), right);
  get("right-label").hidden = !paired;
  if (!paired) {
    for (const item of Array.from(get("membership").options)) {
      if (["different", "b", "either"].includes(item.value)) item.remove();
    }
  }
  options("budget", study.budgets.map((b, i) => [i, b.label]), budget);
  options("group", groups.map((g, i) => [i, g.language || "Pooled"]), groups.indexOf(group));
  get("group-label").hidden = groups.length === 1 && !group.language;
  get("group").disabled = groups.length === 1;
  get("left").addEventListener("change", e => {
    if (right === e.target.value) right = left;
    left = e.target.value;
    get("right").value = right;
    refresh();
  });
  get("right").addEventListener("change", e => {
    if (left === e.target.value) left = right;
    right = e.target.value;
    get("left").value = left;
    refresh();
  });
  get("group").addEventListener("change", e => chooseGroup(Number(e.target.value)));
  get("budget").addEventListener("change", e => chooseBudget(Number(e.target.value)));
  get("cutoff").addEventListener("change", e => chooseCut(Number(e.target.value)));
  for (const id of ["search", "state", "membership"]) {
    get(id).addEventListener(id === "search" ? "input" : "change", () => { page = 0; functions(); });
  }
  get("prev").addEventListener("click", () => { page--; functions(); });
  get("next").addEventListener("click", () => { page++; functions(); });
  chooseGroup(groups.indexOf(group));
  get("fallback").hidden = true;
  get("explorer").hidden = false;
})();
