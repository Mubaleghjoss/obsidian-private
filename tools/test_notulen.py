import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import serve


class NotulenHTTPTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name) / "Vault"
        self.vault.mkdir()
        index = serve.VaultIndex(self.vault)
        sync = serve.SourceSync(Path(self.tmp.name), self.vault, index, enabled=False)
        handler = type("TestHandler", (serve.Handler,), {"index": index, "sync": sync, "allow_reveal": False})
        self.server = serve.LocalViewerServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.tmp.cleanup()

    def request(self, method, path, data=None):
        raw = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(self.base + path, raw, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as exc:
            return exc.code, json.load(exc)

    def test_save_collision_search_and_readback(self):
        payload = {"title": "Rapat <Tim>", "date": "2025-06-20", "content": "agenda unik zebra",
                   "decisions": "Setuju aman", "followups": "Ani besok"}
        code, first = self.request("POST", "/api/note", payload)
        self.assertEqual(code, 201)
        self.assertEqual(first["folder"], "Notulen")
        code, second = self.request("POST", "/api/note", payload)
        self.assertEqual(code, 201)
        self.assertNotEqual(first["path"], second["path"])
        self.assertTrue(second["path"].endswith(" (2).md"))
        code, found = self.request("GET", "/api/search?q=" + urllib.parse.quote("zebra"))
        self.assertGreaterEqual(found["total"], 2)
        code, note = self.request("GET", "/api/note?p=" + urllib.parse.quote(first["rel"]))
        self.assertEqual(code, 200)
        self.assertIn("Setuju aman", note["markdown"])

    def test_folder_traversal_rejected(self):
        code, result = self.request("POST", "/api/note", {"title": "X", "folder": "../outside"})
        self.assertEqual(code, 403)
        self.assertIn("Vault", result["error"])
        self.assertFalse((Path(self.tmp.name) / "outside").exists())


if __name__ == "__main__":
    unittest.main()
