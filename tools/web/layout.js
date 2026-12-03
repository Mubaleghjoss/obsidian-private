/* Pengelola tata letak widget peramban vault.
   Tugas modul ini:
     - lebar panel bisa diseret lewat garis pemisah (dan disimpan);
     - tiap widget punya tiga aksi: layar penuh, perbesar, perkecil;
     - widget yang diperkecil turun ke bilah dock dan bisa dipanggil lagi;
     - tata letak menyesuaikan lebar jendela (tablet/ponsel: panel menumpuk,
       daftar berkas jadi panel geser).
   Tanpa pustaka eksternal. Mengekspos window.Layout untuk dipakai app.js.

   Seluruh isi dibungkus IIFE: berkas ini dimuat sebagai skrip klasik, jadi
   deklarasi tingkat atas akan berbagi satu scope global dengan graph.js/app.js.
   Tanpa pembungkus ini nama seperti `animate` bentrok dengan graph.js dan
   seluruh modul gagal parse (SyntaxError), sehingga semua tombol widget mati. */
(function () {
"use strict";

const LQ = (s) => document.querySelector(s);
const LQA = (s) => [...document.querySelectorAll(s)];

const GRID = LQ("#grid");
const DOCKBAR = LQ("#dock");
const WIDGETS = {
  side: { el: LQ("#wSide"), label: "Berkas & pencarian", ico: "▤" },
  reader: { el: LQ("#wReader"), label: "Pembaca dokumen", ico: "▦" },
};

const DEF = { wSide: 320, wReader: 420, min: {}, max: null };
const KEY = "kbLayout2";
const MIN_SIDE = 200, MIN_READER = 260, MIN_STAGE = 260;

let S = load();
let narrow = false;                     // <= 900px: panel menumpuk
let drawer = false;                     // panel berkas sebagai lapisan geser
let fullEl = null;                      // widget yang sedang layar penuh

function load() {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || "{}");
    return {
      wSide: clampNum(raw.wSide, MIN_SIDE, 900, DEF.wSide),
      wReader: clampNum(raw.wReader, MIN_READER, 1000, DEF.wReader),
      min: (raw.min && typeof raw.min === "object") ? raw.min : {},
      max: raw.max && WIDGETS[raw.max] ? raw.max : null,
    };
  } catch { return { ...DEF, min: {} }; }
}
function clampNum(v, lo, hi, dflt) {
  const n = Number(v);
  return Number.isFinite(n) ? Math.max(lo, Math.min(hi, n)) : dflt;
}
function save() {
  try { localStorage.setItem(KEY, JSON.stringify(S)); } catch { /* mode privat */ }
}

/* ------------------------------------------------------------------ terapkan */
function apply() {
  narrow = window.innerWidth <= 900;
  document.body.classList.toggle("narrow", narrow);

  // lebar tidak boleh menelan panggung: dijepit terhadap lebar jendela nyata
  const avail = GRID.clientWidth || window.innerWidth;
  const reading = GRID.classList.contains("reading");
  const showSide = !S.min.side && !narrow;
  const showReader = reading && !S.min.reader;
  let ws = Math.max(MIN_SIDE, S.wSide);
  let wr = Math.max(MIN_READER, S.wReader);
  if (!narrow) {
    const room = avail - MIN_STAGE - 16 - (showSide ? 8 : 0) - (showReader ? 8 : 0);
    if (showSide && showReader && ws + wr > room) {
      const scale = Math.max(0.25, room / (ws + wr));
      ws = Math.max(MIN_SIDE, Math.floor(ws * scale));
      wr = Math.max(MIN_READER, Math.floor(wr * scale));
    } else if (showSide && ws > room) ws = Math.max(MIN_SIDE, room);
    else if (showReader && wr > room) wr = Math.max(MIN_READER, room);
  }
  GRID.style.setProperty("--w-side", (showSide ? ws : 0) + "px");
  GRID.style.setProperty("--w-reader", (showReader ? wr : 0) + "px");

  for (const [k, w] of Object.entries(WIDGETS)) {
    if (!w.el) continue;
    const isMin = !!S.min[k];
    const isMax = S.max === k;
    w.el.classList.toggle("is-min", isMin);
    w.el.classList.toggle("is-max", isMax);
    w.el.hidden = false;
    const bMax = w.el.querySelector('[data-act="max"]');
    const bMin = w.el.querySelector('[data-act="min"]');
    if (bMax) {
      bMax.classList.toggle("on", isMax);
      bMax.title = isMax ? "Kembalikan ukuran" : "Perbesar penuh di dalam jendela";
      bMax.setAttribute("aria-pressed", String(isMax));
    }
    if (bMin) bMin.setAttribute("aria-pressed", String(isMin));
  }
  if (S.max) GRID.dataset.max = S.max; else delete GRID.dataset.max;

  const sl = LQ("#splitL");
  if (sl) sl.hidden = narrow || !showSide || !!S.max;
  const sr = LQ("#splitR");
  if (sr) sr.hidden = narrow || !showReader || !!S.max;

  document.body.classList.toggle("drawer", drawer && narrow);
  renderDock();
  // kanvas graph mengikuti ukuran barunya (ResizeObserver di graph.js juga
  // menangkap ini; pemanggilan langsung membuat perubahan terasa instan)
  if (window.Graph) { Graph.resize(); requestAnimationFrame(Graph.fit); }
}

