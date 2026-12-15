"""Auto-updater aplikasi Obsidian Local Viewer via GitHub Releases."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

APP_VERSION = "1.0.10"
DEFAULT_REPO = "Mubaleghjoss/obsidian-private"
DEFAULT_ASSET = "ObsidianViewer.exe"
CONFIG_NAME = "updater_config.json"


def parse_version(tag: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", str(tag or ""))]
    return tuple(nums) if nums else (0,)


def is_newer_version(latest: str, current: str = APP_VERSION) -> bool:
    a = parse_version(latest)
    b = parse_version(current)
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def config_path(project_dir: Path) -> Path:
    return Path(project_dir) / CONFIG_NAME


def load_updater_config(project_dir: Path) -> dict:
    p = config_path(project_dir)
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {
                    "repo": str(data.get("repo") or DEFAULT_REPO).strip() or DEFAULT_REPO,
                    "token": str(data.get("token") or "").strip(),
                }
        except Exception:
            pass
    return {"repo": DEFAULT_REPO, "token": ""}


def save_updater_config(project_dir: Path, repo: str | None = None, token: str | None = None) -> dict:
    cur = load_updater_config(project_dir)
    if repo is not None:
        cur["repo"] = str(repo).strip() or DEFAULT_REPO
    if token is not None:
        cur["token"] = str(token).strip()
    p = config_path(project_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)
    return cur


def _headers(token: str = "", accept: str = "application/vnd.github+json") -> dict[str, str]:
    h = {
        "Accept": accept,
        "User-Agent": f"ObsidianLocalViewer/{APP_VERSION}",
    }
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def check_for_update(project_dir: Path, timeout: int = 12) -> dict:
    cfg = load_updater_config(project_dir)
    repo = cfg["repo"]
    token = cfg["token"]
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(url, headers=_headers(token))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            msg = (
                "Rilis tidak ditemukan atau repo bersifat private. "
                "Jika repo private, masukkan Token GitHub di Pengaturan Update."
                if not token
                else f"Akses GitHub ditolak atau rilis belum tersedia (HTTP {e.code})."
            )
            return {
                "ok": False,
                "error": msg,
                "private_auth_needed": not bool(token),
                "current_version": APP_VERSION,
                "repo": repo,
            }
        return {
            "ok": False,
            "error": f"Gagal memeriksa update (HTTP {e.code}).",
            "current_version": APP_VERSION,
            "repo": repo,
        }
    except Exception as e:
        return {
            "ok": False,
            "error": f"Tidak dapat terhubung ke GitHub: {e}",
            "current_version": APP_VERSION,
            "repo": repo,
        }

    tag = str(data.get("tag_name") or "").strip()
    assets = data.get("assets") or []
    exe_asset = next(
        (a for a in assets if str(a.get("name", "")).lower() == DEFAULT_ASSET.lower()),
        None,
    )
    if exe_asset is None:
        exe_asset = next(
            (a for a in assets if str(a.get("name", "")).lower().endswith(".exe")),
            None,
        )

    return {
        "ok": True,
        "current_version": APP_VERSION,
        "latest_version": tag.lstrip("v") or APP_VERSION,
        "tag_name": tag,
        "has_update": bool(tag) and is_newer_version(tag, APP_VERSION),
        "release_name": str(data.get("name") or tag),
        "notes": str(data.get("body") or "")[:1500],
        "html_url": str(data.get("html_url") or ""),
        "asset_name": exe_asset.get("name") if exe_asset else "",
        "asset_size": int(exe_asset.get("size") or 0) if exe_asset else 0,
        "asset_url": str(exe_asset.get("browser_download_url") or "") if exe_asset else "",
        "asset_api_url": str(exe_asset.get("url") or "") if exe_asset else "",
        "repo": repo,
        "is_frozen": bool(getattr(sys, "frozen", False)),
    }


def download_and_schedule_replace(
    project_dir: Path,
    asset_api_url: str = "",
    asset_url: str = "",
    target_exe: Path | None = None,
) -> dict:
    is_frozen = bool(getattr(sys, "frozen", False))
    if target_exe is None:
        if not is_frozen:
            return {
                "ok": False,
                "error": "Auto-replace hanya aktif pada file ObsidianViewer.exe (mode desktop).",
            }
        target_exe = Path(sys.executable).resolve()

    cfg = load_updater_config(project_dir)
    token = cfg["token"]
    dl_url = asset_api_url if (token and asset_api_url) else (asset_url or asset_api_url)
    if not dl_url:
        return {"ok": False, "error": "URL aset EXE tidak tersedia pada rilis ini."}

    accept = "application/octet-stream" if dl_url == asset_api_url else "*/*"
    req = urllib.request.Request(dl_url, headers=_headers(token, accept=accept))

    staged = target_exe.with_name(f"{target_exe.name}.new")
    try:
        with urllib.request.urlopen(req, timeout=180) as resp, open(staged, "wb") as out:
            while True:
                chunk = resp.read(262144)
                if not chunk:
                    break
                out.write(chunk)
        if not staged.is_file() or staged.stat().st_size < 1_000_000:
            if staged.exists():
                staged.unlink()
            return {"ok": False, "error": "Berkas unduhan tidak lengkap atau korup."}
    except Exception as e:
        if staged.exists():
            staged.unlink()
        return {"ok": False, "error": f"Gagal mengunduh update: {e}"}

    pid = os.getpid()
    bat = Path(tempfile.gettempdir()) / f"obsidian_update_{pid}.cmd"
    t_str = str(target_exe)
    s_str = str(staged)
    # The one-file bootloader can keep the EXE locked after the Python PID exits.
    # Only a successful replacement permits restart. Pass paths via the Unicode
    # environment so cmd does not reinterpret non-ASCII names or percent signs.
    script = r"""@echo off
setlocal DisableDelayedExpansion
set /a tries=0 >nul
:replace
move /Y "%VIEWER_STAGED%" "%VIEWER_TARGET%" >nul 2>&1
if errorlevel 1 goto retry
if exist "%VIEWER_STAGED%" goto retry
start "" "%VIEWER_TARGET%"
del "%~f0" >nul 2>&1 & exit /b 0
:retry
set /a tries+=1 >nul
if %tries% geq 60 goto failed
"%SystemRoot%\System32\ping.exe" -n 2 127.0.0.1 >nul
goto replace
:failed
>"%VIEWER_TARGET%.update.log" echo Gagal mengganti EXE. Tutup semua Obsidian Viewer dan periksa izin folder.
del "%~f0" >nul 2>&1 & exit /b 1
"""
    bat.write_text(script, encoding="ascii")

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(
        ["cmd.exe", "/d", "/c", str(bat)],
        creationflags=creationflags,
        close_fds=True,
        # The replacement must unpack independently after the old one-file parent exits.
        env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1",
             "VIEWER_STAGED": s_str, "VIEWER_TARGET": t_str},
    )
    return {"ok": True, "restarting": True, "staged": s_str, "target": t_str}
