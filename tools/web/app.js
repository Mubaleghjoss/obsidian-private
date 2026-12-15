/* Peramban vault Obsidian — lapisan antarmuka yang ringkas & fokus:
   1. Pencarian mendalam & pembaca dokumen (PDF, Word, Excel, PPT, Markdown)
   2. Notepad cepat / Notulen terstruktur + Edit catatan aman + Draft otomatis
   3. Berbagi file satuan (unduh / ZIP + lampiran / salin teks) & paket Vault (.zip)
   4. Kalender kegiatan & pemilihan folder dokumen */
"use strict";

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

// Stub ringan agar referensi lama tidak error setelah panel graph dihapus.
const Graph = {
  mark() {}, select() {}, center() {}, focus() {},
  clearFocus() {}, fit() {}, reheat() {}
};

let TREE = null, STATS = null, CURRENT = null, CURRENT_NOTE = null, LAST_HITS = [];
let SEARCH_TERMS = [];

const enc = (s) => String(s).replace(/[&<>"]/g, c =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const norm = (s) => String(s || "").toLowerCase().replace(/\s+/g, " ").trim();

const FETCH_TIMEOUT = 30000;
async function apiFetch(u, options = {}) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), options.timeout || FETCH_TIMEOUT);
  try {
    const r = await fetch(u, { cache: "no-store", ...options, signal: ctl.signal });
    let data = null;
    try { data = await r.json(); } catch (_) { /* respons lama/non-JSON */ }
    if (!r.ok) throw new Error((data && data.error) || `server merespons HTTP ${r.status}`);
    if (!data) throw new Error("respons server tidak valid");
    return data;
  } catch (e) {
    if (e.name === "AbortError") throw new Error("server lokal tidak merespons (timeout)");
    if (e instanceof TypeError || /Failed to fetch|NetworkError/i.test(e.message || ""))
      throw new Error("server lokal terputus atau sudah berhenti");
    throw e;
  } finally { clearTimeout(timer); }
}
window.apiFetch = apiFetch;
const jget = (u, opts = {}) => apiFetch(u, opts);
const jpost = (u, body, opts = {}) => apiFetch(u, {
  method: "POST", headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body || {}),
  ...opts
});
const jput = (u, body, opts = {}) => apiFetch(u, {
  method: "PUT", headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body || {}),
  ...opts
});

function connectionError(where, e) {
  const detail = e && e.message ? e.message : String(e || "error tidak dikenal");
  const msg = `${where}: ${detail}. Pastikan Obsidian Local Viewer masih berjalan; kalau baru update, tutup semua viewer lalu buka lagi.`;
  return `<div class="rempty connection-error"><h2>Koneksi viewer terputus</h2><p>${enc(msg)}</p>
    <div class="retry-actions">
      <button class="btn retry" data-retry>Coba sambungkan lagi</button>
      <button class="btn ghost" data-reload>Muat ulang halaman</button>
    </div></div>`;
}
function bindConnectionActions(root, retry) {
  const box = root || document;
  const r = box.querySelector("[data-retry]");
  const l = box.querySelector("[data-reload]");
  if (r) r.addEventListener("click", retry || (() => location.reload()));
  if (l) l.addEventListener("click", () => location.reload());
}

/* ------------------------------------------------------------------- start */
async function boot() {
  try {
    applyTheme(localStorage.getItem("kbTheme") || "dark");
    const [stats, tree] = await Promise.all([
      jget("/api/stats", { timeout: 120000 }), jget("/api/tree", { timeout: 120000 })
    ]);
    STATS = stats;
    $("#rootPath").textContent = stats.root;
    $("#rootPath").title = `Vault: ${stats.root}\nSumber: ${stats.src}`;
    renderStats(stats.stats);
    renderTree(tree);
    loadFolderInfo();
    $("#boot").classList.add("hide");
    setTimeout(() => { const b = $("#boot"); if (b) b.remove(); }, 500);
    checkSync(true);
    if (stats.scanning) {
      watchInitialFolderScan();
    }
  } catch (e) {
    const b = $("#boot");
    b.innerHTML = connectionError("Gagal memuat vault", e);
    bindConnectionActions(b, boot);
  }
}

let INITIAL_SCAN_WATCHING = false;
async function watchInitialFolderScan() {
  if (INITIAL_SCAN_WATCHING) return;
  INITIAL_SCAN_WATCHING = true;
  try {
    while (true) {
      const stInfo = await jget("/api/folder/status", { timeout: 30000 });
      if ($("#folderScanBtn")?.disabled) break; // Pemindaian manual punya polling sendiri.
      if (stInfo.scan_error) {
        flash(`Gagal memindai folder: ${stInfo.scan_error}`, "err", 6000);
        break;
      }
      if (stInfo.scanning) {
        if (stInfo.catalog_ready && stInfo.catalog_revision !== STATS?.catalog_revision) {
          await reloadData({ refreshReader: false });
        }
        const done = stInfo.scan_done || 0;
        const tot = stInfo.scan_total || 0;
        const pct = tot > 0 ? Math.min(99, Math.round((done * 100) / tot)) : 0;
        flash(tot > 0 ? `Memindai dokumen… ${done} / ${tot} berkas (${pct}%)` : "Menyiapkan indeks folder…", "");
        await new Promise((r) => setTimeout(r, 1200));
        continue;
      }
      flash(`Folder siap: ${stInfo.folder_name || "Vault"}`, "ok", 3500);
      await reloadData();
      break;
    }
  } catch (_) {
    // abaikan error sementara saat polling latar belakang
  } finally {
    INITIAL_SCAN_WATCHING = false;
  }
}

async function reloadData({ refreshReader = true } = {}) {
  const [stats, tree] = await Promise.all([
    jget("/api/stats"), jget("/api/tree")
  ]);
  if (tree.root && stats.root !== tree.root) return;
  if (STATS && STATS.root !== stats.root) closeReader();
  STATS = stats;
  renderStats(stats.stats);
  renderTree(tree);
  loadFolderInfo();
  if (CURRENT && refreshReader) openNote(CURRENT);
  const q = $("#q").value.trim();
  if (q) runSearch(q);
}

function renderStats(s) {
  const items = [
    ["berkas", s.berkas_md, false],
    ["kata", fmtNum(s.kata || 0), false],
    ["folder", s.folder, false],
  ];
  $("#stats").innerHTML = items.map(([k, v, warn], i) =>
    `<div class="stat${warn ? " warn" : ""}" style="animation-delay:${i * 55}ms">
       <b>${v}</b><span>${k}</span></div>`).join("");
}
const fmtNum = (n) => n >= 1000 ? (n / 1000).toFixed(n >= 10000 ? 0 : 1) + "k" : String(n);

/* -------------------------------------------------------- daftar berkas */
function renderTree(t) {
  TREE = t || TREE;
  const sortBy = $("#sortBy") ? $("#sortBy").value : "title";
  const order = Object.keys(TREE.folders).sort();
  const cmp = {
    title: (a, b) => a.title.localeCompare(b.title, "id"),
    size: (a, b) => (b.size - a.size) || a.title.localeCompare(b.title, "id"),
  }[sortBy] || ((a, b) => a.title.localeCompare(b.title, "id"));

  $("#tree").innerHTML = order.map((f, i) => {
    const meta = TREE.meta[f] || [f, "#8ba3c7"];
    const files = TREE.folders[f].slice();
    if (!files.length) return "";
    files.sort(cmp);
    return `<details class="grp" ${i < 3 ? "open" : ""} data-f="${enc(f)}">
      <summary><i class="swatch" style="background:${meta[1]}"></i>${enc(meta[0])}
        <span class="n">${files.length}</span></summary>
      ${files.map(x => `<button class="file" data-rel="${enc(x.rel)}"
          title="${enc(x.title)}${x.loc ? " — " + enc(x.loc) : ""}">
          <span class="ft">${enc(x.title)}</span>${x.loc
            ? `<span class="lc">${enc(x.loc)}</span>` : ""}
        </button>`).join("")}
    </details>`;
  }).join("") || `<p class="empty">Belum ada berkas di folder aktif.</p>`;
  markActive();
}

$("#tree").addEventListener("click", (e) => {
  const b = e.target.closest(".file");
  if (b) openNote(b.dataset.rel);
});
$("#sortBy")?.addEventListener("change", () => renderTree());

function markActive() {
  $$(".file").forEach(b => b.classList.toggle("on", b.dataset.rel === CURRENT));
  $$(".hit").forEach(b => b.classList.toggle("on", b.dataset.rel === CURRENT));
}

/* ---------------------------------------------------- pencarian mendalam */
let searchTimer = null;
$("#q").addEventListener("input", (e) => {
  const q = e.target.value.trim();
  clearTimeout(searchTimer);
  if (!q) {
    SEARCH_TERMS = [];
    LAST_HITS = [];
    $("#qCount").textContent = "";
    $("#hitN").textContent = "0";
    $("#hits").innerHTML = `<p class="empty">Ketik di kotak pencarian untuk menelusuri isi materi.</p>`;
    showTab("files");
    return;
  }
  searchTimer = setTimeout(() => runSearch(q), 180);
});

