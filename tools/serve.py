#!/usr/bin/env python
"""
Localhost viewer untuk vault Obsidian hasil Document Knowledge Builder.

Menyajikan:
  GET  /                      antarmuka web (graph + daftar berkas + pembaca catatan)
  GET  /api/stats             ringkasan vault
  GET  /api/tree              daftar berkas per folder
  GET  /api/graph             node + edge dari wikilink antar-catatan
  GET  /api/note?p=<rel>      isi satu catatan + frontmatter + tautan + asal sumber
  GET  /api/search?q=<kata>   pencarian mendalam ke ISI catatan (bukan hanya nama)
  GET  /api/sync              status sinkronisasi berkas sumber (dipanggil saat refresh)
  GET  /api/tasks             daftar todo Markdown di Vault/01-Sources
  POST /api/notulen           simpan notulen Markdown baru di dalam Vault
  POST /api/tasks             tambah/perbarui todo Markdown di Vault/01-Sources
  POST /api/tasks/toggle      centang / buka centang satu baris todo
  GET  /api/canvas/list       daftar papan .canvas di Vault/10-Canvas
  GET  /api/canvas?file=      baca satu papan (JSON Canvas 1.0)
  POST /api/canvas            simpan papan (validasi penuh, tulis atomik)
  POST /api/canvas/build      susun papan dari Kanban + Todo + catatan
  POST /api/canvas/to-kanban  tulis balik grup/kartu papan ke Kanban Markdown
  POST /api/sync?force=1      paksa bangun ulang vault dari Inbox-Sumber
  POST /api/reveal            buka lokasi berkas sumber di File Explorer
  POST /api/open              buka berkas sumber dengan aplikasi bawaan
  GET  /assets/<file>         berkas statis (html/css/js)

Vault dibaca untuk semua tampilan; penulisan hanya lewat endpoint POST yang
eksplisit (note, todo, kanban, papan canvas) dan selalu di dalam folder Vault —
permintaan ke luar Vault ditolak dengan 403.
Sinkronisasi memanggil `tools/kb.py` (pipeline yang sama dengan pemakaian manual),
jadi hasilnya identik dengan menjalankannya dari terminal.

Server sengaja diikat ke 127.0.0.1 (loopback) dan TIDAK memakai autentikasi.
Karena /api/sync dan /api/reveal menjalankan proses lokal, JANGAN pernah
mengekspos server ini ke jaringan/publik (jangan ubah --host).

Pakai:
    .venv/Scripts/python.exe tools/serve.py
    .venv/Scripts/python.exe tools/serve.py --root "E:/obsidian/_selftest/Vault" --port 8787
    .venv/Scripts/python.exe tools/serve.py --no-autosync    (matikan bangun-ulang otomatis)
"""
from __future__ import annotations

import argparse
import collections
import contextlib
import cgi
import datetime
import importlib.util
import io
import hashlib
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from html.parser import HTMLParser
import socket
from pathlib import Path
from urllib.parse import parse_qs, urlparse


ASSETS = Path(__file__).resolve().parent / "web"
PROJECT = Path(__file__).resolve().parent.parent
PIPELINE_TOOLS = Path(__file__).resolve().parent

# ---------------------------------------------------------------- indeks vault

WIKILINK = re.compile(r"\[\[([^\]|#]+?)(?:#[^\]|]*)?(?:\|([^\]]*))?\]\]")
VIEWABLE_EXTS = {
    ".md", ".markdown", ".txt", ".pdf",
    ".docx", ".doc", ".docm", ".dotx", ".odt", ".rtf",
    ".xlsx", ".xls", ".xlsm", ".xltx", ".ods", ".csv", ".tsv",
    ".pptx", ".ppt", ".pptm", ".potx", ".odp"
}


def file_format_meta(path: Path) -> tuple[str, str, str]:
    """Returns (format_ext, category_label, badge_class)"""
    ext = path.suffix.lower().lstrip(".")
    if ext == "pdf":
        return (ext, "PDF", "pdf")
    if ext in ("docx", "doc", "docm", "dotx", "odt", "rtf"):
        return (ext, "Word", "word")
    if ext in ("xlsx", "xls", "xlsm", "xltx", "ods", "csv", "tsv"):
        return (ext, "Excel", "excel")
    if ext in ("pptx", "ppt", "pptm", "potx", "odp"):
        return (ext, "PowerPoint", "ppt")
    if ext in ("md", "markdown"):
        return (ext, "Catatan", "md")
    return (ext, "Teks", "text")


def read_viewable(path: Path) -> str:
    """Ekstraksi teks terstruktur per format: PDF (halaman), Word (bab/paragraf),
    Excel (sheet/tabel), PPT (slide/catatan), dan dokumen teks/markdown."""
    ext = path.suffix.lower()
    if ext in {".md", ".markdown", ".txt", ".rtf"}:
        return path.read_text("utf-8", errors="replace")

    if ext in {".csv", ".tsv"}:
        try:
            import csv
            delim = "\t" if ext == ".tsv" else ","
            lines = []
            with path.open("r", encoding="utf-8", errors="replace") as f:
                r = csv.reader(f, delimiter=delim)
                for i, row in enumerate(r, 1):
                    if not row:
                        continue
                    clean = [c.strip().replace("\n", " ") for c in row if c.strip()]
                    if clean:
                        lines.append(f"- Baris {i}: " + " | ".join(clean[:20]))
                    if i >= 600:
                        lines.append("- *(baris berikutnya dipersingkat)*")
                        break
            return "\n".join(lines) if lines else path.read_text("utf-8", errors="replace")
        except Exception:
            return path.read_text("utf-8", errors="replace")

    if ext == ".pdf":
        try:
            import fitz
            doc = fitz.open(path)
            lines = []
            max_pages = min(len(doc), 150)
            for pno in range(max_pages):
                txt = doc[pno].get_text("text").strip()
                if txt:
                    lines.append(f"### Halaman {pno + 1}\n\n{txt}")
            if len(doc) > max_pages:
                lines.append(f"*(… {len(doc) - max_pages} halaman berikutnya dipersingkat untuk indeks pencarian)*")
            doc.close()
            return "\n\n".join(lines) if lines else "[PDF kosong atau hanya berisi gambar scan]"
        except Exception as exc:
            return f"[PDF tidak dapat diekstrak: {exc}]"

    if ext in {".docx", ".docm", ".odt"}:
        try:
            import docx
            doc = docx.Document(path)
            parts = []
            for p in doc.paragraphs:
                txt = p.text.strip()
                if not txt:
                    continue
                style = (p.style.name if p.style else "").lower()
                if "heading 1" in style:
                    parts.append(f"# {txt}")
                elif "heading 2" in style:
                    parts.append(f"## {txt}")
                elif "heading 3" in style:
                    parts.append(f"### {txt}")
                else:
                    parts.append(txt)
            for t_idx, table in enumerate(doc.tables, 1):
                t_lines = [f"**Tabel {t_idx}:**"]
                for row in table.rows:
                    cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                    if any(cells):
                        t_lines.append("| " + " | ".join(cells) + " |")
                if len(t_lines) > 1:
                    parts.append("\n".join(t_lines))
            if parts:
                return "\n\n".join(parts)
        except Exception:
            pass
        try:
            chunks = []
            with zipfile.ZipFile(path) as archive:
                for name in archive.namelist():
                    if name.endswith(".xml") and (name.startswith("word/") or name == "content.xml"):
                        raw = archive.read(name).decode("utf-8", "replace")
                        raw = re.sub(r"</w:p>", "\n\n", raw)
                        chunks.append(re.sub(r"<[^>]+>", " ", raw))
            res = "\n\n".join(c.strip() for c in chunks if c.strip())
            return res or f"[{ext.upper()} tidak memuat teks]"
        except Exception as exc:
            return f"[{ext.upper()} tidak dapat diekstrak: {exc}]"

    if ext in {".xlsx", ".xlsm", ".ods"}:
        try:
            import openpyxl
            wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
            parts = []
            for sname in wb.sheetnames:
                ws = wb[sname]
                s_lines = [f"### Sheet: {sname}"]
                row_i = 0
                for row in ws.iter_rows(values_only=True):
                    if not row or not any(row):
                        continue
                    row_vals = [str(v).strip().replace("\n", " ") for v in row if v is not None and str(v).strip()]
                    if row_vals:
                        row_i += 1
                        s_lines.append(f"- Baris {row_i}: " + " | ".join(row_vals[:20]))
                    if row_i >= 500:
                        s_lines.append("- *(baris berikutnya dipersingkat)*")
                        break
                if len(s_lines) > 1:
                    parts.append("\n".join(s_lines))
            wb.close()
            if parts:
                return "\n\n".join(parts)
        except Exception:
            pass
        try:
            chunks = []
            with zipfile.ZipFile(path) as archive:
                for name in archive.namelist():
                    if name.endswith(".xml") and (name.startswith("xl/") or name == "content.xml"):
                        raw = archive.read(name).decode("utf-8", "replace")
                        chunks.extend(re.sub(r"<[^>]+>", " ", raw).split())
            return " ".join(chunks) or f"[{ext.upper()} tidak memuat teks]"
        except Exception as exc:
            return f"[{ext.upper()} tidak dapat diekstrak: {exc}]"

    if ext in {".pptx", ".pptm", ".odp"}:
        try:
            import pptx
            prs = pptx.Presentation(path)
            parts = []
            for s_idx, slide in enumerate(prs.slides, 1):
                s_lines = [f"### Slide {s_idx}"]
                slide_texts = []
                for shape in slide.shapes:
                    if shape.has_text_frame:
                        for paragraph in shape.text_frame.paragraphs:
                            t = paragraph.text.strip()
                            if t and t not in slide_texts:
                                slide_texts.append(t)
                if slide_texts:
                    s_lines.extend(slide_texts)
                if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                    notes_txt = slide.notes_slide.notes_text_frame.text.strip()
                    if notes_txt:
                        s_lines.append(f"*Catatan pembicara: {notes_txt}*")
                if len(s_lines) > 1:
                    parts.append("\n\n".join(s_lines))
            if parts:
                return "\n\n".join(parts)
        except Exception:
            pass
        try:
            chunks = []
            with zipfile.ZipFile(path) as archive:
                for name in archive.namelist():
                    if name.endswith(".xml") and name.startswith("ppt/"):
                        raw = archive.read(name).decode("utf-8", "replace")
                        chunks.extend(re.sub(r"<[^>]+>", " ", raw).split())
            return " ".join(chunks) or f"[{ext.upper()} tidak memuat teks]"
        except Exception as exc:
            return f"[{ext.upper()} tidak dapat diekstrak: {exc}]"

    if ext in {".doc", ".xls", ".ppt"}:
        try:
            raw = path.read_bytes()
            words = re.findall(rb"[\x20-\x7e]{4,}", raw)
            decoded = [w.decode("latin1", "replace").strip() for w in words]
            clean = [w for w in decoded if not re.match(r"^[0-9a-fA-F\-_]+$", w) and len(w) > 3]
            return "\n".join(clean[:500]) if clean else f"[{ext.upper()} format lawas, simpan ulang ke {ext}x]"
        except Exception as exc:
            return f"[{ext.upper()} tidak dapat dibaca: {exc}]"

    return ""

# Warna per folder -> dipakai juga oleh graph di sisi klien.
# Hue dijaga berjarak DAN dipasangkan dengan bentuk node berbeda (lihat SHAPES di
# graph.js), sehingga kategori tetap bisa dibedakan tanpa mengandalkan warna
# (penting untuk gangguan persepsi warna) dan tidak ada dua kategori yang tampak
# sama pada node kecil.
FOLDER_META = {
    "00-Inbox": ("Inbox", "#94a3b8"),        # abu kebiruan, saturasi rendah
    "01-Sources": ("Sumber", "#60a5fa"),     # biru
    "02-Concepts": ("Konsep", "#c084fc"),    # ungu terang
    "03-Entities": ("Entitas", "#f472b6"),   # merah muda
    "04-Projects": ("Proyek", "#fb923c"),    # jingga
    "05-Procedures": ("Prosedur", "#fbbf24"), # amber (43°) — segitiga ke atas
    "06-Decisions": ("Keputusan", "#fef08a"), # kuning pucat (53°, jauh lebih terang)
    "07-Data": ("Data", "#34d399"),          # zamrud (160°) — segitiga ke bawah
    "08-MOCs": ("MOC", "#22d3ee"),           # biru langit kehijauan
    "09-Questions": ("Pertanyaan", "#f87171"), # merah
    "10-Canvas": ("Canvas", "#a78bfa"),      # lavender — papan .canvas
    "_reports": ("Laporan", "#d6bfa8"),      # krem kecokelatan (kontras cukup di tema gelap)
    ".": ("Akar", "#f8fafc"),                # nyaris putih
}


def split_frontmatter(text: str) -> tuple[dict, str]:
    """Ambil frontmatter YAML sederhana tanpa dependensi (nilai skalar + list inline)."""
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    fm: dict = {}
    for line in parts[1].splitlines():
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if not m:
            continue
        key, raw = m.group(1), m.group(2).strip()
        if raw.startswith("[") and raw.endswith("]"):
            try:
                fm[key] = json.loads(raw)
            except Exception:
                fm[key] = [x.strip().strip('"') for x in raw[1:-1].split(",") if x.strip()]
        else:
            fm[key] = raw.strip('"')
    return fm, parts[2]


# baris rujukan asal di bawah heading "## Sumber":
#   - [[Sumber - Berkas]] — halaman 1, tabel 1
ORIGIN_LINE = re.compile(r"^\s*-\s*\[\[([^\]|#]+?)(?:\|[^\]]*)?\]\]\s*(?:[—–-]\s*(.*))?$")

# Satu baris kartu Kanban / todo Markdown: "- [ ] isi" atau "- [x] isi".
CARD_RE = re.compile(r"^\s*[-*]\s*\[([ xX])\]\s*(.*)$")

# ---------------------------------------------------------------- papan canvas
# Berkas .canvas memakai format JSON Canvas 1.0 (jsoncanvas.org) supaya papan
# yang dibuat di viewer ini bisa dibuka apa adanya oleh Obsidian Canvas.
CANVAS_DIR = "10-Canvas"
CANVAS_DEFAULT = "Papan Kerja.canvas"
CANVAS_TYPES = {"text", "file", "link", "group"}
CANVAS_SIDES = {"top", "right", "bottom", "left"}
CANVAS_ENDS = {"none", "arrow"}
CANVAS_MAX_NODES = 2000
CANVAS_MAX_EDGES = 4000
CANVAS_MAX_TEXT = 20000
NOTULEN_MAX_REQUEST_BYTES = 30 * 1024 * 1024

class _NotulenHTML(HTMLParser):
    """Small allow-list HTML to Markdown converter; scripts and unknown markup vanish."""
    def __init__(self, refs):
        super().__init__(convert_charrefs=True); self.refs=refs; self.out=[]; self.skip=0; self.list=[]; self.rows=[]; self.row=None; self.cell=None
    def handle_starttag(self, tag, attrs):
        a=dict(attrs); tag=tag.lower()
        if tag in ("script","style"): self.skip+=1; return
        if self.skip:return
        if tag in ("h1","h2","h3"): self.out.append("\n\n"+"#"*int(tag[1])+" ")
        elif tag in ("strong","b"): self.out.append("**")
        elif tag in ("em","i"): self.out.append("*")
        elif tag=="br": self.out.append("  \n")
        elif tag in ("p","table"): self.out.append("\n")
        elif tag in ("ul","ol"): self.out.append("\n"); self.list.append(tag)
        elif tag=="li": self.out.append("\n"+(f"{a.get('value','1')}. " if self.list and self.list[-1]=="ol" else "- "))
        elif tag=="tr": self.row=[]
        elif tag in ("th","td"): self.cell=[]
        elif tag=="img" and a.get("data-upload-name") in self.refs: self.out.append(f"![[{self.refs[a['data-upload-name']]}]]")
    def handle_data(self,data):
        if self.skip:return
        if self.cell is not None:self.cell.append(data)
        elif self.row is None:self.out.append(data)
    def handle_endtag(self,tag):
        tag=tag.lower()
        if tag in ("script","style"): self.skip=max(0,self.skip-1); return
        if self.skip:return
        if tag in ("strong","b"):self.out.append("**")
        elif tag in ("em","i"):self.out.append("*")
        elif tag in ("p","h1","h2","h3"):self.out.append("\n\n")
        elif tag in ("ul","ol"):
            if self.list:self.list.pop()
        elif tag in ("th","td"):
            self.row.append("".join(self.cell).strip()); self.cell=None
        elif tag=="tr":self.rows.append(self.row); self.row=None
        elif tag=="table" and self.rows:
            width=max(map(len,self.rows)); esc=lambda x:x.replace("\\","\\\\").replace("|","\\|").replace("\n"," ")
            rows=[r+[""]*(width-len(r)) for r in self.rows]
            self.out.append("\n| "+" | ".join(map(esc,rows[0]))+" |\n| "+" | ".join(["---"]*width)+" |\n")
            self.out.extend("| "+" | ".join(map(esc,r))+" |\n" for r in rows[1:]); self.rows=[]

