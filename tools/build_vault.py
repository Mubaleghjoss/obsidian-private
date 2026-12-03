#!/usr/bin/env python
"""
Document Knowledge Builder - Tahap 4 & 5: bangun vault Obsidian dari hasil ekstraksi.

Membaca .index/inventory.json + .index/extracted/*.json lalu menulis catatan
Markdown ke Vault/. Semua isi catatan berasal dari kutipan/nilai sumber; bagian
interpretasi agent ditandai eksplisit dan terpisah dari isi sumber.

Pakai: python tools/build_vault.py [--root <projek>]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

AGENT_LABEL = "*Interpretasi agent, bukan pernyataan sumber.*"

SENSITIVE_PATTERNS = [
    ("kata sandi / kredensial", re.compile(
        r"\b(password|passwd|kata\s*sandi|sandi|pin|api[_\s-]?key|secret|token|"
        r"bearer\s+[A-Za-z0-9._-]{10,})\b\s*[:=]?\s*\S*", re.I)),
    ("NIK / NISN / nomor identitas", re.compile(
        r"\b(nik|nisn|nip|npwp|no\.?\s*ktp|passport|paspor)\b\s*[:=#]?\s*[\d.\-/]{6,}", re.I)),
    ("nomor identitas 16 digit", re.compile(r"\b\d{16}\b")),
    ("nomor rekening / kartu", re.compile(
        r"\b(rekening|rek\.?|no\.?\s*rek|kartu\s*kredit|iban|va)\b\s*[:=#]?\s*[\d\-\s]{8,}", re.I)),
    ("email", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]{2,}\b")),
    ("nomor telepon", re.compile(r"(?<!\d)(?:\+62|62|0)8\d{2}[-\s]?\d{3,4}[-\s]?\d{3,5}(?!\d)")),
]

# label agregat/heading yang bukan entitas
NON_ENTITY = {
    "total", "jumlah", "subtotal", "grand total", "rata-rata", "rata rata",
    "average", "sum", "keterangan", "catatan", "tidak ada", "n/a", "na",
    "lain-lain", "lainnya", "semua", "seluruh unit", "unit", "nama", "no",
}

PROCEDURE_HINTS = re.compile(
    r"\b(prosedur|langkah|tata\s*cara|cara\s|sop|alur|mekanisme|instruksi|"
    r"panduan|tahapan|proses\s+peng|wajib\s+meng)\b", re.I)
DECISION_HINTS = re.compile(
    r"\b(keputusan|memutuskan|ditetapkan|menetapkan|disepakati|kesepakatan|"
    r"kebijakan\s+baru|berlaku\s+sejak|diberlakukan)\b", re.I)
DATA_HINTS = re.compile(
    r"\b(rekap|rekapitulasi|data|angka|jumlah|target|capaian|indikator|"
    r"metrik|statistik|persen|tabel|anggaran|realisasi)\b", re.I)
PROJECT_HINTS = re.compile(
    r"\b(program|proyek|kegiatan|inisiatif|roadmap|rencana\s+kerja|jadwal)\b", re.I)
ENTITY_HEADER_HINTS = re.compile(
    r"\b(unit|nama|penanggung|pj|pelaksana|jabatan|organisasi|instansi|"
    r"bagian|bidang|divisi|petugas|pemilik|owner)\b", re.I)
TASK_HINTS = re.compile(
    r"\b(tindak\s*lanjut|menyusun|melaporkan|menunjuk|menyerahkan|menyampaikan|"
    r"paling\s+lambat|sebelum\s+\d|tenggat|deadline|due)\b", re.I)

FOLDERS = {
    "source": "01-Sources", "concept": "02-Concepts", "entity": "03-Entities",
    "project": "04-Projects", "procedure": "05-Procedures", "decision": "06-Decisions",
    "data": "07-Data", "moc": "08-MOCs", "question": "09-Questions",
}
PREFIX = {
    "source": "Sumber - ", "concept": "Konsep - ", "entity": "Entitas - ",
    "project": "Proyek - ", "procedure": "Prosedur - ", "decision": "Keputusan - ",
    "data": "Data - ", "moc": "MOC - ", "question": "Pertanyaan - ",
}


def now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def reflow(text: str) -> str:
    """Sambung baris yang merupakan pembungkusan baris (line-wrap), bukan akhir kalimat.

    Penting untuk hasil OCR dan PDF: satu kalimat sering terpecah beberapa baris.
    """
    out: list[str] = []
    for line in str(text).splitlines():
        line = line.strip()
        if not line:
            out.append("\n")
            continue
        if out and out[-1] != "\n" and not re.search(r"[.;:!?]$", out[-1]):
            out[-1] = out[-1] + " " + line
        else:
            out.append(line)
    return "\n".join(x for x in out if x != "\n")


def task_candidates(text: str) -> list[str]:
    """Kalimat yang benar-benar berbunyi seperti tugas/tindak lanjut, bukan judul bagian."""
    res = []
    for s in re.split(r"(?<=[.;])\s+|\n", reflow(text)):
        s = re.sub(r"\s+", " ", s.strip(" -•\t"))
        if len(s) < 26 or len(s.split()) < 5:
            continue                      # terlalu pendek: kemungkinan heading
        if not TASK_HINTS.search(s):
            continue
        if re.fullmatch(r"[\w\s]{0,40}:\s*[\w\s]{0,40}", s):
            continue                      # pola "Lampiran: Tindak Lanjut"
        res.append(s[:180])
    return res


def clean_title(text: str, maxlen: int = 80) -> str:
    """Judul catatan yang stabil & mudah dibaca.

    Membuang penomoran awal ("4. ", "Keputusan 2 - ") dan memotong pada batas
    kata/klausa, bukan di tengah kata. Isi asli tetap utuh di badan catatan.
    """
    t = re.sub(r"\s+", " ", str(text)).strip()
    t = re.sub(r"^\d+([.)]\d*)*[.)]\s+", "", t)
    if len(t) > maxlen:
        head = t[:maxlen]
        cut = max(head.rfind(", "), head.rfind("; "), head.rfind(" - "))
        if cut < maxlen * 0.5:
            cut = head.rfind(" ")
        t = head[:cut].rstrip(" ,;-") + "…" if cut > 0 else head
    return t


def safe_name(text: str, maxlen: int = 90) -> str:
    text = re.sub(r"\s+", " ", str(text)).strip()
    text = re.sub(r'[\\/:*?"<>|#\[\]^]', "-", text)
    text = re.sub(r"-{2,}", "-", text).strip(" -.")
    return (text[:maxlen].strip(" -.") or "Tanpa Judul")


def norm_key(text: str) -> str:
    t = str(text).lower()
    t = re.sub(r"^\s*\d+([.)]\d*)*[.)]?\s+", "", t)      # buang penomoran awal
    t = re.sub(r"[^a-z0-9\s]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def yaml_list(items) -> str:
    items = [str(i) for i in items if str(i).strip()]
    return "[" + ", ".join(json.dumps(i, ensure_ascii=False) for i in items) + "]"


def frontmatter(fields: dict) -> str:
    lines = ["---"]
    for k, v in fields.items():
        if isinstance(v, (list, tuple, set)):
            lines.append(f"{k}: {yaml_list(v)}")
        elif v is None or v == "":
            lines.append(f"{k}: \"\"")
        else:
            s = str(v)
            lines.append(f"{k}: {json.dumps(s, ensure_ascii=False)}"
                         if re.search(r'[:#\[\]{}",\n]', s) else f"{k}: {s}")
    lines.append("---")
    return "\n".join(lines)


def quote(text: str, limit: int = 1400) -> str:
    text = str(text).strip()
    trunc = len(text) > limit
    if trunc:
        text = text[:limit].rstrip() + " …"
    body = "\n".join("> " + l if l.strip() else ">" for l in text.splitlines())
    if trunc:
        body += "\n>\n> *(kutipan dipotong; teks lengkap ada pada sumber)*"
    return body


def md_table(rows, max_rows: int = 25, max_cols: int = 12) -> str:
    rows = [r for r in rows if r is not None]
    if not rows:
        return "*(tabel kosong)*"
    clipped_rows = rows[:max_rows]
    out = []
    ncol = min(max(len(r) for r in clipped_rows), max_cols)

    def cell(v):
        s = "" if v is None else str(v)
        return s.replace("|", "\\|").replace("\n", " ").strip()

    head = [cell(x) for x in (list(clipped_rows[0]) + [""] * ncol)[:ncol]]
    out.append("| " + " | ".join(head) + " |")
    out.append("|" + "|".join([" --- "] * ncol) + "|")
    for r in clipped_rows[1:]:
        vals = [cell(x) for x in (list(r) + [""] * ncol)[:ncol]]
        out.append("| " + " | ".join(vals) + " |")
    tail = []
    if len(rows) > max_rows:
        tail.append(f"*(ditampilkan {max_rows} dari {len(rows)} baris)*")
    if max(len(r) for r in rows) > max_cols:
        tail.append(f"*(ditampilkan {max_cols} kolom pertama)*")
    return "\n".join(out + ([""] + tail if tail else []))


def excel_range(sheet: dict) -> str:
    from_row, to_row = 1, max(1, sheet.get("max_row") or 1)
    ncol = max(1, sheet.get("max_column") or 1)
    def letter(i):
        s = ""
        while i > 0:
            i, r = divmod(i - 1, 26)
            s = chr(65 + r) + s
        return s
    return f"A{from_row}:{letter(ncol)}{to_row}"


def scan_sensitive(text: str) -> list[tuple[str, str]]:
    hits = []
    for label, rx in SENSITIVE_PATTERNS:
        for m in rx.finditer(text or ""):
            val = m.group(0).strip()
            masked = (val[:3] + "*" * max(0, min(8, len(val) - 5)) + val[-2:]
                      if len(val) > 6 else "*" * len(val))
            hits.append((label, masked))
    return hits


# --------------------------------------------------------------------------- #
def join_blocks(blocks: list[str]) -> str:
    """Gabung blok; blok yang keduanya berupa daftar disatukan tanpa baris kosong."""
    out = ""
    for i, b in enumerate(blocks):
        if i == 0:
            out = b
            continue
        prev_list = out.rstrip().splitlines()[-1].lstrip().startswith(("- ", "* ")) \
            if out.strip() else False
        cur_list = b.lstrip().startswith(("- ", "* "))
        out += ("\n" if prev_list and cur_list else "\n\n") + b
    return out


class Vault:
    def __init__(self, root: Path):
        self.root = root
        self.vault = root / "Vault"
        self.notes: dict[str, dict] = {}      # title -> note dict
        self.by_key: dict[tuple[str, str], str] = {}   # (type, normkey) -> title
        self.links: list[tuple[str, str]] = []
        self.sensitive: list[dict] = []
        self.numeric_claims: dict[str, list[dict]] = defaultdict(list)
        self.written: list[Path] = []

    def note(self, ntype: str, title_core: str, *, tags=None, sources=None,
             aliases=None) -> dict:
        key = (ntype, norm_key(title_core))
        if key in self.by_key:
            return self.notes[self.by_key[key]]
        core = clean_title(title_core) if ntype != "source" else str(title_core)
        pre = PREFIX[ntype]
        pre_word = pre.split(" -")[0].strip().lower()
        # hindari judul berulang: "Keputusan - Keputusan 1 - ..." → "Keputusan 1 - ..."
        title = (safe_name(core) if core.strip().lower().startswith(pre_word)
                 else pre + safe_name(core))
        base, i = title, 2
        while title in self.notes:
            title = f"{base} ({i})"
            i += 1
        n = {"type": ntype, "title": title, "core": safe_name(title_core),
             "tags": set(tags or []), "sources": [], "aliases": list(aliases or []),
             "sections": defaultdict(list), "related": set(),
             "status": "extracted"}
        full = re.sub(r"\s+", " ", str(title_core)).strip()
        if full and full not in n["aliases"] and full != title:
            n["aliases"].append(full[:200])
        self.notes[title] = n
        self.by_key[key] = title
        return n

    @staticmethod
    def add(n: dict, section: str, text: str) -> None:
        if text and text not in n["sections"][section]:
            n["sections"][section].append(text)

    @staticmethod
    def cite(n: dict, source_title: str, location: str) -> None:
        line = f"- [[{source_title}]] — {location}"
        if line not in n["sources"]:
            n["sources"].append(line)

    def link(self, a: dict, b_title: str) -> None:
        a["related"].add(f"[[{b_title}]]")

    # ---------------------------------------------------------------- write
    def write_all(self) -> dict:
        counts = defaultdict(int)
        for title, n in self.notes.items():
            folder = self.vault / FOLDERS[n["type"]]
            folder.mkdir(parents=True, exist_ok=True)
            fm = {
                "title": title,
                "aliases": n["aliases"] or [n["core"]],
                "type": n["type"],
                "status": n["status"],
                "tags": sorted(n["tags"] | {n["type"]}),
                "created": now_iso(),
            }
            if n["type"] == "source":
                fm.update(n.get("extra_fm", {}))
            body = [frontmatter(fm), "", f"# {title}", ""]
            order = ["Ringkasan sumber", "Isi sumber", "Struktur dokumen", "Tabel",
                     "Data dan angka", "Langkah / prosedur", "Catatan pembicara",
                     "Kesimpulan yang dapat ditarik", "Interpretasi agent",
                     "Konflik antar-sumber", "Pertanyaan terbuka",
                     "Catatan cakupan", "Catatan turunan"]
            for sec in order:
                if n["sections"].get(sec):
                    body.append(f"## {sec}")
                    body.append("")
                    body.append(join_blocks(n["sections"][sec]))
                    body.append("")
            for sec, vals in n["sections"].items():
                if sec not in order and vals:
                    body.append(f"## {sec}")
                    body.append("")
                    body.append(join_blocks(vals))
                    body.append("")
            body.append("## Sumber")
            body.append("")
            body.extend(n["sources"] or
                        ["- *(tidak ada rujukan langsung; catatan stub)*"])
            body.append("")
            if n["related"]:
                body.append("## Terkait")
                body.append("")
                body.extend(f"- {r}" for r in sorted(n["related"]))
                body.append("")
            (folder / f"{title}.md").write_text("\n".join(body).rstrip() + "\n",
                                                encoding="utf-8")
            self.written.append(folder / f"{title}.md")
            counts[n["type"]] += 1
        return dict(counts)

    # Folder yang isinya milik pengguna sepenuhnya: tidak pernah di-prune.
    # 10-Canvas berisi papan .canvas hasil kerja manual di viewer.
    PROTECTED_DIRS = {"00-Inbox", "10-Canvas", "_reports"}
    # Berkas kerja yang disunting langsung dari viewer (Kanban, Todo). Dijaga
    # eksplisit supaya tetap aman walau suatu saat punya frontmatter generator.
    PROTECTED_FILES = {"todo.md"}
    PROTECTED_PREFIXES = ("kanban - ", "kanban-")

    @classmethod
    def is_protected(cls, rel_dir: str, name: str) -> bool:
        """True bila berkas tidak boleh dihapus otomatis oleh prune_stale."""
        if rel_dir in cls.PROTECTED_DIRS:
            return True
        low = name.lower()
        return low in cls.PROTECTED_FILES or low.startswith(cls.PROTECTED_PREFIXES)

    def prune_stale(self) -> list[str]:
        """Hapus catatan hasil impor lama yang tidak lagi dihasilkan.

        Hanya menyentuh file `.md` di folder terkelola yang punya frontmatter
        `type:` bawaan generator; catatan buatan manusia (00-Inbox, tanpa
        frontmatter generator) tidak pernah dihapus. Papan canvas (10-Canvas)
        serta berkas kerja viewer (Kanban, Todo) juga selalu dilewati.
        """
        keep = {p.resolve() for p in self.written}
        managed = {"01-Sources", "02-Concepts", "03-Entities", "04-Projects",
                   "05-Procedures", "06-Decisions", "07-Data", "08-MOCs",
                   "09-Questions"} - self.PROTECTED_DIRS
        removed = []
        for sub in managed:
            d = self.vault / sub
            if not d.exists():
                continue
            for p in d.glob("*.md"):
                if p.resolve() in keep or self.is_protected(sub, p.name):
                    continue
                head = p.read_text("utf-8", errors="replace")[:400]
                if re.search(r'(?m)^type:\s*"?(source|concept|entity|project|'
                             r'procedure|decision|data|moc|question)"?\s*$', head):
                    p.unlink()
                    removed.append(str(p.relative_to(self.vault)))
        return removed


# --------------------------------------------------------------------------- #
def build_source_note(V: Vault, rec: dict, data: dict) -> dict:
    name = rec["name"]
    n = V.note("source", Path(name).stem, tags=["sumber", rec["format"]],
               aliases=[Path(name).stem, name])
    cov = data.get("coverage", {})
    units = data.get("units", {})
    n["extra_fm"] = {
        "source_file": name,
        "source_type": rec["format"],
        "source_path": rec["abs_path"].replace("\\", "/"),
        "source_ext": rec["ext"],
        "size_bytes": rec["size_bytes"],
        "document_date": (data.get("meta", {}).get("modified")
                          or data.get("meta", {}).get("modDate") or rec["modified"]),
        "modified": rec["modified"],
        "imported_at": data.get("extracted_at", now_iso()),
        "checksum": "sha256:" + rec["checksum_sha256"],
        "extraction_method": data.get("method", ""),
        "unit_kind": units.get("kind", ""),
        "unit_total": units.get("total", 0),
        "unit_read": units.get("read", 0),
        "duplicate_of": rec.get("duplicate_of") or "",
        "version_group": rec.get("version_group") or "",
    }
    meta_lines = [f"- Nama berkas: `{name}`",
                  f"- Format: {rec['format']} (`{rec['ext']}`)",
                  f"- Ukuran: {rec['size_bytes']:,} bytes",
                  f"- Terakhir diubah: {rec['modified']}",
                  f"- Checksum SHA-256: `{rec['checksum_sha256']}`",
                  f"- Metode ekstraksi: {data.get('method','')}",
                  f"- Cakupan: {units.get('kind','unit')} terbaca "
                  f"{units.get('read',0)}/{units.get('total',0)}"]
    if data.get("meta", {}).get("title"):
        meta_lines.insert(0, f"- Judul internal dokumen: {data['meta']['title']}")
    if data.get("meta", {}).get("author"):
        # Metadata penulis kerap berisi alamat email pribadi. Nilai tetap
        # ditampilkan apa adanya bila bukan email; email dimask agar tidak
        # tersebar di catatan umum (nilai asli tetap ada pada berkas sumber).
        author = str(data["meta"]["author"])
        masked = re.sub(
            r"\b([\w.+-])[\w.+-]*(@[\w-]+\.[\w.]{2,})\b",
            lambda m: m.group(1) + "***" + m.group(2), author)
        note = " *(email dimask; nilai asli ada pada berkas sumber)*" \
            if masked != author else ""
        meta_lines.insert(1, f"- Penulis metadata: {masked}{note}")
    if data.get("converted_from"):
        meta_lines.append(f"- Konversi format lama: salinan sementara di "
                          f"`{Path(data['converted_path']).name}` (sumber tidak diubah)")
    V.add(n, "Ringkasan sumber", "\n".join(meta_lines))
    if cov:
        V.add(n, "Catatan cakupan",
              "\n".join(f"- {k.replace('_',' ')}: {v}" for k, v in cov.items()))
    for iss in rec.get("issues", []) + data.get("issues", []):
        V.add(n, "Pertanyaan terbuka", f"- [ ] {iss}")
    # halaman scan / hasil OCR: catatan sumber wajib berlabel perlu tinjau manusia
    if cov.get("pages_ocr_ok") or cov.get("pages_likely_scan"):
        n["status"] = "needs-review"
        for t in ("ocr", "perlu-verifikasi"):
            n["tags"].add(t)
        V.add(n, "Interpretasi agent",
              f"{cov.get('pages_likely_scan', 0)} halaman dokumen ini adalah hasil scan; "
              f"{cov.get('pages_ocr_ok', 0)} di antaranya dibaca melalui OCR. Seluruh teks "
              "turunan berlabel **[OCR perlu verifikasi]** dan belum diverifikasi manusia.\n\n"
              + AGENT_LABEL)
    return n


def collect_sensitive(V: Vault, source_title: str, location: str, text: str) -> None:
    for label, masked in scan_sensitive(text):
        V.sensitive.append({"source": source_title, "location": location,
                            "kind": label, "masked": masked})


def register_numeric(V: Vault, source_title: str, location: str, text: str) -> None:
    """Kumpulkan klaim '<frasa> <angka> <satuan>' untuk deteksi kandidat konflik."""
    for m in re.finditer(
            r"([A-Za-z\u00C0-\u024F][\w\s./-]{4,60}?)\s*(?:adalah|:|ditetapkan|=)?\s*"
            r"(\d+(?:[.,]\d+)?)\s*(tahun|bulan|hari(?:\s+kerja)?|persen|%|"
            r"orang|unit|dokumen|kali|jam)\b", text, re.I):
        phrase = norm_key(m.group(1))
        phrase = re.sub(r"^(dan|atau|serta|yang|untuk|dengan|pada|dalam|adalah)\s+", "",
                        phrase)
        phrase = " ".join(phrase.split()[-5:])
        if len(phrase) < 8:
            continue
        V.numeric_claims[f"{phrase}|{m.group(3).lower()}"].append(
            {"value": m.group(2), "unit": m.group(3).lower(), "phrase": phrase,
             "source": source_title, "location": location,
             "raw": m.group(0).strip()})


def classify(text: str) -> str:
    if DECISION_HINTS.search(text):
        return "decision"
    if PROCEDURE_HINTS.search(text):
        return "procedure"
    if PROJECT_HINTS.search(text):
        return "project"
    if DATA_HINTS.search(text):
        return "data"
    return "concept"


# --------------------------------------------------------------------------- #
def process_word(V: Vault, src: dict, data: dict) -> list[dict]:
    made = []
    blocks = data.get("blocks", [])
    # kelompokkan blok di bawah heading
    groups, cur = [], None
    for b in blocks:
        if b["kind"] == "heading" and (b["level"] or 0) >= 1:
            cur = {"heading": b["text"], "level": b["level"], "items": []}
            groups.append(cur)
        else:
            if cur is None:
                cur = {"heading": data.get("meta", {}).get("title")
                       or Path(src["core"]).stem, "level": 1, "items": []}
                groups.append(cur)
            if b["kind"] != "table_ref":
                cur["items"].append(b)
    for g in groups:
        body_text = "\n\n".join(i["text"] for i in g["items"])
        if not body_text.strip():
            continue
        loc = f"bagian \"{g['heading']}\""
        ntype = classify(g["heading"] + " " + body_text)
        n = V.note(ntype, g["heading"], tags=["dari-word"])
        V.add(n, "Isi sumber", quote(body_text))
        steps = [i["text"] for i in g["items"]
                 if i["kind"] == "list" or re.match(r"^\s*\d+[.)]\s", i["text"])]
        if len(steps) >= 2:
            cleaned = [re.sub(r"^\s*\d+[.)]\s*", "", s) for s in steps]
            V.add(n, "Langkah / prosedur",
                  "\n".join(f"{k}. {s}" for k, s in enumerate(cleaned, 1)))
        V.cite(n, src["title"], loc)
        V.link(n, src["title"])
        V.link(src, n["title"])
        collect_sensitive(V, src["title"], loc, body_text)
        register_numeric(V, src["title"], loc, body_text)
        made.append(n)
        for flat_task in task_candidates(body_text):
            V.add(n, "Pertanyaan terbuka",
                  f"- [ ] Tindak lanjut tertulis dalam sumber: {flat_task}")
    for t in data.get("tables", []):
        loc = f"tabel {t['index']}" + (f" di bagian \"{t['under_heading']}\""
                                       if t.get("under_heading") else "")
        title = (f"{t.get('under_heading') or src['core']} - tabel {t['index']}")
        n = V.note("data", title, tags=["dari-word", "tabel"])
        V.add(n, "Tabel", md_table(t["rows"]))
        V.add(n, "Data dan angka",
              f"- Dimensi tabel: {t['n_rows']} baris x {t['n_cols']} kolom")
        V.cite(n, src["title"], loc)
        V.link(n, src["title"])
        V.link(src, n["title"])
        flat = "\n".join(" ".join(str(c) for c in r) for r in t["rows"])
        collect_sensitive(V, src["title"], loc, flat)
        register_numeric(V, src["title"], loc, flat)
        made.append(n)
    for c in data.get("comments", []):
        if c.get("text"):
            q = V.note("question", f"Komentar dokumen {src['core']} #{c.get('id')}",
                       tags=["komentar"])
            V.add(q, "Isi sumber", quote(f"{c.get('author') or 'tanpa nama'}: {c['text']}"))
            V.cite(q, src["title"], f"komentar id {c.get('id')}")
            V.link(q, src["title"])
            V.link(src, q["title"])
            made.append(q)
    if data.get("tracked_changes"):
        q = V.note("question", f"Perubahan terlacak pada {src['core']}",
                   tags=["tracked-changes"])
        V.add(q, "Isi sumber",
              "\n".join(f"- {t['type']} oleh {t.get('author') or 'tanpa nama'}: "
                        f"{t['text'][:200]}" for t in data["tracked_changes"][:40]))
        V.add(q, "Pertanyaan terbuka",
              "- [ ] Apakah perubahan terlacak sudah disetujui/final?")
        V.cite(q, src["title"], "perubahan terlacak (tracked changes)")
        V.link(src, q["title"])
        made.append(q)
    for hf in data.get("headers_footers", []):
        V.add(V.notes[src["title"]], "Struktur dokumen",
              f"- {hf['type']} bagian {hf['section']}: {hf['text']}")
    return made


def process_sheets(V: Vault, src: dict, data: dict) -> list[dict]:
    made = []
    for sh in data.get("sheets", []):
        rng = excel_range(sh)
        loc = f"sheet \"{sh['name']}\", sel {rng}"
        n = V.note("data", f"{src['core']} - sheet {sh['name']}",
                   tags=["dari-spreadsheet", "tabel"])
        V.add(n, "Tabel", md_table(sh["rows"]))
        info = [f"- Rentang terpakai: {sh.get('dimension') or rng}",
                f"- Baris data: {sh.get('n_rows_data', 0)}, "
                f"kolom: {sh.get('max_column', 0)}, "
                f"sel berisi: {sh.get('n_nonempty_cells', 0)}",
                f"- Header kolom: {', '.join(sh.get('header_row') or []) or '(tidak ada)'}"]
        if sh.get("state") and sh["state"] != "visible":
            info.append(f"- Status sheet: {sh['state']}")
        V.add(n, "Data dan angka", "\n".join(info))
        if sh.get("formulas"):
            miss = sh.get("formula_cached_missing", 0)
            V.add(n, "Data dan angka",
                  "**Formula (bukan nilai):**\n"
                  + "\n".join(f"- `{f['cell']}`: `{f['formula']}` → nilai cache: "
                              f"{'(tidak ada)' if f['cached'] is None else f['cached']}"
                              for f in sh["formulas"][:40]))
            if miss:
                V.add(n, "Interpretasi agent",
                      f"{miss} formula pada sheet ini tidak memiliki nilai cache, "
                      f"sehingga hasil hitungnya tidak dapat dipastikan dari berkas. "
                      f"Berkas perlu dibuka/dihitung ulang oleh Excel atau LibreOffice "
                      f"sebelum angka hasil formula dipakai.\n\n" + AGENT_LABEL)
                V.add(n, "Pertanyaan terbuka",
                      f"- [ ] Hitung ulang {miss} formula pada sheet "
                      f"\"{sh['name']}\" untuk memperoleh nilai final.")
        for cm in sh.get("cell_comments", []):
            V.add(n, "Isi sumber",
                  f"Catatan sel `{cm['cell']}`:\n{quote(cm['text'])}")
        V.cite(n, src["title"], loc)
        V.link(n, src["title"])
        V.link(src, n["title"])
        flat = "\n".join(" ".join(str(c) for c in r) for r in sh["rows"])
        collect_sensitive(V, src["title"], loc, flat)
        register_numeric(V, src["title"], loc, flat)
        made.append(n)

        # entitas dari kolom bernuansa entitas
        hdr = sh.get("header_row") or []
        ent_cols = [i for i, h in enumerate(hdr) if ENTITY_HEADER_HINTS.search(str(h))]
        seen = set()
        for row in (sh["rows"][1:] if len(sh["rows"]) > 1 else []):
            for ci in ent_cols:
                if ci >= len(row):
                    continue
                val = str(row[ci]).strip()
                if (not val or len(val) < 3 or len(val) > 60 or val.lower() in seen
                        or val.lower() in NON_ENTITY
                        or re.fullmatch(r"[\d.,%/-]+", val)
                        or "@" in val):
                    continue
                seen.add(val.lower())
                e = V.note("entity", val, tags=["dari-spreadsheet"])
                ctx = ", ".join(f"{hdr[k] if k < len(hdr) else f'kol{k+1}'}={row[k]}"
                                for k in range(min(len(row), len(hdr) or len(row)))
                                if str(row[k]).strip())
                V.add(e, "Isi sumber", f"- Baris data: {ctx}")
                V.cite(e, src["title"], f"sheet \"{sh['name']}\", kolom "
                                        f"\"{hdr[ci] if ci < len(hdr) else ci+1}\"")
                V.link(e, n["title"])
                V.link(n, e["title"])
                made.append(e)
    for lk in data.get("sheet_links", []):
        n_title = V.by_key.get(("data", norm_key(f"{src['core']} - sheet {lk['from']}")))
        t_title = V.by_key.get(("data", norm_key(f"{src['core']} - sheet {lk['to']}")))
        if n_title and t_title:
            V.link(V.notes[n_title], t_title)
            V.add(V.notes[n_title], "Data dan angka",
                  f"- Sel `{lk['cell']}` merujuk sheet \"{lk['to']}\" "
                  f"(relasi antarsheet)")
    return made


def process_pptx(V: Vault, src: dict, data: dict) -> list[dict]:
    made = []
    for s in data["slides"]:
        title_core = s["title"] or f"{src['core']} - slide {s['number']}"
        text_body = "\n".join(("  " * t["level"]) + "- " + t["text"] for t in s["texts"])
        combo = f"{title_core}\n{text_body}\n{s.get('notes','')}"
        ntype = classify(combo)
        if s["charts"] or s["tables"]:
            ntype = "data" if ntype == "concept" else ntype
        n = V.note(ntype, title_core, tags=["dari-powerpoint"])
        loc = f"slide {s['number']}"
        if text_body.strip():
            V.add(n, "Isi sumber", quote(text_body))
        for t in s["tables"]:
            V.add(n, "Tabel", md_table(t["rows"]))
        for ch in s["charts"]:
            lines = [f"- Jenis grafik: {ch['type']}",
                     f"- Kategori: {', '.join(ch['categories'])}"]
            for se in ch["series"]:
                vals = ", ".join("(kosong)" if v is None else str(v) for v in se["values"])
                lines.append(f"- Seri \"{se['name']}\": {vals}")
            V.add(n, "Data dan angka", "**Data grafik (dari berkas, bukan pembacaan gambar):**\n"
                  + "\n".join(lines))
            for se in ch["series"]:
                for ci, cat in enumerate(ch["categories"]):
                    if ci < len(se["values"]) and se["values"][ci] is not None:
                        V.numeric_claims[
                            f"{norm_key(cat)} {norm_key(se['name'])}|grafik"].append(
                            {"value": str(se["values"][ci]), "unit": "grafik",
                             "phrase": f"{cat} / {se['name']}",
                             "source": src["title"],
                             "location": f"slide {s['number']} (data grafik)",
                             "raw": f"{cat} = {se['values'][ci]} ({se['name']})"})
        if s["notes"]:
            V.add(n, "Catatan pembicara", quote(s["notes"]))
            loc += ", catatan pembicara"
        if s["images"]:
            V.add(n, "Interpretasi agent",
                  "Slide memuat "
                  + f"{len(s['images'])} gambar yang diekspor ke "
                  + ", ".join(f"`{Path(i['file']).name}`" for i in s["images"])
                  + ". Teks di dalam gambar tidak dibaca otomatis; jika makna slide "
                    "bergantung pada visual tersebut, perlu peninjauan manusia.\n\n"
                  + AGENT_LABEL)
            V.add(n, "Pertanyaan terbuka",
                  f"- [ ] Tinjau {len(s['images'])} gambar pada slide {s['number']}"
                  f" — makna dapat bergantung pada visual.")
        V.cite(n, src["title"], loc)
        V.link(n, src["title"])
        V.link(src, n["title"])
        collect_sensitive(V, src["title"], f"slide {s['number']}", combo)
        register_numeric(V, src["title"], f"slide {s['number']}", combo)
        made.append(n)
        V.add(V.notes[src["title"]], "Struktur dokumen",
              f"- Slide {s['number']}: {s['title'] or '(tanpa judul)'} "
              f"— {len(s['texts'])} baris teks, {len(s['tables'])} tabel, "
              f"{len(s['charts'])} grafik, {len(s['images'])} gambar, "
              f"catatan pembicara: {'ada' if s['notes'] else 'tidak ada'}")
    return made


def process_pdf(V: Vault, src: dict, data: dict) -> list[dict]:
    made = []
    for p in data["pages"]:
        text = p.get("text") or ""
        ocr_used = bool((p.get("ocr") or {}).get("ok"))
        title_src = text
        if ocr_used and not text.strip():
            # baris OCR mentah dipakai untuk judul (satu baris = satu baris visual),
            # sedangkan isi catatan disambung agar kalimatnya utuh
            title_src = p.get("ocr_text") or ""
            text = reflow(title_src)
        loc = f"halaman {p['number']}" + (" (hasil OCR)" if ocr_used else "")
        if not text.strip() and not p["tables"]:
            V.add(V.notes[src["title"]], "Pertanyaan terbuka",
                  f"- [ ] Halaman {p['number']} tidak menghasilkan teks "
                  f"({'render tersedia: ' + Path(p['render']).name if p.get('render') else 'tanpa render'})"
                  f" — perlu pembacaan manual.")
            continue
        # pecah per keputusan bila ada pola eksplisit
        chunks = []
        dec = re.split(r"(?m)^(?=\s*(?:Keputusan|KEPUTUSAN)\s*\d+\s*[:.])", text)
        dec = [c for c in dec if c.strip()]
        if len(dec) > 1:
            for c in dec:
                m = re.match(r"\s*(Keputusan\s*\d+)\s*[:.]\s*(.*)", c, re.S)
                if m:
                    head = re.sub(r"\s+", " ", m.group(2).strip())[:70]
                    chunks.append((f"{m.group(1)} - {head}", c.strip(), "decision"))
                else:
                    chunks.append((first_line_title(c, src, p["number"]), c.strip(),
                                   classify(c)))
        else:
            chunks.append((first_line_title(title_src or text, src, p["number"]),
                           text.strip(), classify(text)))
        for title_core, body, ntype in chunks:
            n = V.note(ntype, title_core,
                       tags=["dari-pdf"] + (["ocr", "perlu-verifikasi"] if ocr_used else []))
            V.add(n, "Isi sumber", quote(body))
            if ocr_used:
                n["status"] = "needs-review"
                V.add(n, "Interpretasi agent",
                      "Teks halaman ini diperoleh melalui OCR "
                      f"({(p.get('ocr') or {}).get('language','')}), bukan lapisan teks "
                      "asli PDF. Angka dan ejaan wajib diverifikasi terhadap dokumen "
                      "asli. **[OCR perlu verifikasi]**\n\n" + AGENT_LABEL)
                V.add(n, "Pertanyaan terbuka",
                      f"- [ ] Verifikasi hasil OCR halaman {p['number']} "
                      f"terhadap dokumen asli.")
            steps = re.findall(r"(?m)^\s*(\d+[.)]\s+.+)$", body)
            if len(steps) >= 2:
                V.add(n, "Langkah / prosedur", "\n".join(f"- {s}" for s in steps))
            V.cite(n, src["title"], loc)
            V.link(n, src["title"])
            V.link(src, n["title"])
            collect_sensitive(V, src["title"], loc, body)
            register_numeric(V, src["title"], loc, body)
            made.append(n)
            if TASK_HINTS.search(body):
                for flat_task in task_candidates(body):
                    V.add(n, "Pertanyaan terbuka",
                          f"- [ ] Tindak lanjut tertulis dalam sumber: {flat_task}")
        for t in p["tables"]:
            n = V.note("data", f"{src['core']} - halaman {p['number']} tabel {t['index']}",
                       tags=["dari-pdf", "tabel"])
            V.add(n, "Tabel", md_table(t["rows"]))
            V.cite(n, src["title"], f"halaman {p['number']}, tabel {t['index']}")
            V.link(n, src["title"])
            V.link(src, n["title"])
            made.append(n)
    for e in data.get("toc", []):
        V.add(V.notes[src["title"]], "Struktur dokumen",
              f"- {'  ' * max(0, e['level'] - 1)}- {e['title']} (halaman {e['page']})")
    return made


def readable_ratio(line: str) -> float:
    """Proporsi karakter huruf/angka/spasi — rendah pada glyph PDF yang rusak."""
    if not line:
        return 0.0
    good = sum(1 for c in line if c.isalnum() or c.isspace() or c in ".,()/'-&%")
    return good / len(line)


def looks_like_garbage(line: str) -> bool:
    """Deteksi baris tak terbaca hasil PDF dengan pemetaan font bermasalah.

    Contoh nyata dari dokumen pengguna: "ffi7m~ C ~~~", "II!!3G5c-;.'lll~01~".
    Baris seperti ini tidak layak menjadi judul catatan; halaman tetap dicatat,
    hanya judulnya yang jatuh ke pola "<berkas> - halaman N".
    """
    s = line.strip()
    if len(s) < 3:
        return True
    if readable_ratio(s) < 0.75:
        return True
    letters = sum(1 for c in s if c.isalpha())
    if letters < max(3, len(s) * 0.45):          # didominasi simbol/angka
        return True
    # butuh minimal satu kata alfabet utuh (>=3 huruf berurutan)
    if not re.search(r"[A-Za-z\u00C0-\u024F]{3,}", s):
        return True
    # karakter pengganti glyph (kotak, replacement char) atau ~ bertumpuk
    if re.search(r"[\uFFFD\u25A1\u2610]|~{2,}", s):
        return True
    return False


def first_line_title(text: str, src: dict, page: int) -> str:
    for line in (text or "").splitlines():
        line = re.sub(r"\s+", " ", line.strip())
        if len(line) >= 6 and not looks_like_garbage(line):
            return line[:70]
    return f"{src['core']} - halaman {page}"


def process_text(V: Vault, src: dict, data: dict) -> list[dict]:
    body = "\n".join(b["text"] for b in data.get("blocks", []))
    if not body.strip():
        return []
    n = V.note(classify(body), src["core"], tags=["dari-teks"])
    V.add(n, "Isi sumber", quote(body))
    V.cite(n, src["title"], "seluruh berkas teks")
    V.link(n, src["title"])
    V.link(src, n["title"])
    collect_sensitive(V, src["title"], "berkas teks", body)
    register_numeric(V, src["title"], "berkas teks", body)
    return [n]


# --------------------------------------------------------------------------- #
# Konflik, MOC, sintesis, laporan
# --------------------------------------------------------------------------- #
def detect_conflicts(V: Vault) -> list[dict]:
    conflicts = []
    for key, claims in V.numeric_claims.items():
        vals = {}
        for c in claims:
            try:
                v = float(str(c["value"]).replace(",", "."))
            except ValueError:
                continue
            vals.setdefault(round(v, 6), []).append(c)
        srcs = {c["source"] for c in claims}
        if len(vals) > 1 and len(srcs) > 1:
            conflicts.append({"topic": claims[0]["phrase"], "unit": claims[0]["unit"],
                              "variants": [{"value": k, "claims": v}
                                           for k, v in sorted(vals.items())]})
    return conflicts


def write_conflicts(V: Vault, conflicts: list[dict]) -> list[str]:
    titles = []
    for c in conflicts:
        n = V.note("question", f"Konflik nilai - {c['topic']} ({c['unit']})",
                   tags=["konflik", "needs-review"])
        n["status"] = "needs-review"
        lines = []
        for var in c["variants"]:
            val = var["value"]
            val_s = str(int(val)) if float(val).is_integer() else str(val)
            for cl in var["claims"]:
                lines.append(f"- **{val_s} {c['unit']}** — [[{cl['source']}]], "
                             f"{cl['location']} — kutipan: \"{cl['raw']}\"")
        V.add(n, "Konflik antar-sumber",
              "Sumber berbeda menyebut nilai berbeda untuk topik yang sama:\n\n"
              + "\n".join(lines))
        V.add(n, "Interpretasi agent",
              "Tidak ada dasar dalam dokumen untuk memilih salah satu nilai. "
              "Keduanya dipertahankan apa adanya sampai ada konfirmasi pemilik "
              "dokumen.\n\n" + AGENT_LABEL)
        V.add(n, "Pertanyaan terbuka",
              f"- [ ] Konfirmasi nilai mana yang berlaku untuk {c['topic']}.")
        for var in c["variants"]:
            for cl in var["claims"]:
                V.cite(n, cl["source"], cl["location"])
                if cl["source"] in V.notes:
                    V.link(V.notes[cl["source"]], n["title"])
        titles.append(n["title"])
    return titles


def build_mocs(V: Vault, inv: dict) -> list[str]:
    made = []
    by_type = defaultdict(list)
    for t, n in V.notes.items():
        by_type[n["type"]].append(t)
    label = {"concept": "Konsep", "entity": "Entitas", "project": "Proyek",
             "procedure": "Prosedur", "decision": "Keputusan", "data": "Data",
             "question": "Pertanyaan dan Konflik", "source": "Sumber"}
    for ntype, human in label.items():
        titles = sorted(by_type.get(ntype, []))
        if not titles:
            continue
        m = V.note("moc", f"{human}", tags=["moc"])
        V.add(m, "Isi sumber", f"Daftar {len(titles)} catatan bertipe `{ntype}` "
                               f"yang dihasilkan dari koleksi dokumen.")
        V.add(m, "Catatan turunan", "\n".join(f"- [[{t}]]" for t in titles))
        for t in titles:
            V.link(m, t)
            V.link(V.notes[t], m["title"])
        made.append(m["title"])

    # MOC per dokumen sumber
    m = V.note("moc", "Peta Dokumen Sumber", tags=["moc", "indeks"])
    rows = [["Dokumen", "Format", "Unit", "Status", "Catatan turunan"]]
    for rec in inv["files"]:
        st = Path(rec["name"]).stem
        key = V.by_key.get(("source", norm_key(st)))
        if not key:
            rows.append([rec["name"], rec["format"], "-", rec["status"], "0"])
            continue
        sn = V.notes[key]
        n_child = len(sn["related"])
        rows.append([f"[[{key}]]", rec["format"],
                     f"{rec['units'].get('read','?')}/{rec['units'].get('total','?')} "
                     f"{rec['units'].get('kind','')}", rec["status"], str(n_child)])
        V.link(m, key)
    V.add(m, "Tabel", md_table(rows, max_rows=200))
    made.append(m["title"])
    return made


def executive_summary(V: Vault, inv: dict, conflicts: list[dict],
                      conflict_titles: list[str]) -> str:
    by_type = defaultdict(list)
    for t, n in V.notes.items():
        by_type[n["type"]].append(t)
    tot_pages = sum(f["coverage"].get("pages", 0) for f in inv["files"])
    tot_sheets = sum(f["coverage"].get("sheets", 0) for f in inv["files"])
    tot_slides = sum(f["coverage"].get("slides", 0) for f in inv["files"])

    L = [frontmatter({"title": "Ringkasan Eksekutif Lintas Dokumen",
                      "aliases": ["Ringkasan Eksekutif"], "type": "synthesis",
                      "status": "extracted", "tags": ["ringkasan", "sintesis"],
                      "created": now_iso()}),
         "", "# Ringkasan Eksekutif Lintas Dokumen", "",
         "## Cakupan koleksi", "",
         f"- Dokumen sumber: **{inv['n_files']}** berkas "
         f"(berhasil {inv['n_ok']}, gagal {inv['n_failed']}, "
         f"dilewati {inv['n_skipped']}, ditunda {inv.get('n_pending', 0)})",
         f"- Halaman PDF/gambar: **{tot_pages}** · Sheet spreadsheet: **{tot_sheets}** "
         f"· Slide presentasi: **{tot_slides}**",
         f"- Catatan dihasilkan: **{len(V.notes)}** "
         f"(sumber {len(by_type['source'])}, konsep {len(by_type['concept'])}, "
         f"entitas {len(by_type['entity'])}, proyek {len(by_type['project'])}, "
         f"prosedur {len(by_type['procedure'])}, keputusan {len(by_type['decision'])}, "
         f"data {len(by_type['data'])}, pertanyaan {len(by_type['question'])}, "
         f"MOC {len(by_type['moc'])})", ""]

    def sect(head: str, ntype: str, note: str) -> None:
        titles = sorted(by_type.get(ntype, []))
        L.extend([f"## {head}", ""])
        if not titles:
            L.extend(["*(tidak ditemukan pada koleksi ini)*", ""])
            return
        L.append(note)
        L.append("")
        for t in titles[:40]:
            n = V.notes[t]
            src_line = (n["sources"][0][2:].strip() if n["sources"] else "")
            L.append(f"- [[{t}]] — {src_line}")
        if len(titles) > 40:
            L.append(f"- *(dan {len(titles)-40} catatan lain, lihat "
                     f"[[MOC - {({'concept':'Konsep','entity':'Entitas','project':'Proyek','procedure':'Prosedur','decision':'Keputusan','data':'Data'})[ntype]}]])*")
        L.append("")

    sect("Keputusan yang tercatat", "decision",
         "Keputusan berikut dinyatakan eksplisit di dalam dokumen sumber:")
    sect("Prosedur dan aturan kerja", "procedure",
         "Prosedur/langkah kerja yang tertulis pada sumber:")
    sect("Proyek, program, kegiatan", "project",
         "Program/kegiatan yang disebut dalam dokumen:")
    sect("Data kunci", "data",
         "Tabel, sheet, dan data angka yang berhasil diekstrak beserta lokasinya:")
    sect("Konsep utama", "concept", "Konsep/tema yang muncul pada dokumen:")
    sect("Entitas", "entity", "Orang, unit, organisasi, dan sistem yang disebut sumber:")

    L.extend(["## Konflik antar-sumber", ""])
    if conflicts:
        L.append("Nilai berbeda untuk topik yang sama, keduanya dipertahankan "
                 "tanpa memilih pemenang:")
        L.append("")
        for c, t in zip(conflicts, conflict_titles):
            variants = "; ".join(
                f"{(str(int(v['value'])) if float(v['value']).is_integer() else v['value'])} "
                f"{c['unit']} ([[{v['claims'][0]['source']}]], {v['claims'][0]['location']})"
                for v in c["variants"])
            L.append(f"- **{c['topic']}**: {variants} → [[{t}]]")
    else:
        L.append("Tidak ditemukan konflik nilai numerik otomatis antar-sumber.")
    L.append("")

    open_q = []
    for t, n in V.notes.items():
        for blk in n["sections"].get("Pertanyaan terbuka", []):
            for line in blk.splitlines():
                if line.strip().startswith("- [ ]"):
                    open_q.append((t, line.strip()[6:]))
    L.extend(["## Pertanyaan terbuka dan celah informasi", ""])
    if open_q:
        moc_q = "MOC - Pertanyaan dan Konflik"
        extra = f" Lihat juga [[{moc_q}]]." if moc_q in V.notes else ""
        L.append(f"Total {len(open_q)} butir.{extra}")
        L.append("")
        for t, q in open_q[:60]:
            L.append(f"- [ ] {q} — [[{t}]]")
        if len(open_q) > 60:
            L.append(f"- *(dan {len(open_q)-60} butir lain)*")
    else:
        L.append("Tidak ada butir terbuka yang terdeteksi.")
    L.append("")

    risks = []
    for f in inv["files"]:
        for iss in f["issues"]:
            if re.search(r"formula tanpa nilai cache|OCR|scan|GAGAL|tidak didukung|"
                         r"tersembunyi|duplikat|versi berbeda", iss, re.I):
                risks.append(f"- **{f['name']}**: {iss}")
    L.extend(["## Risiko kualitas data", ""])
    L.extend(risks or ["*(tidak ada risiko kualitas yang terdeteksi)*"])
    L.extend(["", f"> {AGENT_LABEL} Daftar risiko di atas disusun agent "
                  "berdasarkan status ekstraksi, bukan pernyataan di dalam dokumen.", ""])

    L.extend(["## Rekomendasi tindak lanjut (agent)", "",
              f"> {AGENT_LABEL}", ""])
    recs = []
    if any("formula tanpa nilai cache" in i for f in inv["files"] for i in f["issues"]):
        recs.append("- Buka ulang berkas spreadsheet di Excel/LibreOffice, hitung "
                    "formula, simpan sebagai salinan baru, lalu jalankan ulang impor "
                    "agar nilai hasil formula tercatat.")
    if any("OCR" in i for f in inv["files"] for i in f["issues"]):
        recs.append("- Verifikasi seluruh halaman berlabel `[OCR perlu verifikasi]` "
                    "terhadap dokumen fisik/asli, terutama angka, tanggal, dan nama.")
    if any(f.get("duplicate_of") for f in inv["files"]):
        recs.append("- Tentukan berkas mana yang menjadi acuan pada pasangan duplikat "
                    "identik, lalu arsipkan salinannya.")
    if conflicts:
        recs.append("- Selesaikan konflik nilai yang terdaftar pada MOC Pertanyaan "
                    "dan Konflik dengan konfirmasi pemilik dokumen.")
    if V.sensitive:
        recs.append("- Tinjau daftar data sensitif pada "
                    "[[Laporan - Data Sensitif]] sebelum vault dibagikan.")
    L.extend(recs or ["- Tidak ada tindak lanjut teknis yang diperlukan saat ini."])
    L.extend(["", "## Navigasi", "",
              "- [[Home]]", "- [[Laporan - Cakupan Ekstraksi]]",
              "- [[Laporan - Data Sensitif]]", "- [[Log Impor]]",
              "- [[MOC - Peta Dokumen Sumber]]", ""])
    return "\n".join(L)


def coverage_report(V: Vault, inv: dict) -> str:
    L = [frontmatter({"title": "Laporan - Cakupan Ekstraksi",
                      "aliases": ["Laporan Cakupan"], "type": "report",
                      "status": "extracted", "tags": ["laporan", "cakupan"],
                      "created": now_iso()}),
         "", "# Laporan - Cakupan Ekstraksi", "",
         f"Sumber: `{inv['source_dir']}` · dibuat {inv['generated_at']}", "",
         "## Indeks sumber", ""]
    rows = [["#", "Berkas", "Format", "Ukuran (bytes)", "Diubah", "Status",
             "Unit terbaca", "Metode", "Checksum (8)"]]
    for i, f in enumerate(inv["files"], 1):
        rows.append([str(i), f["name"], f["format"], f"{f['size_bytes']:,}",
                     f["modified"][:19], f["status"],
                     f"{f['units'].get('read','-')}/{f['units'].get('total','-')} "
                     f"{f['units'].get('kind','')}",
                     (f["method"] or "-")[:60], f["checksum_sha256"][:8]])
    L.extend([md_table(rows, max_rows=500, max_cols=9), "",
              "## Rincian cakupan per berkas", ""])
    for f in inv["files"]:
        L.append(f"### {f['name']}")
        L.append("")
        L.append(f"- Status: **{f['status']}** · format: {f['format']}")
        if f["coverage"]:
            L.append("- Cakupan: " + ", ".join(f"{k.replace('_',' ')}={v}"
                                               for k, v in f["coverage"].items()))
        key = V.by_key.get(("source", norm_key(Path(f["name"]).stem)))
        if key:
            L.append(f"- Source note: [[{key}]] "
                     f"({len(V.notes[key]['related'])} tautan catatan turunan)")
        if f.get("duplicate_of"):
            L.append(f"- Duplikat identik dari id `{f['duplicate_of']}`")
        if f["issues"]:
            L.append("- Temuan:")
            L.extend(f"  - {i}" for i in f["issues"])
        L.append("")
    L.extend(["## Bagian yang tidak terbaca / perlu tindakan", ""])
    bad = [(f["name"], i) for f in inv["files"] for i in f["issues"]
           if re.search(r"GAGAL|tidak didukung|OCR GAGAL|terenkripsi|rusak|"
                        r"tidak menghasilkan teks", i, re.I)]
    L.extend([f"- **{n}**: {i}" for n, i in bad] or
             ["*(tidak ada bagian yang gagal dibaca)*"])
    L.append("")
    return "\n".join(L)


def sensitive_report(V: Vault) -> str:
    L = [frontmatter({"title": "Laporan - Data Sensitif",
                      "aliases": ["Data Sensitif"], "type": "report",
                      "status": "needs-review",
                      "tags": ["laporan", "sensitif", "needs-review"],
                      "created": now_iso()}),
         "", "# Laporan - Data Sensitif", "",
         "Nilai di bawah **dimask**. Nilai asli tidak disalin ke catatan mana pun; "
         "buka dokumen sumber pada lokasi yang tertera bila perlu diperiksa manusia.",
         ""]
    if not V.sensitive:
        L.extend(["*(tidak ditemukan pola data sensitif pada koleksi ini)*", ""])
        return "\n".join(L)
    agg = defaultdict(list)
    for s in V.sensitive:
        agg[s["kind"]].append(s)
    for kind, items in agg.items():
        L.append(f"## {kind} ({len(items)} temuan)")
        L.append("")
        seen = set()
        for s in items:
            sig = (s["source"], s["location"], s["masked"])
            if sig in seen:
                continue
            seen.add(sig)
            L.append(f"- `{s['masked']}` — [[{s['source']}]], {s['location']}")
        L.append("")
    L.extend(["## Tindakan yang disarankan", "", f"> {AGENT_LABEL}", "",
              "- Tinjau setiap temuan sebelum vault dibagikan ke pihak lain.",
              "- Jika nilai memang perlu disimpan, letakkan pada catatan terbatas "
              "di luar vault ini, bukan pada catatan umum.", ""])
    return "\n".join(L)


def import_log(inv: dict, counts: dict, n_links: int, n_broken: int,
               conflicts: int, n_sensitive: int) -> str:
    L = [frontmatter({"title": "Log Impor", "aliases": ["Import Log"],
                      "type": "log", "status": "extracted",
                      "tags": ["log", "impor"], "created": now_iso()}),
         "", "# Log Impor", "",
         f"## Jalan impor {now_iso()}", "",
         f"- Folder sumber: `{inv['source_dir']}`",
         f"- Berkas diproses: {inv['n_ok']} berhasil, {inv['n_failed']} gagal, "
         f"{inv['n_skipped']} dilewati, {inv.get('n_pending', 0)} ditunda "
         f"(total {inv['n_files']})",
         f"- Catatan ditulis: {sum(counts.values())} "
         f"({', '.join(f'{k}={v}' for k, v in sorted(counts.items()))})",
         f"- Wikilink: {n_links} · tanpa target: {n_broken}",
         f"- Konflik terdeteksi: {conflicts} · temuan data sensitif: {n_sensitive}",
         "", "### Rincian per berkas", ""]
    for f in inv["files"]:
        tag = {"ok": "DIPROSES", "failed": "GAGAL", "skipped": "DILEWATI"}.get(
            f["status"], f["status"].upper())
        L.append(f"- **{tag}** `{f['name']}` — {f['format']}, "
                 f"{f['units'].get('read','-')}/{f['units'].get('total','-')} "
                 f"{f['units'].get('kind','unit')}, checksum `{f['checksum_sha256'][:12]}`")
        for i in f["issues"]:
            L.append(f"  - catatan: {i}")
    L.append("")
    L.extend(["### Mode pembaruan", "",
              "Impor berikutnya membandingkan checksum SHA-256 pada "
              "`.index/progress.json`. Berkas dengan checksum sama tidak diekstrak "
              "ulang; berkas berubah akan menghasilkan pembaruan catatan terkait dan "
              "entri baru pada log ini.", ""])
    return "\n".join(L)


def home_note(V: Vault, inv: dict, counts: dict) -> str:
    by_type = defaultdict(int)
    for n in V.notes.values():
        by_type[n["type"]] += 1
    L = [frontmatter({"title": "Home", "aliases": ["README", "Pintu Masuk"],
                      "type": "moc", "status": "extracted",
                      "tags": ["home", "moc"], "created": now_iso()}),
         "", "# Home — Basis Pengetahuan Dokumen", "",
         "Vault ini dibangun otomatis dari dokumen sumber. Setiap fakta memiliki "
         "rujukan ke berkas dan lokasinya (halaman, sheet dan rentang sel, atau "
         "nomor slide). Dokumen asli tidak pernah diubah.", "",
         "## Mulai dari sini", "",
         "- [[Ringkasan Eksekutif Lintas Dokumen]] — sintesis lintas dokumen",
         "- [[MOC - Peta Dokumen Sumber]] — daftar seluruh berkas sumber",
         "- [[Laporan - Cakupan Ekstraksi]] — apa yang terbaca dan tidak",
         "- [[Laporan - Data Sensitif]] — temuan yang perlu ditinjau manusia",
         "- [[Log Impor]] — riwayat impor dan pembaruan", "",
         "## Peta tematik", ""]
    for ntype, human in (("concept", "Konsep"), ("entity", "Entitas"),
                         ("project", "Proyek"), ("procedure", "Prosedur"),
                         ("decision", "Keputusan"), ("data", "Data"),
                         ("question", "Pertanyaan dan Konflik"), ("source", "Sumber")):
        title = f"MOC - {human}"
        if title in V.notes:
            L.append(f"- [[{title}]] ({by_type[ntype]} catatan)")
    L.extend(["", "## Struktur folder", "",
              "- `00-Inbox/` catatan impor sementara",
              "- `01-Sources/` satu catatan metadata per berkas sumber",
              "- `02-Concepts/` konsep atomik",
              "- `03-Entities/` orang, organisasi, unit, sistem",
              "- `04-Projects/` proyek, program, kegiatan",
              "- `05-Procedures/` SOP, langkah kerja, aturan",
              "- `06-Decisions/` keputusan beserta dasar dan dampaknya",
              "- `07-Data/` tabel, sheet, metrik, definisi data",
              "- `08-MOCs/` Maps of Content",
              "- `09-Questions/` konflik, celah, tindak lanjut",
              "- `Attachments/` gambar hasil ekstraksi dan render halaman",
              "- `_reports/` laporan cakupan, sensitif, dan log", "",
              "## Konvensi catatan", "",
              "- Bagian **Isi sumber** = kutipan/nilai dari dokumen.",
              "- Bagian **Interpretasi agent** = simpulan agent, ditandai eksplisit.",
              "- Bagian **Konflik antar-sumber** = dua versi ditampilkan tanpa dipilih.",
              "- Bagian **Sumber** = wikilink source note + lokasi persis.",
              f"- `status: needs-review` menandai catatan yang belum terverifikasi.", "",
              "## Angka vault ini", "",
              f"- Berkas sumber: {inv['n_files']} (berhasil {inv['n_ok']}, "
              f"gagal {inv['n_failed']}, dilewati {inv['n_skipped']}, "
              f"ditunda {inv.get('n_pending', 0)})",
              f"- Catatan terkurasi: {sum(counts.values())} berkas `.md` di folder "
              f"terkelola\n"
              f"- Ditambah 5 berkas kerangka: Home, Ringkasan Eksekutif, dan 3 laporan "
              f"di `_reports/` (total {sum(counts.values()) + 5} `.md`)", ""])
    return "\n".join(L)


def verify(V: Vault, inv: dict, root: Path) -> dict:
    vault = root / "Vault"
    files = list(vault.rglob("*.md"))
    titles = {p.stem for p in files}
    link_rx = re.compile(r"\[\[([^\]|#]+)")
    total_links, broken = 0, []
    fm_bad = []
    for p in files:
        txt = p.read_text("utf-8")
        for m in link_rx.finditer(txt):
            total_links += 1
            tgt = m.group(1).strip()
            if tgt not in titles:
                broken.append((p.name, tgt))
        if not txt.startswith("---\n"):
            fm_bad.append(p.name + " (tanpa frontmatter)")
        else:
            end = txt.find("\n---", 4)
            if end < 0:
                fm_bad.append(p.name + " (frontmatter tidak ditutup)")
            else:
                try:
                    import yaml
                    y = yaml.safe_load(txt[4:end])
                    if not isinstance(y, dict) or "title" not in y:
                        fm_bad.append(p.name + " (frontmatter tanpa title)")
                except Exception as e:  # noqa: BLE001
                    fm_bad.append(f"{p.name} (YAML invalid: {e})")
    src_notes = list((vault / "01-Sources").glob("*.md"))
    unit_check = []
    for f in inv["files"]:
        if f["status"] != "ok":
            continue
        u = f["units"]
        if u.get("read") != u.get("total"):
            unit_check.append(f"{f['name']}: {u.get('read')}/{u.get('total')} "
                              f"{u.get('kind')}")
    return {"n_md": len(files), "n_links": total_links, "broken": broken,
            "fm_bad": fm_bad, "n_source_notes": len(src_notes),
            "unit_mismatch": unit_check}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    idx = root / ".index"
    inv_path = idx / "inventory.json"
    if not inv_path.exists():
        print(f"BLOCKER: {inv_path} belum ada. Jalankan dulu:\n"
              f"  .venv/Scripts/python.exe tools/extract.py --src \"<folder sumber>\" "
              f"--root \"{root}\"\n"
              f"atau cukup: .venv/Scripts/python.exe tools/kb.py --src \"<folder sumber>\"",
              file=sys.stderr)
        return 2
    inv = json.loads(inv_path.read_text("utf-8"))
    V = Vault(root)

    for d in FOLDERS.values():
        (root / "Vault" / d).mkdir(parents=True, exist_ok=True)
    (root / "Vault" / "00-Inbox").mkdir(parents=True, exist_ok=True)
    (root / "Vault" / "_reports").mkdir(parents=True, exist_ok=True)

    processed = 0
    for rec in inv["files"]:
        if rec["status"] != "ok":
            continue
        jp = idx / "extracted" / f"{rec['id']}.json"
        if not jp.exists():
            continue
        data = json.loads(jp.read_text("utf-8"))
        src = build_source_note(V, rec, data)
        if rec.get("duplicate_of"):
            src["status"] = "needs-review"
            V.add(src, "Interpretasi agent",
                  f"Berkas ini identik (checksum sama) dengan sumber id "
                  f"`{rec['duplicate_of']}`. Catatan turunan tidak diduplikasi; "
                  f"gunakan sumber utama.\n\n" + AGENT_LABEL)
            processed += 1
            continue
        fmt = rec["format"].replace("-legacy", "")
        if fmt == "word":
            process_word(V, src, data)
        elif fmt in ("excel", "csv"):
            process_sheets(V, src, data)
        elif fmt == "powerpoint":
            process_pptx(V, src, data)
        elif fmt in ("pdf", "image"):
            process_pdf(V, src, data)
        elif fmt == "text":
            process_text(V, src, data)
        processed += 1

    # relasi versi antar-sumber
    groups = defaultdict(list)
    for rec in inv["files"]:
        groups[rec["version_group"]].append(rec)
    for g, recs in groups.items():
        if len(recs) < 2:
            continue
        for rec in recs:
            key = V.by_key.get(("source", norm_key(Path(rec["name"]).stem)))
            if not key:
                continue
            others = [r for r in recs if r["id"] != rec["id"]]
            lines = [f"- `{o['name']}` (diubah {o['modified'][:19]}, "
                     f"{o['size_bytes']:,} bytes, checksum "
                     f"`{o['checksum_sha256'][:12]}`)" for o in others]
            V.add(V.notes[key], "Interpretasi agent",
                  "Berkas ini satu grup nama dengan:\n" + "\n".join(lines)
                  + "\n\nVersi TIDAK digabung. Tidak ada dasar di dalam dokumen untuk "
                    "menetapkan versi utama; perbandingan hanya berbasis nama, tanggal "
                    "ubah, dan ukuran berkas.\n\n" + AGENT_LABEL)
            V.add(V.notes[key], "Pertanyaan terbuka",
                  "- [ ] Tetapkan versi mana yang menjadi acuan pada grup "
                  f"`{g}`.")
            for o in others:
                ok_ = V.by_key.get(("source", norm_key(Path(o["name"]).stem)))
                if ok_:
                    V.link(V.notes[key], ok_)

    conflicts = detect_conflicts(V)
    conflict_titles = write_conflicts(V, conflicts)
    build_mocs(V, inv)

    counts = V.write_all()
    pruned = V.prune_stale()

    rep = root / "Vault" / "_reports"
    (root / "Vault" / "Ringkasan Eksekutif Lintas Dokumen.md").write_text(
        executive_summary(V, inv, conflicts, conflict_titles), encoding="utf-8")
    (rep / "Laporan - Cakupan Ekstraksi.md").write_text(
        coverage_report(V, inv), encoding="utf-8")
    (rep / "Laporan - Data Sensitif.md").write_text(sensitive_report(V), encoding="utf-8")

    ver = verify(V, inv, root)
    (rep / "Log Impor.md").write_text(
        import_log(inv, counts, ver["n_links"], len(ver["broken"]),
                   len(conflicts), len(V.sensitive)), encoding="utf-8")
    (root / "Vault" / "Home.md").write_text(home_note(V, inv, counts), encoding="utf-8")

    ver = verify(V, inv, root)
    summary = {
        "sumber_total": inv["n_files"], "sumber_ok": inv["n_ok"],
        "sumber_gagal": inv["n_failed"], "sumber_dilewati": inv["n_skipped"],
        "sumber_ditunda": inv.get("n_pending", 0),
        "halaman": sum(f["coverage"].get("pages", 0) for f in inv["files"]),
        "sheet": sum(f["coverage"].get("sheets", 0) for f in inv["files"]),
        "slide": sum(f["coverage"].get("slides", 0) for f in inv["files"]),
        "catatan_md": ver["n_md"], "catatan_per_tipe": counts,
        "source_notes": ver["n_source_notes"], "wikilink": ver["n_links"],
        "wikilink_tanpa_target": len(ver["broken"]),
        "contoh_link_rusak": ver["broken"][:15],
        "frontmatter_bermasalah": ver["fm_bad"][:15],
        "unit_tidak_sinkron": ver["unit_mismatch"],
        "konflik": len(conflicts), "temuan_sensitif": len(V.sensitive),
        "catatan_lama_dihapus": pruned,
    }
    (root / ".index" / "build_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
