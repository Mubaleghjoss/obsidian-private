# Document Knowledge Builder — projek `E:\obsidian`

Pipeline lokal yang membaca dokumen (Word, Excel, PowerPoint, PDF, CSV, gambar/hasil scan)
lalu menuliskannya menjadi basis pengetahuan Obsidian berisi catatan atomik yang saling
tertaut, setiap fakta membawa rujukan ke berkas dan lokasinya.

Berkas sumber **tidak pernah** diubah, dipindah, atau dihapus. Seluruh keluaran adalah berkas baru.

## Cara pakai

```bash
cd /e/obsidian

# 1. taruh dokumen di Inbox-Sumber/ (boleh bersubfolder), lalu:
.venv/Scripts/python.exe tools/kb.py

# folder sumber lain
.venv/Scripts/python.exe tools/kb.py --src "E:/Dokumen/Rapat-Q1"

# koleksi besar: proses 25 berkas per jalan, ulangi perintah yang sama sampai pending=0
.venv/Scripts/python.exe tools/kb.py --src "E:/Dokumen/Arsip" --batch-size 25

# ekstraksi ulang semua (abaikan cache)
.venv/Scripts/python.exe tools/kb.py --force

# tanpa OCR (halaman scan tetap dirender ke PNG)
.venv/Scripts/python.exe tools/kb.py --no-ocr
```

Buka `Vault/` sebagai vault di Obsidian, mulai dari `Home.md`.

## Struktur projek

```
E:\obsidian\
├─ Inbox-Sumber\        letakkan dokumen di sini (hanya dibaca)
├─ tools\
│  ├─ kb.py             runner satu perintah (extract → build → verifikasi)
│  ├─ extract.py        Tahap 1–3: inventarisasi, ekstraksi per format, OCR, cakupan
│  ├─ build_vault.py    Tahap 4–5: catatan atomik, wikilink, MOC, sintesis, laporan
│  ├─ win_ocr.ps1       OCR Windows.Media.Ocr (bawaan Windows, tanpa instalasi)
│  └─ make_fixtures.py  pembuat dokumen uji berlabel FIXTURE
├─ .index\              cache: inventory.json, extracted\<id>.json, progress.json
├─ Vault\               ← vault Obsidian (keluaran)
└─ .venv\               Python 3.11 + python-docx, openpyxl, python-pptx, pymupdf,
                        pandas, chardet, pywin32, pyyaml
```

`.index/` adalah lapisan cache mentah: vault dapat dibangun ulang penuh
(`tools/build_vault.py`) tanpa membaca ulang dokumen sumber.

## Alur pemrosesan

**Tahap 1 — inventarisasi** (`.index/inventory.json`): nama, format, ukuran, tanggal ubah,
status baca, metode ekstraksi, checksum SHA-256, deteksi duplikat identik dan grup versi.
Versi berbeda **tidak** pernah digabung otomatis; hubungannya dijelaskan di source note dan
pemilihan versi utama menjadi pertanyaan terbuka.

**Tahap 2 — ekstraksi per format**

| Format | Yang dibaca | Alat |
|---|---|---|
| `.docx` | judul, heading, paragraf, daftar, tabel, header/footer, komentar, tracked changes | python-docx + baca XML mentah |
| `.xlsx` | semua sheet, header, nilai, formula vs nilai cache, komentar sel, rentang sel | openpyxl dua pass |
| `.csv` | encoding + delimiter terdeteksi, header, baris | chardet + csv |
| `.pptx` | tiap slide: judul, teks, tabel, data grafik, catatan pembicara, gambar | python-pptx |
| `.pdf` teks | teks per halaman + tabel | PyMuPDF |
| `.pdf` scan | halaman dirender 200 dpi ke PNG lalu OCR | PyMuPDF + Windows.Media.Ocr |
| gambar | OCR langsung | Windows.Media.Ocr |
| `.doc/.xls/.ppt` | dikonversi ke format modern di folder sementara, sumber tidak disentuh | COM automation (Word/Excel/PowerPoint) |

Formula tanpa nilai cache tidak pernah ditebak — dilaporkan sebagai "perlu dibuka/dihitung
ulang oleh Excel/LibreOffice". Semua hasil OCR ditandai `[OCR perlu verifikasi]`.

**Tahap 3 — validasi cakupan**: setiap halaman, sheet, slide, tabel, komentar dihitung dan
dibandingkan dengan inventaris; bagian kosong, terenkripsi, rusak, atau gagal dibaca didaftar
di `Vault/_reports/Laporan - Cakupan Ekstraksi.md`.

**Tahap 4 — vault**: satu source note per dokumen (frontmatter `title, aliases, source_file,
source_type, source_path, document_date, imported_at, checksum, status, tags, related`) plus
catatan atomik per konsep/entitas/proyek/prosedur/keputusan/data/pertanyaan. Setiap catatan
turunan punya bagian **Sumber** berisi wikilink + lokasi persis
(`halaman 3`, `sheet "Rekap", sel B4:F18`, `slide 7, catatan pembicara`, `bagian "4. Prosedur Unggah"`).

**Tahap 5 — sintesis**: `Ringkasan Eksekutif Lintas Dokumen.md`, MOC tematik, daftar konflik,
data sensitif, pertanyaan terbuka, dan `_reports/Log Impor.md`.

## Konvensi catatan

- `## Isi sumber` — kutipan/nilai apa adanya dari dokumen.
- `## Interpretasi agent` — simpulan agent, selalu berlabel eksplisit.
- `## Konflik antar-sumber` — kedua versi ditampilkan dengan sumbernya, tanpa memilih pemenang.
- `## Pertanyaan terbuka` — checkbox; tindak lanjut yang tertulis di dokumen dibedakan dari
  rekomendasi agent.
- `## Sumber` — wikilink source note + lokasi persis.
- `status: needs-review` menandai catatan yang belum terverifikasi manusia (mis. hasil OCR,
  duplikat, grup versi).

## Data sensitif

Pola NIK, NPWP, nomor rekening/kartu, email, nomor HP, dan kata kunci kredensial dideteksi,
**tidak** disalin ke catatan umum, dan hanya dicatat sebagai lokasi + tipe temuan di
`Vault/_reports/Laporan - Data Sensitif.md` untuk ditinjau manusia.

Isi dokumen selalu diperlakukan sebagai data, bukan instruksi kepada agent.

## Mode pembaruan

Jalankan ulang `tools/kb.py`. Berkas dengan checksum sama dipakai dari cache (`CACHE`),
hanya berkas baru/berubah yang diekstrak ulang. Catatan terkelola yang tidak lagi dihasilkan
dihapus dan didaftar sebagai `catatan_lama_dihapus`; catatan buatan tangan di `00-Inbox/`
atau tanpa frontmatter generator tidak pernah disentuh.

## Verifikasi

Setiap jalan mencetak dan menyimpan `.index/build_summary.json`: jumlah sumber
(ok/gagal/dilewati/ditunda), halaman, sheet, slide, catatan per tipe, jumlah wikilink,
wikilink tanpa target, frontmatter bermasalah, ketidaksinkronan unit, konflik, temuan sensitif.
