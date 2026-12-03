#!/usr/bin/env python
"""Buat berkas uji (fixture) nyata untuk memvalidasi pipeline ekstraksi.

Semua berkas ditulis ke folder uji tersendiri dan diberi label FIXTURE.
Tidak menyentuh dokumen pengguna.
"""
from __future__ import annotations

import sys
from pathlib import Path

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "Inbox-Sumber/_contoh-uji").resolve()
OUT.mkdir(parents=True, exist_ok=True)


def make_docx() -> None:
    import docx
    d = docx.Document()
    d.core_properties.title = "Kebijakan Pengelolaan Dokumen Digital"
    d.core_properties.author = "Bagian Tata Usaha"
    d.add_heading("Kebijakan Pengelolaan Dokumen Digital", 0)
    d.add_heading("1. Ruang Lingkup", 1)
    d.add_paragraph(
        "Kebijakan ini berlaku untuk seluruh dokumen digital unit kerja, mencakup "
        "dokumen naskah, lembar kerja, dan bahan paparan. Dokumen fisik hasil pindai "
        "wajib disertai berkas digital pendamping.")
    d.add_heading("2. Klasifikasi Dokumen", 1)
    d.add_paragraph("Dokumen diklasifikasikan menjadi tiga tingkat:", style="Normal")
    for t in ("Publik: dapat diakses seluruh pegawai.",
              "Internal: hanya untuk unit kerja terkait.",
              "Terbatas: memerlukan persetujuan pimpinan."):
        d.add_paragraph(t, style="List Bullet")
    d.add_heading("3. Retensi", 1)
    d.add_paragraph(
        "Masa retensi dokumen internal adalah 5 tahun sejak tanggal penerbitan. "
        "Setelah masa retensi berakhir, dokumen dipindahkan ke arsip dingin.")
    t = d.add_table(rows=4, cols=3)
    hdr = ("Klasifikasi", "Masa Retensi", "Penanggung Jawab")
    for i, h in enumerate(hdr):
        t.rows[0].cells[i].text = h
    rows = (("Publik", "3 tahun", "Humas"),
            ("Internal", "5 tahun", "Tata Usaha"),
            ("Terbatas", "10 tahun", "Sekretaris Pimpinan"))
    for r, row in enumerate(rows, 1):
        for c, val in enumerate(row):
            t.rows[r].cells[c].text = val
    d.add_heading("4. Prosedur Unggah", 1)
    for i, s in enumerate((
            "Beri nama berkas dengan pola unit-topik-tanggal.",
            "Unggah ke folder unit kerja pada penyimpanan bersama.",
            "Catat pada daftar induk dokumen dalam waktu 2 hari kerja.",
            "Mintakan verifikasi kepada pengelola arsip."), 1):
        d.add_paragraph(f"{i}. {s}")
    d.sections[0].footer.paragraphs[0].text = "Dokumen Internal - Revisi 1 - 2026"
    d.save(str(OUT / "Kebijakan-Pengelolaan-Dokumen-Digital.docx"))


def make_xlsx() -> None:
    import openpyxl
    from openpyxl.comments import Comment
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rekap"
    ws.append(["Unit", "Jumlah Dokumen", "Sudah Diklasifikasi", "Persentase"])
    data = [("Tata Usaha", 420, 380), ("Kurikulum", 265, 200),
            ("Kesiswaan", 190, 190), ("Sarana", 145, 96)]
    for r, (u, tot, done) in enumerate(data, start=2):
        ws.cell(row=r, column=1, value=u)
        ws.cell(row=r, column=2, value=tot)
        ws.cell(row=r, column=3, value=done)
        ws.cell(row=r, column=4, value=f"=C{r}/B{r}")
    ws.cell(row=6, column=1, value="Total")
    ws.cell(row=6, column=2, value="=SUM(B2:B5)")
    ws.cell(row=6, column=3, value="=SUM(C2:C5)")
    ws.cell(row=6, column=4, value="=C6/B6")
    ws["B2"].comment = Comment("Angka per 31 Maret 2026, sumber daftar induk.", "Auditor")

    ws2 = wb.create_sheet("Target")
    ws2.append(["Indikator", "Satuan", "Target 2026", "Periode"])
    ws2.append(["Dokumen terklasifikasi", "persen", 0.95, "Tahunan"])
    ws2.append(["Waktu unggah", "hari kerja", 2, "Per dokumen"])
    ws2.append(["Capaian saat ini", "persen", "=Rekap!D6", "Maret 2026"])

    ws3 = wb.create_sheet("Catatan")
    ws3.append(["Catatan"])
    ws3.append(["Data Sarana belum final, menunggu stok opname."])
    wb.save(str(OUT / "Rekap-Klasifikasi-Dokumen-2026.xlsx"))


def make_csv() -> None:
    p = OUT / "Daftar-Unit-Kerja.csv"
    p.write_text(
        "kode_unit;nama_unit;penanggung_jawab;email_kontak\n"
        "TU;Tata Usaha;Kepala Tata Usaha;tu@contoh.sch.id\n"
        "KUR;Kurikulum;Wakil Kepala Kurikulum;kurikulum@contoh.sch.id\n"
        "KSW;Kesiswaan;Wakil Kepala Kesiswaan;kesiswaan@contoh.sch.id\n"
        "SAR;Sarana dan Prasarana;Wakil Kepala Sarana;sarana@contoh.sch.id\n",
        encoding="utf-8")


