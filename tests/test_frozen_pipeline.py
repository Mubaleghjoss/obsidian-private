import importlib.util, os, sys, tempfile, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("viewer_core",ROOT/"installer/viewer_core.py"); core=importlib.util.module_from_spec(spec); spec.loader.exec_module(core)
class FrozenPipelineTest(unittest.TestCase):
 def test_per_user_vault_initialized_without_overwrite(self):
  with tempfile.TemporaryDirectory() as tmp:
   old=os.environ.get("LOCALAPPDATA"); os.environ["LOCALAPPDATA"]=tmp
   try:
    vault=core.default_user_vault(); home=vault/"Home.md"; home.write_text("mine","utf8"); self.assertEqual(vault,core.default_user_vault()); self.assertEqual("mine",home.read_text("utf8")); self.assertTrue((vault/"Inbox-Sumber").is_dir())
   finally:
    if old is None: os.environ.pop("LOCALAPPDATA",None)
    else: os.environ["LOCALAPPDATA"]=old
 def test_source_explicit_root_sentinel(self):
  p=Path(tempfile.gettempdir())/"explicit-app"; self.assertEqual(p.resolve(),core.project_dir(p))
 def test_spec_bundles_html_parser_for_dynamic_server(self):
  spec_text=(ROOT/"build_exe/ObsidianViewer.spec").read_text("utf8")
  self.assertIn("'html.parser'",spec_text)
 def test_installer_uses_root_dist_executable(self):
  installer_text=(ROOT/"installer/ObsidianLocalViewer.iss").read_text("utf8")
  self.assertIn('Source: "..\\dist\\ObsidianViewer.exe"',installer_text)
  self.assertNotIn("build_exe\\dist\\ObsidianViewer.exe",installer_text)
 def test_last_folder_persists_across_restarts(self):
  serve=core.load_serve(ROOT)
  with tempfile.TemporaryDirectory() as tmp:
   data_root=Path(tmp)/"app_data"; custom=Path(tmp)/"DokumenKerja"; custom2=Path(tmp)/"ArsipLain"
   custom.mkdir(parents=True); custom2.mkdir(parents=True)
   serve.save_saved_folder(data_root,custom)
   serve.save_saved_folder(data_root,custom2)
   self.assertEqual(custom2.resolve(),serve.load_saved_folder(data_root))
   saved=serve.load_saved_folders(data_root)
   self.assertEqual([str(custom.resolve()),str(custom2.resolve())],saved)
   serve.remove_saved_folder(data_root,str(custom))
   self.assertEqual([str(custom2.resolve())],serve.load_saved_folders(data_root))
   custom2.rmdir()
   self.assertIsNone(serve.load_saved_folder(data_root))
 def test_vault_index_sqlite_cache_reuses_unchanged_files(self):
  from unittest.mock import patch
  serve=core.load_serve(ROOT)
  with tempfile.TemporaryDirectory() as tmp:
   v=Path(tmp)/"vault"; v.mkdir(); (v/"sample.txt").write_text("isi materi uji","utf8")
   idx1=serve.VaultIndex(v); d1=idx1.get()
   self.assertIn("sample.txt",d1["notes"])
   self.assertTrue((v/".index"/"viewer_text_cache.sqlite").is_file())
   idx2=serve.VaultIndex(v)
   with patch.object(serve,"read_viewable",side_effect=AssertionError("should use cache")):
    d2=idx2.get()
   self.assertEqual("isi materi uji",d2["notes"]["sample.txt"]["text"])
if __name__=="__main__": unittest.main()
