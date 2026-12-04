"""Inti server viewer untuk widget desktop: memuat serve.py dan menjalankan
ThreadingHTTPServer di thread, tanpa subprocess dan tanpa jendela console."""
from __future__ import annotations

import importlib.util
import socket
import sys
import threading
import traceback
from pathlib import Path

# --- WAJIB: serve.py dimuat dinamis (spec_from_file_location), sehingga
# PyInstaller tidak dapat mendeteksi import di dalamnya. Modul stdlib yang
# dibutuhkan serve.py di-import statis di sini agar ikut dibundel ke .exe.
# Tanpa blok ini muncul: ModuleNotFoundError: No module named 'json'.
import argparse  # noqa: F401
import cgi  # noqa: F401
import ctypes  # noqa: F401
import email.utils  # noqa: F401
import http.server  # noqa: F401
import json  # noqa: F401
import mimetypes  # noqa: F401
import os  # noqa: F401
import re  # noqa: F401
import socketserver  # noqa: F401
import subprocess  # noqa: F401
import time  # noqa: F401
import urllib.parse  # noqa: F401
import webbrowser  # noqa: F401

HOST = "127.0.0.1"
PORT = 8787
URL = f"http://{HOST}:{PORT}/"


def base_dir() -> Path:
    """Folder aplikasi: folder exe saat frozen, folder projek saat .py."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


APP = base_dir()


def default_data_root() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    return base / "ObsidianLocalViewer"

def default_user_vault() -> Path:
    """Create the per-user frozen Vault skeleton without overwriting user data."""
    vault = default_data_root() / "Vault"
    (vault / "Inbox-Sumber").mkdir(parents=True, exist_ok=True)
    home = vault / "Home.md"
    if not home.exists(): home.write_text("# Home\n", encoding="utf-8")
    return vault

def project_dir(app: Path | None = None) -> Path:
    """Data root; explicit app remains supported for tests/source integrations."""
    if getattr(sys, "frozen", False) and app is None:
        return default_user_vault().parent
    return (app or APP).resolve()


def source_dir(project: Path) -> Path:
    """Pilih inbox lokal terpasang, termasuk inbox yang hidup di dalam Vault."""
    choices = (project / "Vault" / "Inbox-Sumber", project / "Inbox-Sumber")
    for path in choices:
        if path.is_dir():
            return path
    # Default aman: dibuat di dalam data Vault, bukan di folder program.
    choices[0].mkdir(parents=True, exist_ok=True)
    return choices[0]


def load_serve(app: Path | None = None):
    """Impor tools/serve.py lalu arahkan PROJECT/ASSETS ke folder aplikasi."""
    app = app or APP
    project = project_dir(app)
    if getattr(sys, "frozen", False):
        bundle = Path(getattr(sys, "_MEIPASS", app))
        src, assets = bundle / "tools" / "serve.py", bundle / "tools" / "web"
    else:
        src, assets = app / "tools" / "serve.py", app / "tools" / "web"
    spec = importlib.util.spec_from_file_location("obsidian_serve", src)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["obsidian_serve"] = mod
    spec.loader.exec_module(mod)
    mod.PROJECT = project
    mod.ASSETS = assets
    # Pipeline ikut bundle PyInstaller; data/cache tetap diarahkan ke Vault.
    mod.PIPELINE_TOOLS = (Path(getattr(sys, "_MEIPASS", app)) / "tools"
                          if getattr(sys, "frozen", False) else app / "tools")
    return mod


class ServerRunner:
    def __init__(self, app: Path | None = None, host: str = HOST, port: int = PORT) -> None:
        self.app = app or APP
        self.host = host
        self.port = port
        self.httpd = None
        self.thread = None
        self.error = ""

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/"

    @property
    def running(self) -> bool:
        return self.httpd is not None and self.thread is not None and self.thread.is_alive()

    def port_busy(self) -> bool:
        with socket.socket() as s:
            s.settimeout(0.4)
            return s.connect_ex((self.host, self.port)) == 0

    def start(self) -> bool:
        if self.running:
            return True
        self.error = ""
        try:
            root = project_dir(None if getattr(sys, "frozen", False) and self.app == APP else self.app)
            serve = load_serve(self.app)
            vault = root / "Vault"
            if not vault.is_dir():
                self.error = f"Folder Vault tidak ada:\n{vault}"
                return False
            saved_folder = serve.load_saved_folder(root)
            active_vault = saved_folder if saved_folder is not None else vault
            active_src = saved_folder if saved_folder is not None else source_dir(root)
            idx = serve.VaultIndex(active_vault)
            serve.Handler.index = idx
            serve.Handler.sync = serve.SourceSync(
                root, active_src, idx, enabled=True)
            if saved_folder is not None:
                serve.Handler.sync.stamp_file = saved_folder / ".index" / "viewer_src_sig.json"
            serve.Handler.config_root = root
            serve.Handler.allow_reveal = True
            idx.start_background_scan()
            # Jangan pernah mengizinkan konfigurasi widget mengikat ke jaringan.
            if self.host != HOST:
                self.error = "Host viewer wajib 127.0.0.1"
                return False
            self.httpd = serve.LocalViewerServer((HOST, self.port), serve.Handler)
            self.thread = threading.Thread(
                target=self.httpd.serve_forever, kwargs={"poll_interval": 0.3},
                daemon=True, name="viewer-http")
            self.thread.start()
            return True
        except Exception:
            self.error = traceback.format_exc(limit=3)
            try:
                (self.app / "viewer-error.log").write_text(
                    traceback.format_exc(), encoding="utf-8")
            except Exception:
                pass
            self.httpd = self.thread = None
            return False

    def stop(self) -> None:
        if self.httpd is not None:
            for fn in (self.httpd.shutdown, self.httpd.server_close):
                try:
                    fn()
                except Exception:
                    pass
        self.httpd = self.thread = None
