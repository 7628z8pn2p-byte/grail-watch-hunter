"use strict";
const $ = (s) => document.querySelector(s);
const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem("gwh:" + k)) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem("gwh:" + k, JSON.stringify(v)); } catch { say("This browser is not saving data. Use Export on the Settings tab."); } },
};
const state = { fund: 0, targets: [], likes: { interested: {}, passed: {} }, deals: { matches: [], notable: [], sources: [] }, catalog: [], local: false, history: [] };
const money = (n, cur = "USD") => new Intl.NumberFormat("en-US", { style: "currency", currency: cur, maximumFractionDigits: 0 }).format(n);
const say = (msg) => { $("#status").textContent = msg; };

// Listing text is untrusted: build DOM nodes, never HTML strings.
function el(tag, props = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v != null) node[k] = v;
  }
  node.append(...kids.flat().filter((c) => c != null && c !== false));
  return node;
}
const safeUrl = (u) => (/^https:\/\//i.test(u || "") ? u : null);

async function getJSON(path, fallback) {
  try {
    const r = await fetch(path, { cache: "no-store" });
    return r.ok ? await r.json() : fallback;
  } catch { return fallback; }
}

async function persist(kind, data) {
  store.set(kind, data);
  if (!state.local) return;
  const r = await fetch("/api/" + kind, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }).catch(() => null);
  if (!r?.ok) say(`Could not write ${kind} to disk. It is still saved in this browser.`);
}

async function saveTargets() {
  const data = { targets: state.targets };
  await persist("watchlist", data);
  if (state.local) return;
  const gh = store.get("github", null);
  if (!gh?.token) { say("Saved in this browser only. Add a GitHub token in Settings so the scraper sees it."); return; }
  const url = `https://api.github.com/repos/${encodeURIComponent(gh.owner)}/${encodeURIComponent(gh.repo)}/contents/watchlist.json`;
  const headers = { Authorization: `Bearer ${gh.token}`, Accept: "application/vnd.github+json" };
  try {
    const current = await fetch(url, { headers, cache: "no-store" });
    if (!current.ok) throw new Error("read " + current.status);
    const bytes = new TextEncoder().encode(JSON.stringify(data, null, 2) + "\n");
    const put = await fetch(url, { method: "PUT", headers, body: JSON.stringify({
      message: "Update watchlist from dashboard",
      content: btoa(String.fromCharCode(...bytes)), sha: (await current.json()).sha }) });
    if (!put.ok) throw new Error("write " + put.status);
    say("Watchlist saved to GitHub. The scraper is running; reload in a few minutes.");
  } catch (e) { say(`GitHub save failed (${e.message}). Changes are kept in this browser.`); }
}

/* ---------- hero dial: a dive bezel that fills as the fund grows ---------- */
function svg(tag, attrs, text) {
  const n = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (text != null) n.textContent = text;
  return n;
}
function renderDial() {
  const goal = [...state.targets].sort((a, b) => a.target_price - b.target_price)[0];
  const share = goal ? Math.min(1, state.fund / goal.target_price) : 0;
  const pct = Math.floor(share * 100);
  const at = (i, r) => [120 + r * Math.sin((i / 60) * 2 * Math.PI), 120 - r * Math.cos((i / 60) * 2 * Math.PI)];
  const parts = [svg("circle", { cx: 120, cy: 120, r: 116, class: "bezel" }), svg("circle", { cx: 120, cy: 120, r: 88, class: "face" })];
  for (let i = 0; i < 60; i++) {
    const [x1, y1] = at(i, 109), [x2, y2] = at(i, i % 5 ? 101 : 96);
    parts.push(svg("line", { x1, y1, x2, y2, class: "tick" + (i < Math.round(share * 60) ? " lit" : "") + (i % 5 ? "" : " major") }));
  }
  const [hx, hy] = at(share * 60, 84), [sx, sy] = at(share * 60, 58);
  parts.push(svg("line", { x1: sx, y1: sy, x2: hx, y2: hy, class: "hand" }),
    svg("text", { x: 120, y: 126, class: "pct" }, pct + "%"), svg("text", { x: 120, y: 147, class: "maker" }, "funded"));
  $("#dial").replaceChildren(...parts);
  $("#dial").setAttribute("aria-label", `${pct}% funded`);
  const left = goal ? Math.max(0, goal.target_price - state.fund) : 0;
  $("#hero-line").textContent = !goal ? "Add a watch to start the hunt." : left ? `${money(left)} to go` : "You can buy it today.";
  const deals = state.deals.matches.filter((m) => m.deal_alert && !m.stale).length;
  $("#hero-sub").textContent = (goal ? `Toward your ${goal.brand} ${goal.model || "watch"} at ${money(goal.target_price)}. ` : "") +
    (deals ? `${deals} deal(s) waiting under Deals.` : "No deals at your price yet.");
}

