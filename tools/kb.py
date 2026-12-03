#!/usr/bin/env python
"""
Document Knowledge Builder - runner satu perintah.

Menjalankan Tahap 1-3 (tools/extract.py) lalu Tahap 4-5 (tools/build_vault.py)
memakai interpreter venv projek, kemudian mencetak angka verifikasi nyata.

Contoh:
  python tools/kb.py                                  # sumber = ./Inbox-Sumber
  python tools/kb.py --src "E:/Dokumen/Rapat"          # folder sumber lain
  python tools/kb.py --force                           # ekstraksi ulang semua
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def venv_python() -> str:
    cand = [ROOT / ".venv" / "Scripts" / "python.exe",
            ROOT / ".venv" / "bin" / "python"]
    for c in cand:
        if c.exists():
            return str(c)
    return sys.executable


def run(cmd: list[str]) -> int:
    print("+ " + " ".join(f'"{c}"' if " " in c else c for c in cmd), flush=True)
    return subprocess.call(cmd)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(ROOT / "Inbox-Sumber"))
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--batch-size", type=int, default=0,
                    help="0 = semua berkas dalam satu jalan")
    ap.add_argument("--no-ocr", action="store_true")
    ap.add_argument("--serve", action="store_true",
                    help="setelah build, jalankan viewer localhost dan buka browser")
    ap.add_argument("--port", type=int, default=8787, help="port viewer (--serve)")
    args = ap.parse_args()

    py = venv_python()
    src = Path(args.src)
    root = Path(args.root).resolve()
    if not src.exists():
        print(f"BLOCKER: folder sumber tidak ada: {src}")
        return 2
    docs = [p for p in src.rglob("*") if p.is_file()
            and not p.name.startswith("~$")]
    if not docs:
        print(f"Tidak ada berkas pada {src}. Letakkan dokumen di folder itu "
              f"lalu jalankan ulang.")
        return 1

    cmd = [py, str(ROOT / "tools" / "extract.py"), "--src", str(src),
           "--root", str(root)]
    if args.force:
        cmd.append("--force")
    if args.batch_size:
        cmd += ["--batch-size", str(args.batch_size)]
    if args.no_ocr:
        cmd.append("--no-ocr")
    rc = run(cmd)
    if rc != 0:
        print(f"extract.py keluar dengan kode {rc}; build tetap dijalankan "
              f"atas data yang sudah terekstrak.")

    rc2 = run([py, str(ROOT / "tools" / "build_vault.py"), "--root", str(root)])
    if rc2 != 0:
        print(f"BLOCKER: build_vault.py gagal (kode {rc2})")
        return rc2

    s = json.loads((root / ".index" / "build_summary.json").read_text("utf-8"))
    print("\n=== VERIFIKASI ===")
    print(f"Sumber        : {s['sumber_total']} (ok {s['sumber_ok']}, "
          f"gagal {s['sumber_gagal']}, dilewati {s['sumber_dilewati']}, "
          f"ditunda {s.get('sumber_ditunda', 0)})")
    print(f"Halaman/Sheet/Slide: {s['halaman']}/{s['sheet']}/{s['slide']}")
    print(f"Catatan .md   : {s['catatan_md']}  {s['catatan_per_tipe']}")
    print(f"Wikilink      : {s['wikilink']} (tanpa target: "
          f"{s['wikilink_tanpa_target']})")
    print(f"Frontmatter bermasalah: {len(s['frontmatter_bermasalah'])}")
    print(f"Konflik       : {s['konflik']}   Temuan sensitif: {s['temuan_sensitif']}")
    if s.get("unit_tidak_sinkron"):
        print(f"PERHATIAN unit tidak sinkron: {s['unit_tidak_sinkron']}")
    if s.get("catatan_lama_dihapus"):
        print(f"Catatan usang dihapus: {len(s['catatan_lama_dihapus'])}")
    print(f"\nVault: {root / 'Vault'}")
    print(f"Mulai dari: {root / 'Vault' / 'Home.md'}")
    if args.serve:
        print(f"\nMenjalankan viewer localhost di port {args.port} "
              f"(Ctrl+C untuk berhenti)…")
        return run([py, str(ROOT / "tools" / "serve.py"), "--root",
                    str(root / "Vault"), "--port", str(args.port), "--open"])
    print(f"Lihat di browser: .venv/Scripts/python.exe tools/serve.py --open")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
