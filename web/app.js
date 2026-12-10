/* Veil VPN front-end. Talks to window.pywebview.api; falls back to a mock in a plain browser. */
(() => {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const PAID = new Set(["mullvad", "windscribe", "airvpn", "imported"]);

  const S = {
    settings: {}, servers: [], byId: new Map(), recents: [], favorites: [], version: "",
    conn: { state: "disconnected" }, publicIp: null, location: { home: null, current: null },
    filter: "all", sort: "ping", query: "", open: new Set(), loaded: false,
    rx: new Array(60).fill(0), tx: new Array(60).fill(0), view: "home",
  };
  let api = null;

  /* ---------------- helpers ---------------- */
  const flagHTML = (cc, cls = "flag") => cc && /^[a-z]{2}$/i.test(cc)
    ? `<img class="${cls}" src="flags/${cc.toLowerCase()}.png" alt="" loading="lazy" decoding="async">`
    : globe();
  const globe = () => `<span class="gflag" aria-hidden="true"><svg class="ico"><use href="#i-flag-globe"/></svg></span>`;
  document.addEventListener("error", (e) => {
    const t = e.target;
    if (t.tagName === "IMG" && t.classList.contains("flag")) t.outerHTML = globe();
  }, true);

  const pingCls = (p) => p == null ? "" : p < 60 ? "g" : p < 150 ? "a" : "r";
  const pingHTML = (p) => `<span class="ping ${pingCls(p)}" title="${p == null ? "Ping not measured yet" : "Round-trip time"}">${p == null ? "—" : Math.round(p) + " ms"}</span>`;
  const loadHTML = (l) => l == null ? `<span class="load" title="Load unknown"></span>`
    : `<span class="load ${l < 60 ? "" : l < 85 ? "a" : "r"}" title="Load ${Math.round(l)}%"><i style="transform:scaleX(${Math.max(.04, l / 100)})"></i></span>`;
  const provLabel = (p) => ({ mullvad: "Mullvad", free: "Free", airvpn: "AirVPN", windscribe: "Windscribe", imported: "Imported" }[p] || p);
  const protoLabel = (s) => !s ? "—" : s.kind === "openvpn" ? "OpenVPN" : "WireGuard";
  const place = (s) => [s.city, s.country].filter(Boolean).join(", ");
  const fmtRate = (b) => {
    b = b || 0;
    if (b < 1024) return `${Math.round(b)} B/s`;
    if (b < 1048576) return `${(b / 1024).toFixed(b < 10240 ? 1 : 0)} KB/s`;
    return `${(b / 1048576).toFixed(b < 10485760 ? 1 : 0)} MB/s`;
  };
  const fmtTime = (sec) => {
    sec = Math.max(0, Math.floor(sec));
    const h = Math.floor(sec / 3600), m = Math.floor(sec / 60) % 60, s = sec % 60;
    return `${h ? h + ":" : ""}${String(m).padStart(h ? 2 : 1, "0")}:${String(s).padStart(2, "0")}`;
  };
  const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

  async function call(name, ...args) {
    try { return await api[name](...args); }
    catch (e) { toast(humanError(e), "error"); throw e; }
  }
  const humanError = (e) => (e && (e.message || e.toString())) || "Something went wrong. Please try again.";

  function toast(text, level = "info") {
    const el = document.createElement("div");
    el.className = `toast ${level}`;
    el.textContent = text;
    $("#toasts").appendChild(el);
    setTimeout(() => { el.classList.add("out"); setTimeout(() => el.remove(), 220); }, level === "error" ? 6000 : 3500);
  }

  /* ---------------- theme ---------------- */
  const mq = matchMedia("(prefers-color-scheme: light)");
  const THEMES = [
    { id: "tide", name: "Tide", note: "Ink teal, gold", c: ["#0a1214", "#f2c46d", "#19d3b0"] },
    { id: "ember", name: "Ember", note: "Violet night, orange", c: ["#140e1f", "#b78cff", "#ff9442"] },
    { id: "glacier", name: "Glacier", note: "Nordic ice, steel blue", c: ["#eceff4", "#8a5a86", "#2f5f99"] },
    { id: "moss", name: "Moss", note: "Retro olive, lime, orange", c: ["#1d2021", "#fe8019", "#b8bb26"] },
    { id: "midnight", name: "Midnight", note: "True black, cyan, pink", c: ["#000000", "#ff6ac1", "#3ad6ff"] },
    { id: "rose", name: "Rose", note: "Dawn paper, rose, pine", c: ["#faf4ed", "#286983", "#a04f67"] },
    { id: "halflife", name: "Half-Life", note: "Industrial grey, HEV orange", c: ["#0d0f0e", "#8fb7c7", "#ff8c1a"] },
    { id: "retrowave", name: "Retrowave", note: "Neon night, pink, cyan", c: ["#12071f", "#2de2e6", "#ff3e9a"] },
    { id: "bit", name: "8-Bit", note: "Old computer, phosphor green", c: ["#030803", "#ffb000", "#33ff66"] },
    { id: "system", name: "Match system", note: "Tide or Glacier" },
  ];
  const LEGACY = { dark: "tide", light: "glacier" };
  const themeId = () => { const t = LEGACY[S.settings.theme] || S.settings.theme || "tide"; return THEMES.some((x) => x.id === t) ? t : "tide"; };
  function applyTheme() {
    const t = themeId(), next = t === "system" ? (mq.matches ? "glacier" : "tide") : t;
    const set = () => { document.documentElement.dataset.theme = next; drawSpark(); };
    if (document.documentElement.dataset.theme && document.documentElement.dataset.theme !== next) morph(set, "vt-theme");
    else set();
  }
  function renderThemes() {
    const cur = themeId();
    $("#themes").innerHTML = THEMES.map((t) => {
      const [bg, s, a] = t.c || THEMES[0].c, g = THEMES[2].c;
      const sw = t.c ? `<span class="sw" style="background:${bg}"><i class="a" style="background:${s}"></i><i class="b" style="background:${s}"></i><i class="c" style="background:${a}"></i></span>`
        : `<span class="sw" style="background:${bg}"><i class="half" style="background:${g[0]}"></i><i class="a" style="background:${s}"></i><i class="b" style="background:${g[1]}"></i><i class="c" style="background:${g[2]}"></i></span>`;
      return `<button class="theme" role="radio" data-theme-id="${t.id}" aria-checked="${t.id === cur}">${sw}<b>${t.name}<svg class="ico"><use href="#i-check"/></svg></b><small>${t.note}</small></button>`;
    }).join("");
  }
  $("#themes").addEventListener("click", (e) => { const b = e.target.closest("[data-theme-id]"); if (b) setSetting("theme", b.dataset.themeId); });
  $("#themes").addEventListener("keydown", (e) => {
    if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) return;
    e.preventDefault();
    const bs = $$(".theme"), i = bs.indexOf(document.activeElement), d = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : -1;
    const n = bs[(i + d + bs.length) % bs.length]; n.click(); setTimeout(() => $(`[data-theme-id="${n.dataset.themeId}"]`)?.focus(), 0);
  });
  mq.addEventListener?.("change", applyTheme);

  /* ---------------- navigation ---------------- */
  // premium-feel helpers: cross-fade big UI changes when the engine supports it (WebView2 does)
  function morph(fn, cls) {
    if (!document.startViewTransition || matchMedia("(prefers-reduced-motion: reduce)").matches) return fn();
    if (cls) document.documentElement.classList.add(cls);
    const t = document.startViewTransition(fn);
    t.finished.finally(() => cls && document.documentElement.classList.remove(cls));
  }
  function go(view) {
    const target = view === "providers" ? "settings" : view;
    if (S.view !== target && S.view) return morph(() => goNow(view), "vt-view");
    goNow(view);
  }
  function goNow(view) {
    const target = view === "providers" ? "settings" : view;
    S.view = target;
    document.body.dataset.view = target;
    $$("[data-go]").forEach((b) => b.dataset.go === view ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
    if (view === "providers") $("#providers").scrollIntoView({ block: "start" });
    else if (target === "settings") $("#settings").scrollTop = 0;
    if (view === "locations") setTimeout(() => $("#search").focus({ preventScroll: true }), 0);
    if (target === "home") setTimeout(() => { drawSpark(); Map_.focus(); }, 0);
    if (target === "speed") renderSpeedVia();
  }
  $$("[data-go]").forEach((b) => b.addEventListener("click", () => go(b.dataset.go)));

  // rail tooltips
  const tip = $("#tip");
  $$(".rail-btn").forEach((b) => {
    const show = () => { const r = b.getBoundingClientRect(); tip.textContent = b.dataset.tip; tip.style.left = r.right + 10 + "px"; tip.style.top = r.top + r.height / 2 - 14 + "px"; tip.classList.add("on"); };
    const hide = () => tip.classList.remove("on");
    b.addEventListener("mouseenter", show); b.addEventListener("focus", show);
    b.addEventListener("mouseleave", hide); b.addEventListener("blur", hide);
  });

  /* ---------------- servers ---------------- */
  function setServers(list) {
    S.servers = list || [];
    S.byId = new Map(S.servers.map((s) => [s.id, s]));
    S.loaded = true;
    renderLocations(); renderHome(); renderProviders(); Map_.servers();
  }

  function visibleServers() {
    const q = S.query.trim().toLowerCase();
    return S.servers.filter((s) => {
      if (S.filter === "fav" && !s.favorite) return false;
      if (S.filter === "paid" && !PAID.has(s.provider)) return false;
      if (S.filter === "free" && s.provider !== "free") return false;
      if (q && !`${s.country} ${s.city} ${s.name} ${s.country_code}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }
  const byPing = (a, b) => (a.ping_ms ?? 1e9) - (b.ping_ms ?? 1e9) || (a.kind === "openvpn") - (b.kind === "openvpn");

  function renderLocations() {
    const box = $("#locList");
    if (!S.loaded) { box.innerHTML = '<div class="skel"></div>'.repeat(8); return; }
    const list = visibleServers();
    if (!list.length) { box.innerHTML = emptyLocations(); return; }
    const groups = new Map();
    for (const s of list) {
      const k = s.country_code || s.country || "??";
      if (!groups.has(k)) groups.set(k, { cc: s.country_code, country: s.country || "Unknown", items: [] });
      groups.get(k).items.push(s);
    }
    const arr = [...groups.values()];
    arr.forEach((g) => { g.items.sort(S.sort === "name" ? (a, b) => (a.city + a.name).localeCompare(b.city + b.name) : byPing); g.best = g.items.slice().sort(byPing)[0]; });
    arr.sort(S.sort === "name" ? (a, b) => a.country.localeCompare(b.country) : (a, b) => byPing(a.best, b.best));
    const autoOpen = S.query && arr.length <= 4;
    const active = S.conn.server?.id;
    box.innerHTML = arr.map((g) => {
      const key = g.cc || g.country;
      const open = autoOpen || S.open.has(key);
      const n = g.items.length;
      return `<div class="cgroup ${open ? "open" : ""}" role="listitem" data-key="${esc(key)}">
        <div class="crow">
          ${flagHTML(g.cc)}
          <button class="cexpand" aria-expanded="${open}" data-act="toggle"><span class="cname">${esc(g.country)}</span><span class="ccount">${n} server${n > 1 ? "s" : ""}</span></button>
          ${pingHTML(g.best.ping_ms)}
          <button class="cconnect" data-act="connect" data-id="${esc(g.best.id)}" aria-label="Connect to fastest server in ${esc(g.country)}">Connect</button>
          <span class="chev" aria-hidden="true"><svg class="ico sm"><use href="#i-chev"/></svg></span>
        </div>
        ${open ? `<div class="cservers${S.justOpened === key ? " grow" : ""}">${g.items.map((s) => srvInCountry(s, s.id === active)).join("")}</div>` : ""}
      </div>`;
    }).join("");
    S.justOpened = null;
  }

  // tidy server label: "us-nyc-wg-301" -> "Server 301", "vpn819.opengw.net" -> "Server 819"
  function shortName(s) {
    const n = s.name || "";
    let m = n.match(/^[a-z]{2}-[a-z]{3}-wg-0*(\d+)$/i) || n.match(/^vpn0*(\d+)\./i);
    if (m) return `Server ${m[1]}`;
    return n;
  }
  // a server inside an opened country: flag, city as the title, server + provider underneath
  function srvInCountry(s, active) {
    const title = s.city || shortName(s);
    const sub = [s.city ? `<span class="sn">${esc(shortName(s))}</span>` : "", `<span class="tag">${provLabel(s.provider)}</span>`,
      s.kind === "openvpn" ? `<span class="tag slow">slower</span>` : ""].filter(Boolean).join("");
    return `<div class="srv in-country ${active ? "active" : ""}" data-id="${esc(s.id)}">
      ${flagHTML(s.country_code)}
      <button class="srv-main" data-act="connect" data-id="${esc(s.id)}" aria-label="Connect to ${esc(title)} ${esc(shortName(s))}"><span class="srv-name">${esc(title)}</span><span class="srv-sub">${sub}</span></button>
      ${pingHTML(s.ping_ms)}
      <button class="star" data-act="fav" data-id="${esc(s.id)}" aria-pressed="${!!s.favorite}" aria-label="${s.favorite ? "Remove from" : "Add to"} favorites" title="${s.favorite ? "Remove from favorites" : "Add to favorites"}"><svg class="ico sm"><use href="#i-star"/></svg></button>
    </div>`;
  }

  function srvRow(s, active, showFlag = false) {
    const sub = [s.city && s.city !== s.name ? esc(s.city) : "", `<span class="tag">${provLabel(s.provider)}</span>`, s.speed_note === "slower" || s.kind === "openvpn" ? `<span class="tag slow">slower</span>` : ""].filter(Boolean).join("");
    return `<div class="srv ${active ? "active" : ""}" data-id="${esc(s.id)}">
      ${showFlag ? flagHTML(s.country_code) : `<span></span>`}
      <button class="srv-main" data-act="connect" data-id="${esc(s.id)}" aria-label="Connect to ${esc(s.name)}, ${esc(place(s))}"><span class="srv-name">${esc(showFlag ? place(s) || s.name : s.name || s.city)}</span><span class="srv-sub">${showFlag ? `${esc(s.name)} <span class="tag">${provLabel(s.provider)}</span>` : sub}</span></button>
      ${showFlag ? "" : loadHTML(s.load)}
      ${pingHTML(s.ping_ms)}
      <button class="star" data-act="fav" data-id="${esc(s.id)}" aria-pressed="${!!s.favorite}" aria-label="${s.favorite ? "Remove from" : "Add to"} favorites" title="${s.favorite ? "Remove from favorites" : "Add to favorites"}"><svg class="ico sm"><use href="#i-star"/></svg></button>
    </div>`;
  }

  function emptyLocations() {
    const go = (t) => `<a class="linkbtn" data-go-link="providers">${t}</a>`;
    if (S.query) return `<div class="list-empty"><b>No matches for “${esc(S.query)}”</b>Try a country name like “Germany” or a city.</div>`;
    if (S.filter === "fav") return `<div class="list-empty"><b>No favorites yet</b>Tap the star next to any server to keep it here.</div>`;
    if (S.filter === "paid") return `<div class="list-empty"><b>No paid servers</b>Add Windscribe in ${go("Settings → Providers")}.</div>`;
    if (S.filter === "free") return `<div class="list-empty"><b>Free servers are off</b>Turn them on in ${go("Settings → Providers")}.</div>`;
    return `<div class="list-empty"><b>No servers yet</b>Add Windscribe in ${go("Settings → Providers")}, or turn on free servers.</div>`;
  }

  // one delegated handler for every list
  document.addEventListener("click", async (e) => {
    const link = e.target.closest("[data-go-link]");
    if (link) { e.preventDefault(); go(link.dataset.goLink); return; }
    let el = e.target.closest("[data-act]");
    if (!el) {   // anywhere on a country row (flag, ping, arrow) opens/closes its server list
      const row = e.target.closest(".crow");
      if (!row) return;
      el = row.querySelector(".cexpand");
    }
    const act = el.dataset.act, id = el.dataset.id;
    if (act === "toggle") {
      const key = el.closest(".cgroup").dataset.key;
      S.open.has(key) ? S.open.delete(key) : (S.open.add(key), S.justOpened = key);
      renderLocations();
      if (e.detail === 0) $(`.cgroup[data-key="${CSS.escape(key)}"] .cexpand`)?.focus();   // keyboard only
    } else if (act === "connect") {
      connectTo(id);
    } else if (act === "fav") {
      const s = S.byId.get(id); if (!s) return;
      s.favorite = !s.favorite; // optimistic
      renderLocations(); renderHome();
      try { await call("toggle_favorite", id); } catch { s.favorite = !s.favorite; renderLocations(); renderHome(); }
    }
  });

  $("#search").addEventListener("input", debounce((e) => { S.query = e.target.value; renderLocations(); }, 150));
  $$(".fchip").forEach((c) => c.addEventListener("click", () => {
    S.filter = c.dataset.filter;
    $$(".fchip").forEach((x) => x.setAttribute("aria-checked", x === c));
    renderLocations();
  }));
  $(".chips").addEventListener("keydown", (e) => {
    if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
    const cs = $$(".fchip"), i = cs.indexOf(document.activeElement);
    const n = cs[(i + (e.key === "ArrowRight" ? 1 : cs.length - 1)) % cs.length]; n.focus(); n.click();
  });
  $("#sort").addEventListener("change", (e) => { S.sort = e.target.value; renderLocations(); });

  /* ---------------- connection ---------------- */
  function connectTo(id) {
    if (S.conn.state === "connected" && S.conn.server?.id === id) return;
    if (S.view === "locations" && innerWidth >= 720) go("home");
    setConn({ state: "connecting", server: S.byId.get(id) || null });
    call("connect", id).catch(() => setConn({ state: "disconnected" }));
  }

  function setConn(p) {
    { const tb = $("#tbState"), st0 = (arguments[0] || {}).state;
      if (tb) { tb.textContent = st0 === "connected" ? "Protected" : st0 === "connecting" ? "Connecting…" : st0 ? "Not protected" : tb.textContent; tb.className = "tb-state" + (st0 === "connected" ? " ok" : ""); } }
    const prev = S.conn.state;
    S.conn = { ...S.conn, ...p };
    if (p.state && p.state !== "connected") { S.conn.since = p.since ?? null; }
    if (p.state === "disconnected" && prev !== "disconnected") { S.rx.fill(0); S.tx.fill(0); setRates(0, 0); drawSpark(); refreshIp(); }
    if (p.state === "error") toast(p.error || "Couldn’t connect. Try another location.", "error");
    renderConn(); renderLocations();
    if (p.state === "connected" && prev !== "connected") {        // one calm "you're protected" moment
      const card = $("#conn"); card.classList.remove("just-on"); void card.offsetWidth; card.classList.add("just-on");
      setTimeout(() => card.classList.remove("just-on"), 1400);
    }
  }

  function renderConn() {
    const c = S.conn, st = c.state === "error" ? "disconnected" : c.state, s = c.server;
    const card = $("#conn"); card.dataset.state = st;
    const text = { disconnected: "Unprotected", connecting: "Connecting…", connected: "Protected", disconnecting: "Disconnecting…" }[st];
    $("#pillText").textContent = text;
    const btnText = { disconnected: "Quick connect", connecting: "Cancel", connected: "Disconnect", disconnecting: "Disconnecting…" }[st];
    $("#connectText").textContent = btnText;
    $("#connectBtn").disabled = st === "disconnecting";
    if (s && st !== "disconnected") {
      $("#connFlag").innerHTML = flagHTML(s.country_code);
      $("#connCountry").textContent = s.country || s.name;
      $("#connSub").textContent = [s.city, s.name, provLabel(s.provider)].filter(Boolean).join(" · ");
      $("#mProto").textContent = protoLabel(s);
      $("#mIp").textContent = st === "connected" ? (c.ip || "…") : "…";
    } else {
      $("#connFlag").innerHTML = globe();
      $("#connCountry").textContent = "Not connected";
      $("#connSub").textContent = "Your traffic is visible to your network";
      $("#mProto").textContent = "—";
      $("#mIp").textContent = S.publicIp || "—";
    }
    const err = $("#errLine");
    err.hidden = c.state !== "error"; err.textContent = c.error || "";
    tick();
    Map_.state();
    renderSpeedVia();
  }

  function tick() {
    const c = S.conn;
    if (c.state === "connected" && c.since) {
      const ms = c.since > 1e12 ? c.since : c.since * 1000;
      $("#mTime").textContent = fmtTime((Date.now() - ms) / 1000);
    } else $("#mTime").textContent = "—";
  }
  setInterval(tick, 1000);

  $("#connectBtn").addEventListener("click", () => {
    const st = S.conn.state;
    if (st === "connected" || st === "connecting") { setConn({ state: "disconnecting" }); call("disconnect").catch(() => {}); }
    else if (st === "disconnected" || st === "error") { setConn({ state: "connecting", server: fastest() }); call("connect_fastest").catch(() => setConn({ state: "disconnected" })); }
  });
  $("#fastestBtn").addEventListener("click", () => { const f = fastest(); if (!f) return toast("No servers yet. Add a provider in Settings → Providers.", "warning"); setConn({ state: "connecting", server: f }); call("connect_fastest").catch(() => setConn({ state: "disconnected" })); });
  $("#lastBtn").addEventListener("click", () => { const l = lastUsed(); if (!l) return toast("Nothing here yet. Connect once and it will show up.", "info"); connectTo(l.id); });

  function fastest() {
    const wg = S.servers.filter((s) => s.kind === "wireguard");
    return (wg.length ? wg : S.servers).slice().sort(byPing)[0] || null;
  }
  const lastUsed = () => S.recents.map((r) => S.byId.get(r.id || r) || (r.id ? r : null)).find(Boolean) || null;

  /* stats + sparkline */
  function setRates(rx, tx) { $("#rxRate").textContent = fmtRate(rx); $("#txRate").textContent = fmtRate(tx); }
  function onStats(p) {
    S.rx.push(p.rx_rate || 0); S.rx.shift(); S.tx.push(p.tx_rate || 0); S.tx.shift();
    setRates(p.rx_rate, p.tx_rate); drawSpark();
  }
  function drawSpark() {
    const cv = $("#spark"); if (!cv) return;
    const dpr = devicePixelRatio || 1, w = cv.clientWidth, h = cv.clientHeight;
    if (!w) return;
    if (cv.width !== w * dpr) { cv.width = w * dpr; cv.height = h * dpr; }
    const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
    const max = Math.max(1024, ...S.rx, ...S.tx) * 1.15, css = getComputedStyle(document.documentElement);
    const line = (arr, color, fill) => {
      g.beginPath();
      arr.forEach((v, i) => { const x = (i / 59) * w, y = h - 1 - (v / max) * (h - 3); i ? g.lineTo(x, y) : g.moveTo(x, y); });
      g.strokeStyle = color; g.lineWidth = 1.6; g.lineJoin = "round"; g.stroke();
      if (fill) { g.lineTo(w, h); g.lineTo(0, h); g.closePath(); g.globalAlpha = .14; g.fillStyle = color; g.fill(); g.globalAlpha = 1; }
    };
    line(S.tx, css.getPropertyValue("--accent2").trim(), false);
    line(S.rx, css.getPropertyValue("--accent").trim(), true);
  }
  addEventListener("resize", debounce(drawSpark, 100));

  async function refreshIp() {
    try { const r = await api.get_public_ip(); S.publicIp = typeof r === "string" ? r : r?.ip; if (S.conn.state !== "connected") $("#mIp").textContent = S.publicIp || "—"; } catch {}
  }

  /* ---------------- home lists ---------------- */
  function renderHome() {
    const f = fastest(), l = lastUsed();
    $("#fastestSub").textContent = f ? `${f.country}${f.ping_ms != null ? " · " + Math.round(f.ping_ms) + " ms" : ""}` : "No servers yet";
    $("#lastSub").textContent = l ? place(l) || l.name : "None yet";
    const active = S.conn.server?.id;
    const rec = S.recents.map((r) => S.byId.get(r.id || r)).filter(Boolean).slice(0, 3);
    $("#recents").innerHTML = rec.length ? rec.map((s) => `<li>${srvRow(s, s.id === active, true)}</li>`).join("")
      : `<li class="empty">Places you connect to will appear here.</li>`;
    const favs = S.servers.filter((s) => s.favorite);
    $("#favorites").innerHTML = favs.length ? favs.map((s) => `<li>${srvRow(s, s.id === active, true)}</li>`).join("")
      : `<li class="empty">Star a server in Locations to pin it here.</li>`;
  }

  /* ---------------- settings ---------------- */
  function renderSettings() {
    const st = S.settings;
    $$("[data-setting]").forEach((el) => {
      const v = st[el.dataset.setting];
      if (el.type === "checkbox") el.checked = el.dataset.setting === "free_enabled" ? v !== false : !!v;
      else if (v != null) el.value = v;
    });
    $("#customDnsRow").hidden = st.dns !== "custom";
    const ks = !!st.kill_switch;
    $("#killChip").setAttribute("aria-pressed", ks); $("#killChip").setAttribute("aria-checked", ks);
    $("#killText").textContent = ks ? "Kill switch on" : "Kill switch off";
    const ad = !!st.block_ads;
    $("#adChip").setAttribute("aria-pressed", ad); $("#adChip").setAttribute("aria-checked", ad);
    $("#adText").textContent = ad ? "Ad blocker on" : "Ad blocker off";
    $("#version").textContent = S.version ? `Veil ${S.version}` : "";
    renderThemes();
    applyTheme();
  }

  async function setSetting(key, value) {
    const old = S.settings[key];
    S.settings[key] = value; renderSettings();
    try { await call("set_setting", key, value); }
    catch { S.settings[key] = old; renderSettings(); }
  }
  $$("[data-setting]").forEach((el) => el.addEventListener("change", () => {
    const k = el.dataset.setting;
    let v = el.type === "checkbox" ? el.checked : el.value;
    if (k === "mtu") { v = parseInt(v, 10); if (!(v >= 1280 && v <= 1500)) { toast("MTU must be between 1280 and 1500.", "warning"); el.value = S.settings.mtu ?? 1420; return; } }
    setSetting(k, v);
  }));
  $("#killChip").addEventListener("click", () => setSetting("kill_switch", !S.settings.kill_switch));
  $("#adChip").addEventListener("click", () => {
    setSetting("block_ads", !S.settings.block_ads);
    if (S.conn.state === "connected") toast("Reconnect to apply the ad blocker change.", "info");
  });

  function renderProviders() {
    const ws = S.servers.filter((s) => s.provider === "windscribe" || (s.provider === "imported" && /windscribe/i.test(s.name)));
    $("#wsCount").textContent = `${ws.length} location${ws.length === 1 ? "" : "s"}`;
    const imp = S.servers.filter((s) => s.provider === "windscribe" || s.provider === "imported");
    $("#importedList").innerHTML = imp.length ? imp.map((s) => `<li>${flagHTML(s.country_code)}<span>${esc(s.name)}</span><span class="muted">${esc(place(s))}</span></li>`).join("")
      : `<li class="empty">No configs imported yet.</li>`;
    $("#importRemove").hidden = !imp.length;
    const mvN = S.servers.filter((s) => s.provider === "mullvad").length, mvOn = !!(S.mullvad && S.mullvad.linked);
    $("#mvCount").textContent = mvOn ? `${mvN} servers` : "not linked";
    $("#mvStatus").textContent = mvOn ? `Linked as device “${S.mullvad.device || "Veil"}”. All Mullvad locations are in the list.` : "€5 a month, 45+ countries. Paste your 16-digit account number and every location appears automatically.";
    $("#mvForm .field").hidden = mvOn; $("#mvForm button[type=submit]").hidden = mvOn; $("#mvBuy").hidden = mvOn; $("#mvRemove").hidden = !mvOn;
    const hasAir = !!S.settings.airvpn_key || S.servers.some((s) => s.provider === "airvpn");
    $("#airRemove").hidden = !hasAir;
    $("#airStatus").textContent = hasAir ? `Connected · ${S.servers.filter((s) => s.provider === "airvpn").length} servers` : "Paste your API key from airvpn.org → Client Area → API";
  }

  $("#wsGet").addEventListener("click", () => call("open_url", "https://windscribe.com/getconfig/wireguard").catch(() => {}));
  $("#importBtn").addEventListener("click", async () => {
    const r = await call("import_configs").catch(() => null);
    if (r && typeof r === "object" && r.count != null) toast(r.count ? `Imported ${r.count} config${r.count > 1 ? "s" : ""}.` : "No configs were imported.", r.count ? "success" : "info");
  });
  $("#importRemove").addEventListener("click", async () => {
    if (!confirm("Remove all imported configs?")) return;
    await call("remove_provider", "imported").catch(() => {}); await call("remove_provider", "windscribe").catch(() => {});
  });
  $("#airForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const k = $("#airKey").value.trim();
    if (!k) return toast("Paste your AirVPN API key first.", "warning");
    await call("set_airvpn_key", k).then(() => { $("#airKey").value = ""; S.settings.airvpn_key = "set"; renderProviders(); toast("AirVPN key saved. Loading servers…", "success"); }).catch(() => {});
  });
  $("#mvForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const k = $("#mvAcc").value.trim();
    if (!k) return toast("Paste your Mullvad account number first.", "warning");
    const r = await call("set_mullvad_account", k).catch(() => null);
    if (!r || !r.ok) return toast((r && r.error) || "Couldn't link Mullvad.", "error");
    $("#mvAcc").value = ""; S.mullvad = { linked: true, device: r.device }; renderProviders(); toast("Mullvad linked. Loading locations…", "success");
  });
  $("#mvBuy").addEventListener("click", () => call("open_url", "https://mullvad.net/en/account/create").catch(() => {}));
  $("#mvRemove").addEventListener("click", async () => { await call("remove_provider", "mullvad").catch(() => {}); S.mullvad = { linked: false }; renderProviders(); });
  $("#airRemove").addEventListener("click", async () => { await call("remove_provider", "airvpn").catch(() => {}); S.settings.airvpn_key = ""; renderProviders(); });
  $("#refreshBtn").addEventListener("click", () => call("refresh_servers").then(() => toast("Refreshing server lists…")).catch(() => {}));
  $("#pingBtn").addEventListener("click", () => call("measure_pings").then(() => toast("Measuring pings…")).catch(() => {}));
  /* ---------------- title bar + resize (frameless window) ---------------- */
  const setMaxed = (m) => { document.body.classList.toggle("maxed", !!m); $("#tbMax").title = m ? "Restore" : "Maximize"; };
  $("#tbMin").addEventListener("click", () => call("win_minimize").catch(() => {}));
  $("#tbMax").addEventListener("click", () => call("win_toggle_max").then(setMaxed).catch(() => {}));
  $("#tbClose").addEventListener("click", () => call("win_close").catch(() => {}));
  $("#tbDrag").addEventListener("dblclick", () => call("win_toggle_max").then(setMaxed).catch(() => {}));
  $$(".rz").forEach((h) => h.addEventListener("pointerdown", async (e) => {
    e.preventDefault();
    try { h.setPointerCapture(e.pointerId); } catch {}
    const r0 = await call("win_rect").catch(() => null);
    if (!r0) return;
    const edge = h.dataset.edge, sx = e.screenX, sy = e.screenY, dpr = devicePixelRatio || 1;
    let raf = 0, last = null;
    const move = (ev) => {
      const dx = (ev.screenX - sx) * dpr, dy = (ev.screenY - sy) * dpr;
      let [x, y, w, hh] = r0;
      if (edge.includes("e")) w = r0[2] + dx;
      if (edge.includes("s")) hh = r0[3] + dy;
      if (edge.includes("w")) { w = r0[2] - dx; x = r0[0] + dx; }
      if (edge.includes("n")) { hh = r0[3] - dy; y = r0[1] + dy; }
      const minW = 360 * dpr, minH = 600 * dpr;
      if (w < minW) { if (edge.includes("w")) x -= minW - w; w = minW; }
      if (hh < minH) { if (edge.includes("n")) y -= minH - hh; hh = minH; }
      last = [x, y, w, hh];
      if (!raf) raf = requestAnimationFrame(() => { raf = 0; call("win_set_rect", ...last).catch(() => {}); });
    };
    const up = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); setMaxed(false); };
    addEventListener("pointermove", move); addEventListener("pointerup", up);
  }));

  /* ---------------- collapsible side panels ---------------- */
  const foldKey = "veil.folds";
  const applyFolds = (f) => {
    document.body.classList.toggle("fold-l", !!f.l); document.body.classList.toggle("fold-r", !!f.r);
    $("#foldL").title = $("#foldL").ariaLabel = f.l ? "Show connection panel" : "Hide connection panel";
    $("#foldR").title = $("#foldR").ariaLabel = f.r ? "Show locations" : "Hide locations";
    setTimeout(() => dispatchEvent(new Event("resize")), 300);
  };
  let folds = { l: false, r: false };
  try { folds = JSON.parse(localStorage.getItem(foldKey)) || folds; } catch {}
  applyFolds(folds);
  const toggleFold = (side) => { folds[side] = !folds[side]; try { localStorage.setItem(foldKey, JSON.stringify(folds)); } catch {} applyFolds(folds); };
  $("#foldL").addEventListener("click", () => toggleFold("l"));
  $("#foldR").addEventListener("click", () => toggleFold("r"));

  /* ---------------- updates ---------------- */
  function showUpdate(u) {
    if (!u) return;
    S.update = u;
    $("#updateText").textContent = `Veil ${u.version} is available.`;
    $("#updateBar").hidden = false;
    $("#updStatus").textContent = `Version ${u.version} is ready to install.`;
    $("#installUpdBtn").hidden = false;
  }
  const doUpdate = () => {
    $("#updateNow").disabled = true; $("#installUpdBtn").disabled = true;
    $("#updateBar").hidden = false; $("#updateText").textContent = "Downloading update…";
    call("install_update").catch(() => {});
  };
  $("#updateNow").addEventListener("click", doUpdate);
  $("#installUpdBtn").addEventListener("click", doUpdate);
  $("#updateLater").addEventListener("click", () => { $("#updateBar").hidden = true; });
  $("#checkUpdBtn").addEventListener("click", () => { $("#updStatus").textContent = "Checking…"; call("check_update", false).catch(() => {}); });
  $("#uninstallBtn").addEventListener("click", () => {
    if (!confirm("Uninstall Veil from this computer?\n\nThe VPN will disconnect, Mullvad will be unlinked from this PC (frees a device slot) and all Veil files and settings will be deleted.")) return;
    toast("Uninstalling Veil…", "info");
    call("uninstall").catch(() => {});
  });
  $("#logsBtn").addEventListener("click", () => call("open_logs").catch(() => {}));

  /* ---------------- world map ---------------- */
  // Built once from web/world.js. All motion is CSS (transform transition on one <g>,
  // keyframed arc and pins); JS only sets a transform string when the focus changes.
  const Map_ = (() => {
    const M = window.VEIL_MAP, NS = "http://www.w3.org/2000/svg";
    const box = $("#map"), legend = $("#mapLegend");
    if (!M) { $("#stage").hidden = true; return { focus() {}, state() {}, servers() {}, location() {} }; }
    const W = M.w, H = M.h;
    box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" aria-hidden="true"><g id="mapg">${
      Object.entries(M.paths).map(([cc, d]) => `<path class="c" id="cc-${cc}" data-cc="${cc}" d="${d}"/>`).join("")
    }<path class="arc" id="arc" pathLength="1" d=""/><g class="pin home" id="pinHome" visibility="hidden"><g class="pin-s"><circle class="ring" r="5"/><circle class="core" r="5"/></g></g>`
    + `<g class="pin dest" id="pinDest" visibility="hidden"><g class="pin-s"><circle class="halo" r="14"/><circle class="ring" r="6"/><circle class="core" r="6"/></g></g></g></svg>`;
    const g = $("#mapg"), arc = $("#arc"), pinHome = $("#pinHome"), pinDest = $("#pinDest");
    let home = null, dest = null, lastKey = "", focusK = 1;
    // ---- free pan / zoom on top of the auto focus (screen-space transform on the <svg>) ----
    const svg = $("svg", box);
    const V = { x: 0, y: 0, k: 1 };
    let vx = 0, vy = 0, inertia = 0, drag = null, moved = false;
    const scalePins = () => $$(".pin-s", box).forEach((el) => { el.style.transform = `scale(${(1 / (focusK * V.k)).toFixed(4)})`; });
    const recenterBtn = document.createElement("button");
    recenterBtn.className = "map-recenter"; recenterBtn.type = "button"; recenterBtn.hidden = true;
    recenterBtn.innerHTML = `<svg class="ico sm"><use href="#i-globe"/></svg>Re-center`;
    function clampView() {
      V.k = Math.min(8, Math.max(1, V.k));
      const sw = box.clientWidth, sh = box.clientHeight;
      const mx = sw * (V.k - 1) + sw * .6, my = sh * (V.k - 1) + sh * .6;   // never lose the map off-screen
      V.x = Math.min(sw * .6, Math.max(-mx, V.x)); V.y = Math.min(sh * .6, Math.max(-my, V.y));
    }
    function applyView(animate) {
      clampView();
      svg.classList.toggle("anim", !!animate);
      svg.style.transform = `translate(${V.x}px,${V.y}px) scale(${V.k})`;
      const T = targetView();
      recenterBtn.hidden = Math.abs(V.k - T.k) < .02 && Math.abs(V.x - T.x) < 2 && Math.abs(V.y - T.y) < 2;
      scalePins();
    }
    // where "home position" is: the connected country, zoomed in and centred in the open gap; otherwise the whole world
    function targetView() {
      const st = box.dataset.state, P = (st === "connected" || st === "connecting") ? pt(dest) : null;
      if (!P) return { x: 0, y: 0, k: 1 };
      const sw = box.clientWidth, sh = box.clientHeight, s = Math.min(sw / W, sh / H);
      const ox = (sw - W * s) / 2, oy = (sh - H * s) / 2, br = box.getBoundingClientRect();
      let cx = sw / 2, cy = sh * .42;
      const hp = $("#home"), lp = $("#locations");
      if (innerWidth >= 720 && hp && lp) {
        const L = document.body.classList.contains("fold-l") ? 64 : hp.getBoundingClientRect().right;
        const R = document.body.classList.contains("fold-r") || !lp.offsetParent ? innerWidth : lp.getBoundingClientRect().left;
        if (R - L > 120) { cx = (L + R) / 2 - br.left; cy = sh / 2; }
      }
      const k = 3;
      return { x: cx - k * (ox + P[0] * s), y: cy - k * (oy + P[1] * s), k };
    }
    function resetView() {
      cancelAnimationFrame(inertia);
      const T = targetView(); V.x = T.x; V.y = T.y; V.k = T.k;
      svg.classList.add("fly"); applyView(true);
      setTimeout(() => svg.classList.remove("fly"), 750);
    }
    function zoomAt(cx, cy, factor, animate) {
      const r = box.getBoundingClientRect(), px = cx - r.left, py = cy - r.top;
      const k2 = Math.min(8, Math.max(1, V.k * factor)), f = k2 / V.k;
      V.x = px - (px - V.x) * f; V.y = py - (py - V.y) * f; V.k = k2;
      applyView(animate);
    }
    const pt = (cc) => cc && M.c[cc];
    const name = (cc, fallback) => M.names[cc] || fallback || (cc || "").toUpperCase();
    const mark = (cls, cc) => { $$(`.c.${cls}`, box).forEach((p) => p.classList.remove(cls)); if (cc) $(`#cc-${cc}`, box)?.classList.add(cls); };
    const place = (el, p) => { if (p) { el.setAttribute("transform", `translate(${p[0]} ${p[1]})`); el.setAttribute("visibility", "visible"); } else el.setAttribute("visibility", "hidden"); };

    function countryInfo(cc) {
      const list = S.servers.filter((s) => (s.country_code || "").toLowerCase() === cc);
      const best = list.slice().sort(byPing)[0];
      return { list, best };
    }

    function focus() {
      const sw = box.clientWidth, sh = box.clientHeight;
      if (!sw || !sh) return;
      const s = Math.min(sw / W, sh / H), vh = sh / s;
      let vw = sw / s;
      { const hp = $("#home"), lp = $("#locations");   // wide glass layout: only the open gap is visible
        if (innerWidth >= 720 && hp && lp) {
          const L = document.body.classList.contains("fold-l") ? 64 : hp.getBoundingClientRect().right;
          const R = document.body.classList.contains("fold-r") || !lp.offsetParent ? innerWidth : lp.getBoundingClientRect().left;
          if (R - L > 120) vw = (R - L) / s;
        } }
      const A = pt(home), B = pt(dest), st = box.dataset.state;
      let P = null, k = 1;
      if (B && (st === "connected" || st === "connecting")) {
        if (A && A !== B) {
          P = [(A[0] + B[0]) / 2, (A[1] + B[1]) / 2 - Math.abs(A[0] - B[0]) * .06];
          k = Math.min(vw * .62 / Math.max(Math.abs(A[0] - B[0]), 1), vh * .42 / Math.max(Math.abs(A[1] - B[1]), 1));
        } else { P = B; k = 2.4; }
      } else if (A) { P = A; k = 1.7; }
      k = 1; P = null;   // always the full world map; the user zooms/pans by hand
      const key = P ? `${P[0]}|${P[1]}|${k}|${sw}|${sh}` : `none|${sw}|${sh}`;
      if (key === lastKey) return; lastKey = key;
      box.style.setProperty("--k", k.toFixed(3));
      focusK = k; scalePins();
      if (!P) { g.style.transform = ""; return; }
      // put P in the upper part of the visible area — the card covers the bottom
      let Tx = W / 2, Ty = H / 2 - vh / 2 + vh * (sh < 300 ? .42 : .36);
      // wide glass layout: centre P in the open gap between the left panel and the locations pane
      const hp = $("#home"), lp = $("#locations");
      if (innerWidth >= 720 && hp && lp) {
        const br = box.getBoundingClientRect();
        const L = document.body.classList.contains("fold-l") ? 64 : hp.getBoundingClientRect().right;
        const R = document.body.classList.contains("fold-r") || !lp.offsetParent ? innerWidth : lp.getBoundingClientRect().left;
        if (R - L > 120) { Tx = W / 2 + (((L + R) / 2 - br.left) - sw / 2) / s; Ty = H / 2; }
      }
      g.style.transform = `translate(${Tx}px,${Ty}px) scale(${k}) translate(${-P[0]}px,${-P[1]}px)`;
    }

    let lastSt = "";
    function draw() {
      const st = S.conn.state === "error" ? "disconnected" : S.conn.state;
      const dKey = st + "|" + (S.conn.server?.country_code || "");
      if (dKey !== lastSt) { lastSt = dKey; requestAnimationFrame(() => requestAnimationFrame(resetView)); }   // fly to the new connection
      const on = st === "connected" || st === "connecting";
      box.dataset.state = st;
      dest = on ? (S.conn.server?.country_code || "").toLowerCase() || null : null;
      mark("home", home); mark("dest", dest);
      place(pinHome, pt(home)); place(pinDest, pt(dest));
      const A = pt(home), B = pt(dest);
      if (A && B && A !== B) {
        const dx = B[0] - A[0], dy = B[1] - A[1], d = Math.hypot(dx, dy);
        const cx = (A[0] + B[0]) / 2, cy = (A[1] + B[1]) / 2 - Math.min(d * .32, 120);
        const nd = `M${A[0]} ${A[1]}Q${cx} ${cy} ${B[0]} ${B[1]}`;
        if (arc.getAttribute("d") !== nd || arc.dataset.st !== st) {
          arc.setAttribute("d", nd); arc.dataset.st = st;
          arc.style.animation = "none"; arc.getBoundingClientRect(); arc.style.animation = ""; // restart draw-in
        }
      } else arc.setAttribute("d", "");
      // legend
      const loc = S.location, me = loc.home;
      const meTxt = me ? name(me.country_code) : null;   // country only: IP-based city lookups are often wrong
      let html = "";
      if (on && dest) html = `<span class="vpn"><i></i>You · ${esc(meTxt || "your location")}</span><span class="dst"><i></i>${st === "connecting" ? "Connecting to" : "Now appearing in"} <b>${esc(name(dest, S.conn.server?.country))}</b></span>`;
      else if (meTxt) html = `<span><i></i>Visible location · <b>${esc(meTxt)}</b></span>`;
      legend.innerHTML = html;
      focus();
    }

    function servers() {
      const have = new Set(S.servers.map((s) => (s.country_code || "").toLowerCase()));
      $$(".c", box).forEach((p) => p.classList.toggle("has", have.has(p.dataset.cc)));
      // one clickable dot per country that has servers — that's the connect target
      let dots = $("#dots", box);
      if (!dots) { dots = document.createElementNS(NS, "g"); dots.id = "dots"; g.insertBefore(dots, arc); }
      dots.innerHTML = [...have].filter((cc) => pt(cc)).map((cc) => { const [x, y] = pt(cc);
        return `<g class="dot" data-cc="${cc}" transform="translate(${x} ${y})"><g class="pin-s"><circle class="dot-hit" r="10"/><circle class="dot-ring" r="6"/><circle class="dot-core" r="3.4"/></g></g>`; }).join("");
      scalePins();
    }

    // hover tooltip + click to connect
    const tipEl = $("#tip");
    let hoverCc = null;
    box.addEventListener("mousemove", (e) => {
      const p = e.target.closest?.(".dot");
      if (!p) { if (hoverCc) { hoverCc = null; mark("hov", null); tipEl.classList.remove("on"); } return; }
      if (p.dataset.cc !== hoverCc) {
        hoverCc = p.dataset.cc; mark("hov", hoverCc);
        const { list, best } = countryInfo(hoverCc);
        const nm = name(hoverCc, best?.country);
        tipEl.innerHTML = `<b>${esc(nm)}</b><small>${list.length} server${list.length === 1 ? "" : "s"}${best?.ping_ms != null ? " · best " + Math.round(best.ping_ms) + " ms" : ""} · click to connect</small>`;
        tipEl.classList.add("on");
      }
      tipEl.style.left = Math.min(e.clientX + 14, innerWidth - tipEl.offsetWidth - 8) + "px";
      tipEl.style.top = e.clientY + 16 + "px";
    });
    box.addEventListener("mouseleave", () => { hoverCc = null; tipEl.classList.remove("on"); });
    box.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      cancelAnimationFrame(inertia);
      drag = { x: e.clientX, y: e.clientY, t: performance.now(), id: e.pointerId }; moved = false; vx = vy = 0;
    });
    addEventListener("pointermove", (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (!moved && Math.hypot(dx, dy) < 4) return;
      if (!moved) { moved = true; box.classList.add("dragging"); tipEl.classList.remove("on"); try { box.setPointerCapture(e.pointerId); } catch {} }
      const now = performance.now(), dt = Math.max(now - drag.t, 1);
      vx = dx / dt; vy = dy / dt;
      V.x += dx; V.y += dy; drag.x = e.clientX; drag.y = e.clientY; drag.t = now;
      applyView(false);
    });
    addEventListener("pointerup", (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      drag = null; box.classList.remove("dragging");
      if (!moved) return;
      let last = performance.now();       // glide to a stop
      const step = (now) => {
        const dt = now - last; last = now;
        V.x += vx * dt; V.y += vy * dt;
        const decay = Math.pow(0.985, dt); vx *= decay; vy *= decay;
        applyView(false);
        if (Math.hypot(vx, vy) > 0.02) inertia = requestAnimationFrame(step);
      };
      const sp = Math.hypot(vx, vy), cap = 1.2;                    // px/ms — keep the glide short
      if (sp > cap) { vx *= cap / sp; vy *= cap / sp; }
      inertia = requestAnimationFrame(step);
    });
    box.addEventListener("wheel", (e) => {
      e.preventDefault();
      cancelAnimationFrame(inertia);
      zoomAt(e.clientX, e.clientY, Math.exp(-e.deltaY * 0.0015), true);
    }, { passive: false });
    box.addEventListener("dblclick", (e) => { if (!e.target.closest?.(".dot")) zoomAt(e.clientX, e.clientY, 2, true); });
    recenterBtn.addEventListener("click", resetView);
    // one-time hint so people know the map moves
    const hint = document.createElement("div");
    hint.className = "map-hint"; hint.textContent = "Drag to move the map · scroll to zoom · click a dot to connect";
    let hinted = false; try { hinted = localStorage.getItem("veil.mapHint") === "1"; } catch {}
    const dropHint = () => { hint.remove(); try { localStorage.setItem("veil.mapHint", "1"); } catch {} };
    if (!hinted) { setTimeout(() => { (innerWidth >= 720 ? app : stage).append(hint); setTimeout(dropHint, 9000); }, 1500); }
    box.addEventListener("pointerdown", dropHint, { once: true });
    box.addEventListener("wheel", dropHint, { once: true, passive: true });
    box.addEventListener("click", (e) => {
      if (moved) { moved = false; return; }     // a drag is never a click
      const p = e.target.closest?.(".dot"); if (!p) return;
      const { best } = countryInfo(p.dataset.cc);
      tipEl.classList.remove("on");
      if (best) connectTo(best.id);
    });
    // wide: the map lives behind the whole window (glass panels on top); narrow: banner inside Home
    const stage = $("#stage"), app = $(".app"), legendEl = $("#mapLegend");
    const placeMap = () => {
      const wide = innerWidth >= 720;
      if (wide && box.parentElement !== app) { app.prepend(legendEl); app.prepend(box); }
      if (!wide && box.parentElement !== stage) { stage.prepend(legendEl); stage.prepend(box); }
    };
    const placeRecenter = () => { const host = innerWidth >= 720 ? app : stage; if (recenterBtn.parentElement !== host) host.append(recenterBtn); };
    placeMap(); placeRecenter();
    addEventListener("resize", debounce(placeRecenter, 120));
    addEventListener("resize", debounce(() => { placeMap(); lastKey = ""; focus(); }, 120));

    return {
      focus, servers, state: draw,
      location() { home = (S.location.home?.country_code || "").toLowerCase() || null; draw(); },
    };
  })();

  function setLocation(p) {
    if (!p) return;
    S.location = { ...S.location, ...p, home: p.home || S.location.home };
    Map_.location();
  }

  /* ---------------- speed test ---------------- */
  const SP = { running: false, last: null, history: [] };
  const GAUGE = [[0, 0], [5, 10], [10, 18], [25, 30], [50, 42], [100, 55], [250, 72], [500, 86], [1000, 100]];
  const gaugePct = (v) => {
    v = Math.max(0, v || 0);
    for (let i = 1; i < GAUGE.length; i++) {
      const [x1, y1] = GAUGE[i], [x0, y0] = GAUGE[i - 1];
      if (v <= x1) return y0 + (y1 - y0) * (v - x0) / (x1 - x0);
    }
    return 100;
  };
  const fmtMbps = (v) => v == null ? "—" : v >= 100 ? Math.round(v) : v >= 10 ? v.toFixed(1) : v.toFixed(2);
  const fmtMs = (v) => v == null ? "—" : v < 10 ? v.toFixed(1) : Math.round(v);
  const PHASES = { ping: "Ping", download: "Download", upload: "Upload" };

  function renderSpeedVia() {
    const el = $("#spVia"); if (!el) return;
    const on = S.conn.state === "connected", s = S.conn.server;
    el.classList.toggle("on", on);
    el.textContent = on ? `Through VPN · ${s ? place(s) || s.name : ""}` : "Without VPN";
  }

  function setGauge(v, phase) {
    $("#gVal").style.strokeDashoffset = 100 - gaugePct(v);
    $("#gauge").dataset.phase = phase || "idle";
  }

  function renderSpeed(ev) {
    const card = $(".sp-card"), ph = ev?.phase || "idle";
    card.classList.toggle("running", SP.running);
    $("#spStartText").textContent = SP.running ? "Stop" : SP.last ? "Test again" : "Start test";
    const steps = ["ping", "download", "upload"], idx = steps.indexOf(ph);
    $$(".sp-steps span").forEach((s, i) => { s.classList.toggle("now", SP.running && i === idx); s.classList.toggle("did", (SP.running && i < idx) || (!SP.running && !!SP.last)); });
    $$("#spResults > div").forEach((d) => d.classList.toggle("now", SP.running && (d.dataset.k === ph || (ph === "ping" && d.dataset.k === "jitter"))));
    const r = SP.running ? ev : SP.last;
    $("#rPing").textContent = fmtMs(r?.ping); $("#rJit").textContent = fmtMs(r?.jitter);
    $("#rDown").textContent = fmtMbps(r?.download ?? (SP.running && ph === "download" ? ev.value_mbps : null));
    $("#rUp").textContent = fmtMbps(r?.upload ?? (SP.running && ph === "upload" ? ev.value_mbps : null));
    if (SP.running) {
      $("#gPhase").textContent = PHASES[ph] || "Starting";
      if (ph === "ping") { $("#gNum").textContent = ev.ping != null ? fmtMs(ev.ping) : "…"; $("#gUnit").textContent = "ms"; setGauge(0, "ping"); }
      else { $("#gNum").textContent = fmtMbps(ev.value_mbps || 0); $("#gUnit").textContent = "Mbps"; setGauge(ev.value_mbps, ph); }
    } else if (SP.last) {
      $("#gPhase").textContent = "Download"; $("#gNum").textContent = fmtMbps(SP.last.download); $("#gUnit").textContent = "Mbps"; setGauge(SP.last.download, "done");
    } else { $("#gPhase").textContent = "Ready"; $("#gNum").textContent = "—"; $("#gUnit").textContent = "Mbps"; setGauge(0, "idle"); }
  }

  function renderHistory() {
    const h = SP.history || [];
    $("#spClear").hidden = !h.length;
    $("#spHist").innerHTML = h.length ? h.map((r) => {
      const d = new Date((r.ts || 0) * 1000);
      const when = d.toLocaleDateString(undefined, { month: "short", day: "numeric" }) + ", " + d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
      return `<li><span class="when"><span>${esc(when)}</span><small class="${r.vpn ? "on" : ""}">${r.vpn ? "VPN · " + esc(r.server || "on") : "No VPN"}</small></span>
        <span class="v" title="Download">↓ ${fmtMbps(r.down)}<small>Mbps</small></span><span class="v" title="Upload">↑ ${fmtMbps(r.up)}<small>Mbps</small></span><span class="v" title="Ping">${fmtMs(r.ping)}<small>ms</small></span></li>`;
    }).join("") : `<li class="empty">Your last 10 results will be kept here, so you can compare with and without the VPN.</li>`;
    const last = h[0];
    $("#speedSub").textContent = last ? `Last: ↓ ${fmtMbps(last.down)} Mbps` : "Check your speed";
  }

  function onSpeed(ev) {
    if (ev.phase === "done") {
      SP.running = false; SP.last = { ping: ev.ping, jitter: ev.jitter, download: ev.download, upload: ev.upload };
      if (ev.history) SP.history = ev.history;
      $("#spNote").classList.remove("err"); $("#spNote").textContent = "Done. Speeds through a VPN depend on how far the server is and how busy it is.";
      renderSpeed(); renderHistory(); return;
    }
    if (ev.phase === "error" || ev.phase === "cancelled") {
      SP.running = false; renderSpeed();
      const n = $("#spNote"); n.classList.toggle("err", ev.phase === "error");
      n.textContent = ev.phase === "error" ? (ev.error || "The test couldn't finish. Please try again.") : "Test stopped.";
      return;
    }
    SP.running = true; renderSpeed(ev);
  }

  async function startSpeed() {
    if (SP.running) { call("speedtest_cancel").catch(() => {}); return; }
    SP.running = true; $("#spNote").classList.remove("err"); $("#spNote").textContent = "Testing… keep other downloads paused for the most accurate result.";
    renderSpeed({ phase: "ping" });
    try { const ok = await call("speedtest_start"); if (ok === false) toast("A test is already running.", "info"); }
    catch { SP.running = false; renderSpeed(); }
  }
  $("#spStart").addEventListener("click", startSpeed);
  $("#speedQuick").addEventListener("click", () => { go("speed"); if (!SP.running) startSpeed(); });
  $("#spClear").addEventListener("click", async () => { SP.history = []; renderHistory(); call("clear_speed_history").catch(() => {}); });

  /* ---------------- push events ---------------- */
  window.veil = {
    on(kind, p) {
      if (kind === "state") { setConn(p); if (p && p.state === "connecting" && S.view === "locations" && innerWidth >= 720) go("home"); }
      else if (kind === "stats") onStats(p);
      else if (kind === "servers") setServers(p);
      else if (kind === "toast") toast(p.text, p.level);
      else if (kind === "location") setLocation(p);
      else if (kind === "speed") onSpeed(p || {});
      else if (kind === "recents") { S.recents = p || []; renderHome(); }
      else if (kind === "update") showUpdate(p);
      else if (kind === "update_none") $("#updStatus").textContent = p && p.error ? "Couldn't reach GitHub." : "You have the latest version.";
      else if (kind === "update_progress") {
        if (p && p.error) { $("#updateNow").disabled = false; $("#installUpdBtn").disabled = false; $("#updateText").textContent = "Update failed. Try again."; }
        else { const pc = Math.round((p.progress || 0) * 100); $("#updateText").textContent = `Downloading update… ${pc}%`; $("#updStatus").textContent = `Downloading… ${pc}%`; }
      }
      else if (kind === "settings") { S.settings = p || {}; renderSettings(); renderProviders(); }
    },
  };

  /* ---------------- boot ---------------- */
  async function boot(a) {
    if (api) return; api = a;
    renderLocations();
    try {
      const b = await api.bootstrap();
      S.settings = b.settings || {}; S.recents = b.recents || []; S.version = b.version || ""; S.mullvad = b.mullvad || { linked: false }; $("#verNow").textContent = S.version; if (b.update) setTimeout(() => showUpdate(b.update), 0);
      renderSettings();
      SP.history = b.speed_history || []; renderHistory(); renderSpeed();
      setServers(b.servers || []);
      if (b.location) setLocation(b.location);
      if (b.state) setConn(typeof b.state === "string" ? { state: b.state } : b.state);
      else renderConn();
      refreshIp();
    } catch (e) {
      $("#locList").innerHTML = `<div class="list-empty"><b>Veil couldn’t start properly</b>${esc(humanError(e))}</div>`;
    }
  }
  go("home");
  renderConn(); renderHome(); renderLocations();
  window.addEventListener("pywebviewready", () => boot(window.pywebview.api));
  if (window.pywebview?.api) boot(window.pywebview.api);
  setTimeout(() => { if (!api) boot(window.pywebview?.api || makeMock()); }, 500);

  /* ---------------- dev mock ---------------- */
  function makeMock() {
    console.info("[veil] pywebview not found — using mock API");
    const data = [
      ["de", "Germany", ["Frankfurt", "Berlin"]], ["nl", "Netherlands", ["Amsterdam"]], ["ch", "Switzerland", ["Zurich"]], ["se", "Sweden", ["Stockholm"]],
      ["us", "United States", ["New York", "Los Angeles", "Chicago", "Dallas"]], ["ca", "Canada", ["Toronto", "Montreal"]], ["gb", "United Kingdom", ["London", "Manchester"]],
      ["fr", "France", ["Paris"]], ["es", "Spain", ["Madrid"]], ["it", "Italy", ["Milan"]], ["pl", "Poland", ["Warsaw"]], ["ro", "Romania", ["Bucharest"]],
      ["jp", "Japan", ["Tokyo", "Osaka"]], ["kr", "South Korea", ["Seoul"]], ["sg", "Singapore", ["Singapore"]], ["au", "Australia", ["Sydney"]],
      ["br", "Brazil", ["São Paulo"]], ["ua", "Ukraine", ["Kyiv"]], ["tr", "Turkey", ["Istanbul"]], ["in", "India", ["Mumbai"]], ["za", "South Africa", ["Johannesburg"]], ["xk", "Kosovo", ["Pristina"]],
    ];
    const base = { de: 28, nl: 32, ch: 35, se: 45, us: 110, ca: 120, gb: 38, fr: 34, es: 52, it: 41, pl: 30, ro: 44, jp: 230, kr: 240, sg: 180, au: 290, br: 200, ua: 48, tr: 70, in: 160, za: 190, xk: 50 };
    const servers = []; let n = 0;
    for (const [cc, country, cities] of data) for (const city of cities) {
      const prov = ["windscribe", "free", "windscribe", "airvpn", "free"][n % 5];
      const kind = prov === "free" ? "openvpn" : "wireguard";
      servers.push({ id: "s" + n, provider: prov, kind, country_code: cc, country, city, name: prov === "free" ? `vpn${(n * 7919) % 900 + 100}.opengw.net` : `${city} ${prov === "windscribe" ? "WS" : "AV"}-${(n % 9) + 1}`,
        ping_ms: n % 11 === 7 ? null : base[cc] + (n * 13) % 25 + (kind === "openvpn" ? 30 : 0), load: prov === "free" ? null : (n * 37) % 95 + 3, speed_note: kind === "openvpn" ? "slower" : "", favorite: n === 0 || n === 11 });
      n++;
      if (n >= 40) break;
    }
    // pad to ~40 with extra free nodes
    while (servers.length < 40) { const i = servers.length; const d = data[i % data.length]; servers.push({ id: "s" + i, provider: "free", kind: "openvpn", country_code: d[0], country: d[1], city: d[2][0], name: `public-vpn-${i}.opengw.net`, ping_ms: base[d[0]] + 40 + i % 17, load: null, speed_note: "slower", favorite: false }); }
    const settings = { kill_switch: true, allow_lan: true, auto_connect: "off", start_with_windows: false, close_to_tray: true, theme: "tide", dns: "vpn", custom_dns: "", mtu: 1420, block_ads: true, block_malware: false, free_enabled: true, airvpn_key: "" };
    let recents = ["s5", "s1", "s12"], state = { state: "disconnected" }, timer = null, rx = 0, tx = 0;
    const realLoc = { ip: "93.184.12.77", country_code: "ua", city: "Kyiv" };
    const loc = { current: realLoc, home: realLoc, vpn: false };
    const now = Date.now() / 1000;
    let hist = [
      { ts: now - 3600 * 5, ping: 36.2, jitter: 2.8, down: 231.4, up: 52.9, vpn: true, server: "Frankfurt, Germany" },
      { ts: now - 86400, ping: 13.8, jitter: 1.4, down: 418.1, up: 97.5, vpn: false, server: "" },
      { ts: now - 86400 * 2.3, ping: 118.0, jitter: 9.6, down: 61.7, up: 18.2, vpn: true, server: "New York, United States" },
    ];
    let spCancel = false, fastSpeed = false;
    const emit = (k, p) => setTimeout(() => window.veil.on(k, p), 0);
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    const doConnect = async (id, fast) => {
      const s = servers.find((x) => x.id === id); state = { state: "connecting", server: s }; emit("state", state);
      await wait(fast ? 0 : 1200);
      state = { state: "connected", server: s, ip: `185.${(n * 17) % 250}.${s.id.slice(1) * 3 % 250}.${(s.id.slice(1) * 41) % 250}`, since: Date.now() / 1000 - (fast ? 754 : 0) };
      emit("state", state);
      emit("location", { current: { ip: state.ip, country_code: s.country_code, city: s.city }, home: realLoc, vpn: true });
      recents = [id, ...recents.filter((r) => r !== id)].slice(0, 5); emit("recents", recents);
      clearInterval(timer); let t = fast ? 60 : 0;
      const step = () => { t++; const r = 600000 + 900000 * Math.abs(Math.sin(t / 5)) + Math.random() * 300000, w = 60000 + 120000 * Math.abs(Math.cos(t / 7)) + Math.random() * 40000; rx += r; tx += w; window.veil.on("stats", { rx, tx, rx_rate: r, tx_rate: w, handshake_age: t % 120 }); };
      if (fast) for (let i = 0; i < 60; i++) step();
      timer = setInterval(step, 1000);
    };
    const mock = {
      bootstrap: async () => ({ location: loc, speed_history: hist, settings: { ...settings }, servers: servers.map((s) => ({ ...s })), state, recents, favorites: servers.filter((s) => s.favorite).map((s) => s.id), version: "0.1.0-dev (mock)" }),
      connect: async (id) => { doConnect(id); },
      connect_fastest: async () => { const f = servers.filter((s) => s.kind === "wireguard" && s.ping_ms != null).sort((a, b) => a.ping_ms - b.ping_ms)[0]; doConnect(f.id); },
      disconnect: async () => { clearInterval(timer); state = { state: "disconnecting", server: state.server }; emit("state", state); await wait(500); state = { state: "disconnected" }; emit("state", state); emit("location", { ...loc, vpn: false }); },
      toggle_favorite: async (id) => { const s = servers.find((x) => x.id === id); s.favorite = !s.favorite; },
      refresh_servers: async () => { await wait(600); emit("servers", servers.map((s) => ({ ...s }))); },
      measure_pings: async () => { servers.forEach((s) => { if (s.ping_ms != null) s.ping_ms = Math.max(8, s.ping_ms + Math.round(Math.random() * 20 - 10)); }); emit("servers", servers.map((s) => ({ ...s }))); },
      import_configs: async () => ({ count: 0 }),
      open_url: async (u) => { window.open(u, "_blank"); },
      set_airvpn_key: async (k) => { settings.airvpn_key = k; },
      remove_provider: async (p) => { for (let i = servers.length - 1; i >= 0; i--) if (servers[i].provider === p) servers.splice(i, 1); emit("servers", servers.map((s) => ({ ...s }))); },
      set_setting: async (k, v) => { settings[k] = v; },
      get_public_ip: async () => "93.184.12." + 77,
      get_location: async () => loc.current,
      speed_history: async () => hist,
      clear_speed_history: async () => { hist = []; return []; },
      speedtest_cancel: async () => { spCancel = true; },
      speedtest_start: async () => {
        spCancel = false;
        const vpn = state.state === "connected", f = vpn ? 0.55 : 1;
        const ping = vpn ? 38.4 : 14.2, jitter = vpn ? 3.1 : 1.6, down = 412.6 * f, up = 96.3 * f;
        const steps = [];
        for (let i = 1; i <= 4; i++) steps.push({ phase: "ping", progress: i * .02, ping: i === 4 ? ping : null });
        for (let i = 1; i <= 16; i++) steps.push({ phase: "download", value_mbps: down * Math.min(1, i / 6) * (0.94 + 0.06 * Math.sin(i)), progress: .08 + i * .028, ping, jitter });
        for (let i = 1; i <= 16; i++) steps.push({ phase: "upload", value_mbps: up * Math.min(1, i / 6) * (0.94 + 0.06 * Math.cos(i)), progress: .53 + i * .028, ping, jitter, download: down });
        (async () => {
          for (const s of steps) { if (spCancel) { emit("speed", { phase: "cancelled", done: true }); return; } window.veil.on("speed", { done: false, value_mbps: 0, ...s }); await wait(fastSpeed ? 0 : 250); }
          const rec = { ts: Date.now() / 1000, ping, jitter, down, up, vpn, server: vpn ? place(state.server) : "" };
          hist = [rec, ...hist].slice(0, 10);
          window.veil.on("speed", { phase: "done", done: true, progress: 1, ping, jitter, download: down, upload: up, result: rec, history: hist });
        })();
        return true;
      },
      open_logs: async () => { emit("toast", { text: "Logs open in Explorer in the real app.", level: "info" }); },
    };
    const h = location.hash;
    if (h.includes("connected")) setTimeout(() => doConnect(h.includes("-us") ? "s4" : "s0", true), 50);
    if (h.includes("connecting")) setTimeout(() => { const s = servers[4]; state = { state: "connecting", server: s }; emit("state", state); }, 50);
    const th = h.match(/theme-(\w+)/); if (th) settings.theme = th[1];
    if (h.includes("speed")) setTimeout(() => { go("speed"); if (h.includes("speedrun")) { fastSpeed = true; mock.speedtest_start(); } }, 120);
    if (h.includes("settings")) setTimeout(() => go("settings"), 50);
    if (h.includes("themes")) setTimeout(() => { go("settings"); $("#themes").scrollIntoView({ block: "center" }); }, 80);
    if (h.includes("locations")) setTimeout(() => { go("locations"); S.open.add("de"); renderLocations(); }, 80);
    return mock;
  }
})();
