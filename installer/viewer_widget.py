"""Aplikasi desktop Obsidian Local Viewer (jendela WebView2 mandiri).

Server viewer berjalan DI DALAM proses ini (thread) di 127.0.0.1:8787,
lalu langsung membuka antarmuka penuh di jendela desktop (Edge WebView2)
tanpa jendela console dan tanpa perlu membuka browser eksternal.
Jika WebView2 gagal dimuat, otomatis fallback ke widget ringkas + browser.
"""
from __future__ import annotations

import ctypes
import os
import sys
import webbrowser
from pathlib import Path

import tkinter as tk
from tkinter import messagebox

# PyInstaller windowed menetapkan stdout/stderr ke None.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

# Identitas aplikasi tersendiri di taskbar Windows.
if sys.platform == "win32":
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "ObsidianLocalViewer.Desktop.1"
        )
    except (AttributeError, OSError):
        pass


def _icon_path() -> Path | None:
    bundle = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    icon = bundle / "assets" / "viewer.ico"
    return icon if icon.is_file() else None


def install_icon(window: tk.Tk) -> None:
    icon = _icon_path()
    if icon is not None:
        try:
            window.iconbitmap(default=str(icon))
        except tk.TclError:
            pass


if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from viewer_core import HOST, PORT, ServerRunner, default_data_root, load_serve  # noqa: E402


def _cli_server_requested(argv: list[str]) -> bool:
    """Gunakan mode server headless bila exe dipanggil seperti serve.py."""
    server_options = {
        "--host", "--port", "--root", "--src", "--open",
        "--no-autosync", "--no-reveal",
    }
    return any(arg.split("=", 1)[0] in server_options for arg in argv[1:])


if _cli_server_requested(sys.argv):
    raise SystemExit(load_serve().main())


def _run_tk_fallback(runner: ServerRunner) -> None:
    """Fallback ringan jika WebView2 tidak tersedia di sistem."""
    BG, FG, DIM = "#111827", "#e5e7eb", "#9ca3af"
    ON, OFF, ACC = "#22c55e", "#ef4444", "#38bdf8"
    URL = runner.url

    root = tk.Tk()
    root.title("Obsidian Viewer")
    install_icon(root)
    root.configure(bg=BG)
    root.resizable(False, False)
    root.attributes("-topmost", True)
    root.geometry("270x170+90+90")
    root.protocol("WM_DELETE_WINDOW", lambda: on_close())

    frame = tk.Frame(root, bg=BG, highlightbackground="#334155", highlightthickness=1)
    frame.pack(fill="both", expand=True)

    tk.Label(frame, text="Obsidian Viewer", bg=BG, fg=FG,
             font=("Segoe UI", 11, "bold")).pack(pady=(8, 0))
    led = tk.Label(frame, text="●  Memeriksa...", bg=BG, fg=DIM,
                   font=("Segoe UI", 10, "bold"))
    led.pack(pady=(12, 2))
    tk.Label(frame, text=f"{HOST}:{PORT}", bg=BG, fg=DIM,
             font=("Consolas", 8)).pack()

    toggle = tk.Button(frame, text="Aktifkan", width=24, relief="flat", bg="#1f2937",
                       fg=FG, activebackground="#374151", activeforeground=FG,
                       cursor="hand2", font=("Segoe UI", 9, "bold"))
    toggle.pack(pady=(10, 4))
    link = tk.Label(frame, text="Buka Viewer / Obsidian", bg=BG, fg=DIM,
                    font=("Segoe UI", 9, "underline"))
    link.pack()

    def paint() -> None:
        up = runner.running or runner.port_busy()
        led.config(text="●  Aktif" if up else "●  Tidak aktif", fg=ON if up else OFF)
        toggle.config(text="Nonaktifkan" if up else "Aktifkan")
        link.config(fg=ACC if up else DIM, cursor="hand2" if up else "arrow")

    def tick() -> None:
        paint()
        root.after(1000, tick)

    def on_toggle(_evt=None) -> None:
        if runner.running:
            runner.stop()
        elif runner.port_busy():
            messagebox.showinfo(
                "Sudah aktif",
                f"Port {PORT} sudah dipakai viewer lain.\nGunakan tautan buka viewer.",
            )
        elif runner.start():
            root.after(400, lambda: webbrowser.open(URL))
        else:
            messagebox.showerror(
                "Gagal mengaktifkan viewer",
                runner.error or "penyebab tidak diketahui",
            )
        paint()

    def on_link(_evt=None) -> None:
        if runner.running or runner.port_busy():
            webbrowser.open(URL)
        else:
            messagebox.showwarning("Viewer belum aktif", "Klik Aktifkan terlebih dahulu.")

    def on_close(_evt=None) -> None:
        runner.stop()
        root.destroy()

    toggle.config(command=on_toggle)
    link.bind("<Button-1>", on_link)

    root.after(150, tick)
    root.after(300, on_toggle)
    root.mainloop()


def main() -> None:
    runner = ServerRunner()
    if not runner.port_busy():
        if not runner.start():
            root = tk.Tk()
            root.withdraw()
            install_icon(root)
            messagebox.showerror(
                "Gagal menjalankan Obsidian Viewer",
                runner.error or "Server lokal tidak dapat dimulai.",
            )
            root.destroy()
            return

    try:
        import webview

        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True

        storage = default_data_root() / "WebView2"
        storage.mkdir(parents=True, exist_ok=True)
        icon = _icon_path()

        webview.create_window(
            "Obsidian Local Viewer",
            runner.url,
            width=1280,
            height=820,
            min_size=(900, 600),
            resizable=True,
            text_select=True,
            zoomable=True,
            background_color="#0e131b",
        )
        webview.start(
            gui="edgechromium",
            private_mode=False,
            storage_path=str(storage),
            icon=str(icon) if icon else None,
        )
    except Exception:
        _run_tk_fallback(runner)
    finally:
        runner.stop()


if __name__ == "__main__":
    main()
