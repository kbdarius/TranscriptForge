# -*- mode: python ; coding: utf-8 -*-
import runpy

from PyInstaller.utils.hooks import collect_all
from PyInstaller.utils.hooks import copy_metadata

app_version = runpy.run_path("transcriptforge/version.py")["__version__"]

datas = []
binaries = []
hiddenimports = ["pythoncom", "pywintypes", "win32com.client", "win32timezone"]
datas += copy_metadata("github-copilot-sdk")
datas += [("assets/TranscriptForge.ico", "assets")]
tmp_ret = collect_all("whisper")
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all("resemblyzer")
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all("imageio_ffmpeg")
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all("copilot")
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]

a = Analysis(
    ["TranscriptForgeEntry.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name=f"TranscriptForge v{app_version}",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=["assets/TranscriptForge.ico"],
)