/* ---------- watchlist ---------- */
function renderTargets() {
  $("#fund-form").fund.value = state.fund;
  renderDial();
  $("#targets").replaceChildren(...state.targets.map((t) => {
    const pct = Math.min(100, Math.floor((state.fund / t.target_price) * 100));
    const left = Math.max(0, t.target_price - state.fund);
    const hits = state.deals.matches.filter((m) => m.matches.some((x) => x.target_id === t.id));
    const best = hits.filter((m) => !m.stale && m.currency === "USD").sort((a, b) => a.price - b.price)[0];
    const bar = el("div", { className: "bar" + (pct >= 100 ? " full" : "") }, el("i"));
    bar.firstChild.style.width = pct + "%";
    bar.setAttribute("role", "progressbar");
    bar.setAttribute("aria-valuenow", pct);
    bar.setAttribute("aria-label", `${t.brand} ${t.model} funding`);
    return el("div", { className: "card" },
      el("h3", { textContent: `${t.brand} ${t.model || "(any model)"} ${t.reference || ""}` }),
      el("p", { className: "meta", textContent: `Target ${money(t.target_price)} · condition: ${t.condition} · box/papers: ${t.box_papers}${t.max_price ? ` · hide above ${money(t.max_price)}` : ""}${t.min_year ? ` · ${t.min_year} or newer` : ""}` }),
      bar,
      el("div", { textContent: `${pct}% funded · ${left ? money(left) + " to go" : "Fully funded"}` }),
      el("p", { className: "meta", textContent: best ? `${hits.length} listing(s) found, lowest ${money(best.price)}` : "No current listings found" }),
      ...hits.filter((m) => !m.stale && safeUrl(m.url)).sort((p, q) => p.price - q.price).slice(0, 5).map((m) =>
        el("a", { href: m.url, target: "_blank", rel: "noopener noreferrer", textContent: `${money(m.price, m.currency)}: ${m.title}` })),
      el("div", { className: "row" },
        el("button", { className: "ghost", textContent: "Edit", onclick: () => editTarget(t) }),
        el("button", { className: "ghost", textContent: "Remove", onclick: () => {
          if (!confirm(`Remove ${t.brand} ${t.model}?`)) return;
          state.targets = state.targets.filter((x) => x.id !== t.id);
          renderAll(); saveTargets();
        } })));
  }));
}

function editTarget(t) {
  const f = $("#target-form");
  for (const k of ["id", "brand", "model", "reference", "target_price", "condition", "box_papers"]) f.elements[k].value = t[k] ?? "";
  $("#form-title").textContent = "Edit target watch";
  f.scrollIntoView({ behavior: "smooth" });
}

/* ---------- listing cards ---------- */
function listingCard(x, actions) {
  const a = x.attributes || {};
  const chips = [a.case_mm && `${a.case_mm}mm`, a.dial && `${a.dial} dial`, a.bracelet, a.complication, a.aesthetic].filter(Boolean);
  const warnings = [...new Set((x.matches || []).flatMap((m) => m.warnings))];
  const image = safeUrl(x.image) && el("img", { src: x.image, alt: x.title, loading: "lazy", referrerPolicy: "no-referrer" });
  const url = safeUrl(x.url);
  const link = (child, props = {}) => el("a", { href: url, target: "_blank", rel: "noopener noreferrer", ...props }, child);
  return el("article", { className: "card" },
    image && (url ? link(image) : image),
    x.deal_alert && el("span", { className: "badge", textContent: "DEAL ALERT" }),
    el("h3", {}, url ? link(x.title, { className: "title-link" }) : x.title),
    el("div", { className: "price", textContent: money(x.price, x.currency) }),
    el("p", { className: "meta", textContent: [x.source, x.is_new && "new today", x.stale && "stale: source failed last run"].filter(Boolean).join(" · ") }),
    el("div", {}, chips.map((c) => el("span", { className: "chip", textContent: c }))),
    warnings.length ? el("p", { className: "meta", textContent: "Check: " + warnings.join("; ") }) : null,
    url && link(`View on ${x.source}`, { className: "buy-link" }),
    actions);
}

