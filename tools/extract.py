#!/usr/bin/env python
"""
Document Knowledge Builder - Tahap 1..3: Inventarisasi, Ekstraksi, Validasi cakupan.

Membaca semua dokumen di folder sumber (read-only), menulis:
  .index/inventory.json          - inventaris + status + checksum
  .index/extracted/<id>.json     - hasil ekstraksi terstruktur per file
  .index/progress.json           - indeks progres (resume tanpa ulang semua)

Sumber TIDAK PERNAH dimodifikasi. Format lama (doc/xls/ppt) dikonversi ke
salinan sementara di .index/converted/ via Microsoft Office COM.

Pakai: python tools/extract.py --src <folder> [--root <projek>] [--force]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import os
import re
import shutil
import sys
import traceback
import zipfile
from pathlib import Path

SUPPORTED = {
    ".docx": "word", ".docm": "word", ".doc": "word-legacy",
    ".xlsx": "excel", ".xlsm": "excel", ".xls": "excel-legacy",
    ".csv": "csv", ".tsv": "csv",
    ".pptx": "powerpoint", ".pptm": "powerpoint", ".ppt": "powerpoint-legacy",
    ".pdf": "pdf",
    ".txt": "text", ".md": "text",
    ".png": "image", ".jpg": "image", ".jpeg": "image", ".tif": "image",
    ".tiff": "image", ".bmp": "image",
}
OCR_PS1 = Path(__file__).resolve().parent / "win_ocr.ps1"
OCR_ENABLED = True
SKIP_NAMES = {".ds_store", "thumbs.db", "desktop.ini"}
# heuristik halaman PDF hasil scan
SCAN_TEXT_THRESHOLD = 40  # karakter teks bermakna per halaman


def now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def slugify(text: str, maxlen: int = 70) -> str:
    text = re.sub(r"[^\w\s\-.]+", "", text, flags=re.UNICODE).strip()
    text = re.sub(r"\s+", "-", text)
    return text[:maxlen].strip("-.") or "untitled"


# --------------------------------------------------------------------------- #
# DOCX
# --------------------------------------------------------------------------- #
def extract_docx(path: Path) -> dict:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = docx.Document(str(path))
    body = doc.element.body
    blocks, tables, cur_heading = [], [], None
    t_idx = 0
    for child in body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            p = Paragraph(child, doc)
            txt = p.text.strip()
            if not txt:
                continue
            style = (p.style.name if p.style is not None else "") or ""
            lvl = None
            m = re.match(r"Heading (\d)", style)
            if m:
                lvl = int(m.group(1))
            elif style.lower() in ("title",):
                lvl = 0
            if lvl is not None:
                cur_heading = txt
            blocks.append({
                "kind": "heading" if lvl is not None else (
                    "list" if "List" in style else "paragraph"),
                "level": lvl, "style": style, "text": txt,
                "under_heading": cur_heading,
            })
        elif tag == "tbl":
            t_idx += 1
            tb = Table(child, doc)
            rows = [[c.text.strip() for c in r.cells] for r in tb.rows]
            tables.append({"index": t_idx, "under_heading": cur_heading,
                           "n_rows": len(rows), "n_cols": len(rows[0]) if rows else 0,
                           "rows": rows})
            blocks.append({"kind": "table_ref", "level": None, "style": "",
                           "text": f"[tabel {t_idx}]", "under_heading": cur_heading})

    hf = []
    for i, sec in enumerate(doc.sections, 1):
        for label, part in (("header", sec.header), ("footer", sec.footer)):
            t = "\n".join(p.text.strip() for p in part.paragraphs if p.text.strip())
            if t:
                hf.append({"section": i, "type": label, "text": t})

    # komentar + tracked changes langsung dari XML
    comments, tracked = [], []
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if "word/comments.xml" in names:
                import xml.etree.ElementTree as ET
                ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
                root = ET.fromstring(z.read("word/comments.xml"))
                for c in root.findall("w:comment", ns):
                    txt = "".join(t.text or "" for t in c.iter(
                        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"))
                    comments.append({
                        "id": c.get(f"{{{ns['w']}}}id"),
                        "author": c.get(f"{{{ns['w']}}}author"),
                        "date": c.get(f"{{{ns['w']}}}date"),
                        "text": txt.strip()})
            if "word/document.xml" in names:
                import xml.etree.ElementTree as ET
                W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
                root = ET.fromstring(z.read("word/document.xml"))
                for kind, tag in (("insert", "ins"), ("delete", "del")):
                    for el in root.iter(W + tag):
                        txt = "".join(t.text or "" for t in el.iter(W + "t"))
                        txt += "".join(t.text or "" for t in el.iter(W + "delText"))
                        if txt.strip():
                            tracked.append({"type": kind,
                                            "author": el.get(W + "author"),
                                            "date": el.get(W + "date"),
                                            "text": txt.strip()})
    except Exception as e:  # noqa: BLE001
        comments.append({"id": None, "author": None, "date": None,
                         "text": f"[gagal baca comments/tracked: {e}]"})

    cp = doc.core_properties
    return {
        "method": "python-docx + zip/xml (comments, tracked changes)",
        "meta": {"title": cp.title or "", "author": cp.author or "",
                 "created": str(cp.created) if cp.created else "",
                 "modified": str(cp.modified) if cp.modified else "",
                 "n_sections": len(doc.sections)},
        "units": {"kind": "heading", "total": sum(1 for b in blocks if b["kind"] == "heading"),
                  "read": sum(1 for b in blocks if b["kind"] == "heading")},
        "blocks": blocks, "tables": tables, "headers_footers": hf,
        "comments": comments, "tracked_changes": tracked,
        "coverage": {"paragraphs": sum(1 for b in blocks if b["kind"] in ("paragraph", "list")),
                     "headings": sum(1 for b in blocks if b["kind"] == "heading"),
                     "tables": len(tables), "comments": len(comments),
                     "tracked_changes": len(tracked)},
        "issues": [],
    }


# --------------------------------------------------------------------------- #
# XLSX / CSV
# --------------------------------------------------------------------------- #
def col_letter(i: int) -> str:
    from openpyxl.utils import get_column_letter
    return get_column_letter(i)


def extract_xlsx(path: Path) -> dict:
    import openpyxl
    issues = []
    wb_f = openpyxl.load_workbook(str(path), data_only=False, read_only=False)
    wb_v = openpyxl.load_workbook(str(path), data_only=True, read_only=False)
    sheets = []
    for ws in wb_f.worksheets:
        wsv = wb_v[ws.title]
        dim = ws.calculate_dimension()
        rows_f = list(ws.iter_rows(values_only=False))
        formulas, comments, cached_missing = [], [], 0
        grid = []
        for r_f in rows_f:
            row_out = []
            for c in r_f:
                v_cached = wsv.cell(row=c.row, column=c.column).value
                is_formula = isinstance(c.value, str) and c.value.startswith("=")
                if is_formula:
                    formulas.append({"cell": c.coordinate, "formula": c.value,
                                     "cached": v_cached})
                    if v_cached is None:
                        cached_missing += 1
                if c.comment is not None:
                    comments.append({"cell": c.coordinate,
                                     "text": (c.comment.text or "").strip()})
                row_out.append("" if v_cached is None else v_cached)
            grid.append(row_out)
        # buang baris/kolom kosong di ekor
        while grid and all(str(x).strip() == "" for x in grid[-1]):
            grid.pop()
        n_nonempty = sum(1 for r in grid for x in r if str(x).strip() != "")
        header = grid[0] if grid else []
        sheets.append({
            "name": ws.title, "state": ws.sheet_state, "dimension": dim,
            "max_row": ws.max_row, "max_column": ws.max_column,
            "header_row": [str(x) for x in header],
            "rows": [[("" if x is None else x) for x in r] for r in grid],
            "n_rows_data": max(0, len(grid) - 1), "n_nonempty_cells": n_nonempty,
            "formulas": formulas, "n_formulas": len(formulas),
            "formula_cached_missing": cached_missing,
            "cell_comments": comments,
            "defined_names": [],
        })
        if cached_missing:
            issues.append(f"sheet '{ws.title}': {cached_missing} formula tanpa nilai cache "
                          f"- perlu dibuka/dihitung ulang oleh Excel/LibreOffice")
        if ws.sheet_state != "visible":
            issues.append(f"sheet '{ws.title}' berstatus {ws.sheet_state} (tersembunyi)")
    try:
        dn = {k: str(v.value) for k, v in wb_f.defined_names.items()}
    except Exception:  # noqa: BLE001
        dn = {}
    # relasi antar-sheet dari formula
    names = [s["name"] for s in sheets]
    links = []
    for s in sheets:
        for f in s["formulas"]:
            for other in names:
                if other != s["name"] and (f"{other}!" in f["formula"]
                                           or f"'{other}'!" in f["formula"]):
                    links.append({"from": s["name"], "to": other, "cell": f["cell"]})
    return {
        "method": "openpyxl (dua pass: formula + nilai cache)",
        "meta": {"n_sheets": len(sheets), "defined_names": dn},
        "units": {"kind": "sheet", "total": len(sheets), "read": len(sheets)},
        "sheets": sheets, "sheet_links": links,
        "coverage": {"sheets": len(sheets),
                     "cells_nonempty": sum(s["n_nonempty_cells"] for s in sheets),
                     "formulas": sum(s["n_formulas"] for s in sheets),
                     "cell_comments": sum(len(s["cell_comments"]) for s in sheets)},
        "issues": issues,
    }


def extract_csv(path: Path) -> dict:
    raw = path.read_bytes()
    enc = "utf-8"
    try:
        import chardet
        det = chardet.detect(raw[:200000])
        enc = det.get("encoding") or "utf-8"
    except Exception:  # noqa: BLE001
        pass
    text = raw.decode(enc, errors="replace")
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delim = dialect.delimiter
    except Exception:  # noqa: BLE001
        delim = "\t" if path.suffix.lower() == ".tsv" else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    while rows and all(str(x).strip() == "" for x in rows[-1]):
        rows.pop()
    header = rows[0] if rows else []
    return {
        "method": f"csv + chardet (encoding={enc}, delimiter={delim!r})",
        "meta": {"encoding": enc, "delimiter": delim, "n_rows": len(rows)},
        "units": {"kind": "sheet", "total": 1, "read": 1},
        "sheets": [{"name": path.stem, "state": "visible",
                    "dimension": f"A1:{col_letter(max(1, len(header)))}{max(1, len(rows))}",
                    "max_row": len(rows), "max_column": len(header),
                    "header_row": [str(x) for x in header], "rows": rows,
                    "n_rows_data": max(0, len(rows) - 1),
                    "n_nonempty_cells": sum(1 for r in rows for x in r if str(x).strip()),
                    "formulas": [], "n_formulas": 0, "formula_cached_missing": 0,
                    "cell_comments": [], "defined_names": []}],
        "sheet_links": [],
        "coverage": {"sheets": 1, "rows": len(rows)},
        "issues": [],
    }


# --------------------------------------------------------------------------- #
# PPTX
# --------------------------------------------------------------------------- #
def extract_pptx(path: Path, media_dir: Path) -> dict:
    from pptx import Presentation
    from pptx.util import Emu

    prs = Presentation(str(path))
    slides, issues = [], []
    for i, slide in enumerate(prs.slides, 1):
        title = ""
        try:
            if slide.shapes.title is not None:
                title = (slide.shapes.title.text or "").strip()
        except Exception:  # noqa: BLE001
            pass
        texts, tables, charts, images = [], [], [], []

        def walk(shapes):
            for sh in shapes:
                try:
                    if sh.shape_type == 6 and hasattr(sh, "shapes"):  # GROUP
                        walk(sh.shapes)
                        continue
                except Exception:  # noqa: BLE001
                    pass
                try:
                    if sh.has_text_frame:
                        for para in sh.text_frame.paragraphs:
                            t = "".join(r.text for r in para.runs).strip()
                            if t:
                                texts.append({"level": para.level, "text": t,
                                              "shape": sh.name})
                except Exception:  # noqa: BLE001
                    pass
                try:
                    if sh.has_table:
                        rows = [[c.text.strip() for c in r.cells] for r in sh.table.rows]
                        tables.append({"shape": sh.name, "n_rows": len(rows),
                                       "n_cols": len(rows[0]) if rows else 0,
                                       "rows": rows})
                except Exception:  # noqa: BLE001
                    pass
                try:
                    if sh.has_chart:
                        ch = sh.chart
                        cats = [str(c) for c in ch.plots[0].categories] if ch.plots else []
                        series = [{"name": s.name, "values": list(s.values)}
                                  for p in ch.plots for s in p.series]
                        charts.append({"shape": sh.name, "type": str(ch.chart_type),
                                       "categories": cats, "series": series})
                except Exception:  # noqa: BLE001
                    pass
                try:
                    if sh.shape_type == 13 or getattr(sh, "image", None) is not None:
                        img = sh.image
                        fn = f"{slugify(path.stem)}_slide{i:03d}_{slugify(sh.name)}.{img.ext}"
                        out = media_dir / fn
                        media_dir.mkdir(parents=True, exist_ok=True)
                        out.write_bytes(img.blob)
                        images.append({"shape": sh.name, "file": str(out),
                                       "ext": img.ext, "size_bytes": len(img.blob),
                                       "alt": (sh._element._nvXxPr.cNvPr.get("descr") or "")
                                       if hasattr(sh, "_element") else ""})
                except Exception:  # noqa: BLE001
                    pass
        walk(slide.shapes)
        notes = ""
        try:
            if slide.has_notes_slide:
                notes = (slide.notes_slide.notes_text_frame.text or "").strip()
        except Exception:  # noqa: BLE001
            pass
        if not texts and not tables and not charts and images:
            issues.append(f"slide {i}: hanya berisi gambar - makna bergantung visual, "
                          f"perlu peninjauan gambar")
        slides.append({"number": i, "layout": slide.slide_layout.name,
                       "title": title, "texts": texts, "tables": tables,
                       "charts": charts, "images": images, "notes": notes})
    cp = prs.core_properties
    return {
        "method": "python-pptx (teks, tabel, data grafik, catatan pembicara, ekspor gambar)",
        "meta": {"title": cp.title or "", "author": cp.author or "",
                 "modified": str(cp.modified) if cp.modified else "",
                 "n_slides": len(slides)},
        "units": {"kind": "slide", "total": len(prs.slides._sldIdLst),
                  "read": len(slides)},
        "slides": slides,
        "coverage": {"slides": len(slides),
                     "text_lines": sum(len(s["texts"]) for s in slides),
                     "tables": sum(len(s["tables"]) for s in slides),
                     "charts": sum(len(s["charts"]) for s in slides),
                     "images": sum(len(s["images"]) for s in slides),
                     "notes": sum(1 for s in slides if s["notes"])},
        "issues": issues,
    }


# --------------------------------------------------------------------------- #
# PDF
# --------------------------------------------------------------------------- #
def extract_pdf(path: Path, media_dir: Path) -> dict:
    import pymupdf
    issues = []
    try:
        doc = pymupdf.open(str(path))
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"tidak dapat membuka PDF: {e}") from e
    if doc.needs_pass:
        doc.close()
        raise RuntimeError("PDF terenkripsi / butuh kata sandi")
    pages, n_scan = [], 0
    for pno in range(doc.page_count):
        page = doc.load_page(pno)
        text = page.get_text("text").strip()
        tables = []
        try:
            tf = page.find_tables()
            for ti, t in enumerate(tf.tables, 1):
                tables.append({"index": ti, "rows": t.extract()})
        except Exception as e:  # noqa: BLE001
            issues.append(f"halaman {pno+1}: deteksi tabel gagal ({e})")
        imgs = page.get_images(full=True)
        is_scan = len(re.sub(r"\s", "", text)) < SCAN_TEXT_THRESHOLD and bool(imgs)
        render = ""
        ocr = None
        if is_scan:
            n_scan += 1
            media_dir.mkdir(parents=True, exist_ok=True)
            out = media_dir / f"{slugify(path.stem)}_p{pno+1:04d}.png"
            page.get_pixmap(dpi=200).save(str(out))
            render = str(out)
            ocr = run_ocr(out)
            if ocr["ok"]:
                issues.append(f"halaman {pno+1}: hasil scan (teks asli {len(text)} char) - "
                              f"dibaca via OCR {ocr.get('language','')}, "
                              f"{ocr.get('n_lines',0)} baris [OCR perlu verifikasi]")
            else:
                issues.append(f"halaman {pno+1}: hasil scan dan OCR GAGAL "
                              f"({ocr.get('error','')}) - render tersimpan {out.name}, "
                              f"perlu pembacaan manual")
        pages.append({"number": pno + 1, "n_chars": len(text), "text": text,
                      "tables": tables, "n_images": len(imgs),
                      "likely_scan": is_scan, "render": render, "ocr": ocr,
                      "ocr_text": (ocr or {}).get("text", "")})
    meta = dict(doc.metadata or {})
    n_pages = doc.page_count
    toc = doc.get_toc() or []
    doc.close()
    return {
        "method": "pymupdf (teks per halaman + find_tables; render 200dpi untuk halaman scan)",
        "meta": {**{k: str(v) for k, v in meta.items()}, "n_pages": n_pages},
        "units": {"kind": "page", "total": n_pages, "read": len(pages)},
        "toc": [{"level": l, "title": t, "page": p} for l, t, p in toc],
        "pages": pages,
        "coverage": {"pages": n_pages, "pages_with_text": sum(1 for p in pages if p["n_chars"] > 0),
                     "pages_empty": sum(1 for p in pages if p["n_chars"] == 0),
                     "pages_likely_scan": n_scan,
                     "pages_ocr_ok": sum(1 for p in pages
                                         if (p.get("ocr") or {}).get("ok")),
                     "tables": sum(len(p["tables"]) for p in pages)},
        "issues": issues,
    }


def run_ocr(image: Path) -> dict:
    """OCR via Windows.Media.Ocr (WinRT). Hasil selalu berlabel perlu verifikasi."""
    import subprocess
    if not OCR_ENABLED:
        return {"ok": False, "error": "OCR dimatikan (--no-ocr)", "text": "", "n_lines": 0}
    if not OCR_PS1.exists():
        return {"ok": False, "error": "win_ocr.ps1 tidak ditemukan", "text": "", "n_lines": 0}
    try:
        cp = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(OCR_PS1), "-ImagePath", str(image)],
            capture_output=True, text=True, timeout=180,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = (cp.stdout or "").strip()
        if cp.returncode != 0 or not out.startswith("{"):
            return {"ok": False, "error": (cp.stderr or out or "unknown")[:400],
                    "text": "", "n_lines": 0}
        j = json.loads(out)
        return {"ok": True, "engine": "Windows.Media.Ocr",
                "language": j.get("engine_language", ""),
                "n_lines": j.get("n_lines", 0), "text": j.get("text", "")}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "text": "", "n_lines": 0}


def extract_image(path: Path) -> dict:
    ocr = run_ocr(path)
    issues = []
    if ocr["ok"]:
        issues.append(f"teks berasal dari OCR ({ocr.get('language','')}) "
                      f"[OCR perlu verifikasi]")
    else:
        issues.append(f"OCR gagal: {ocr.get('error','')}")
    return {"method": f"Windows.Media.Ocr OCR pada berkas gambar",
            "meta": {"ocr_language": ocr.get("language", ""), "n_pages": 1},
            "units": {"kind": "page", "total": 1, "read": 1},
            "pages": [{"number": 1, "n_chars": len(ocr.get("text", "")),
                       "text": ocr.get("text", ""), "tables": [], "n_images": 1,
                       "likely_scan": True, "render": str(path),
                       "ocr": ocr}],
            "coverage": {"pages": 1, "pages_with_text": 1 if ocr.get("text") else 0,
                         "pages_empty": 0 if ocr.get("text") else 1,
                         "pages_likely_scan": 1, "pages_ocr_ok": 1 if ocr["ok"] else 0,
                         "tables": 0},
            "issues": issues}


def extract_text(path: Path) -> dict:
    raw = path.read_bytes()
    enc = "utf-8"
    try:
        import chardet
        enc = chardet.detect(raw[:200000]).get("encoding") or "utf-8"
    except Exception:  # noqa: BLE001
        pass
    text = raw.decode(enc, errors="replace")
    lines = text.splitlines()
    return {"method": f"plain text (encoding={enc})",
            "meta": {"encoding": enc, "n_lines": len(lines)},
            "units": {"kind": "line", "total": len(lines), "read": len(lines)},
            "blocks": [{"kind": "paragraph", "level": None, "style": "", "text": l.strip(),
                        "under_heading": None} for l in lines if l.strip()],
            "tables": [], "headers_footers": [], "comments": [], "tracked_changes": [],
            "coverage": {"lines": len(lines)}, "issues": []}


# --------------------------------------------------------------------------- #
# Konversi format lama via COM (sumber tetap read-only)
# --------------------------------------------------------------------------- #
def convert_legacy(path: Path, conv_dir: Path) -> tuple[Path, str]:
    ext = path.suffix.lower()
    conv_dir.mkdir(parents=True, exist_ok=True)
    target_ext = {".doc": ".docx", ".xls": ".xlsx", ".ppt": ".pptx"}[ext]
    out = conv_dir / (slugify(path.stem) + target_ext)
    if out.exists():
        return out, "salinan konversi sudah ada"
    src = str(path.resolve())
    dst = str(out.resolve())
    import win32com.client as win32
    if ext == ".doc":
        app = win32.DispatchEx("Word.Application")
        app.Visible = False
        try:
            d = app.Documents.Open(src, ReadOnly=True, AddToRecentFiles=False)
            d.SaveAs2(dst, FileFormat=16)  # wdFormatDocumentDefault (docx)
            d.Close(SaveChanges=0)
        finally:
            app.Quit()
        return out, "Word COM SaveAs2 -> docx (sumber ReadOnly)"
    if ext == ".xls":
        app = win32.DispatchEx("Excel.Application")
        app.Visible = False
        app.DisplayAlerts = False
        try:
            wb = app.Workbooks.Open(src, ReadOnly=True, AddToMru=False)
            wb.SaveAs(dst, FileFormat=51)  # xlOpenXMLWorkbook
            wb.Close(SaveChanges=0)
        finally:
            app.Quit()
        return out, "Excel COM SaveAs -> xlsx (sumber ReadOnly)"
    app = win32.DispatchEx("PowerPoint.Application")
    try:
        pres = app.Presentations.Open(src, ReadOnly=True, WithWindow=False)
        pres.SaveAs(dst, 24)  # ppSaveAsOpenXMLPresentation
        pres.Close()
    finally:
        app.Quit()
    return out, "PowerPoint COM SaveAs -> pptx (sumber ReadOnly)"


# --------------------------------------------------------------------------- #
# Orkestrasi
# --------------------------------------------------------------------------- #
def dispatch(path: Path, kind: str, media_dir: Path, conv_dir: Path):
    note = ""
    real = path
    if kind.endswith("-legacy"):
        real, note = convert_legacy(path, conv_dir)
        kind = kind.replace("-legacy", "")
    if kind == "word":
        data = extract_docx(real)
    elif kind == "excel":
        data = extract_xlsx(real)
    elif kind == "csv":
        data = extract_csv(real)
    elif kind == "powerpoint":
        data = extract_pptx(real, media_dir)
    elif kind == "pdf":
        data = extract_pdf(real, media_dir)
    elif kind == "text":
        data = extract_text(real)
    elif kind == "image":
        data = extract_image(real)
    else:
        raise RuntimeError(f"format tidak didukung: {kind}")
    if note:
        data["method"] += f" | konversi: {note}"
        data["converted_from"] = str(path)
        data["converted_path"] = str(real)
    return kind, data


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="folder sumber dokumen (read-only)")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]),
                    help="root projek obsidian")
    ap.add_argument("--force", action="store_true", help="ekstraksi ulang semua")
    ap.add_argument("--batch-size", type=int, default=0,
                    help="proses maksimal N berkas baru/berubah per jalan (0 = semua)")
    ap.add_argument("--no-ocr", action="store_true",
                    help="lewati OCR halaman scan (halaman tetap dirender)")
    args = ap.parse_args(argv)
    global OCR_ENABLED
    OCR_ENABLED = not args.no_ocr

    root = Path(args.root).resolve()
    src = Path(args.src).resolve()
    idx_dir = root / ".index"
    ext_dir = idx_dir / "extracted"
    media_dir = root / "Vault" / "Attachments" / "extracted-media"
    conv_dir = idx_dir / "converted"
    for d in (idx_dir, ext_dir):
        d.mkdir(parents=True, exist_ok=True)

    prog_path = idx_dir / "progress.json"
    progress = json.loads(prog_path.read_text("utf-8")) if prog_path.exists() else {}

    files = []
    if src.is_file():
        files = [src]
    else:
        for p in sorted(src.rglob("*")):
            if p.is_file() and p.name.lower() not in SKIP_NAMES and not p.name.startswith("~$"):
                files.append(p)

    inventory, by_hash = [], {}
    stem_groups: dict[str, list[str]] = {}
    # urutkan agar berkas bertanda "copy/salinan" diproses setelah kandidat aslinya,
    # sehingga yang ditandai duplikat adalah salinannya, bukan berkas asli
    files.sort(key=lambda q: (1 if re.search(r"(copy|salinan)", q.stem, re.I) else 0,
                              str(q).lower()))
    for p in files:
        ext = p.suffix.lower()
        kind = SUPPORTED.get(ext)
        st = p.stat()
        fid = hashlib.sha1(str(p.relative_to(src if src.is_dir() else src.parent))
                           .encode("utf-8")).hexdigest()[:12]
        rec = {
            "id": fid,
            "name": p.name,
            "rel_path": str(p.relative_to(src if src.is_dir() else src.parent)).replace("\\", "/"),
            "abs_path": str(p),
            "ext": ext,
            "format": kind or "unsupported",
            "size_bytes": st.st_size,
            "modified": dt.datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec="seconds"),
            "checksum_sha256": sha256(p),
            "status": "pending",
            "method": "",
            "units": {},
            "coverage": {},
            "issues": [],
            "duplicate_of": None,
            "version_group": None,
        }
        if not kind:
            rec["status"] = "skipped"
            rec["issues"].append(f"format {ext or '(tanpa ekstensi)'} tidak didukung pipeline")
        h = rec["checksum_sha256"]
        if h in by_hash:
            rec["duplicate_of"] = by_hash[h]
            rec["issues"].append(f"duplikat identik (checksum sama) dengan id {by_hash[h]}")
        else:
            by_hash[h] = fid
        # normalisasi nama untuk deteksi versi: hanya buang penanda versi eksplisit,
        # jangan buang angka tanggal (mis. "...-2026-02-12")
        base = p.stem
        base = re.sub(r"\s*[-_(]*\s*(copy|salinan)\s*\(?\d*\)?\s*$", "", base, flags=re.I)
        base = re.sub(r"[\s_\-]*\b(v\d+(\.\d+)*|rev(isi)?[\s_-]*\d*|final|draft|fix|"
                      r"update|terbaru|new|old|lama|baru)\b\s*$", "", base, flags=re.I)
        base = re.sub(r"[^a-zA-Z0-9]+", "-", base).strip("-").lower()
        rec["version_group"] = base
        stem_groups.setdefault(base, []).append(fid)
        inventory.append(rec)

    for rec in inventory:
        g = stem_groups.get(rec["version_group"], [])
        if len(g) > 1:
            rec["issues"].append(
                "kemungkinan versi berbeda dari dokumen yang sama (grup: "
                + ", ".join(x for x in g if x != rec["id"]) + ") - TIDAK digabung otomatis")

    processed_new = 0
    deferred = 0
    for rec in inventory:
        if rec["status"] == "skipped":
            print(f"SKIP  {rec['name']}: {rec['issues'][-1] if rec['issues'] else ''}")
            continue
        prev = progress.get(rec["id"])
        out_json = ext_dir / f"{rec['id']}.json"
        if (not args.force and prev and prev.get("checksum") == rec["checksum_sha256"]
                and out_json.exists()):
            data = json.loads(out_json.read_text("utf-8"))
            rec.update({"status": prev.get("status", "ok"), "method": data.get("method", ""),
                        "units": data.get("units", {}), "coverage": data.get("coverage", {})})
            rec["issues"] += data.get("issues", [])
            print(f"CACHE {rec['name']}")
            continue
        if args.batch_size and processed_new >= args.batch_size:
            rec["status"] = "pending"
            rec["issues"].append("belum diproses pada batch ini - jalankan ulang "
                                 "perintah yang sama untuk melanjutkan")
            deferred += 1
            print(f"DEFER {rec['name']} (batas batch {args.batch_size} tercapai)")
            continue
        try:
            kind, data = dispatch(Path(rec["abs_path"]), rec["format"], media_dir, conv_dir)
            data["source"] = {k: rec[k] for k in
                              ("id", "name", "rel_path", "abs_path", "ext", "format",
                               "size_bytes", "modified", "checksum_sha256")}
            data["extracted_at"] = now_iso()
            out_json.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str),
                                encoding="utf-8")
            rec.update({"status": "ok", "method": data["method"],
                        "units": data.get("units", {}), "coverage": data.get("coverage", {})})
            rec["issues"] += data.get("issues", [])
            progress[rec["id"]] = {"checksum": rec["checksum_sha256"], "status": "ok",
                                   "at": data["extracted_at"], "json": str(out_json)}
            print(f"OK    {rec['name']}  {rec['units'].get('kind','')}="
                  f"{rec['units'].get('total','?')}  {len(data.get('issues',[]))} issue")
            processed_new += 1
        except Exception as e:  # noqa: BLE001
            rec["status"] = "failed"
            rec["issues"].append(f"GAGAL ekstraksi: {type(e).__name__}: {e}")
            progress[rec["id"]] = {"checksum": rec["checksum_sha256"], "status": "failed",
                                   "at": now_iso(), "error": str(e)}
            print(f"FAIL  {rec['name']}: {type(e).__name__}: {e}", file=sys.stderr)
            traceback.print_exc(file=sys.stderr)
            processed_new += 1
        prog_path.write_text(json.dumps(progress, ensure_ascii=False, indent=1), encoding="utf-8")

    inv = {"source_dir": str(src), "generated_at": now_iso(),
           "n_files": len(inventory),
           "n_ok": sum(1 for r in inventory if r["status"] == "ok"),
           "n_failed": sum(1 for r in inventory if r["status"] == "failed"),
           "n_skipped": sum(1 for r in inventory if r["status"] == "skipped"),
           "n_pending": sum(1 for r in inventory if r["status"] == "pending"),
           "files": inventory}
    (idx_dir / "inventory.json").write_text(
        json.dumps(inv, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nInventaris: {inv['n_files']} file | ok={inv['n_ok']} "
          f"failed={inv['n_failed']} skipped={inv['n_skipped']} "
          f"pending={inv['n_pending']}")
    if inv["n_pending"]:
        print(f"CATATAN: {inv['n_pending']} berkas ditunda karena --batch-size; "
              f"jalankan ulang perintah yang sama untuk melanjutkan.")
    print(f"-> {idx_dir/'inventory.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
