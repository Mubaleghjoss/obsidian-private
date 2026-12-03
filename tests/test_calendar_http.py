import datetime, json, subprocess, sys, tempfile, time, unittest, urllib.error, urllib.parse, urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; PORT=18988; BASE=f"http://127.0.0.1:{PORT}"
class CalendarHTTPTest(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory(); cls.vault=Path(cls.tmp.name)/"Vault"; cls.vault.mkdir()
  cls.proc=subprocess.Popen([sys.executable,str(ROOT/"tools/serve.py"),"--root",str(cls.vault),"--src",str(cls.vault/"none"),"--port",str(PORT),"--no-autosync"],cwd=ROOT)
  for _ in range(80):
   try: urllib.request.urlopen(BASE+"/api/folders",timeout=.2); break
   except Exception: time.sleep(.1)
 @classmethod
 def tearDownClass(cls): cls.proc.terminate(); cls.proc.wait(); cls.tmp.cleanup()
 def req(self,method,path,data=None):
  raw=None if data is None else json.dumps(data).encode(); r=urllib.request.Request(BASE+path,data=raw,method=method,headers={"Content-Type":"application/json"})
  try:
   with urllib.request.urlopen(r) as x:return x.status,json.load(x)
  except urllib.error.HTTPError as x:return x.code,json.load(x)
 def test_crud_and_guards(self):
  payload={"title":"Rapat | Aman","date":"2026-06-02","time":"09:30","location":"A","person":"B","notes":"C"}
  code,item=self.req("POST","/api/calendar",payload); self.assertEqual(201,code); self.assertTrue(item["path"].startswith("Jadwal/"))
  code,items=self.req("GET","/api/calendar?month=2026-06"); self.assertEqual(1,len(items["events"]))
  updated={**payload,"path":item["path"],"title":"Baru"}; code, changed=self.req("PUT","/api/calendar",updated); self.assertEqual(200,code)
  self.assertEqual(200,self.req("DELETE","/api/calendar?path="+urllib.parse.quote(changed["path"]))[0])
  for method,path,data,status in [("GET","/api/calendar?month=2026-13",None,400),("POST","/api/calendar",{**payload,"date":"2026-02-30"},400),("POST","/api/calendar",{**payload,"time":"25:00"},400),("DELETE","/api/calendar?path=../x.md",None,403)]: self.assertEqual(status,self.req(method,path,data)[0])
 def test_bulk_paste_preview_then_import(self):
  text="Senin, 26 Oktober 2026\n- TKA Wajib\n- Rapat Staf\n\nSelasa, 27 Oktober 2026\n- KBM Sekolah\n"
  code,preview=self.req("POST","/api/calendar/import",{"text":text,"confirm":False}); self.assertEqual(200,code); self.assertEqual(3,preview["count"]); self.assertEqual([],list(self.vault.glob("Jadwal/*.md")))
  code,done=self.req("POST","/api/calendar/import",{"text":text,"confirm":True}); self.assertEqual(201,code); self.assertEqual(3,done["created"]); self.assertEqual(3,len(list(self.vault.glob("Jadwal/*.md"))))
  for bad in ("*Senin, 26 Oktober 2026*\n- Tidak boleh", "Senin, 26 Oktober 2026\nTanpa bullet"):
   self.assertEqual(400,self.req("POST","/api/calendar/import",{"text":bad,"confirm":False})[0])
 def test_markup_contract(self):
  html=(ROOT/"tools/web/index.html").read_text("utf8"); js=(ROOT/"tools/web/app.js").read_text("utf8"); css=(ROOT/"tools/web/app.css").read_text("utf8")
  server=(ROOT/"tools/serve.py").read_text("utf8")
  for token in ('id="calendarModal"','calendar-full','id="calendarGrid"','id="calendarToday"','Hari ini','id="calendarQuickPopup"','id="calendarQuickDateLabel"','id="calendarForm"','id="calendarTitle"','Nama kegiatan','id="calendarDetailsToggle"','+ Tambahkan detail','id="calendarOptionalDetails"','Jam (opsional)','Lokasi (opsional)','Penanggung jawab / PJ (opsional)','Catatan (opsional)','id="calendarDelete"','Hapus kegiatan','id="calendarPrev"','id="calendarNext"','id="calendarOpenFolder"','Buka Folder Jadwal','id="calendarPasteImport"','Paste / Impor Agenda','id="calendarImportModal"','id="calendarImportText"','id="calendarImportPreview"','id="calendarImportConfirm"','Pratinjau Agenda','Impor ke Kalender','id="menuCalendar"','Sen','Sel','Rab','Kam','Jum','Sab','Min'): self.assertIn(token,html)
  for token in ('function renderCalendar','function openCalendarQuickCreate','function openCalendarQuickEdit','function toggleCalendarDetails','function changeCalendarMonth','function goCalendarToday','addEventListener("click",()=>changeCalendarMonth(-1)','addEventListener("click",()=>changeCalendarMonth(1)','addEventListener("click",()=>goCalendarToday()','apiFetch("/api/calendar/reveal"','await loadCalendar()',"menuCalendar.addEventListener",'closeDropdown()',"closest('[data-path]')",'calendarTitle.focus()','calendar-event-dot','today','selected','aria-expanded','− Sembunyikan detail','enc('): self.assertIn(token,js)
  for token in ('input::placeholder','textarea::placeholder','#calendarPrev','#calendarNext','#calendarToday','color:var(--txt)','color:var(--dim)'): self.assertIn(token,css)
  for token in ('if u.path == "/api/calendar/reveal":','def _calendar_reveal(self):','folder = (self.index.root / "Jadwal").resolve()','folder.relative_to(root)','_win_reveal(folder, "folder")'): self.assertIn(token,server)
if __name__=="__main__": unittest.main()