function renderDeals() {
  const list = state.deals.matches.map((x) => listingCard(x));
  $("#deal-list").replaceChildren(...(list.length ? list : [el("p", { textContent: "No watchlist matches yet. They appear here after a scrape finds one." })]));
}

/* ---------- discover ---------- */
function choose(listing, kind) {
  const { id, title, brand, price, currency, url, image, source, attributes } = listing;
  state.likes[kind][id] = { id, title, brand, price, currency, url, image, source, attributes, at: new Date().toISOString() };
  delete state.likes[kind === "interested" ? "passed" : "interested"][id];
  state.history.push(id);
  persist("likes", state.likes);
  renderDiscover(); renderDNA();
}

function renderDiscover() {
  const all = [...state.deals.matches, ...state.deals.notable].filter((x) => !x.stale);
  const fresh = all.filter((x) => !state.likes.interested[x.id] && !state.likes.passed[x.id]);
  $("#discover-count").textContent = `${fresh.length} watches to review`;
  $("#undo").disabled = !state.history.length;
  $("#discover-list").replaceChildren(...fresh.slice(0, 24).map((x) => listingCard(x, el("div", { className: "row" },
    el("button", { textContent: "Interested", onclick: () => choose(x, "interested") }),
    el("button", { className: "ghost", textContent: "Pass", onclick: () => choose(x, "passed") })))));
}

/* ---------- Watch DNA ---------- */
const DIMENSIONS = { size: "Case size", dial: "Dial color", bracelet: "Bracelet / strap", complication: "Complication", aesthetic: "Style", brand: "Brand" };
const WEIGHTS = { size: 2, dial: 1.5, bracelet: 1, complication: 2, aesthetic: 3, brand: 1 };
const sizeBand = (mm) => (mm == null ? null : mm <= 36 ? "36mm and under" : mm <= 39.5 ? "37–39.5mm" : mm <= 42 ? "40–42mm" : "over 42mm");

function features(w) {
  // Listings keep attributes nested; catalog entries are flat. A reference match fills gaps.
  const a = w.attributes || w;
  const known = w.attributes ? state.catalog.find((c) => w.title && c.reference.length >= 4 &&
    w.title.toLowerCase().includes(c.reference.toLowerCase()) && w.title.toLowerCase().includes(c.brand.toLowerCase())) : null;
  return {
    size: sizeBand(a.case_mm ?? known?.case_mm),
    dial: a.dial ?? known?.dial ?? null,
    bracelet: a.bracelet ?? known?.bracelet ?? null,
    complication: a.complication ?? known?.complication ?? null,
    aesthetic: a.aesthetic ?? known?.aesthetic ?? null,
    brand: w.brand || known?.brand || null,
  };
}

function tasteProfile(liked, passed) {
  const profile = {};
  for (const dim of Object.keys(DIMENSIONS)) {
    const tally = (items) => items.reduce((m, w) => { const v = features(w)[dim]; if (v) m.set(v.toLowerCase(), (m.get(v.toLowerCase()) || 0) + 1); return m; }, new Map());
    const up = tally(liked), down = tally(passed);
    const known = [...up.values()].reduce((s, n) => s + n, 0);
    const downKnown = [...down.values()].reduce((s, n) => s + n, 0);
    const scores = new Map();
    for (const v of new Set([...up.keys(), ...down.keys()])) {
      scores.set(v, (known ? (up.get(v) || 0) / known : 0) - (downKnown ? 0.35 * (down.get(v) || 0) / downKnown : 0));
    }
    profile[dim] = { known, top: [...up.entries()].sort((a, b) => b[1] - a[1]).slice(0, 3), scores };
  }
  return profile;
}

