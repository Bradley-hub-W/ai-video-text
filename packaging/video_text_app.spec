# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir build for AI Video Text.

Build from the repository root:
    python -m PyInstaller packaging/video_text_app.spec --noconfirm --clean

The packaged app expects FFmpeg either on PATH or at
<app_dir>/vendor/ffmpeg/bin/{ffmpeg,ffprobe}[.exe]. See docs/packaging.md.
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

project_root = Path(SPECPATH).resolve().parent
src = project_root / "src"

datas = collect_data_files(
    "video_text_app",
    includes=["**/*.qss", "**/*.sql", "**/*.json", "**/*.md"],
)
binaries = []
hiddenimports = collect_submodules("video_text_app")
hiddenimports += [
    "video_text_app.workers.transcribe_worker",
    "pypdf",
    "docx",
    "yt_dlp",
    "faster_whisper",
]

for package in (
    "faster_whisper",
    "ctranslate2",
    "av",
    "tokenizers",
    "huggingface_hub",
    "yt_dlp",
):
    try:
        package_datas, package_binaries, package_hidden = collect_all(package)
        datas += package_datas
        binaries += package_binaries
        hiddenimports += package_hidden
    except Exception:
        # Optional or platform-specific packages may be absent; runtime produces a
        # readable error if they are required.
        pass

# PySide6 hooks are provided by PyInstaller.

a = Analysis(
    [str(src / "video_text_app" / "main.py")],
    pathex=[str(src)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "mypy", "ruff", "pygame"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ai-video-text",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(project_root / "packaging" / "app.ico"),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ai-video-text",
)
