# Editor Notulen Visual, Kalender, dan Installer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Menyediakan installer Windows satu berkas yang aman terhadap data pengguna, editor notulen visual offline dengan tabel dan gambar, serta kalender jadwal Markdown-backed.

**Architecture:** Backend Python loopback di `tools/serve.py` mempertahankan Vault sebagai sumber data Markdown. Browser editor memakai `contenteditable` dan toolbar kecil yang dikonversi deterministik menjadi Markdown aman sebelum disimpan. Kalender memakai file Markdown individual di `Vault/Jadwal`; launcher beku memilih data root `%LOCALAPPDATA%/ObsidianLocalViewer/Vault` dan installer tidak pernah menimpa data itu.

**Tech Stack:** Python 3.11 stdlib HTTP server, HTML/CSS/vanilla JavaScript, PyInstaller, Inno Setup, unittest.

**Spec:** `docs/superpowers/specs/2026-10-26-editor-notulen-kalender-installer-design.md`

## Global Constraints

- Server penulis hanya bind ke `127.0.0.1`.
- Vault pengguna berada di `%LOCALAPPDATA%\ObsidianLocalViewer\Vault` saat aplikasi beku; source-mode tetap mendukung root eksplisit.
- Markdown adalah format data utama; jangan simpan HTML editor sebagai format permanen.
- Semua file yang ditulis harus Vault-relative dan tidak boleh traversal/absolute path.
- Foto hanya JPG/JPEG, PNG, WEBP, GIF dengan signature sesuai; maksimal 5 MB/foto, 30 MB/request.
- Installer dan update tidak boleh menimpa Vault pengguna yang telah ada.
- Setiap perubahan perilaku mengikuti RED → GREEN → REFACTOR dan tes seluruh suite harus hijau sebelum build.

---

### Task 1: Konverter konten editor visual ke Markdown aman

**Files:**
- Modify: `tools/serve.py`
- Modify: `tests/test_notulen_http.py`

**Interfaces:**
- Produces: `html_to_notulen_markdown(raw_html: str, image_refs: dict[str, str]) -> str`
- Consumes: multipart `editor_html` dan upload foto dari endpoint `POST /api/notulen`.
- Produces: Markdown dengan paragraf, heading, bold, italic, underline-as-text, daftar, tabel, serta wikilink gambar Vault-relative.

- [ ] **Step 1: Write the failing test**

Tambahkan test HTTP yang mengirim notulen multipart dengan `editor_html` berikut dan satu PNG valid:

```python
html = "<h2>Pembukaan</h2><p>Isi <strong>penting</strong>.</p><ul><li>Satu</li><li>Dua</li></ul><table><tr><th>Waktu</th><th>Agenda</th></tr><tr><td>09.00</td><td>Pembukaan</td></tr></table><img data-upload-name=\"foto.png\">"
```