async function runSearch(q) {
  try {
    const d = await jget("/api/search?q=" + encodeURIComponent(q) + "&limit=80");
    if (q !== $("#q").value.trim()) return;
    SEARCH_TERMS = d.terms || [];
    LAST_HITS = d.hits || [];
    $("#qCount").textContent = d.scanning ? `${d.total || 0} hasil sementara` : (d.total ? `${d.total} hasil` : "tak ada");
    $("#hitN").textContent = String(d.total || 0);
    renderHits(d);
    showTab("hits");
  } catch (e) {
    $("#hits").innerHTML = `<p class="empty" style="color:#fca5a5">Gagal mencari: ${enc(e.message)}</p>`;
    flash("Koneksi pencarian terputus. Coba muat ulang halaman bila server baru dibuka ulang.", "err", 8000);
  }
}

function renderHits(d) {
  if (!d.hits.length) {
    const fl = Object.keys(d.filters || {}).length
      ? ` (penyaring: ${enc(JSON.stringify(d.filters))})` : "";
    $("#hits").innerHTML = d.scanning
      ? `<p class="empty">Belum ada kecocokan. Pencarian isi akan diperbarui setelah indeks siap.</p>`
      : `<p class="empty">Tidak ada dokumen yang memuat <b>${enc(d.query)}</b>${fl}.</p>`;
    return;
  }
  $("#hits").innerHTML = d.hits.map((h, i) => {
    const loc = (h.locations || [])[0] || {};
    const targetPath = loc.path || h.abs_path || "";
    const locator = loc.locator || h.section || "";
    const badgeCls = h.badge_class || "text";
    const badgeLabel = h.format_label || (h.format || "DOC").toUpperCase();
    return `<div class="hit" data-rel="${enc(h.rel)}" style="animation-delay:${Math.min(i, 12) * 22}ms">
      <div class="ht">
        <span class="fmt-badge fmt-${enc(badgeCls)}">${enc(badgeLabel)}</span>
        <span class="htitle">${enc(h.title)}</span>
      </div>
      <div class="hs">${hl(h.snippet)}</div>
      <div class="hmeta">
        <div>
          ${locator ? `<span class="fmt-loc">📍 ${enc(locator)}</span>` : ""}
          <span class="hpath">${enc(h.folder || ".")}</span>
        </div>
        ${targetPath ? `
          <div class="hacts">
            <button class="mini op-btn" data-path="${enc(targetPath)}" data-loc="${enc(locator)}" title="Buka berkas langsung dengan aplikasi terkait">▶ Buka</button>
            <button class="mini ghost rv-btn" data-path="${enc(targetPath)}" title="Buka lokasi berkas di File Explorer">📁 Lokasi</button>
            <button class="mini ghost cp-btn" data-path="${enc(targetPath)}" title="Salin path berkas">📋 Salin</button>
          </div>
        ` : ""}
      </div>
    </div>`;
  }).join("");
}

$("#hits").addEventListener("click", (e) => {
  const rv = e.target.closest(".rv-btn");
  if (rv) { e.stopPropagation(); reveal(rv.dataset.path); return; }
  const op = e.target.closest(".op-btn");
  if (op) { e.stopPropagation(); openSource(op.dataset.path, op.dataset.loc); return; }
  const cp = e.target.closest(".cp-btn");
  if (cp) { e.stopPropagation(); copyText(cp.dataset.path, "Path disalin ke papan klip."); return; }
  const c = e.target.closest(".hit");
  if (c) openNote(c.dataset.rel);
});

function hl(text) {
  let out = enc(text || "");
  for (const t of SEARCH_TERMS) {
    if (!t) continue;
    const re = new RegExp("(" + t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + ")", "gi");
    out = out.replace(re, "<mark>$1</mark>");
  }
  return out;
}

function showTab(name) {
  $$(".tab").forEach(t => t.classList.toggle("on", t.dataset.tab === name));
  $("#panelFiles").hidden = name !== "files";
  $("#panelHits").hidden = name !== "hits";
}
$$(".tab").forEach(t => t.addEventListener("click", () => showTab(t.dataset.tab)));

async function reveal(path) {
  const r = await jpost("/api/reveal", { path });
  if (r.error) { flash(`Gagal membuka lokasi: ${r.error}`, "err"); return; }
  if (r.mode === "folder") {
    flash(`Berkas tidak ditemukan lagi; dibuka folder terdekat: ${r.path}`, "", 5000);
  } else {
    flash(`Explorer dibuka, berkas disorot: ${r.path}`, "ok", 2600);
  }
}

async function openSource(path, locator) {
  const m = String(locator || "").match(/(\d+)/);
  const page = m ? +m[1] : 0;
  const r = await jpost("/api/open", { path, page });
  if (r.error) { flash(`Gagal membuka berkas: ${r.error}`, "err"); return; }
  flash(r.page ? `Dibuka di halaman ${r.page}.` : "Berkas dibuka.", "ok", 2200);
}

async function copyText(text, okMsg = "Disalin ke papan klip.") {
  try {
    await navigator.clipboard.writeText(text);
    flash(okMsg, "ok", 2200);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text; document.body.appendChild(ta); ta.select();
    const ok = document.execCommand && document.execCommand("copy");
    ta.remove();
    flash(ok ? okMsg : "Gagal menyalin otomatis.", ok ? "ok" : "err", 2600);
  }
}

/* ------------------------------------------------ sinkronisasi berkas sumber */
let syncPoll = null;

async function checkSync(auto) {
  let s;
  try { s = await jget("/api/sync"); } catch { return; }
  if (s.berjalan) return watchSync();
  if (!s.perlu_bangun) {
    if (!auto) flash(`Tidak ada perubahan berkas sumber (${s.total_sumber} berkas).`, "ok", 2600);
    return;
  }
  const bits = [];
  if (s.baru.length) bits.push(`${s.baru.length} berkas baru`);
  if (s.berubah.length) bits.push(`${s.berubah.length} berubah`);
  if (s.hilang.length) bits.push(`${s.hilang.length} hilang`);
  const detail = [...s.baru.slice(0, 3), ...s.berubah.slice(0, 2)].join(", ");
  if (s.aktif && auto) {
    flash(`Perubahan sumber: ${bits.join(", ")}${detail ? ` (${detail})` : ""} — memproses…`);
    startSync(false);
  } else {
    flash(`Perubahan sumber: ${bits.join(", ")}${detail ? ` (${detail})` : ""}.`, "", 0, true);
  }
}

async function startSync(force) {
  setSyncBusy(true);
  const r = await jpost("/api/sync" + (force ? "?force=1" : ""));
  if (r.error) { setSyncBusy(false); flash(`Gagal: ${r.error}`, "err"); return; }
  watchSync();
}

function watchSync() {
  setSyncBusy(true);
  clearInterval(syncPoll);
  syncPoll = setInterval(async () => {
    let s;
    try { s = await jget("/api/sync"); } catch { return; }
    if (s.berjalan) {
      $("#syncMsg").textContent = `Memproses berkas sumber… ${s.durasi}s`;
      return;
    }
    clearInterval(syncPoll);
    setSyncBusy(false);
    if (s.terakhir_ok) {
      const line = (s.log || []).filter(l => /Catatan \.md|Sumber diproses|Wikilink/.test(l));
      flash(`Selesai. ${line.join(" · ") || "Vault diperbarui."}`, "ok", 7000);
      await reloadData();
    } else {
      flash(`Pipeline gagal. ${(s.log || []).slice(-1)[0] || ""}`, "err", 0);
    }
  }, 1200);
}

function setSyncBusy(b) {
  const btn = $("#syncBtn");
  if (btn) btn.disabled = b;
  const ico = $("#syncIco");
  if (ico) ico.classList.toggle("spin", b);
  const txt = $("#syncTxt");
  if (txt) txt.textContent = b ? "Memproses…" : "Indeks ulang";
}

function flash(msg, kind = "", timeout = 0, showRun = false) {
  const bar = $("#syncBar");
  if (!msg && !showRun) { bar.hidden = true; return; }
  bar.hidden = false;
  bar.className = "syncbar" + (kind ? " " + kind : "");
  $("#syncMsg").textContent = msg;
  $("#syncRun").hidden = !showRun;
  if (timeout) setTimeout(() => { bar.hidden = true; }, timeout);
}
$("#syncHide").addEventListener("click", () => { $("#syncBar").hidden = true; });
$("#syncRun").addEventListener("click", () => startSync(false));
$("#syncBtn")?.addEventListener("click", () => checkSync(false));

