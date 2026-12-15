import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import updater


class UpdaterTest(unittest.TestCase):
    def test_restart_is_independent_of_old_bootloader(self):
        import io
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch("updater.tempfile.gettempdir", return_value=tmp), \
                 patch("urllib.request.urlopen", return_value=io.BytesIO(b"x" * 1000000)), \
                 patch("updater.subprocess.Popen") as launch:
                result = updater.download_and_schedule_replace(
                    root, asset_url="https://example.com/app.exe", target_exe=root / "app.exe")
            self.assertTrue(result["ok"])
            script = next(root.glob("*.cmd")).read_text(encoding="utf-8")
            self.assertIn("if errorlevel 1 goto retry", script.lower())
            self.assertLess(script.index("goto retry"), script.index("start "))
            self.assertIn("exit /b 1", script)
            env = launch.call_args.kwargs.get("env", {})
            self.assertEqual(env.get("PYINSTALLER_RESET_ENVIRONMENT"), "1")

    def test_version_comparison(self):
        self.assertTrue(updater.is_newer_version("v1.0.1", "1.0.0"))
        self.assertTrue(updater.is_newer_version("1.2.0", "1.1.9"))
        self.assertFalse(updater.is_newer_version("v1.0.0", "1.0.0"))
        self.assertFalse(updater.is_newer_version("0.9.9", "1.0.0"))

    def test_save_and_load_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            cfg = updater.load_updater_config(p)
            self.assertEqual(cfg["repo"], updater.DEFAULT_REPO)
            self.assertEqual(cfg["token"], "")

            updater.save_updater_config(p, repo="owner/repo", token="secret-token")
            loaded = updater.load_updater_config(p)
            self.assertEqual(loaded["repo"], "owner/repo")
            self.assertEqual(loaded["token"], "secret-token")

    def test_check_for_update_parses_release(self):
        payload = json.dumps({
            "tag_name": "v1.2.0",
            "name": "Rilis v1.2.0",
            "body": "Perbaikan baru",
            "html_url": "https://github.com/Mubaleghjoss/obsidian-private/releases/tag/v1.2.0",
            "assets": [
                {
                    "name": "ObsidianViewer.exe",
                    "size": 70_000_000,
                    "browser_download_url": "https://example.com/ObsidianViewer.exe",
                    "url": "https://api.github.com/repos/x/y/releases/assets/1",
                }
            ],
        }).encode("utf-8")

        class FakeResp:
            def read(self):
                return payload
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        with tempfile.TemporaryDirectory() as tmp:
            with patch("urllib.request.urlopen", return_value=FakeResp()):
                res = updater.check_for_update(Path(tmp))
                self.assertTrue(res["ok"])
                self.assertTrue(res["has_update"])
                self.assertEqual(res["latest_version"], "1.2.0")
                self.assertEqual(res["asset_name"], "ObsidianViewer.exe")


if __name__ == "__main__":
    unittest.main()