Assert respons `201`, file Markdown berisi `## Pembukaan`, `**penting**`, `- Satu`, `| Waktu | Agenda |`, dan sebuah `![[Notulen/... Lampiran/foto.png]]`.

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
python -m unittest -v tests.test_notulen_http.NotulenHttpTest.test_visual_editor_markdown_and_image
```

Expected: FAIL karena `editor_html` belum dikonversi menjadi konten notulen.

- [ ] **Step 3: Write minimal implementation**

Tambahkan parser berbasis `html.parser.HTMLParser` di `tools/serve.py` yang hanya mengenali `p`, `h1`–`h3`, `strong`/`b`, `em`/`i`, `u`, `ul`, `ol`, `li`, `br`, `table`, `tr`, `th`, `td`, dan `img[data-upload-name]`. Abaikan semua tag/atribut lainnya. Escape `|` dan backslash pada sel tabel, normalisasi baris kosong, dan hanya emit gambar yang namanya terdaftar pada upload yang sudah tervalidasi.

Di `_note_save`, gunakan `editor_html` bila non-kosong sebagai isi pembahasan terstruktur; tetap gunakan field textarea lama jika tidak ada `editor_html` agar notulen lama/front-end lama kompatibel.

- [ ] **Step 4: Run test to verify it passes**

Run:

```bash
python -m unittest -v tests.test_notulen_http.NotulenHttpTest.test_visual_editor_markdown_and_image
```

Expected: PASS.

- [ ] **Step 5: Run regression tests**

Run:

```bash
python -m unittest -v tests.test_notulen_http _selftest.test_notulen
```

Expected: semua test PASS.

### Task 2: API kalender jadwal Markdown-backed

**Files:**
- Modify: `tools/serve.py`
- Create: `tests/test_calendar_http.py`

**Interfaces:**
- Produces: `GET /api/calendar?month=YYYY-MM -> {"events": [...]}`.
- Produces: `POST /api/calendar` with `{title,date,time,location,person,notes}` -> `201 {"path": "Jadwal/...md", "event": {...}}`.
- Produces: `PUT /api/calendar` with prior Vault-relative `path` and editable fields -> `200`.
- Produces: `DELETE /api/calendar?path=Jadwal/...md` -> `200 {"deleted": true}`.

- [ ] **Step 1: Write failing create/list test**

Create `tests/test_calendar_http.py` using the existing temporary `LocalViewerServer` pattern. Write `test_create_then_list_month_returns_event` that POSTs:

```python
{"title":"Rapat Orang Tua","date":"2026-11-03","time":"09:30","location":"Aula","person":"Kepala Sekolah","notes":"Persiapan acara"}
```

Assert `201`, returned path begins `Jadwal/`, written Markdown contains `type: jadwal`, `date: "2026-11-03"`, `tags: [jadwal]`, then GET `?month=2026-11` returns exactly that event.

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
python -m unittest -v tests.test_calendar_http.CalendarHttpTest.test_create_then_list_month_returns_event
```

Expected: FAIL / route `404`.

- [ ] **Step 3: Write minimal create/list implementation**

Implement calendar helpers in `tools/serve.py`:

```python
def calendar_dir(root: Path) -> Path: ...
def parse_month(value: str) -> tuple[int, int]: ...
def calendar_event_from_note(path: Path, root: Path) -> dict | None: ...
def calendar_create(raw: bytes) -> tuple[int, dict]: ...
def calendar_list(month: str) -> dict: ...
```

Use strict ISO date and `HH:MM` validation. Sanitize title to filename stem, write with exclusive mode and suffix collision behavior. Return only records inside `Vault/Jadwal` whose frontmatter says `type: jadwal`.

- [ ] **Step 4: Run create/list test to verify it passes**

Run:

```bash
python -m unittest -v tests.test_calendar_http.CalendarHttpTest.test_create_then_list_month_returns_event
```

Expected: PASS.

- [ ] **Step 5: Write failing update/delete/security tests**

Add tests that:

```python
# update changes title and notes
# delete removes a created Jadwal event
# PUT/DELETE of "../Notulen/x.md" returns 403
# POST invalid date "2026-13-41" returns 400
# GET month "2026-99" returns 400
```

- [ ] **Step 6: Run tests to verify RED**

Run:

```bash
python -m unittest -v tests.test_calendar_http
```

Expected: failures for unsupported update/delete and validation.

- [ ] **Step 7: Implement update/delete and guards**

Add `calendar_update` and `calendar_delete`. Resolve requested `path` below `Vault/Jadwal`, require `.md`, verify parsed frontmatter type `jadwal`, and reject external/traversal paths before touching the file. Invalidate/reload the index after each successful mutation.

- [ ] **Step 8: Run calendar suite to verify GREEN**

Run:

```bash
python -m unittest -v tests.test_calendar_http
```

Expected: all PASS.

### Task 3: Visual editor frontend

**Files:**
- Modify: `tools/web/index.html`
- Modify: `tools/web/app.js`
- Modify: `tools/web/app.css`
- Modify: `tests/test_notulen_http.py`

**Interfaces:**
- Consumes: `#noteEditor[contenteditable]`, `#editorImageInput`, toolbar buttons using `data-editor-command`.
- Produces: multipart `FormData` field `editor_html`, images in `photos`.
- Produces: editor table whose cells are user-editable and converted by Task 1 backend.