function renderDock() {
  const mins = Object.keys(WIDGETS).filter(k => S.min[k]);
  if (!mins.length) { DOCKBAR.hidden = true; DOCKBAR.innerHTML = ""; return; }
  DOCKBAR.hidden = false;
  DOCKBAR.innerHTML = `<span class="dlbl">Diperkecil:</span>` + mins.map(k =>
    `<button class="dchip" data-restore="${k}" title="Munculkan kembali panel ini">
       <span>${WIDGETS[k].ico}</span>${WIDGETS[k].label}</button>`).join("");
}
DOCKBAR.addEventListener("click", (e) => {
  const b = e.target.closest("[data-restore]");
  if (b) setMin(b.dataset.restore, false);
});

/* -------------------------------------------------------------------- aksi */
function setMin(key, on) {
  if (!WIDGETS[key]) return;
  if (on && Object.keys(WIDGETS).filter(k => !S.min[k]).length <= 1) return; // sisakan satu
  S.min[key] = !!on;
  if (on && S.max === key) S.max = null;
  if (!on && narrow && key === "side") drawer = true;
  save(); animate(); apply();
}

function setMax(key, on) {
  if (!WIDGETS[key]) return;
  S.max = on ? key : null;
  if (on) S.min[key] = false;
  save(); animate(); apply();
}

function toggleMax(key) { setMax(key, S.max !== key); }

/* Layar penuh memakai Fullscreen API; bila ditolak peramban (mis. tanpa
   gestur pengguna) dipakai cadangan CSS position:fixed supaya tombolnya tetap
   berguna, bukan diam saja. */
function setFull(key, on) {
  const w = WIDGETS[key];
  if (!w) return;
  if (!on) {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    w.el.classList.remove("css-full");
    fullEl = null;
    afterFull();
    return;
  }
  S.min[key] = false;
  apply();
  const el = w.el;
  const req = el.requestFullscreen || el.webkitRequestFullscreen;
  if (req) {
    Promise.resolve(req.call(el)).then(() => { fullEl = el; afterFull(); })
      .catch(() => { el.classList.add("css-full"); fullEl = el; afterFull(); });
  } else {
    el.classList.add("css-full");
    fullEl = el;
    afterFull();
  }
}
function isFull(key) {
  const el = WIDGETS[key] && WIDGETS[key].el;
  return !!el && (document.fullscreenElement === el || el.classList.contains("css-full"));
}
function toggleFull(key) { setFull(key, !isFull(key)); }

function afterFull() {
  for (const [k, w] of Object.entries(WIDGETS)) {
    const b = w.el.querySelector('[data-act="full"]');
    const on = isFull(k);
    if (b) {
      b.classList.toggle("on", on);
      b.title = on ? "Keluar layar penuh (Esc)" : "Layar penuh";
      b.setAttribute("aria-pressed", String(on));
    }
  }
  if (window.Graph) { Graph.resize(); setTimeout(Graph.fit, 60); }
}
document.addEventListener("fullscreenchange", () => {
  if (!document.fullscreenElement) {
    LQA(".widget").forEach(el => el.classList.remove("css-full"));
    fullEl = null;
  }
  afterFull();
});

LQA(".widget .wbtn").forEach(btn => {
  btn.addEventListener("click", (e) => {
    e.preventDefault();
    const w = btn.closest(".widget");
    const key = w && w.dataset.w;
    if (!key) return;
    const act = btn.dataset.act;
    if (act === "min") setMin(key, true);
    else if (act === "max") toggleMax(key);
    else if (act === "full") toggleFull(key);
  });
});

// klik ganda pada kepala widget = perbesar/kembalikan (kebiasaan jendela desktop)
LQA(".widget .whead").forEach(h => h.addEventListener("dblclick", (e) => {
  if (e.target.closest(".wbtn")) return;
  const key = h.closest(".widget").dataset.w;
  toggleMax(key);
}));

