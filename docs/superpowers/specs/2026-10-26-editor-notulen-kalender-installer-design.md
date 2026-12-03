# Editor Notulen Visual, Kalender, dan Installer — Desain

## Tujuan

Membuat Obsidian Local Viewer lebih mudah dibagikan dan dipakai pada laptop Windows lain: satu berkas installer Windows memasang aplikasi, membuat shortcut, membuka server lokal dan browser otomatis, lalu menyediakan editor notulen visual offline dengan teks terformat, tabel, dan gambar inline serta kalender jadwal yang dapat diisi.

## Keputusan Produk

- Editor visual offline bawaan aplikasi dipilih, bukan TinyMCE/CDN.
- Markdown tetap menjadi sumber data utama agar seluruh notulen dan jadwal tetap dapat dibuka/diubah dari Obsidian.
- Semua endpoint yang menulis tetap hanya tersedia pada `127.0.0.1`.
- Aplikasi program dan data pengguna dipisahkan agar pembaruan installer tidak menghapus data.

## Distribusi dan Lokasi Data

Installer tunggal bernama `ObsidianLocalViewer-Setup.exe` akan berisi EXE aplikasi dan asset web.

- Lokasi aplikasi default: `{autopf}\ObsidianLocalViewer`.
- Lokasi data pengguna default: `%LOCALAPPDATA%\ObsidianLocalViewer\Vault`.
- Saat pertama kali berjalan, launcher membuat Vault awal bila belum ada.
- Jika Vault sudah ada, installer dan update tidak menyalin, menghapus, atau menimpa isi Vault tersebut.
- Shortcut Desktop dan Start Menu menjalankan EXE yang sama.
- Launcher membuka browser ke `http://127.0.0.1:8787/` hanya setelah listener menjawab.

## Editor Notulen Visual

Modal Notulen Baru berubah menjadi editor dokumen visual offline.

### Interaksi

Toolbar editor menyediakan:

- Judul/subjudul/paragraf.
- Bold, italic, underline.
- Daftar bullet dan bernomor.
- Tambah tugas Markdown.
- Sisipkan tabel dengan pemilih jumlah baris dan kolom.
- Sisipkan gambar dari komputer; gambar muncul di posisi kursor dan dapat dihapus sebelum simpan.
- Undo/redo browser normal tetap dapat dipakai.

Metadata rapat tetap dipisah: judul, tanggal, waktu, tempat, agenda, moderator, notulis, peserta, dan folder Vault.

### Penyimpanan

- Editor menghasilkan Markdown yang interoperabel: heading, paragraf, daftar, tabel, dan `![[...]]` untuk gambar.
- Foto dikirim sebagai multipart upload yang sudah ada, divalidasi signature/type/ukuran, dan disalin ke folder lampiran notulen di bawah Vault.
- Tidak ada path filesystem dari browser yang diterima backend.
- Konten visual tidak boleh menyimpan HTML mentah ke Markdown. Konverter hanya mengizinkan struktur toolbar yang didukung.
- Notulen lama tetap dibaca karena format Markdown saat ini tidak diubah.

## Kalender Jadwal

Menu baru `Kalender` menampilkan bulan aktif, navigasi bulan sebelumnya/berikutnya, dan daftar jadwal pada tanggal yang dipilih.

### Data Jadwal

- Setiap jadwal tersimpan sebagai Markdown di `Vault/Jadwal/YYYY-MM-DD - Judul.md`.
- Frontmatter minimum: `type: jadwal`, `date: YYYY-MM-DD`, `time`, `title`, `location`, `person`, dan `tags: [jadwal]`.
- Isi catatan memuat bagian `Catatan`.
- Nama file dibuat aman; backend mencegah traversal, tanggal tak valid, judul kosong, dan penimpaan.
- Perubahan/hapus jadwal mengubah atau menghapus hanya file jadwal yang berada di dalam `Vault/Jadwal`.

### API

- `GET /api/calendar?month=YYYY-MM` mengembalikan ringkasan jadwal valid untuk bulan tersebut.
- `POST /api/calendar` membuat jadwal dan mengembalikan path Vault.
- `PUT /api/calendar` memperbarui jadwal yang ditunjuk oleh path Vault yang tervalidasi.
- `DELETE /api/calendar?path=<Vault-relative>` hanya boleh menghapus file bertipe jadwal dalam `Vault/Jadwal`.

## Batas Keamanan

- Server tetap menolak host selain `127.0.0.1`.
- Semua folder/file yang ditulis direalisasikan dan harus berada di bawah Vault data pengguna.
- Upload foto: JPG/JPEG, PNG, WEBP, GIF dengan signature cocok; batas per foto 5 MB dan batas request 30 MB.
- Input editor disanitasi di klien dan dikonversi ke Markdown terkontrol pada server agar HTML/script tidak menjadi konten aktif.
- Jadwal invalid serta operasi di luar `Vault/Jadwal` mengembalikan 403/400, bukan mengakses filesystem lain.

## Pengujian dan Bukti Selesai

1. TDD backend untuk create/list/update/delete kalender, validasi path, validasi tanggal, dan konflik nama.
2. TDD untuk konversi editor visual ke Markdown: teks terformat, daftar, tabel, dan gambar attachment.
3. Test multipart memastikan gambar editor tersalin dan Markdown mereferensikan asset Vault-relative.
4. Tes regresi seluruh notulen lama dan suite self-test tetap hijau.
5. Build EXE PyInstaller diperiksa untuk dynamic imports (termasuk `cgi`) dan asset web.
6. Inno Setup benar-benar dikompilasi menjadi installer non-kosong.
7. Instalasi diuji ke direktori sementara; EXE diluncurkan, endpoint loopback dipoll sampai merespons, dan browser URL diverifikasi.
8. Upgrade test: Vault fixture sudah ada sebelum installer ulang dan checksum file pengguna tetap sama.

## File yang Akan Disentuh

- `tools/serve.py`: root data pengguna, API kalender, penyimpanan/converter editor visual, validasi dan rute.
- `tools/web/index.html`: modal editor visual serta modal kalender.
- `tools/web/app.js`: perilaku toolbar, penyisipan tabel/gambar, API kalender dan tampilan bulan.
- `tools/web/app.css`: gaya editor, tabel, dan kalender responsif.
- `tests/test_notulen_http.py`: perlindungan regresi notulen/editor.
- `tests/test_calendar_http.py`: test API kalender baru.
- `installer/viewer_core.py` dan/atau launcher: resolusi data-root per pengguna tanpa menimpa Vault.
- `build_exe/ObsidianViewer.spec`: aset dan hidden imports.
- `installer/ObsidianLocalViewer.iss`: installer versi baru serta aturan Vault aman.
- `tests/test_frozen_pipeline.py`: bukti launcher yang dibekukan menggunakan root data pengguna.
