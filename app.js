/* Blackrock Villas – First Floor Planner
 * Plain JS, no build. Data comes from data/buildings.json and data/<building>/apartments.json
 * (made by tools/extract.py). Apartments are keyed "<building>-<number>", e.g. "cv-12".
 * World units in the planner are metres; the apartment's top-left bbox corner is (0, 0).
 */
(() => {
  "use strict";

  const SVGNS = "http://www.w3.org/2000/svg";
  const STORE = "bv-planner:v1:";
  const TYPE_COLORS = { "1-Bed": "#f7dfec", "2-Bed": "#b0dde6", "3-Bed": "#fef7ba", "Studio": "#bbd5bb" };
  const TYPE_ORDER = ["Studio", "1-Bed", "2-Bed", "3-Bed"];
  const SNAP = 0.05; // m

  // ---------- furniture catalogue (sizes in cm, width x depth) ----------
  const CATALOG = [
    ["Beds", [
      ["bed", "Single bed", 90, 190], ["bed", "Small double bed", 120, 190], ["bed", "Double bed", 135, 190],
      ["bed", "King bed", 150, 200], ["bed", "Super king bed", 180, 200], ["storage", "Bedside table", 45, 40],
      ["bed", "Cot", 60, 120]]],
    ["Living", [
      ["sofa", "2-seat sofa", 160, 90], ["sofa", "3-seat sofa", 210, 90], ["cornersofa", "Corner sofa", 250, 160],
      ["sofa", "Armchair", 85, 85], ["table", "Coffee table", 110, 60], ["tv", "TV unit", 160, 45],
      ["storage", "Bookcase", 80, 30]]],
    ["Dining", [
      ["table", "Dining table (4)", 120, 80], ["table", "Dining table (6)", 180, 90], ["roundtable", "Round table", 100, 100],
      ["chair", "Dining chair", 45, 50], ["roundtable", "Stool", 38, 38]]],
    ["Storage & work", [
      ["wardrobe", "Wardrobe 1 m", 100, 60], ["wardrobe", "Wardrobe 2 m", 200, 60], ["storage", "Chest of drawers", 80, 45],
      ["table", "Desk", 120, 60], ["chair", "Office chair", 60, 60]]],
    ["Kitchen", [
      ["counter", "Base unit", 60, 60], ["sink", "Sink unit", 100, 60], ["hob", "Hob / oven", 60, 60],
      ["fridge", "Fridge-freezer", 60, 65], ["fridge", "American fridge", 90, 75], ["washer", "Dishwasher", 60, 60],
      ["washer", "Washing machine", 60, 60]]],
    ["Bathroom", [
      ["bath", "Bath", 170, 70], ["shower", "Shower tray", 90, 90], ["wc", "Toilet", 40, 70], ["basin", "Basin", 55, 45]]],
    ["Other", [["rug", "Rug", 200, 140], ["plant", "Plant", 40, 40]]],
  ];
  const KIND_COLOR = {
    bed: "#c9d7f2", sofa: "#e7c9a9", cornersofa: "#e7c9a9", chair: "#d9c6e8", table: "#e9dcc4", roundtable: "#e9dcc4",
    tv: "#cfd3da", storage: "#d8cbb8", wardrobe: "#d8cbb8", counter: "#e3e6ea", sink: "#e3e6ea", hob: "#e3e6ea",
    fridge: "#e3e6ea", washer: "#e3e6ea", bath: "#dff0f7", shower: "#dff0f7", wc: "#ffffff", basin: "#ffffff",
    rug: "#f1e3d3", plant: "#bfe0b0", custom: "#ffd8b0", poly: "#ffd8b0", lshape: "#ffd8b0", ushape: "#ffd8b0",
    oval: "#ffd8b0",
  };

  // ---------- helpers ----------
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const el = (tag, attrs = {}, parent) => {
    const n = document.createElementNS(SVGNS, tag);
    for (const k in attrs) if (attrs[k] !== undefined && attrs[k] !== null) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  };
  const round = (v, s) => Math.round(v / s) * s;
  const fmt = (v, d = 2) => (+v).toFixed(d);
  const uid = () => Math.random().toString(36).slice(2, 10);
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  // ---------- state ----------
  const BLD = {};          // building id -> {id, name, floor, metersPerUnit, counterCheck, apartments, planViewBox}
  let BLIST = [];          // buildings in display order
  let APTS = [];           // all apartments of all buildings; each has .b (building id) and .key
  const bld = (a) => BLD[a.b];
  const aptTitle = (a) => `${bld(a).name} · Apt ${a.apt}`;
  const m2Text = (a) => a.m2Range ? `≈${a.m2} m² (brochure ${a.m2Range[0]}–${a.m2Range[1]})` : `${a.m2} m²`;
  const storeKey = (a) => STORE + a.b + "-apt-" + a.apt;
  const svgCache = new Map();
  const prefs = Object.assign({ grid: true, fade: true, labels: true, types: TYPE_ORDER.slice() },
    JSON.parse(localStorage.getItem(STORE + "prefs2") || "{}"));
  const savePrefs = () => localStorage.setItem(STORE + "prefs2", JSON.stringify(prefs));

  let apt = null;        // current apartment record
  let items = [];        // furniture of current apartment
  let selected = null;   // id
  let tool = "select";
  let view = null;       // {x, y, w, h} viewBox in metres
  let W = 0, H = 0;      // apartment bbox size in metres

  const stage = $("#stage");
  const gPlan = $("#plan"), gItems = $("#items"), gOverlay = $("#overlay"), gScale = $("#scalebar"), rGrid = $("#grid");

  // ---------- boot ----------
  const getJSON = (u) => fetch(u).then((r) => { if (!r.ok) throw new Error(`${u}: ${r.status}`); return r.json(); });
  getJSON("data/buildings.json").then((list) => Promise.all(list.map(async (b) => {
    const d = await getJSON(b.json);
    BLD[b.id] = Object.assign({}, d, b);
    for (const a of d.apartments) { a.b = b.id; a.key = b.id + "-" + a.apt; }
    return d.apartments;
  })).then((lists) => { APTS = lists.flat(); BLIST = list.map((b) => BLD[b.id]); return list; })).then((list) => {
    migrateStorage();
    buildOverview(list);
    buildCatalog();
    window.addEventListener("hashchange", route);
    route();
  }).catch((e) => {
    document.querySelector("main").innerHTML =
      `<p style="padding:20px">Could not load the plan data (${esc(e.message)}). If you opened the file directly, serve the folder instead: <code>python -m http.server</code>.</p>`;
  });

  // Layouts saved before there were two buildings belong to Garden View ("apt-12" -> "gv-apt-12").
  function migrateStorage() {
    try {
      const keys = [];
      for (let i = 0; i < localStorage.length; i++) keys.push(localStorage.key(i));
      for (const k of keys) {
        const m = k && k.match(/^(.*)apt-(\d+)$/);
        if (m && m[1] === STORE && localStorage.getItem(STORE + "gv-apt-" + m[2]) === null) {
          localStorage.setItem(STORE + "gv-apt-" + m[2], localStorage.getItem(k));
        }
      }
    } catch (err) { console.warn("migration failed", err); }
  }

  function route() {
    const old = location.hash.match(/^#apt-(\d+)$/);
    if (old) { location.replace("#gv-" + old[1]); return; }
    const m = location.hash.match(/^#([a-z]+-\d+)$/);
    const a = m && APTS.find((x) => x.key === m[1]);
    if (a) openPlanner(a);
    else showOverview();
  }

  // =====================================================================
  // Overview
  // =====================================================================
  async function buildOverview(list) {
    const host = $("#ov-plans");
    const tip = $("#ov-tip");
    const aspect = (b) => b.planViewBox[2] / b.planViewBox[3];
    host.style.setProperty("--asum", list.reduce((t, b) => t + aspect(BLD[b.id]), 0).toFixed(3));
    const panels = list.map((b) => {
      const panel = document.createElement("section");
      panel.className = "ov-plan";
      panel.style.flexGrow = aspect(BLD[b.id]).toFixed(3);
      panel.innerHTML = `<h2>${esc(b.name)} <span>${esc(b.floor)}</span></h2><div class="ov-svg" aria-label="${esc(b.name)} ${esc(b.floor)} plan"></div>`;
      host.insertBefore(panel, tip);
      return panel;
    });
    await Promise.all(list.map(async (b, i) => {
      const txt = await fetch(b.overview).then((r) => r.text());
      const box = panels[i].querySelector(".ov-svg");
      box.innerHTML = txt.replace(/id="hatch"/g, `id="hatchO-${b.id}"`).replace(/#hatch\)/g, `#hatchO-${b.id})`);
      const svg = box.querySelector("svg");
      svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
      const hits = el("g", { class: "hits" });
      svg.insertBefore(hits, svg.querySelector(".labels"));
      for (const a of BLD[b.id].apartments) {
        const go = () => (location.hash = "#" + a.key);
        const p = el("polygon", {
          class: "hit", points: a.poly.map((q) => q.join(",")).join(" "), tabindex: 0, role: "link",
          "data-key": a.key, "aria-label": `${aptTitle(a)}, ${a.name}, ${a.type}, ${a.m2} square metres`,
        }, hits);
        p.addEventListener("click", go);
        p.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
        p.addEventListener("pointerenter", () => highlight(a.key, true));
        p.addEventListener("pointerleave", () => { highlight(a.key, false); tip.hidden = true; });
        p.addEventListener("pointermove", (e) => {
          const hb = host.getBoundingClientRect();
          const n = countSaved(a);
          tip.innerHTML = `<b>${esc(aptTitle(a))} · ${esc(a.name)}</b><br>${a.type} · ${m2Text(a)} · ${a.ft2.toLocaleString()} ft²` +
            (n ? `<br>${n} items placed` : "");
          tip.hidden = false;
          tip.style.left = Math.max(4, Math.min(e.clientX - hb.left + 14, hb.width - tip.offsetWidth - 6)) + "px";
          tip.style.top = (e.clientY - hb.top + 14) + "px";
        });
      }
    }));
    applyTypeFilter();
  }

  function highlight(key, on) {
    $$(`.hit[data-key="${key}"]`).forEach((h) => h.classList.toggle("hl", on));
    $$(`.apt-list a[data-key="${key}"]`).forEach((h) => h.classList.toggle("hl", on));
  }

  function countSaved(a) {
    try { return (JSON.parse(localStorage.getItem(storeKey(a))) || { items: [] }).items.length; } catch { return 0; }
  }

  function buildList() {
    const ul = $("#apt-list");
    ul.innerHTML = "";
    for (const b of BLIST) {
      const shown = b.apartments.filter((a) => prefs.types.includes(a.type)).sort((x, y) => x.apt - y.apt);
      const h = document.createElement("li");
      h.className = "grp";
      h.textContent = `${b.name} · ${b.floor}`;
      ul.appendChild(h);
      if (!shown.length) {
        const li = document.createElement("li");
        li.className = "none";
        li.textContent = "No apartments of the chosen types.";
        ul.appendChild(li);
      }
      for (const a of shown) {
        const n = countSaved(a);
        const li = document.createElement("li");
        li.innerHTML = `<a href="#${a.key}" data-key="${a.key}">
          <span class="no"><i style="background:${TYPE_COLORS[a.type]}"></i>${a.apt}</span>
          <span>${esc(a.name)} <span class="sub">${a.type}</span>${n ? ` <span class="saved">· ${n} items</span>` : ""}</span>
          <span class="m2">${a.m2Range ? "≈" : ""}${a.m2} m²</span></a>`;
        const link = li.firstElementChild;
        link.addEventListener("pointerenter", () => highlight(a.key, true));
        link.addEventListener("pointerleave", () => highlight(a.key, false));
        ul.appendChild(li);
      }
    }
  }

  function buildLegend() {
    const lg = $("#legend");
    lg.innerHTML = "";
    for (const t of TYPE_ORDER) {
      const count = APTS.filter((a) => a.type === t).length;
      if (!count) continue;
      const b = document.createElement("button");
      b.type = "button";
      b.setAttribute("aria-pressed", prefs.types.includes(t));
      b.innerHTML = `<i style="background:${TYPE_COLORS[t]}"></i>${t} (${count})`;
      b.addEventListener("click", () => {
        prefs.types = prefs.types.includes(t) ? prefs.types.filter((x) => x !== t) : prefs.types.concat(t);
        savePrefs();
        applyTypeFilter();
      });
      lg.appendChild(b);
    }
  }

  function applyTypeFilter() {
    buildLegend();
    buildList();
    for (const h of $$(".hit")) {
      const a = APTS.find((x) => x.key === h.dataset.key);
      const on = prefs.types.includes(a.type);
      h.style.display = on ? "" : "none";
    }
  }

  function showOverview() {
    $("#planner").hidden = true;
    $("#overview").hidden = false;
    document.title = "Blackrock Villas – First Floor Planner";
    apt = null;
    if (APTS.length) buildList();
  }

  // =====================================================================
  // Planner
  // =====================================================================
  async function openPlanner(a) {
    $("#overview").hidden = true;
    $("#planner").hidden = false;
    document.title = `${aptTitle(a)} ${a.name} – Blackrock Villas Planner`;
    apt = a;
    const k = bld(a).metersPerUnit;
    // Units drawn at an angle are turned by a.rot so their walls are square to the screen;
    // a.rbox is their bbox in that turned frame.
    const [x0, y0, x1, y1] = a.rot ? a.rbox : a.bbox;
    W = (x1 - x0) * k;
    H = (y1 - y0) * k;

    $("#pl-name").textContent = `${aptTitle(a)} · ${a.name}`;
    $("#pl-meta").textContent = `${a.type} · ${m2Text(a)} (${a.ft2.toLocaleString()} ft²) · about ${fmt(W, 1)} × ${fmt(H, 1)} m overall`;
    renderInfo();

    // plan drawing
    let txt = svgCache.get(a.key);
    if (!txt) {
      txt = await fetch(a.svg).then((r) => r.text());
      txt = txt.replace(/id="hatch"/g, 'id="hatchP"').replace(/#hatch\)/g, "#hatchP)");
      svgCache.set(a.key, txt);
    }
    if (apt !== a) return; // navigated away while loading
    const doc = new DOMParser().parseFromString(txt, "image/svg+xml");
    gPlan.replaceChildren(...[...doc.documentElement.childNodes].map((n) => document.importNode(n, true)));
    gPlan.setAttribute("transform", `scale(${k}) translate(${-x0} ${-y0})` + (a.rot ? ` rotate(${a.rot})` : ""));

    rGrid.setAttribute("x", 0); rGrid.setAttribute("y", 0);
    rGrid.setAttribute("width", fmt(W, 3)); rGrid.setAttribute("height", fmt(H, 3));
    drawScaleBar();

    // furniture
    try { items = loadItems(a); } catch { items = []; }
    selected = null;
    setTool("select");
    applyToggles();
    renderItems();
    fit();
  }

  // Layouts saved before a unit was turned (no "rot" stored) are moved into the turned frame.
  function loadItems(a) {
    const data = JSON.parse(localStorage.getItem(storeKey(a))) || { items: [] };
    const its = data.items || [];
    const from = data.rot || 0, to = a.rot || 0;
    if (from === to) return its;
    const k = bld(a).metersPerUnit;
    const frame = (rot) => {
      const [x0, y0] = rot ? a.rbox : a.bbox, r = rot * Math.PI / 180;
      return { x0, y0, c: Math.cos(r), s: Math.sin(r) };
    };
    const F = frame(from), T = frame(to);
    for (const it of its) {
      // world (m) -> turned plan units -> page plan units -> new turned frame -> world
      const u = it.x / k + F.x0, v = it.y / k + F.y0;
      const px = u * F.c + v * F.s, py = -u * F.s + v * F.c;
      const qx = px * T.c - py * T.s, qy = px * T.s + py * T.c;
      it.x = +((qx - T.x0) * k).toFixed(3);
      it.y = +((qy - T.y0) * k).toFixed(3);
      it.rot = Math.round(((it.rot || 0) + to - from) * 10) / 10;
    }
    return its;
  }

  function renderInfo() {
    const a = apt, B = bld(a), k = B.metersPerUnit, cc = B.counterCheck;
    const area = a.m2Range
      ? `Brochure area: <b>${a.m2Range[0]}–${a.m2Range[1]} m²</b> (one range for apts ${[a.apt].concat(a.sharedWith).sort((x, y) => x - y).join(", ")}).
        Outline area at our scale: ${fmt(a.areaAtGlobalScale, 1)} m², so about ${a.m2} m² is shown.<br>`
      : `Brochure area: <b>${a.m2} m²</b>. Outline area at our scale: ${fmt(a.areaAtGlobalScale, 1)} m²
        (${fmt((a.areaAtGlobalScale / a.m2 - 1) * 100, 1)}%).<br>`;
    const ranged = B.apartments.filter((x) => x.m2Range).length;
    $("#apt-info").innerHTML = `
      <h4>About this plan</h4>
      ${B.name}, ${B.floor.toLowerCase()}.<br>
      ${area}
      Scale: 1 m = ${fmt(1 / k, 2)} plan units, from the brochure areas of ${ranged ? `the ${B.apartments.length - ranged} units with a single area` : `all ${B.apartments.length} units`}
      (cross-checked: ${cc.found} kitchen counters measure ${cc.medianDepthAtAreaScaleM} m on average, standard is 0.60 m).<br>
      ${a.counterDepthM ? `Kitchen counter here: ${a.counterDepthM} m.<br>` : ""}
      ${a.rot ? `This unit is drawn at an angle in the brochure; it is turned ${fmt(Math.abs(a.rot), 0)}° here so the walls line up with the screen.<br>` : ""}
      Expect errors of a few centimetres per metre. The dashed orange line is the unit outline used for the area.
      ${a.balconies.length ? "<br>The recessed balcony is not counted in the floor area." : ""}`;
  }

  function drawScaleBar() {
    gScale.replaceChildren();
    const len = Math.max(2, Math.min(5, Math.floor(W)));
    const y = H + 0.45, h = 0.12;
    el("rect", { x: -0.15, y: y - 0.12, width: len + 0.5, height: 0.6, fill: "#fff", opacity: 0.9, rx: 0.05 }, gScale);
    for (let i = 0; i < len; i++) {
      el("rect", { x: i, y, width: 1, height: h, fill: i % 2 ? "#fff" : "#00163d", stroke: "#00163d", "stroke-width": 0.015 }, gScale);
    }
    for (let i = 0; i <= len; i++) {
      el("text", { x: i, y: y + h + 0.24, "font-size": 0.2, "text-anchor": "middle", fill: "#00163d", "font-family": "Arial, sans-serif" }, gScale)
        .textContent = i === len ? `${i} m` : i;
    }
  }

  // ---------- view: zoom & pan ----------
  function setView(v) {
    view = v;
    stage.setAttribute("viewBox", `${v.x} ${v.y} ${v.w} ${v.h}`);
    renderOverlay();
  }
  function fit() {
    const m = 0.6;
    setView({ x: -m, y: -m, w: W + 2 * m, h: H + 0.9 + 2 * m });
  }
  function toWorld(e) {
    const p = stage.createSVGPoint();
    p.x = e.clientX; p.y = e.clientY;
    return p.matrixTransform(stage.getScreenCTM().inverse());
  }
  function pxPerM() { return stage.getScreenCTM().a || 50; }

  stage.addEventListener("wheel", (e) => {
    if (!apt) return;
    e.preventDefault();
    const p = toWorld(e);
    const f = Math.exp(e.deltaY * (e.deltaMode === 1 ? 0.05 : 0.0015));
    const nw = Math.min(60, Math.max(0.8, view.w * f)), fx = nw / view.w;
    setView({ x: p.x - (p.x - view.x) * fx, y: p.y - (p.y - view.y) * fx, w: nw, h: view.h * fx });
  }, { passive: false });

  $("#fit").addEventListener("click", fit);
  window.addEventListener("resize", () => apt && renderOverlay());

  // ---------- toggles & tools ----------
  function applyToggles() {
    $("#t-grid").checked = prefs.grid;
    $("#t-fade").checked = prefs.fade;
    $("#t-labels").checked = prefs.labels;
    stage.classList.toggle("hide-grid", !prefs.grid);
    stage.classList.toggle("fade", prefs.fade);
    stage.classList.toggle("no-labels", !prefs.labels);
  }
  for (const [id, key] of [["#t-grid", "grid"], ["#t-fade", "fade"], ["#t-labels", "labels"]]) {
    $(id).addEventListener("change", (e) => { prefs[key] = e.target.checked; savePrefs(); applyToggles(); });
  }

  function setTool(t) {
    tool = t;
    draft = null;
    measure = null;
    $$(".tool").forEach((b) => b.classList.toggle("active", b.dataset.tool === t));
    stage.classList.toggle("tool-measure", t === "measure");
    stage.classList.toggle("tool-poly", t === "poly");
    $("#stage-hint").textContent = {
      select: "Drag empty space to pan, scroll to zoom. Select an item: drag to move (Alt = no snapping), drag the round handle to rotate (Shift = free angle), Delete to remove.",
      measure: "Drag to measure a distance. Shift keeps the line straight. Esc to stop.",
      poly: "Click the corners of your shape. Shift keeps lines straight. Double-click, Enter, or click the first point to finish. Esc to cancel.",
    }[t];
    renderOverlay();
  }
  $$(".tool").forEach((b) => b.addEventListener("click", () => setTool(b.dataset.tool)));

  // ---------- catalogue ----------
  function buildCatalog() {
    const host = $("#cat-list");
    for (const [group, list] of CATALOG) {
      const g = document.createElement("div");
      g.className = "cat-group";
      g.innerHTML = `<h4>${group}</h4>`;
      for (const [kind, label, w, d] of list) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "cat-item";
        b.innerHTML = `<span>${label}</span><small>${kind === "roundtable" || kind === "plant" ? "Ø" + w : w + "×" + d}</small>`;
        b.addEventListener("click", () => addItem(makeItem(kind, label, w / 100, d / 100)));
        g.appendChild(b);
      }
      host.appendChild(g);
    }
    const cf = $("#custom-shape");
    const readCustom = () => {
      const f = new FormData(cf);
      return {
        shape: f.get("shape"), label: (f.get("label") || "").trim(),
        w: +f.get("w") / 100, d: +f.get("d") / 100, a: +f.get("a") / 100, b: +f.get("b") / 100,
      };
    };
    const updateCustom = () => {
      const c = readCustom();
      const legs = c.shape === "lshape" || c.shape === "ushape";
      $("#leg-fields").hidden = !legs;
      const err = shapeError(c);
      $("#shape-err").hidden = !err;
      $("#shape-err").textContent = err || "";
      drawPreview(c, err);
    };
    cf.addEventListener("input", updateCustom);
    cf.addEventListener("change", (e) => {
      if (e.target.name !== "shape") return;
      // sensible starting sizes per shape (an L-shape defaults to a corner sofa)
      const presets = { rect: [100, 60, "Item"], lshape: [250, 160, "L-shaped sofa"], ushape: [300, 200, "U-shaped sofa"], oval: [120, 120, "Round table"] };
      const [w, d, name] = presets[e.target.value];
      cf.w.value = w; cf.d.value = d;
      if (["Item", "L-shaped sofa", "U-shaped sofa", "Round table"].includes(cf.label.value)) cf.label.value = name;
      updateCustom();
    });
    cf.addEventListener("submit", (e) => {
      e.preventDefault();
      const c = readCustom();
      if (shapeError(c)) return;
      const kind = { rect: "custom", lshape: "lshape", ushape: "ushape", oval: "oval" }[c.shape];
      const it = makeItem(kind, c.label || "Item", c.w, c.d);
      if (kind === "lshape" || kind === "ushape") { it.a = c.a; it.b = c.b; it.pts = shapePts(it); }
      addItem(it);
    });
    updateCustom();
  }

  // ---------- parametric shapes ----------
  // L-shape: back arm along the top (depth A, full width W) + side arm on the right
  // (width B, full depth D). U-shape: back arm + both side arms. Centred, before rotation.
  function shapePts(it) {
    const { w, d, a, b } = it, x0 = -w / 2, x1 = w / 2, y0 = -d / 2, y1 = d / 2;
    let p;
    if (it.kind === "lshape") p = [[x0, y0], [x1, y0], [x1, y1], [x1 - b, y1], [x1 - b, y0 + a], [x0, y0 + a]];
    else p = [[x0, y0], [x1, y0], [x1, y1], [x1 - b, y1], [x1 - b, y0 + a], [x0 + b, y0 + a], [x0 + b, y1], [x0, y1]];
    if (it.mirror) p = p.map(([x, y]) => [-x, y]).reverse();
    return p.map(([x, y]) => [+x.toFixed(4), +y.toFixed(4)]);
  }

  function shapeError(c) {
    const kind = c.shape || c.kind;
    if (!(c.w >= 0.05 && c.w <= 10 && c.d >= 0.05 && c.d <= 10)) return "Width and depth must be 5–1000 cm.";
    if (kind === "lshape" || kind === "ushape") {
      if (!(c.a >= 0.05) || !(c.b >= 0.05)) return "A and B must be at least 5 cm.";
      if (c.a >= c.d) return "Back A must be smaller than depth D.";
      if (kind === "lshape" && c.b >= c.w) return "Side B must be smaller than width W.";
      if (kind === "ushape" && 2 * c.b >= c.w) return "Two sides B must fit inside width W.";
    }
    return "";
  }

  function drawPreview(c, err) {
    const svg = $("#shape-preview");
    svg.replaceChildren();
    if (err) return;
    const s = Math.min(90 / c.w, 60 / c.d); // fit into the preview box
    const W = c.w * s, D = c.d * s, x0 = -W / 2, y0 = -D / 2 - 4;
    const st = { fill: "#ffd8b0", stroke: "#2b3447", "stroke-width": 1.2 };
    if (c.shape === "oval") el("ellipse", Object.assign({ cx: 0, cy: y0 + D / 2, rx: W / 2, ry: D / 2 }, st), svg);
    else if (c.shape === "rect") el("rect", Object.assign({ x: x0, y: y0, width: W, height: D }, st), svg);
    else {
      const pts = shapePts({ kind: c.shape, w: c.w, d: c.d, a: c.a, b: c.b });
      el("polygon", Object.assign({ points: pts.map(([x, y]) => `${x * s},${y * s - 4}`).join(" ") }, st), svg);
    }
    const t = (x, y, s2, anchor) => {
      const n = el("text", { x, y, "font-size": 9, "font-weight": 700, fill: "#e4572e", "text-anchor": anchor || "middle", "font-family": "Arial, sans-serif" }, svg);
      n.textContent = s2;
    };
    const dim = { stroke: "#e4572e", "stroke-width": 0.8 };
    el("line", Object.assign({ x1: x0, y1: y0 + D + 5, x2: x0 + W, y2: y0 + D + 5 }, dim), svg);
    t(0, y0 + D + 14, "W");
    el("line", Object.assign({ x1: x0 - 5, y1: y0, x2: x0 - 5, y2: y0 + D }, dim), svg);
    t(x0 - 8, y0 + D / 2 + 3, "D", "end");
    if (c.shape === "lshape" || c.shape === "ushape") {
      const A = c.a * s, B = c.b * s;
      t(x0 + (c.shape === "lshape" ? (W - B) / 2 : W / 2), y0 + A / 2 + 3, "A");
      t(x0 + W - B / 2, y0 + A + (D - A) / 2 + 3, "B");
    }
  }

  function makeItem(kind, label, w, d) {
    const it = { id: uid(), kind, label, w, d, x: 0, y: 0, rot: 0, color: KIND_COLOR[kind] || "#ffd8b0" };
    if (kind === "cornersofa") { // catalogue corner sofa = L-shape with 90 cm arms
      Object.assign(it, { kind: "lshape", a: 0.9, b: 0.9, color: KIND_COLOR.sofa });
      it.pts = shapePts(it);
    }
    return it;
  }

  function addItem(it) {
    if (!apt) return;
    // centre of the visible part of the apartment
    const cx = Math.min(W, Math.max(0, view.x + view.w / 2)), cy = Math.min(H, Math.max(0, view.y + view.h / 2));
    it.x = round(cx, SNAP); it.y = round(cy, SNAP);
    items.push(it);
    selected = it.id;
    changed();
  }

  // ---------- items: render ----------
  const sw = { "vector-effect": "non-scaling-stroke", stroke: "#2b3447", "stroke-width": 1.1 };
  const thin = { "vector-effect": "non-scaling-stroke", stroke: "#2b3447", "stroke-width": 0.7, fill: "none" };

  function drawShape(it, g) {
    const { w, d } = it, x = -w / 2, y = -d / 2, c = it.color;
    const R = (a) => el("rect", Object.assign({}, sw, a), g);
    switch (it.kind) {
      case "bed": {
        R({ x, y, width: w, height: d, fill: c, rx: 0.03 });
        const pw = w >= 1.1 ? (w - 0.24) / 2 : w - 0.16;
        for (let i = 0; i < (w >= 1.1 ? 2 : 1); i++) {
          el("rect", Object.assign({}, thin, { x: x + 0.08 + i * (pw + 0.08), y: y + 0.07, width: pw, height: 0.3, rx: 0.06, fill: "#fff" }), g);
        }
        el("path", Object.assign({}, thin, { d: `M${x} ${y + 0.48}H${x + w}M${x} ${y + 0.48}L${x + w * 0.25} ${y + 0.62}` }), g);
        break;
      }
      case "sofa": {
        R({ x, y, width: w, height: d, fill: c, rx: 0.06 });
        const arm = Math.min(0.2, w * 0.15), back = Math.min(0.22, d * 0.28);
        el("path", Object.assign({}, thin, { d: `M${x + arm} ${y + d}V${y + back}H${x + w - arm}V${y + d}` }), g);
        const n = Math.max(1, Math.round((w - 2 * arm) / 0.6));
        let p = "";
        for (let i = 1; i < n; i++) { const xi = x + arm + i * (w - 2 * arm) / n; p += `M${xi} ${y + back}V${y + d}`; }
        if (p) el("path", Object.assign({}, thin, { d: p }), g);
        break;
      }
      case "cornersofa": case "poly": case "custompoly": case "lshape": case "ushape": {
        el("polygon", Object.assign({}, sw, { points: it.pts.map((q) => q.join(",")).join(" "), fill: c }), g);
        break;
      }
      case "chair": {
        R({ x, y, width: w, height: d, fill: c, rx: 0.05 });
        el("rect", Object.assign({}, thin, { x: x + 0.03, y: y + 0.02, width: w - 0.06, height: Math.min(0.1, d * 0.2), rx: 0.03 }), g);
        break;
      }
      case "roundtable": case "plant": case "oval": {
        el("ellipse", Object.assign({}, sw, { cx: 0, cy: 0, rx: w / 2, ry: d / 2, fill: c }), g);
        if (it.kind === "plant") el("circle", Object.assign({}, thin, { r: Math.min(w, d) * 0.22 }), g);
        break;
      }
      case "wardrobe": {
        R({ x, y, width: w, height: d, fill: c });
        el("path", Object.assign({}, thin, { d: `M${x} ${y}L${x + w} ${y + d}M${x + w} ${y}L${x} ${y + d}` }), g);
        break;
      }
      case "storage": case "tv": {
        R({ x, y, width: w, height: d, fill: c });
        el("path", Object.assign({}, thin, { d: `M${x} ${y + d * 0.75}H${x + w}` }), g);
        break;
      }
      case "counter": {
        R({ x, y, width: w, height: d, fill: c });
        el("path", Object.assign({}, thin, { d: `M${x} ${y + d - 0.05}H${x + w}` }), g);
        break;
      }
      case "hob": {
        R({ x, y, width: w, height: d, fill: c });
        const r = Math.min(w, d) * 0.13;
        for (const [px, py] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) {
          el("circle", Object.assign({}, thin, { cx: px * w * 0.22, cy: py * d * 0.22, r }), g);
        }
        break;
      }
      case "sink": {
        R({ x, y, width: w, height: d, fill: c });
        el("rect", Object.assign({}, thin, { x: x + w * 0.12, y: y + d * 0.15, width: w * 0.45, height: d * 0.65, rx: 0.05 }), g);
        el("circle", Object.assign({}, thin, { cx: x + w * 0.345, cy: y + d * 0.1, r: 0.025 }), g);
        break;
      }
      case "fridge": {
        R({ x, y, width: w, height: d, fill: c });
        el("path", Object.assign({}, thin, { d: `M${x} ${y + d - 0.06}H${x + w}M${x + w * 0.5} ${y + 0.05}V${y + d - 0.06}` }), g);
        break;
      }
      case "washer": {
        R({ x, y, width: w, height: d, fill: c });
        el("circle", Object.assign({}, thin, { r: Math.min(w, d) * 0.3 }), g);
        break;
      }
      case "bath": {
        R({ x, y, width: w, height: d, fill: c });
        el("rect", Object.assign({}, thin, { x: x + 0.07, y: y + 0.07, width: w - 0.14, height: d - 0.14, rx: Math.min(0.2, d * 0.3) }), g);
        break;
      }
      case "shower": {
        R({ x, y, width: w, height: d, fill: c });
        el("path", Object.assign({}, thin, { d: `M${x} ${y}L${x + w} ${y + d}M${x + w} ${y}L${x} ${y + d}` }), g);
        el("circle", Object.assign({}, thin, { r: 0.04, fill: "#fff" }), g);
        break;
      }
      case "wc": {
        R({ x, y, width: w, height: d * 0.25, fill: c, rx: 0.02 });
        el("ellipse", Object.assign({}, sw, { cx: 0, cy: y + d * 0.25 + d * 0.375, rx: w * 0.45, ry: d * 0.375, fill: c }), g);
        break;
      }
      case "basin": {
        R({ x, y, width: w, height: d, fill: c, rx: 0.03 });
        el("ellipse", Object.assign({}, thin, { cx: 0, cy: d * 0.08, rx: w * 0.35, ry: d * 0.3 }), g);
        break;
      }
      case "rug": {
        R({ x, y, width: w, height: d, fill: c, "fill-opacity": 0.75, "stroke-dasharray": "4 3" });
        break;
      }
      default:
        R({ x, y, width: w, height: d, fill: c });
    }
  }

  function renderItems() {
    gItems.replaceChildren();
    for (const it of items) {
      const g = el("g", { class: "item", "data-id": it.id, transform: `translate(${it.x} ${it.y})` }, gItems);
      const r = el("g", { transform: `rotate(${it.rot})` }, g);
      drawShape(it, r);
      const fs = Math.max(0.07, Math.min(0.14, Math.min(it.w, it.d) / 4));
      const t = el("text", {
        class: "it-label", "text-anchor": "middle", "font-size": fs, fill: "#1b2335", "font-family": "Arial, sans-serif",
        "pointer-events": "none", y: -fs * 0.1,
      }, g);
      t.textContent = it.label;
      const t2 = el("text", {
        class: "it-label", "text-anchor": "middle", "font-size": fs * 0.8, fill: "#4b556b", "font-family": "Arial, sans-serif",
        "pointer-events": "none", y: fs * 0.95,
      }, g);
      t2.textContent = ["roundtable", "plant", "oval"].includes(it.kind) && Math.abs(it.w - it.d) < 0.005 ? `Ø${Math.round(it.w * 100)}` : `${Math.round(it.w * 100)}×${Math.round(it.d * 100)}`;
    }
    renderOverlay();
    renderProps();
  }

  // overlay: selection box, rotate handle, measure line, polygon draft
  let measure = null; // {a:{x,y}, b:{x,y}}
  let draft = null;   // {pts:[], cur:{x,y}}
  function renderOverlay() {
    gOverlay.replaceChildren();
    if (!apt || !view) return;
    const px = 1 / pxPerM();
    const it = items.find((i) => i.id === selected);
    if (it) {
      const g = el("g", { transform: `translate(${it.x} ${it.y}) rotate(${it.rot})` }, gOverlay);
      const pad = 4 * px;
      el("rect", {
        x: -it.w / 2 - pad, y: -it.d / 2 - pad, width: it.w + 2 * pad, height: it.d + 2 * pad, fill: "none",
        stroke: "#e4572e", "stroke-width": 1.5, "vector-effect": "non-scaling-stroke", "stroke-dasharray": "5 3", "pointer-events": "none",
      }, g);
      const hy = -it.d / 2 - pad - 22 * px;
      el("line", { x1: 0, y1: -it.d / 2 - pad, x2: 0, y2: hy, stroke: "#e4572e", "stroke-width": 1.5, "vector-effect": "non-scaling-stroke" }, g);
      el("circle", {
        class: "rot-handle", cx: 0, cy: hy, r: 7 * px, fill: "#fff", stroke: "#e4572e", "stroke-width": 2,
        "vector-effect": "non-scaling-stroke", style: "cursor: grab",
      }, g);
    }
    const label = (x, y, s) => {
      const fs = 13 * px;
      const t = el("text", {
        x, y, "font-size": fs, "text-anchor": "middle", fill: "#b3261e", "font-family": "Arial, sans-serif", "font-weight": 700,
        stroke: "#fff", "stroke-width": 3 * px, "paint-order": "stroke", "pointer-events": "none",
      }, gOverlay);
      t.textContent = s;
    };
    const line = (a, b, dash) => el("line", {
      x1: a.x, y1: a.y, x2: b.x, y2: b.y, stroke: "#b3261e", "stroke-width": 2, "vector-effect": "non-scaling-stroke",
      "stroke-dasharray": dash || null, "pointer-events": "none",
    }, gOverlay);
    if (measure) {
      line(measure.a, measure.b);
      for (const q of [measure.a, measure.b]) el("circle", { cx: q.x, cy: q.y, r: 3 * px, fill: "#b3261e" }, gOverlay);
      const L = Math.hypot(measure.b.x - measure.a.x, measure.b.y - measure.a.y);
      label((measure.a.x + measure.b.x) / 2, (measure.a.y + measure.b.y) / 2 - 6 * px, `${fmt(L)} m`);
    }
    if (draft && draft.pts.length) {
      const pts = draft.pts.concat(draft.cur ? [draft.cur] : []);
      el("polyline", {
        points: pts.map((q) => `${q.x},${q.y}`).join(" "), fill: "rgba(228,87,46,.12)", stroke: "#b3261e", "stroke-width": 2,
        "vector-effect": "non-scaling-stroke", "pointer-events": "none",
      }, gOverlay);
      for (let i = 0; i < pts.length - 1; i++) {
        const a = pts[i], b = pts[i + 1], L = Math.hypot(b.x - a.x, b.y - a.y);
        if (L > 0.05) label((a.x + b.x) / 2, (a.y + b.y) / 2 - 5 * px, `${fmt(L)} m`);
      }
      draft.pts.forEach((q, i) => el("circle", { cx: q.x, cy: q.y, r: (i === 0 ? 6 : 3) * px, fill: i === 0 ? "#fff" : "#b3261e", stroke: "#b3261e", "stroke-width": 2, "vector-effect": "non-scaling-stroke" }, gOverlay));
    }
  }

  // ---------- pointer interaction ----------
  let drag = null;
  stage.addEventListener("pointerdown", (e) => {
    if (!apt) return;
    stage.focus({ preventScroll: true });
    const p = toWorld(e);
    if (e.button === 1 || (e.button === 0 && tool === "select" && !e.target.closest(".item, .rot-handle"))) {
      if (e.button === 0) { selected = null; renderOverlay(); renderProps(); }
      drag = { mode: "pan", sx: e.clientX, sy: e.clientY, v: Object.assign({}, view), k: 1 / pxPerM() };
      stage.classList.add("panning");
    } else if (e.button !== 0) {
      return;
    } else if (tool === "select" && e.target.closest(".rot-handle")) {
      const it = items.find((i) => i.id === selected);
      drag = { mode: "rotate", it };
    } else if (tool === "select") {
      const id = e.target.closest(".item").dataset.id;
      const it = items.find((i) => i.id === id);
      selected = id;
      drag = { mode: "move", it, p0: p, x0: it.x, y0: it.y, moved: false };
      renderItems();
    } else if (tool === "measure") {
      const a = { x: round(p.x, 0.01), y: round(p.y, 0.01) };
      measure = { a, b: Object.assign({}, a) };
      drag = { mode: "measure" };
      renderOverlay();
    } else if (tool === "poly") {
      let q = snapPoint(p, e);
      if (!draft) draft = { pts: [], cur: null };
      const first = draft.pts[0];
      const now = performance.now();
      const dbl = draft.lastDown && now - draft.lastDown.t < 400 &&
        Math.hypot(e.clientX - draft.lastDown.x, e.clientY - draft.lastDown.y) < 6;
      draft.lastDown = { t: now, x: e.clientX, y: e.clientY };
      if (dbl || (first && draft.pts.length >= 3 && Math.hypot(q.x - first.x, q.y - first.y) < 10 / pxPerM())) {
        finishPoly();
        return;
      }
      const last = draft.pts[draft.pts.length - 1];
      if (!last || Math.hypot(q.x - last.x, q.y - last.y) > 0.005) draft.pts.push(q);
      renderOverlay();
      return;
    }
    stage.setPointerCapture(e.pointerId);
  });

  function snapPoint(p, e) {
    let q = { x: round(p.x, SNAP), y: round(p.y, SNAP) };
    const last = draft && draft.pts[draft.pts.length - 1];
    if (e.shiftKey && last) {
      if (Math.abs(q.x - last.x) > Math.abs(q.y - last.y)) q.y = last.y; else q.x = last.x;
    }
    return q;
  }

  stage.addEventListener("pointermove", (e) => {
    if (!apt) return;
    if (tool === "poly" && draft && !drag) {
      draft.cur = snapPoint(toWorld(e), e);
      renderOverlay();
      return;
    }
    if (!drag) return;
    if (drag.mode === "pan") {
      const k = drag.k;
      setView({ x: drag.v.x - (e.clientX - drag.sx) * k, y: drag.v.y - (e.clientY - drag.sy) * k, w: drag.v.w, h: drag.v.h });
      return;
    }
    const p = toWorld(e);
    if (drag.mode === "move") {
      const s = e.altKey ? 0.005 : SNAP;
      drag.it.x = round(drag.x0 + p.x - drag.p0.x, s);
      drag.it.y = round(drag.y0 + p.y - drag.p0.y, s);
      drag.moved = true;
      const g = gItems.querySelector(`[data-id="${drag.it.id}"]`);
      if (g) g.setAttribute("transform", `translate(${drag.it.x} ${drag.it.y})`);
      renderOverlay();
    } else if (drag.mode === "rotate") {
      let a = Math.atan2(p.y - drag.it.y, p.x - drag.it.x) * 180 / Math.PI + 90;
      a = e.shiftKey ? Math.round(a) : Math.round(a / 15) * 15;
      drag.it.rot = ((a % 360) + 360) % 360;
      renderItems();
    } else if (drag.mode === "measure") {
      let b = { x: round(p.x, 0.01), y: round(p.y, 0.01) };
      if (e.shiftKey) { if (Math.abs(b.x - measure.a.x) > Math.abs(b.y - measure.a.y)) b.y = measure.a.y; else b.x = measure.a.x; }
      measure.b = b;
      renderOverlay();
    }
  });

  const endDrag = () => {
    if (!drag) return;
    if (drag.mode === "move" || drag.mode === "rotate") changed();
    drag = null;
    stage.classList.remove("panning");
  };
  stage.addEventListener("pointerup", endDrag);
  stage.addEventListener("pointercancel", endDrag);
  stage.addEventListener("dblclick", (e) => {
    if (tool === "poly" && draft) { e.preventDefault(); finishPoly(); }
  });

  function finishPoly() {
    if (!draft) return;
    const pts = draft.pts.filter((q, i, a) => i === 0 || Math.hypot(q.x - a[i - 1].x, q.y - a[i - 1].y) > 0.005);
    if (pts.length > 1 && Math.hypot(pts[0].x - pts[pts.length - 1].x, pts[0].y - pts[pts.length - 1].y) < 0.005) pts.pop();
    draft = null;
    if (pts.length < 3) { renderOverlay(); return; }
    const xs = pts.map((q) => q.x), ys = pts.map((q) => q.y);
    const minx = Math.min(...xs), maxx = Math.max(...xs), miny = Math.min(...ys), maxy = Math.max(...ys);
    const cx = (minx + maxx) / 2, cy = (miny + maxy) / 2;
    const label = "Custom shape"; // renamed in the side panel, which gets focus below
    items.push({
      id: uid(), kind: "poly", label, x: cx, y: cy, rot: 0, w: maxx - minx, d: maxy - miny, color: KIND_COLOR.poly,
      pts: pts.map((q) => [+(q.x - cx).toFixed(3), +(q.y - cy).toFixed(3)]),
    });
    selected = items[items.length - 1].id;
    setTool("select");
    changed();
    // after the browser's own mousedown focus handling
    setTimeout(() => { form.label.focus(); form.label.select(); }, 60);
  }

  // ---------- keyboard ----------
  document.addEventListener("keydown", (e) => {
    if (!apt || $("#planner").hidden) return;
    if (e.target.closest && e.target.closest("input, textarea, select")) return;
    const it = items.find((i) => i.id === selected);
    const k = e.key;
    if (k === "Escape") {
      if (draft || measure) { draft = null; measure = null; renderOverlay(); }
      else if (tool !== "select") setTool("select");
      else { selected = null; renderOverlay(); renderProps(); }
    } else if (k === "Enter" && draft) { finishPoly(); }
    else if ((k === "Delete" || k === "Backspace") && it) { e.preventDefault(); removeSelected(); }
    else if ((k === "r" || k === "R") && it && !e.ctrlKey && !e.metaKey) { it.rot = (it.rot + (e.shiftKey ? 270 : 90)) % 360; changed(); }
    else if ((k === "]" || k === "[") && it) { reorder(k === "]" ? (e.shiftKey ? Infinity : 1) : (e.shiftKey ? -Infinity : -1)); }
    else if ((k === "}" || k === "{") && it) { reorder(k === "}" ? Infinity : -Infinity); }
    else if ((k === "d" || k === "D") && (e.ctrlKey || e.metaKey) && it) { e.preventDefault(); duplicate(); }
    else if ((k === "f" || k === "F") && !e.ctrlKey && !e.metaKey && it && it.pts) { mirror(); }
    else if (k.startsWith("Arrow") && it) {
      e.preventDefault();
      const s = e.shiftKey ? 0.1 : 0.01;
      if (k === "ArrowLeft") it.x -= s; if (k === "ArrowRight") it.x += s;
      if (k === "ArrowUp") it.y -= s; if (k === "ArrowDown") it.y += s;
      it.x = +it.x.toFixed(3); it.y = +it.y.toFixed(3);
      changed();
    } else if (!e.ctrlKey && !e.metaKey && !e.altKey) {
      if (k === "v") setTool("select"); else if (k === "m") setTool("measure"); else if (k === "p") setTool("poly");
    }
  });

  // ---------- properties panel ----------
  const form = $("#props-form");
  function renderProps() {
    const it = items.find((i) => i.id === selected);
    form.hidden = !it;
    $("#props-empty").hidden = !!it;
    if (!it) return;
    if (document.activeElement && form.contains(document.activeElement)) return; // don't fight typing
    form.label.value = it.label;
    form.w.value = Math.round(it.w * 100);
    form.d.value = Math.round(it.d * 100);
    form.rot.value = Math.round(it.rot);
    form.color.value = it.color;
    const legs = it.kind === "lshape" || it.kind === "ushape";
    $("#props-legs").hidden = !legs;
    $("#mirror").hidden = !it.pts;
    if (legs) { form.a.value = Math.round(it.a * 100); form.b.value = Math.round(it.b * 100); }
  }
  form.addEventListener("input", (e) => {
    const it = items.find((i) => i.id === selected);
    if (!it) return;
    const n = e.target.name, v = e.target.value;
    if (n === "label") it.label = v.slice(0, 40);
    else if (n === "color") it.color = v;
    else if (n === "rot") { if (v !== "" && isFinite(+v)) it.rot = ((+v % 360) + 360) % 360; }
    else if ((n === "w" || n === "d" || n === "a" || n === "b") && (it.kind === "lshape" || it.kind === "ushape")) {
      const trial = Object.assign({}, it, { [n]: +v / 100 });
      if (shapeError(trial)) return; // wait until the numbers make a valid shape
      it[n] = trial[n];
      it.pts = shapePts(it);
    }
    else if (n === "w" || n === "d") {
      const m = +v / 100;
      if (!(m >= 0.05 && m <= 10)) return;
      if (it.pts) {
        const f = m / it[n], idx = n === "w" ? 0 : 1;
        it.pts = it.pts.map((q) => { const c = q.slice(); c[idx] = +(c[idx] * f).toFixed(3); return c; });
      }
      it[n] = m;
      if (it.kind === "roundtable" || it.kind === "plant") { it.w = it.d = m; }
    }
    changed(true);
  });
  form.addEventListener("submit", (e) => e.preventDefault());
  $("#rot90").addEventListener("click", () => { const it = items.find((i) => i.id === selected); if (it) { it.rot = (it.rot + 90) % 360; changed(); } });
  $("#dup").addEventListener("click", duplicate);
  $("#mirror").addEventListener("click", mirror);
  function mirror() {
    const it = items.find((i) => i.id === selected);
    if (!it || !it.pts) return;
    if (it.kind === "lshape" || it.kind === "ushape") { it.mirror = !it.mirror; it.pts = shapePts(it); }
    else it.pts = it.pts.map(([x, y]) => [-x, y]).reverse();
    changed();
  }
  $("#del").addEventListener("click", removeSelected);

  // move selected item in draw order: -1 back, +1 forward, -Infinity to back, Infinity to front
  function reorder(d) {
    const i = items.findIndex((x) => x.id === selected);
    if (i < 0) return;
    const j = Math.max(0, Math.min(items.length - 1, d === Infinity ? items.length - 1 : d === -Infinity ? 0 : i + d));
    if (j === i) return;
    const [it] = items.splice(i, 1);
    items.splice(j, 0, it);
    changed();
  }
  $("#to-back").addEventListener("click", () => reorder(-Infinity));
  $("#back-1").addEventListener("click", () => reorder(-1));
  $("#fwd-1").addEventListener("click", () => reorder(1));
  $("#to-front").addEventListener("click", () => reorder(Infinity));
  function duplicate() {
    const it = items.find((i) => i.id === selected);
    if (!it) return;
    const c = JSON.parse(JSON.stringify(it));
    c.id = uid(); c.x += 0.2; c.y += 0.2;
    items.push(c);
    selected = c.id;
    changed();
  }
  function removeSelected() {
    items = items.filter((i) => i.id !== selected);
    selected = null;
    changed();
  }
  $("#clear").addEventListener("click", () => {
    if (!items.length || !confirm(`Remove all ${items.length} items from ${aptTitle(apt)}?`)) return;
    items = []; selected = null; changed();
  });

  // ---------- persistence ----------
  let saveTimer = 0;
  function changed(keepForm) {
    renderItems();
    if (!keepForm) renderProps();
    clearTimeout(saveTimer);
    const key = storeKey(apt), data = JSON.stringify({ v: 1, rot: apt.rot || 0, items });
    saveTimer = setTimeout(() => {
      try { localStorage.setItem(key, data); } catch (err) { console.warn("save failed", err); }
    }, 150);
  }
  window.addEventListener("beforeunload", () => {
    if (apt) localStorage.setItem(storeKey(apt), JSON.stringify({ v: 1, rot: apt.rot || 0, items }));
  });

  // ---------- PNG export ----------
  $("#export").addEventListener("click", exportPNG);
  async function exportPNG() {
    if (!apt) return;
    const m = 0.5, top = 0.9, bottom = 1.5;
    const vb = { x: -m, y: -m - top, w: W + 2 * m, h: H + 2 * m + top + bottom };
    const PX = 150; // pixels per metre
    const svg = document.createElementNS(SVGNS, "svg");
    svg.setAttribute("xmlns", SVGNS);
    svg.setAttribute("viewBox", `${vb.x} ${vb.y} ${vb.w} ${vb.h}`);
    svg.setAttribute("width", Math.round(vb.w * PX));
    svg.setAttribute("height", Math.round(vb.h * PX));
    svg.appendChild(stage.querySelector("defs").cloneNode(true));
    el("rect", { x: vb.x, y: vb.y, width: vb.w, height: vb.h, fill: "#fff" }, svg);
    const plan = gPlan.cloneNode(true);
    if (prefs.fade) plan.querySelectorAll(".d").forEach((n) => n.setAttribute("opacity", "0.22"));
    svg.appendChild(plan);
    if (prefs.grid) svg.appendChild(rGrid.cloneNode(true));
    svg.appendChild(gScale.cloneNode(true));
    const its = gItems.cloneNode(true);
    if (!prefs.labels) its.querySelectorAll(".it-label").forEach((n) => n.remove());
    svg.appendChild(its);
    const T = (y, s, size, weight, color) => {
      const t = el("text", { x: 0, y, "font-size": size, "font-family": "Arial, sans-serif", "font-weight": weight, fill: color }, svg);
      t.textContent = s;
    };
    T(-m - top + 0.35, `Blackrock Villas · ${aptTitle(apt)} · ${apt.name} · ${apt.type} · ${m2Text(apt)}`, 0.26, 700, "#00163d");
    T(-m - top + 0.68, `${bld(apt).floor} (${bld(apt).name}). Grid: 0.5 m / 1 m.`, 0.17, 400, "#3c4a66");
    T(H + 1.35, "Plans are indicative only. Dimensions are estimated from brochure areas. Check on site.", 0.17, 400, "#7a3b00");

    const xml = new XMLSerializer().serializeToString(svg);
    const url = URL.createObjectURL(new Blob([xml], { type: "image/svg+xml;charset=utf-8" }));
    try {
      const img = new Image();
      img.decoding = "async";
      await new Promise((res, rej) => { img.onload = res; img.onerror = () => rej(new Error("render failed")); img.src = url; });
      const c = document.createElement("canvas");
      c.width = Math.round(vb.w * PX); c.height = Math.round(vb.h * PX);
      const ctx = c.getContext("2d");
      ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, c.width, c.height);
      ctx.drawImage(img, 0, 0, c.width, c.height);
      const blob = await new Promise((res) => c.toBlob(res, "image/png"));
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `blackrock-villas-${bld(apt).name.toLowerCase().replace(/\W+/g, "-")}-apt-${apt.apt}-${apt.name.toLowerCase()}.png`;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    } catch (err) {
      alert("PNG export failed: " + err.message);
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  // expose for debugging/tests
  window.__planner = { get items() { return items; }, get apt() { return apt; }, exportPNG };
})();
