# Viewer, Todo, dan Installer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Menyelesaikan tiga perbaikan viewer, menambah todo/deadline yang kompatibel dengan Obsidian Tasks, lalu menyediakan paket portable dan patch update.

**Architecture:** Viewer tetap offline-first berbasis Python stdlib + vanilla JS. Todo disimpan sebagai Markdown di `Vault/09-Tasks`, dengan wikilink ke catatan terkait dan format checkbox/deadline yang dibaca plugin Tasks. Installer memakai launcher Windows portable dan paket versi; patch hanya mengganti file aplikasi, bukan Vault atau `.index`.

**Tech Stack:** Python 3.11, `http.server`, vanilla JavaScript/CSS, Markdown, Windows batch/PowerShell, Inno Setup jika tersedia.

**Spec:** Permintaan user pada sesi Telegram 2026-09-01.

## Global Constraints

- Server viewer hanya bind loopback `127.0.0.1`, tidak `0.0.0.0`.
- File sumber/Vault tidak boleh terhapus saat update aplikasi.
- Todo harus berupa Markdown interoperabel, bukan database tertutup.
- Semua perubahan diuji dengan sintaks, API, dan Chrome CDP.
- Jangan mengklaim installer siap sebelum `.exe` benar-benar dibangun dan dijalankan.

---

### Task 1: Selesaikan tiga sisa viewer

**Files:** `tools/web/app.css`, `tools/web/app.js`, `_selftest/cdp_sync_check.py` atau test baru.

- [ ] Tambahkan `.pane[hidden] { display:none !important; }` agar panel tersembunyi tidak memakan tinggi.
- [ ] Pastikan `flash()` menyembunyikan bar ketika pesan kosong dan tidak ada aksi.
- [ ] Jalankan test layout dan widget; target tree mendapat tinggi dinamis, banner kosong tersembunyi, 0 error console.
- [ ] Uji sync dengan fixture berkas baru di folder temporary, bukan mengubah sumber produksi tanpa backup.

### Task 2: Todo/deadline Markdown

**Files:** `tools/serve.py`, `tools/web/index.html`, `tools/web/app.js`, `tools/web/app.css`, `Vault/09-Tasks/.gitkeep` atau template, `_selftest/cdp_tasks_check.py`.

- [ ] Tambahkan endpoint `GET /api/tasks` yang membaca checkbox Markdown dari `Vault/09-Tasks` dan metadata deadline `📅 YYYY-MM-DD` atau `due:: YYYY-MM-DD`.
- [ ] Tambahkan endpoint `POST /api/tasks` dengan field eksplisit `title`, `due`, `status`, `note`; validasi path tetap di Vault dan tulis satu file Markdown deterministik.
- [ ] UI menyediakan daftar todo, form judul/deadline/catatan terkait, tautan buka catatan, toggle selesai, dan refresh.
- [ ] Format contoh: `- [ ] Tugas [[Nama Catatan]] 📅 2026-09-10`; kompatibel dengan plugin Tasks.
- [ ] Tulis fixture, POST, baca ulang GET, lalu verifikasi isi file dan wikilink.

### Task 3: Portable launcher dan installer

**Files:** `dist/README.md`, `dist/start-viewer.cmd`, `dist/update.cmd`, `tools/package_viewer.py`, installer script jika compiler tersedia.

- [ ] Launcher mencari Python portable/terpasang, menjalankan `tools/serve.py --root <Vault> --host 127.0.0.1 --port 8787 --open`.
- [ ] Paket tidak membawa `.index` atau mengubah Vault saat update.
- [ ] Update memakai folder staging, backup file aplikasi, copy patch, lalu health-check HTTP; jika gagal rollback.
- [ ] Jika Inno Setup tersedia, build `.exe`; jika tidak tersedia, hasilkan paket portable ZIP dan laporkan blocker nyata, bukan installer palsu.
- [ ] Uji di folder temporary dengan Vault fixture kecil, start launcher, health-check, apply patch, health-check ulang.

### Task 4: Verification dan dokumentasi

- [ ] `node --check` untuk seluruh JS.
- [ ] `ast.parse` untuk Python.
- [ ] Jalankan CDP widget/layout/reveal/tasks.
- [ ] Uji server 200, root `/api/stats`, dan loopback binding.
- [ ] Dokumentasikan cara instalasi laptop lain, backup, dan update patch.
