import json
import secrets
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORT = 18987
BASE = f"http://127.0.0.1:{PORT}"


class NotulenHTTPTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.vault = Path(cls.tmp.name) / "Vault"
        cls.vault.mkdir()
        (cls.vault / "Existing").mkdir()
        cls.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "tools" / "serve.py"), "--root", str(cls.vault),
             "--src", str(cls.vault / "missing-source"), "--port", str(PORT), "--no-autosync"],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        for _ in range(80):
            try:
                urllib.request.urlopen(BASE + "/api/folders", timeout=.3).read()
                break
            except Exception:
                time.sleep(.1)
        else:
            raise RuntimeError("test server did not start")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=5)
        cls.tmp.cleanup()

    def request(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(BASE + path, data=data,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    def test_save_read_search_collision_and_structure(self):
        payload = {"title": "Rapat: Fokus/Search?", "date": "2026-03-12",
                   "content": "Pembahasan kataunikrapat", "decisions": "Setuju fokus",
                   "followups": "Ayu menindaklanjuti"}
        code, first = self.request("/api/notulen", payload)
        self.assertEqual(201, code)
        self.assertEqual("Notulen/2026-03-12 - Rapat- Fokus-Search.md", first["rel"])
        code, second = self.request("/api/notulen", payload)
        self.assertEqual(201, code)
        self.assertTrue(second["rel"].endswith(" (2).md"))

        code, note = self.request("/api/note?p=" + urllib.parse.quote(first["rel"]))
        self.assertEqual(200, code)
        self.assertIn("## Pembahasan", note["markdown"])
        self.assertIn("## Keputusan", note["markdown"])
        self.assertIn("## Tindak lanjut", note["markdown"])
        code, result = self.request("/api/search?q=kataunikrapat")
        self.assertEqual(200, code)
        self.assertTrue(any(hit["rel"] == first["rel"] for hit in result["hits"]))

    def test_existing_vault_folder_allowed(self):
        code, result = self.request("/api/notulen", {"title": "Existing", "date": "2026-01-01",
                                                     "folder": "Existing", "content": "ok"})
        self.assertEqual(201, code)
        self.assertTrue(result["rel"].startswith("Existing/"))

    def test_participant_directory_and_structured_markdown(self):
        code, empty = self.request("/api/notulen/participants")
        self.assertEqual((200, []), (code, empty["participants"]))
        code, added = self.request("/api/notulen/participants", {"names": ["Siti Nurhaliza", "Budi", "siti nurhaliza"]})
        self.assertEqual(201, code)
        self.assertEqual(["Budi", "Siti Nurhaliza"], added["participants"])
        self.assertIn("Siti Nurhaliza", (self.vault / "Notulen" / "_Peserta Musyawarah.md").read_text("utf-8"))
        for bad in ({"names": [""]}, {"names": ["../jahat"]}, {"names": ["x" * 201]}):
            code, result = self.request("/api/notulen/participants", bad)
            self.assertEqual(400, code)
            self.assertIn("error", result)

        payload = {"title": "Rapat Ünicode", "date": "2026-04-10", "time": "09:30",
                   "place": "Ruang A", "agenda": "Evaluasi", "notulis": "Siti",
                   "moderator": "Budi", "participants": ["Siti", "Budi"],
                   "content": "Bahas", "decisions": "Sepakat", "followups": "Kerjakan",
                   "tables": [{"title": "Rundown Acara", "headers": ["Waktu", "Kegiatan/Agenda"],
                               "rows": [["09:30", "Pembukaan | doa"], ["10:00", "Baris\\naman"]]}]}
        code, saved = self.request("/api/notulen", payload)
        self.assertEqual(201, code)
        text = (self.vault / saved["rel"]).read_text("utf-8")
        for expected in ("notulis: \"Siti\"", "moderator: \"Budi\"", "## Informasi Rapat",
                         "- Siti", "## Rundown Acara", "Pembukaan \\| doa", "## Dokumentasi"):
            self.assertIn(expected, text)

    def test_oversized_notulen_request_is_rejected(self):
        body = b"x"
        req = urllib.request.Request(
            BASE + "/api/notulen", data=body,
            headers={"Content-Type": "application/json",
                     "Content-Length": str(30 * 1024 * 1024 + 1)},
        )
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(413, raised.exception.code)
        error = json.load(raised.exception)
        self.assertEqual("payload notulen maksimal 30 MB", error["error"])

    def test_multipart_photo_upload_and_rejections(self):
        def multipart(fields, filename, content, ctype="image/png"):
            boundary = "----test" + secrets.token_hex(8)
            chunks = []
            for key, value in fields.items():
                chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n".encode())
            chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"photos\"; filename=\"{filename}\"\r\nContent-Type: {ctype}\r\n\r\n".encode() + content + b"\r\n")
            chunks.append(f"--{boundary}--\r\n".encode())
            raw = b"".join(chunks)
            req = urllib.request.Request(BASE + "/api/notulen", data=raw,
                headers={"Content-Type": "multipart/form-data; boundary=" + boundary})
            try:
                with urllib.request.urlopen(req, timeout=5) as response:
                    return response.status, json.load(response)
            except urllib.error.HTTPError as error:
                return error.code, json.load(error)
        code, saved = multipart({"title": "Rapat Foto", "date": "2026-05-01"}, "foto.png", b"\x89PNG\r\n\x1a\nabc")
        self.assertEqual(201, code)
        note = (self.vault / saved["rel"]).read_text("utf-8")
        self.assertRegex(note, r"!\[\[Notulen/.+ Lampiran/foto\.png\]\]")
        self.assertTrue(list((self.vault / "Notulen").glob("* Lampiran/foto.png")))
        for filename, ctype in (("evil.txt", "text/plain"), ("../evil.png", "image/png")):
            code, result = multipart({"title": "Buruk", "date": "2026-05-02"}, filename, b"bad", ctype)
            self.assertEqual(400, code)
            self.assertIn("error", result)

    def test_visual_editor_markdown_and_image(self):
        boundary = "----visual-editor-" + secrets.token_hex(8)
        editor_html = ('<h2>Pembukaan</h2><p>Hal <strong>penting</strong></p>'
                       '<ul><li>Satu</li></ul><table><thead><tr><th>Waktu</th>'
                       '<th>Agenda</th></tr></thead><tbody><tr><td>09:00</td>'
                       '<td>Mulai</td></tr></tbody></table>'
                       '<img data-upload-name="foto.png">'
                       '<script>alert(1)</script>')
        fields = {"title": "Editor Visual", "date": "2026-06-01",
                  "editor_html": editor_html}
        chunks = []
        for key, value in fields.items():
            chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="photos"; filename="foto.png"\r\nContent-Type: image/png\r\n\r\n'.encode()
            + b"\x89PNG\r\n\x1a\nvalid-test-image" + b"\r\n"
        )
        chunks.append(f"--{boundary}--\r\n".encode())
        request = urllib.request.Request(
            BASE + "/api/notulen", data=b"".join(chunks),
            headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            self.assertEqual(201, response.status)
            saved = json.load(response)
        markdown = (self.vault / saved["rel"]).read_text("utf-8")
        for expected in ("## Pembukaan", "**penting**", "- Satu",
                         "| Waktu | Agenda |"):
            self.assertIn(expected, markdown)
        self.assertRegex(markdown, r"!\[\[Notulen/.+ Lampiran/foto\.png\]\]")
        self.assertNotIn("<script>alert(1)</script>", markdown)

    def test_visual_editor_markup_contract(self):
        index = (ROOT / "tools" / "web" / "index.html").read_text("utf-8")
        app = (ROOT / "tools" / "web" / "app.js").read_text("utf-8")
        for expected in ('id="noteEditor"', 'contenteditable="true"',
                         'id="editorImageInput"', 'data-editor-command="bold"',
                         'id="editorTable"'):
            self.assertIn(expected, index)
        self.assertIn("editor_html", app)
        self.assertIn("data-upload-name", app)

    def test_path_guard_and_date_validation(self):
        cases = [
            ({"title": "Escape", "date": "2026-01-01", "folder": "../outside"}, 403),
            ({"title": "Absolute", "date": "2026-01-01", "folder": str(Path(self.tmp.name).resolve())}, 403),
            ({"title": "Unknown", "date": "2026-01-01", "folder": "Does-Not-Exist"}, 400),
            ({"title": "Bad date", "date": "2026-02-30"}, 400),
        ]
        for payload, expected in cases:
            with self.subTest(payload=payload):
                code, result = self.request("/api/notulen", payload)
                self.assertEqual(expected, code)
                self.assertIn("error", result)
        self.assertFalse((Path(self.tmp.name) / "outside").exists())


if __name__ == "__main__":
    unittest.main()
