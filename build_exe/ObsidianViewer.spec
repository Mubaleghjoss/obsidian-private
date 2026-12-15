# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

# Resolve every build input from this spec's location.  PyInstaller may turn
# these into absolute paths internally, but the checked-in recipe is portable.
# SPECPATH is the directory containing this spec (build_exe), not the spec
# filename.  Therefore the repository root is its parent.
SPEC_DIR = Path(SPECPATH).resolve()
ROOT = SPEC_DIR.parent
INSTALLER = ROOT / 'installer'
TOOLS = ROOT / 'tools'

for required in (INSTALLER / 'viewer_widget.py', TOOLS / 'serve.py',
                 TOOLS / 'web' / 'index.html'):
    if not required.is_file():
        raise FileNotFoundError(f'Build input missing: {required}')

a = Analysis(
    [str(INSTALLER / 'viewer_widget.py')],
    pathex=[str(INSTALLER), str(TOOLS)],
    binaries=[],
    datas=[
        (str(TOOLS / 'serve.py'), 'tools'),
        (str(TOOLS / 'kb.py'), 'tools'),
        (str(TOOLS / 'extract.py'), 'tools'),
        (str(TOOLS / 'build_vault.py'), 'tools'),
        (str(TOOLS / 'updater.py'), 'tools'),
        (str(TOOLS / 'win_ocr.ps1'), 'tools'),
        (str(TOOLS / 'web'), 'tools/web'),
        (str(INSTALLER / 'assets' / 'viewer.ico'), 'assets'),
    ],
    # serve.py is loaded dynamically, so Analysis cannot discover its imports.
    # Explicitly bundle every direct stdlib/runtime import plus extractors.
    hiddenimports=[
        'argparse', 'cgi', 'collections', 'contextlib', 'datetime', 'hashlib',
        'html.parser', 'http', 'http.server', 'importlib', 'importlib.util', 'io', 'json',
        'mimetypes', 'os', 'pathlib', 're', 'shutil', 'socket', 'socketserver',
        'subprocess', 'sys', 'threading', 'time', 'urllib', 'urllib.parse',
        'webbrowser', 'zipfile', 'email.utils', 'csv', 'tempfile',
        'xml', 'xml.etree.ElementTree',
        'fitz', 'docx', 'openpyxl', 'pptx', 'chardet', 'yaml', 'webview', 'tkinter.filedialog',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'numpy', 'pandas', 'scipy', 'matplotlib',
        'pytest', 'IPython', 'jupyter', 'notebook', 'jedi',
        'setuptools', 'pkg_resources', 'pip', 'wheel',
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name='ObsidianViewer', debug=False, bootloader_ignore_signals=False,
    strip=False, upx=True, upx_exclude=[], runtime_tmpdir=None, console=False,
    icon=str(INSTALLER / 'assets' / 'viewer.ico'),
    disable_windowed_traceback=False, argv_emulation=False, target_arch=None,
    codesign_identity=None, entitlements_file=None,
)
