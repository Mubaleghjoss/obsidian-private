#!/usr/bin/env python
"""Installed-like smoke test. Uses only a temporary Vault and never user data."""
from __future__ import annotations
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def main() -> int:
    with tempfile.TemporaryDirectory(prefix="obsidian-viewer-test-") as td:
        app = Path(td) / "ObsidianLocalViewer"
        inbox = app / "Vault" / "Inbox-Sumber"
        inbox.mkdir(parents=True)
        (inbox / "contoh.txt").write_text("Rapat lokal membahas arsip dan tindak lanjut.", encoding="utf-8")
        # Minimal valid one-page PDF, sufficient for PyMuPDF extraction.
        # Tiny valid PDF without a test dependency; extraction may find no text,
        # but it must still be discovered and represented as a source.
        (inbox / "dokumen-pdf.pdf").write_bytes(
            b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
            b"2 0 obj<</Type/Pages/Count 0/Kids[]>>endobj\n"
            b"trailer<</Root 1 0 R>>\n%%EOF\n")
        cmd = [sys.executable, str(ROOT / "tools" / "kb.py"), "--root", str(app),
               "--src", str(inbox), "--no-ocr"]
        run = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True)
        if run.returncode:
            print(run.stdout); print(run.stderr, file=sys.stderr); return run.returncode
        summary = json.loads((app / ".index" / "build_summary.json").read_text("utf-8"))
        source_notes = list((app / "Vault" / "01-Sources").glob("Sumber - *.md"))
        assert summary["sumber_total"] >= 2, summary
        assert summary["catatan_md"] > 0, summary
        assert len(source_notes) >= 2, source_notes
        assert (inbox / "contoh.txt").is_file() and (inbox / "dokumen-pdf.pdf").is_file()
        print(f"PASS sumber={summary['sumber_total']} notes={summary['catatan_md']} source_notes={len(source_notes)}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