def html_to_notulen_markdown(raw_html: str, image_refs: dict[str,str]) -> str:
    parser=_NotulenHTML(image_refs); parser.feed(raw_html or "")
    return re.sub(r"\n{3,}","\n\n","".join(parser.out)).strip()


def _card_state(mark: str, body: str) -> tuple[bool, str]:
    """Normalkan status + teks kartu.

    Mengupas kotak centang yang bertumpuk ("- [ ] [x] judul") supaya round-trip
    baca→tulis tidak menambah prefix baru setiap kali board disimpan. Status
    selesai diambil dari kotak terdalam yang ditemukan.
    """
    done = mark.lower() == "x"
    body = str(body or "").strip()
    while True:
        m = re.match(r"^\[([ xX])\]\s*(.*)$", body)
        if not m:
            break
        done = m.group(1).lower() == "x"
        body = m.group(2).strip()
    return done, body


def parse_origins(body: str) -> list[dict]:
    """Baca daftar rujukan pada bagian '## Sumber' → [{"source", "locator"}]."""
    out: list[dict] = []
    inside = False
    for line in body.splitlines():
        if re.match(r"^#{1,6}\s", line):
            inside = bool(re.match(r"^#{1,6}\s+Sumber\s*$", line.strip(), re.I))
            continue
        if not inside:
            continue
        m = ORIGIN_LINE.match(line)
        if m:
            out.append({"source": m.group(1).strip(),
                        "locator": (m.group(2) or "").strip()})
    return out


def outline_of(body: str) -> list[dict]:
    """Daftar heading untuk navigasi cepat di dalam catatan panjang."""
    out = []
    for line in body.splitlines():
        m = re.match(r"^(#{1,6})\s+(.*?)\s*$", line)
        if m and m.group(2):
            out.append({"level": len(m.group(1)), "text": m.group(2)})
    return out


def plain_text(body: str) -> str:
    """Isi catatan tanpa markup — dasar pencarian & cuplikan hasil."""
    t = re.sub(r"```.*?```", " ", body, flags=re.S)
    t = WIKILINK.sub(lambda m: m.group(2) or m.group(1), t)
    t = re.sub(r"[*_`>#|]+", " ", t)
    t = re.sub(r"[ \t]+", " ", t)
    return t


