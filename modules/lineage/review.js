/* Progressive enhancement for the offline Lineage report. */
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const data = JSON.parse($("data").textContent);
  if (!data) return;
  const { groups, windows, settings, attempts, commits } = data;
  const views = Array.from(document.querySelectorAll("[data-view]"));
  const names = {cc: "Cyclomatic", cognitive: "Cognitive", nloc: "NLOC",
    "cc-no-boolean": "CC without Boolean increments", decisions: "Decisions", booleans: "Booleans",
    nesting: "Nesting", condition: "Condition operators", parameters: "Parameters"};
  const statuses = {cross_boundary: "Crossed boundary", same_function: "Same function",
    other_group_member: "Other member", ambiguous: "Ambiguous", pre_only: "Before only", post_only: "After only"};
  const describe = s => String(s || "").replaceAll("_", " ");
  const cap = s => s[0].toUpperCase() + s.slice(1);
  const key = ref => ref.join(".");
  const fmt = x => x == null ? "—" : String(x);
  const delta = n => n > 0 ? "+" + n : String(n);
  const sha = x => x ? x.slice(0, 12) : "—";
  const fraction = x => x == null ? "—" : x[1] === "1" ? x[0] : x.join("/");
  const byCut = new Map(windows.map(w => [w.cut, w]));
  const states = ["metric", "budget", "state", "scope", "search"];
  let group, win, tab = "sites", page = 0, pageCount = 0, drawMap;
  const pageSize = 12;

  function el(tag, text, cls) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  }
  function box(...children) {
    const wrap = el("div");
    wrap.append(...children);
    return wrap;
  }
  const hint = text => el("p", text, "hint");
  const tag = (s, label) => el("span", label || describe(s), "tag " + s);
  const mono = text => el("span", text, "mono");
  const section = (title, help) => {
    $("detail").append(el("h2", title));
    if (help) $("detail").append(hint(help));
  };
  function details(label, ...children) {
    const panel = el("details");
    panel.append(el("summary", label), ...children);
    return panel;
  }
  function table(titles, rows) {
    const scroll = el("div", null, "scroll");
    scroll.tabIndex = 0;
    const table = el("table"), head = table.createTHead().insertRow(), body = table.createTBody();
    for (const title of titles) {
      const col = el("th", title);
      col.scope = "col";
      head.append(col);
    }
    for (const cells of rows) {
      const tr = body.insertRow();
      for (const item of cells) tr.insertCell().append(item instanceof Node ? item : fmt(item));
    }
    scroll.append(table);
    return scroll;
  }
  function tiles(items) {
    const wrap = el("div", null, "values");
    for (const [label, value] of items) wrap.append(box(el("span", label), el("strong", fmt(value))));
    return wrap;
  }
  function options(id, choices) {
    const select = $(id), old = select.value;
    select.replaceChildren();
    for (const [value, text] of choices) select.add(new Option(text, value));
    if (Array.from(select.options).some(opt => opt.value === old)) select.value = old;
  }
  function location(row, span) {
    const a = span ? span[0] : row.line, b = span ? span[2] : row.end;
    const text = row.path + "#L" + a + (a === b ? "" : "–L" + b);
    const link = el(row.url ? "a" : "span", text, "hint");
    if (row.url) {
      link.href = row.url.replace(/#L\d+-L\d+$/, "#L" + a + "-L" + b);
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
    return link;
  }
  function nameCell(row, span) {
    return box(mono(row.name), location(row, span));
  }
  function member(side, ref) {
    return group.members[side].find(m => key(m.ref) === key(ref));
  }
  function groupLabel(g) {
    const a = attempts[g.attempts[0]];
    const names = [...new Set([...g.members.before, ...g.members.after].map(r => r.name))];
    const label = names.length ? names : [...new Set(a.labels)];
    return cap(g.action) + " · " + (label.slice(0, 3).join(", ") || a.event_id) +
      (label.length > 3 ? " +" + (label.length - 3) : "") + " · " + sha(a.child) +
      (g.effects ? "" : " · unmeasured");
  }
  function diagram() {
    const grid = el("div", null, "map");
    const stacks = {};
    for (const side of ["before", "after"]) {
      const stack = el("div", null, "stack");
      for (const row of group.members[side]) {
        const card = el("div", null, "node" + (row.role === "helper" ? " is-helper" : ""));
        card.dataset.key = key(row.ref);
        const line = el("div", null, "line");
        line.append(mono(row.name), tag(row.role, cap(row.role)));
        card.append(line, location(row),
          el("p", "CC " + row.cyclomatic_complexity + " · Cognitive " + row.cognitive_complexity +
            " · NLOC " + row.nloc, "scores"));
        stack.append(card);
      }
      stacks[side] = stack;
    }
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("aria-hidden", "true");
    grid.append(stacks.before, svg, stacks.after);
    drawMap = () => {
      const rect = svg.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      svg.replaceChildren();
      const anchors = {};
      for (const side of ["before", "after"]) {
        anchors[side] = new Map(Array.from(stacks[side].children, node => {
          const b = node.getBoundingClientRect();
          return [node.dataset.key, b.top + b.height / 2 - rect.top];
        }));
      }
      const drawn = new Set();
      function connect(left, right, transfer) {
        const pair = key(left) + "/" + key(right);
        if (drawn.has(pair)) return;
        drawn.add(pair);
        const y1 = anchors.before.get(key(left)), y2 = anchors.after.get(key(right)), w = rect.width;
        const path = document.createElementNS(ns, "path");
        if (transfer) path.setAttribute("class", "transfer");
        path.setAttribute("d", ["M", 0, y1, "C", w / 2, y1, w / 2, y2, w, y2].join(" "));
        svg.append(path);
      }
      for (const e of group.relations) {
        connect(e.caller_before, e.caller_after, false);
        if (e.action === "extract") connect(e.caller_before, e.helper, true);
        else connect(e.helper, e.caller_after, true);
      }
    };
    return grid;
  }
  function overview() {
    const area = $("overview");
    area.replaceChildren();
    drawMap = null;
    if (!group || !group.effects) {
      if (group) area.append(hint("Accounting withheld. See the declaration evidence below."));
      return;
    }
    const panel = el("div", null, "panel"), line = el("div", null, "line");
    const count = group.site_counts.before.cross_boundary;
    line.append(el("h2", cap(group.action) + " · " + group.relations.length +
      (group.relations.length === 1 ? " relation" : " relations")), tag("cross_boundary",
      count + (count === 1 ? " unique crossing" : " unique crossings")));
    const sides = el("div", null, "compare");
    for (const [text, id] of [["Before", group.cut - 1], ["After", group.cut]])
      sides.append(el("div", text + " · " + sha(commits[id]), "side-label"));
    const legend = el("div", null, "legend");
    legend.append(el("span", "Caller identity"), el("span", "Declared relationship"));
    const {callers, group: all} = group.effects;
    const diff = (set, field) => set.before[field] + " → " + set.after[field];
    const metrics = [["Caller CC sum", diff(callers,"cc_sum")], ["Group peak CC", diff(all,"peak_cc")],
      ["Group CC above base", diff(all,"excess")], ["Group cognitive sum", diff(all,"cognitive_sum")]];
    const cols = {functions:"Functions", cc_sum:"CC sum", peak_cc:"Peak CC", decisions:"Decision points",
      booleans:"Boolean operators", excess:"CC above base", cognitive_sum:"Cognitive sum",
      peak_cognitive:"Peak cognitive", nloc:"NLOC"};
    panel.append(line, sides, diagram(), legend, tiles(metrics),
      hint("CC above base counts decisions and Boolean operators. Each function contributes one additional base point to the CC sum."),
      details("All measures and changes", table(["Measure", "Callers", "Change", "Entire group", "Change"],
        Object.entries(cols).map(([field,label]) => [label, diff(callers,field), delta(callers.delta[field]),
          diff(all,field), delta(all.delta[field])]))));
    area.append(panel);
    requestAnimationFrame(drawMap);
  }
  function paged(rows, columns, render) {
    pageCount = Math.ceil(rows.length / pageSize);
    page = Math.max(0, Math.min(page, pageCount - 1));
    const first = page * pageSize, end = Math.min(first + pageSize, rows.length);
    $("paging").hidden = false;
    $("page-info").textContent = rows.length ? (first + 1) + "–" + end + " of " + rows.length : "No matching rows";
    $("earlier").disabled = page === 0;
    $("later").disabled = page + 1 >= pageCount;
    if (rows.length) $("detail").append(table(columns, rows.slice(first, end).map(render)));
  }

  function showSites() {
    section("Decision correspondence", "Each row groups identical syntax. A repeated signature on either side cannot identify a unique source and destination.");
    const q = $("search").value.toLowerCase(), mode = $("state").value;
    const marks = Object.keys(statuses);
    const matches = group.sites.filter(site => (!mode || site.status === mode) &&
      ["before","after"].some(side => site[side].some(hit => {
        const row = member(side,hit.ref);
        return (row.name + " " + row.path).toLowerCase().includes(q);
      }))).sort((a,b) => marks.indexOf(a.status) - marks.indexOf(b.status));
    const places = (site, side) => {
      const col = box();
      for (const hit of site[side]) {
        const row = member(side,hit.ref);
        const label = nameCell(row,hit.span);
        label.append(hint("UTF-8 columns " + hit.span[1] + " → " + hit.span[3]));
        col.append(label);
      }
      return col.childElementCount ? col : "—";
    };
    if (!group.sites.length) $("detail").append(hint("These functions have no decision or Boolean increments."));
    paged(matches, ["Correspondence", "Syntax", "Before", "After"], s => [
      tag(s.status, statuses[s.status]), box(mono(s.kind), details("SHA-256", mono(s.sha256))),
      places(s,"before"), places(s,"after")]);
  }
  function showRanks() {
    section("Would the group make the list?", "Live rows compare the two snapshots. Other rows swap only the group while holding all competitors fixed. Each column gives an exact probability under uniform ties.");
    const metric = $("metric").value, k = Number($("budget").value);
    const results = group.rankings.filter(r => r.metric === metric);
    const rows = [...results].sort((a,b) => Number(a.side !== a.competitors) - Number(b.side !== b.competitors));
    $("detail").append(table(["Population","Members","Competitors","Eligible","Boundary","Caller","Helper","Any","All"],
      rows.map(row => {
        const p = row.budgets.find(b => b.k === k);
        return [row.side === row.competitors ? tag("live","Live") : "Fixed peers", cap(row.side), cap(row.competitors),
          row.population, p.tie_size ? p.slots + " of " + p.tie_size + " tied" : "No split tie",
          ...["caller","helper","any","all"].map(field => fraction(p[field]))];
      })), hint("Caller and helper each mean at least one member of that role. Any and all apply to the entire group. A dash means the role is absent."),
      el("h3", "Member ranks"), table(["Side", "Function", "Role", "Score", "Live rank", "With opposite peers"],
        rows.filter(r => r.side === r.competitors).flatMap(r => r.members.map(m => {
          const fixed = results.find(x => x.side === r.side && x.competitors !== r.side);
          const other = fixed.members.find(x => key(x.ref) === key(m.ref));
          const rank = pair => pair ? [...new Set(pair)].join("–") : "—";
          return [cap(r.side), nameCell(member(r.side,m.ref)), cap(m.role), m.score, rank(m.rank), rank(other.rank)];
        }))));
  }
  function terminal(i) {
    const t = win.followup.observations[i];
    if (!t) return describe(win.followup.status);
    const detailsBox = details("Trace", hint(describe(t.reason)), mono(commits[t.revision]));
    for (const m of t.moves) detailsBox.append(hint("+" + (m.revision - group.cut) + " · " + describe(m.basis)));
    return box(tag(t.state, cap(t.state) + " +" + t.step), detailsBox);
  }
  function showReview() {
    const d = win.decision;
    section("Paid review and indirect exposure", "The whole cutoff has " + d.eligible +
      " eligible functions and " + d.eligible_nloc + " NLOC. A shared tie order uses seed " +
      d.seed + ". Full review charges every member, including helpers outside the ranking.");
    if (!d.choices.length) {
      $("detail").append(hint(cap(describe(d.reason))));
      return;
    }
    const metric = $("metric").value, label = $("budget").value;
    const idx = d.choices.findIndex(c => c.metric === metric && c.budget.label === label);
    const choice = d.choices[idx], result = win.followup.evaluations[idx];
    const cards = el("div", null, "columns");
    for (const arm of ["individual","complete_group"]) {
      const a = choice[arm], card = el("article");
      card.append(el("h3",arm === "individual" ? "Individual review" : "Complete groups"),
        el("p", a.count + " functions · " + a.nloc + " NLOC"),
        hint("Spent " + a.spent + " of " + choice.cap + " cost units · " + a.oversized.length + " oversized proposals"));
      if (result) {
        const hits = result[arm], groups = result.group_coverage[arm];
        card.append(el("p", hits.edited + " edited · " + hits.unknown + " unknown"),
          hint(groups.touched + " of " + groups.total + " groups touched · " + groups.fully_inspected +
            " fully inspected · " + groups.direct_hits + " with an observed edit"));
      }
      cards.append(card);
    }
    $("detail").append(cards, hint("Outside the individual list, " + choice.indirect.length +
      " additional members are indirectly exposed" + (result ? " (" + result.indirect.edited +
      " edited, " + result.indirect.unknown + " unknown)." : ".")));
    if (result) {
      const diff = result.complete_minus_individual;
      $("detail").append(hint("Full review minus individual review · paired edited-function bounds [" +
        diff.low + ", " + diff.high + "]. Shared unknowns cancel."));
    }
    if (choice.budget.percentage) $("detail").append(hint("Integer units scale the requested percentage of the eligible cohort's cost. Compare charges within a budget."));
    const direct = new Set(choice.individual.selected), indirect = new Set(choice.indirect),
      full = new Set(choice.complete_group.selected), order = d.orders[metric];
    const focus = new Set(d.groups.find(g => g.id === group.id).indices);
    const query = $("search").value.toLowerCase();
    const scope = $("scope").value;
    const list = [...order, ...d.observations.slice(d.eligible).map((_,i) => d.eligible + i)]
      .map((i,j) => [i,j]).filter(([i]) => {
        const row = win.names[i];
        if (!(row.name + " " + row.path).toLowerCase().includes(query)) return false;
        if (scope === "group") return focus.has(i);
        if (scope === "listed") return direct.has(i) || full.has(i) || indirect.has(i);
        if (scope === "different") return direct.has(i) !== full.has(i);
        if (scope === "unknown") return win.followup.observations[i]?.state === "unknown";
        return true;
      });
    paged(list, ["Order", "Function", "Score", "NLOC", "Individual", "Full review", "Outcome"], ([i,j]) => [
      i < d.eligible ? j + 1 : "Outside", nameCell(win.names[i]), d.observations[i].scores?.[metric],
      d.observations[i].nloc, direct.has(i) ? tag("listed","Paid") : indirect.has(i) ? tag("unknown","Indirect") : "—",
      full.has(i) ? tag("helper","Paid") : "—", terminal(i)]);
  }
  function showFuture() {
    const f = win.followup;
    section("First observable body edit", "The event is step zero. Follow-up begins with its first child on this first-parent history. Loss of identity ends observation.");
    if (f.status !== "observed") {
      $("detail").append(hint(f.status === "not_requested" ?
        "Follow-up is off. Set --horizon to observe later commits in the measured history." :
        "The study requires " + f.horizon + " transitions. Only " + f.available + " are available here. No stable outcomes were inferred."));
      return;
    }
    const a = f.groups.find(x => x.id === group.id);
    const ids = win.decision.groups.find(g => g.id === group.id);
    const plus = x => x == null ? "—" : "+" + x;
    $("detail").append(tiles([["Group outcome", cap(a.any)],["Pattern",cap(describe(a.pattern))],
      ["First edit",plus(a.first_edit)],["First loss",plus(a.first_loss)]]),
      hint("Horizon +" + f.horizon + " · " + sha(commits[f.end]) + " · " + a.unknown + " unresolved members"),
      table(["Function", "Role", "Eligible", "Outcome", "Last link", "Stopping reason"], ids.indices.map(i => {
        const t = f.observations[i];
        return [nameCell(win.names[i]), ids.callers.includes(i) ? "Caller" : "Helper",
          i < win.decision.eligible ? "Yes" : "No", terminal(i), describe(t.basis) || "—", describe(t.reason)];
      })), hint("An observed edit establishes a group hit even if another member is unknown. A role is stable only when every member reaches the horizon."));
  }

  function showEvidence() {
    section("Relationship evidence", "An imported label, a human disposition and a syntax match are distinct pieces of evidence.");
    const rows = group ? group.attempts.map(i => attempts[i]) : [];
    const others = attempts.filter(a => a.group === null);
    function claims(rows) {
      return table(["Event", "Review", "Resolution", "Identity", "Direct calls", "Reasons"], rows.map(a => [
        box(mono(a.event_id), hint("Input " + (a.source + 1) + " · " + sha(a.child)),
          hint([...new Set(a.labels)].join(", "))), tag(a.review), tag(a.status),
        box(hint("Caller · " + (describe(a.caller_basis) || "—")),hint("Helper · " + (describe(a.helper_basis) || "—"))),
        a.direct_call_lines.map(x => "L" + x).join(", ") || "—", a.problems.map(describe).join(", ") || "—"]));
    }
    if (rows.length) $("detail").append(claims(rows));
    if (group?.effects) {
      $("detail").append(el("h3", "Mapped pairs"),table(["Caller", "Helper", "Operation", "Unique crossings", "Call and syntax"],
        group.relations.map(e => [member("before",e.caller_before).name,member(e.action === "extract" ? "after" : "before", e.helper).name,
          cap(e.action), e.unique_transfers, e.call_and_syntax ? "Yes" : "No"])),
        hint("The call check recognizes a bare name or a method on self, cls or its owner. Dynamic dispatch remains unresolved."),
        details("Commit and decision digests", hint("Parent"), mono(commits[group.cut - 1]), hint("Child"), mono(commits[group.cut]),
          hint("Decision SHA-256"), mono(win.decision_sha256), hint("Group ID"), mono(group.id)));
    }
    if (others.length) $("detail").append(el("h3","Unassigned attempts across the study"),claims(others));
    if (!rows.length && !others.length) $("detail").append(hint("No matching events. Inspect the inputs and first-parent range below."));
  }
  function paint() {
    if (!group?.effects) tab = "evidence";
    views.forEach(button => {
      button.disabled = !group?.effects && button.dataset.view !== "evidence";
      button.setAttribute("aria-pressed", String(button.dataset.view === tab));
    });
    const show = {sites:["state","search"],rank:["metric","budget"],review:["metric","budget","scope","search"],
      future:[],evidence:[]}[tab];
    for (const id of states) $(id + "-label").hidden = !show.includes(id);
    if (tab === "rank") options("budget",settings.top_k.map(k => [String(k),"Top " + k]));
    if (tab === "review") {
      const budgets = win.decision.choices.filter(c => c.metric === $("metric").value);
      options("budget",budgets.map(c => [c.budget.label,c.budget.label]));
      if (!budgets.length) $("budget-label").hidden = true;
    }
    $("detail").replaceChildren();
    $("paging").hidden = true;
    ({sites:showSites,rank:showRanks,review:showReview,future:showFuture,evidence:showEvidence})[tab]();
  }
  function choose(index) {
    group = groups[index];
    win = group && byCut.get(group.cut);
    $("group").value = String(index);
    $("position").textContent = groups.length ? (index + 1) + " of " + groups.length : "No groups";
    $("prev").disabled = index <= 0;
    $("next").disabled = index + 1 >= groups.length;
    $("group").disabled = !groups.length;
    $("search").value = "";
    $("state").value = "";
    page = 0;
    overview();
    paint();
  }
  options("group",groups.map((g,i) => [String(i),groupLabel(g)]));
  options("metric",settings.metrics.map(name => [name,names[name]]));
  options("state",[["","All sites"],...Object.entries(statuses)]);
  options("scope",[["group","This group"],["listed","Paid or exposed"],["different","Different selections"],
    ["unknown","Unknown outcomes"],["all","All candidates and related members"]]);
  $("group").addEventListener("change",() => choose(Number($("group").value)));
  $("prev").addEventListener("click",() => choose(Number($("group").value) - 1));
  $("next").addEventListener("click",() => choose(Number($("group").value) + 1));
  $("earlier").addEventListener("click",() => { page--; paint(); });
  $("later").addEventListener("click",() => { page++; paint(); });
  for (const id of states) $(id).addEventListener(id === "search" ? "input" : "change",() => { page = 0; paint(); });
  for (const button of views) button.addEventListener("click",() => {
    tab = button.dataset.view;
    page = 0;
    $("search").value = "";
    paint();
  });
  window.addEventListener("resize",() => { if (drawMap) requestAnimationFrame(drawMap); });
  choose(Math.max(0,groups.findIndex(g => g.effects)));
  $("explorer").hidden = false;
  $("fallback").hidden = true;
})();