/* ------------------------------------------------------- seret garis pemisah */
function bindSplit(id, which) {
  const el = LQ(id);
  if (!el) return;
  let start = 0, base = 0, active = false, pid = null;

  const move = (ev) => {
    if (!active) return;
    const d = ev.clientX - start;
    if (which === "side") S.wSide = Math.max(MIN_SIDE, base + d);
    else S.wReader = Math.max(MIN_READER, base - d);
    apply();
  };
  const end = () => {
    if (!active) return;
    active = false;
    el.classList.remove("drag");
    document.body.classList.remove("resizing");
    // pointer capture bisa gagal (mis. peristiwa sintetis pada pengujian);
    // pelepasannya karena itu tidak boleh melempar dan menghentikan penyelesaian
    try { if (pid !== null) el.releasePointerCapture(pid); } catch { /* sudah lepas */ }
    pid = null;
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", end);
    window.removeEventListener("pointercancel", end);
    save();
    if (window.Graph) Graph.fit();
  };

  el.addEventListener("pointerdown", (ev) => {
    if (el.hidden) return;
    active = true;
    start = ev.clientX;
    base = which === "side" ? S.wSide : S.wReader;
    el.classList.add("drag");
    GRID.classList.remove("anim");
    document.body.classList.add("resizing");
    // Peristiwa gerak dipasang di window, bukan di garis pemisah: kursor sering
    // mendahului elemen sempit ini saat diseret cepat, dan pointer capture tidak
    // selalu tersedia. Dengan begini seretan tidak pernah "lepas" di tengah.
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
    try { el.setPointerCapture(ev.pointerId); pid = ev.pointerId; } catch { pid = null; }
    ev.preventDefault();
  });
  el.addEventListener("dblclick", () => {
    if (which === "side") S.wSide = DEF.wSide; else S.wReader = DEF.wReader;
    save(); animate(); apply();
  });
  el.addEventListener("keydown", (ev) => {
    const step = ev.shiftKey ? 48 : 16;
    let d = 0;
    if (ev.key === "ArrowLeft") d = -step;
    else if (ev.key === "ArrowRight") d = step;
    else if (ev.key === "Home") { if (which === "side") S.wSide = MIN_SIDE; else S.wReader = MIN_READER; }
    else return;
    ev.preventDefault();
    if (d) {
      if (which === "side") S.wSide = Math.max(MIN_SIDE, S.wSide + d);
      else S.wReader = Math.max(MIN_READER, S.wReader - d);
    }
    save(); apply();
  });
}
bindSplit("#splitL", "side");
bindSplit("#splitR", "reader");

/* Transisi hanya dinyalakan sesaat untuk perubahan tombol, tidak saat seret —
   supaya seretan terasa langsung mengikuti kursor. */
let animTimer = 0;
function animate() {
  GRID.classList.add("anim");
  clearTimeout(animTimer);
  animTimer = setTimeout(() => GRID.classList.remove("anim"), 280);
}

/* ------------------------------------------------------------- reset & mobil */
function reset() {
  S = { wSide: DEF.wSide, wReader: DEF.wReader, min: {}, max: null };
  drawer = false;
  if (isFull("side") || isFull("stage") || isFull("reader")) {
    ["side", "stage", "reader"].forEach(k => { if (isFull(k)) setFull(k, false); });
  }
  save(); animate(); apply();
}
LQ("#layoutBtn").addEventListener("click", reset);

const menuBtn = LQ("#menuBtn");
if (menuBtn) menuBtn.addEventListener("click", () => {
  drawer = !drawer;
  if (drawer) S.min.side = false;
  apply();
});
// ketuk area gelap di luar panel geser = tutup
document.addEventListener("click", (e) => {
  if (!drawer || !narrow) return;
  if (e.target.closest("#wSide") || e.target.closest("#menuBtn")) return;
  drawer = false;
  apply();
});

let rTimer = 0;
window.addEventListener("resize", () => {
  clearTimeout(rTimer);
  rTimer = setTimeout(apply, 60);
});
window.addEventListener("orientationchange", () => setTimeout(apply, 120));

document.addEventListener("keydown", (e) => {
  if (/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) return;
  if (e.altKey && !e.ctrlKey && !e.metaKey) {
    const map = { "1": "side", "2": "stage", "3": "reader" };
    if (e.key === "0") { e.preventDefault(); reset(); return; }
    if (map[e.key]) { e.preventDefault(); toggleMax(map[e.key]); return; }
    if (e.key.toLowerCase() === "f" && S.max) { e.preventDefault(); toggleFull(S.max); return; }
  }
  if (e.key === "Escape") {
    for (const k of Object.keys(WIDGETS)) if (isFull(k)) { setFull(k, false); return; }
    if (S.max) { setMax(S.max, false); return; }
    if (drawer) { drawer = false; apply(); return; }
  }
});

window.Layout = {
  apply, reset, setMin, setMax, toggleMax, setFull, toggleFull, isFull,
  // dipanggil app.js setiap panel pembaca dibuka/ditutup
  reading: (on) => {
    GRID.classList.toggle("reading", !!on);
    if (on) S.min.reader = false;
    if (!on && S.max === "reader") S.max = null;
    animate(); apply();
  },
  state: () => JSON.parse(JSON.stringify({ ...S, narrow, drawer })),
};

apply();
})();
