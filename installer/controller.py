import subprocess, sys, urllib.request, webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import messagebox

APP = Path(__file__).resolve().parent.parent
URL = 'http://127.0.0.1:8787/'
proc = None


def healthy():
    try:
        with urllib.request.urlopen(URL, timeout=1) as r:
            return r.status == 200
    except Exception:
        return False


def stop():
    global proc
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
    proc = None


def refresh():
    ok = healthy()
    status.config(text='● Aktif' if ok else '● Tidak aktif',
                  fg='#22c55e' if ok else '#ef4444')
    open_btn.config(state=tk.NORMAL if ok else tk.DISABLED)
    start_btn.config(state=tk.DISABLED if ok else tk.NORMAL)
    stop_btn.config(state=tk.NORMAL if proc and proc.poll() is None else tk.DISABLED)
    root.after(1000, refresh)


def wait_until_ready(attempt=0):
    if healthy():
        refresh()
        webbrowser.open(URL)
    elif attempt < 20:
        root.after(500, lambda: wait_until_ready(attempt + 1))
    else:
        messagebox.showerror('Viewer belum siap',
                             'Server tidak merespons di http://127.0.0.1:8787/')
        refresh()


def start():
    global proc
    if healthy():
        webbrowser.open(URL)
        return
    try:
        proc = subprocess.Popen(
            [sys.executable, str(APP / 'tools' / 'serve.py'),
             '--host', '127.0.0.1', '--port', '8787'],
            cwd=str(APP), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        wait_until_ready()
    except Exception as exc:
        messagebox.showerror('Gagal mengaktifkan viewer', str(exc))


def open_viewer():
    if healthy():
        webbrowser.open(URL)
    else:
        messagebox.showwarning('Viewer belum aktif', 'Klik Aktifkan terlebih dahulu.')


def close():
    stop()
    root.destroy()


root = tk.Tk()
root.title('Obsidian Local Viewer')
root.geometry('430x220')
root.resizable(False, False)
root.protocol('WM_DELETE_WINDOW', close)
tk.Label(root, text='Obsidian Local Viewer', font=('Segoe UI', 16, 'bold')).pack(pady=(18, 4))
tk.Label(root, text='Server lokal: 127.0.0.1:8787', font=('Segoe UI', 10)).pack()
status = tk.Label(root, text='● Memeriksa...', font=('Segoe UI', 11, 'bold'))
status.pack(pady=12)
row = tk.Frame(root)
row.pack()
start_btn = tk.Button(row, text='Aktifkan', width=12, command=start)
start_btn.grid(row=0, column=0, padx=4)
stop_btn = tk.Button(row, text='Nonaktifkan', width=12, command=stop)
stop_btn.grid(row=0, column=1, padx=4)
open_btn = tk.Button(root, text='Buka Viewer / Obsidian', width=28, command=open_viewer)
open_btn.pack(pady=14)
root.after(100, refresh)
root.after(250, start)
root.mainloop()
