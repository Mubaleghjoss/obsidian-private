/* Graph gaya-gaya (force-directed) di canvas untuk vault Obsidian.
   Tanpa pustaka eksternal. Modul ini hanya mengurus visualisasi graph dan
   mengekspos window.Graph; pemuatan data, sidebar, pencarian, dan pembaca
   catatan ada di app.js. */
"use strict";

const GQ = (s) => document.querySelector(s);
const cv = GQ("#cv"), ctx = cv.getContext("2d"), tip = GQ("#tip");

let G = { nodes: [], edges: [], missing: [] };
let byId = new Map();
let hidden = new Set();           // grup folder yang disembunyikan lewat legenda
let view = { x: 0, y: 0, k: 1 };  // pan + zoom
let hover = null, dragNode = null, panning = null, current = null;
let animate = true, showLabels = true, alpha = 1, pulse = 0;
let focusSet = null;              // mode fokus: hanya node ini yang tampil
let onOpen = () => {};            // callback klik node (diisi app.js)

const encG = (s) => String(s).replace(/[&<>"]/g, c =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

/* ------------------------------------------------------------- model graph */
function setGraph(g) {
  const R = Math.min(cv.clientWidth || 900, cv.clientHeight || 600) / 2.6 || 260;
  const prev = new Map(G.nodes.map(n => [n.id, n]));   // pertahankan posisi lama
  G.nodes = g.nodes.map((n, i) => {
    const p = prev.get(n.id);
    const a = (i / Math.max(1, g.nodes.length)) * Math.PI * 2;
    return Object.assign({}, n, {
      x: p ? p.x : Math.cos(a) * R * (0.55 + 0.45 * Math.random()),
      y: p ? p.y : Math.sin(a) * R * (0.55 + 0.45 * Math.random()),
      vx: 0, vy: 0, r: 4 + Math.min(9, Math.sqrt(n.deg) * 2.1)
    });
  });
  byId = new Map(G.nodes.map(n => [n.id, n]));
  labelMap = computeLabels(G.nodes);        // label unik dihitung sekali
  G.edges = g.edges.filter(e => byId.has(e.s) && byId.has(e.t));
  G.missing = g.missing || [];
  alpha = 1;
  fit();
}

function renderLegend() {
  const groups = [...new Map(G.nodes.map(n => [n.group, n.color]))].sort();
  const count = new Map();
  for (const n of G.nodes) count.set(n.group, (count.get(n.group) || 0) + 1);
  const el = GQ("#legend");
  el.innerHTML = groups.map(([g, c]) =>
    `<span class="lg${hidden.has(g) ? " off" : ""}" data-g="${encG(g)}" title="${
      count.get(g)} catatan — klik untuk sembunyikan/tampilkan">
       <i class="s-${SHAPES[g] || "circle"}" style="background:${c}"></i>${encG(g)}
       <b>${count.get(g)}</b></span>`).join("");
}
GQ("#legend").addEventListener("click", (e) => {
  const el = e.target.closest(".lg");
  if (!el) return;
  const g = el.dataset.g;
  hidden.has(g) ? hidden.delete(g) : hidden.add(g);
  el.classList.toggle("off", hidden.has(g));
  alpha = Math.max(alpha, 0.5);
  labelMap = computeLabels(G.nodes.filter(visible));
  fit();
});

const visible = (n) => !hidden.has(n.group) && (!focusSet || focusSet.has(n.id));

/* Mode fokus: tampilkan satu node + tetangga sejauh `depth` langkah. */
function focus(id, depth = 1) {
  if (!byId.has(id)) return;
  const keep = new Set([id]);
  let frontier = new Set([id]);
  for (let d = 0; d < depth; d++) {
    const next = new Set();
    for (const e of G.edges) {
      if (frontier.has(e.s) && !keep.has(e.t)) { keep.add(e.t); next.add(e.t); }
      if (frontier.has(e.t) && !keep.has(e.s)) { keep.add(e.s); next.add(e.s); }
    }
    frontier = next;
  }
  focusSet = keep;
  labelMap = computeLabels(G.nodes.filter(visible));
  alpha = 1;
  fit();
  GQ("#focusOff").hidden = false;
  const note = GQ("#focusNote");
  note.hidden = false;
  const t = (byId.get(id) || {}).title || id;
  note.textContent = `fokus: ${t} + ${keep.size - 1} tetangga`;
}
function clearFocus() {
  if (!focusSet) return;
  focusSet = null;
  labelMap = computeLabels(G.nodes);
  alpha = 1;
  fit();
  GQ("#focusOff").hidden = true;
  GQ("#focusNote").hidden = true;
}

/* Sorot sementara sekumpulan node (dipakai hasil pencarian). */
let markSet = new Set();
function mark(ids) { markSet = new Set(ids || []); }

/* ------------------------------------------------------------- simulasi gaya */
function step() {
  const nodes = G.nodes.filter(visible);
  if (!nodes.length) return;
  const kRep = 2600, kSpring = 0.0115, len = 96, damp = 0.86;

  // tolak-menolak: grid spasial supaya tetap ringan pada ratusan node
  const cell = 150, grid = new Map();
  for (const n of nodes) {
    const k = `${Math.round(n.x / cell)},${Math.round(n.y / cell)}`;
    (grid.get(k) || grid.set(k, []).get(k)).push(n);
  }
  for (const n of nodes) {
    const gx = Math.round(n.x / cell), gy = Math.round(n.y / cell);
    for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) {
      const bucket = grid.get(`${gx + dx},${gy + dy}`);
      if (!bucket) continue;
      for (const m of bucket) {
        if (m === n) continue;
        let ddx = n.x - m.x, ddy = n.y - m.y;
        let d2 = ddx * ddx + ddy * ddy;
        if (d2 < 1) { ddx = Math.random() - 0.5; ddy = Math.random() - 0.5; d2 = 1; }
        if (d2 > 122500) continue;                      // >350px: abaikan
        const f = kRep / d2, d = Math.sqrt(d2);
        n.vx += (ddx / d) * f * alpha;
        n.vy += (ddy / d) * f * alpha;
      }
    }
  }
  // pegas pada tautan
  for (const e of G.edges) {
    const a = byId.get(e.s), b = byId.get(e.t);
    if (!a || !b || !visible(a) || !visible(b)) continue;
    const dx = b.x - a.x, dy = b.y - a.y;
    const d = Math.hypot(dx, dy) || 1, f = (d - len) * kSpring * alpha;
    const fx = (dx / d) * f, fy = (dy / d) * f;
    a.vx += fx; a.vy += fy; b.vx -= fx; b.vy -= fy;
  }
  // tarikan ke pusat + integrasi
  for (const n of nodes) {
    // node yatim/berderajat kecil ditarik lebih kuat supaya tidak mengapung jauh
    const g = 0.0022 + (n.deg === 0 ? 0.0075 : n.deg <= 2 ? 0.0028 : 0);
    n.vx -= n.x * g * alpha;
    n.vy -= n.y * g * alpha;
    if (n === dragNode) { n.vx = n.vy = 0; continue; }
    n.vx *= damp; n.vy *= damp;
    n.x += Math.max(-9, Math.min(9, n.vx));
    n.y += Math.max(-9, Math.min(9, n.vy));
  }
  alpha = Math.max(0.02, alpha * 0.994);
}

/* ------------------------------------------------------------- gambar */
function loop() {
  if (animate || alpha > 0.05) step();
  pulse += animate ? 0.045 : 0;
  draw();
  requestAnimationFrame(loop);
}

function draw() {
  const w = cv.width / DPR, h = cv.height / DPR;
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  ctx.clearRect(0, 0, w, h);
  ctx.save();
  ctx.translate(w / 2 + view.x, h / 2 + view.y);
  ctx.scale(view.k, view.k);

  const hi = new Set();
  if (hover || current) {
    const id = (hover && hover.id) || current;
    hi.add(id);
    for (const e of G.edges) {
      if (e.s === id) hi.add(e.t);
      if (e.t === id) hi.add(e.s);
    }
  }

  // tautan
  for (const e of G.edges) {
    const a = byId.get(e.s), b = byId.get(e.t);
    if (!a || !b || !visible(a) || !visible(b)) continue;
    const on = hi.size && hi.has(e.s) && hi.has(e.t);
    ctx.strokeStyle = on ? "rgba(94,234,212,.75)" : "rgba(120,150,200,.16)";
    ctx.lineWidth = (on ? 1.5 : 0.7) / view.k;
    ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
    if (on && animate) {                      // partikel berjalan pada tautan aktif
      const t = (pulse * 0.5) % 1;
      ctx.fillStyle = "rgba(167,139,250,.95)";
      ctx.beginPath();
      ctx.arc(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, 2 / view.k, 0, 7);
      ctx.fill();
    }
  }

  // node — label diberi prioritas: aktif/hover/tersorot dulu, lalu paling terhubung
  const labels = [];                        // kotak label yang sudah dipakai (anti-tabrakan)
  const prio = (n) => (n.id === current ? 4 : (hover && hover.id === n.id ? 4
    : (markSet.has(n.id) ? 3 : (hi.has(n.id) ? 2 : 0))));
  const vis = G.nodes.filter(visible);
  const order = vis.map((n, i) => i)
    .sort((a, b) => (prio(vis[b]) - prio(vis[a])) || (vis[b].deg - vis[a].deg));
  // kotak lingkaran node dipakai juga sebagai penghalang label
  const blocks = vis.map(n => ({ x1: n.x - n.r, y1: n.y - n.r,
                                 x2: n.x + n.r, y2: n.y + n.r }));
  const clash = (box, arr) => arr.some(b =>
    box.x1 < b.x2 && box.x2 > b.x1 && box.y1 < b.y2 && box.y2 > b.y1);
  const dbgLabels = [];                     // dipakai uji otomatis (window.__dbg)
  for (const idx of order) {
    const n = vis[idx];
    const isCur = n.id === current, isHi = hi.has(n.id), isMark = markSet.has(n.id);
    const grow = isCur && animate ? 1 + Math.sin(pulse * 2) * 0.09 : 1;
    const r = n.r * grow;
    if (isMark && !isCur) {                 // cincin penanda hasil pencarian
      ctx.beginPath();
      ctx.arc(n.x, n.y, r + 6 + (animate ? Math.sin(pulse * 1.7) * 1.6 : 0), 0, 7);
      ctx.strokeStyle = "rgba(250,204,21,.85)";
      ctx.lineWidth = 1.6 / view.k;
      ctx.stroke();
    }
    if (isCur || isHi) {
      // Penanda "sedang dibuka" memakai busur putus-putus, bukan cincin penuh,
      // supaya tidak tertukar dengan bentuk cincin milik kelompok Akar.
      ctx.beginPath();
      ctx.arc(n.x, n.y, r + (isCur ? 8 : 4), 0, 7);
      ctx.fillStyle = isCur ? "rgba(94,234,212,.16)" : "rgba(94,234,212,.08)";
      ctx.fill();
      if (isCur) {
        ctx.save();
        ctx.setLineDash([5 / view.k, 4 / view.k]);
        ctx.lineDashOffset = animate ? -pulse * 8 / view.k : 0;
        ctx.beginPath();
        ctx.arc(n.x, n.y, r + 8, 0, 7);
        ctx.strokeStyle = "rgba(94,234,212,.95)";
        ctx.lineWidth = 1.8 / view.k;
        ctx.stroke();
        ctx.restore();
      }
    }
    ctx.beginPath();
    drawShape(ctx, n, r);                   // bentuk per kelompok (bukan hanya warna)
    ctx.fillStyle = hi.size && !isHi ? dim(n.color) : n.color;
    ctx.fill();
    if (n.status === "needs-review") {
      ctx.strokeStyle = "#fca5a5"; ctx.lineWidth = 1.4 / view.k; ctx.stroke();
    }
    if (!showLabels) continue;
    const forced = isCur || isMark || (hover && hover.id === n.id);
    if (!forced && view.k < 0.62) continue;
    const size = (isCur ? 12.5 : 11.5) / view.k;
    // awalan grup dibuang (warna node sudah menandai grup) lalu dipotong di ekor
    const txt = labelOf(n);
    ctx.font = `${size}px "Segoe UI", sans-serif`;
    const w2 = ctx.measureText(txt).width, h2 = size * 1.15;
    const pad = 2 / view.k, gap = 5 / view.k;
    // coba beberapa posisi: atas, bawah, kanan, kiri — pilih yang tidak bertabrakan
    const slots = [
      { dx: 0, dy: -(r + gap) - h2 / 2 },
      { dx: 0, dy: (r + gap) + h2 / 2 },
      { dx: w2 / 2 + r + gap, dy: 0 },
      { dx: -(w2 / 2 + r + gap), dy: 0 },
    ];
    let place = null;
    for (const s of slots) {
      const cx = n.x + s.dx, cy = n.y + s.dy;
      const box = { x1: cx - w2 / 2 - pad, y1: cy - h2 / 2 - pad,
                    x2: cx + w2 / 2 + pad, y2: cy + h2 / 2 + pad };
      const hitNode = clash(box, blocks.filter((b, bi) => bi !== idx));
      if (!clash(box, labels) && !hitNode) { place = { cx, cy, box }; break; }
    }
    if (!place) {
      if (!forced) continue;                // label biasa yang tak dapat tempat: lewati
      const cy = n.y - r - gap - h2 / 2;    // node aktif/hover selalu diberi label
      place = { cx: n.x, cy,
                box: { x1: n.x - w2 / 2 - pad, y1: cy - h2 / 2 - pad,
                       x2: n.x + w2 / 2 + pad, y2: cy + h2 / 2 + pad } };
    }
    // batas kanvas dalam koordinat dunia: label di tepi digeser masuk (margin 14px)
    const halfW = (cv.clientWidth / 2 - 14) / view.k, halfH = (cv.clientHeight / 2 - 14) / view.k;
    const cxw = -view.x / view.k, cyw = -view.y / view.k;   // pusat pandang (dunia)
    const bw = (place.box.x2 - place.box.x1) / 2, bh = (place.box.y2 - place.box.y1) / 2;
    place.cx = Math.max(cxw - halfW + bw, Math.min(place.cx, cxw + halfW - bw));
    place.cy = Math.max(cyw - halfH + bh, Math.min(place.cy, cyw + halfH - bh));
    place.box = { x1: place.cx - bw, y1: place.cy - bh,
                  x2: place.cx + bw, y2: place.cy + bh };   // kotak ikut digeser
    labels.push(place.box);
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    // Halo di sekeliling teks: label tetap terbaca meski melintas garis tautan
    // atau node lain, tanpa kotak latar yang membuat kanvas ramai.
    ctx.lineJoin = "round";
    ctx.miterLimit = 2;
    ctx.lineWidth = (forced || isCur ? 4 : 3.2) / view.k;
    ctx.strokeStyle = LIGHT() ? "rgba(248,250,253,.92)" : "rgba(8,11,18,.9)";
    ctx.strokeText(txt, place.cx, place.cy);
    ctx.fillStyle = LIGHT()
      ? (hi.size && !isHi ? "rgba(46,60,82,.85)" : (isCur ? "#0b1220" : "rgba(17,25,38,.98)"))
      : (hi.size && !isHi ? "rgba(200,215,236,.85)"
        : (isCur ? "#ffffff" : "rgba(238,244,252,.98)"));
    ctx.fillText(txt, place.cx, place.cy);
    ctx.textBaseline = "alphabetic";
    dbgLabels.push({ id: n.id, text: txt, box: place.box });
  }
  window.__dbg = { labels: dbgLabels, nodes: vis.length, k: view.k,
    // posisi layar node (untuk uji otomatis: hover/klik pada node nyata)
    screen: vis.slice(0, 60).map(n => ({ id: n.id, title: n.title,
      sx: cv.clientWidth / 2 + view.x + n.x * view.k,
      sy: cv.clientHeight / 2 + view.y + n.y * view.k, r: n.r * view.k })) };
  ctx.restore();
}

const LIGHT = () => document.documentElement.dataset.theme === "light";

/* Pemotong judul untuk label graph.
   1) awalan grup ("Sumber - ", "Data - ") dibuang karena warna node sudah
      menandai grup;
   2) untuk pola "Berkas - halaman X" bagian akhir adalah pembedanya, jadi ekor
      dipertahankan utuh dan justru kepala yang diringkas.
   Tujuannya: dua node berbeda tidak pernah tampil dengan label sama. */
const LBL_MAX = 34;

function baseLabel(n) {                     // judul tanpa awalan grup
  const pre = new RegExp("^" + n.group.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
    + "\\s*\\d*\\s*-\\s*", "i");
  return n.title.replace(pre, "");
}

function shorten(s, max) {
  if (s.length <= max) return s;
  const parts = s.split(" - ");
  if (parts.length > 1) {                   // "Berkas - halaman X": ekor = pembeda
    const tail = parts[parts.length - 1];
    const head = parts.slice(0, -1).join(" - ");
    const room = max - tail.length - 3;     // 3 = "… - "
    if (room >= 6) return head.slice(0, room) + "… - " + tail;
    return tail.length > max ? tail.slice(0, max - 1) + "…" : tail;
  }
  return s.slice(0, max - 1) + "…";
}

/* Label graph dihitung sekali per set node yang terlihat.
   Bila dua label pendek bertabrakan (awalan sama), yang bertabrakan
   dipanjangkan lalu diberi elipsis di TENGAH supaya ekor pembedanya ikut
   terlihat — jadi tidak ada dua node berlabel sama. */
/* Singkatan untuk awalan yang diulang banyak node, mis. 29 kartu
   "29 Karakter fix rapih - halaman N tabel 1" → "29Kfr · halaman N tabel 1".
   Bagian yang membedakan (halaman/tabel) jadi tidak ikut terpotong elipsis. */
function initials(s) {
  const words = String(s).split(/[\s_\-]+/).filter(Boolean);
  let out = "";
  for (const w of words) {
    out += /^\d+$/.test(w) ? w : w[0].toUpperCase();
    if (out.length >= 6) break;
  }
  return out.slice(0, 6) || String(s).slice(0, 4);
}

function computeLabels(nodes) {
  const map = new Map();
  // 1) awalan berulang: hitung segmen pertama sebelum " - " pada judul dasar
  const headOf = (n) => {
    const b = baseLabel(n);
    const i = b.indexOf(" - ");
    return i > 3 ? b.slice(0, i) : null;
  };
  const headCount = new Map();
  for (const n of nodes) {
    const h = headOf(n);
    if (h) headCount.set(h, (headCount.get(h) || 0) + 1);
  }
  // hanya awalan yang panjang dan dipakai >=3 node yang layak disingkat
  const abbr = new Map();
  for (const [h, c] of headCount) {
    if (c >= 3 && h.length >= 10) abbr.set(h, initials(h));
  }
  const baseOf = (n) => {
    const b = baseLabel(n);
    const h = headOf(n);
    return (h && abbr.has(h)) ? abbr.get(h) + " ·" + b.slice(h.length + 2) : b;
  };

  const short = nodes.map(n => shorten(baseOf(n), LBL_MAX));
  // kunci ternormalisasi: huruf kecil tanpa tanda baca — menangkap pasangan yang
  // hanya berbeda kapitalisasi/pemisah sehingga label pendeknya tampak kembar
  const norm = (s) => s.toLowerCase().replace(/[^a-z0-9]+/g, "").replace(/…$/, "");
  const seen = new Map();
  short.forEach((s) => {
    const k = norm(s);
    seen.set(k, (seen.get(k) || 0) + 1);
  });
  // label terpotong yang berawalan sama panjang juga sulit dibedakan sekilas,
  // jadi kemiripan diukur pada 24 karakter pertama versi ternormalisasi
  const pre = new Map();
  short.forEach((s) => {
    if (!s.endsWith("…") && !s.includes("… - ")) return;
    const k = norm(s).slice(0, 24);
    pre.set(k, (pre.get(k) || 0) + 1);
  });
  nodes.forEach((n, i) => {
    let out = short[i];
    const ambigu = seen.get(norm(short[i])) > 1
      || pre.get(norm(short[i]).slice(0, 24)) > 1;
    if (ambigu) {                            // tampilkan kepala + ekor pembeda
      const full = baseOf(n);
      const max = LBL_MAX + 4;
      const head = Math.max(8, Math.floor((max - 1) * 0.5));
      const tail = max - 1 - head;
      out = full.length > max
        ? full.slice(0, head) + "…" + full.slice(full.length - tail) : full;
      // Judul yang benar-benar sama di folder berbeda (mis. "Konsep - Manfaat"
      // vs "Prosedur - Manfaat") tetap kembar setelah awalan grup dibuang, jadi
      // awalannya dipakai kembali sebagai pembeda.
      if (norm(out) === norm(full) && seen.get(norm(short[i])) > 1) {
        out = shorten(n.title, LBL_MAX + 6);
      }
    }
    map.set(n.id, out);
  });
  return map;
}
let labelMap = new Map();
function labelOf(n) { return labelMap.get(n.id) || baseLabel(n); }
function dim(hex) {
  const c = String(hex).replace("#", "");
  const v = [0, 2, 4].map(i => parseInt(c.slice(i, i + 2), 16));
  return `rgba(${v.join(",")},.22)`;
}

/* Bentuk node per kelompok: warna saja tidak cukup untuk dibedakan (juga
   membantu pengguna dengan gangguan persepsi warna). Setiap kelompok memakai
   bentuk yang berbeda, jadi kategori tetap terbaca tanpa mengandalkan warna. */
const SHAPES = {
  Konsep: "circle", Sumber: "square", Data: "tdown", Entitas: "diamond",
  Keputusan: "pent", Proyek: "hex", MOC: "star", Prosedur: "tri",
  Pertanyaan: "cross", Laporan: "sqr45", Inbox: "circle", Akar: "ring",
};

function poly(ctx, x, y, r, sides, rot = 0, ratio = 1) {
  for (let i = 0; i < sides; i++) {
    const t = rot + i * (Math.PI * 2 / sides);
    const rr = r * (ratio === 1 ? 1 : (i % 2 ? ratio : 1));
    const px = x + Math.cos(t) * rr, py = y + Math.sin(t) * rr;
    if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
  }
  ctx.closePath();
}

function drawShape(ctx, n, r) {
  const s = SHAPES[n.group] || "circle";
  const { x, y } = n;
  switch (s) {
    case "square": {
      const a = r * 0.88;
      ctx.rect(x - a, y - a, a * 2, a * 2);
      return;
    }
    case "sqr45":                            // kotak diputar 45° (belah ketupat lebar)
      poly(ctx, x, y, r * 1.1, 4, Math.PI / 4);
      return;
    case "diamond":
      poly(ctx, x, y, r * 1.16, 4, -Math.PI / 2);
      return;
    case "tri":
      poly(ctx, x, y, r * 1.22, 3, -Math.PI / 2);
      return;
    case "tdown":                            // segitiga terbalik
      poly(ctx, x, y, r * 1.22, 3, Math.PI / 2);
      return;
    case "pent":
      poly(ctx, x, y, r * 1.12, 5, -Math.PI / 2);
      return;
    case "hex":
      poly(ctx, x, y, r * 1.06, 6, Math.PI / 6);
      return;
    case "star":
      poly(ctx, x, y, r * 1.32, 10, -Math.PI / 2, 0.48);
      return;
    case "ring": {                           // cincin: bulat berlubang (Akar)
      ctx.arc(x, y, r * 1.12, 0, 7);
      ctx.moveTo(x + r * 0.5, y);            // lubang digambar berlawanan arah
      ctx.arc(x, y, r * 0.5, 0, 7, true);
      return;
    }
    case "cross": {                          // salib/plus
      const a = r * 1.15, b = a * 0.38;
      ctx.moveTo(x - b, y - a); ctx.lineTo(x + b, y - a);
      ctx.lineTo(x + b, y - b); ctx.lineTo(x + a, y - b);
      ctx.lineTo(x + a, y + b); ctx.lineTo(x + b, y + b);
      ctx.lineTo(x + b, y + a); ctx.lineTo(x - b, y + a);
      ctx.lineTo(x - b, y + b); ctx.lineTo(x - a, y + b);
      ctx.lineTo(x - a, y - b); ctx.lineTo(x - b, y - b);
      ctx.closePath();
      return;
    }
    default:
      ctx.arc(x, y, r, 0, 7);
  }
}

/* ------------------------------------------------------------- interaksi */
let DPR = 1;
function resize() {
  DPR = Math.min(2, window.devicePixelRatio || 1);
  cv.width = Math.max(1, Math.round(cv.clientWidth * DPR));
  cv.height = Math.max(1, Math.round(cv.clientHeight * DPR));
}
window.addEventListener("resize", () => { resize(); fit(); });

/* Kanvas juga berubah ukuran tanpa event resize jendela: seret pemisah panel,
   perbesar/perkecil widget, atau masuk layar penuh. ResizeObserver menangkap
   semuanya; pemanggilan disaring supaya tidak menata ulang tiap piksel. */
if (window.ResizeObserver) {
  let last = { w: 0, h: 0 }, timer = 0;
  new ResizeObserver(() => {
    const w = cv.clientWidth, h = cv.clientHeight;
    if (!w || !h || (Math.abs(w - last.w) < 2 && Math.abs(h - last.h) < 2)) return;
    last = { w, h };
    resize();
    clearTimeout(timer);
    timer = setTimeout(fit, 90);            // fit sesudah seretan berhenti
  }).observe(cv);
}

function toWorld(ev) {
  const b = cv.getBoundingClientRect();
  return {
    x: (ev.clientX - b.left - b.width / 2 - view.x) / view.k,
    y: (ev.clientY - b.top - b.height / 2 - view.y) / view.k
  };
}
function pick(p) {
  let best = null, bd = 16 / view.k;
  for (const n of G.nodes) {
    if (!visible(n)) continue;
    const d = Math.hypot(n.x - p.x, n.y - p.y);
    if (d < Math.max(n.r + 4 / view.k, bd) && (!best || d < bd)) { best = n; bd = d; }
  }
  return best;
}

cv.addEventListener("mousemove", (ev) => {
  const p = toWorld(ev);
  if (dragNode) { dragNode.x = p.x; dragNode.y = p.y; alpha = Math.max(alpha, .35); return; }
  if (panning) {
    view.x += ev.clientX - panning.x; view.y += ev.clientY - panning.y;
    panning = { x: ev.clientX, y: ev.clientY };
    return;
  }
  const n = pick(p);
  hover = n;
  if (n) {
    const b = cv.getBoundingClientRect();
    tip.hidden = false;
    tip.innerHTML = `<b>${encG(n.title)}</b>
      <span>${encG(n.group)} · ${n.indeg + n.outdeg} tautan (${n.indeg} masuk / ${n.outdeg} keluar)
      · ${n.words} kata${n.status === "needs-review" ? " · perlu tinjau" : ""}</span>`;
    // jepit ke dalam kanvas memakai ukuran tooltip yang sebenarnya;
    // sisi ditentukan otomatis agar tooltip tidak menutupi node yang di-hover
    const tw = tip.offsetWidth || 250, th = tip.offsetHeight || 60;
    const mx = ev.clientX - b.left, my = ev.clientY - b.top;
    const gap = 18;
    const left = mx + gap + tw + 6 <= b.width ? mx + gap   // muat di kanan kursor
      : Math.max(6, mx - gap - tw);                         // kalau tidak, ke kiri
    const top = my + gap + th + 6 <= b.height ? my + gap
      : Math.max(6, my - gap - th);
    tip.style.left = Math.max(6, Math.min(left, b.width - tw - 6)) + "px";
    tip.style.top = Math.max(6, Math.min(top, b.height - th - 6)) + "px";
  } else tip.hidden = true;
});
cv.addEventListener("mousedown", (ev) => {
  const n = pick(toWorld(ev));
  if (n) { dragNode = n; alpha = Math.max(alpha, .5); }
  else { panning = { x: ev.clientX, y: ev.clientY }; cv.classList.add("drag"); }
});
window.addEventListener("mouseup", (ev) => {
  if (dragNode) {
    const p = toWorld(ev);
    if (Math.hypot(dragNode.x - p.x, dragNode.y - p.y) < 3) onOpen(dragNode.id);
  }
  dragNode = null; panning = null; cv.classList.remove("drag");
});
cv.addEventListener("dblclick", (ev) => {          // klik ganda = fokus tetangga
  const n = pick(toWorld(ev));
  if (n) focus(n.id, 1);
});
cv.addEventListener("mouseleave", () => { tip.hidden = true; hover = null; });
cv.addEventListener("wheel", (ev) => {
  ev.preventDefault();
  const f = ev.deltaY < 0 ? 1.12 : 1 / 1.12;
  view.k = Math.max(0.22, Math.min(4, view.k * f));
}, { passive: false });

GQ("#anim").addEventListener("change", e => {
  animate = e.target.checked; if (animate) alpha = Math.max(alpha, .4);
});
GQ("#labels").addEventListener("change", e => { showLabels = e.target.checked; });
GQ("#reheat").addEventListener("click", () => { alpha = 1; });
GQ("#fit").addEventListener("click", fit);
GQ("#focusOff").addEventListener("click", clearFocus);

function fit() {
  const ns = G.nodes.filter(visible);
  if (!ns.length) return;
  // sertakan radius node + ruang label agar tidak ada yang terpotong di tepi
  const xs1 = ns.map(n => n.x - n.r), xs2 = ns.map(n => n.x + n.r);
  const ys1 = ns.map(n => n.y - n.r), ys2 = ns.map(n => n.y + n.r);
  const minX = Math.min(...xs1), maxX = Math.max(...xs2);
  const minY = Math.min(...ys1), maxY = Math.max(...ys2);
  const w = (maxX - minX) || 1, h = (maxY - minY) || 1;
  const padX = 240, padY = 150;             // ruang untuk label kiri/kanan & atas/bawah
  view.k = Math.max(0.25, Math.min(2.2,
    Math.min((cv.clientWidth - padX) / w, (cv.clientHeight - padY) / h)));
  view.x = -((maxX + minX) / 2) * view.k;
  view.y = -((maxY + minY) / 2) * view.k;
}

/* Pusatkan pandangan ke satu node tanpa mengubah zoom. */
function center(id) {
  const n = byId.get(id);
  if (!n) return;
  view.x = -n.x * view.k;
  view.y = -n.y * view.k;
  alpha = Math.max(alpha, .25);
}

window.Graph = {
  setGraph, renderLegend, resize, fit, focus, clearFocus, center, mark,
  select: (id) => { current = id; },
  start: (open) => { onOpen = open || (() => {}); resize(); requestAnimationFrame(loop); },
  has: (id) => byId.has(id),
  reheat: () => { alpha = 1; },
};
