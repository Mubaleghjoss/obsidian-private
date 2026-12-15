import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class FolderPickerTest(unittest.TestCase):
    def test_desktop_packages_native_picker(self):
        spec = (ROOT / 'build_exe/ObsidianViewer.spec').read_text(encoding='utf-8')
        self.assertIn("'tkinter.filedialog'", spec)

    def test_browse_activates_only_confirmed_selection(self):
        js = (ROOT / 'tools/web/app.js').read_text(encoding='utf-8')
        handler = js.split('jpost("/api/folder/browse"', 1)[1].split('} catch', 1)[0]
        self.assertIn('if (!res.path) return;', handler)
        self.assertIn('await scanTargetFolder(res.path)', handler)
        self.assertLess(handler.index('if (!res.path)'), handler.index('await scanTargetFolder'))
