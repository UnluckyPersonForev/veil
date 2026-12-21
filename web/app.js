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
  const themeId = () => { const t = LEGACY[S.settings.theme] || S.settings.theme || "tide"; return THEMES.some((x) => x.id === t) || customs().some((x) => x.id === t) ? t : "tide"; };
  function applyTheme(pre) {
    if (draft && typeof pre !== "function") return;   // the theme editor owns the look while it is open
    const t = themeId(), next = t === "system" ? (mq.matches ? "glacier" : "tide") : t;
    const set = () => { if (typeof pre === "function") pre(); document.documentElement.dataset.theme = next; drawSpark(); };
    if (document.documentElement.dataset.theme && document.documentElement.dataset.theme !== next) morph(set, "vt-theme");
    else set();
  }
  function renderThemes() {
    injectThemes();
    const cur = themeId();
    const swatch = (bg, s, a) => `<span class="sw" style="background:${bg}"><i class="a" style="background:${s}"></i><i class="b" style="background:${s}"></i><i class="c" style="background:${a}"></i></span>`;
    const mine = customs().map((t) => `<div class="tcard" data-cid="${esc(t.id)}"><button class="theme" role="radio" data-theme-id="${esc(t.id)}" aria-checked="${t.id === cur}">${swatch(t.bg, t.accent2, t.accent)}<b><span class="tname">${esc(t.name)}</span><svg class="ico"><use href="#i-check"/></svg></b><small>Custom · ${t.mode === "light" ? "Light" : "Dark"}</small></button>
      <span class="tacts"><button type="button" data-tact="edit" aria-label="Edit ${esc(t.name)}" title="Edit"><svg class="ico"><use href="#i-edit"/></svg></button><button type="button" data-tact="dup" aria-label="Duplicate ${esc(t.name)}" title="Duplicate"><svg class="ico"><use href="#i-copy"/></svg></button><button type="button" class="del" data-tact="del" aria-label="Delete ${esc(t.name)}" title="Delete"><svg class="ico"><use href="#i-trash"/></svg></button></span></div>`).join("");
    const add = `<button type="button" class="theme-add"><span class="plus"><svg class="ico sm"><use href="#i-plus"/></svg></span>Create theme<small>Your colours, font, corners</small></button>`;
    $("#themes").innerHTML = THEMES.map((t) => {
      const [bg, s, a] = t.c || THEMES[0].c, g = THEMES[2].c;
      const sw = t.c ? `<span class="sw" style="background:${bg}"><i class="a" style="background:${s}"></i><i class="b" style="background:${s}"></i><i class="c" style="background:${a}"></i></span>`
        : `<span class="sw" style="background:${bg}"><i class="half" style="background:${g[0]}"></i><i class="a" style="background:${s}"></i><i class="b" style="background:${g[1]}"></i><i class="c" style="background:${g[2]}"></i></span>`;
      return `<button class="theme" role="radio" data-theme-id="${t.id}" aria-checked="${t.id === cur}">${sw}<b>${t.name}<svg class="ico"><use href="#i-check"/></svg></b><small>${t.note}</small></button>`;
    }).join("") + mine + add;
  }
  $("#themes").addEventListener("click", (e) => { const b = e.target.closest("[data-theme-id]"); if (b) setSetting("theme", b.dataset.themeId); });
  $("#themes").addEventListener("keydown", (e) => {
    if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) return;
    e.preventDefault();
    const bs = $$(".theme"), i = bs.indexOf(document.activeElement), d = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : -1;
    const n = bs[(i + d + bs.length) % bs.length]; n.click(); setTimeout(() => $(`[data-theme-id="${n.dataset.themeId}"]`)?.focus(), 0);
  });
  mq.addEventListener?.("change", () => applyTheme());
  /* ---------------- custom themes ---------------- */
  // Colour maths (WCAG maths mirrors tools/check_contrast.py)
  const C = {
    rgb: (h) => { h = h.replace("#", ""); return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)); },
    hex: (c) => "#" + c.map((x) => Math.round(Math.max(0, Math.min(255, x))).toString(16).padStart(2, "0")).join(""),
    mix: (a, b, t) => { const x = C.rgb(a), y = C.rgb(b); return C.hex(x.map((v, i) => v + (y[i] - v) * t)); },
    rgba: (h, a) => `rgba(${C.rgb(h).join(",")},${a})`,
    lum: (h) => { const [r, g, b] = C.rgb(h).map((x) => { x /= 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; },
    ratio: (a, b) => { const [x, y] = [C.lum(a), C.lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); },
    toHsl: (h) => {
      const [r, g, b] = C.rgb(h).map((x) => x / 255), mx = Math.max(r, g, b), mn = Math.min(r, g, b), l = (mx + mn) / 2;
      if (mx === mn) return [0, 0, l];
      const d = mx - mn, s = l > .5 ? d / (2 - mx - mn) : d / (mx + mn);
      const hh = mx === r ? (g - b) / d + (g < b ? 6 : 0) : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
      return [hh * 60, s, l];
    },
    fromHsl: (h, s, l) => {
      const k = (n) => (n + h / 30) % 12, a = s * Math.min(l, 1 - l);
      const f = (n) => l - a * Math.max(-1, Math.min(k(n) - 3, 9 - k(n), 1));
      return C.hex([f(0), f(8), f(4)].map((x) => x * 255));
    },
    // nudge fg lightness away from bg until the ratio is met (tries the other way if one side runs out)
    ensure: (fg, bg, need) => {
      if (C.ratio(fg, bg) >= need) return fg;
      const [h, s, l0] = C.toHsl(fg), up = C.lum(bg) < 0.18;
      for (const dir of up ? [1, -1] : [-1, 1]) {
        for (let l = l0; l >= 0 && l <= 1; l += dir * 0.01) { const c = C.fromHsl(h, s, l); if (C.ratio(c, bg) >= need) return c; }
      }
      return C.ratio("#ffffff", bg) > C.ratio("#000000", bg) ? "#ffffff" : "#000000";
    },
    ensureAll: (fg, bgs, need) => { for (let i = 0; i < 4; i++) { for (const b of bgs) fg = C.ensure(fg, b, need); if (bgs.every((b) => C.ratio(fg, b) >= need)) break; } return fg; },
    shift: (h, dl) => { const [a, s, l] = C.toHsl(h); return C.fromHsl(a, s, Math.max(0, Math.min(1, l + dl))); },
    valid: (h) => /^#[0-9a-f]{6}$/i.test(h || ""),
  };
  const FONTS = {
    system: '"Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI", system-ui, sans-serif',
    rounded: '"Segoe UI Variable Display", "Nunito", system-ui, sans-serif',
    serif: 'Georgia, "Times New Roman", serif',
    mono: '"Cascadia Mono", Consolas, monospace',
    retro: '"Cascadia Mono", Consolas, "Lucida Console", monospace',
  };
  // Built-in themes as editor inputs ("Start from")
  const BASE = {
    tide: ["dark", "#0a1214", "#101b1e", "#e4f0ee", "#19d3b0", "#f2c46d"],
    ember: ["dark", "#140e1f", "#1c1429", "#f3ecfb", "#ff9442", "#b78cff"],
    glacier: ["light", "#eceff4", "#ffffff", "#2e3440", "#2f5f99", "#8a5a86"],
    moss: ["dark", "#1d2021", "#282828", "#ebdbb2", "#b8bb26", "#fe8019"],
    midnight: ["dark", "#000000", "#0a0b0d", "#f2f4f8", "#3ad6ff", "#ff6ac1"],
    rose: ["light", "#faf4ed", "#fffaf3", "#3f3a5e", "#a04f67", "#286983"],
    halflife: ["dark", "#0d0f0e", "#151816", "#e8e2d4", "#ff8c1a", "#8fb7c7"],
    retrowave: ["dark", "#12071f", "#1a0b2e", "#f7eaff", "#ff3e9a", "#2de2e6", { glow: true }],
    bit: ["dark", "#030803", "#071207", "#b8ffc6", "#33ff66", "#ffb000", { font: "retro", radius: 4, scanlines: true }],
  };
  const baseInput = (id) => {
    const b = BASE[id] || BASE.tide;
    return { mode: b[0], bg: b[1], surface: b[2], text: b[3], accent: b[4], accent2: b[5], font: "system", radius: 16, glow: false, scanlines: false, ...(b[6] || {}) };
  };
  const customs = () => Array.isArray(S.settings.custom_themes) ? S.settings.custom_themes : [];

  /** Full token set for a custom theme. Derived colours are pushed to pass the same rules as check_contrast.py. */
  function deriveTheme(t) {
    const dark = t.mode !== "light", bg = t.bg, s1 = t.surface, text = t.text, accent = t.accent;
    const s2 = C.mix(s1, text, dark ? .045 : .05), s3 = C.mix(s1, text, dark ? .1 : .11);
    const muted = C.ensureAll(C.mix(text, bg, .36), [bg, s2], 4.6);
    const faint = C.mix(text, bg, .58);
    const onAccent = C.ratio(C.mix(accent, "#000000", .86), accent) >= C.ratio("#ffffff", accent) ? C.mix(accent, "#000000", .86) : "#ffffff";
    const st = (dk, lt) => C.ensureAll(dark ? dk : lt, [s1, bg], 4.6);
    const ok = st("#4fd98a", "#2f7a3c"), bad = st("#ff6b62", "#b23a48"), warn = st("#ffc14d", "#8a5a0c");
    let land = C.mix(C.mix(bg, text, dark ? .07 : .08), accent, .06);
    for (let i = 0; i < 20 && C.ratio(land, bg) < 1.2; i++) land = C.mix(land, text, .04);
    let landHas = C.mix(land, accent, dark ? .2 : .16);
    for (let i = 0; i < 20 && C.ratio(landHas, land) < 1.2; i++) landHas = C.mix(landHas, dark ? text : accent, .06);
    const r = Math.max(0, Math.min(20, +t.radius || 0));
    return {
      "--bg": bg, "--s1": s1, "--s2": s2, "--s3": s3,
      "--line": C.rgba(text, dark ? .08 : .09), "--line2": C.rgba(text, dark ? .15 : .17),
      "--text": text, "--muted": muted, "--faint": faint,
      "--accent": accent, "--accent-h": C.shift(accent, dark ? .07 : -.07), "--on-accent": onAccent, "--accent-soft": C.rgba(accent, .15),
      "--accent2": t.accent2,
      "--ok": ok, "--ok-soft": C.rgba(ok, .14), "--bad": bad, "--bad-soft": C.rgba(bad, .13), "--warn": warn, "--warn-soft": C.rgba(warn, .14),
      "--land": land, "--land-has": landHas, "--land-line": bg,
      "--shadow": dark ? "0 14px 40px rgba(0,0,0,.45)" : "0 14px 40px rgba(30,40,60,.14)",
      "--font": FONTS[t.font] || FONTS.system,
      "--r-lg": r + "px", "--r": Math.round(r * .75) + "px", "--r-sm": Math.round(r * .5) + "px",
      "color-scheme": dark ? "dark" : "light",
    };
  }
  function themeCSS(id, t) {
    const v = deriveTheme(t), sel = `:root[data-theme="${id}"]`;
    let css = `${sel} {${Object.entries(v).map(([k, x]) => `${k}: ${x};`).join(" ")}}\n`;
    if (t.glow) css += `${sel} body { background: radial-gradient(120% 60% at 50% 110%, ${C.rgba(t.accent, t.mode === "light" ? .16 : .22)}, transparent 60%), radial-gradient(80% 50% at 50% 100%, ${C.rgba(t.accent2, .1)}, transparent 70%), var(--bg); }\n`;
    if (t.scanlines) css += `${sel} body::after { content: ""; position: fixed; inset: 0; pointer-events: none; z-index: 100; background: repeating-linear-gradient(to bottom, rgba(0,0,0,${t.mode === "light" ? .07 : .18}) 0 1px, transparent 1px 3px); mix-blend-mode: multiply; }\n`;
    if (t.font === "retro") css += `${sel} .tb-title, ${sel} h1, ${sel} h2 { letter-spacing: .04em; text-transform: uppercase; }\n`;
    return css;
  }
  let draft = null;   // theme being edited (live preview)
  function injectThemes() {
    let el = $("#custom-themes");
    if (!el) { el = document.createElement("style"); el.id = "custom-themes"; document.head.appendChild(el); }
    el.textContent = customs().map((t) => themeCSS(t.id, t)).join("") + (draft ? themeCSS("custom-preview", draft) : "");
  }
  function readability(t) {
    const v = deriveTheme(t);
    return [
      ["Text on background", v["--text"], v["--bg"], 7],
      ["Text on panels", v["--text"], v["--s2"], 7],
      ["Muted text on panels", v["--muted"], v["--s2"], 4.5],
      ["Main colour on panels", v["--accent"], v["--s1"], 4.5],
      ["Main colour on background", v["--accent"], v["--bg"], 4.5],
      ["Second colour on panels", v["--accent2"], v["--s1"], 4.5],
      ["Text on main colour", v["--on-accent"], v["--accent"], 4.5],
    ].map(([label, f, b, need]) => ({ label, r: C.ratio(f, b), need }));
  }
  function fixContrast(t) {
    t = { ...t };
    const dark = t.mode !== "light";
    for (let pass = 0; pass < 6; pass++) {
      // panels must sit on the right side of the background for the chosen mode
      if (dark !== (C.lum(t.bg) < .2)) t.bg = dark ? "#0c1014" : "#f4f5f7";
      const v = deriveTheme(t);
      t.text = C.ensureAll(t.text, [t.bg, v["--s2"], t.surface], 7.2);
      t.accent = C.ensureAll(t.accent, [t.bg, t.surface], 4.6);
      t.accent2 = C.ensureAll(t.accent2, [t.bg, t.surface], 4.6);
      const w = deriveTheme(t);
      if (C.ratio(w["--on-accent"], t.accent) < 4.5) t.accent = C.shift(t.accent, w["--on-accent"] === "#ffffff" ? -.04 : .04);
      if (readability(t).every((x) => x.r >= x.need)) break;
    }
    return t;
  }

  // ---- in-app confirm (never blocks the window) ----
  function ask({ title, text, ok = "OK", danger = false }) {
    const d = $("#askDlg");
    $("#askTitle").textContent = title; $("#askText").textContent = text;
    $("#askYes").textContent = ok; $("#askYes").className = "btn " + (danger ? "danger-fill" : "primary");
    return new Promise((res) => {
      const done = () => { d.removeEventListener("close", done); res(d.returnValue === "yes"); };
      d.returnValue = ""; d.addEventListener("close", done);
      d.showModal(); $("#askNo").focus();
    });
  }
  function closeDlg(d, val) {
    if (!d.open) return;
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return d.close(val);
    d.classList.add("closing");
    setTimeout(() => { d.classList.remove("closing"); d.close(val); }, 140);
  }
  $("#askDlg").addEventListener("cancel", (e) => { e.preventDefault(); closeDlg(e.target, "no"); });
  $("#askDlg form").addEventListener("submit", (e) => { e.preventDefault(); closeDlg($("#askDlg"), e.submitter?.value || "no"); });

  // ---- editor ----
  const FIELDS = [
    ["bg", "Background", ["#0a1214", "#140e1f", "#000000", "#12071f", "#1d2021", "#0d1117", "#f4f1ea", "#eceff4", "#faf4ed", "#ffffff"]],
    ["surface", "Panels", ["#101b1e", "#1c1429", "#0a0b0d", "#1a0b2e", "#282828", "#161b22", "#fffdf8", "#ffffff", "#fffaf3", "#f3f4f6"]],
    ["text", "Text", ["#ffffff", "#e4f0ee", "#f3ecfb", "#ebdbb2", "#b8ffc6", "#f2f4f8", "#2e3440", "#3f3a5e", "#1f2328", "#000000"]],
    ["accent", "Main colour", ["#19d3b0", "#ff9442", "#3ad6ff", "#ff3e9a", "#b8bb26", "#33ff66", "#7c9cff", "#ff6b57", "#2f5f99", "#a04f67"]],
    ["accent2", "Second colour", ["#f2c46d", "#b78cff", "#ff6ac1", "#2de2e6", "#fe8019", "#ffb000", "#8fb7c7", "#6ee7b7", "#8a5a86", "#286983"]],
  ];
  const ED = { id: null, orig: null };
  $("#tedColors").innerHTML = FIELDS.map(([k, label, sw]) => `
    <div class="tcol" data-k="${k}"><b id="tl-${k}">${label}</b>
      <span class="pick"><input type="color" aria-labelledby="tl-${k}"><input class="field hex" maxlength="7" spellcheck="false" aria-label="${label} hex code"></span>
      <span class="chips" role="group" aria-label="${label} quick colours">${sw.map((c) => `<button type="button" data-c="${c}" style="background:${c}" aria-label="${c}" aria-pressed="false"></button>`).join("")}</span>
    </div>`).join("");
  function fillEditor() {
    const t = draft;
    $("#tedName").value = t.name || "";
    $$("#tedMode [data-mode]").forEach((b) => b.setAttribute("aria-checked", b.dataset.mode === t.mode));
    FIELDS.forEach(([k]) => syncColor(k));
    $("#tedFont").value = t.font; $("#tedRadius").value = t.radius; $("#tedRadius").style.setProperty("--fill", (t.radius / 20) * 100 + "%"); $("#tedRadiusV").textContent = t.radius + " px";
    $("#tedGlow").checked = !!t.glow; $("#tedScan").checked = !!t.scanlines;
  }
  function syncColor(k, skip) {
    const row = $(`.tcol[data-k="${k}"]`), v = draft[k];
    const [pick, hex] = $$("input", row);
    if (skip !== pick) pick.value = v;
    if (skip !== hex) { hex.value = v; hex.removeAttribute("aria-invalid"); }
    $$(".chips button", row).forEach((b) => b.setAttribute("aria-pressed", b.dataset.c === v));
  }
  let rafP = 0;
  function preview() {
    cancelAnimationFrame(rafP);
    rafP = requestAnimationFrame(() => {
      injectThemes(); document.documentElement.dataset.theme = "custom-preview"; drawSpark();
      $("#tedPrev").classList.toggle("glow", !!draft.glow);
      const rows = readability(draft);
      $("#tedChecks").innerHTML = rows.map((x) => `<li class="${x.r >= x.need ? "ok" : "no"}"><svg class="ico"><use href="#i-${x.r >= x.need ? "check" : "x"}"/></svg><span>${x.label}</span><em>${x.r.toFixed(1)} : 1${x.r >= x.need ? "" : " · needs " + x.need}</em></li>`).join("");
      $("#tedFix").disabled = rows.every((x) => x.r >= x.need);
    });
  }
  function setDraft(patch) { Object.assign(draft, patch); preview(); }
  $("#tedColors").addEventListener("input", (e) => {
    const row = e.target.closest(".tcol"); if (!row) return; const k = row.dataset.k;
    if (e.target.type === "color") { draft[k] = e.target.value.toLowerCase(); syncColor(k, e.target); preview(); }
    else if (e.target.classList.contains("hex")) {
      let v = e.target.value.trim().toLowerCase(); if (v && v[0] !== "#") v = "#" + v;
      if (/^#[0-9a-f]{3}$/.test(v)) v = "#" + [...v.slice(1)].map((c) => c + c).join("");
      if (C.valid(v)) { draft[k] = v; syncColor(k, e.target); e.target.removeAttribute("aria-invalid"); preview(); }
      else e.target.setAttribute("aria-invalid", "true");
    }
  });
  $("#tedColors").addEventListener("focusout", (e) => { const row = e.target.closest(".tcol"); if (row && e.target.classList.contains("hex")) syncColor(row.dataset.k); });
  $("#tedColors").addEventListener("click", (e) => {
    const b = e.target.closest(".chips button"); if (!b) return;
    const k = b.closest(".tcol").dataset.k; draft[k] = b.dataset.c; syncColor(k); preview();
  });
  $("#tedMode").addEventListener("click", (e) => {
    const b = e.target.closest("[data-mode]"); if (!b || b.dataset.mode === draft.mode) return;
    // flipping mode swaps the light/dark roles so the result stays readable
    const flip = (C.lum(draft.bg) < .2) === (b.dataset.mode === "dark") ? {} : b.dataset.mode === "light"
      ? { bg: C.mix(draft.text, "#ffffff", .6), surface: "#ffffff", text: C.mix(draft.bg, "#000000", .3) }
      : { bg: C.mix(draft.text, "#000000", .88), surface: C.mix(draft.text, "#000000", .82), text: C.mix(draft.bg, "#ffffff", .5) };
    draft = fixContrast({ ...draft, ...flip, mode: b.dataset.mode }); fillEditor(); preview();
  });
  $("#tedFrom").addEventListener("change", (e) => {
    const v = e.target.value; if (!v) return;
    const c = customs().find((t) => t.id === v);
    const src = c ? { mode: c.mode, bg: c.bg, surface: c.surface, text: c.text, accent: c.accent, accent2: c.accent2, font: c.font, radius: c.radius, glow: c.glow, scanlines: c.scanlines } : baseInput(v);
    draft = { ...draft, ...src }; fillEditor(); preview();
  });
  $("#tedFont").addEventListener("change", (e) => setDraft({ font: e.target.value }));
  $("#tedRadius").addEventListener("input", (e) => { $("#tedRadiusV").textContent = e.target.value + " px"; setDraft({ radius: +e.target.value }); });
  $("#tedGlow").addEventListener("change", (e) => setDraft({ glow: e.target.checked }));
  $("#tedScan").addEventListener("change", (e) => setDraft({ scanlines: e.target.checked }));
  $("#tedName").addEventListener("input", (e) => { draft.name = e.target.value; if (e.target.value.trim()) { e.target.removeAttribute("aria-invalid"); $("#tedNameErr").hidden = true; } });
  $("#tedFix").addEventListener("click", () => {
    const before = readability(draft).filter((x) => x.r < x.need).length;
    draft = fixContrast(draft); fillEditor(); preview();
    toast(readability(draft).every((x) => x.r >= x.need) ? "Colours adjusted for easy reading." : `Improved ${before} check${before > 1 ? "s" : ""}. Try a darker or lighter background for the rest.`);
  });

  const slug = (s) => (s.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 28) || "theme");
  function uniqueId(name) {
    const ids = new Set(customs().map((t) => t.id)); let id = "custom-" + slug(name), n = 2;
    while (ids.has(id)) id = `custom-${slug(name)}-${n++}`;
    return id;
  }
  function uniqueName(name) {
    const names = new Set(customs().map((t) => t.name.toLowerCase())); let n = name.slice(0, 24), i = 2;
    while (names.has(n.toLowerCase())) { const suf = ` ${i++}`; n = name.slice(0, 24 - suf.length) + suf; }
    return n;
  }
  function openEditor(id, { copyOf } = {}) {
    const existing = customs().find((t) => t.id === id);
    const src = existing || customs().find((t) => t.id === copyOf);
    const cur = themeId(), curBase = cur === "system" ? (mq.matches ? "glacier" : "tide") : cur;
    const start = src ? { ...src } : { ...(customs().find((t) => t.id === curBase) || baseInput(curBase)), name: "" };
    if (!existing && src) start.name = uniqueName(src.name + " copy");
    ED.id = existing ? id : null;
    draft = { mode: "dark", font: "system", radius: 16, glow: false, scanlines: false, ...start };
    delete draft.id;
    $("#tedTitle").textContent = existing ? "Edit theme" : "Create theme";
    $("#tedSave").textContent = existing ? "Save changes" : "Save theme";
    $("#tedFrom").innerHTML = `<option value="">Choose…</option><optgroup label="Built-in">${THEMES.filter((t) => BASE[t.id]).map((t) => `<option value="${t.id}">${t.name}</option>`).join("")}</optgroup>`
      + (customs().length ? `<optgroup label="Yours">${customs().map((t) => `<option value="${esc(t.id)}">${esc(t.name)}</option>`).join("")}</optgroup>` : "");
    $("#tedFrom").value = "";
    $("#tedNameErr").hidden = true; $("#tedName").removeAttribute("aria-invalid");
    fillEditor();
    const d = $("#themeEd"); d.showModal(); $(".ted-body", d).scrollTop = 0;
    preview(); $("#tedName").focus();
  }
  function closeEditor() {
    cancelAnimationFrame(rafP);
    const d = $("#themeEd");
    closeDlg(d);
    // cross-fades from the preview to the saved (or, on Cancel, the previous) theme
    applyTheme(() => { draft = null; injectThemes(); });
    renderThemes();
  }
  $("#themeEd").addEventListener("cancel", (e) => { e.preventDefault(); closeEditor(); });
  $$("[data-ted=cancel]").forEach((b) => b.addEventListener("click", () => closeEditor()));
  $("#tedForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = $("#tedName").value.trim();
    if (!name) { $("#tedName").setAttribute("aria-invalid", "true"); $("#tedNameErr").hidden = false; $("#tedName").focus(); return; }
    const id = ED.id || uniqueId(name);
    const t = { id, name, mode: draft.mode, bg: draft.bg, surface: draft.surface, text: draft.text, accent: draft.accent, accent2: draft.accent2, font: draft.font, radius: draft.radius, glow: !!draft.glow, scanlines: !!draft.scanlines };
    const list = ED.id ? customs().map((x) => x.id === id ? t : x) : [...customs(), t];
    const btn = $("#tedSave"); btn.disabled = true;
    try {
      await saveCustoms(list);
      await setSetting("theme", id);
      closeEditor();
      toast(ED.id ? `“${name}” updated.` : `“${name}” saved and applied.`);
    } catch { /* call() already showed the error; keep the editor open */ }
    finally { btn.disabled = false; }
  });
  async function saveCustoms(list) {
    const old = S.settings.custom_themes;
    S.settings.custom_themes = list;
    try {
      const st = await call("set_setting", "custom_themes", list);
      if (st && typeof st === "object" && st.custom_themes) { S.settings = st; }
    } catch (e) { S.settings.custom_themes = old; throw e; }
    finally { injectThemes(); }
  }
  async function deleteCustom(id) {
    const t = customs().find((x) => x.id === id); if (!t) return;
    const active = themeId() === id;
    const ok = await ask({ title: `Delete “${t.name}”?`, text: active ? "It’s your current theme, so Veil will switch back to Tide." : "This can’t be undone.", ok: "Delete", danger: true });
    if (!ok) return;
    try {
      await saveCustoms(customs().filter((x) => x.id !== id));
      if (active) S.settings.theme = "tide";
      applyTheme(); renderThemes(); toast(`“${t.name}” deleted.`);
    } catch { /* error toast already shown */ }
  }
  function duplicateCustom(id) { openEditor(null, { copyOf: id }); }
  $("#themes").addEventListener("click", (e) => {
    const a = e.target.closest("[data-tact]"); if (!a) return;
    e.stopPropagation();
    const id = a.closest(".tcard").dataset.cid;
    if (a.dataset.tact === "edit") openEditor(id);
    else if (a.dataset.tact === "dup") duplicateCustom(id);
    else if (a.dataset.tact === "del") deleteCustom(id);
  }, true);
  $("#themes").addEventListener("click", (e) => { if (e.target.closest(".theme-add")) openEditor(null); });
  window.veilTheme = { deriveTheme, readability, fixContrast, contrast: C.ratio };   // handy for checks in DevTools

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
    const cur = S.conn.server && S.byId.get(S.conn.server.id);   // card may hold a stub {id} from an early connect
    if (cur && cur !== S.conn.server) { S.conn.server = cur; renderConn(); }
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
    } else if (st === "connecting") {          // Quick connect: backend is still measuring pings
      $("#connFlag").innerHTML = globe();
      $("#connCountry").textContent = "Finding the fastest server…";
      $("#connSub").textContent = "Measuring ping to every location";
      $("#mProto").textContent = "—";
      $("#mIp").textContent = "…";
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
    else if (st === "disconnected" || st === "error") { setConn({ state: "connecting", server: null }); call("connect_fastest").catch(() => setConn({ state: "disconnected" })); }
  });
  $("#fastestBtn").addEventListener("click", () => { const f = fastest(); if (!f) return toast("No servers yet. Add a provider in Settings → Providers.", "warning"); setConn({ state: "connecting", server: null }); call("connect_fastest").catch(() => setConn({ state: "disconnected" })); });
  $("#lastBtn").addEventListener("click", () => { const l = lastUsed(); if (!l) return toast("Nothing here yet. Connect once and it will show up.", "info"); connectTo(l.id); });

  function fastest() {     // same rule as providers.fastest: only servers that answered a ping
    const pinged = S.servers.filter((s) => s.ping_ms != null), wg = pinged.filter((s) => s.kind === "wireguard");
    return (wg.length ? wg : pinged).slice().sort(byPing)[0] || null;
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
    $("#fastestSub").textContent = f ? `${f.country || place(f) || f.name} · ${Math.round(f.ping_ms)} ms` : S.servers.length ? "Measuring ping…" : "No servers yet";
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
    $("#mvCount").textContent = mvOn ? `${mvN} server${mvN === 1 ? "" : "s"}` : "not linked";
    $("#mvStatus").textContent = mvOn ? `${S.mullvad.device ? `Linked as device “${S.mullvad.device}”.` : "Linked."} All Mullvad locations are in the list.` : "€5 a month, 45+ countries. Paste your 16-digit account number and every location appears automatically.";
    $("#mvForm .field").hidden = mvOn; $("#mvForm button[type=submit]").hidden = mvOn; $("#mvBuy").hidden = mvOn; $("#mvRemove").hidden = !mvOn;
    const hasAir = !!S.settings.airvpn_key || S.servers.some((s) => s.provider === "airvpn");
    $("#airRemove").hidden = !hasAir;
    $("#airStatus").textContent = hasAir ? (() => { const n = S.servers.filter((s) => s.provider === "airvpn").length; return `Connected · ${n} server${n === 1 ? "" : "s"}`; })() : "Paste your API key from airvpn.org → Client Area → API";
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
  /* One gesture (move or resize) at a time. It always ends: on release, on cancel, when the
     window loses focus, or on the first move with no button held — a missed pointerup used to leave
     the window glued to the old gesture. Native calls are serialised, latest rect wins. */
  let gesture = null;
  const endGesture = () => { if (gesture) gesture.end(); };
  const startGesture = (el, e, rectFor) => {
    if (e.button !== 0) return;
    e.preventDefault();
    endGesture();
    try { el.setPointerCapture(e.pointerId); } catch {}
    const sx = e.screenX, sy = e.screenY, dpr = devicePixelRatio || 1;
    let r0 = null, pending = null, busy = false, done = false;
    const flush = () => {
      if (busy || !pending || !r0) return;
      const r = rectFor(r0, (pending[0] - sx) * dpr, (pending[1] - sy) * dpr); pending = null; busy = true;
      call("win_set_rect", ...r).catch(() => {}).finally(() => { busy = false; if (!done) flush(); });
    };
    const move = (ev) => { if (!(ev.buttons & 1)) return end(); pending = [ev.screenX, ev.screenY]; flush(); };
    const end = () => {
      if (done) return; done = true; gesture = null;
      removeEventListener("pointermove", move, true); removeEventListener("pointerup", end, true);
      removeEventListener("pointercancel", end, true); removeEventListener("blur", end);
      try { el.releasePointerCapture(e.pointerId); } catch {}
    };
    gesture = { end };
    // listen on the window, not the handle: capture is best-effort (WebView2 can drop it while the window moves)
    addEventListener("pointermove", move, true); addEventListener("pointerup", end, true);
    addEventListener("pointercancel", end, true); addEventListener("blur", end);
    call("win_rect").then((r) => { if (!r) return end(); r0 = r; flush(); }).catch(end);
  };
  $$(".rz").forEach((h) => h.addEventListener("pointerdown", (e) => {
    const edge = h.dataset.edge, dpr = devicePixelRatio || 1;
    setMaxed(false);
    startGesture(h, e, (r0, dx, dy) => {
      let [x, y, w, hh] = r0;
      if (edge.includes("e")) w = r0[2] + dx;
      if (edge.includes("s")) hh = r0[3] + dy;
      if (edge.includes("w")) { w = r0[2] - dx; x = r0[0] + dx; }
      if (edge.includes("n")) { hh = r0[3] - dy; y = r0[1] + dy; }
      const minW = 360 * dpr, minH = 600 * dpr;
      if (w < minW) { if (edge.includes("w")) x -= minW - w; w = minW; }
      if (hh < minH) { if (edge.includes("n")) y -= minH - hh; hh = minH; }
      return [x, y, w, hh];
    });
  }));
  // title-bar drag: own handler (pywebview's version has no capture and can miss the release too)
  $("#tbDrag").addEventListener("pointerdown", (e) => {
    if (e.target.closest("button, a, input")) return;
    if (document.body.classList.contains("maxed")) setMaxed(false);
    startGesture($("#tbDrag"), e, (r0, dx, dy) => [r0[0] + dx, r0[1] + dy, r0[2], r0[3]]);
  });

  /* ---------------- no generic Windows/Chromium chrome ----------------
     Native <select> lists, the colour dialog, title tooltips and autofill lists look like Windows,
     not Veil. The native elements stay the source of truth (value + change/input events); only
     their popups are replaced, so the rest of the code doesn't know. */
  // popovers live in the top layer; hosted inside an open modal dialog they stay clickable above it
  const layerShow = (el, near) => {
    const host = near.closest("dialog[open]") || document.body;
    if (el.parentNode !== host) { if (el.matches(":popover-open")) el.hidePopover(); host.appendChild(el); }
    if (!el.matches(":popover-open")) el.showPopover();
  };
  const layerHide = (el) => { if (el.matches(":popover-open")) el.hidePopover(); };
  const vPop = document.createElement("div"); vPop.className = "vpop"; vPop.popover = "manual"; document.body.appendChild(vPop);
  let popFor = null, popDone = null;
  const closePop = (refocus = true) => {
    if (!popFor) return;
    const f = popFor, done = popDone; popFor = popDone = null;
    layerHide(vPop); vPop.className = "vpop"; vPop.innerHTML = ""; vPop.onclick = null;
    if (refocus) f.focus({ preventScroll: true });
    if (done) done();
  };
  const openPop = (anchor, cls, build, done) => {
    closePop(false); popFor = anchor; popDone = done;
    vPop.className = "vpop " + cls; layerShow(vPop, anchor); build(vPop);
    const r = anchor.getBoundingClientRect();
    vPop.style.minWidth = cls === "vsel" ? r.width + "px" : "";
    const w = vPop.offsetWidth, h = vPop.offsetHeight;
    let y = r.bottom + 4; if (y + h > innerHeight - 8) y = Math.max(8, r.top - h - 4);
    vPop.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + "px"; vPop.style.top = y + "px";
  };
  const selOpen = (sel) => openPop(sel, "vsel", (p) => {
    p.setAttribute("role", "listbox");
    const add = (o) => {
      const b = document.createElement("button"); b.type = "button"; b.textContent = o.textContent; b.dataset.v = o.value;
      b.setAttribute("role", "option"); b.setAttribute("aria-selected", o.selected); b.disabled = o.disabled; p.appendChild(b);
    };
    for (const c of sel.children) {
      if (c.tagName !== "OPTGROUP") { add(c); continue; }
      const g = document.createElement("div"); g.className = "vgrp"; g.textContent = c.label; p.appendChild(g); [...c.children].forEach(add);
    }
    p.onclick = (e) => {
      const b = e.target.closest("button[data-v]"); if (!b) return;
      const changed = sel.value !== b.dataset.v; sel.value = b.dataset.v; closePop();
      if (changed) sel.dispatchEvent(new Event("change", { bubbles: true }));
    };
    const cur = p.querySelector("[aria-selected=true]") || p.querySelector("button:not(:disabled)");
    if (cur) { cur.focus({ preventScroll: true }); p.scrollTop = cur.offsetTop - p.clientHeight / 2; }
  });
  const hex2hsv = (hx) => {
    const n = parseInt(hx.slice(1), 16), r = (n >> 16 & 255) / 255, g = (n >> 8 & 255) / 255, b = (n & 255) / 255;
    const mx = Math.max(r, g, b), d = mx - Math.min(r, g, b);
    let h = !d ? 0 : mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
    h *= 60; if (h < 0) h += 360;
    return [h, mx ? d / mx : 0, mx];
  };
  const hsv2hex = (h, s, v) => "#" + [5, 3, 1].map((n) => { const k = (n + h / 60) % 6; return Math.round((v - v * s * Math.max(0, Math.min(k, 4 - k, 1))) * 255).toString(16).padStart(2, "0"); }).join("");
  const clamp01 = (x) => Math.min(1, Math.max(0, x));
  const colorOpen = (inp) => openPop(inp, "vcol", (p) => {
    let [h, s, v] = hex2hsv(/^#[0-9a-f]{6}$/i.test(inp.value) ? inp.value : "#000000");
    p.innerHTML = `<div class="vsv" tabindex="0" role="slider" aria-label="Shade"><i></i></div><div class="vhue" tabindex="0" role="slider" aria-label="Hue" aria-valuemin="0" aria-valuemax="360"><i></i></div>`;
    const sv = p.querySelector(".vsv"), hue = p.querySelector(".vhue");
    const paint = () => {
      sv.style.setProperty("--h", h); sv.firstChild.style.cssText = `left:${s * 100}%;top:${(1 - v) * 100}%`;
      hue.firstChild.style.left = (h / 360) * 100 + "%"; hue.setAttribute("aria-valuenow", Math.round(h));
    };
    const emit = () => { paint(); inp.value = hsv2hex(h, s, v); inp.dispatchEvent(new Event("input", { bubbles: true })); };
    const drag = (el, fn) => el.addEventListener("pointerdown", (e) => {
      e.preventDefault(); el.focus({ preventScroll: true });
      const mv = (ev) => {
        if (!(ev.buttons & 1)) return up();
        const r = el.getBoundingClientRect(); fn(clamp01((ev.clientX - r.left) / r.width), clamp01((ev.clientY - r.top) / r.height)); emit();
      };
      const up = () => { removeEventListener("pointermove", mv, true); removeEventListener("pointerup", up, true); };
      addEventListener("pointermove", mv, true); addEventListener("pointerup", up, true); mv(e);
    });
    drag(sv, (x, y) => { s = x; v = 1 - y; }); drag(hue, (x) => { h = x * 359.9; });
    const keys = (el, fn) => el.addEventListener("keydown", (e) => {
      const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key]; if (!d) return;
      e.preventDefault(); fn(...d); emit();
    });
    keys(sv, (dx, dy) => { s = clamp01(s + dx * .02); v = clamp01(v - dy * .02); });
    keys(hue, (dx, dy) => { h = Math.min(359.9, Math.max(0, h + (dx || -dy) * 3)); });
    paint(); requestAnimationFrame(() => sv.focus({ preventScroll: true }));
  }, () => inp.dispatchEvent(new Event("change", { bubbles: true })));
  document.addEventListener("pointerdown", (e) => { if (popFor && !vPop.contains(e.target) && e.target !== popFor) closePop(false); }, true);
  document.addEventListener("mousedown", (e) => {
    const sel = e.target.closest?.("select"); if (!sel || e.button !== 0) return;
    e.preventDefault();                                   // stops the native list
    if (popFor === sel) closePop(); else { sel.focus({ preventScroll: true }); selOpen(sel); }
  }, true);
  document.addEventListener("click", (e) => {
    const c = e.target.closest?.("input[type=color]"); if (!c) return;
    e.preventDefault();                                   // stops the native colour dialog
    if (popFor === c) closePop(); else colorOpen(c);
  }, true);
  document.addEventListener("keydown", (e) => {
    if (popFor) {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closePop(); return; }
      if (e.key === "Tab") { closePop(false); return; }
      if (vPop.classList.contains("vsel") && /^Arrow(Up|Down)$|^Home$|^End$/.test(e.key)) {
        e.preventDefault();
        const bs = $$("button:not(:disabled)", vPop), i = bs.indexOf(document.activeElement);
        const n = e.key === "Home" ? 0 : e.key === "End" ? bs.length - 1 : Math.min(bs.length - 1, Math.max(0, i + (e.key === "ArrowDown" ? 1 : -1)));
        bs[n]?.focus(); bs[n]?.scrollIntoView({ block: "nearest" });
      }
      return;
    }
    const sel = e.target.closest?.("select");
    if (sel && (e.key === " " || e.key === "Enter" || e.key === "F4" || (e.altKey && /^Arrow(Up|Down)$/.test(e.key)))) { e.preventDefault(); selOpen(sel); }
  }, true);
  addEventListener("resize", () => closePop(false));
  addEventListener("scroll", (e) => { if (popFor && !vPop.contains(e.target)) closePop(false); }, true);
  addEventListener("blur", () => closePop(false));

  // tooltips: title="" becomes data-tip (so Windows never shows its own) and gets a themed bubble
  const vTip = document.createElement("div"); vTip.className = "vtip"; vTip.popover = "manual"; vTip.setAttribute("role", "tooltip"); document.body.appendChild(vTip);
  let vTipT = 0, vTipFor = null;
  const hideTip = () => { clearTimeout(vTipT); vTipFor = null; layerHide(vTip); };
  document.addEventListener("pointerover", (e) => {
    const el = e.target.closest?.("[title], [data-tip]");
    if (el && el.hasAttribute("title")) { const t = el.getAttribute("title"); el.removeAttribute("title"); if (t) el.dataset.tip = t; }
    if (el === vTipFor) return;
    hideTip(); if (!el || !el.dataset.tip || e.pointerType === "touch") return;
    vTipFor = el;
    vTipT = setTimeout(() => {
      if (vTipFor !== el || !el.isConnected) return;
      vTip.textContent = el.dataset.tip; layerShow(vTip, el);
      const r = el.getBoundingClientRect(), w = vTip.offsetWidth, h = vTip.offsetHeight;
      let y = r.bottom + 6; if (y + h > innerHeight - 6) y = r.top - h - 6;
      vTip.style.left = Math.max(6, Math.min(r.left + r.width / 2 - w / 2, innerWidth - w - 6)) + "px"; vTip.style.top = Math.max(6, y) + "px";
    }, 450);
  }, true);
  document.addEventListener("pointerout", (e) => { if (!e.relatedTarget) hideTip(); });
  document.addEventListener("pointerdown", hideTip, true); document.addEventListener("keydown", hideTip, true); addEventListener("blur", hideTip);

  // no browser autofill lists or spell-check squiggles
  $$("input:not([type=checkbox]):not([type=range]):not([type=color])").forEach((i) => { i.autocomplete = "off"; i.spellcheck = false; });
  // themed slider: the filled part of the track follows the value
  const rangeFill = (r) => r.style.setProperty("--fill", ((r.value - r.min) / (r.max - r.min)) * 100 + "%");
  $$("input[type=range]").forEach((r) => { rangeFill(r); r.addEventListener("input", () => rangeFill(r)); });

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
  // ---- update screen: covers the whole window from Update until Veil closes for the installer ----
  const UPD = { t0: 0, lastT: 0, lastB: 0, rate: 0 };
  const fmtMB = (b) => (b / 1048576).toFixed(1);
  function updStage(stage) {
    const d = $("#updDlg"), order = ["download", "install", "restart"], k = order.indexOf(stage);
    d.dataset.stage = stage;
    $("#updTitle").textContent = stage === "error" ? "Update didn’t finish" : "Updating Veil";
    $$("#updSteps li").forEach((li, i) => { li.className = k < 0 ? (i === 0 ? "on" : "") : i < k ? "done" : i === k ? "on" : ""; });
    $("#updCancel").hidden = stage !== "download";
    $("#updRetry").hidden = stage !== "error";
    if (stage === "error") { $("#updCancel").hidden = false; $("#updCancel").textContent = "Close"; } else $("#updCancel").textContent = "Cancel";
  }
  function openUpdScreen() {
    const d = $("#updDlg"), u = S.update || {};
    $("#updVer").textContent = u.version ? `${S.version || ""} → ${u.version}`.replace(/^ → /, "Version ") : "";
    $("#updPct").textContent = "0%"; $("#updFill").style.width = "0%"; $("#updBarEl").setAttribute("aria-valuenow", 0);
    $("#updLine").textContent = "Starting download…";
    $("#updNote").textContent = S.conn.state === "connected" ? "Your VPN turns off for a few seconds while Veil restarts." : "";
    Object.assign(UPD, { t0: performance.now(), lastT: performance.now(), lastB: 0, rate: 0 });
    updStage("download");
    if (!d.open) d.showModal();
    $("#updCancel").focus();
  }
  function onUpdProgress(p) {
    const d = $("#updDlg");
    if (!d.open && p.stage !== "cancelled") openUpdScreen();
    if (p.stage === "cancelled") { closeDlg(d); resetUpdButtons(); return; }
    if (p.error || p.stage === "error") {
      updStage("error"); $("#updPct").textContent = "!";
      $("#updLine").textContent = "The download stopped. Check your internet and try again.";
      resetUpdButtons(); return;
    }
    if (p.stage === "install") {
      updStage("install"); $("#updPct").textContent = "100%"; $("#updFill").style.width = "100%";
      $("#updLine").textContent = "Installing… Veil closes and opens again by itself.";
      setTimeout(() => { if (d.open && d.dataset.stage === "install") { updStage("restart"); $("#updLine").textContent = "Reopening Veil…"; } }, 2500);
      return;
    }
    const f = Math.max(0, Math.min(1, p.progress || 0)), pc = Math.floor(f * 100), now = performance.now();
    $("#updPct").textContent = pc + "%"; $("#updFill").style.width = (f * 100).toFixed(1) + "%"; $("#updBarEl").setAttribute("aria-valuenow", pc);
    if (p.total) {
      const dt = (now - UPD.lastT) / 1000;
      if (dt >= .4) { const r = (p.done - UPD.lastB) / dt; UPD.rate = UPD.rate ? UPD.rate * .6 + r * .4 : r; UPD.lastT = now; UPD.lastB = p.done; }
      const left = UPD.rate > 0 ? Math.ceil((p.total - p.done) / UPD.rate) : null;
      $("#updLine").textContent = [`${fmtMB(p.done)} of ${fmtMB(p.total)} MB`, UPD.rate > 0 && `${fmtMB(UPD.rate)} MB/s`,
        left != null && (left < 60 ? `about ${Math.max(1, left)} s left` : `about ${Math.ceil(left / 60)} min left`)].filter(Boolean).join(" · ");
    } else $("#updLine").textContent = "Downloading…";
    $("#updateText").textContent = `Downloading update… ${pc}%`; $("#updStatus").textContent = `Downloading… ${pc}%`;
  }
  function resetUpdButtons() { $("#updateNow").disabled = false; $("#installUpdBtn").disabled = false; }
  $("#updCancel").addEventListener("click", () => {
    const d = $("#updDlg");
    if (d.dataset.stage === "download") { $("#updLine").textContent = "Cancelling…"; call("cancel_update").catch(() => {}); }
    else { closeDlg(d); resetUpdButtons(); }
  });
  $("#updRetry").addEventListener("click", () => doUpdate());
  $("#updDlg").addEventListener("cancel", (e) => { e.preventDefault(); if ($("#updDlg").dataset.stage !== "install" && $("#updDlg").dataset.stage !== "restart") $("#updCancel").click(); });
  const doUpdate = () => {
    $("#updateNow").disabled = true; $("#installUpdBtn").disabled = true;
    $("#updateBar").hidden = true;
    openUpdScreen();
    call("install_update").catch(() => onUpdProgress({ stage: "error" }));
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
    el.textContent = on ? ["Through VPN", s && (place(s) || s.name)].filter(Boolean).join(" · ") : "Without VPN";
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
        onUpdProgress(p || {});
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
    const settings = { kill_switch: true, allow_lan: true, auto_connect: "off", start_with_windows: false, close_to_tray: true, theme: "tide", dns: "vpn", custom_dns: "", mtu: 1420, block_ads: true, block_malware: false, free_enabled: true, airvpn_key: "", custom_themes: [] };
    if (location.hash.includes("customs")) settings.custom_themes = [
      { id: "custom-sunset", name: "Sunset", mode: "dark", bg: "#1a1020", surface: "#241830", text: "#fff4e8", accent: "#ff7a45", accent2: "#6ad1ff", font: "rounded", radius: 12, glow: true, scanlines: false },
      { id: "custom-paper", name: "Paper", mode: "light", bg: "#f4f1ea", surface: "#fffdf8", text: "#22201c", accent: "#2b6e5a", accent2: "#9a4a2a", font: "serif", radius: 6, glow: false, scanlines: false }];
    let recents = ["s5", "s1", "s12"], state = { state: "disconnected" }, timer = null, rx = 0, tx = 0;
    const realLoc = { ip: "93.184.12.77", country_code: "ua", city: "Kyiv" };
    const loc = { current: realLoc, home: realLoc, vpn: false };
    const now = Date.now() / 1000;
    let hist = [
      { ts: now - 3600 * 5, ping: 36.2, jitter: 2.8, down: 231.4, up: 52.9, vpn: true, server: "Frankfurt, Germany" },
      { ts: now - 86400, ping: 13.8, jitter: 1.4, down: 418.1, up: 97.5, vpn: false, server: "" },
      { ts: now - 86400 * 2.3, ping: 118.0, jitter: 9.6, down: 61.7, up: 18.2, vpn: true, server: "New York, United States" },
    ];
    let spCancel = false, fastSpeed = false; let updCancel = false;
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
      win_rect: async () => [100, 100, 1280, 780],
      win_set_rect: async (...r) => { (window.__winRects = window.__winRects || []).push(r); },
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
      set_setting: async (k, v) => {
        if (k === "theme" && String(v).startsWith("custom-") && !settings.custom_themes.some((t) => t.id === v)) v = "tide";
        settings[k] = v;
        if (k === "custom_themes" && String(settings.theme).startsWith("custom-") && !v.some((t) => t.id === settings.theme)) settings.theme = "tide";
        return { ...settings };
      },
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
      install_update: async () => {
        updCancel = false;
        (async () => {
          const total = 33.9 * 1048576;
          for (let i = 1; i <= 60; i++) { if (updCancel) { emit("update_progress", { stage: "cancelled" }); return; } await wait(70 + (i % 7) * 15); window.veil.on("update_progress", { stage: "download", progress: i / 60, done: total * i / 60, total }); }
          window.veil.on("update_progress", { stage: "install" });
        })();
        return true;
      },
      cancel_update: async () => { updCancel = true; },
      open_logs: async () => { emit("toast", { text: "Logs open in Explorer in the real app.", level: "info" }); },
    };
    const h = location.hash;
    if (h.includes("upd")) setTimeout(() => { showUpdate({ version: "1.9.0", notes: "" }); if (h.includes("updating")) doUpdate(); }, 150);
    if (h.includes("connected")) setTimeout(() => doConnect(h.includes("-us") ? "s4" : "s0", true), 50);
    if (h.includes("connecting")) setTimeout(() => { const s = servers[4]; state = { state: "connecting", server: s }; emit("state", state); }, 50);
    const th = h.match(/theme-([\w-]+)/); if (th) settings.theme = th[1];
    if (h.includes("editor")) setTimeout(() => { go("settings"); $("#themes").scrollIntoView({ block: "center" }); setTimeout(() => openEditor(h.includes("editor-edit") ? "custom-sunset" : null), 60); }, 120);
    if (h.includes("speed")) setTimeout(() => { go("speed"); if (h.includes("speedrun")) { fastSpeed = true; mock.speedtest_start(); } }, 120);
    if (h.includes("settings")) setTimeout(() => go("settings"), 50);
    if (h.includes("themes")) setTimeout(() => { go("settings"); $("#themes").scrollIntoView({ block: "center" }); }, 80);
    if (h.includes("locations")) setTimeout(() => { go("locations"); S.open.add("de"); renderLocations(); }, 80);
    return mock;
  }
})();
