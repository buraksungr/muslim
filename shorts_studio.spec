# PyInstaller — tek klasörlük Windows .exe paketi
# -*- mode: python ; coding: utf-8 -*-
#
# Kullanım (build_windows.bat bunu otomatik yapar):
#   pyinstaller shorts_studio.spec --noconfirm --clean
#
# Çıktı: dist/ShortsStudio/ShortsStudio.exe  (tek klasör; DLL'ler yanında)
# Tek dosya (.exe) isterseniz aşağıdaki EXE(...) bloğunda
# `exclude_binaries=True` → False yapın ve COLLECT'i kaldırın (açılış yavaşlar,
# FFmpeg her açılışta geçici klasöre çıkarılır).

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs
import os

block_cipher = None
ROOT = os.path.abspath(os.getcwd())

datas = [
    ("assets/fonts", "assets/fonts"),
    ("assets/icon.png", "assets"),
    ("assets/icon.ico", "assets"),
]

# imageio_ffmpeg'in indirdiği FFmpeg ikilisi pakete dahil edilir
try:
    datas += collect_data_files("imageio_ffmpeg")
except Exception:
    pass

hiddenimports = [
    "PIL._tkinter_finder",
    "imageio_ffmpeg",
]

binaries = []
try:
    binaries += collect_dynamic_libs("cv2")
except Exception:
    pass

# Windows'ta arayüz konsolu olmadan başlar (console=False)
a = Analysis(
    ["shorts_studio/__main__.py"],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter", "matplotlib", "pandas", "scipy", "IPython", "notebook",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
        "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtMultimedia",
        "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtNetworkAuth",
        "PySide6.QtBluetooth", "PySide6.QtSql", "PySide6.QtTest",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ShortsStudio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="assets/icon.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ShortsStudio",
)