class VaultIndex:
    """Indeks catatan + graph wikilink + indeks pencarian isi, di-cache per perubahan."""

    def __init__(self, root: Path):
        self.root = root
        self.lock = threading.Lock()
        self._build_lock = threading.Lock()
        self.stamp: tuple | None = None
        self.data: dict = {}
        self.catalog: dict = {}
        self._catalog_revision = 0
        self.scanning: bool = False
        self.scan_done: int = 0
        self.scan_total: int = 0
        self.scan_error: str = ""
        self._cancel_gen: int = 0
        self._bg_thread: threading.Thread | None = None

    def _signature(self, root: Path, gen: int) -> dict:
        files = {}
        dirs = [root]
        while dirs and gen == self._cancel_gen:
            try:
                with os.scandir(dirs.pop()) as entries:
                    for entry in entries:
                        if gen != self._cancel_gen:
                            return {}
                        if entry.name == ".index" or entry.name.startswith("~$"):
                            continue
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                # Python 3.11 has no DirEntry.is_junction().
                                attrs = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
                                if not attrs & 0x400:  # FILE_ATTRIBUTE_REPARSE_POINT
                                    dirs.append(Path(entry.path))
                            elif Path(entry.name).suffix.lower() in VIEWABLE_EXTS and entry.is_file(follow_symlinks=False):
                                path = Path(entry.path)
                                files[path.relative_to(root).as_posix()] = (path, entry.stat(follow_symlinks=False))
                        except OSError:
                            continue
            except OSError:
                continue
        return dict(sorted(files.items()))

    def _cache_dir(self, root: Path) -> Path:
        return root / ".index"

    def _load_catalog(self, root: Path) -> dict | None:
        try:
            data = json.loads((self._cache_dir(root) / "viewer_catalog_v1.json").read_text(encoding="utf-8"))
            if data["root"] == str(root) and isinstance(data["folders"], dict) and isinstance(data["notes"], dict):
                return data
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def _publish_catalog(self, root: Path, files: dict, gen: int) -> None:
        catalog = self._empty(root)
        folders, notes = catalog["folders"], catalog["notes"]
        for rel, (path, st) in files.items():
            folder = path.parent.relative_to(root).as_posix()
            fmt, label, badge = file_format_meta(path)
            folders.setdefault(folder, []).append({"rel": rel, "title": path.stem, "size": st.st_size})
            notes[rel] = {"title": path.stem, "folder": folder, "type": "", "status": "", "tags": [],
                          "links": [], "words": 0, "source_file": path.name, "source_path": str(path),
                          "abs_path": str(path), "format": fmt, "format_label": label, "badge_class": badge}
        catalog["stats"].update(berkas_md=len(files), folder=len(folders))
        with self.lock:
            if gen != self._cancel_gen:
                return
            self._catalog_revision += 1
            catalog["catalog_revision"] = self._catalog_revision
            self.catalog = catalog
            self.data = {}
            self.stamp = None
            self.scan_total = len(files)
            self.scan_done = 0
        try:
            import tempfile
            cache = self._cache_dir(root)
            cache.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=cache, delete=False) as out:
                tmp = Path(out.name)
                json.dump(catalog, out, ensure_ascii=False, separators=(",", ":"))
            try:
                if gen == self._cancel_gen:
                    os.replace(tmp, cache / "viewer_catalog_v1.json")
            finally:
                tmp.unlink(missing_ok=True)
        except OSError:
            pass

    def _refresh(self, root: Path, gen: int) -> None:
        files = self._signature(root, gen)
        if gen != self._cancel_gen:
            return
        sig = tuple((rel, st.st_mtime_ns, st.st_size) for rel, (_, st) in files.items())
        if sig == self.stamp and self.data:
            with self.lock:
                if gen == self._cancel_gen:
                    self.scan_total = len(files)
            return
        self._publish_catalog(root, files, gen)
        built = self._build(root, files, gen)
        with self.lock:
            if built is not None and gen == self._cancel_gen:
                built["catalog_revision"] = self._catalog_revision
                self.data = built
                self.stamp = sig

    def get(self) -> dict:
        with self._build_lock:
            with self.lock:
                root, gen = self.root, self._cancel_gen
            self._refresh(root, gen)
            with self.lock:
                if root != self.root:
                    return self._empty(self.root)
                return self.data or self.catalog or self._empty(root)

    def invalidate(self) -> None:
        with self.lock:
            self._cancel_gen += 1
            self.stamp = None
            self.scanning = False

    def start_background_scan(self, target: Path | None = None) -> None:
        with self.lock:
            if target is not None and target != self.root:
                self.root = target
                self.catalog = {}
                self.data = {}
                self.stamp = None
            self._cancel_gen += 1
            gen, root = self._cancel_gen, self.root
            self.scanning = True
            self.scan_done = 0
            self.scan_total = 0
            self.scan_error = ""

        def _worker():
            try:
                cached = self._load_catalog(root)
                with self.lock:
                    if gen != self._cancel_gen:
                        return
                    if not self.catalog and cached is not None:
                        self._catalog_revision += 1
                        cached["catalog_revision"] = self._catalog_revision
                        self.catalog = cached
                with self._build_lock:
                    if gen == self._cancel_gen:
                        self._refresh(root, gen)
            except Exception as exc:
                with self.lock:
                    if gen == self._cancel_gen:
                        self.scan_error = f"{type(exc).__name__}: {exc}"
            finally:
                with self.lock:
                    if gen == self._cancel_gen:
                        self.scanning = False
                        self.scan_done = self.scan_total if self.stamp is not None else self.scan_done

        t = threading.Thread(target=_worker, daemon=True)
        self._bg_thread = t
        t.start()

    def scan_status(self) -> dict:
        with self.lock:
            return {
                "root": str(self.root),
                "scanning": self.scanning,
                "scan_done": self.scan_done,
                "scan_total": self.scan_total,
                "scan_error": self.scan_error,
                "catalog_ready": bool(self.catalog or self.data),
                "catalog_revision": self._catalog_revision,
                "ready": self.stamp is not None and not self.scanning,
            }

    @staticmethod
    def _empty(root: Path) -> dict:
        return {
            "root": str(root), "generated_at": "",
            "stats": {"berkas_md": 0, "kata": 0, "folder": 0},
            "folders": {}, "notes": {}, "by_title": {}, "tags": {},
            "graph": {"nodes": [], "edges": [], "missing": []},
        }

    def peek(self, *, refresh: bool = True) -> tuple[dict, bool]:
        with self.lock:
            data = self.data or self.catalog or self._empty(self.root)
            if self.scanning or self.stamp is not None or self.scan_error or not refresh:
                return data, self.scanning
        return self.get(), False

    def _open_cache(self, root: Path):
        import sqlite3
        cache_dir = self._cache_dir(root)
        cache_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(cache_dir / "viewer_text_cache.sqlite"), timeout=30)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS doc_cache ("
            "rel TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER, text TEXT)"
        )
        return conn

    def _build(self, root: Path, files: dict, gen: int) -> dict | None:
        notes: dict[str, dict] = {}
        by_title: dict[str, str] = {}

        conn = None
        cached_meta: dict[str, tuple[int, int]] = {}
        try:
            conn = self._open_cache(root)
            for row in conn.execute("SELECT rel, mtime_ns, size FROM doc_cache"):
                cached_meta[row[0]] = (int(row[1]), int(row[2]))
        except Exception:
            conn = None

        pending_writes = 0
        keys = list(files)
        cached_text = {}

        for i, (rel, (path, st)) in enumerate(files.items(), 1):
            if gen != self._cancel_gen:
                if conn is not None:
                    try:
                        conn.commit()
                        conn.close()
                    except Exception:
                        pass
                return None
            if conn is not None and (i - 1) % 128 == 0:
                cached_text = {}
                batch = [key for key in keys[i - 1:i + 127]
                         if cached_meta.get(key) == (files[key][1].st_mtime_ns, files[key][1].st_size)]
                if batch:
                    slots = ",".join("?" for _ in batch)
                    try:
                        cached_text = dict(conn.execute(f"SELECT rel, text FROM doc_cache WHERE rel IN ({slots})", batch))
                    except Exception:
                        pass
            text = cached_text.pop(rel, None)

            if text is None:
                try:
                    text = read_viewable(path)
                except Exception as e:                       # berkas rusak: dilewati, dicatat
                    notes[rel] = {"rel": rel, "title": path.stem, "folder": "?",
                                  "error": f"{type(e).__name__}: {e}", "links": [],
                                  "tags": [], "status": "", "type": "", "size": 0,
                                  "words": 0, "text": "", "origins": [], "outline": []}
                    with self.lock:
                        if gen == self._cancel_gen:
                            self.scan_done = i
                    continue
                if conn is not None:
                    try:
                        conn.execute(
                            "INSERT OR REPLACE INTO doc_cache (rel, mtime_ns, size, text) VALUES (?, ?, ?, ?)",
                            (rel, st.st_mtime_ns, st.st_size, text),
                        )
                        pending_writes += 1
                        if pending_writes >= 25:
                            conn.commit()
                            pending_writes = 0
                    except Exception:
                        pass

            with self.lock:
                if gen == self._cancel_gen:
                    self.scan_done = i
            fm, body = split_frontmatter(text)
            folder = path.parent.relative_to(root).as_posix()
            targets = [m.group(1).strip() for m in WIKILINK.finditer(body)]
            aliases = fm.get("aliases") or []
            if isinstance(aliases, str):
                aliases = [aliases]
            abs_path_str = str(path)
            fmt_ext, cat_label, badge_class = file_format_meta(path)
            origins = parse_origins(body)
            locations = list(origins) if origins else [{
                "file": path.name,
                "source": path.name,
                "path": abs_path_str,
                "locator": "",
                "rel": rel,
                "type": cat_label
            }]
            rec = {
                "rel": rel,
                "title": path.stem,
                "folder": folder,
                "type": fm.get("type", ""),
                "status": fm.get("status", ""),
                "tags": fm.get("tags") or [],
                "aliases": aliases,
                "links": targets,
                "size": st.st_size,
                "mtime": st.st_mtime,
                "words": len(body.split()),
                # untuk pencarian mendalam
                "text": plain_text(body),
                "body_raw": body,
                "origins": origins,
                "locations": locations,
                "outline": outline_of(body),
                # berkas asli
                "source_file": fm.get("source_file", "") or path.name,
                "source_path": fm.get("source_path", "") or abs_path_str,
                "source_type": fm.get("source_type", "") or fmt_ext,
                "format": fmt_ext,
                "format_label": cat_label,
                "badge_class": badge_class,
                "abs_path": abs_path_str,
                "body": body if path.suffix.lower() != ".md" else "",
            }
            notes[rel] = rec
            by_title.setdefault(path.stem, rel)
            for al in aliases:
                by_title.setdefault(str(al), rel)

        if conn is not None:
            try:
                conn.executemany("DELETE FROM doc_cache WHERE rel=?", ((k,) for k in cached_meta if k not in files))
                conn.commit()
                conn.close()
            except Exception:
                pass

        # graph: node = catatan, edge = wikilink yang resolve ke catatan lain
        edges, missing = [], []
        seen_edge = set()
        indeg: dict[str, int] = {r: 0 for r in notes}
        outdeg: dict[str, int] = {r: 0 for r in notes}
        for rel, rec in notes.items():
            for tgt in rec["links"]:
                dest = by_title.get(tgt)
                if dest is None:
                    missing.append({"from": rel, "target": tgt})
                    continue
                if dest == rel:
                    continue
                key = (rel, dest)
                if key in seen_edge:
                    continue
                seen_edge.add(key)
                edges.append({"s": rel, "t": dest})
                outdeg[rel] += 1
                indeg[dest] += 1

        # lokasi asal tiap catatan: berkas sumber di disk + penunjuk halaman/sheet
        for rel, rec in notes.items():
            locs = []
            for o in rec["origins"]:
                srel = by_title.get(o["source"])
                srec = notes.get(srel or "", {})
                locs.append({
                    "source": o["source"], "locator": o["locator"],
                    "rel": srel or "", "file": srec.get("source_file", ""),
                    "path": srec.get("source_path", ""),
                })
            if not locs and rec.get("source_path"):       # catatan sumber itu sendiri
                locs.append({"source": rec["title"], "locator": "",
                             "rel": rel, "file": rec.get("source_file", ""),
                             "path": rec.get("source_path", "")})
            rec["locations"] = locs

        nodes = []
        for rel, rec in notes.items():
            label, color = FOLDER_META.get(rec["folder"], (rec["folder"], "#8ba3c7"))
            deg = indeg[rel] + outdeg[rel]
            nodes.append({
                "id": rel, "title": rec["title"], "folder": rec["folder"],
                "group": label, "color": color, "deg": deg,
                "indeg": indeg[rel], "outdeg": outdeg[rel],
                "type": rec["type"], "status": rec["status"], "tags": rec["tags"],
                "words": rec["words"],
            })

        folders: dict[str, list] = {}
        for rel, rec in sorted(notes.items()):
            folders.setdefault(rec["folder"], []).append({
                "rel": rel, "title": rec["title"], "status": rec["status"],
                "type": rec["type"], "size": rec["size"],
                "deg": indeg[rel] + outdeg[rel],
                "loc": (rec["locations"][0]["locator"] if rec.get("locations") else ""),
            })

        tags: dict[str, int] = {}
        for rec in notes.values():
            for t in rec.get("tags") or []:
                tags[str(t)] = tags.get(str(t), 0) + 1

        return {
            "root": str(root),
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "notes": notes,
            "by_title": by_title,
            "graph": {"nodes": nodes, "edges": edges, "missing": missing},
            "folders": folders,
            "tags": dict(sorted(tags.items(), key=lambda kv: -kv[1])),
            "stats": {
                "berkas_md": len(notes),
                "wikilink": sum(len(n["links"]) for n in notes.values()),
                "wikilink_tanpa_target": len(missing),
                "edge_unik": len(edges),
                "needs_review": sum(1 for n in notes.values()
                                    if n.get("status") == "needs-review"),
                "folder": len(folders),
                "kata": sum(n.get("words", 0) for n in notes.values()),
                "per_folder": {k: len(v) for k, v in sorted(folders.items())},
            },
        }

    # ------------------------------------------------------------- pencarian
    def search(self, q: str, limit: int = 60) -> dict:
        """Cari di isi catatan. Mendukung "frasa persis" dan filter
        folder: / type: / tag: / status: / sumber:."""
        d, scanning = self.peek()
        raw = q.strip()
        if not raw:
            return {"query": raw, "hits": [], "total": 0, "terms": [], "filters": {}}

        filters: dict[str, str] = {}
        def take_filter(m):
            filters[m.group(1).lower()] = m.group(2).strip('"').lower()
            return " "
        rest = re.sub(r'\b(folder|type|tipe|tag|status|sumber|source)\s*:\s*("[^"]+"|\S+)',
                      take_filter, raw, flags=re.I)

        phrases = re.findall(r'"([^"]+)"', rest)
        rest = re.sub(r'"[^"]*"', " ", rest)
        words = [w for w in re.split(r"\s+", rest.strip()) if len(w) >= 2]
        terms = [t.lower() for t in phrases + words]
        if not terms and not filters:
            return {"query": raw, "hits": [], "total": 0, "terms": [], "filters": {}}

        hits = []
        for rel, rec in d["notes"].items():
            if not self._pass_filters(rec, filters):
                continue
            title_l = rec["title"].lower()
            text_l = rec.get("text", "").lower()
            if not terms:                                  # hanya filter
                hits.append({"rel": rel, "score": 1, "snippet": self._snippet(rec, []),
                             "hit_title": False, "n": 0})
                continue
            score, found, total_n = 0, 0, 0
            first_term = ""
            for t in terms:
                c_title = title_l.count(t)
                c_body = text_l.count(t)
                if c_title or c_body:
                    found += 1
                if c_body and not first_term:
                    first_term = t
                total_n += c_body
                score += c_title * 12 + min(c_body, 25) * 2
            if not found:
                continue
            if found == len(terms):                        # semua kata muncul
                score += 18
            if rec.get("type") == "source":
                score += 4                                 # catatan sumber diutamakan
            hits.append({"rel": rel, "score": score,
                         "snippet": self._snippet(rec, terms),
                         "hit_title": any(t in title_l for t in terms),
                         "n": total_n,
                         "matched_term": first_term})

        hits.sort(key=lambda h: (-h["score"], d["notes"][h["rel"]]["title"]))
        out = []
        for h in hits[:limit]:
            rec = d["notes"][h["rel"]]
            matched_term = h.get("matched_term", "")
            raw_text = rec.get("body_raw", "") or rec.get("body", "") or rec.get("text", "")
            matched_sec = self._find_section(raw_text, matched_term) if matched_term else ""
            locs = list(rec.get("locations") or [])
            if matched_sec:
                if locs:
                    loc_first = dict(locs[0])
                    loc_first["locator"] = matched_sec
                    locs = [loc_first, *locs[1:]]
                else:
                    locs = [{"file": rec["title"], "source": rec["title"],
                             "path": rec.get("abs_path", ""), "locator": matched_sec,
                             "rel": h["rel"], "type": rec.get("format_label", "")}]
            out.append({
                "rel": h["rel"], "title": rec["title"], "folder": rec["folder"],
                "group": FOLDER_META.get(rec["folder"], (rec["folder"], ""))[0],
                "color": FOLDER_META.get(rec["folder"], ("", "#8ba3c7"))[1],
                "type": rec["type"], "status": rec["status"], "tags": rec["tags"],
                "words": rec["words"], "score": h["score"], "kena": h["n"],
                "snippet": h["snippet"], "locations": locs,
                "section": matched_sec,
                "format": rec.get("format", ""),
                "format_label": rec.get("format_label", ""),
                "badge_class": rec.get("badge_class", "text"),
                "abs_path": rec.get("abs_path", "")
            })
        return {"query": raw, "terms": terms, "filters": filters,
                "total": len(hits), "hits": out, "scanning": scanning}

    @staticmethod
    def _find_section(body: str, term: str) -> str:
        if not body or not term:
            return ""
        pos = body.lower().find(term.lower())
        if pos < 0:
            return ""
        line_start = body.rfind("\n", 0, pos) + 1
        line_end = body.find("\n", pos)
        if line_end < 0:
            line_end = len(body)
        curr_line = body[line_start:line_end].strip()
        m_curr = re.match(r"^#{1,4}\s+(.+)$", curr_line)
        if m_curr:
            return m_curr.group(1).strip()
        sub = body[:pos]
        matches = list(re.finditer(r"(?m)^#{1,4}\s+([^\n\r]+)", sub))
        if matches:
            return matches[-1].group(1).strip()
        return ""

    @staticmethod
    def _pass_filters(rec: dict, f: dict) -> bool:
        if "folder" in f and f["folder"] not in rec["folder"].lower():
            return False
        for key in ("type", "tipe"):
            if key in f and f[key] not in (rec.get("type") or "").lower():
                return False
        if "status" in f and f["status"] not in (rec.get("status") or "").lower():
            return False
        if "tag" in f and not any(f["tag"] in str(t).lower() for t in rec.get("tags") or []):
            return False
        for key in ("sumber", "source"):
            if key in f:
                names = [str(l.get("file", "")).lower() + " " + str(l.get("source", "")).lower()
                         for l in rec.get("locations", [])]
                if not any(f[key] in n for n in names):
                    return False
        return True

    @staticmethod
    def _snippet(rec: dict, terms: list[str], width: int = 260) -> str:
        """Cuplikan di sekitar kemunculan pertama; teks polos (penyorotan di klien)."""
        text = re.sub(r"\s+", " ", rec.get("text", "")).strip()
        if not text:
            return ""
        pos = -1
        for t in terms:
            p = text.lower().find(t)
            if p >= 0 and (pos < 0 or p < pos):
                pos = p
        if pos < 0:
            return text[:width] + ("…" if len(text) > width else "")
        start = max(0, pos - width // 3)
        end = min(len(text), start + width)
        s = text[start:end]
        return ("…" if start > 0 else "") + s + ("…" if end < len(text) else "")


# ------------------------------------------------- sinkronisasi berkas sumber

def _count_source_files(folder: Path, *, include_markdown: bool = True) -> int:
    """Count supported source files; ignore generated Markdown in Vault fallback."""
    try:
        return sum(1 for p in folder.rglob("*") if p.is_file()
                   and not p.name.startswith("~$")
                   and p.suffix.lower() in SourceSync.EXTS
                   and (include_markdown or p.suffix.lower() != ".md"))
    except Exception:
        return 0

def choose_source_dir(project: Path, vault: Path, requested: Path) -> Path:
    """Prefer Inbox-Sumber, then raw supported files already under Vault."""
    requested = requested.resolve()
    if _count_source_files(requested):
        return requested
    if _count_source_files(vault.resolve(), include_markdown=False):
        return vault.resolve()
    return requested


def viewer_config_path(data_root: Path) -> Path:
    return Path(data_root) / "viewer_config.json"


def _load_viewer_config(data_root: Path) -> dict:
    cfg_file = viewer_config_path(data_root)
    if not cfg_file.is_file():
        return {}
    try:
        data = json.loads(cfg_file.read_text("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_viewer_config(data_root: Path, existing: dict) -> Path:
    cfg_file = viewer_config_path(data_root)
    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = cfg_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, cfg_file)
    return cfg_file


def load_saved_folder(data_root: Path) -> Path | None:
    data = _load_viewer_config(data_root)
    raw = str(data.get("last_folder") or "").strip()
    if raw:
        try:
            p = Path(raw).resolve()
            if p.is_dir():
                return p
        except Exception:
            pass
    return None


def load_saved_folders(data_root: Path) -> list[str]:
    data = _load_viewer_config(data_root)
    items = data.get("saved_folders") or []
    out: list[str] = []
    seen: set[str] = set()
    if isinstance(items, list):
        for item in items:
            raw = str(item or "").strip()
            if not raw:
                continue
            try:
                p = Path(raw).resolve()
                if p.is_dir():
                    key = str(p).lower()
                    if key not in seen:
                        seen.add(key)
                        out.append(str(p))
            except Exception:
                continue
    return out


def add_saved_folder(data_root: Path, folder: Path) -> list[str]:
    resolved = str(Path(folder).resolve())
    existing = _load_viewer_config(data_root)
    current = load_saved_folders(data_root)
    if resolved.lower() not in {x.lower() for x in current}:
        current.append(resolved)
    existing["saved_folders"] = current
    _save_viewer_config(data_root, existing)
    return current


def remove_saved_folder(data_root: Path, raw_path: str) -> list[str]:
    target_key = str(raw_path or "").strip().lower()
    try:
        if target_key:
            target_key = str(Path(raw_path).resolve()).lower()
    except Exception:
        pass
    existing = _load_viewer_config(data_root)
    current = [x for x in load_saved_folders(data_root) if x.lower() != target_key]
    existing["saved_folders"] = current
    _save_viewer_config(data_root, existing)
    return current


def save_saved_folder(data_root: Path, folder: Path) -> Path:
    resolved = str(Path(folder).resolve())
    existing = _load_viewer_config(data_root)
    existing["last_folder"] = resolved
    current = load_saved_folders(data_root)
    if resolved.lower() not in {x.lower() for x in current}:
        current.append(resolved)
    existing["saved_folders"] = current
    return _save_viewer_config(data_root, existing)

class SourceSync:
    """Pantau folder sumber; bangun ulang vault via tools/kb.py bila ada perubahan.

    Tujuannya: pengguna menaruh/mengubah berkas di Inbox-Sumber lalu cukup
    me-refresh halaman — antarmuka mendeteksi perubahan, menjalankan pipeline di
    thread latar, dan memuat ulang data begitu selesai.
    """

    EXTS = {".pdf", ".docx", ".doc", ".xlsx", ".xls", ".xlsm", ".pptx", ".ppt",
            ".csv", ".txt", ".md", ".rtf", ".odt", ".ods", ".odp"}

    def __init__(self, project: Path, src: Path, index: VaultIndex, enabled: bool = True):
        self.project = project              # lokasi aplikasi/tools
        self.src = src
        self.index = index
        self.data_project = index.root.resolve().parent  # folder yang berisi Vault
        self.enabled = enabled
        self.lock = threading.Lock()
        self.running = False
        self.started_at = 0.0
        self.finished_at = 0.0
        self.last_ok: bool | None = None
        self.last_log: list[str] = []
        self.stamp_file = self.data_project / ".index" / "viewer_src_sig.json"

    # -- tanda tangan folder sumber ---------------------------------------
    def signature(self) -> list[list]:
        if not self.src.is_dir():
            return []
        out = []
        vault_fallback = self.src.resolve() == self.index.root.resolve()
        for p in sorted(self.src.rglob("*")):
            if (p.is_file() and p.suffix.lower() in self.EXTS
                    and not p.name.startswith("~$")
                    and not (vault_fallback and p.suffix.lower() == ".md")):
                st = p.stat()
                out.append([p.relative_to(self.src).as_posix(), st.st_size,
                            int(st.st_mtime)])
        return out

    def saved_signature(self) -> list[list]:
        try:
            return json.loads(self.stamp_file.read_text(encoding="utf-8"))["files"]
        except Exception:
            return self._seed_from_inventory()

    def _seed_from_inventory(self) -> list[list]:
        """Tanda tangan awal saat berkas penanda belum ada.

        Bila inventaris hasil build terakhir sudah memuat berkas sumber yang sama
        (nama + ukuran), vault dianggap sudah sesuai sehingga halaman tidak
        memicu bangun-ulang yang tidak perlu. Bila berbeda, kembalikan kosong →
        seluruh berkas terhitung 'baru' dan pipeline dijalankan.
        """
        inv = self.data_project / ".index" / "inventory.json"
        try:
            data = json.loads(inv.read_text(encoding="utf-8"))
            known = {(f["rel_path"], int(f["size_bytes"])) for f in data.get("files", [])}
        except Exception:
            return []
        now = self.signature()
        if known and known == {(r[0], r[1]) for r in now}:
            self.save_signature(now)
            return now
        return []

    def save_signature(self, sig: list[list]) -> None:
        try:
            self.stamp_file.parent.mkdir(parents=True, exist_ok=True)
            self.stamp_file.write_text(
                json.dumps({"files": sig, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")},
                           ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass                                   # gagal simpan: cukup deteksi ulang nanti


    def diff(self) -> dict:
        now, old = self.signature(), self.saved_signature()
        nmap = {r[0]: (r[1], r[2]) for r in now}
        omap = {r[0]: (r[1], r[2]) for r in old}
        baru = sorted(set(nmap) - set(omap))
        hilang = sorted(set(omap) - set(nmap))
        ubah = sorted(k for k in set(nmap) & set(omap) if nmap[k] != omap[k])
        return {"baru": baru, "hilang": hilang, "berubah": ubah,
                "total_sumber": len(now),
                "perlu_bangun": bool(baru or hilang or ubah)}

    # -- eksekusi pipeline -------------------------------------------------
    def _run_bundled(self, force: bool) -> tuple[int, list[str]]:
        """Dalam PyInstaller sys.executable adalah viewer, bukan python.exe."""
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                def stage(name: str, args: list[str]) -> int:
                    script = PIPELINE_TOOLS / f"{name}.py"
                    spec = importlib.util.spec_from_file_location(f"viewer_pipeline_{name}", script)
                    if spec is None or spec.loader is None:
                        raise RuntimeError(f"pipeline tidak tersedia: {script}")
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    return module.main(args)
                args = ["--src", str(self.src), "--root", str(self.data_project)]
                if force:
                    args.append("--force")
                rc = stage("extract", args)
                if rc:
                    print(f"extract.py keluar dengan kode {rc}; melanjutkan build")
                rc_build = stage("build_vault", ["--root", str(self.data_project)])
            return rc_build, output.getvalue().splitlines()
        except Exception as exc:
            return 1, output.getvalue().splitlines() + [f"Pipeline gagal: {type(exc).__name__}: {exc}"]

    def state(self) -> dict:
        direct = self.src == self.index.root
        if direct:
            snapshot, _ = self.index.peek(refresh=False)
            d = {"baru": [], "hilang": [], "berubah": [], "perlu_bangun": False,
                 "total_sumber": snapshot["stats"]["berkas_md"]}
        else:
            d = self.diff()
        with self.lock:
            running, ok = self.running, self.last_ok
            log, fin = list(self.last_log[-12:]), self.finished_at
            dur = (time.time() if running else fin) - self.started_at
        return {"aktif": self.enabled and not direct, "berjalan": running,
                "durasi": round(max(0.0, dur), 1) if self.started_at else 0.0,
                "terakhir_ok": ok, "selesai_pada": fin, "log": log,
                "src": str(self.src), "src_ada": self.src.is_dir(), **d}

    def start(self, force: bool = False) -> dict:
        with self.lock:
            if self.running:
                return {"mulai": False, "alasan": "sudah berjalan"}
            if not self.src.is_dir():
                return {"mulai": False, "alasan": f"folder sumber tidak ada: {self.src}"}
            self.running = True
            self.started_at = time.time()
            self.last_log = []
        threading.Thread(target=self._run, args=(force,), daemon=True).start()
        return {"mulai": True}

    def _run(self, force: bool) -> None:
        sig = self.signature()
        # Berkas yang hilang atau berubah butuh bangun ulang penuh supaya catatan
        # usang benar-benar dibuang (prune); berkas baru saja cukup inkremental.
        d = self.diff()
        if d["hilang"] or d["berubah"]:
            force = True
        ok = False
        lines: list[str] = []
        try:
            if getattr(sys, "frozen", False):
                rc, lines = self._run_bundled(force)
                ok = rc == 0
            else:
                cmd = [sys.executable, str(PIPELINE_TOOLS / "kb.py"),
                       "--src", str(self.src), "--root", str(self.data_project)]
                if force:
                    cmd.append("--force")
                proc = subprocess.run(cmd, cwd=str(self.project), capture_output=True,
                                      text=True, encoding="utf-8", errors="replace",
                                      timeout=3600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                lines = [l for l in (proc.stdout or "").splitlines() if l.strip()]
                if proc.returncode != 0:
                    lines += ["--- stderr ---"] + (proc.stderr or "").splitlines()[-6:]
                ok = proc.returncode == 0
            if ok:
                self.save_signature(sig)
                self.index.invalidate()
                self.index.start_background_scan()
        except Exception as e:
            lines.append(f"GAGAL menjalankan kb.py: {type(e).__name__}: {e}")
        with self.lock:
            self.running = False
            self.finished_at = time.time()
            self.last_ok = ok
            self.last_log = lines[-40:]


# ------------------------------------------------------- reveal berkas Windows

def _win_reveal(target: Path, mode: str) -> tuple[bool, str]:
    """Buka File Explorer dengan berkas *tersorot* di Windows.

    Cara utama memakai API shell SHOpenFolderAndSelectItems. Ini lebih akurat
    daripada `explorer /select,"<path>"`: Explorer memakai satu instans bersama,
    jadi bila sudah ada jendela terbuka, perintah /select sering hanya mengaktifkan
    jendela lama tanpa memindah folder maupun menyorot berkasnya — inilah sebab
    "buka lokasi" terasa tidak akurat. API shell selalu menyorot item yang benar,
    dan sekaligus menangani nama berkas dengan spasi, koma, atau tanda kutip yang
    membuat baris perintah /select salah parse.

    Mengembalikan (berhasil, alasan_bila_gagal).
    """
    import ctypes

    if mode != "select":
        # folder: cukup buka foldernya
        try:
            os.startfile(str(target))       # type: ignore[attr-defined]
            return True, ""
        except OSError as e:
            return False, f"gagal membuka folder: {e}"

    folder_pidl = item_pidl = None
    try:
        ole = ctypes.OleDLL("ole32")
        # WinDLL, bukan OleDLL: ILCreateFromPathW mengembalikan pointer PIDL,
        # bukan HRESULT — bila dibungkus OleDLL, ctypes salah menafsirkan
        # nilainya sebagai kode galat.
        shell = ctypes.WinDLL("shell32")
        shell.ILCreateFromPathW.restype = ctypes.c_void_p
        shell.ILCreateFromPathW.argtypes = [ctypes.c_wchar_p]
        shell.ILFree.restype = None
        shell.ILFree.argtypes = [ctypes.c_void_p]
        shell.SHOpenFolderAndSelectItems.restype = ctypes.c_int
        shell.SHOpenFolderAndSelectItems.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint]

        ole.CoInitialize(None)
        win = str(target).replace("/", "\\")
        folder_pidl = shell.ILCreateFromPathW(str(Path(win).parent))
        item_pidl = shell.ILCreateFromPathW(win)
        if folder_pidl and item_pidl:
            arr = (ctypes.c_void_p * 1)(item_pidl)
            hr = shell.SHOpenFolderAndSelectItems(folder_pidl, 1, arr, 0)
            if hr == 0:
                return True, ""
    except Exception:
        pass                                # jatuh ke cara baris perintah
    finally:
        try:
            import ctypes as _c
            _s = _c.WinDLL("shell32")
            _s.ILFree.restype = None
            _s.ILFree.argtypes = [_c.c_void_p]
            if item_pidl:
                _s.ILFree(item_pidl)
            if folder_pidl:
                _s.ILFree(folder_pidl)
        except Exception:
            pass

    # Cadangan: baris perintah. Harus SATU string dengan path dalam tanda kutip;
    # bila dikirim sebagai list, subprocess mengutip "/select,<path>" utuh dan
    # Explorer mengabaikannya.
    try:
        win = str(target).replace("/", "\\")
        subprocess.Popen(f'explorer /select,"{win}"', shell=True)
        return True, ""
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


# ---------------------------------------------------------------- HTTP handler

class LocalViewerServer(ThreadingHTTPServer):
    """Bind eksklusif: di Windows jangan ambil-alih port instance viewer lain."""
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Handler(BaseHTTPRequestHandler):
    server_version = "ObsidianKBViewer/1.3"
    protocol_version = "HTTP/1.1"          # koneksi keep-alive; semua respons ber-Content-Length
    index: VaultIndex          # disuntik saat pembuatan server
    sync: SourceSync
    allow_reveal: bool = True
    config_root: Path | None = None

    def log_message(self, fmt, *args):      # ringkas: satu baris per permintaan
        try:
            print(f"  {self.address_string()} {fmt % args}", flush=True)
        except (BrokenPipeError, OSError, ValueError):
            pass                            # stdout ditutup/dipipe: jangan matikan respons

    # -- util respons ------------------------------------------------------
    def _send(self, body: bytes, ctype: str, code: int = 200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        self._send(json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8", code)

    def _local_only(self) -> bool:
        """Tolak permintaan aksi dari luar loopback, apa pun --host-nya."""
        return str(self.client_address[0]) in ("127.0.0.1", "::1", "localhost")

    # -- routing -----------------------------------------------------------
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path in ("/", "/index.html"):
                return self._asset("index.html")
            if u.path.startswith("/assets/"):
                return self._asset(u.path[len("/assets/"):])
            if u.path == "/api/stats":
                d, scanning = self.index.peek()
                return self._json({"stats": d["stats"], "root": d["root"],
                                   "tags": d["tags"],
                                   "generated_at": d["generated_at"],
                                   "sumber": d["stats"]["berkas_md"],
                                   "src": str(self.sync.src),
                                   "scanning": scanning,
                                   "catalog_revision": d.get("catalog_revision", 0),
                                   "scan_done": self.index.scan_done,
                                   "scan_total": self.index.scan_total})
            if u.path == "/api/tree":
                d, _ = self.index.peek()
                return self._json({"folders": d["folders"], "meta": FOLDER_META, "root": d["root"]})
            if u.path == "/api/notulen/participants":
                return self._json({"participants": self._participants_read()})
            if u.path == "/api/calendar":
                return self._calendar_list(q.get("month", [""])[0])
            if u.path == "/api/folders":
                root = self.index.root.resolve()
                folders = ["Notulen"] + sorted(
                    p.relative_to(root).as_posix() for p in root.rglob("*")
                    if p.is_dir() and "." not in p.name and p.relative_to(root).as_posix() != "Notulen"
                )
                return self._json({"folders": list(dict.fromkeys(folders)), "default": "Notulen"})
            if u.path == "/api/graph":
                return self._json(self.index.get()["graph"])
            if u.path == "/api/note":
                return self._note(q.get("p", [""])[0])
            if u.path == "/api/share/download":
                return self._share_download(q.get("p", [""])[0])
            if u.path == "/api/search":
                lim = max(1, min(200, int((q.get("limit", ["60"])[0] or "60"))))
                return self._json(self.index.search(q.get("q", [""])[0], lim))
            if u.path == "/api/sync":
                return self._json(self.sync.state())
            if u.path == "/api/kanban":
                return self._kanban_board()
            if u.path == "/api/tasks":
                return self._json(self._tasks_list())
            if u.path == "/api/analyze":
                return self._analyze()
            if u.path == "/api/canvas/list":
                return self._canvas_list()
            if u.path == "/api/canvas":
                return self._canvas_read(q.get("file", [""])[0])
            if u.path == "/api/folder":
                return self._folder_info()
            if u.path == "/api/folder/status":
                return self._folder_status()
            if u.path == "/api/update/status":
                return self._update_status()
            return self._json({"error": "not found"}, 404)
        except BrokenPipeError:
            pass
        except Exception as e:                                  # jangan matikan server
            return self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    def do_POST(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if u.path.startswith("/api/notulen") and length > NOTULEN_MAX_REQUEST_BYTES:
                return self._json({"error": "payload notulen maksimal 30 MB"}, 413)
            raw = self.rfile.read(length) if length else b""
            if not self._local_only():
                return self._json({"error": "hanya dari localhost"}, 403)
            if u.path == "/api/sync":
                if not self.sync.enabled:
                    return self._json({"error": "sinkronisasi dimatikan (--no-autosync)"}, 403)
                force = q.get("force", ["0"])[0] in ("1", "true", "ya")
                res = self.sync.start(force=force)
                return self._json({**res, **self.sync.state()})
            if u.path == "/api/reveal":
                return self._reveal(raw)
            if u.path == "/api/open":
                return self._open_file(raw)
            if u.path == "/api/kanban":
                return self._kanban_save(raw)
            if u.path == "/api/tasks":
                return self._task_save(raw)
            if u.path == "/api/tasks/toggle":
                return self._task_toggle(raw)
            if u.path == "/api/notulen/participants":
                return self._participants_add(raw)
            if u.path == "/api/calendar":
                return self._calendar_write(raw, False)
            if u.path == "/api/calendar/import":
                return self._calendar_import(raw)
            if u.path == "/api/calendar/reveal":
                return self._calendar_reveal()
            if u.path in ("/api/notulen", "/api/note"):
                return self._note_save(raw, content_type=self.headers.get("Content-Type", ""))
            if u.path == "/api/notulen/save-as":
                # Dialog native hanya dari halaman viewer yang sama; bukan path POST bebas.
                origin = self.headers.get("Origin", "")
                if origin != f"http://127.0.0.1:{self.server.server_port}":
                    return self._json({"error": "permintaan harus berasal dari viewer lokal"}, 403)
                return self._note_save(raw, external=True, content_type=self.headers.get("Content-Type", ""))
            if u.path == "/api/import":
                return self._import_folders(raw)
            if u.path == "/api/package":
                return self._make_package(raw)
            if u.path == "/api/share/file":
                return self._share_file_zip(raw)
            if u.path == "/api/canvas":
                return self._canvas_save(raw)
            if u.path == "/api/canvas/build":
                return self._canvas_build(raw)
            if u.path == "/api/canvas/to-kanban":
                return self._canvas_to_kanban(raw)
            if u.path == "/api/folder":
                return self._folder_set(raw)
            if u.path == "/api/folder/rescan":
                return self._folder_rescan()
            if u.path == "/api/folder/bookmark":
                return self._folder_bookmark(raw)
            if u.path == "/api/folder/browse":
                return self._folder_browse()
            if u.path == "/api/update/check":
                return self._update_check(raw)
            if u.path == "/api/update/apply":
                return self._update_apply(raw)
            return self._json({"error": "not found"}, 404)
        except BrokenPipeError:
            pass
        except Exception as e:
            return self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    def do_PUT(self):
        length=int(self.headers.get("Content-Length") or 0); raw=self.rfile.read(length)
        if not self._local_only(): return self._json({"error":"hanya dari localhost"},403)
        u_path = urlparse(self.path).path
        if u_path == "/api/calendar": return self._calendar_write(raw, True)
        if u_path == "/api/note": return self._note_update(raw)
        return self._json({"error":"not found"},404)

    def do_DELETE(self):
        if not self._local_only(): return self._json({"error":"hanya dari localhost"},403)
        u=urlparse(self.path)
        if u.path!="/api/calendar": return self._json({"error":"not found"},404)
        target=self._calendar_target(parse_qs(u.query).get("path",[""])[0])
        if isinstance(target,tuple): return self._json({"error":target[1]},target[0])
        target.unlink(); self.index.invalidate(); return self._json({"ok":True})

    def _calendar_target(self, rel):
        root=(self.index.root/"Jadwal").resolve(); p=Path(str(rel).replace("\\","/"))
        target=(self.index.root/p).resolve()
        if p.is_absolute() or root not in target.parents or target.suffix.lower()!=".md": return (403,"path jadwal tidak valid")
        if not target.is_file(): return (400,"jadwal tidak ditemukan")
        fm,_=split_frontmatter(target.read_text("utf-8"))
        return target if fm.get("type")=="jadwal" else (403,"bukan jadwal")

    def _calendar_import(self, raw):
        """Preview/import paste agenda: header tanggal polos, lalu bullet '- '."""
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
            text = str(body.get("text", "")).replace("\r\n", "\n").replace("\r", "\n")
            if not text or len(text) > 200_000: raise ValueError("teks kosong atau terlalu besar")
            months = {"januari":1,"februari":2,"maret":3,"april":4,"mei":5,"juni":6,"juli":7,"agustus":8,"september":9,"oktober":10,"november":11,"desember":12}
            events, current = [], None
            header = re.compile(r"^(?:(?:Senin|Selasa|Rabu|Kamis|Jumat|Sabtu|Minggu),\s*)?(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})$", re.I)
            for number, line in enumerate(text.split("\n"), 1):
                value = line.strip()
                if not value: continue
                match = header.fullmatch(value)
                if match:
                    month = months.get(match.group(2).casefold())
                    if not month: raise ValueError(f"bulan tidak valid di baris {number}")
                    current = datetime.date(int(match.group(3)), month, int(match.group(1))).isoformat()
                elif value.startswith("- "):
                    title = value[2:].strip()
                    if not current or not title or len(title) > 200: raise ValueError(f"kegiatan tidak valid di baris {number}")
                    events.append({"date":current,"title":title})
                else: raise ValueError(f"format baris {number} tidak dikenali; gunakan header tanggal polos atau '- kegiatan'")
            if not events or len(events) > 500: raise ValueError("harus ada 1-500 kegiatan")
        except Exception as exc:
            return self._json({"error": str(exc) or "format agenda tidak valid"}, 400)
        preview = {"count":len(events),"dates":len({e["date"] for e in events}),"events":events}
        if not bool(body.get("confirm")): return self._json(preview)
        folder = self.index.root / "Jadwal"; folder.mkdir(parents=True, exist_ok=True)
        paths=[]
        for event in events:
            stem=re.sub(r'[<>:"/\\|?*\x00-\x1f]',"-",event["title"]).strip(" .")[:120] or "Jadwal"
            target=folder/f'{event["date"]} - {stem}.md'; n=2
            while target.exists(): target=folder/f'{event["date"]} - {stem} ({n}).md'; n+=1
            target.write_text(f'---\ntype: jadwal\ndate: {event["date"]}\ntime: \ntitle: {json.dumps(event["title"], ensure_ascii=False)}\nlocation: ""\nperson: ""\ntags: [jadwal]\n---\n\n',"utf-8")
            paths.append(target.relative_to(self.index.root).as_posix())
        self.index.invalidate()
        return self._json({**preview,"created":len(paths),"paths":paths}, 201)

    def _calendar_reveal(self):
        """Buka folder Jadwal yang diturunkan dari Vault aktif, bukan dari browser."""
        root = self.index.root.resolve()
        folder = (self.index.root / "Jadwal").resolve()
        try:
            folder.relative_to(root)
        except ValueError:
            return self._json({"error": "folder Jadwal berada di luar Vault"}, 403)
        folder.mkdir(parents=True, exist_ok=True)
        ok, error = _win_reveal(folder, "folder")
        if not ok:
            return self._json({"error": error or "gagal membuka Folder Jadwal"}, 500)
        return self._json({"ok": True, "folder": "Jadwal"})

    def _calendar_list(self, month):
        try:
            d=datetime.date.fromisoformat(month+"-01")
            if d.strftime("%Y-%m")!=month: raise ValueError()
        except ValueError:return self._json({"error":"month harus YYYY-MM valid"},400)
        events=[]
        for p in (self.index.root/"Jadwal").glob(month+"-*.md"):
            fm,body=split_frontmatter(p.read_text("utf-8"))
            if fm.get("type")=="jadwal": events.append({**fm,"notes":body.strip(),"path":p.relative_to(self.index.root).as_posix()})
        return self._json({"events":events})

    def _calendar_write(self, raw, update):
        try:
            b=json.loads(raw.decode() or "{}"); title=str(b.get("title","")).strip(); date=str(b.get("date", "")); tm=str(b.get("time", ""))
            if not title or len(title)>200 or datetime.date.fromisoformat(date).isoformat()!=date: raise ValueError()
            if tm and (not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d",tm)): raise ValueError()
        except Exception:return self._json({"error":"payload, tanggal, atau waktu tidak valid"},400)
        old=None
        if update:
            old=self._calendar_target(b.get("path",""))
            if isinstance(old,tuple):return self._json({"error":old[1]},old[0])
        folder=self.index.root/"Jadwal"; folder.mkdir(exist_ok=True)
        stem=re.sub(r'[<>:"/\\|?*\x00-\x1f]',"-",title).strip(" .")[:120] or "Jadwal"; target=folder/f"{date} - {stem}.md"; n=2
        while target.exists() and target!=old: target=folder/f"{date} - {stem} ({n}).md"; n+=1
        val=lambda k,limit: str(b.get(k,"")).replace("\r"," ").replace("\n"," ")[:limit]
        text=f'---\ntype: jadwal\ndate: {date}\ntime: {tm}\ntitle: {json.dumps(title,ensure_ascii=False)}\nlocation: {json.dumps(val("location",500),ensure_ascii=False)}\nperson: {json.dumps(val("person",200),ensure_ascii=False)}\ntags: [jadwal]\n---\n\n{str(b.get("notes","")).strip()}\n'
        target.write_text(text,"utf-8");
        if old and old!=target: old.unlink()
        self.index.invalidate(); return self._json({"ok":True,"path":target.relative_to(self.index.root).as_posix()},200 if update else 201)

    def _analyze(self):
        data = self.index.get()
        notes = data.get("notes", {})
        if not isinstance(notes, dict):
            notes = {}
        root = self.index.root.resolve()
        folder_counts: dict[str, dict[str, int]] = {}
        tags: collections.Counter = collections.Counter()
        titles: dict[str, list[str]] = collections.defaultdict(list)
        known: set[str] = set()
        no_frontmatter, largest = [], []
        incoming: collections.Counter = collections.Counter()
        outgoing: collections.Counter = collections.Counter()

        for rel, rec in notes.items():
            folder = str(rec.get("folder", "."))
            item = folder_counts.setdefault(folder, {"notes": 0, "words": 0})
            item["notes"] += 1
            item["words"] += int(rec.get("words", 0) or 0)
            for tag in rec.get("tags") or []:
                tags[str(tag).lstrip("#")] += 1
            title = str(rec.get("title") or Path(rel).stem)
            titles[title].append(rel)
            known.add(title.casefold())
            known.update(str(a).casefold() for a in rec.get("aliases") or [])
            largest.append({"rel": rel, "bytes": int(rec.get("size", 0) or 0),
                            "words": int(rec.get("words", 0) or 0)})
            try:
                if not (root / rel).read_text("utf-8").startswith("---"):
                    no_frontmatter.append(rel)
            except Exception:
                no_frontmatter.append(rel)

        broken = []
        title_to_rel = {}
        for rel, rec in notes.items():
            title_to_rel.setdefault(str(rec.get("title") or Path(rel).stem).casefold(), rel)
            for alias in rec.get("aliases") or []:
                title_to_rel.setdefault(str(alias).casefold(), rel)
        for rel, rec in notes.items():
            for target in rec.get("links") or []:
                dest = title_to_rel.get(str(target).casefold())
                if dest is None:
                    broken.append({"from": rel, "target": target})
                elif dest != rel:
                    outgoing[rel] += 1
                    incoming[dest] += 1

        task_total = task_done = overdue = due_today = 0
        today = datetime.date.today()
        for path in root.rglob("*.md"):
            try:
                lines = path.read_text("utf-8").splitlines()
            except Exception:
                continue
            for line in lines:
                match = re.match(r"\s*- \[( |x|X)\]\s+", line)
                if not match:
                    continue
                task_total += 1
                done = match.group(1).lower() == "x"
                task_done += int(done)
                due = re.search(r"(?:📅|due::)\s*(\d{4}-\d{2}-\d{2})", line)
                if due and not done:
                    try:
                        date = datetime.date.fromisoformat(due.group(1))
                        overdue += int(date < today)
                        due_today += int(date == today)
                    except ValueError:
                        pass

        all_files = [p for p in root.rglob("*") if p.is_file()]
        folders = [{"folder": name, **counts} for name, counts in folder_counts.items()]
        folders.sort(key=lambda x: (-x["notes"], x["folder"].casefold()))
        duplicates = [{"title": title, "files": files}
                      for title, files in titles.items() if len(files) > 1]
        duplicates.sort(key=lambda x: x["title"].casefold())
        orphans = sorted(rel for rel in notes if not incoming[rel] and not outgoing[rel])
        return self._json({
            "generated_at": datetime.datetime.now().astimezone().isoformat(),
            "root": str(root),
            "totals": {"notes": len(notes),
                       "words": sum(int(r.get("words", 0) or 0) for r in notes.values()),
                       "folders": len(folder_counts),
                       "attachments": sum(p.suffix.lower() != ".md" for p in all_files),
                       "bytes": sum(p.stat().st_size for p in all_files)},
            "folders": folders[:50],
            "tags": [{"tag": tag, "count": count} for tag, count in tags.most_common(30)],
            "broken_links": broken[:100], "orphans": orphans[:100],
            "duplicate_titles": duplicates[:50], "no_frontmatter": no_frontmatter[:100],
            "largest": sorted(largest, key=lambda x: -x["bytes"])[:10],
            "tasks": {"total": task_total, "open": task_total - task_done,
                      "done": task_done, "overdue": overdue, "due_today": due_today},
        })

    @staticmethod
    def _file_hash(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def _import_folders(self, raw: bytes):
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return self._json({"error": "body harus JSON"}, 400)
        sources = body.get("sources")
        if not isinstance(sources, list) or not sources:
            return self._json({"error": "sources wajib berupa list non-kosong"}, 400)
        source_paths = [Path(str(value)) for value in sources]
        if any(not p.is_absolute() or not p.is_dir() for p in source_paths):
            return self._json({"error": "setiap source harus folder absolut yang ada"}, 400)
        root = self.index.root.resolve()
        dest_value = str(body.get("dest") or "01-Sources")
        dest_input = Path(dest_value)
        dest = (root / dest_input).resolve()
        if dest_input.is_absolute() or (dest != root and root not in dest.parents):
            return self._json({"error": "folder harus berada di dalam Vault"}, 403)
        include_attachments = bool(body.get("include_attachments", False))
        dry_run = bool(body.get("dry_run", False))
        candidates = []
        for source in source_paths:
            candidates.extend((source, p) for p in source.rglob("*") if p.is_file())
        if len(candidates) > 5000:
            message = "terlalu banyak berkas (>5000), pilih folder lebih kecil"
            return self._json({"error": message}, 400)

        imported = identical = large = renamed = 0
        errors, files = [], []
        planned: dict[Path, str] = {}
        for source, path in candidates:
            suffix = path.suffix.lower()
            if suffix not in (".md", ".markdown", ".txt") and not include_attachments:
                continue
            try:
                if path.stat().st_size > 25 * 1024 * 1024:
                    large += 1
                    continue
                rel = path.relative_to(source)
                if suffix in (".markdown", ".txt"):
                    rel = rel.with_suffix(".md")
                target = dest / source.name / rel
                digest = self._file_hash(path)
                original = target
                number = 2
                while target.exists() or target in planned:
                    old_hash = (planned.get(target) or
                                (self._file_hash(target) if target.is_file() else ""))
                    if old_hash == digest:
                        identical += 1
                        target = None
                        break
                    target = original.with_name(
                        f"{original.stem} ({number}){original.suffix}")
                    number += 1
                if target is None:
                    continue
                renamed += int(target != original)
                planned[target] = digest
                imported += 1
                if len(files) < 200:
                    files.append(target.relative_to(root).as_posix())
                if not dry_run:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, target)
            except Exception as exc:
                if len(errors) < 20:
                    errors.append(f"{path}: {type(exc).__name__}: {exc}")
        if not dry_run and imported:
            self.index.invalidate()
        return self._json({"ok": True, "dry_run": dry_run, "dest": str(dest),
                           "imported": imported, "skipped_identical": identical,
                           "skipped_large": large, "renamed": renamed,
                           "errors": errors, "files": files})

    def _make_package(self, raw: bytes):
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
            desktop = Path.home() / "Desktop"
            out_dir = Path(str(body.get("out_dir") or
                               (desktop if desktop.is_dir() else Path.home()))).resolve()
            vault_root = self.index.root.resolve()
            if out_dir == vault_root or vault_root in out_dir.parents:
                return self._json({"error": "output package wajib berada di luar Vault"}, 403)
            out_dir.mkdir(parents=True, exist_ok=True)
            default = time.strftime("ObsidianVaultShare-%Y%m%d-%H%M.zip")
            name = str(body.get("name") or default).strip()
            if not name.lower().endswith(".zip"):
                name += ".zip"
            if Path(name).name != name or name in (".zip", "..zip"):
                return self._json({"error": "name tidak valid"}, 400)
            target = out_dir / name
            if target.exists():
                return self._json({"error": "file ZIP sudah ada; pilih nama lain"}, 409)
            include_vault = bool(body.get("include_vault", True))
            include_app = bool(body.get("include_app", True))
            include_sources = bool(body.get("include_sources", False))
            frozen = bool(getattr(sys, "frozen", False))
            # Sumber exe: saat frozen pakai exe sendiri; saat dijalankan dari
            # sumber, cari hasil build agar paket tetap bisa dipasang.
            exe_src = Path(sys.executable) if frozen else None
            if not include_app:
                exe_src = None
            if include_app and exe_src is None:
                app_dir = self.index.root.resolve().parent
                for cand in (app_dir / "ObsidianViewer.exe",
                             app_dir / "build_exe" / "dist" / "ObsidianViewer.exe"):
                    if cand.is_file():
                        exe_src = cand
                        break
            excluded = {"_backup", "_selftest", "dist", "build_exe",
                        "node_modules", ".git"}
            install = "\r\n".join([
                "@echo off",
                "setlocal",
                'cd /d "%~dp0"',
                'set "DEST=%LOCALAPPDATA%\\ObsidianLocalViewer"',
                'if not exist "%DEST%" mkdir "%DEST%"',
                'if exist "ObsidianViewer.exe" copy /Y "ObsidianViewer.exe" "%DEST%\\" >nul',
                'if not exist "Vault" goto skipvault',
                'if not exist "%DEST%\\Vault" (',
                '  echo Menyalin Vault ke "%DEST%\\Vault" ...',
                '  xcopy "Vault" "%DEST%\\Vault\\" /E /I /Q >nul',
                ') else (',
                '  echo Vault lama ditemukan - disalin ke "Vault-Baru" agar tidak tertimpa.',
                '  xcopy "Vault" "%DEST%\\Vault-Baru\\" /E /I /Q >nul',
                ')',
                ":skipvault",
                'if not exist "%DEST%\\ObsidianViewer.exe" goto noexe',
                'powershell -NoProfile -ExecutionPolicy Bypass -Command "$w=New-Object'
                " -ComObject WScript.Shell; $s=$w.CreateShortcut([IO.Path]::Combine("
                "[Environment]::GetFolderPath('Desktop'),'Obsidian Viewer.lnk'));"
                " $s.TargetPath=$env:LOCALAPPDATA+'\\ObsidianLocalViewer\\ObsidianViewer.exe';"
                " $s.WorkingDirectory=$env:LOCALAPPDATA+'\\ObsidianLocalViewer';"
                ' $s.Save()"',
                'start "" "%DEST%\\ObsidianViewer.exe"',
                "echo Selesai. Shortcut Obsidian Viewer dibuat di Desktop.",
                "goto done",
                ":noexe",
                "echo ObsidianViewer.exe tidak ada di paket ini - Vault sudah disalin ke:",
                'echo   %DEST%',
                ":done",
                "pause",
                "",
            ])
            readme = (
                "INSTALASI OBSIDIAN LOCAL VIEWER\r\n\r\n"
                "1. Ekstrak SELURUH isi ZIP ke satu folder.\r\n"
                "2. Klik dua kali Install.cmd.\r\n"
                "3. Izinkan bila Windows/SmartScreen meminta konfirmasi.\r\n"
                "4. Buka shortcut 'Obsidian Viewer' di Desktop.\r\n\r\n"
                "Aplikasi dipasang ke %LOCALAPPDATA%\\ObsidianLocalViewer, jadi path\r\n"
                "menyesuaikan nama pengguna di laptop tujuan secara otomatis.\r\n"
                "Vault yang sudah ada TIDAK ditimpa: bila folder Vault sudah ada,\r\n"
                "isi paket disalin ke folder Vault-Baru di sebelahnya.\r\n"
                "Server hanya berjalan di 127.0.0.1:8787 tanpa autentikasi, jadi\r\n"
                "hanya bisa diakses dari laptop itu sendiri.\r\n")
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
                if exe_src is not None and exe_src.is_file():
                    archive.write(exe_src, "ObsidianViewer.exe")
                if include_vault:
                    for path in self.index.root.rglob("*"):
                        rel = path.relative_to(self.index.root)
                        if (not path.is_file() or any(part.startswith(".") or part in excluded
                                                     for part in rel.parts)):
                            continue
                        archive.write(path, (Path("Vault") / rel).as_posix())
                source_root = self.sync.src.resolve()
                if include_sources and source_root.is_dir() and source_root != vault_root:
                    for path in source_root.rglob("*"):
                        rel = path.relative_to(source_root)
                        if (path.is_file() and not any(part.startswith(".") or part in excluded
                                                       for part in rel.parts)):
                            archive.write(path, (Path("Sumber-Asli") / rel).as_posix())
                archive.writestr("Install.cmd", install)
                archive.writestr("README-INSTALL.txt", readme)
                entries = len(archive.infolist())
            digest = self._file_hash(target)
            result = {"ok": True, "path": str(target), "bytes": target.stat().st_size,
                      "sha256": digest, "entries": entries,
                      "exe_included": bool(exe_src is not None and exe_src.is_file())}
            if not result["exe_included"]:
                result["note"] = ("Paket tanpa ObsidianViewer.exe (build belum ada); "
                                  "paket hanya berisi Vault + README.")
            elif not frozen:
                result["note"] = f"EXE diambil dari hasil build: {exe_src}"
            return self._json(result)
        except Exception as exc:
            return self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)

    def _tasks_dir(self) -> Path:
        d = (self.index.root / "01-Sources").resolve()
        if self.index.root.resolve() not in d.parents:
            raise ValueError("folder task tidak valid")
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _tasks_list(self) -> dict:
        tasks = []
        for p in sorted(self._tasks_dir().glob("*.md")):
            text = p.read_text("utf-8")
            for no, line in enumerate(text.splitlines(), 1):
                m = CARD_RE.match(line)
                if not m:
                    continue
                done, title = _card_state(m.group(1), m.group(2))
                if not title:
                    continue
                due = re.search(r"(?:📅|due::)\s*(\d{4}-\d{2}-\d{2})", title)
                tasks.append({"id": f"{p.name}:{no}", "file": p.name,
                              "line": no, "title": title,
                              "done": done,
                              "due": due.group(1) if due else ""})
        return {"tasks": tasks, "folder": str(self._tasks_dir())}

    def _task_save(self, raw: bytes):
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return self._json({"error": "body harus JSON"}, 400)
        title = str(body.get("title") or "").strip()
        if not title or len(title) > 300:
            return self._json({"error": "title wajib, maksimal 300 karakter"}, 400)
        due = str(body.get("due") or "").strip()
        if due and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
            return self._json({"error": "due harus YYYY-MM-DD"}, 400)
        note = str(body.get("note") or "").strip()
        if note and not re.fullmatch(r"[A-Za-z0-9_./ -]+", note):
            return self._json({"error": "note harus nama/path catatan relatif"}, 400)
        done = bool(body.get("done", False))
        link = f" [[{Path(note).stem}]]" if note else ""
        suffix = f" 📅 {due}" if due else ""
        line = f"- [{'x' if done else ' '}] {title}{link}{suffix}"
        filename = str(body.get("file") or "Todo.md").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]+\.md", filename):
            return self._json({"error": "file tidak valid"}, 400)
        d = self._tasks_dir()
        target = (d / filename).resolve()
        if d.resolve() not in target.parents:
            return self._json({"error": "path task tidak valid"}, 400)
        with target.open("a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")
        return self._json({"ok": True, "file": filename, "line": line})

    def _task_toggle(self, raw: bytes):
        """Ubah status centang satu baris todo di berkas Markdown-nya.

        Fail-closed: baris yang dituju harus benar-benar berupa kartu centang
        dan judulnya harus sama dengan yang dikirim UI, supaya perubahan tidak
        pernah mengenai baris lain bila berkas sudah berubah di belakang layar.
        """
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return self._json({"error": "body harus JSON"}, 400)
        filename = str(body.get("file") or "").strip()
        if not filename.endswith(".md") or any(c in filename for c in "\\/:*?\"<>|") \
                or filename.startswith("."):
            return self._json({"error": "file todo tidak valid"}, 400)
        try:
            no = int(body.get("line", 0))
        except (TypeError, ValueError):
            return self._json({"error": "line harus angka"}, 400)
        if no < 1:
            return self._json({"error": "line harus angka >= 1"}, 400)
        want = str(body.get("title") or "").strip()
        done = bool(body.get("done", False))

        d = self._tasks_dir()
        target = (d / filename).resolve()
        if d.resolve() not in target.parents or not target.is_file():
            return self._json({"error": "todo tidak ditemukan"}, 404)

        text = target.read_text("utf-8")
        lines = text.splitlines()
        if no > len(lines):
            return self._json({"error": "line di luar berkas"}, 409)
        m = CARD_RE.match(lines[no - 1])
        if not m:
            return self._json({"error": "baris itu bukan todo"}, 409)
        _, title = _card_state(m.group(1), m.group(2))
        if want and title != want:
            return self._json({"error": "todo sudah berubah, muat ulang dulu"}, 409)

        indent = re.match(r"^\s*", lines[no - 1]).group(0)
        bullet = lines[no - 1].lstrip()[0]
        lines[no - 1] = f"{indent}{bullet} [{'x' if done else ' '}] {title}"
        tail = "\n" if text.endswith("\n") else ""
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text("\n".join(lines) + tail, encoding="utf-8", newline="\n")
        tmp.replace(target)
        return self._json({"ok": True, "file": filename, "line": no,
                           "done": done, "text": lines[no - 1]})

    def _kanban_board(self):
        p = self.index.root / "01-Sources" / "Kanban - Pengetahuan Viewer.md"
        if not p.is_file(): return self._json({"error": "board belum ada"}, 404)
        text = p.read_text("utf-8")
        cols = []
        for part in re.split(r"(?m)^## ", text)[1:]:
            lines = part.splitlines()
            name = lines[0].strip()
            cards = []
            for x in lines[1:]:
                m = CARD_RE.match(x)
                if m:
                    done, body = _card_state(m.group(1), m.group(2))
                    if body:
                        cards.append({"text": body, "done": done})
            cols.append({"name": name, "cards": cards})
        return self._json({"columns": cols})

    def _kanban_save(self, raw: bytes):
        try: body = json.loads(raw.decode("utf-8") or "{}")
        except Exception: return self._json({"error": "body harus JSON"}, 400)
        cols = body.get("columns")
        if not isinstance(cols, list) or not cols: return self._json({"error": "columns wajib"}, 400)
        p = self.index.root / "01-Sources" / "Kanban - Pengetahuan Viewer.md"
        text = "---\ntitle: Kanban - Pengetahuan Viewer\ntags: [kanban, viewer]\nkanban-plugin: board\n---\n\n"
        for c in cols:
            name = str(c.get("name") or "").strip()
            if not name or any(x in name for x in "\\/:*?\"<>|"): return self._json({"error": "nama kolom tidak valid"}, 400)
            text += "## " + name + "\n\n"
            for card in c.get("cards", []):
                if isinstance(card, dict):
                    raw_text, raw_done = card.get("text"), bool(card.get("done"))
                else:
                    raw_text, raw_done = card, False
                done, body = _card_state("x" if raw_done else " ",
                                         str(raw_text or "").replace("\n", " "))
                if body:
                    text += ("- [x] " if done else "- [ ] ") + body + "\n"
            text += "\n"
        p.write_text(text, encoding="utf-8", newline="\n")
        return self._json({"ok": True, "path": str(p)})

    # ------------------------------------------------------------ papan canvas
    def _canvas_dir(self) -> Path:
        d = self.index.root / CANVAS_DIR
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _canvas_path(self, name: str) -> Path | None:
        """Validasi nama berkas papan; None kalau di luar folder canvas."""
        name = (name or CANVAS_DEFAULT).strip()
        if not name.endswith(".canvas"):
            name += ".canvas"
        if not re.fullmatch(r"[\w .()-]{1,80}\.canvas", name, re.UNICODE):
            return None
        d = self._canvas_dir().resolve()
        target = (d / name).resolve()
        if target.parent != d:
            return None
        return target

    def _canvas_list(self):
        items = []
        for p in sorted(self._canvas_dir().glob("*.canvas")):
            try:
                data = json.loads(p.read_text("utf-8") or "{}")
                n, e = len(data.get("nodes") or []), len(data.get("edges") or [])
            except Exception:
                n, e = 0, 0
            items.append({"file": p.name, "nodes": n, "edges": e,
                          "size": p.stat().st_size})
        return self._json({"boards": items, "folder": str(self._canvas_dir()),
                           "default": CANVAS_DEFAULT})

    def _canvas_read(self, name: str):
        p = self._canvas_path(name)
        if p is None:
            return self._json({"error": "nama papan tidak valid"}, 400)
        if not p.is_file():
            return self._json({"file": p.name, "exists": False,
                               "nodes": [], "edges": []})
        try:
            data = json.loads(p.read_text("utf-8") or "{}")
        except Exception as e:
            return self._json({"error": f"papan rusak: {type(e).__name__}"}, 500)
        return self._json({"file": p.name, "exists": True,
                           "nodes": data.get("nodes") or [],
                           "edges": data.get("edges") or []})

    @staticmethod
    def _canvas_color(value) -> str | None:
        """Warna JSON Canvas: preset '1'..'6' atau hex '#rrggbb'."""
        if value in (None, ""):
            return None
        s = str(value).strip()
        if re.fullmatch(r"[1-6]", s) or re.fullmatch(r"#[0-9a-fA-F]{6}", s):
            return s
        return None

    def _canvas_clean(self, nodes, edges) -> tuple[list, list, str]:
        """Bersihkan node/edge sesuai spesifikasi JSON Canvas 1.0."""
        if not isinstance(nodes, list) or not isinstance(edges, list):
            return [], [], "nodes dan edges harus list"
        if len(nodes) > CANVAS_MAX_NODES:
            return [], [], f"maksimal {CANVAS_MAX_NODES} node"
        if len(edges) > CANVAS_MAX_EDGES:
            return [], [], f"maksimal {CANVAS_MAX_EDGES} edge"
        root = self.index.root.resolve()
        out_nodes, seen = [], set()
        for raw in nodes:
            if not isinstance(raw, dict):
                return [], [], "setiap node harus objek"
            nid = str(raw.get("id") or "").strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", nid) or nid in seen:
                return [], [], f"id node tidak valid/ganda: {nid[:24]!r}"
            seen.add(nid)
            ntype = str(raw.get("type") or "").strip()
            if ntype not in CANVAS_TYPES:
                return [], [], f"type node tidak dikenal: {ntype[:24]!r}"
            node = {"id": nid, "type": ntype}
            for key, default in (("x", 0), ("y", 0), ("width", 260), ("height", 120)):
                try:
                    node[key] = int(round(float(raw.get(key, default))))
                except (TypeError, ValueError):
                    return [], [], f"{key} node {nid} harus angka"
            if not (1 <= node["width"] <= 20000 and 1 <= node["height"] <= 20000):
                return [], [], f"ukuran node {nid} di luar batas"
            if not (-1_000_000 <= node["x"] <= 1_000_000 and -1_000_000 <= node["y"] <= 1_000_000):
                return [], [], f"posisi node {nid} di luar batas"
            if ntype == "text":
                text = str(raw.get("text") or "")
                if len(text) > CANVAS_MAX_TEXT:
                    return [], [], f"teks node {nid} melebihi {CANVAS_MAX_TEXT} karakter"
                node["text"] = text
            elif ntype == "file":
                rel = str(raw.get("file") or "").replace("\\", "/").strip("/ ")
                if not rel or ".." in rel.split("/"):
                    return [], [], f"file node {nid} tidak valid"
                if (root / rel).resolve().is_relative_to(root) is False:
                    return [], [], f"file node {nid} di luar Vault"
                node["file"] = rel
                sub = str(raw.get("subpath") or "").strip()
                if sub:
                    if not sub.startswith("#") or len(sub) > 200:
                        return [], [], f"subpath node {nid} harus mulai '#'"
                    node["subpath"] = sub
            elif ntype == "link":
                url = str(raw.get("url") or "").strip()
                if not re.match(r"https?://[^\s<>\"']{1,500}$", url):
                    return [], [], f"url node {nid} harus http(s)"
                node["url"] = url
            else:                                                   # group
                label = str(raw.get("label") or "").strip()
                if label:
                    if len(label) > 200:
                        return [], [], f"label grup {nid} terlalu panjang"
                    node["label"] = label
            color = self._canvas_color(raw.get("color"))
            if color:
                node["color"] = color
            out_nodes.append(node)
        out_edges, seen_e = [], set()
        for raw in edges:
            if not isinstance(raw, dict):
                return [], [], "setiap edge harus objek"
            eid = str(raw.get("id") or "").strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", eid) or eid in seen_e:
                return [], [], f"id edge tidak valid/ganda: {eid[:24]!r}"
            seen_e.add(eid)
            f, t = str(raw.get("fromNode") or ""), str(raw.get("toNode") or "")
            if f not in seen or t not in seen:
                return [], [], f"edge {eid} menunjuk node yang tidak ada"
            edge = {"id": eid, "fromNode": f, "toNode": t}
            for key, allowed in (("fromSide", CANVAS_SIDES), ("toSide", CANVAS_SIDES),
                                 ("fromEnd", CANVAS_ENDS), ("toEnd", CANVAS_ENDS)):
                val = str(raw.get(key) or "").strip()
                if val:
                    if val not in allowed:
                        return [], [], f"{key} edge {eid} tidak valid"
                    edge[key] = val
            label = str(raw.get("label") or "").strip()
            if label:
                if len(label) > 200:
                    return [], [], f"label edge {eid} terlalu panjang"
                edge["label"] = label
            color = self._canvas_color(raw.get("color"))
            if color:
                edge["color"] = color
            out_edges.append(edge)
        return out_nodes, out_edges, ""

    def _canvas_save(self, raw: bytes):
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return self._json({"error": "body harus JSON"}, 400)
        p = self._canvas_path(str(body.get("file") or CANVAS_DEFAULT))
        if p is None:
            return self._json({"error": "nama papan tidak valid"}, 400)
        nodes, edges, err = self._canvas_clean(body.get("nodes"), body.get("edges"))
        if err:
            return self._json({"error": err}, 400)
        text = json.dumps({"nodes": nodes, "edges": edges},
                          ensure_ascii=False, indent=2)
        tmp = p.with_suffix(".canvas.tmp")
        tmp.write_text(text + "\n", encoding="utf-8", newline="\n")
        tmp.replace(p)                                   # tulis atomik
        return self._json({"ok": True, "file": p.name, "path": str(p),
                           "nodes": len(nodes), "edges": len(edges)})

    def _canvas_build(self, raw: bytes):
        """Susun papan dari Kanban + Todo + catatan (Markdown tetap sumber data)."""
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return self._json({"error": "body harus JSON"}, 400)
        p = self._canvas_path(str(body.get("file") or CANVAS_DEFAULT))
        if p is None:
            return self._json({"error": "nama papan tidak valid"}, 400)
        want = {str(x) for x in (body.get("include") or ["kanban", "tasks", "notes"])}
        nodes, edges = [], []
        pad, col_w, card_h, gap = 40, 300, 90, 18
        x = 0
        counts = {"kanban": 0, "tasks": 0, "notes": 0}

        if "kanban" in want:
            board = self.index.root / "01-Sources" / "Kanban - Pengetahuan Viewer.md"
            if board.is_file():
                cols = []
                for part in re.split(r"(?m)^## ", board.read_text("utf-8"))[1:]:
                    lines = part.splitlines()
                    cards = []
                    for ln in lines[1:]:
                        m = CARD_RE.match(ln)
                        if m:
                            done, txt = _card_state(m.group(1), m.group(2))
                            if txt:
                                cards.append((txt, done))
                    cols.append((lines[0].strip(), cards))
                for ci, (name, cards) in enumerate(cols):
                    gh = max(180, pad * 2 + len(cards) * (card_h + gap))
                    gid = f"kbcol{ci}"
                    nodes.append({"id": gid, "type": "group", "label": name,
                                  "x": x, "y": 0, "width": col_w + pad * 2,
                                  "height": gh, "color": str((ci % 6) + 1)})
                    for xi, (txt, done) in enumerate(cards):
                        nodes.append({"id": f"kb{ci}_{xi}", "type": "text",
                                      "text": f"- [{'x' if done else ' '}] {txt}",
                                      "x": x + pad, "y": pad + xi * (card_h + gap),
                                      "width": col_w, "height": card_h,
                                      **({"color": "4"} if done else {})})
                        counts["kanban"] += 1
                    x += col_w + pad * 3

        if "tasks" in want:
            tasks = self._tasks_list()["tasks"]
            y = 0
            gh = max(180, pad * 2 + len(tasks) * (card_h + gap))
            nodes.append({"id": "todogroup", "type": "group", "label": "Todo",
                          "x": x, "y": 0, "width": col_w + pad * 2,
                          "height": gh, "color": "3"})
            for i, t in enumerate(tasks):
                label = t["title"]
                if t["due"] and t["due"] not in label:
                    label += f"  📅 {t['due']}"
                nodes.append({"id": f"todo{i}", "type": "text",
                              "text": f"- [{'x' if t['done'] else ' '}] {label}",
                              "x": x + pad, "y": pad + y, "width": col_w,
                              "height": card_h,
                              **({"color": "4"} if t["done"] else {})})
                y += card_h + gap
                counts["tasks"] += 1
            x += col_w + pad * 3

        if "notes" in want:
            data = self.index.get()
            notes = data.get("notes") or {}
            limit = max(1, min(120, int(body.get("note_limit") or 24)))
            picked = sorted(notes.items(),
                            key=lambda kv: int(kv[1].get("words", 0) or 0),
                            reverse=True)[:limit]
            per_col, i = 8, 0
            for rel, rec in picked:
                cx = x + (i // per_col) * (col_w + pad)
                cy = (i % per_col) * (card_h + gap)
                nodes.append({"id": f"note{i}", "type": "file", "file": rel,
                              "x": cx, "y": cy, "width": col_w, "height": card_h})
                counts["notes"] += 1
                i += 1

        nodes, edges, err = self._canvas_clean(nodes, edges)
        if err:                                          # seharusnya tak terjadi
            return self._json({"error": f"gagal menyusun papan: {err}"}, 500)
        text = json.dumps({"nodes": nodes, "edges": edges},
                          ensure_ascii=False, indent=2)
        tmp = p.with_suffix(".canvas.tmp")
        tmp.write_text(text + "\n", encoding="utf-8", newline="\n")
        tmp.replace(p)
        return self._json({"ok": True, "file": p.name, "path": str(p),
                           "nodes": len(nodes), "counts": counts})

    def _canvas_to_kanban(self, raw: bytes):
        """Tulis balik grup+kartu papan ke Kanban Markdown (sinkron dua arah)."""
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return self._json({"error": "body harus JSON"}, 400)
        nodes, _edges, err = self._canvas_clean(body.get("nodes"), body.get("edges") or [])
        if err:
            return self._json({"error": err}, 400)
        groups = [n for n in nodes if n["type"] == "group"]
        if not groups:
            return self._json({"error": "papan tidak punya grup kolom"}, 400)
        cards = [n for n in nodes if n["type"] == "text"]
        cols = []
        for g in sorted(groups, key=lambda n: n["x"]):
            inside = [c for c in cards
                      if g["x"] <= c["x"] < g["x"] + g["width"]
                      and g["y"] <= c["y"] < g["y"] + g["height"]]
            items = []
            for c in sorted(inside, key=lambda n: n["y"]):
                first = (c.get("text") or "").strip().splitlines()
                if not first:
                    continue
                m = CARD_RE.match(first[0])
                if m:
                    done, txt = _card_state(m.group(1), m.group(2))
                else:
                    done, txt = False, first[0].strip().lstrip("-* ").strip()
                if txt:
                    items.append({"text": txt, "done": done})
            cols.append({"name": g.get("label") or "Tanpa nama", "cards": items})
        payload = json.dumps({"columns": cols}, ensure_ascii=False).encode("utf-8")
        return self._kanban_save(payload)

    def _participants_read(self):
        path = self.index.root / "Notulen" / "_Peserta Musyawarah.md"
        if not path.is_file():
            return []
        names = [m.group(1).strip() for line in path.read_text("utf-8").splitlines()
                 if (m := re.match(r"^-\s+(.+)$", line))]
        return sorted(dict((n.casefold(), n) for n in names).values(), key=str.casefold)

    def _participants_add(self, raw):
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
            names = data.get("names", data.get("name", []))
            if isinstance(names, str): names = [names]
            if not isinstance(names, list) or not names: raise ValueError()
            clean = []
            for value in names:
                name = str(value).strip()
                if (not name or len(name) > 200 or any(c in name for c in "\\/\r\n\x00")
                        or name in (".", "..")):
                    raise ValueError()
                clean.append(name)
        except Exception:
            return self._json({"error": "nama peserta tidak valid (1-200 karakter, tanpa path/baris baru)"}, 400)
        current = {n.casefold(): n for n in self._participants_read()}
        for name in clean: current.setdefault(name.casefold(), name)
        names = sorted(current.values(), key=str.casefold)
        path = self.index.root / "Notulen" / "_Peserta Musyawarah.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# Peserta Musyawarah\n\n" + "".join(f"- {n}\n" for n in names), "utf-8")
        self.index.invalidate()
        return self._json({"participants": names}, 201)

    def _note_save(self, raw: bytes, external: bool = False, content_type: str = "application/json"):
        """Simpan notulen dalam Vault, atau lewat dialog Save As native pilihan pengguna."""
        photos = []
        try:
            if content_type.lower().startswith("multipart/form-data"):
                env = {"REQUEST_METHOD": "POST", "CONTENT_TYPE": content_type,
                       "CONTENT_LENGTH": str(len(raw))}
                form = cgi.FieldStorage(fp=io.BytesIO(raw), environ=env, keep_blank_values=True)
                body = {k: form.getfirst(k, "") for k in form.keys() if k != "photos"}
                for key in ("participants", "tables"):
                    if key in body: body[key] = json.loads(body[key])
                items = form["photos"] if "photos" in form else []
                if not isinstance(items, list): items = [items]
                photos = [(x.filename, x.file.read()) for x in items if getattr(x, "filename", None)]
            else:
                body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return self._json({"error": "body JSON/multipart tidak valid"}, 400)
        if external and photos:
            return self._json({"error": "foto tidak didukung oleh Simpan di folder lain; simpan ke Vault"}, 400)
        title = str(body.get("title") or "").strip()
        if not title or len(title) > 200:
            return self._json({"error": "judul wajib, maksimal 200 karakter"}, 400)
        date = str(body.get("date") or datetime.date.today().isoformat()).strip()
        try:
            meeting_date = datetime.date.fromisoformat(date)
        except ValueError:
            return self._json({"error": "tanggal harus tanggal valid YYYY-MM-DD"}, 400)
        if meeting_date.isoformat() != date:
            return self._json({"error": "tanggal harus tanggal valid YYYY-MM-DD"}, 400)
        root = self.index.root.resolve()
        folder = "Notulen"
        if not external:
            folder = str(body.get("folder") or "Notulen").replace("\\", "/").strip("/ ")
            folder_path = Path(folder)
            if (not folder or folder_path.is_absolute()
                    or any(x in ("", ".", "..") for x in folder.split("/"))):
                return self._json({"error": "folder Vault tidak valid"}, 403)
            d = (root / folder_path).resolve()
            if root not in d.parents:
                return self._json({"error": "folder harus berada di dalam Vault"}, 403)
            if folder != "Notulen" and not d.is_dir():
                return self._json({"error": "folder harus dipilih dari folder Vault yang sudah ada"}, 400)
            d.mkdir(parents=True, exist_ok=True)
        # Judul tetap utuh di dokumen; hanya nama berkas yang dibersihkan.
        stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", title).strip(" .-")[:120] or "Notulen"
        def section(name, value):
            text = str(value or "").strip()
            return f"## {name}\n\n{text or '-'}\n"
        def scalar(key, limit=500):
            value = str(body.get(key) or "").strip()
            if len(value) > limit or "\x00" in value: raise ValueError(key)
            return value
        try:
            meta = {k: scalar(k) for k in ("time", "place", "agenda", "notulis", "moderator")}
            participants = body.get("participants") or []
            if isinstance(participants, str): participants = [x.strip() for x in participants.splitlines() if x.strip()]
            if not isinstance(participants, list) or len(participants) > 300: raise ValueError("participants")
            participants = [str(x).strip() for x in participants]
            if any(not x or len(x) > 200 or "\n" in x for x in participants): raise ValueError("participants")
            tables = body.get("tables") or []
            if not isinstance(tables, list) or len(tables) > 20: raise ValueError("tables")
        except ValueError as exc:
            return self._json({"error": f"nilai tidak valid: {exc}"}, 400)
        yaml = lambda s: json.dumps(s, ensure_ascii=False)
        fm_extra = "".join(f"{k}: {yaml(v)}\n" for k, v in meta.items() if v)
        info = [f"- **Tanggal:** {date}"] + [f"- **{k.title()}:** {v}" for k, v in meta.items() if v]
        parts = "\n".join(f"- {x}" for x in participants) or "-"
        def cell(v): return str(v or "").replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()
        table_md = []
        for table in tables:
            if not isinstance(table, dict): return self._json({"error": "tabel tidak valid"}, 400)
            headers, rows = table.get("headers") or [], table.get("rows") or []
            if not (1 <= len(headers) <= 20) or len(rows) > 200: return self._json({"error": "batas tabel terlampaui"}, 400)
            if any(not isinstance(r, list) or len(r) > len(headers) for r in rows): return self._json({"error": "baris tabel tidak valid"}, 400)
            table_md.append(f"## {cell(table.get('title') or 'Tabel')}\n\n| " + " | ".join(cell(x) for x in headers) + " |\n| " + " | ".join("---" for _ in headers) + " |\n" + "\n".join("| " + " | ".join(cell(r[i]) if i < len(r) else "" for i in range(len(headers))) + " |" for r in rows))
        content = str(body.get("content") or body.get("body") or "").strip()
        mode = str(body.get("mode") or "notulen").strip().lower()
        if mode == "notepad":
            markdown = (f"---\ntype: catatan\ndate: {date}\ntags: [catatan]\n---\n\n"
                        f"# {title}\n\n{content or '-'}\n")
        else:
            markdown = (f"---\ntype: notulen\ndate: {date}\ntags: [notulen]\n{fm_extra}---\n\n# {title}\n\n"
                        + section("Informasi Rapat", "\n".join(info)) + "\n" + section("Peserta", parts)
                        + ("\n" + "\n\n".join(table_md) + "\n" if table_md else "\n")
                        + section("Pembahasan", content) + "\n" + section("Keputusan", body.get("decisions"))
                        + "\n" + section("Tindak lanjut", body.get("followups")))
        photo_records = []
        for filename, data in photos:
            if len(data) > 5 * 1024 * 1024 or not filename or Path(filename).name != filename or filename in (".", ".."):
                return self._json({"error": "nama/ukuran foto tidak valid (maksimal 5 MB)"}, 400)
            ext = Path(filename).suffix.lower()
            magic_ok = (ext in (".jpg", ".jpeg") and data.startswith(b"\xff\xd8\xff")) or (ext == ".png" and data.startswith(b"\x89PNG\r\n\x1a\n")) or (ext == ".gif" and data.startswith((b"GIF87a", b"GIF89a"))) or (ext == ".webp" and data[:4] == b"RIFF" and data[8:12] == b"WEBP")
            if not magic_ok: return self._json({"error": "hanya gambar JPG, PNG, WEBP, atau GIF yang valid"}, 400)
            photo_records.append((filename, data))
        if external:
            # Dialog native adalah otorisasi interaktif per penyimpanan. Tidak ada
            # path dari body HTTP yang dipercaya, dan file yang ada tidak ditimpa.
            import tkinter as tk
            from tkinter import filedialog
            chosen = {}
            def pick_file():
                window = tk.Tk()
                window.withdraw()
                try:
                    chosen["path"] = filedialog.asksaveasfilename(
                        parent=window, title="Simpan notulen di folder pilihan",
                        initialfile=f"{date} - {stem}.md", defaultextension=".md",
                        filetypes=[("Markdown", "*.md")])
                finally:
                    window.destroy()
            # Tk butuh thread UI; request ini hanya terjadi setelah klik Save As.
            pick_file()
            if not chosen.get("path"):
                return self._json({"cancelled": True})
            target = Path(chosen["path"]).resolve()
            if target.suffix.lower() != ".md" or not target.parent.is_dir():
                return self._json({"error": "pilih berkas .md di folder yang ada"}, 400)
            try:
                with target.open("x", encoding="utf-8", newline="\n") as stream:
                    stream.write(markdown)
            except FileExistsError:
                return self._json({"error": "berkas sudah ada; pilih nama baru agar tidak menimpa"}, 409)
            except OSError as exc:
                return self._json({"error": f"gagal menyimpan: {exc}"}, 400)
            if root == target or root in target.parents:
                self.index.invalidate()
                rel = target.relative_to(root).as_posix()
            else:
                rel = None  # di luar Vault: tidak tampil pada pencarian aktif
            return self._json({"ok": True, "path": str(target), "rel": rel}, 201)
        # Mode x menjamin tidak pernah overwrite, juga saat dua request bersamaan.
        n = 1
        while True:
            suffix = "" if n == 1 else f" ({n})"
            target = d / f"{date} - {stem}{suffix}.md"
            try:
                # Reserve note atomically before creating its sibling attachment folder.
                with target.open("x", encoding="utf-8", newline="\n") as stream:
                    attachment_lines = []
                    if photo_records:
                        attachment_dir = d / f"{target.stem} Lampiran"
                        attachment_dir.mkdir()
                        for original, data in photo_records:
                            safe = re.sub(r'[^\w .()-]', '-', Path(original).name, flags=re.UNICODE).strip(" .")
                            dest = attachment_dir / safe
                            i = 2
                            while dest.exists():
                                dest = attachment_dir / f"{Path(safe).stem} ({i}){Path(safe).suffix}"
                                i += 1
                            dest.write_bytes(data)
                            attachment_lines.append(f"![[{dest.relative_to(root).as_posix()}]]")
                    editor_html = str(body.get("editor_html") or "").strip()
                    if editor_html:
                        refs = {original: line[3:-2] for (original, _), line in zip(photo_records, attachment_lines)}
                        converted = html_to_notulen_markdown(editor_html, refs)
                        if mode == "notepad":
                            markdown = (f"---\ntype: catatan\ndate: {date}\ntags: [catatan]\n---\n\n"
                                        f"# {title}\n\n{converted or content or '-'}\n")
                        else:
                            markdown = markdown.replace(section("Pembahasan", content), section("Pembahasan", converted))
                    if mode == "notepad":
                        doc_tail = ("\n## Dokumentasi\n\n" + "\n".join(attachment_lines) + "\n") if attachment_lines else ""
                        stream.write(markdown + doc_tail)
                    else:
                        stream.write(markdown + "\n## Dokumentasi\n\n" + ("\n".join(attachment_lines) or "-") + "\n")
                break
            except FileExistsError:
                n += 1
        self.index.invalidate()
        rel = target.relative_to(root).as_posix()
        return self._json({"ok": True, "path": str(target), "rel": rel,
                           "folder": folder, "title": title}, 201)

    def _note_update(self, raw: bytes):
        """Perbarui catatan Markdown yang sudah ada di dalam Vault secara atomik."""
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return self._json({"error": "body harus JSON"}, 400)
        rel = str(body.get("rel") or "").replace("\\", "/").strip("/")
        if not rel:
            return self._json({"error": "field rel wajib"}, 400)
        root = self.index.root.resolve()
        p = Path(rel)
        if p.is_absolute() or any(part in ("", ".", "..") for part in rel.split("/")):
            return self._json({"error": "path di luar Vault ditolak"}, 403)
        target = (root / p).resolve()
        if root not in target.parents or target.suffix.lower() not in (".md", ".markdown"):
            return self._json({"error": "hanya berkas .md di dalam Vault yang bisa diedit"}, 403)
        if not target.is_file():
            return self._json({"error": "catatan tidak ditemukan"}, 404)
        content = str(body.get("content") or "")
        if len(content) > 2_000_000:
            return self._json({"error": "isi catatan terlalu besar"}, 400)
        old_text = target.read_text("utf-8", errors="replace")
        fm_match = re.match(r"^(---\r?\n.*?\r?\n---\r?\n*)", old_text, re.DOTALL)
        fm_block = fm_match.group(1).replace("\r\n", "\n") if fm_match else ""
        if fm_block and not fm_block.endswith("\n\n"):
            fm_block = fm_block.rstrip("\n") + "\n\n"
        new_body = content.replace("\r\n", "\n").rstrip() + "\n"
        new_text = fm_block + new_body
        tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        try:
            tmp.write_text(new_text, encoding="utf-8", newline="\n")
            os.replace(tmp, target)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
        self.index.invalidate()
        return self._json({"ok": True, "rel": target.relative_to(root).as_posix(),
                           "bytes": len(new_text.encode("utf-8"))})

    def _share_download(self, rel: str):
        """Unduh langsung satu berkas dari Vault untuk dibagikan."""
        if not rel:
            return self._json({"error": "parameter p wajib"}, 400)
        root = self.index.root.resolve()
        target = (root / rel).resolve()
        if root not in target.parents or target.suffix.lower() not in VIEWABLE_EXTS:
            return self._json({"error": "path di luar vault atau format tidak didukung"}, 403)
        if not target.is_file():
            return self._json({"error": "berkas tidak ada"}, 404)
        data = target.read_bytes()
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        safe_name = re.sub(r'["\\\r\n]', "_", target.name)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", f'attachment; filename="{safe_name}"')
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _share_file_zip(self, raw: bytes):
        """Kemas satu berkas pilihan (beserta lampiran gambar jika .md) menjadi .zip siap bagikan."""
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
            rel = str(body.get("rel") or "").replace("\\", "/").strip("/")
            if not rel:
                return self._json({"error": "field rel wajib"}, 400)
            root = self.index.root.resolve()
            target = (root / rel).resolve()
            if root not in target.parents or target.suffix.lower() not in VIEWABLE_EXTS:
                return self._json({"error": "berkas di luar Vault atau tidak didukung"}, 403)
            if not target.is_file():
                return self._json({"error": "berkas tidak ditemukan"}, 404)
            desktop = Path.home() / "Desktop"
            out_dir = Path(str(body.get("out_dir") or
                               (desktop if desktop.is_dir() else Path.home()))).resolve()
            if out_dir == root or root in out_dir.parents:
                return self._json({"error": "folder tujuan ZIP wajib berada di luar Vault"}, 403)
            out_dir.mkdir(parents=True, exist_ok=True)
            stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", target.stem).strip(" .-")[:80] or "Berkas"
            stamp = time.strftime("%Y%m%d-%H%M")
            zip_path = out_dir / f"{stem}-{stamp}.zip"
            n = 2
            while zip_path.exists():
                zip_path = out_dir / f"{stem}-{stamp} ({n}).zip"
                n += 1
            included = [target]
            if target.suffix.lower() in (".md", ".markdown"):
                text = target.read_text("utf-8", errors="replace")
                for m in re.finditer(r"!\[\[([^\]|#]+?)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]", text):
                    att_rel = m.group(1).strip().replace("\\", "/")
                    att = (root / att_rel).resolve()
                    if root in att.parents and att.is_file() and att not in included:
                        included.append(att)
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for item in included:
                    zf.write(item, item.relative_to(root).as_posix())
                entries = len(zf.infolist())
            return self._json({
                "ok": True,
                "path": str(zip_path),
                "bytes": zip_path.stat().st_size,
                "entries": entries,
                "files": [p.relative_to(root).as_posix() for p in included],
            })
        except Exception as exc:
            return self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)

    def _asset(self, name: str):
        target = (ASSETS / name).resolve()
        if ASSETS.resolve() not in target.parents or not target.is_file():
            return self._json({"error": "asset not found"}, 404)
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or target.suffix in (".js", ".css", ".html"):
            ctype += "; charset=utf-8"
        return self._send(target.read_bytes(), ctype)

    def _folder_info(self):
        return self._json(self._folder_info_data())

    def _folder_info_data(self):
        data, _ = self.index.peek(refresh=False)
        root = Path(data["root"])
        stats = dict.fromkeys(("total", "pdf", "word", "excel", "ppt", "md", "text"), 0)
        for rel, rec in data["notes"].items():
            stats[rec.get("badge_class") or file_format_meta(Path(rel))[2]] += 1
            stats["total"] += 1
        cfg_root = getattr(self, "config_root", None) or PROJECT
        return {
            "root": str(root),
            "folder_name": root.name,
            "src": str(self.sync.src.resolve()),
            "stats": stats,
            "saved_folders": load_saved_folders(cfg_root),
            "default_vault": str((cfg_root / "Vault").resolve()),
        }

    def _folder_set(self, raw: bytes):
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return self._json({"error": "body harus JSON"}, 400)
        p = str(body.get("path") or "").strip()
        if not p:
            return self._json({"error": "path tidak boleh kosong"}, 400)
        target = Path(p).resolve()
        if not target.is_dir():
            return self._json({"error": f"Folder tidak ditemukan atau bukan direktori: {target}"}, 404)
        self.index.start_background_scan(target)
        self.sync.src = target
        self.sync.stamp_file = target / ".index" / "viewer_src_sig.json"
        save_saved_folder(getattr(self, "config_root", None) or PROJECT, target)
        info = self._folder_info_data()
        info["scanning"] = True
        return self._json(info)

    def _folder_status(self):
        st = self.index.scan_status()
        if not st["scanning"]:
            info = self._folder_info_data()
            st.update(info)
        else:
            st["folder_name"] = Path(st["root"]).name
        return self._json(st)

    def _folder_rescan(self):
        self.index.invalidate()
        self.index.start_background_scan()
        info = self._folder_info_data()
        info["scanning"] = True
        return self._json(info)

    def _folder_bookmark(self, raw: bytes):
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            return self._json({"error": "JSON tidak valid"}, 400)
        action = str(body.get("action") or "add").strip().lower()
        p = str(body.get("path") or "").strip()
        cfg_root = getattr(self, "config_root", None) or PROJECT
        if action == "remove":
            saved = remove_saved_folder(cfg_root, p)
            return self._json({"ok": True, "saved_folders": saved})
        if not p:
            return self._json({"error": "Path folder tidak boleh kosong"}, 400)
        target = Path(p).resolve()
        if not target.is_dir():
            return self._json({"error": f"Folder tidak ditemukan: {p}"}, 404)
        saved = add_saved_folder(cfg_root, target)
        return self._json({"ok": True, "saved_folders": saved, "added": str(target)})

    def _folder_browse(self):
        selected = ""
        try:
            import tkinter as tk
            from tkinter import filedialog
            root_tk = tk.Tk()
            root_tk.withdraw()
            try:
                root_tk.attributes("-topmost", True)
            except Exception:
                pass
            try:
                selected = filedialog.askdirectory(
                    parent=root_tk, title="Pilih Target Folder", mustexist=True,
                    initialdir=str(self.index.root.resolve()),
                ) or ""
            finally:
                root_tk.destroy()
        except Exception as exc:
            return self._json({"error": f"Gagal membuka dialog folder: {exc}"}, 500)
        if selected:
            selected = str(Path(selected).resolve())
        return self._json({"ok": True, "path": selected})

    def _load_updater(self):
        script = PIPELINE_TOOLS / "updater.py"
        spec = importlib.util.spec_from_file_location("obsidian_updater", script)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def _update_status(self):
        up = self._load_updater()
        cfg = up.load_updater_config(PROJECT)
        return self._json({
            "current_version": up.APP_VERSION,
            "repo": cfg["repo"],
            "has_token": bool(cfg["token"]),
            "is_frozen": bool(getattr(sys, "frozen", False)),
        })

    def _update_check(self, raw: bytes):
        up = self._load_updater()
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            body = {}
        if "token" in body or "repo" in body:
            up.save_updater_config(
                PROJECT,
                repo=body.get("repo") if "repo" in body else None,
                token=body.get("token") if "token" in body else None,
            )
        return self._json(up.check_for_update(PROJECT))

    def _update_apply(self, raw: bytes):
        up = self._load_updater()
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            body = {}
        res = up.download_and_schedule_replace(
            PROJECT,
            asset_api_url=str(body.get("asset_api_url") or ""),
            asset_url=str(body.get("asset_url") or ""),
        )
        if not res.get("ok"):
            return self._json(res, 400)
        self._json(res)
        threading.Timer(0.4, lambda: os._exit(0)).start()
        return None

    def _note(self, rel: str):
        if not rel:
            return self._json({"error": "parameter p wajib"}, 400)
        root = self.index.root.resolve()
        target = (root / rel).resolve()
        # Cegah traversal; viewer menerima semua format yang masuk indeks.
        if root not in target.parents or target.suffix.lower() not in VIEWABLE_EXTS:
            return self._json({"error": "path di luar vault atau format tidak didukung"}, 403)
        if not target.is_file():
            return self._json({"error": "catatan tidak ada"}, 404)
        d, _ = self.index.peek(refresh=False)
        if Path(d["root"]) != root:
            return self._json({"error": "folder aktif sudah berubah"}, 409)
        text = read_viewable(target)
        fm, body = split_frontmatter(text)
        key = target.relative_to(root).as_posix()
        rec = d["notes"].get(key, {})
        backlinks = [{"rel": r, "title": n["title"]} for r, n in d["notes"].items()
                     if rec.get("title") and rec["title"] in n["links"] and r != rel]
        resolved = {t: d["by_title"].get(t) for t in dict.fromkeys(rec.get("links", []))}
        return self._json({"rel": rel, "title": target.stem, "frontmatter": fm,
                           "markdown": body.strip(), "backlinks": backlinks,
                           "links": resolved, "folder": rec.get("folder", ""),
                           "locations": rec.get("locations", []),
                           "outline": rec.get("outline") or outline_of(body),
                           "words": rec.get("words") or len(body.split()),
                           "abs_path": str(target),
                           "format": rec.get("format", target.suffix.lower().lstrip(".")),
                           "format_label": rec.get("format_label", ""),
                           "badge_class": rec.get("badge_class", "text"),
                           "size": target.stat().st_size})

    def _reveal(self, raw: bytes):
        """Buka File Explorer pada berkas sumber. Hanya path di dalam folder
        sumber atau vault yang diizinkan, dan hanya dari localhost."""
        if not self.allow_reveal:
            return self._json({"error": "fitur reveal dimatikan"}, 403)
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return self._json({"error": "body harus JSON"}, 400)
        p = str(body.get("path") or "").strip()
        if not p:
            return self._json({"error": "field path wajib"}, 400)
        target = Path(p).resolve()
        allowed = [self.sync.src.resolve(), self.index.root.resolve()]
        if not any(a == target or a in target.parents for a in allowed):
            return self._json({"error": "path di luar folder yang diizinkan"}, 403)
        # Berkas sumber bisa sudah dipindah/diganti nama sesudah vault dibangun.
        # Daripada gagal total, turun ke folder induk terdekat yang masih ada
        # supaya pengguna tetap mendarat di lokasi yang benar.
        mode = "select"
        if not target.exists():
            fallback = target.parent
            while not fallback.exists() and fallback != fallback.parent:
                fallback = fallback.parent
            if not any(a == fallback or a in fallback.parents for a in allowed):
                return self._json({"error": f"tidak ada: {target}"}, 404)
            target, mode = fallback, "folder"
        if target.is_dir():
            mode = "folder"
        try:
            if os.name == "nt":
                ok, why = _win_reveal(target, mode)
                if not ok:
                    return self._json({"error": why}, 500)
            elif sys.platform == "darwin":
                if mode == "select":
                    subprocess.Popen(["open", "-R", str(target)])
                else:
                    subprocess.Popen(["open", str(target)])
            else:
                subprocess.Popen(["xdg-open", str(target if mode == "folder" else target.parent)])
        except Exception as e:
            return self._json({"error": f"{type(e).__name__}: {e}"}, 500)
        return self._json({"ok": True, "path": str(target), "mode": mode,
                           "folder": str(target if target.is_dir() else target.parent)})

    def _open_file(self, raw: bytes):
        """Buka berkas sumber dengan aplikasi bawaan (mis. PDF reader).

        Terpisah dari _reveal supaya pengguna bisa memilih: melihat lokasi di
        Explorer, atau langsung membuka dokumennya. Bila body menyertakan
        `page` dan berkasnya PDF, dokumen dibuka lewat peramban dengan penanda
        `#page=N` supaya mendarat tepat di halaman yang dirujuk catatan —
        aplikasi PDF bawaan tidak bisa dikirimi nomor halaman.
        """
        if not self.allow_reveal:
            return self._json({"error": "fitur buka berkas dimatikan"}, 403)
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return self._json({"error": "body harus JSON"}, 400)
        p = str(body.get("path") or "").strip()
        if not p:
            return self._json({"error": "field path wajib"}, 400)
        try:
            page = int(body.get("page") or 0)
        except (TypeError, ValueError):
            page = 0
        target = Path(p).resolve()
        allowed = [self.sync.src.resolve(), self.index.root.resolve()]
        if not any(a == target or a in target.parents for a in allowed):
            return self._json({"error": "path di luar folder yang diizinkan"}, 403)
        if not target.exists():
            return self._json({"error": f"tidak ada: {target}"}, 404)
        jumped = False
        try:
            if page > 0 and target.suffix.lower() == ".pdf":
                import webbrowser
                url = target.as_uri() + f"#page={page}"
                jumped = bool(webbrowser.open(url))
            if not jumped:
                if os.name == "nt":
                    os.startfile(str(target))       # type: ignore[attr-defined]
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", str(target)])
                else:
                    subprocess.Popen(["xdg-open", str(target)])
        except Exception as e:
            return self._json({"error": f"{type(e).__name__}: {e}"}, 500)
        return self._json({"ok": True, "path": str(target),
                           "page": page if jumped else 0})


def main() -> int:
    ap = argparse.ArgumentParser(description="Localhost viewer vault Obsidian")
    ap.add_argument("--root", default=str(PROJECT / "Vault"),
                    help="folder vault (default: <projek>/Vault)")
    ap.add_argument("--src", default=str(PROJECT / "Vault" / "Inbox-Sumber"),
                    help="folder berkas sumber yang dipantau")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--host", default="127.0.0.1", help="biarkan loopback; tanpa autentikasi")
    ap.add_argument("--open", action="store_true", help="buka browser otomatis")
    ap.add_argument("--no-autosync", action="store_true",
                    help="jangan bangun ulang vault walau berkas sumber berubah")
    ap.add_argument("--no-reveal", action="store_true",
                    help="matikan tombol 'buka lokasi' (File Explorer)")
    # Start-Process pada Windows lama dapat menghilangkan quoting nilai --root
    # yang mengandung spasi saat ArgumentList dirakit ulang. Terima fragmen
    # trailing hanya untuk nilai path tersebut; opsi/argumen asing tetap gagal.
    args, trailing = ap.parse_known_args()
    if trailing and "--root" in sys.argv and not any(x.startswith("--") for x in trailing):
        args.root = " ".join([args.root, *trailing])
    elif trailing:
        ap.error("unrecognized arguments: " + " ".join(trailing))

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"BLOCKER: folder vault tidak ada: {root}")
        return 2
    if not ASSETS.is_dir():
        print(f"BLOCKER: folder aset tidak ada: {ASSETS}")
        return 2
    # Server tanpa autentikasi wajib hanya loopback; jangan percaya opsi CLI.
    if args.host != "127.0.0.1":
        print("BLOCKER: --host harus 127.0.0.1 (viewer tidak boleh diekspos ke jaringan)")
        return 2

    idx = VaultIndex(root)
    d = idx.get()
    src_dir = choose_source_dir(PROJECT, root, Path(args.src))
    sync = SourceSync(PROJECT, src_dir, idx,
                      enabled=not args.no_autosync)
    Handler.index = idx
    Handler.sync = sync
    Handler.allow_reveal = not args.no_reveal
    try:
        httpd = LocalViewerServer(("127.0.0.1", args.port), Handler)
    except OSError as e:
        print(f"BLOCKER: port 127.0.0.1:{args.port} sudah dipakai ({e}).")
        print("Instance viewer lain kemungkinan masih berjalan. Gunakan jendela lama, "
              "tutup proses lama, atau pilih --port berbeda; port tidak diambil-alih.")
        return 3
    url = f"http://127.0.0.1:{args.port}/"
    st = sync.state()
    print(f"Vault  : {root}")
    print(f"Sumber : {sync.src}  ({st['total_sumber']} berkas)"
          + ("  [tidak ada]" if not st["src_ada"] else ""))
    print(f"Catatan: {d['stats']['berkas_md']} berkas .md, "
          f"{d['stats']['edge_unik']} tautan antar-catatan")
    if st["perlu_bangun"]:
        print(f"Perubahan sumber terdeteksi: +{len(st['baru'])} baru, "
              f"{len(st['berubah'])} berubah, {len(st['hilang'])} hilang "
              + ("→ akan dibangun saat halaman dibuka" if sync.enabled
                 else "→ autosync dimatikan"))
    print(f"URL    : {url}   (Ctrl+C untuk berhenti)")
    print("Catatan keamanan: server loopback tanpa autentikasi dan dapat memicu "
          "pipeline lokal — jangan diekspos ke jaringan.")
    if args.open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nberhenti.")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
