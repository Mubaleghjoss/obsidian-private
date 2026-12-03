/* Papan canvas ala Excalidraw untuk Kanban, Todo, dan Note.
   Berkas disimpan sebagai .canvas (JSON Canvas 1.0, jsoncanvas.org) di
   Vault/10-Canvas sehingga bisa dibuka apa adanya oleh Obsidian Canvas.
   Tanpa pustaka eksternal; semua data lewat /api/canvas* pada localhost. */
"use strict";

(() => {
  const Q = (s) => document.querySelector(s);
  const say = (m, k, t) => (window.flash ? window.flash(m, k, t) : void 0);
  const esc = (s) => String(s == null ? "" : s)
    .replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  /* Warna preset JSON Canvas 1.0: "1".."6" (sisanya hex bebas). */
  const PRESET = { 1: "#ef4444", 2: "#fb923c", 3: "#fbbf24", 4: "#34d399", 5: "#22d3ee", 6: "#a78bfa" };
  const CARD_RE = /^\s*[-*]\s*\[([ xX])\]\s*(.*)$/;
  const URL_RE = /^https?:\/\/[^\s<>"']{1,500}$/i;
  function youtubeEmbed(url) {
    try {
      const u = new URL(url), h = u.hostname.replace(/^www\./, "").toLowerCase();
      let id = "";
      if (h === "youtu.be") id = u.pathname.split("/")[1] || "";
      else if (["youtube.com", "m.youtube.com", "music.youtube.com"].includes(h)) {
        if (u.pathname === "/watch") id = u.searchParams.get("v") || "";
        else if (/^\/(embed|shorts)\//.test(u.pathname)) id = u.pathname.split("/")[2] || "";
      }
      return /^[\w-]{6,20}$/.test(id) ? `https://www.youtube-nocookie.com/embed/${id}` : "";
    } catch (_) { return ""; }
  }
  function openLink(url) {
    const yt = youtubeEmbedUrl(url), box = Q("#cbEmbed"), frame = Q("#cbEmbedFrame");
    if (yt && box && frame) { frame.src = yt; box.hidden = false; }
    else window.open(url, "_blank", "noopener,noreferrer");
  }

  const S = {                                   // seluruh keadaan papan
    file: "", nodes: [], edges: [], k: 1, x: 40, y: 40,
    sel: null, dirty: false, drag: null, link: null, edit: null, boards: []
  };
  let cv, ctx, DPR = 1, ta, embed;

  const col = (v, fb) => (v == null || v === "" ? fb : (PRESET[v] || (/^#[0-9a-fA-F]{6}$/.test(v) ? v : fb)));
  const byId = (id) => S.nodes.find(n => n.id === id);
  const nid = (p) => { let i = 1; while (byId(p + i)) i++; return p + i; };
  const eid = () => { let i = 1; while (S.edges.some(e => e.id === "e" + i)) i++; return "e" + i; };
  const w2s = (wx, wy) => [wx * S.k + S.x, wy * S.k + S.y];
  const s2w = (sx, sy) => [(sx - S.x) / S.k, (sy - S.y) / S.k];

  function mouse(ev) {
    const b = cv.getBoundingClientRect();
    return [ev.clientX - b.left, ev.clientY - b.top];
  }
  function markDirty(on = true) {
    S.dirty = on;
    Q("#cbDirty").textContent = on ? "• belum disimpan" : "tersimpan";
    Q("#cbDirty").className = on ? "cb-dirty on" : "cb-dirty";
  }

  /* ------------------------------------------------------------- menggambar */
  function resize() {
    DPR = Math.min(2, window.devicePixelRatio || 1);
    const b = cv.getBoundingClientRect();
    cv.width = Math.max(1, Math.round(b.width * DPR));
    cv.height = Math.max(1, Math.round(b.height * DPR));
    draw();
  }

  function wrap(text, maxw) {
    const out = [];
    for (const para of String(text || "").split("\n")) {
      if (!para) { out.push(""); continue; }
      let line = "";
      for (const word of para.split(/\s+/)) {
        const t = line ? line + " " + word : word;
        if (ctx.measureText(t).width > maxw && line) { out.push(line); line = word; }
        else line = t;
      }
      out.push(line);
    }
    return out;
  }

  function roundRect(x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  const CSSVAR = (n, fb) => {
    const v = getComputedStyle(document.documentElement).getPropertyValue(n).trim();
    return v || fb;
  };

  function draw() {
    if (!ctx) return;
    const bg = CSSVAR("--bg", "#0b0f17"), bg2 = CSSVAR("--bg2", "#111726");
    const line = CSSVAR("--line", "#1e2a41"), txt = CSSVAR("--txt", "#e6edf7");
    const dim = CSSVAR("--dim", "#a9bdd9"), acc = CSSVAR("--acc", "#5eead4");
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
    const W = cv.width / DPR, H = cv.height / DPR;
    ctx.fillStyle = bg; ctx.fillRect(0, 0, W, H);

    /* titik grid, hanya bila zoom cukup besar */
    if (S.k > .45) {
      const step = 40 * S.k, ox = S.x % step, oy = S.y % step;
      ctx.fillStyle = line;
      for (let gx = ox; gx < W; gx += step)
        for (let gy = oy; gy < H; gy += step) ctx.fillRect(gx, gy, 1, 1);
    }

    const groups = S.nodes.filter(n => n.type === "group");
    const items = S.nodes.filter(n => n.type !== "group");

    for (const g of groups) {
      const [sx, sy] = w2s(g.x, g.y), w = g.width * S.k, h = g.height * S.k;
      const c = col(g.color, dim);
      ctx.fillStyle = c + "14"; roundRect(sx, sy, w, h, 12 * S.k); ctx.fill();
      ctx.strokeStyle = S.sel === g.id ? acc : c; ctx.lineWidth = S.sel === g.id ? 2 : 1.2;
      ctx.setLineDash(S.sel === g.id ? [] : [6, 4]); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle = c; ctx.font = `600 ${Math.max(10, 13 * S.k)}px system-ui, Segoe UI, sans-serif`;
      ctx.fillText(g.label || "", sx + 10 * S.k, sy - 6 * S.k);
    }

    for (const e of S.edges) {
      const a = byId(e.fromNode), b = byId(e.toNode);
      if (!a || !b) continue;
      const [ax, ay] = w2s(a.x + a.width / 2, a.y + a.height / 2);
      const [bx, by] = w2s(b.x + b.width / 2, b.y + b.height / 2);
      ctx.strokeStyle = col(e.color, dim); ctx.lineWidth = 1.6;
      ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(bx, by); ctx.stroke();
      const ang = Math.atan2(by - ay, bx - ax), L = 9;
      ctx.beginPath(); ctx.moveTo(bx, by);
      ctx.lineTo(bx - L * Math.cos(ang - .4), by - L * Math.sin(ang - .4));
      ctx.lineTo(bx - L * Math.cos(ang + .4), by - L * Math.sin(ang + .4));
      ctx.closePath(); ctx.fillStyle = col(e.color, dim); ctx.fill();
      if (e.label) {
        ctx.fillStyle = dim; ctx.font = `${Math.max(9, 11 * S.k)}px system-ui, sans-serif`;
        ctx.fillText(e.label, (ax + bx) / 2 + 4, (ay + by) / 2 - 4);
      }
    }

    for (const n of items) {
      const [sx, sy] = w2s(n.x, n.y), w = n.width * S.k, h = n.height * S.k;
      const on = S.sel === n.id;
      ctx.fillStyle = bg2; roundRect(sx, sy, w, h, 9 * S.k); ctx.fill();
      const c = col(n.color, n.type === "file" ? "#60a5fa" : n.type === "link" ? "#22d3ee" : line);
      ctx.strokeStyle = on ? acc : c; ctx.lineWidth = on ? 2 : 1.2; ctx.stroke();
      ctx.fillStyle = c; roundRect(sx, sy, 4 * S.k, h, 3 * S.k); ctx.fill();   // pita warna

      ctx.save(); roundRect(sx, sy, w, h, 9 * S.k); ctx.clip();
      const fs = Math.max(8, 12.5 * S.k), pad = 9 * S.k;
      ctx.font = `${fs}px system-ui, Segoe UI, sans-serif`;
      let body = n.type === "text" ? n.text
        : n.type === "file" ? (n.file || "").split("/").pop().replace(/\.md$/, "")
          : n.url || "";
      let done = false;
      if (n.type === "text") {
        const m = CARD_RE.exec((body || "").split("\n")[0] || "");
        if (m) { done = m[1].toLowerCase() === "x"; body = body.replace(CARD_RE, (done ? "☑ " : "☐ ") + "$2"); }
      }
      if (n.type === "file") {
        ctx.fillStyle = dim; ctx.font = `${Math.max(7, 9.5 * S.k)}px system-ui, sans-serif`;
        ctx.fillText("▦ " + (n.file || "").split("/")[0], sx + pad + 4 * S.k, sy + pad + 8 * S.k);
        ctx.font = `${fs}px system-ui, Segoe UI, sans-serif`;
      }
      if (n.type === "link") {
        ctx.fillStyle = dim; ctx.font = `${Math.max(7, 9.5 * S.k)}px system-ui, sans-serif`;
        ctx.fillText("↗ tautan", sx + pad + 4 * S.k, sy + pad + 8 * S.k);
        ctx.font = `${fs}px system-ui, Segoe UI, sans-serif`;
      }
      ctx.fillStyle = done ? dim : txt;
      const top = sy + pad + (n.type === "text" ? fs : 20 * S.k);
      const lines = wrap(body, w - pad * 2 - 6 * S.k);
      lines.slice(0, Math.max(1, Math.floor((h - pad * 1.5) / (fs * 1.35)))).forEach((L, i) => {
        const ty = top + i * fs * 1.35;
        ctx.fillText(L, sx + pad + 4 * S.k, ty);
        if (done && i === 0) {
          const tw = ctx.measureText(L).width;
          ctx.fillRect(sx + pad + 4 * S.k, ty - fs * .32, tw, Math.max(1, S.k));
        }
      });
      ctx.restore();

      if (on) {                                        // pegangan ubah ukuran
        ctx.fillStyle = acc;
        ctx.fillRect(sx + w - 11, sy + h - 11, 9, 9);
      }
    }

    if (S.link) {
      const a = byId(S.link.from);
      if (a) {
        const [ax, ay] = w2s(a.x + a.width / 2, a.y + a.height / 2);
        ctx.strokeStyle = acc; ctx.setLineDash([5, 4]); ctx.lineWidth = 1.6;
        ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(S.link.mx, S.link.my); ctx.stroke();
        ctx.setLineDash([]);
      }
    }
    Q("#cbZoom").textContent = Math.round(S.k * 100) + "%";
    syncEmbed();
  }

  /* ------------------------------------------------------------- hit & pilih */
  function hit(sx, sy) {
    const [wx, wy] = s2w(sx, sy);
    const items = S.nodes.filter(n => n.type !== "group");
    for (let i = items.length - 1; i >= 0; i--) {
      const n = items[i];
      if (wx >= n.x && wx <= n.x + n.width && wy >= n.y && wy <= n.y + n.height) return n;
    }
    const groups = S.nodes.filter(n => n.type === "group");
    for (let i = groups.length - 1; i >= 0; i--) {
      const g = groups[i];
      const [gx, gy] = w2s(g.x, g.y), gw = g.width * S.k, gh = g.height * S.k;
      const nearEdge = Math.abs(sx - gx) < 10 || Math.abs(sx - (gx + gw)) < 10 ||
        Math.abs(sy - gy) < 14 || Math.abs(sy - (gy + gh)) < 10;
      if (sx >= gx - 8 && sx <= gx + gw + 8 && sy >= gy - 18 && sy <= gy + gh + 8 && nearEdge) return g;
    }
    return null;
  }
  const onHandle = (n, sx, sy) => {
    if (!n || S.sel !== n.id) return false;
    const [x, y] = w2s(n.x, n.y);
    return sx > x + n.width * S.k - 14 && sx < x + n.width * S.k + 4 &&
      sy > y + n.height * S.k - 14 && sy < y + n.height * S.k + 4;
  };

  function youtubeEmbedUrl(u) {
    let url;
    try { url = new URL(String(u || "")); } catch (_) { return ""; }
    if (!/^https?:$/.test(url.protocol)) return "";
    const host = url.hostname.replace(/^www\./, "").toLowerCase();
    let id = "";
    if (host === "youtu.be") id = url.pathname.split("/").filter(Boolean)[0] || "";
    else if (host.endsWith("youtube.com")) {
      if (url.pathname.startsWith("/embed/")) id = url.pathname.split("/")[2] || "";
      else if (url.pathname.startsWith("/shorts/")) id = url.pathname.split("/")[2] || "";
      else id = url.searchParams.get("v") || "";
    }
    id = (id || "").replace(/[^A-Za-z0-9_-]/g, "").slice(0, 32);
    if (!id) return "";
    return "https://www.youtube-nocookie.com/embed/" + id;
  }
  function syncEmbed() {
    if (!embed) return;
    const n = byId(S.sel);
    const src = n && n.type === "link" ? youtubeEmbedUrl(n.url) : "";
    if (!src) { embed.hidden = true; const f = Q("#cbEmbedFrame"); if (f) f.src = "about:blank"; return; }
    const [sx, sy] = w2s(n.x, n.y), w = n.width * S.k, h = n.height * S.k;
    Object.assign(embed.style, { left: sx + "px", top: sy + "px", width: w + "px", height: h + "px" });
    const frame = Q("#cbEmbedFrame");
    if (frame && frame.src !== src) frame.src = src;
    embed.dataset.src = src;
    embed.hidden = false;
  }

  /* --------------------------------------------------------------- interaksi */
  function bind() {
    cv.addEventListener("mousedown", ev => {
      const [sx, sy] = mouse(ev), n = hit(sx, sy);
      commitEdit();
      if (embed && ev.target === embed) return;
      if (n && ev.shiftKey && n.type !== "group") { S.link = { from: n.id, mx: sx, my: sy }; draw(); return; }
      S.sel = n ? n.id : null;
      if (n && onHandle(n, sx, sy)) S.drag = { mode: "size", id: n.id, sx, sy, w: n.width, h: n.height };
      else if (n) S.drag = { mode: "move", id: n.id, sx, sy, ox: n.x, oy: n.y, kids: n.type === "group" ? inside(n).map(c => ({ id: c.id, x: c.x, y: c.y })) : [] };
      else S.drag = { mode: "pan", sx, sy, ox: S.x, oy: S.y };
      draw();
    });
    window.addEventListener("mousemove", ev => {
      if (!S.drag && !S.link) return;
      const [sx, sy] = mouse(ev);
      if (S.link) { S.link.mx = sx; S.link.my = sy; draw(); return; }
      const dx = (sx - S.drag.sx) / S.k, dy = (sy - S.drag.sy) / S.k;
      if (S.drag.mode === "pan") { S.x = S.drag.ox + (sx - S.drag.sx); S.y = S.drag.oy + (sy - S.drag.sy); }
      else if (S.drag.mode === "move") {
        const n = byId(S.drag.id); if (!n) return;
        n.x = Math.round(S.drag.ox + dx); n.y = Math.round(S.drag.oy + dy);
        S.drag.kids.forEach(k => { const c = byId(k.id); if (c) { c.x = Math.round(k.x + dx); c.y = Math.round(k.y + dy); } });
        markDirty();
      } else {
        const n = byId(S.drag.id); if (!n) return;
        n.width = Math.max(80, Math.round(S.drag.w + dx));
        n.height = Math.max(50, Math.round(S.drag.h + dy));
        markDirty();
      }
      draw();
    });
    window.addEventListener("mouseup", ev => {
      if (S.link) {
        const t = hit(...mouse(ev));
        if (t && t.id !== S.link.from && t.type !== "group") {
          S.edges.push({ id: eid(), fromNode: S.link.from, toNode: t.id, toEnd: "arrow" });
          markDirty(); say("Panah dibuat", "ok", 1800);
        }
        S.link = null;
      }
      S.drag = null; draw();
    });
    cv.addEventListener("wheel", ev => {
      ev.preventDefault();
      const [sx, sy] = mouse(ev), [wx, wy] = s2w(sx, sy);
      S.k = Math.min(3, Math.max(.15, S.k * (ev.deltaY < 0 ? 1.12 : 1 / 1.12)));
      S.x = sx - wx * S.k; S.y = sy - wy * S.k; draw();
    }, { passive: false });
    cv.addEventListener("dblclick", ev => {
      const n = hit(...mouse(ev));
      if (!n) return;
      if (n.type === "text" || n.type === "group") startEdit(n);
      else if (n.type === "file" && window.openNote) { Q("#canvasModal").hidden = true; window.openNote(n.file); }
      else if (n.type === "link") openLink(n.url);
    });
    window.addEventListener("keydown", ev => {
      if (Q("#canvasModal").hidden) return;
      if (S.edit) return;
      const tag = (ev.target.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select") return;
      if ((ev.key === "Delete" || ev.key === "Backspace") && S.sel) { ev.preventDefault(); delSel(); }
      else if (ev.key === " " && S.sel) { ev.preventDefault(); toggleSel(); }
      else if (ev.key.toLowerCase() === "s" && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); save(); }
      else if (ev.key === "Escape") { Q("#cbClose").click(); }
      else if (ev.key.toLowerCase() === "f") fit();
    });
    window.addEventListener("resize", () => { if (!Q("#canvasModal").hidden) resize(); });
  }

  const inside = (g) => S.nodes.filter(n => n.type !== "group" &&
    n.x >= g.x && n.x < g.x + g.width && n.y >= g.y && n.y < g.y + g.height);

  function startEdit(n) {
    const [sx, sy] = w2s(n.x, n.y);
    S.edit = n.id;
    ta.value = n.type === "group" ? (n.label || "") : (n.text || "");
    Object.assign(ta.style, {
      display: "block", left: sx + "px", top: sy + "px",
      width: Math.max(120, n.width * S.k) + "px",
      height: (n.type === "group" ? 34 : Math.max(48, n.height * S.k)) + "px",
      fontSize: Math.max(11, 12.5 * S.k) + "px"
    });
    ta.focus(); ta.select();
  }
  function commitEdit() {
    if (!S.edit) return;
    const n = byId(S.edit);
    if (n) {
      const v = ta.value;
      if (n.type === "group") n.label = v.trim().slice(0, 200);
      else {
        const text = v.slice(0, 20000).trim();
        // URL tunggal menjadi node link JSON Canvas, sehingga dapat diklik/embed.
        if (URL_RE.test(text)) { n.type = "link"; n.url = text; delete n.text; n.height = Math.max(80, n.height); }
        else n.text = text;
      }
      markDirty();
    }
    S.edit = null; ta.style.display = "none"; draw();
  }

  function delSel() {
    const n = byId(S.sel); if (!n) return;
    S.nodes = S.nodes.filter(x => x.id !== n.id);
    S.edges = S.edges.filter(e => e.fromNode !== n.id && e.toNode !== n.id);
    S.sel = null; markDirty(); draw();
    say("Node dihapus (belum disimpan)", "", 2200);
  }
  function toggleSel() {
    const n = byId(S.sel);
    if (!n || n.type !== "text") return;
    const first = (n.text || "").split("\n")[0] || "";
    const m = CARD_RE.exec(first);
    if (m) n.text = n.text.replace(CARD_RE, `- [${m[1].toLowerCase() === "x" ? " " : "x"}] $2`);
    else n.text = "- [ ] " + n.text;
    n.color = CARD_RE.exec(n.text)[1].toLowerCase() === "x" ? "4" : undefined;
    markDirty(); draw();
  }

  function freeSpot() {
    const [wx, wy] = s2w(cv.getBoundingClientRect().width / 2, 120);
    let x = Math.round(wx), y = Math.round(wy);
    while (S.nodes.some(n => n.x === x && n.y === y)) { x += 24; y += 24; }
    return [x, y];
  }
  function addNode(type) {
    const [x, y] = freeSpot();
    const n = { id: nid(type === "group" ? "g" : "n"), type, x, y, width: type === "group" ? 420 : 260, height: type === "group" ? 260 : 100 };
    if (type === "text") n.text = "Tulis teks bebas atau tempel URL di sini…";
    if (type === "group") n.label = "Kolom baru";
    if (type === "link") {
      const u = prompt("URL (http/https):", "https://");
      if (!u) return; n.url = u.trim(); n.height = youtubeEmbedUrl(n.url) ? 180 : 90; n.width = youtubeEmbedUrl(n.url) ? 320 : 260;
    }
    S.nodes.push(n); S.sel = n.id; markDirty(); draw();
    if (type === "text" || type === "group") startEdit(n);
  }

  function fit() {
    const items = S.nodes;
    const b = cv.getBoundingClientRect();
    if (!items.length) { S.k = 1; S.x = 40; S.y = 40; return draw(); }
    const x0 = Math.min(...items.map(n => n.x)), y0 = Math.min(...items.map(n => n.y));
    const x1 = Math.max(...items.map(n => n.x + n.width)), y1 = Math.max(...items.map(n => n.y + n.height));
    const pad = 60;
    S.k = Math.min(2, Math.max(.15, Math.min((b.width - pad) / (x1 - x0 || 1), (b.height - pad) / (y1 - y0 || 1))));
    S.x = (b.width - (x1 - x0) * S.k) / 2 - x0 * S.k;
    S.y = (b.height - (y1 - y0) * S.k) / 2 - y0 * S.k;
    draw();
  }

  /* ------------------------------------------------------------------- data */
  const jget = (u) => window.apiFetch ? window.apiFetch(u) : fetch(u).then(r => { if (!r.ok) throw Error(`HTTP ${r.status}`); return r.json(); });
  const jpost = (u, b) => window.apiFetch ? window.apiFetch(u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b || {}) }) : fetch(u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b || {}) }).then(r => r.json());

  async function listBoards(pick) {
    const r = await jget("/api/canvas/list");
    S.boards = r.boards || [];
    const sel = Q("#cbFile");
    const names = S.boards.map(b => b.file);
    if (!names.length) names.push(r.default);
    sel.innerHTML = names.map(f => `<option value="${esc(f)}">${esc(f)}</option>`).join("");
    S.file = pick && names.includes(pick) ? pick : names[0];
    sel.value = S.file;
  }
  async function load(file) {
    const r = await jget("/api/canvas?file=" + encodeURIComponent(file || S.file));
    S.file = r.file; S.nodes = r.nodes || []; S.edges = r.edges || []; S.sel = null;
    markDirty(false); fit();
    Q("#cbInfo").textContent = `${S.nodes.length} node · ${S.edges.length} panah`;
  }
  async function save() {
    const r = await jpost("/api/canvas", { file: S.file, nodes: S.nodes, edges: S.edges });
    if (r.error) return say("Papan gagal disimpan: " + r.error, "err", 6000);
    markDirty(false);
    Q("#cbInfo").textContent = `${r.nodes} node · ${r.edges} panah`;
    say(`Papan disimpan: Vault/10-Canvas/${r.file}`, "ok", 3000);
  }
  async function build() {
    const inc = [...document.querySelectorAll("[data-cb-inc]")].filter(c => c.checked).map(c => c.dataset.cbInc);
    if (!inc.length) return say("Pilih minimal satu sumber (Kanban/Todo/Note).", "err", 4000);
    if (S.dirty && !confirm("Papan punya perubahan belum disimpan. Susun ulang dan tindih papan ini?")) return;
    const r = await jpost("/api/canvas/build", { file: S.file, include: inc });
    if (r.error) return say("Gagal menyusun papan: " + r.error, "err", 6000);
    await listBoards(r.file); await load(r.file);
    say(`Papan tersusun: ${r.counts.kanban} kartu Kanban, ${r.counts.tasks} todo, ${r.counts.notes} note`, "ok", 4500);
  }
  async function toKanban() {
    if (!confirm("Tulis balik grup + kartu papan ini ke Kanban Markdown? Isi board Markdown akan diganti sesuai papan.")) return;
    const r = await jpost("/api/canvas/to-kanban", { nodes: S.nodes, edges: S.edges });
    if (r.error) return say("Gagal menulis Kanban: " + r.error, "err", 6000);
    say("Kanban Markdown diperbarui dari papan", "ok", 3500);
    if (window.kanbanLoad) { try { await window.kanbanLoad(); } catch (_) { } }
  }

  /* ------------------------------------------------------------------ tombol */
  function init() {
    cv = Q("#cbCanvas"); if (!cv) return;
    ctx = cv.getContext("2d");
    ta = Q("#cbEdit");
    embed = Q("#cbEmbed");
    bind();
    ta.addEventListener("blur", commitEdit);
    ta.addEventListener("keydown", ev => {
      if (ev.key === "Escape") { ev.preventDefault(); commitEdit(); }
      if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); commitEdit(); }
    });
    Q("#canvasBtn").addEventListener("click", async () => {
      Q("#canvasModal").hidden = false;
      try { await listBoards(S.file); await load(S.file); resize(); }
      catch (e) { say("Gagal memuat papan: " + e.message, "err", 6000); }
    });
    Q("#cbClose").addEventListener("click", () => {
      if (S.dirty && !confirm("Ada perubahan belum disimpan. Tutup papan?")) return;
      Q("#canvasModal").hidden = true;
    });
    Q("#cbFile").addEventListener("change", async e => {
      if (S.dirty && !confirm("Ada perubahan belum disimpan. Pindah papan?")) { e.target.value = S.file; return; }
      await load(e.target.value);
    });
    Q("#cbNew").addEventListener("click", async () => {
      const name = prompt("Nama papan baru (tanpa .canvas):", "Papan " + new Date().toISOString().slice(0, 10));
      if (!name) return;
      const r = await jpost("/api/canvas", { file: name, nodes: [], edges: [] });
      if (r.error) return say("Nama papan tidak valid: " + r.error, "err", 5000);
      await listBoards(r.file); await load(r.file);
      say("Papan baru dibuat: " + r.file, "ok", 3000);
    });
    Q("#cbBuild").addEventListener("click", build);
    Q("#cbSave").addEventListener("click", save);
    Q("#cbFit").addEventListener("click", fit);
    Q("#cbCard").addEventListener("click", () => addNode("text"));
    Q("#cbGroup").addEventListener("click", () => addNode("group"));
    Q("#cbLink").addEventListener("click", () => addNode("link"));
    Q("#cbEmbedX").addEventListener("click", () => { Q("#cbEmbedFrame").src = "about:blank"; Q("#cbEmbed").hidden = true; });
    Q("#cbDel").addEventListener("click", delSel);
    Q("#cbCheck").addEventListener("click", toggleSel);
    Q("#cbToKanban").addEventListener("click", toKanban);
    Q("#cbNote").addEventListener("click", () => {
      const pick = Q("#cbNoteSel").value;
      if (!pick) return say("Belum ada note yang bisa disisipkan.", "err", 4000);
      if (S.nodes.some(n => n.type === "file" && n.file === pick))
        return say("Note itu sudah ada di papan.", "", 2500);
      const [x, y] = freeSpot();
      S.nodes.push({ id: nid("f"), type: "file", file: pick, x, y, width: 260, height: 100 });
      S.sel = S.nodes[S.nodes.length - 1].id;
      markDirty(); draw();
    });

    async function fillNotes() {
      try {
        const r = await jget("/api/tree");
        const opts = [];
        for (const [folder, files] of Object.entries(r.folders || {}))
          for (const f of files) opts.push([f.rel, `${folder} / ${f.title}`]);
        opts.sort((a, b) => a[1].localeCompare(b[1], "id"));
        Q("#cbNoteSel").innerHTML = opts.slice(0, 800)
          .map(([rel, label]) => `<option value="${esc(rel)}">${esc(label)}</option>`).join("");
      } catch (e) { say("Daftar note gagal dimuat: " + e.message, "err", 5000); }
    }
    fillNotes();
    window.CanvasBoard = { open: () => Q("#canvasBtn").click(), state: S, redraw: draw, save };
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
