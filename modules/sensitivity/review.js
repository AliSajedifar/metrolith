/* Offline review. Ranks, tie bounds, group totals and correlations come from the
   validated analysis. Filters only project the function list. */
(() => {
  "use strict";
  const get = id => document.getElementById(id);
  const study = JSON.parse(get("evidence").textContent);
  if (!study.groups.length) return;
  const { groups, labels, settings, transition } = study;
  const integer = n => n.toLocaleString("en-US");
  const number = n => n == null ? "—" : n.toFixed(3);
  const interval = (a, b) => a === b ? integer(a) : integer(a) + "–" + integer(b);
  const signed = n => (n > 0 ? "+" : "") + integer(n);
  const readable = s => s.replaceAll("_", " ");
  const size = 20;
  let group, pair, budget, filtered, page = 0, queue = "level";

  function node(tag, value = null, classes = "") {
    const element = document.createElement(tag);
    if (value !== null) element.textContent = value;
    if (classes) element.className = classes;
    return element;
  }
  function button(text, fn, css = "") {
    const b = node("button", text, css);
    b.type = "button";
    b.addEventListener("click", fn);
    return b;
  }
  function option(select, value, text) {
    const o = node("option", text);
    o.value = value;
    select.append(o);
  }
  function table(headers, rows, css = "") {
    const box = node("div", null, "scroll");
    const result = node("table", null, css);
    const head = result.createTHead().insertRow();
    for (const header of headers) {
      const th = node("th", header);
      th.scope = "col";
      head.append(th);
    }
    const body = result.createTBody();
    for (const row of rows) {
      const tr = body.insertRow();
      for (const cell of row) {
        const td = tr.insertCell();
        if (cell instanceof Node) td.append(cell);
        else td.textContent = cell;
      }
    }
    box.append(result);
    return box;
  }
  function card(label, value, caption, css = "") {
    const item = node("div", null, "card " + css);
    item.append(node("span", label), node("strong", value), node("small", caption));
    return item;
  }
  function diff(data) {
    return interval(data.min_changed_memberships, data.max_changed_memberships);
  }
  function selectFilter(value) {
    get("search").value = "";
    get("filter").value = value;
    applyFilter();
    get("filter").focus({preventScroll: true});
    get("rows").closest("section").scrollIntoView({block: "start"});
  }
  function stats() {
    const c = group.coverage, d = pair.direction_counts;
    const agreement = queue === "level" ? pair.level_agreement : pair.change_agreement;
    const sel = budget[queue];
    const label = queue === "level" ? "Score ranks" : "Signed change ranks";
    const ties = sel.including_ties;
    const context = d
      ? card("Opposite directions", integer(d.opposite),
        integer(d.one_flat) + " flat on one side", d.opposite ? "accent" : "")
      : card("Shared with ties", integer(ties.both),
        integer(ties.left_only + ties.right_only) + " on one list only");
    get("stats").replaceChildren(
      card("Compared", integer(c.compared), "Of " + integer(c.candidates) + " candidates"),
      card("Changed memberships", diff(sel), "At most " + budget.k + " per list", "hero"),
      context,
      card("Spearman ρ", number(agreement.spearman),
        agreement.undefined_reason ? readable(agreement.undefined_reason) : label)
    );
  }
  function priorities() {
    get("level").setAttribute("aria-pressed", queue === "level");
    get("increase").setAttribute("aria-pressed", queue === "increase");
    const result = budget[queue], box = get("choices");
    const { left, right } = pair;
    const tie = result.including_ties;
    const overlap = interval(result.min_overlap, result.max_overlap);
    const line = node("p", null, "lead");
    line.append(node("strong", overlap), " shared at K = " + budget.k + " · ",
      integer(result.left.selected) + " selected by " + left + " and " +
      integer(result.right.selected) + " by " + right + ".");
    box.replaceChildren(line);
    const intro = queue === "level"
      ? (transition ? "Rank by the score at the end of the step." : "Rank the highest snapshot scores first.")
      : "Only positive changes compete for a place. A list can be empty.";
    box.append(node("p", intro, "sub"));
    const curve = pair.budgets.map(b => {
      const a = b[queue];
      const pick = button("K = " + b.k, () => {
        get("budget").value = String(b.k);
        refresh();
      }, "pick");
      pick.setAttribute("aria-pressed", b === budget);
      pick.setAttribute("aria-label", "Set review budget to " + b.k);
      return [pick, integer(a.left.selected) + " / " + integer(a.right.selected),
        interval(a.min_overlap, a.max_overlap), diff(a)];
    });
    box.append(table(["Budget", "Left / right", "Shared", "Changed"], curve, "budgets"));
    const explanation = result.left.optional || result.right.optional
      ? "At the boundary, " + left + " takes " + (result.left.selected - result.left.required) +
        " of " + result.left.optional + " tied functions, " + right + " takes " +
        (result.right.selected - result.right.required) + " of " + result.right.optional + "."
      : "No tie to break at this budget.";
    box.append(node("p", explanation + " One replacement changes two memberships.", "sub"));
    const bits = node("div", null, "chips");
    for (const [label, count, filter] of [
      [left + " only", tie.left_only, "left"], ["Both", tie.both, "both"],
      [right + " only", tie.right_only, "right"]
    ]) {
      const b = button(label + "  " + integer(count), () => selectFilter(filter), "chip " + filter);
      b.disabled = !count;
      bits.append(b);
    }
    box.append(node("h3", "Including all boundary ties"), bits);
    box.append(node("p", "Jaccard overlap " + number(tie.jaccard) +
      (tie.jaccard === null ? " · Both lists are empty." : " · Select a count to inspect functions."), "sub"));
  }

  function matrix(box) {
    const keys = ["down", "flat", "up"];
    const {left, right, directions, direction_counts: d} = pair;
    box.append(node("h2", "Direction of change"));
    box.append(node("p", "Rows show " + left + ". Columns show " + right + ".", "sub"));
    const rows = keys.map(a => [a, ...keys.map(b => {
      const total = directions[a][b];
      const category = a === b ? "agree" : a === "flat" || b === "flat" ? "mixed" : "opposite";
      const choice = button(integer(total), () => selectFilter(a + "/" + b), category);
      choice.disabled = !total;
      choice.setAttribute("aria-label", left + " " + a + ", " + right + " " + b + ", " + total);
      return choice;
    })]);
    box.append(table([left + " / " + right, ...keys], rows, "matrix"));
    const caption = node("p", null, "summary");
    caption.append(node("b", integer(d.both_flat)), " flat on both. ",
      node("b", integer(d.increase_disagreements)), " flagged as an increase by just one metric.");
    box.append(caption);
  }

  function scatter(box) {
    box.append(node("h2", "Rank agreement"));
    box.append(node("p", "Each point uses the midpoint of both rank intervals. " +
      "Closer to the diagonal means closer ranks.", "sub"));
    const {left, right} = pair;
    const n = group.coverage.compared;
    if (!n || !group.rows.length) {
      box.append(node("p", "No functions to plot."));
      return;
    }
    const svgNS = "http://www.w3.org/2000/svg";
    function svg(tag, attrs, value) {
      const el = document.createElementNS(svgNS, tag);
      for (const [attr, v] of Object.entries(attrs)) el.setAttribute(attr, v);
      if (value !== undefined) el.textContent = value;
      return el;
    }
    const chart = svg("svg", {viewBox:"0 0 310 234", role:"img",
      "aria-label":"Ranks for " + left + " horizontally and " + right + " vertically. Rank 1 at top left."});
    chart.append(svg("path", {d:"M48 18H243V213H48Z M48 18L243 213", class:"rules"}));
    chart.append(svg("text", {x:23,y:24}, "1"), svg("text", {x:46,y:229}, "1"),
      svg("text", {x:245,y:229,"text-anchor":"end"}, integer(n)),
      svg("text", {x:42,y:213,"text-anchor":"end"}, integer(n)),
      svg("text", {x:145,y:228,"text-anchor":"middle"}, left),
      svg("text", {x:12,y:117,transform:"rotate(-90 12 117)","text-anchor":"middle"}, right));
    const scale = ([lo,hi]) => n === 1 ? 97.5 : 195 * ((lo + hi) / 2 - 1) / (n - 1);
    const points = new Map();
    for (const row of group.rows) {
      const x = scale(row.scores[left].level), y = scale(row.scores[right].level);
      const key = x.toFixed(1) + "/" + y.toFixed(1);
      const point = points.get(key) || {x,y,count:0,example:row.head.name};
      point.count++;
      points.set(key, point);
    }
    for (const {x,y,count,example} of points.values()) {
      const dot = svg("circle", {cx:x+48, cy:y+18, r:Math.min(7, 2.2 + Math.log(count))});
      dot.append(svg("title", {}, example + (count > 1 ? " and " + (count - 1) + " more" : "")));
      chart.append(dot);
    }
    box.append(chart);
  }

  function compare() {
    const box = get("comparison");
    box.replaceChildren();
    if (transition) matrix(box);
    else scatter(box);
    const rows = [["Level", pair.level_agreement]];
    if (transition) rows.push(["Change", pair.change_agreement]);
    box.append(table(["Ranks", "Spearman ρ", "Kendall τ-b"], rows.map(([title,a]) =>
      [title, number(a.spearman), number(a.kendall_tau_b)])));
    for (const [title, a] of rows) {
      if (a.undefined_reason) box.append(node("p", title + " · " + readable(a.undefined_reason), "sub"));
    }
  }

  function thresholds() {
    const box = get("thresholds"), names = [pair.left, pair.right];
    const limits = names.filter(m => group.flags[m]);
    box.hidden = !limits.length;
    box.replaceChildren();
    if (!limits.length) return;
    box.append(node("h2", "Threshold decisions"));
    const note = limits.map(m => m + " > " + settings.thresholds[m] + " flags " +
      integer(group.flags[m].above)).join(" · ");
    box.append(node("p", note + ". Equality stays within the limit."));
    if (pair.thresholds) {
      const keys = transition ? ["above","entered","cleared"] : ["above"];
      box.append(table(["Decision", "Both", pair.left + " only", pair.right + " only", "Neither", "Jaccard"],
        keys.map(k => {
          const t = pair.thresholds[k];
          return [k, integer(t.both), integer(t.left_only), integer(t.right_only),
            integer(t.neither), number(t.jaccard)];
        })));
    } else {
      const measured = group.flags[limits[0]];
      if (transition) box.append(node("p", integer(measured.entered) + " entered and " +
        integer(measured.cleared) + " cleared the flag."));
      box.append(node("p", "Supply a limit for both metrics to compare their flags.", "sub"));
    }
    if (!group.coverage.compared) return;
    box.append(node("h3", "How far can each threshold move?"));
    box.append(node("p", "The interval preserves all " + (transition ? "base and head" : "snapshot") +
      " flags. Select a neighboring cutoff to inspect affected functions. Each observation counts once.", "sub"));
    function jump(m, side) {
      const step = group.stability[m][side];
      if (!step) return "—";
      const b = button("T = " + integer(step.limit) + " · " + integer(step.affected) + " affected",
        () => selectFilter("jump/" + m + "/" + side), "pick");
      b.setAttribute("aria-label", m + " threshold " + step.limit + ", " + step.affected + " affected");
      return b;
    }
    box.append(table(["Metric", "Same decisions for T", "Next lower", "Next higher"],
      limits.map(m => {
        const range = group.stability[m];
        const display = range.higher ? interval(range.lowest, range.highest) : integer(range.lowest) + " or higher";
        return [m, display, jump(m, "lower"), jump(m, "higher")];
      })));
  }

  function state(s) {
    if (queue === "increase" && s.delta <= 0) return "No increase";
    if (s[queue][0] > budget.k) return "Outside";
    return s[queue][1] > budget.k ? "Boundary tie" : "Required";
  }
  const eligible = s => state(s) === "Boundary tie" || state(s) === "Required";
  const opposite = (x,y) => x.delta * y.delta < 0;
  function exclusive(x,y) {
    return eligible(x) && !eligible(y);
  }
  function choose(x,y,filter) {
    if (filter.startsWith("jump/")) {
      const [, metric, side] = filter.split("/");
      const score = metric === pair.left ? x : y;
      const initial = settings.thresholds[metric], changed = group.stability[metric][side].limit;
      return [score.before, score.value].some(v => v !== null && (v > initial) !== (v > changed));
    }
    switch (filter) {
      case "all": return true;
      case "different": return eligible(x) !== eligible(y);
      case "left": return exclusive(x,y);
      case "right": return exclusive(y,x);
      case "both": return eligible(x) && eligible(y);
      case "ties": return state(x) === "Boundary tie" || state(y) === "Boundary tie";
      case "directions": return x.trend !== y.trend;
      case "opposite": return opposite(x,y);
      case "rise": return (x.delta > 0) !== (y.delta > 0);
      case "above": return x.above !== y.above;
      case "entered": return (x.crossing === "entered") !== (y.crossing === "entered");
      case "cleared": return (x.crossing === "cleared") !== (y.crossing === "cleared");
      default: return filter === x.trend + "/" + y.trend;
    }
  }
  function filters() {
    const f = get("filter"), old = f.value;
    f.replaceChildren();
    option(f, "all", "All compared functions");
    option(f, "different", "On one list with ties");
    option(f, "both", "On both lists with ties");
    option(f, "left", pair.left + " only with ties");
    option(f, "right", pair.right + " only with ties");
    option(f, "ties", "Boundary ties");
    if (transition) {
      option(f, "directions", "Different directions");
      option(f, "opposite", "Opposite directions");
      option(f, "rise", "One increase only");
      for (const [a, values] of Object.entries(pair.directions)) {
        for (const b of Object.keys(values)) option(f, a + "/" + b, pair.left + " " + a + " / " + pair.right + " " + b);
      }
    }
    if (pair.thresholds) {
      option(f, "above", "Above one limit only");
      if (transition) {
        option(f, "entered", "Entered one flag only");
        option(f, "cleared", "Cleared one flag only");
      }
    }
    for (const m of [pair.left, pair.right]) {
      for (const side of ["lower", "higher"]) {
        const jump = group.stability[m]?.[side];
        if (jump) option(f, "jump/" + m + "/" + side, m + " affected at T = " + integer(jump.limit));
      }
    }
    if ([...f.options].some(o => o.value === old)) f.value = old;
  }
  function priority(row) {
    const x = row.scores[pair.left], y = row.scores[pair.right];
    if (opposite(x,y)) return 0;
    if (x.trend !== y.trend) return 1;
    if (eligible(x) !== eligible(y)) return 2;
    if (pair.thresholds && x.above !== y.above) return 3;
    if (state(x) !== state(y)) return 4;
    return 5;
  }
  function bestRank(row) {
    return Math.min(row.scores[pair.left][queue][0], row.scores[pair.right][queue][0]);
  }
  function applyFilter() {
    const q = get("search").value.trim().toLowerCase(), f = get("filter").value;
    filtered = group.rows.filter(row => {
      if (!choose(row.scores[pair.left], row.scores[pair.right], f)) return false;
      if (!q) return true;
      return [row.head.name, row.head.path, row.track, row.base?.path, row.base?.name]
        .some(value => value && value.toLowerCase().includes(q));
    });
    filtered.sort((a,b) => priority(a) - priority(b) || bestRank(a) - bestRank(b) || a.index - b.index);
    page = 0;
    records();
  }
  function breakdown(source) {
    const { decisions, booleans } = source;
    return "CC = 1 + " + decisions + " decisions + " + booleans + " Boolean operators = " +
      (1 + decisions + booleans);
  }
  function identity(row) {
    const box = node("div", null, "identity");
    const {base,head} = row;
    box.append(node("strong", head.name), node("small", head.path + " · " + head.span));
    if (base && (base.name !== head.name || base.path !== head.path)) {
      box.append(node("small", "Previously " + base.name + " · " + base.path));
    }
    const reason = ["Opposite directions", "Different directions", "Only one list with ties",
      "Threshold disagreement", "Different tie status"][priority(row)];
    if (reason) box.append(node("span", reason, "flag"));
    return box;
  }
  function measurement(score, metric) {
    const block = node("div", null, "measurement");
    block.append(node("small", metric, "mobile"));
    const strong = node("strong", transition
      ? integer(score.before) + " → " + integer(score.value)
      : integer(score.value));
    if (transition) strong.append(node("span", signed(score.delta), score.trend));
    block.append(strong, node("small", "Rank " + interval(...score[queue]) + " · " + state(score)));
    if (score.above !== null) {
      block.append(node("small", readable(score.crossing || (score.above ? "above" : "within"))));
    }
    return block;
  }
  function record(row) {
    const item = node("details", null, "record");
    const title = node("summary");
    title.append(identity(row), measurement(row.scores[pair.left], pair.left),
      measurement(row.scores[pair.right], pair.right));
    item.append(title);
    item.addEventListener("toggle", () => {
      if (!item.open || item.children.length > 1) return;
      const body = node("div", null, "body");
      const meta = [row.language, row.basis ? readable(row.basis) : "",
        row.similarity === null ? "" : (row.similarity / 100).toFixed(2) + "% similarity",
        row.track].filter(Boolean).join(" · ");
      body.append(node("p", meta));
      if (row.base) body.append(node("p", "Base " + row.base.span + " · " + breakdown(row.base)));
      body.append(node("p", (transition ? "Head " : "Snapshot ") + row.head.span + " · " + breakdown(row.head)));
      const columns = transition
        ? ["Metric", "Base", "Head", "Change", "Level rank", "Change rank", "Threshold"]
        : ["Metric", "Score", "Rank", "Threshold"];
      body.append(table(columns, settings.metrics.map(m => {
        const s = row.scores[m];
        const flag = s.above === null ? "—" : "> " + settings.thresholds[m] + " · " +
          readable(s.crossing || (s.above ? "above" : "within"));
        return transition
          ? [labels[m], s.before, s.value, signed(s.delta), interval(...s.level), interval(...s.increase), flag]
          : [labels[m], s.value, interval(...s.level), flag];
      })));
      item.append(body);
    });
    return item;
  }
  function records() {
    const box = get("rows");
    const header = node("div", null, "columns");
    header.append(node("span","Function / path"), node("span", labels[pair.left]),
      node("span", labels[pair.right]));
    box.replaceChildren(header);
    const start = page * size;
    const visible = filtered.slice(start, start + size);
    for (const row of visible) box.append(record(row));
    if (!visible.length) {
      box.append(node("p", !group.coverage.compared ? "No comparable observations."
        : "No functions match these detail filters.", "empty"));
    }
    const note = queue === "level" ? "Level ranks" : "Signed change ranks";
    get("showing").textContent = integer(filtered.length) + " of " + integer(group.rows.length) +
      " in this view · " + note + " · Disagreements first. Expand a row for details.";
    get("pages").hidden = filtered.length <= size;
    get("page").textContent = "Page " + (page + 1) + " of " + Math.ceil(filtered.length / size);
    get("prev").disabled = page === 0;
    get("next").disabled = start + size >= filtered.length;
  }
  function exclusions() {
    const c = group.coverage, items = group.excluded;
    get("excluded-title").textContent = "Coverage and exclusions · " + integer(items.length) + " shown";
    get("coverage").textContent = integer(c.missing_measurement) + " missing a selected measurement. " +
      integer(c.unavailable_file_sides) + " unavailable file sides. " + integer(c.unpaired_base) +
      " unpaired at base and " + integer(c.unpaired_head) + " unpaired at head, including " +
      integer(c.ambiguous) + " ambiguous.";
    const box = get("exclusions");
    function show(start) {
      box.replaceChildren();
      if (!items.length) return;
      box.append(table(["Location", "Reason"], items.slice(start, start + size)));
      if (items.length <= size) return;
      const controls = node("nav");
      controls.setAttribute("aria-label", "Exclusion pages");
      const back = button("Previous", () => show(start - size));
      const next = button("Next", () => show(start + size));
      back.disabled = start === 0;
      next.disabled = start + size >= items.length;
      controls.append(back, integer(start + 1) + "–" + integer(Math.min(start + size, items.length)), next);
      box.append(controls);
    }
    show(0);
  }
  function refresh() {
    const previous = group;
    group = groups[get("group").selectedIndex];
    pair = group.pairs[get("pair").selectedIndex];
    budget = pair.budgets[get("budget").selectedIndex];
    stats();
    priorities();
    compare();
    thresholds();
    filters();
    applyFilter();
    if (previous !== group) exclusions();
  }

  groups.forEach((g, i) => option(get("group"), i, g.label + " · " + integer(g.coverage.compared)));
  groups[0].pairs.forEach((p,i) => option(get("pair"), i, labels[p.left] + " vs " + labels[p.right]));
  for (const k of settings.top_k) option(get("budget"), k, "K = " + integer(k));
  if (settings.top_k.includes(5)) get("budget").value = "5";
  const first = groups.findIndex(g => g.rows.length);
  if (first >= 0) get("group").selectedIndex = first;
  get("queues").hidden = !transition;
  for (const id of ["group","pair","budget"]) get(id).addEventListener("change", refresh);
  for (const id of ["level","increase"]) {
    get(id).addEventListener("click", () => { queue = id; refresh(); });
  }
  get("filter").addEventListener("change", applyFilter);
  get("search").addEventListener("input", applyFilter);
  get("clear").addEventListener("click", () => selectFilter("all"));
  for (const [id, step] of [["prev",-1],["next",1]]) {
    get(id).addEventListener("click", () => {
      page += step;
      records();
      get("rows").closest("section").scrollIntoView({block:"start"});
    });
  }
  refresh();
  get("overall").open = false;
  get("explorer").hidden = false;
})();