def make_pptx() -> None:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches, Pt
    prs = Presentation()
    prs.core_properties.title = "Paparan Program Tata Kelola Dokumen 2026"

    s = prs.slides.add_slide(prs.slide_layouts[0])
    s.shapes.title.text = "Program Tata Kelola Dokumen 2026"
    s.placeholders[1].text = "Bagian Tata Usaha - Rapat Pimpinan Maret 2026"
    s.notes_slide.notes_text_frame.text = (
        "Sampaikan bahwa program ini kelanjutan kebijakan revisi 1.")

    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Tiga Sasaran Utama"
    tf = s.placeholders[1].text_frame
    tf.text = "Klasifikasi seluruh dokumen aktif"
    for t in ("Digitalisasi arsip pindai prioritas",
              "Satu daftar induk dokumen untuk semua unit"):
        tf.add_paragraph().text = t
    s.notes_slide.notes_text_frame.text = (
        "Sasaran ketiga adalah keputusan rapat 12 Februari 2026.")

    s = prs.slides.add_slide(prs.slide_layouts[5])
    s.shapes.title.text = "Capaian Klasifikasi per Unit"
    cd = CategoryChartData()
    cd.categories = ["Tata Usaha", "Kurikulum", "Kesiswaan", "Sarana"]
    cd.add_series("Persen terklasifikasi", (90.5, 75.5, 100.0, 66.2))
    s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.8), Inches(1.8),
                       Inches(8), Inches(4.5), cd)
    s.notes_slide.notes_text_frame.text = "Angka dibulatkan dari lembar Rekap."

    s = prs.slides.add_slide(prs.slide_layouts[5])
    s.shapes.title.text = "Jadwal dan Penanggung Jawab"
    rows, cols = 4, 3
    tbl = s.shapes.add_table(rows, cols, Inches(0.8), Inches(1.8),
                             Inches(8), Inches(2.5)).table
    vals = [("Tahap", "Tenggat", "Penanggung Jawab"),
            ("Inventarisasi", "April 2026", "Tata Usaha"),
            ("Digitalisasi", "Juli 2026", "Sarana"),
            ("Audit mutu", "Oktober 2026", "Sekretaris Pimpinan")]
    for r in range(rows):
        for c in range(cols):
            cell = tbl.cell(r, c)
            cell.text = vals[r][c]
            cell.text_frame.paragraphs[0].runs[0].font.size = Pt(14)
    s.notes_slide.notes_text_frame.text = "Tenggat digitalisasi masih dibahas."
    prs.save(str(OUT / "Paparan-Program-Tata-Kelola-Dokumen-2026.pptx"))


def make_pdf_text() -> None:
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 70), "Notulen Rapat Pimpinan", fontsize=18)
    body = (
        "Tanggal: 12 Februari 2026\n"
        "Tempat: Ruang Rapat Utama\n\n"
        "Keputusan 1: Menetapkan satu daftar induk dokumen untuk seluruh unit kerja,\n"
        "berlaku sejak 1 April 2026.\n\n"
        "Keputusan 2: Masa retensi dokumen internal ditetapkan 7 tahun, lebih panjang\n"
        "dari ketentuan kebijakan sebelumnya.\n\n"
        "Keputusan 3: Audit mutu dokumen dilaksanakan setiap Oktober."
    )
    page.insert_textbox(pymupdf.Rect(60, 100, 540, 400), body, fontsize=11)
    page2 = doc.new_page()
    page2.insert_text((60, 70), "Lampiran: Tindak Lanjut", fontsize=15)
    page2.insert_textbox(
        pymupdf.Rect(60, 100, 540, 400),
        "1. Tata Usaha menyusun format daftar induk sebelum 20 Maret 2026.\n"
        "2. Setiap unit menunjuk satu petugas arsip.\n"
        "3. Sarana melaporkan kebutuhan pemindai pada rapat berikutnya.",
        fontsize=11)
    doc.set_metadata({"title": "Notulen Rapat Pimpinan 12 Februari 2026",
                      "author": "Sekretaris Pimpinan"})
    doc.save(str(OUT / "Notulen-Rapat-Pimpinan-2026-02-12.pdf"))
    doc.close()


def make_pdf_scan() -> None:
    """PDF berisi gambar halaman (tanpa lapisan teks) - mensimulasikan hasil pindai."""
    import pymupdf
    img = pymupdf.open()
    p = img.new_page()
    p.insert_text((60, 90), "SURAT EDARAN NOMOR 07/2026", fontsize=16)
    p.insert_textbox(pymupdf.Rect(60, 120, 540, 400),
                     "Seluruh unit kerja wajib menyerahkan rekap dokumen\n"
                     "paling lambat 30 April 2026.", fontsize=12)
    pix = p.get_pixmap(dpi=150)
    img.close()
    out = pymupdf.open()
    page = out.new_page(width=pix.width * 0.75, height=pix.height * 0.75)
    page.insert_image(page.rect, pixmap=pix)
    out.save(str(OUT / "Surat-Edaran-07-2026-scan.pdf"))
    out.close()


if __name__ == "__main__":
    make_docx()
    make_xlsx()
    make_csv()
    make_pptx()
    make_pdf_text()
    make_pdf_scan()
    for f in sorted(OUT.iterdir()):
        print(f"{f.name:55s} {f.stat().st_size:>9,} bytes")