function recommend(catalog, profile, exclude, maxPrice) {
  const ranked = catalog.filter((c) => !exclude(c) && (maxPrice == null || c.approx_usd <= maxPrice)).map((c) => {
    const f = features(c);
    let score = 0; const why = [];
    for (const dim of Object.keys(DIMENSIONS)) {
      const s = f[dim] ? profile[dim].scores.get(f[dim].toLowerCase()) || 0 : 0;
      score += s * WEIGHTS[dim];
      if (s > 0.2) why.push(f[dim]);
    }
    return { ...c, score, why };
  }).sort((a, b) => b.score - a.score || a.approx_usd - b.approx_usd);

  // Five picks, one per brand, at least two of them hidden gems.
  const picks = [], brands = new Set();
  const take = (list, limit) => { for (const c of list) { if (picks.length >= limit) break; if (!brands.has(c.brand)) { picks.push(c); brands.add(c.brand); } } };
  take(ranked.filter((c) => c.hidden_gem), 2);
  take(ranked, 5);
  return picks.sort((a, b) => b.score - a.score);
}

function renderDNA() {
  const liked = Object.values(state.likes.interested), passed = Object.values(state.likes.passed);
  $("#liked").replaceChildren(...liked.map((x) => listingCard(x, el("button", { className: "ghost", textContent: "Remove", onclick: () => {
    delete state.likes.interested[x.id]; persist("likes", state.likes); renderDNA(); renderDiscover();
  } }))));
  if (liked.length < 3) {
    $("#profile").replaceChildren(el("p", { textContent: `Mark ${3 - liked.length} more watch(es) "Interested" on the Discover tab to build your profile.` }));
    $("#recs").replaceChildren();
    return;
  }
  const profile = tasteProfile(liked, passed);
  $("#profile").replaceChildren(el("h2", { textContent: `Your taste, from ${liked.length} liked watches` }),
    ...Object.entries(DIMENSIONS).map(([dim, label]) => {
      const p = profile[dim];
      return el("p", {}, el("b", { textContent: label + ": " }),
        p.known ? p.top.map(([v, n]) => `${dim === "brand" ? v.replace(/\b\w/g, (c) => c.toUpperCase()) : v} ${Math.round((n / p.known) * 100)}%`).join(", ") + ` (known for ${p.known} of ${liked.length})` : "not enough data");
    }));

  const names = liked.map((x) => (x.title || "").toLowerCase());
  const owned = (c) => names.some((n) => n.includes(c.reference.toLowerCase()) && n.includes(c.brand.toLowerCase())) ||
    state.targets.some((t) => t.brand.toLowerCase() === c.brand.toLowerCase() && t.reference && c.reference.toLowerCase().includes(t.reference.toLowerCase()));
  const picks = recommend(state.catalog, profile, owned, $("#budget-only").checked ? state.fund : null);
  $("#recs").replaceChildren(...picks.map((c) => el("article", { className: "card" },
    el("h3", { textContent: `${c.brand} ${c.model}` }),
    el("p", { className: "meta", textContent: `Ref. ${c.reference} · ${c.case_mm}mm · roughly ${money(c.approx_usd)}` }),
    c.hidden_gem && el("span", { className: "chip", textContent: "Hidden gem / value pick" }),
    el("p", { textContent: c.note }),
    el("p", { className: "meta", textContent: "Alternative to: " + c.alternative_to }),
    el("p", { className: "meta", textContent: c.why.length ? "Matches your: " + c.why.join(", ") : "A wildcard outside your usual picks" }),
    el("button", { className: "ghost", textContent: "Add to watchlist", onclick: () => {
      editTarget({ brand: c.brand, model: c.model, reference: c.reference, target_price: c.approx_usd, condition: "good", box_papers: "any" });
      showTab("watchlist");
    } }))));
  if (!picks.length) $("#recs").replaceChildren(el("p", { textContent: "Nothing in the catalog fits that budget yet." }));
}

/* ---------- wiring ---------- */
function showTab(name) {
  $("#hero").hidden = name !== "watchlist";
  for (const s of document.querySelectorAll("section")) s.classList.toggle("active", s.id === name);
  for (const b of document.querySelectorAll("nav button")) b.setAttribute("aria-selected", b.dataset.tab === name);
}
function renderAll() { renderTargets(); renderDeals(); renderDiscover(); renderDNA(); }