- [ ] **Step 1: Write a failing markup-protection test**

Add a source/HTTP-level regression test asserting that `tools/web/index.html` includes:

```python
'id="noteEditor"', 'contenteditable="true"', 'id="editorImageInput"', 'data-editor-command="bold"', 'id="editorTable"'
```

and `tools/web/app.js` includes `editor_html` in submitted `FormData`.

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
python -m unittest -v tests.test_notulen_http.NotulenHttpTest.test_visual_editor_markup_contract
```

Expected: FAIL because no visual editor exists.

- [ ] **Step 3: Implement HTML and CSS**

Replace the main Pembahasan textarea in `index.html` with an accessible toolbar and `contenteditable` editor. Keep metadata and participant components. Add a hidden image input, a clear insert-image button, and inline table controls. Add CSS for high contrast, keyboard focus, responsive editor scrolling, selected image outline, table borders, and fullscreen editing.

- [ ] **Step 4: Implement client interactions**

In `app.js`, use `document.execCommand` only for bold/italic/underline/list/undo/redo, with selection restoration when toolbar gets focus. Insert a real editable `<table>` for a selected row/column count. On image selection, add a preview `<img data-upload-name>` at caret and append original file to the existing `FormData` list. Allow selected preview removal with Delete/backspace or a visible remove action. On submit set `editor_html` to `#noteEditor.innerHTML`; preserve legacy `content` fallback empty.

- [ ] **Step 5: Run test to verify it passes**

Run:

```bash
python -m unittest -v tests.test_notulen_http.NotulenHttpTest.test_visual_editor_markup_contract
```

Expected: PASS.

- [ ] **Step 6: Run Node syntax check and existing suite**

Run:

```bash
node --check tools/web/app.js
python -m unittest -v tests.test_notulen_http _selftest.test_notulen
```

Expected: checks pass.

### Task 4: Kalender frontend

**Files:**
- Modify: `tools/web/index.html`
- Modify: `tools/web/app.js`
- Modify: `tools/web/app.css`

**Interfaces:**
- Consumes: `GET /api/calendar?month=YYYY-MM`.
- Produces: `POST`, `PUT`, `DELETE` calendar requests matching Task 2 API.
- Produces: `#calendarModal`, `#calendarGrid`, `#calendarForm`, `#calendarPrev`, `#calendarNext`.

- [ ] **Step 1: Write failing markup contract test**

Add a test that asserts the HTML exposes:

```python
'id="calendarModal"', 'id="calendarGrid"', 'id="calendarForm"', 'id="calendarPrev"', 'id="calendarNext"'
```

and JS contains `/api/calendar` and `renderCalendar`.

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
python -m unittest -v tests.test_calendar_http.CalendarHttpTest.test_calendar_frontend_markup_contract
```

Expected: FAIL.

- [ ] **Step 3: Implement calendar modal and behavior**

Add a top-level `Kalender` menu button and a modal that renders a Monday-first month grid. Each day button displays a numeric date and event count/title chips. Clicking a date selects it and opens an event form with title/date/time/location/person/notes. Existing event chips load into form, with explicit Simpan Perubahan and Hapus actions. Display errors through existing `flash` messaging. HTML-escape event text before insertion.

- [ ] **Step 4: Run test to verify it passes**

Run:

```bash
python -m unittest -v tests.test_calendar_http.CalendarHttpTest.test_calendar_frontend_markup_contract
node --check tools/web/app.js
```

Expected: PASS.

### Task 5: Per-user Vault root and installer behavior

**Files:**
- Modify: `installer/viewer_core.py`
- Modify: `installer/viewer_widget.py`
- Modify: `build_exe/ObsidianViewer.spec`
- Modify: `installer/ObsidianLocalViewer.iss`
- Modify: `tests/test_frozen_pipeline.py`

**Interfaces:**
- Produces: `default_user_vault() -> Path` that resolves `%LOCALAPPDATA%/ObsidianLocalViewer/Vault` in frozen application mode.
- Consumes: optional CLI root explicit override for source mode/testing.
- Produces: Inno Setup output `dist/ObsidianLocalViewer-Setup.exe`.

- [ ] **Step 1: Write failing frozen root test**

Add a test to `tests/test_frozen_pipeline.py` patching `sys.frozen=True`, `sys.executable` to a temporary installed EXE path, and `LOCALAPPDATA` to a temporary directory. Assert launcher resolves `LocalAppData/ObsidianLocalViewer/Vault`, creates its initial tree, and does not alter an existing sentinel file.

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
python -m unittest -v tests.test_frozen_pipeline.FrozenPipelineTest.test_frozen_uses_preserved_localappdata_vault
```

