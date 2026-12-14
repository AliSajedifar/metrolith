// All repository-derived values go into text nodes. The document is self-contained.
(() => {
  "use strict";
  const get = id => document.getElementById(id);
  if (!get("detail")) return;
  const data = JSON.parse(get("evidence").textContent);
  const filter = get("filter");
  const query = get("query");
  const list = get("tracks");
  const detail = get("detail");
  const pageSize = 20;
  let matches = data.tracks;
  let page = 0;
  let selected = null;
  const signed = n => (n > 0 ? "+" : "") + n;

  function node(tag, value, className) {
    const element = document.createElement(tag);
    if (value !== undefined) element.textContent = value;
    if (className) element.className = className;
    return element;
  }

  function svg(tag, attributes, value) {
    const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [key, val] of Object.entries(attributes)) element.setAttribute(key, val);
    if (value !== undefined) element.textContent = value;
    return element;
  }

  function chart(points) {
    const plot = svg("svg", {
      viewBox: "0 0 760 225", role: "img", class: "plot",
      "aria-label": "Cyclomatic and cognitive complexity by revision. Exact values follow in the table."
    });
    const first = points[0].revision;
    const last = points.at(-1).revision;
    const max = points.reduce((v, p) => Math.max(v, p.cc, p.cognitive), 1);
    const step = Math.max(1, Math.ceil(max / 4));
    const height = Math.ceil(max / step) * step;
    const x = r => 46 + 686 * (r - first) / (last - first);
    const y = v => 188 - 164 * v / height;
    for (let tick = 0; tick <= height; tick += step) {
      plot.append(svg("line", {x1: 46, x2: 732, y1: y(tick), y2: y(tick), class: "grid"}));
      plot.append(svg("text", {x: 30, y: y(tick) + 4, "text-anchor": "end"}, tick));
    }
    const n = Math.min(7, last - first);
    for (let i = 0; i <= n; i++) {
      const r = first + Math.round((last - first) * i / n);
      plot.append(svg("text", {x: x(r), y: 212, "text-anchor": "middle"}, "r" + r));
    }
    for (const key of ["cc", "cognitive"]) {
      const coords = points.map(p => x(p.revision) + "," + y(p[key])).join(" ");
      plot.append(svg("polyline", {points: coords, class: key + " line", fill: "none"}));
      for (const [index, p] of points.entries()) {
        if (points.length > 55 && index !== 0 && index !== points.length - 1) continue;
        const dot = svg("circle", {
          cx: x(p.revision), cy: y(p[key]), r: key === "cc" ? 5 : 3.5, class: key + " dot"
        });
        dot.append(svg("title", {}, "r" + p.revision + " · " + p.date + " · " +
          (key === "cc" ? "CC" : "Cognitive") + " " + p[key]));
        plot.append(dot);
      }
    }
    return plot;
  }

  function pointTable(points) {
    const wrapper = node("div", undefined, "scroll");
    const table = node("table");
    const row = table.createTHead().insertRow();
    table.setAttribute("aria-label", "Measurements by revision");
    for (const label of ["Revision", "Function", "CC", "Cognitive", "Decisions", "Boolean", "Nesting", "Match"]) {
      const th = node("th", label);
      th.scope = "col";
      row.append(th);
    }
    const body = table.createTBody();
    for (const p of points) {
      const tr = body.insertRow();
      const revision = tr.insertCell();
      revision.append(node("strong", "r" + p.revision), node("small", p.date));
      revision.title = p.sha;
      const fn = tr.insertCell();
      fn.append(node("code", p.name), node("small", p.path + " · " + p.span));
      for (const key of ["cc", "cognitive", "decisions", "boolean", "nesting", "evidence"]) {
        const cell = tr.insertCell();
        cell.textContent = p[key];
        cell.className = key;
      }
    }
    wrapper.append(table);
    return wrapper;
  }

  function show(track) {
    selected = track;
    for (const button of list.children) {
      button.setAttribute("aria-pressed", String(Boolean(track && button.dataset.key === track.id)));
    }
    detail.replaceChildren();
    if (!track) {
      detail.append(node("h2", "No matching tracks"), node("p", "Try another name, path or filter.", "note"));
      return;
    }
    const points = track.points;
    const first = points[0], last = points.at(-1);
    const nameChanged = first.name !== last.name || first.path !== last.path;
    detail.append(node("div", track.id + " · " + track.language + " · " + points.length + " observations", "eyebrow"),
      node("h2", last.name), node("p", last.path, "path"));
    if (nameChanged) detail.append(node("p", "From " + first.path + " / " + first.name, "prior"));
    const legend = node("div", undefined, "legend");
    for (const key of ["cc", "cognitive"]) {
      const peak = points.reduce((v, p) => Math.max(v, p[key]), 0);
      const item = node("div", undefined, key);
      item.append(node("span", key === "cc" ? "Cyclomatic" : "Cognitive"),
        node("b", first[key] + " → " + last[key]),
        node("small", "net " + signed(last[key] - first[key]) + " · peak " + peak));
      legend.append(item);
    }
    detail.append(legend, chart(points), pointTable(points));
  }

  function displayPage() {
    const start = page * pageSize;
    const subset = matches.slice(start, start + pageSize);
    get("prev").disabled = page === 0;
    get("next").disabled = start + pageSize >= matches.length;
    get("results").textContent = subset.length
      ? (start + 1) + "–" + (start + subset.length) + " of " + matches.length
      : "0 tracks";
    list.replaceChildren();
    list.scrollTop = 0;
    for (const t of subset) {
      const button = node("button");
      button.dataset.key = t.id;
      const last = t.points.at(-1);
      const net = last.cc - t.points[0].cc;
      button.append(node("strong", last.name), node("span", "ΔCC " + signed(net)),
        node("small", last.path));
      button.title = last.path + " / " + last.name;
      button.addEventListener("click", () => show(t));
      list.append(button);
    }
    show(subset.includes(selected) ? selected : subset[0]);
  }

  function applyFilters() {
    const q = query.value.toLowerCase().trim();
    matches = data.tracks.filter(t =>
      (filter.value === "all" || t.flags.includes(filter.value)) &&
      (!q || t.points.some(p => (p.name + " " + p.path + " " + p.sha).toLowerCase().includes(q)))
    );
    page = 0;
    displayPage();
  }

  get("prev").addEventListener("click", () => { page--; displayPage(); });
  get("next").addEventListener("click", () => { page++; displayPage(); });
  query.addEventListener("input", applyFilters);
  filter.addEventListener("change", applyFilters);
  filter.value = data.all ? "all" : "changed";
  applyFilters();
})();
