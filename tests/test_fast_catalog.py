import importlib.util
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('fast_catalog_core', ROOT / 'installer/viewer_core.py')
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)


class FastCatalogTest(unittest.TestCase):
    def setUp(self):
        self.serve = core.load_serve(ROOT)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.vault = Path(self.temp.name).resolve()

    def test_first_scan_lists_names_while_extraction_is_blocked(self):
        (self.vault / 'Agenda.txt').write_text('isi unik', encoding='utf-8')
        idx = self.serve.VaultIndex(self.vault)
        entered, release = threading.Event(), threading.Event()

        def blocked(path):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test extraction timed out')
            return 'isi unik'

        with patch.object(self.serve, 'read_viewable', side_effect=blocked):
            idx.start_background_scan()
            try:
                self.assertTrue(entered.wait(5))
                snapshot, scanning = idx.peek()
                self.assertTrue(scanning)
                self.assertEqual(['Agenda.txt'], [r['rel'] for r in snapshot['folders'].get('.', [])])
                self.assertEqual(1, idx.search('Agenda')['total'])
            finally:
                release.set()
                idx._bg_thread.join(5)
        self.assertEqual(1, idx.search('unik')['total'])

    def test_reopen_loads_saved_list_without_visiting_document_tree(self):
        (self.vault / 'Laporan.txt').write_text('isi uji', encoding='utf-8')
        self.serve.VaultIndex(self.vault).get()
        reopened = self.serve.VaultIndex(self.vault)
        entered, release = threading.Event(), threading.Event()
        original = reopened._signature

        def blocked(*args):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test walk timed out')
            return original(*args)

        with patch.object(reopened, '_signature', side_effect=blocked):
            reopened.start_background_scan()
            try:
                self.assertTrue(entered.wait(5))
                snapshot, scanning = reopened.peek()
                self.assertTrue(scanning)
                self.assertEqual(1, snapshot['stats'].get('berkas_md'))
            finally:
                release.set()
                reopened._bg_thread.join(5)

    def test_direct_folder_does_not_offer_legacy_autosync(self):
        index = self.serve.VaultIndex(self.vault)
        sync = self.serve.SourceSync(self.vault, self.vault, index)
        self.assertFalse(sync.state()['aktif'])

    @unittest.skipUnless(__import__('sys').platform == 'win32', 'Windows console flags')
    def test_ocr_child_requests_no_console(self):
        import subprocess
        spec = importlib.util.spec_from_file_location('test_extract', ROOT / 'tools/extract.py')
        extract = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(extract)
        result = subprocess.CompletedProcess([], 0, '{"text": "ok"}', '')
        with patch.object(extract, 'OCR_ENABLED', True), patch.object(subprocess, 'run', return_value=result) as child:
            self.assertTrue(extract.run_ocr(self.vault / 'image.png')['ok'])
        self.assertEqual(subprocess.CREATE_NO_WINDOW, child.call_args.kwargs.get('creationflags'))