async function init() {
  state.local = ["localhost", "127.0.0.1"].includes(location.hostname) && !!(await fetch("/api/ping").catch(() => null))?.ok;
  const [deals, catalog, watchlist, likes, profile] = await Promise.all([
    getJSON("deals.json", state.deals), getJSON("catalog.json", { watches: [] }),
    getJSON("watchlist.json", { targets: [] }), getJSON("likes.json", { interested: {}, passed: {} }),
    state.local ? getJSON("data/profile.json", null) : null,
  ]);
  state.deals = deals; state.catalog = catalog.watches;
  // Locally the files are the source of truth; when hosted, this browser is.
  state.targets = (state.local ? watchlist : store.get("watchlist", watchlist)).targets;
  state.likes = state.local ? likes : store.get("likes", likes);
  state.fund = (profile ?? store.get("profile", { fund: 0 })).fund;

  const failed = (deals.sources || []).filter((s) => s.ok === false).map((s) => `${s.name} (${s.note})`);
  say(deals.generated_at ? `Last scrape: ${new Date(deals.generated_at).toLocaleString()}${failed.length ? " · Failed: " + failed.join(", ") : ""}` : "No scrape yet. Run: python scraper.py");

  document.querySelector("nav").addEventListener("click", (e) => e.target.dataset.tab && showTab(e.target.dataset.tab));
  $("#fund-form").addEventListener("submit", (e) => {
    e.preventDefault();
    state.fund = Number(e.target.fund.value);
    persist("profile", { fund: state.fund }); renderTargets(); renderDNA();
  });
  $("#target-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const t = Object.fromEntries(new FormData(e.target));
    t.target_price = Number(t.target_price);
    t.id ||= crypto.randomUUID();
    const i = state.targets.findIndex((x) => x.id === t.id);
    if (i < 0) state.targets.push(t); else state.targets[i] = { ...state.targets[i], ...t };
    e.target.reset(); renderAll(); saveTargets();
  });
  $("#target-form").addEventListener("reset", (e) => { e.target.elements.id.value = ""; $("#form-title").textContent = "Add a target watch"; });
  $("#undo").addEventListener("click", () => {
    const id = state.history.pop();
    delete state.likes.interested[id]; delete state.likes.passed[id];
    persist("likes", state.likes); renderDiscover(); renderDNA();
  });
  $("#budget-only").addEventListener("change", renderDNA);

  const gh = $("#gh-form");
  const saved = store.get("github", {});
  gh.elements.owner.value = saved.owner || (location.hostname.endsWith(".github.io") ? location.hostname.split(".")[0] : "");
  gh.elements.repo.value = saved.repo || (location.hostname.endsWith(".github.io") ? location.pathname.split("/")[1] : "");
  gh.elements.token.value = saved.token || "";
  gh.addEventListener("submit", (e) => { e.preventDefault(); store.set("github", Object.fromEntries(new FormData(gh))); saveTargets(); });
  $("#gh-forget").addEventListener("click", () => { gh.elements.token.value = ""; store.set("github", { ...store.get("github", {}), token: "" }); say("Token removed from this browser."); });

  $("#export").addEventListener("click", () => {
    const blob = new Blob([JSON.stringify({ fund: state.fund, targets: state.targets, likes: state.likes }, null, 2)], { type: "application/json" });
    const a = el("a", { href: URL.createObjectURL(blob), download: "grail-watch-data.json" });
    a.click(); URL.revokeObjectURL(a.href);
  });
  $("#import").addEventListener("change", async (e) => {
    try {
      const d = JSON.parse(await e.target.files[0].text());
      if (!Array.isArray(d.targets) || !d.likes?.interested || !d.likes?.passed) throw new Error();
      state.fund = Number(d.fund) || 0; state.targets = d.targets; state.likes = d.likes;
      persist("profile", { fund: state.fund }); persist("likes", state.likes);
      renderAll(); saveTargets();
    } catch { say("That file is not a Grail Watch Hunter export."); }
    e.target.value = "";
  });

  showTab("watchlist");
  renderAll();
}
init();