Expected: FAIL because current path is application-adjacent.

- [ ] **Step 3: Implement data-root resolution**

Create one shared, testable helper in `installer/viewer_core.py`; call it from widget/launcher. Ensure `--root` still overrides default. Create only missing starter files/directories using exclusive/non-overwrite semantics. Do not copy sample Vault over an existing target.

- [ ] **Step 4: Update PyInstaller and Inno Setup**

Update the spec to include `cgi`, dynamically imported server dependencies, and `tools/web` data. Update `.iss` app name/version/output name and ship EXE/assets only; do not place `Vault` under `{app}` as writable user data. Keep desktop/Start Menu icons and post-install run.

- [ ] **Step 5: Run frozen test to verify GREEN**

Run:

```bash
python -m unittest -v tests.test_frozen_pipeline.FrozenPipelineTest.test_frozen_uses_preserved_localappdata_vault
```

Expected: PASS.

### Task 6: Build, install, and end-to-end verification

**Files:**
- Modify only if verification exposes a reproducible defect in files from Tasks 1–5.
- Test: `tests/test_notulen_http.py`, `tests/test_calendar_http.py`, `_selftest/test_notulen.py`, `tests/test_frozen_pipeline.py`.

**Interfaces:**
- Verifies: `dist/ObsidianLocalViewer-Setup.exe` is a non-empty single installer.
- Verifies: installed EXE serves `GET /api/calendar?month=2026-11` from loopback and current editor assets appear in DOM.

- [ ] **Step 1: Run complete automated suites**

Run:

```bash
python -m py_compile tools/serve.py installer/viewer_core.py installer/viewer_widget.py
node --check tools/web/app.js
python -m unittest -v tests.test_notulen_http tests.test_calendar_http tests.test_frozen_pipeline _selftest.test_notulen
```

Expected: all tests PASS.

- [ ] **Step 2: Build the frozen EXE**

Run:

```bash
python -m PyInstaller --noconfirm --clean build_exe/ObsidianViewer.spec
```

Expected: `build_exe/dist/ObsidianViewer.exe` exists and is non-empty.

- [ ] **Step 3: Smoke-launch frozen EXE**

Copy the EXE to a temporary fake install folder, set `LOCALAPPDATA` to an isolated temp folder, launch it, poll `http://127.0.0.1:8787/api/calendar?month=2026-11` until HTTP 200, and assert the temporary `LocalAppData/ObsidianLocalViewer/Vault` exists. Stop process cleanly afterward.

- [ ] **Step 4: Compile installer**

Run the discovered Inno Setup compiler with:

```bash
iscc installer/ObsidianLocalViewer.iss
```

Expected: `dist/ObsidianLocalViewer-Setup.exe` exists and is non-zero.

- [ ] **Step 5: Test install data preservation**

Install silently into a temporary target with `LOCALAPPDATA` pointing to a fixture that contains `Vault/Notulen/sentinel.md`. Confirm installer completion, run installed EXE and poll loopback, then checksum/read `sentinel.md` unchanged. Confirm shortcut rules in `.iss` and packaged output exist.

- [ ] **Step 6: Browser UX proof**

Start the installed application against a temporary Vault and use CDP to verify toolbar/editor controls, calendar navigation, a table insertion, an image preview, calendar form submission to a stubbed route, and a reload preserving rendered event data. Retain measured output, then clean temporary Chrome profile and process.

- [ ] **Step 7: Document exact delivery artifact**

Update `README.md` with only verified installation instructions: single installer filename, default app/data locations, how to back up the data Vault, first-run browser behavior, and how to uninstall without deleting user Vault.
