import json
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORT = 18989
BASE = f"http://127.0.0.1:{PORT}"


class NotepadAndShareHTTPTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.vault = Path(cls.tmp.name) / "Vault"
        cls.vault.mkdir()
        (cls.vault / "Notulen").mkdir()
        (cls.vault / "lampiran.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
        cls.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "tools" / "serve.py"), "--root", str(cls.vault),
             "--src", str(cls.vault / "missing-source"), "--port", str(PORT), "--no-autosync"],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        for _ in range(80):
            try:
                urllib.request.urlopen(BASE + "/api/folders", timeout=0.3).read()
                break
            except Exception:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=5)
        except Exception:
            cls.proc.kill()
        cls.tmp.cleanup()

    def req(self, path, method="GET", body=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        headers = {"Content-Type": "application/json"} if body is not None else {}
        r = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, dict(resp.headers), resp.read()

    def test_notepad_save_and_edit_note_preserves_frontmatter(self):
        status, _, raw = self.req("/api/notulen", "POST", {
            "mode": "notepad",
            "title": "Catatan Cepat",
            "date": "2026-12-03",
            "folder": "Notulen",
            "content": "Isi catatan sederhana\n\n![[lampiran.png]]",
        })
        self.assertEqual(status, 201)
        res = json.loads(raw)
        rel = res["rel"]
        md = (self.vault / rel).read_text(encoding="utf-8")
        self.assertIn("type: catatan", md)
        self.assertIn("# Catatan Cepat", md)
        self.assertNotIn("## Keputusan", md)
        self.assertNotIn("## Peserta", md)

        status, _, raw = self.req("/api/note", "PUT", {
            "rel": rel,
            "content": "# Catatan Cepat\n\nDiperbarui dengan aman.",
        })
        self.assertEqual(status, 200)
        updated = (self.vault / rel).read_text(encoding="utf-8")
        self.assertIn("type: catatan", updated)
        self.assertIn("Diperbarui dengan aman.", updated)

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.req("/api/note", "PUT", {"rel": "../evil.md", "content": "bad"})
        self.assertEqual(ctx.exception.code, 403)

    def test_share_download_and_share_file_zip_with_attachments(self):
        note_path = self.vault / "Notulen" / "Bagikan.md"
        note_path.write_text("# Bagikan\n\nLihat ![[lampiran.png]]\n", encoding="utf-8")

        status, hdrs, raw = self.req("/api/share/download?p=Notulen/Bagikan.md")
        self.assertEqual(status, 200)
        self.assertIn("attachment", hdrs.get("Content-Disposition", ""))
        self.assertIn(b"# Bagikan", raw)

        out_dir = Path(self.tmp.name) / "share-out"
        out_dir.mkdir()
        status, _, raw = self.req("/api/share/file", "POST", {
            "rel": "Notulen/Bagikan.md",
            "out_dir": str(out_dir),
        })
        self.assertEqual(status, 200)
        res = json.loads(raw)
        self.assertTrue(res["ok"])
        zip_path = Path(res["path"])
        self.assertTrue(zip_path.is_file())
        with zipfile.ZipFile(zip_path) as zf:
            names = zf.namelist()
            self.assertIn("Notulen/Bagikan.md", names)
            self.assertIn("lampiran.png", names)


if __name__ == "__main__":
    unittest.main()