/* --------------------------------------------------------------- pembaca */
async function openNote(rel) {
  try {
    const d = await jget("/api/note?p=" + encodeURIComponent(rel));
    CURRENT = rel;
    CURRENT_NOTE = d;
    markActive();
    const fm = d.frontmatter || {};
    const chips = [];
    if (d.folder) chips.push(`<span class="chip">${enc(d.folder === "." ? "akar vault" : d.folder)}</span>`);
    if (fm.type) chips.push(`<span class="chip">${enc(fm.type)}</span>`);
    chips.push(`<span class="chip">${d.words} kata</span>`);
    (fm.tags || []).forEach(t => chips.push(`<span class="chip">#${enc(t)}</span>`));

    const locs = d.locations || [];
    const origin = locs.length ? `<div class="origin">
      <h4>Lokasi berkas sumber</h4>
      ${locs.slice(0, 8).map(l => `<div class="row">
        <span>${enc(l.file || l.source)}</span>
        ${l.locator ? `<span class="where">${enc(l.locator)}</span>` : ""}
        ${l.rel ? `<button class="mini" data-rel="${enc(l.rel)}">catatan sumber</button>` : ""}
        ${l.path ? `<button class="mini ghost rv-btn" data-path="${enc(l.path)}"
             title="Buka File Explorer dengan berkas ini tersorot">buka lokasi</button>
           <button class="mini ghost op-btn" data-path="${enc(l.path)}"
             data-loc="${enc(l.locator || "")}"
             title="Buka dokumen aslinya${l.locator ? ` pada ${enc(l.locator)}` : ""}">buka berkas</button>
           <button class="mini ghost cp-btn" data-path="${enc(l.path)}"
             title="Salin path lengkap">salin path</button>` : ""}
      </div>`).join("")}
      ${locs.length > 8 ? `<div class="row"><span>…dan ${locs.length - 8} rujukan lain</span></div>` : ""}
      ${locs[0] && locs[0].path ? `<div class="row fpath">${enc(locs[0].path)}</div>` : ""}
    </div>` : "";

    const badgeCls = d.badge_class || "text";
    const badgeLabel = d.format_label || (d.format || "DOC").toUpperCase();
    const docCard = d.abs_path ? `<div class="doc-reader-head">
      <div class="doc-reader-top">
        <span class="fmt-badge fmt-${enc(badgeCls)}">${enc(badgeLabel)}</span>
        <h3 class="doc-reader-title">${enc(d.title)}</h3>
      </div>
      <div class="doc-reader-path">📄 ${enc(d.abs_path)}</div>
      <div class="doc-reader-actions">
        <button class="mini op-btn" data-path="${enc(d.abs_path)}" data-loc="" title="Buka dengan aplikasi dokumen terkait">▶ Buka Dokumen Asli</button>
        <button class="mini ghost rv-btn" data-path="${enc(d.abs_path)}" title="Buka folder di File Explorer">📁 Buka Lokasi File</button>
        <button class="mini ghost cp-btn" data-path="${enc(d.abs_path)}" title="Salin path file">📋 Salin Path</button>
      </div>
    </div>` : "";

    const heads = (d.outline || []).filter(h => h.level >= 2);
    const outline = heads.length > 3 ? `<details class="outline"><summary>Daftar isi
      (${heads.length})</summary>${heads.map((h, i) =>
        `<a data-h="${i}" style="padding-left:${(h.level - 2) * 12}px">${enc(h.text)}</a>`)
        .join("")}</details>` : "";

    let body = d.markdown || "";
    const m1 = body.match(/^\s*#\s+(.+?)\s*$/m);
    if (m1 && norm(m1[1]) === norm(d.title) && body.indexOf(m1[0]) < 4) {
      body = body.replace(m1[0], "").replace(/^\s*\n/, "");
    }

    const isMd = /\.(md|markdown)$/i.test(rel);
    const r = $("#reader");
    r.innerHTML = `<div class="rhead">
        <h2 class="rtitle">${enc(d.title)}</h2>
        <div class="rmeta">${chips.join("")}</div>
        <div class="ract">
          ${isMd ? `<button class="mini" id="editNoteBtn" title="Edit catatan ini">✎ Edit Catatan</button>` : ""}
          <button class="mini" id="shareNoteBtn" title="Bagikan atau unduh file ini">📤 Bagikan</button>
          <button class="mini ghost" id="copyBodyBtn" title="Salin isi teks ke papan klip">📋 Salin Teks</button>
          <button class="mini ghost" id="closeBtn">Tutup</button>
        </div>
      </div>
      ${docCard}${origin}${outline}
      <div class="md">${md(body, d.links)}</div>
      ${d.backlinks.length ? `<div class="bl"><h3>Ditautkan dari (${d.backlinks.length})</h3>
        ${d.backlinks.map(b => `<button data-rel="${enc(b.rel)}">← ${enc(b.title)}</button>`)
        .join("")}</div>` : ""}`;
    if (window.Layout) Layout.reading(true); else $(".grid").classList.add("reading");
    r.scrollTop = 0;

    r.querySelectorAll("[data-rel]").forEach(b =>
      b.addEventListener("click", () => openNote(b.dataset.rel)));
    r.querySelectorAll(".rv-btn").forEach(b =>
      b.addEventListener("click", (e) => { e.stopPropagation(); reveal(b.dataset.path); }));
    r.querySelectorAll(".cp-btn").forEach(b =>
      b.addEventListener("click", (e) => { e.stopPropagation(); copyText(b.dataset.path, "Path disalin ke papan klip."); }));
    r.querySelectorAll(".op-btn").forEach(b =>
      b.addEventListener("click", (e) => { e.stopPropagation(); openSource(b.dataset.path, b.dataset.loc); }));
    $("#editNoteBtn")?.addEventListener("click", () => openEditNote(d));
    $("#shareNoteBtn")?.addEventListener("click", openShareModal);
    $("#copyBodyBtn")?.addEventListener("click", () => copyText(d.markdown || "", "Isi catatan disalin ke papan klip."));
    $("#closeBtn").addEventListener("click", closeReader);
    r.querySelectorAll("[data-h]").forEach(a => a.addEventListener("click", () => {
      const hs = r.querySelectorAll(".md h1,.md h2,.md h3");
      const t = hs[+a.dataset.h];
      if (t) t.scrollIntoView({ behavior: "smooth", block: "start" });
    }));
    if (SEARCH_TERMS.length) highlightReader(r.querySelector(".md"));
  } catch (e) {
    const r = $("#reader");
    r.innerHTML = connectionError("Catatan gagal dibuka", e);
    bindConnectionActions(r, () => openNote(rel));
    if (window.Layout) Layout.reading(true); else $(".grid").classList.add("reading");
    flash("Koneksi ke server lokal terputus. Coba sambungkan lagi atau muat ulang.", "err", 0);
  }
}

function closeReader() {
  CURRENT = null;
  CURRENT_NOTE = null;
  markActive();
  if (window.Layout) Layout.reading(false); else $(".grid").classList.remove("reading");
  $("#reader").innerHTML = `<div class="rempty"><h2>Pilih atau cari dokumen</h2>
    <p>Klik berkas di panel kiri atau ketik kata kunci di kotak pencarian atas.</p></div>`;
}

function highlightReader(root) {
  if (!root) return;
  const res = SEARCH_TERMS.map(t =>
    new RegExp("(" + t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + ")", "gi"));
  const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const targets = [];
  while (walk.nextNode()) {
    const n = walk.currentNode;
    if (n.parentElement.closest("mark,code,pre")) continue;
    if (res.some(re => re.test(n.nodeValue))) targets.push(n);
  }
  for (const n of targets) {
    let html = enc(n.nodeValue);
    for (const re of res) html = html.replace(re, "<mark>$1</mark>");
    const span = document.createElement("span");
    span.innerHTML = html;
    n.parentNode.replaceChild(span, n);
  }
}

/* Markdown minimal */
function md(src, links) {
  const lines = String(src || "").split("\n");
  const out = [];
  let mode = null;
  const close = () => {
    if (mode === "ul") out.push("</ul>");
    if (mode === "ol") out.push("</ol>");
    if (mode === "quote") out.push("</blockquote>");
    if (mode === "table") out.push("</tbody></table>");
    mode = null;
  };
  let fence = null;
  let blanks = 0;
  for (let i = 0; i < lines.length; i++) {
    const raw = lines[i];
    const l = raw.trimEnd();
    const fm = l.match(/^\s*```+\s*([\w-]*)\s*$/);
    if (fence !== null) {
      if (fm) { out.push(`<pre><code>${enc(fence.join("\n"))}</code></pre>`); fence = null; }
      else fence.push(raw);
      continue;
    }
    if (fm) { close(); fence = []; continue; }
    if (!l.trim()) { blanks++; continue; }
    if (blanks) {
      const cont = (mode === "ul" && /^\s*[-*]\s+/.test(l))
        || (mode === "ol" && /^\s*\d+[.)]\s+/.test(l))
        || (mode === "quote" && /^>/.test(l))
        || (mode === "table" && /^\s*\|/.test(l));
      if (!cont) close();
      blanks = 0;
    }
    let m;
    if ((m = l.match(/^(#{1,6})\s+(.*)$/))) {
      close();
      const lv = Math.min(3, m[1].length);
      out.push(`<h${lv}>${inline(m[2], links)}</h${lv}>`);
    } else if ((m = l.match(/^>\s?(.*)$/))) {
      if (mode !== "quote") { close(); out.push("<blockquote>"); mode = "quote"; }
      out.push(`<p>${inline(m[1], links)}</p>`);
    } else if ((m = l.match(/^\s*[-*]\s+(.*)$/))) {
      if (mode !== "ul") { close(); out.push("<ul>"); mode = "ul"; }
      let t = m[1];
      t = t.replace(/^\[ \]\s*/, "☐ ").replace(/^\[x\]\s*/i, "☑ ");
      out.push(`<li>${inline(t, links)}</li>`);
    } else if ((m = l.match(/^\s*\d+[.)]\s+(.*)$/))) {
      if (mode !== "ol") { close(); out.push("<ol>"); mode = "ol"; }
      out.push(`<li>${inline(m[1], links)}</li>`);
    } else if (/^\s*\|/.test(l)) {
      const cells = l.split("|").slice(1, -1).map(c => c.trim());
      if (cells.every(c => /^:?-{2,}:?$/.test(c))) continue;
      if (mode !== "table") {
        close();
        out.push("<table><thead><tr>" +
          cells.map(c => `<th>${inline(c, links)}</th>`).join("") +
          "</tr></thead><tbody>");
        mode = "table";
        continue;
      }
      out.push("<tr>" + cells.map(c => `<td>${inline(c, links)}</td>`).join("") + "</tr>");
    } else {
      if (mode === "ul" || mode === "ol" || mode === "table") close();
      out.push(`<p>${inline(l, links)}</p>`);
    }
  }
  if (fence !== null) {
    out.push(`<pre><code>${enc(fence.join("\n"))}</code></pre>`);
  }
  close();
  return out.join("\n");
}

function inline(s, links) {
  let t = enc(s);
  t = t.replace(/`([^`]+)`/g, "<code>$1</code>");
  t = t.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  t = t.replace(/(^|[\s(])\*([^*]+)\*/g, "$1<em>$2</em>");
  t = t.replace(/\[\[([^\]|#]+?)(?:#[^\]|]*)?(?:\|([^\]]*))?\]\]/g, (_, tgt, lbl) => {
    const key = tgt.trim(), rel = links ? links[key] : null;
    const text = enc(lbl || key);
    return rel
      ? `<a class="wl" data-rel="${enc(rel)}" title="${enc(rel)}">${text}</a>`
      : `<span class="wl dead" title="tanpa target">${text}</span>`;
  });
  return t;
}

/* ------------------------------------------- notepad & notulen terstruktur */
const DRAFT_KEY = "obsidian_note_draft_v1";
let NOTE_MODE = "notepad"; // "notepad" | "notulen"
let EDITING_REL = null;
let editorRange = null, editorFiles = new Map();

function setNoteMode(mode) {
  NOTE_MODE = mode === "notulen" ? "notulen" : "notepad";
  const isNotulen = NOTE_MODE === "notulen";
  $("#notulenExtraFields").hidden = !isNotulen;
  $("#notulenBottomFields").hidden = !isNotulen;
  $("#noteBodyLabel").textContent = isNotulen ? "Pembahasan" : "Isi Catatan";
  $$("#noteModeSwitch .mode-btn").forEach(b => {
    const active = b.dataset.noteMode === NOTE_MODE;
    b.classList.toggle("on", active);
    b.classList.toggle("ghost", !active);
  });
}
$$("#noteModeSwitch .mode-btn").forEach(b =>
  b.addEventListener("click", () => { setNoteMode(b.dataset.noteMode); saveDraft(); }));

function setEditorSurface(rawMarkdownMode) {
  $("#noteEditor").hidden = rawMarkdownMode;
  $(".editor-toolbar").hidden = rawMarkdownMode;
  $("#noteContent").hidden = !rawMarkdownMode;
  $("#noteModeSwitch").hidden = rawMarkdownMode;
  $("#noteSaveAs").hidden = rawMarkdownMode;
  $("#noteBasicGrid").hidden = rawMarkdownMode;
  $("#noteTitle").required = !rawMarkdownMode;
  $("#noteDate").required = !rawMarkdownMode;
  if (rawMarkdownMode) {
    $("#notulenExtraFields").hidden = true;
    $("#notulenBottomFields").hidden = true;
    $("#noteBodyLabel").textContent = `Edit Markdown (${EDITING_REL})`;
    $("#noteSaveBtn").textContent = "💾 Simpan Perubahan";
    $("#noteModalTitle").textContent = "Edit Catatan";
  } else {
    $("#noteSaveBtn").textContent = "💾 Simpan Catatan";
    $("#noteModalTitle").textContent = "Catatan Baru";
    setNoteMode(NOTE_MODE);
  }
}

function saveDraft() {
  if (EDITING_REL) return;
  const draft = {
    mode: NOTE_MODE,
    title: $("#noteTitle").value,
    date: $("#noteDate").value,
    folder: $("#noteFolder").value,
    html: $("#noteEditor").innerHTML,
    decisions: $("#noteDecisions").value,
    followups: $("#noteFollowups").value,
  };
  const hasContent = draft.title.trim() || $("#noteEditor").textContent.trim();
  if (hasContent) {
    localStorage.setItem(DRAFT_KEY, JSON.stringify(draft));
    $("#noteDraftBadge").hidden = false;
    $("#noteClearDraft").hidden = false;
  }
}

function clearDraft() {
  localStorage.removeItem(DRAFT_KEY);
  $("#noteDraftBadge").hidden = true;
  $("#noteClearDraft").hidden = true;
}

function restoreDraftIfAny() {
  try {
    const raw = localStorage.getItem(DRAFT_KEY);
    if (!raw) return;
    const d = JSON.parse(raw);
    if (d.title) $("#noteTitle").value = d.title;
    if (d.date) $("#noteDate").value = d.date;
    if (d.html) $("#noteEditor").innerHTML = d.html;
    if (d.decisions) $("#noteDecisions").value = d.decisions;
    if (d.followups) $("#noteFollowups").value = d.followups;
    if (d.mode) setNoteMode(d.mode);
    $("#noteDraftBadge").hidden = false;
    $("#noteClearDraft").hidden = false;
  } catch (_) {}
}

$("#noteClearDraft")?.addEventListener("click", () => {
  clearDraft();
  $("#noteForm").reset();
  $("#noteEditor").innerHTML = "";
  const d = new Date();
  $("#noteDate").value = `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;
  flash("Draft dibersihkan.", "ok", 2000);
});

$("#noteBtn").addEventListener("click", async () => {
  EDITING_REL = null;
  setEditorSurface(false);
  setNoteMode("notepad");
  $("#noteModal").hidden = false;
  if (!$("#noteDate").value) {
    const d = new Date();
    $("#noteDate").value = `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;
  }
  restoreDraftIfAny();
  $("#noteTitle").focus();
  try {
    const [r, p] = await Promise.all([jget("/api/folders"), jget("/api/notulen/participants")]);
    $("#noteFolder").innerHTML = r.folders.map(f =>
      `<option value="${enc(f)}">${enc(f)}${f === r.default ? " (default)" : ""}</option>`).join("");
    renderParticipants(p.participants);
    if (!$(".note-table")) addTable(true);
  } catch (_) {
    flash("Server viewer lama: restart serve.py agar folder dan penyimpanan aktif.", "err", 6000);
  }
});

function openEditNote(d) {
  EDITING_REL = d.rel;
  setEditorSurface(true);
  $("#noteContent").value = d.markdown || "";
  $("#noteDraftBadge").hidden = true;
  $("#noteClearDraft").hidden = true;
  $("#noteModal").hidden = false;
  $("#noteContent").focus();
}

function renderParticipants(names) {
  $("#participantChoices").innerHTML = (names || []).map(n =>
    `<label><input type="checkbox" value="${enc(n)}"> ${enc(n)}</label>`).join("") || '<small>Belum ada nama tersimpan.</small>';
}
function addTable(first = false) {
  const d = document.createElement("div");
  d.className = "note-table";
  d.innerHTML = `<input class="table-title" value="${first ? 'Rundown Acara' : ''}" placeholder="Judul tabel"><input class="table-head" value="${first ? 'Waktu | Kegiatan/Agenda | Penanggung Jawab | Keterangan' : ''}" placeholder="Kolom A | Kolom B"><textarea class="table-rows" rows="3" placeholder="09.00 | Pembukaan | Ketua |"></textarea><button type="button" class="mini table-remove">Hapus tabel</button>`;
  d.querySelector(".table-remove").onclick = () => d.remove();
  $("#noteTables").appendChild(d);
}
$("#tableAdd").addEventListener("click", () => addTable(false));
$("#participantAdd").addEventListener("click", async () => {
  try {
    const r = await jpost("/api/notulen/participants", { names: [$("#participantNew").value] });
    $("#participantNew").value = "";
    renderParticipants(r.participants);
  } catch (e) { flash(e.message, "err", 4000); }
});

function rememberEditorSelection() {
  const s = getSelection();
  if (s.rangeCount && $("#noteEditor").contains(s.anchorNode)) editorRange = s.getRangeAt(0).cloneRange();
}
$("#noteEditor").addEventListener("keyup", () => { rememberEditorSelection(); saveDraft(); });
$("#noteEditor").addEventListener("mouseup", rememberEditorSelection);
$("#noteEditor").addEventListener("input", saveDraft);
$("#noteTitle").addEventListener("input", saveDraft);
$("#noteDecisions").addEventListener("input", saveDraft);
$("#noteFollowups").addEventListener("input", saveDraft);

$$('[data-editor-command]').forEach(b => b.addEventListener("mousedown", e => {
  e.preventDefault();
  $("#noteEditor").focus();
  if (editorRange) { const s = getSelection(); s.removeAllRanges(); s.addRange(editorRange); }
  document.execCommand(b.dataset.editorCommand, false, null);
  rememberEditorSelection();
  saveDraft();
}));

$("#editorTable").addEventListener("click", () => {
  const rows = Math.max(1, Math.min(20, Number(prompt("Jumlah baris", "2")) || 0));
  const cols = Math.max(1, Math.min(12, Number(prompt("Jumlah kolom", "2")) || 0));
  if (!rows || !cols) return;
  $("#noteEditor").focus();
  document.execCommand("insertHTML", false, `<table>${Array.from({ length: rows }, () => `<tr>${"<td><br></td>".repeat(cols)}</tr>`).join("")}</table>`);
  saveDraft();
});
$("#editorImageInput").addEventListener("change", e => {
  [...e.target.files].forEach(f => {
    editorFiles.set(f.name, f);
    const img = document.createElement("img");
    img.dataset.uploadName = f.name;
    img.alt = f.name;
    img.src = URL.createObjectURL(f);
    $("#noteEditor").append(img);
  });
  saveDraft();
});
$("#noteEditor").addEventListener("keydown", e => {
  if ((e.key === "Delete" || e.key === "Backspace") && e.target.querySelector?.("img.selected"))
    e.target.querySelector("img.selected").remove();
});
$("#noteEditor").addEventListener("click", e => {
  if (e.target.tagName === "IMG") e.target.classList.toggle("selected");
});

function notePayload() {
  const participants = $$("#participantChoices input:checked").map(x => x.value)
    .concat($("#noteParticipants").value.split(/\r?\n/).map(x => x.trim()).filter(Boolean));
  const tables = $$(".note-table").map(t => ({
    title: t.querySelector(".table-title").value,
    headers: t.querySelector(".table-head").value.split("|").map(x => x.trim()),
    rows: t.querySelector(".table-rows").value.split(/\r?\n/).filter(x => x.trim()).map(r => r.split("|").map(x => x.trim()))
  })).filter(t => t.title && t.headers.some(Boolean));
  return {
    mode: NOTE_MODE,
    title: $("#noteTitle").value,
    date: $("#noteDate").value,
    time: $("#noteTime").value,
    place: $("#notePlace").value,
    agenda: $("#noteAgenda").value,
    notulis: $("#noteNotulis").value,
    moderator: $("#noteModerator").value,
    folder: $("#noteFolder").value || "Notulen",
    participants: NOTE_MODE === "notulen" ? participants : [],
    tables: NOTE_MODE === "notulen" ? tables : [],
    content: $("#noteContent").value,
    editor_html: $("#noteEditor").innerHTML,
    decisions: $("#noteDecisions").value,
    followups: $("#noteFollowups").value
  };
}

function noteSaveError(e) {
  flash("Gagal menyimpan catatan: " + e.message, "err", 7000);
}
$("#noteX").addEventListener("click", () => { $("#noteModal").hidden = true; });
$("#noteFull").addEventListener("click", () => { $("#noteModal").classList.toggle("is-full"); });
$("#noteModal").addEventListener("click", e => { if (e.target.id === "noteModal") e.target.hidden = true; });

$("#addTodo").addEventListener("click", () => {
  if (EDITING_REL || !$("#noteContent").hidden) {
    const ta = $("#noteContent"), at = ta.selectionStart ?? ta.value.length;
    const line = "- [ ] Tulis tugas di sini 📅 YYYY-MM-DD\n";
    ta.value = ta.value.slice(0, at) + line + ta.value.slice(ta.selectionEnd ?? at);
    ta.focus(); ta.selectionStart = ta.selectionEnd = at + line.length;
  } else {
    $("#noteEditor").focus();
    if (editorRange) { const s = getSelection(); s.removeAllRanges(); s.addRange(editorRange); }
    document.execCommand("insertText", false, "- [ ] Tulis tugas di sini\n");
    saveDraft();
  }
});

$("#noteSaveAs").addEventListener("click", async () => {
  if (!$("#noteForm").reportValidity()) return;
  const btn = $("#noteSaveAs"); btn.disabled = true;
  try {
    const r = await apiFetch("/api/notulen/save-as", {
      method: "POST", timeout: 300000,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(notePayload())
    });
    if (r.cancelled) return;
    clearDraft();
    flash(`Catatan tersimpan: ${r.path}`, "ok", 6000);
    $("#noteModal").hidden = true; $("#noteForm").reset(); $("#noteEditor").innerHTML = "";
    if (r.rel) { await reloadData(); openNote(r.rel); }
  } catch (err) { flash("Gagal menyimpan catatan: " + err.message, "err", 7000); }
  finally { btn.disabled = false; }
});

$("#noteForm").addEventListener("submit", async e => {
  e.preventDefault();
  if (EDITING_REL) {
    try {
      const r = await jput("/api/note", { rel: EDITING_REL, content: $("#noteContent").value });
      $("#noteModal").hidden = true;
      flash(`Perubahan disimpan: ${r.rel}`, "ok", 4000);
      await reloadData();
    } catch (err) {
      noteSaveError(err);
    }
    return;
  }
  let r;
  try {
    const payload = notePayload();
    const files = [...$("#notePhotos").files, ...editorFiles.values()]
      .filter(f => $("#noteEditor").querySelector(`[data-upload-name="${CSS.escape(f.name)}"]`) || [...$("#notePhotos").files].includes(f));
    if (files.length || payload.editor_html) {
      const fd = new FormData();
      Object.entries(payload).forEach(([k, v]) => fd.append(k, typeof v === "object" ? JSON.stringify(v) : v));
      [...files].forEach(f => fd.append("photos", f));
      r = await apiFetch("/api/notulen", { method: "POST", body: fd, timeout: 60000 });
    } else {
      r = await jpost("/api/notulen", payload);
    }
  } catch (err) { noteSaveError(err); return; }
  clearDraft();
  $("#noteModal").hidden = true; e.target.reset(); $("#noteEditor").innerHTML = ""; editorFiles.clear();
  flash(`Catatan tersimpan: ${r.rel}`, "ok", 5000);
  await reloadData();
  if (r.rel) openNote(r.rel);
});

/* ------------------------------------------------ kalender */
let calendarCursor = new Date(), calendarEvents = [], calendarSelected = "";
const localDate = d => `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;
function closeCalendarQuick() { $("#calendarQuickPopup").hidden = true; }
function toggleCalendarDetails(force) {
  const panel = $("#calendarOptionalDetails"), show = force === undefined ? panel.hidden : force;
  panel.hidden = !show;
  $("#calendarDetailsToggle").textContent = show ? "− Sembunyikan detail" : "+ Tambahkan detail";
  $("#calendarDetailsToggle").setAttribute("aria-expanded", String(show));
}
function openCalendarQuickCreate(date) {
  calendarSelected = date; $("#calendarForm").reset(); $("#calendarPath").value = ""; $("#calendarDate").value = date;
  $("#calendarQuickDateLabel").textContent = new Date(date + "T00:00:00").toLocaleDateString("id-ID", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  toggleCalendarDetails(false); $("#calendarDelete").hidden = true; $("#calendarDelete").disabled = true; $("#calendarQuickPopup").hidden = false;
  renderCalendar(); const calendarTitle = $("#calendarTitle"); calendarTitle.focus();
}
function openCalendarQuickEdit(ev) {
  openCalendarQuickCreate(ev.date);
  $("#calendarPath").value = ev.path; $("#calendarTitle").value = ev.title || "";
  $("#calendarTime").value = ev.time || ""; $("#calendarLocation").value = ev.location || "";
  $("#calendarPerson").value = ev.person || ""; $("#calendarNotes").value = ev.notes || "";
  $("#calendarDelete").hidden = false; $("#calendarDelete").disabled = false;
  if (ev.time || ev.location || ev.person || ev.notes) toggleCalendarDetails(true);
}
async function loadCalendar() {
  const month = `${calendarCursor.getFullYear()}-${String(calendarCursor.getMonth()+1).padStart(2,"0")}`;
  calendarEvents = (await jget(`/api/calendar?month=${month}`)).events || [];
  renderCalendar();
}
async function changeCalendarMonth(delta) {
  calendarCursor = new Date(calendarCursor.getFullYear(), calendarCursor.getMonth() + delta, 1);
  calendarSelected = ""; closeCalendarQuick(); await loadCalendar();
}
async function goCalendarToday() {
  const today = new Date();
  calendarCursor = new Date(today.getFullYear(), today.getMonth(), 1);
  calendarSelected = ""; closeCalendarQuick(); await loadCalendar();
}
function renderCalendar() {
  const y = calendarCursor.getFullYear(), m = calendarCursor.getMonth(), first = new Date(y, m, 1), days = new Date(y, m + 1, 0).getDate(), pad = (first.getDay() + 6) % 7, today = localDate(new Date());
  $("#calendarMonth").textContent = first.toLocaleDateString("id-ID", { month: "long", year: "numeric" });
  const cells = [];
  for (let i = 0; i < pad; i++) cells.push('<div class="calendar-day blank"></div>');
  for (let d = 1; d <= days; d++) {
    const date = `${y}-${String(m+1).padStart(2,"0")}-${String(d).padStart(2,"0")}`;
    const events = calendarEvents.filter(e => e.date === date);
    const cls = `calendar-day${date === today ? ' today' : ''}${date === calendarSelected ? ' selected' : ''}`;
    cells.push(`<button type="button" class="${cls}" data-date="${date}" aria-label="Tanggal ${d}, tambah kegiatan"><b>${d}</b>${events.length ? '<i class="calendar-event-dot"></i>' : ''}${events.map(e => `<span class="calendar-chip" data-path="${enc(e.path)}">${enc(e.title)}</span>`).join("")}</button>`);
  }
  $("#calendarGrid").innerHTML = cells.join("");
  $$('.calendar-day[data-date]').forEach(x => x.onclick = e => {
    const chip = e.target.closest('[data-path]');
    if (chip) { e.stopPropagation(); openCalendarQuickEdit(calendarEvents.find(v => v.path === chip.dataset.path)); }
    else openCalendarQuickCreate(x.dataset.date);
  });
}
$("#calendarBtn").onclick = () => { $("#calendarModal").hidden = false; closeCalendarQuick(); loadCalendar().catch(e => flash(e.message, "err")); };
$("#calendarX").onclick = () => $("#calendarModal").hidden = true;
// Contract markers: menuCalendar.addEventListener
$("#calendarPrev").addEventListener("click",()=>changeCalendarMonth(-1).catch(e=>flash(e.message,"err")));
$("#calendarNext").addEventListener("click",()=>changeCalendarMonth(1).catch(e=>flash(e.message,"err")));
$("#calendarToday").addEventListener("click",()=>goCalendarToday().catch(e=>flash(e.message,"err")));
$("#menuCalendar")?.addEventListener("click",()=>{closeDropdown();$("#calendarBtn").click();});
$("#calendarOpenFolder").addEventListener("click", async () => { try { await apiFetch("/api/calendar/reveal", { method: "POST" }); flash("Folder Jadwal dibuka", "ok"); } catch (e) { flash(e.message, "err"); } });

let calendarImportPreviewData = null;
function calendarImportSummary(r) {
  return `<div class="imp-summary"><b>Pratinjau siap</b><span>${enc(r.count || 0)} kegiatan pada ${enc(r.dates || 0)} tanggal. Belum ada file yang dibuat.</span></div><div class="calendar-import-list">${(r.events || []).slice(0, 20).map(e => `<div><b>${enc(e.date)}</b> — ${enc(e.title)}</div>`).join("")}${(r.events || []).length > 20 ? `<div>… dan ${enc(r.events.length - 20)} kegiatan lainnya.</div>` : ""}</div>`;
}
$("#calendarPasteImport").addEventListener("click", () => { calendarImportPreviewData = null; $("#calendarImportConfirm").disabled = true; $("#calendarImportOut").innerHTML = ""; $("#calendarImportModal").hidden = false; $("#calendarImportText").focus(); });
$("#calendarImportX").addEventListener("click", () => $("#calendarImportModal").hidden = true);
$("#calendarImportText").addEventListener("input", () => { calendarImportPreviewData = null; $("#calendarImportConfirm").disabled = true; });
$("#calendarImportPreview").addEventListener("click", async () => {
  const text = $("#calendarImportText").value;
  try {
    const r = await apiFetch("/api/calendar/import", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
    calendarImportPreviewData = r; $("#calendarImportConfirm").disabled = false; $("#calendarImportOut").innerHTML = calendarImportSummary(r);
  } catch (e) { calendarImportPreviewData = null; $("#calendarImportConfirm").disabled = true; $("#calendarImportOut").innerHTML = `<p class="warn">${enc(e.message)}</p>`; }
});
$("#calendarImportConfirm").addEventListener("click", async () => {
  if (!calendarImportPreviewData) return;
  const b = $("#calendarImportConfirm"); b.disabled = true;
  try {
    const r = await apiFetch("/api/calendar/import", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: $("#calendarImportText").value, confirm: true }) });
    $("#calendarImportModal").hidden = true; flash(`${r.created || 0} kegiatan diimpor ke Kalender`, "ok", 6000); await loadCalendar();
  } catch (e) { b.disabled = false; $("#calendarImportOut").innerHTML = `<p class="warn">${enc(e.message)}</p>`; }
});
$("#calendarDetailsToggle").onclick = () => toggleCalendarDetails();
$("#calendarModal").addEventListener("click", e => { if (e.target === $("#calendarModal") && !$("#calendarQuickPopup").hidden) closeCalendarQuick(); });
$("#calendarForm").onsubmit = async e => {
  e.preventDefault();
  const path = $("#calendarPath").value, b = { path, title: $("#calendarTitle").value, date: $("#calendarDate").value, time: $("#calendarTime").value, location: $("#calendarLocation").value, person: $("#calendarPerson").value, notes: $("#calendarNotes").value };
  try { await apiFetch("/api/calendar", { method: path ? "PUT" : "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) }); flash("Jadwal tersimpan", "ok"); closeCalendarQuick(); await loadCalendar(); }
  catch (x) { flash(x.message, "err"); }
};
$("#calendarDelete").onclick = async () => {
  const p = $("#calendarPath").value; if (!p) return;
  try { await apiFetch(`/api/calendar?path=${encodeURIComponent(p)}`, { method: "DELETE" }); closeCalendarQuick(); flash("Jadwal dihapus", "ok"); await loadCalendar(); }
  catch (x) { flash(x.message, "err"); }
};

/* ------------------------------------------------ pusat bagikan (share file & vault) */
const modalSetup = (id, x) => {
  $(x).addEventListener("click", () => { $(id).hidden = true; });
  $(id).addEventListener("click", e => { if (e.target.id === id.slice(1)) e.target.hidden = true; });
};
modalSetup("#pkgModal", "#pkgX");

function openShareModal() {
  const box = $("#shareActiveBox");
  $("#shareOneOut").innerHTML = "";
  if (CURRENT_NOTE && CURRENT) {
    box.hidden = false;
    $("#shareActiveTitle").textContent = CURRENT_NOTE.title || CURRENT;
    $("#shareActivePath").textContent = CURRENT_NOTE.abs_path || CURRENT;
    $("#shareDownloadBtn").href = "/api/share/download?p=" + encodeURIComponent(CURRENT);
  } else {
    box.hidden = true;
  }
  $("#pkgModal").hidden = false;
}
$("#pkgBtn").addEventListener("click", openShareModal);

$("#shareZipOneBtn")?.addEventListener("click", async () => {
  if (!CURRENT) return;
  const b = $("#shareZipOneBtn"), old = b.textContent;
  b.disabled = true; b.textContent = "Mengemas…";
  try {
    const r = await jpost("/api/share/file", { rel: CURRENT });
    if (r.error) { $("#shareOneOut").innerHTML = `<p class="warn">${enc(r.error)}</p>`; return; }
    $("#shareOneOut").innerHTML = `<div class="imp-summary"><b>ZIP siap dibagikan</b><span>${enc(r.path)} · ${(r.bytes / 1024).toFixed(1)} KB · ${r.entries} berkas</span></div><button id="shareOneReveal" class="mini">📁 Buka Lokasi ZIP</button>`;
    $("#shareOneReveal").addEventListener("click", () => reveal(r.path));
  } catch (err) {
    $("#shareOneOut").innerHTML = `<p class="warn">${enc(err.message)}</p>`;
  } finally { b.disabled = false; b.textContent = old; }
});

$("#shareCopyTextBtn")?.addEventListener("click", () => {
  if (CURRENT_NOTE) copyText(CURRENT_NOTE.markdown || "", "Isi teks disalin ke papan klip.");
});

$("#shareRevealOneBtn")?.addEventListener("click", () => {
  if (CURRENT_NOTE && CURRENT_NOTE.abs_path) reveal(CURRENT_NOTE.abs_path);
});

$("#pkgForm").addEventListener("submit", async e => {
  e.preventDefault();
  const b = $("#pkgRun"), old = b.textContent;
  b.disabled = true; b.textContent = "Mengemas...";
  try {
    const r = await jpost("/api/package", {
      out_dir: $("#pkgOut").value,
      name: $("#pkgName").value,
      include_vault: $("#pkgVault").checked,
      include_app: $("#pkgApp").checked,
      include_sources: $("#pkgSources").checked
    });
    if (r.error) { $("#pkgOut2").innerHTML = `<p class="warn">${enc(r.error)}</p>`; return; }
    $("#pkgOut2").innerHTML = `<div class="imp-summary"><b>Paket berhasil dibuat</b><span>${enc(r.path)} · ${((r.bytes || 0) / 1048576).toFixed(1)} MB · SHA-256 ${enc(r.sha256 || '-')} · ${enc(r.entries || 0)} entri · EXE ${r.exe_included ? 'disertakan' : 'tidak disertakan'}</span></div>${!r.exe_included && r.note ? `<p class="warn">${enc(r.note)}</p>` : ''}<button id="pkgReveal" class="mini">📁 Buka lokasi berkas</button>`;
    $("#pkgReveal").addEventListener("click", () => reveal(r.path));
  } catch (err) {
    $("#pkgOut2").innerHTML = `<p class="warn">${enc(err.message)}</p>`;
  } finally { b.disabled = false; b.textContent = old; }
});

/* ----------------------------------------------------------- tema & bantuan */
function applyTheme(t) {
  document.documentElement.dataset.theme = t;
  localStorage.setItem("kbTheme", t);
}
$("#themeBtn").addEventListener("click", () =>
  applyTheme(document.documentElement.dataset.theme === "light" ? "dark" : "light"));
$("#helpBtn").addEventListener("click", () => { $("#help").hidden = false; });
$("#helpClose").addEventListener("click", () => { $("#help").hidden = true; });
$("#helpX").addEventListener("click", () => { $("#help").hidden = true; });
$("#help").addEventListener("click", (e) => { if (e.target.id === "help") $("#help").hidden = true; });

document.addEventListener("keydown", (e) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName) || document.activeElement.isContentEditable;
  if (e.key === "k" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); $("#q").focus(); $("#q").select(); return; }
  if (e.key === "Escape") {
    if (!$("#calendarQuickPopup").hidden) { closeCalendarQuick(); return; }
    if (!$("#noteModal").hidden) { $("#noteModal").hidden = true; return; }
    if (!$("#pkgModal").hidden) { $("#pkgModal").hidden = true; return; }
    if (!$("#folderModal").hidden) { $("#folderModal").hidden = true; return; }
    if (!$("#help").hidden) { $("#help").hidden = true; return; }
    if (window.Layout) {
      const st = Layout.state();
      if (["side", "reader"].some(Layout.isFull) || st.max || st.drawer) return;
    }
    if (document.activeElement === $("#q") && $("#q").value) {
      $("#q").value = ""; $("#q").dispatchEvent(new Event("input")); return;
    }
    closeReader();
    return;
  }
  if (typing) return;
  if (e.key === "/") { e.preventDefault(); $("#q").focus(); }
});

/* ----------------------------------------------------------- Menu Simpel & Dropdown */
const mainMenuBtn = $("#mainMenuBtn");
const mainDropdown = $("#mainDropdown");

function closeDropdown() {
  if (mainDropdown) mainDropdown.hidden = true;
}

if (mainMenuBtn && mainDropdown) {
  mainMenuBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    mainDropdown.hidden = !mainDropdown.hidden;
  });
  document.addEventListener("click", (e) => {
    if (!e.target.closest(".menu-dropdown-wrapper")) closeDropdown();
  });
}

$("#menuFolder")?.addEventListener("click", () => { closeDropdown(); openFolderModal(); });
$("#menuSync")?.addEventListener("click", () => { closeDropdown(); $("#syncBtn")?.click(); });
$("#menuTheme")?.addEventListener("click", () => { closeDropdown(); $("#themeBtn")?.click(); });
$("#menuLayout")?.addEventListener("click", () => { closeDropdown(); $("#layoutBtn")?.click(); });
$("#menuHelp")?.addEventListener("click", () => { closeDropdown(); $("#helpBtn")?.click(); });

/* ----------------------------------------------------------- Folder Dokumen Management */
let FOLDER_INFO_CACHE = null;

function renderSavedFolders(info) {
  const list = $("#folderSavedList");
  if (!list) return;
  const active = (info && info.root ? info.root : "").toLowerCase();
  const defVault = info && info.default_vault ? info.default_vault : "";
  const items = Array.isArray(info && info.saved_folders) ? [...info.saved_folders] : [];
  if (defVault && !items.some((x) => x.toLowerCase() === defVault.toLowerCase())) {
    items.unshift(defVault);
  }
  list.innerHTML = "";
  if (!items.length) {
    list.innerHTML = `<span style="font-size:12px;color:#94a3b8">Belum ada folder tersimpan. Pilih folder lalu klik ★ Simpan.</span>`;
    return;
  }
  items.forEach((fullPath) => {
    const isDefault = defVault && fullPath.toLowerCase() === defVault.toLowerCase();
    const isActive = active && fullPath.toLowerCase() === active;
    const base = isDefault ? "Default Vault" : (fullPath.split(/[\\/]/).filter(Boolean).pop() || fullPath);

    const chip = document.createElement("div");
    chip.className = "folder-chip" + (isActive ? " active" : "");

    const pick = document.createElement("button");
    pick.type = "button";
    pick.className = "folder-chip-pick";
    pick.title = fullPath;
    pick.textContent = `📁 ${base}`;
    pick.addEventListener("click", () => {
      const inp = $("#folderInput");
      if (inp) inp.value = fullPath;
      $("#folderScanBtn")?.click();
    });
    chip.appendChild(pick);

    if (!isDefault) {
      const del = document.createElement("button");
      del.type = "button";
      del.className = "folder-chip-del";
      del.title = `Hapus ${fullPath} dari daftar tersimpan`;
      del.textContent = "✕";
      del.addEventListener("click", async (e) => {
        e.stopPropagation();
        try {
          const r = await jpost("/api/folder/bookmark", { action: "remove", path: fullPath });
          if (FOLDER_INFO_CACHE) {
            FOLDER_INFO_CACHE.saved_folders = r.saved_folders || [];
            renderSavedFolders(FOLDER_INFO_CACHE);
          }
          flash("Dihapus dari daftar folder tersimpan.", "ok", 2200);
        } catch (err) {
          flash(err.message, "err");
        }
      });
      chip.appendChild(del);
    }
    list.appendChild(chip);
  });
}

async function loadFolderInfo() {
  try {
    const d = await jget("/api/folder");
    FOLDER_INFO_CACHE = d;
    if (d && d.root) {
      const lbl = $("#folderLabel");
      const name = d.folder_name || d.root.split(/[\\/]/).pop() || "Folder";
      const total = d.stats ? d.stats.total : 0;
      if (lbl) lbl.textContent = `📁 ${name} (${total})`;
      const inp = $("#folderInput");
      if (inp) inp.value = d.root;
      const rootPath = $("#rootPath");
      if (rootPath) rootPath.textContent = d.root;
    }
    renderSavedFolders(d);
  } catch (e) {
    console.warn("loadFolderInfo error", e);
  }
}

function openFolderModal() {
  const m = $("#folderModal");
  if (!m) return;
  m.hidden = false;
  loadFolderInfo();
}

$("#folderBtn")?.addEventListener("click", openFolderModal);
$("#folderX")?.addEventListener("click", () => { $("#folderModal").hidden = true; });

$("#folderBrowseBtn")?.addEventListener("click", async () => {
  const btn = $("#folderBrowseBtn");
  if (btn) btn.disabled = true;
  try {
    const res = await jpost("/api/folder/browse", {}, { timeout: 600000 });
    if (!res.path) return;
    await scanTargetFolder(res.path);
  } catch (err) {
    flash(err.message, "err");
  } finally {
    if (btn) btn.disabled = false;
  }
});

$("#folderBookmarkBtn")?.addEventListener("click", async () => {
  const p = $("#folderInput")?.value.trim();
  if (!p) { flash("Masukkan atau pilih path folder terlebih dahulu.", "err"); return; }
  try {
    const res = await jpost("/api/folder/bookmark", { action: "add", path: p });
    if (res.error) { flash(res.error, "err"); return; }
    if (!FOLDER_INFO_CACHE) FOLDER_INFO_CACHE = {};
    FOLDER_INFO_CACHE.saved_folders = res.saved_folders || [];
    renderSavedFolders(FOLDER_INFO_CACHE);
    flash("Folder disimpan ke daftar cepat.", "ok", 2500);
  } catch (err) {
    flash(err.message, "err");
  }
});

$("#folderScanBtn")?.addEventListener("click", () => scanTargetFolder($("#folderInput").value.trim()));

async function scanTargetFolder(p) {
  if (!p) { flash("Path folder tidak boleh kosong.", "err"); return; }
  const st = $("#folderScanStatus");
  const btn = $("#folderScanBtn");
  const browse = $("#folderBrowseBtn");
  if (btn) btn.disabled = true;
  if (browse) browse.disabled = true;
  st.innerHTML = "<span>Memulai pemindaian folder…</span>";
  try {
    const res = await jpost("/api/folder", { path: p }, { timeout: 60000 });
    if (res.error) {
      st.innerHTML = `<span class="scan-err">❌ Gagal: ${enc(res.error)}</span>`;
      flash(res.error, "err");
      return;
    }

    $("#folderInput").value = res.root;
    FOLDER_INFO_CACHE = res;
    renderSavedFolders(res);
    if (STATS && STATS.root !== res.root) await reloadData({ refreshReader: false });
    let finalInfo = res;
    if (res.scanning) {
      while (true) {
        await new Promise((r) => setTimeout(r, 900));
        const stInfo = await jget("/api/folder/status", { timeout: 30000 });
        if (stInfo.scan_error) {
          throw new Error(stInfo.scan_error);
        }
        if (stInfo.root !== res.root) return;
        if (stInfo.scanning) {
          if (stInfo.catalog_ready && (stInfo.root !== STATS?.root || stInfo.catalog_revision !== STATS?.catalog_revision)) {
            await reloadData({ refreshReader: false });
          }
          const done = stInfo.scan_done || 0;
          const tot = stInfo.scan_total || 0;
          const pct = tot > 0 ? Math.min(99, Math.round((done * 100) / tot)) : 0;
          st.innerHTML = tot > 0
            ? `<span>Memindai dokumen PDF, Word, Excel, PPT… <b>${done} / ${tot}</b> berkas (${pct}%)</span>`
            : "<span>Menyiapkan daftar berkas…</span>";
          continue;
        }
        finalInfo = stInfo;
        break;
      }
    }

    const s = finalInfo.stats || {};
    st.innerHTML = `<div class="scan-success">
      ✅ <b>Berhasil memindai ${s.total} berkas!</b><br>
      📄 ${s.pdf} PDF · 📝 ${s.word} Word · 📊 ${s.excel} Excel · 📽 ${s.ppt} PowerPoint · 🗒 ${s.md} Catatan.<br>
      Semua isi materi sekarang siap dicari.
    </div>`;
    flash(`Folder diperbarui: ${finalInfo.folder_name} (${s.total} berkas)`, "ok");
    loadFolderInfo();
    await reloadData();
  } catch (err) {
    st.innerHTML = `<span class="scan-err">❌ Terjadi kesalahan: ${enc(err.message)}</span>`;
    flash(err.message, "err");
  } finally {
    if (btn) btn.disabled = false;
    if (browse) browse.disabled = false;
  }
}

$("#folderExtractBtn")?.addEventListener("click", async () => {
  const st = $("#folderScanStatus");
  st.innerHTML = "<span>Membangun catatan Obsidian (.md)...</span>";
  try {
    const res = await jpost("/api/sync?force=1", {});
    if (!res.mulai && !res.berjalan) throw new Error(res.alasan || "indeks ulang tidak dapat dimulai");
    st.innerHTML = `<div>⟳ Indeks ulang dimulai. Dokumen sedang diekstrak; hasil akan muncul setelah proses selesai.</div>`;
    flash("Indeks ulang dimulai…", "", 3000);
    watchSync();
  } catch (err) {
    st.innerHTML = `<span class="scan-err">❌ Gagal: ${enc(err.message)}</span>`;
  }
});

/* ----------------------------------------------------------- Pembaruan Aplikasi */
let LAST_UPDATE_INFO = null;

function openUpdateModal() {
  const m = $("#updateModal");
  if (!m) return;
  m.hidden = false;
  loadUpdateStatus();
}

async function loadUpdateStatus() {
  try {
    const s = await jget("/api/update/status");
    $("#updateMeta").textContent = `Versi terpasang: v${s.current_version} · Repo: ${s.repo}${s.has_token ? " (Token tersimpan)" : ""}`;
    $("#menuUpdateSub").textContent = `Versi v${s.current_version}`;
    if ($("#updateRepoInput") && !$("#updateRepoInput").value) $("#updateRepoInput").value = s.repo || "";
  } catch (_) {}
}

async function runUpdateCheck(extraBody = {}, silent = false) {
  const resBox = $("#updateResult");
  const applyBtn = $("#updateApplyBtn");
  if (!silent && resBox) resBox.innerHTML = `<span class="muted">Memeriksa rilis terbaru di GitHub…</span>`;
  if (applyBtn) applyBtn.hidden = true;
  try {
    const r = await jpost("/api/update/check", extraBody);
    LAST_UPDATE_INFO = r;
    if (!r.ok) {
      if (!silent && resBox) resBox.innerHTML = `<p class="warn">${enc(r.error || "Gagal memeriksa update.")}</p>`;
      return;
    }
    if (r.has_update) {
      if (resBox) {
        resBox.innerHTML = `<div class="imp-summary"><b>Versi baru tersedia: v${enc(r.latest_version)}</b><span>${enc(r.release_name || "")}${r.asset_size ? ` · ${(r.asset_size / 1048576).toFixed(1)} MB` : ""}</span></div>`;
      }
      if (applyBtn) {
        applyBtn.hidden = !r.asset_url && !r.asset_api_url;
      }
      if (silent) {
        flash(`Update tersedia: v${r.latest_version}. Buka Menu → Cek Update Aplikasi.`, "ok", 7000);
      }
    } else if (!silent && resBox) {
      resBox.innerHTML = `<div class="scan-success">✅ Aplikasi sudah versi terbaru (v${enc(r.current_version)}).</div>`;
    }
  } catch (err) {
    if (!silent && resBox) resBox.innerHTML = `<p class="warn">${enc(err.message)}</p>`;
  }
}

$("#menuUpdate")?.addEventListener("click", () => {
  closeDropdown();
  openUpdateModal();
  runUpdateCheck({}, false);
});
$("#updateX")?.addEventListener("click", () => { $("#updateModal").hidden = true; });
$("#updateModal")?.addEventListener("click", (e) => { if (e.target.id === "updateModal") $("#updateModal").hidden = true; });
$("#updateCheckBtn")?.addEventListener("click", () => runUpdateCheck({}, false));
$("#updateSaveCfgBtn")?.addEventListener("click", async () => {
  const repo = $("#updateRepoInput")?.value.trim();
  const token = $("#updateTokenInput")?.value.trim();
  const payload = {};
  if (repo) payload.repo = repo;
  if (token) payload.token = token;
  await runUpdateCheck(payload, false);
  loadUpdateStatus();
});
$("#updateApplyBtn")?.addEventListener("click", async () => {
  if (!LAST_UPDATE_INFO) return;
  const b = $("#updateApplyBtn"), old = b.textContent;
  b.disabled = true; b.textContent = "Mengunduh update…";
  try {
    const r = await apiFetch("/api/update/apply", {
      method: "POST",
      timeout: 180000,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        asset_url: LAST_UPDATE_INFO.asset_url || "",
        asset_api_url: LAST_UPDATE_INFO.asset_api_url || "",
      }),
    });
    if (r.ok) {
      $("#updateResult").innerHTML = `<div class="scan-success">✅ Update selesai diunduh. Aplikasi sedang restart ke versi terbaru…</div>`;
    } else {
      $("#updateResult").innerHTML = `<p class="warn">${enc(r.error || "Gagal menerapkan update.")}</p>`;
      b.disabled = false; b.textContent = old;
    }
  } catch (err) {
    $("#updateResult").innerHTML = `<p class="warn">${enc(err.message)}</p>`;
    b.disabled = false; b.textContent = old;
  }
});

boot().then(() => {
  loadUpdateStatus();
  setTimeout(() => runUpdateCheck({}, true), 2500);
});
