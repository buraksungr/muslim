# PyInstaller — tek klasörlük Windows .exe paketi
# -*- mode: python ; coding: utf-8 -*-
#
# Kullanım (build_windows.bat ve .github/workflows/release.yml bunu kullanır):
#   pyinstaller muslim_studio.spec --noconfirm --clean
#
# Çıktı: dist/MuslimStudio/MuslimStudio.exe  (tek klasör; DLL'ler ve eklentiler yanında)
#
# Notlar:
#  * Giriş noktası ``launcher.py``'dir: PyInstaller betiği script olarak çalıştırdığı
#    için ``muslim_studio/__main__.py`` içindeki göreli importlar kırılırdı.
#  * imageio-ffmpeg'in FFmpeg ikilisi AÇIKÇA ``imageio_ffmpeg/binaries`` altına
#    kopyalanır (çalışma anında ``writer.resolve_ffmpeg`` buraya bakar).
#  * ``console=False``: konsol penceresi yok. Bu yüzden --selftest çıktısı
#    build/CI tarafından dosyaya yönlendirilerek okunur (bkz. build_windows.bat).
#  * Tek dosya (.exe) isterseniz EXE(...) içinde ``exclude_binaries=False`` yapın ve
#    COLLECT bloğunu kaldırın (açılış yavaşlar; FFmpeg her açılışta geçici klasöre çıkar).

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = Path(os.path.abspath(os.getcwd()))
# NOT: ``cipher`` PyInstaller 6'da kaldırıldı; "cipher=None" bile hata verir.
# Bu yüzden cipher hiçbir yerde kullanılmıyor.

datas = [
    ("assets/fonts", "assets/fonts"),
    ("assets/icon.png", "assets"),
    ("assets/icon.ico", "assets"),
    ("assets/check.png", "assets"),
    # v1.2.1: gömülü SVG simge seti (glif/emoji simge yok)
    ("assets/icons", "assets/icons"),
]

# --- FFmpeg: imageio-ffmpeg ile gelen ikiliyi pakete koy -----------------------
ffmpeg_exe = None
try:
    import imageio_ffmpeg

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
except Exception as exc:  # pragma: no cover
    print(f"[spec] UYARI: imageio_ffmpeg ikilisi bulunamadi: {exc}")

if ffmpeg_exe and Path(ffmpeg_exe).exists():
    datas.append((ffmpeg_exe, "imageio_ffmpeg/binaries"))
    print(f"[spec] FFmpeg pakete ekleniyor: {ffmpeg_exe}")
else:
    # Yine de bildiğimiz konumları tara (frozen cache vb.)
    for pattern in ("**/site-packages/imageio_ffmpeg/binaries/ffmpeg*",
                    os.path.expanduser("~/**/imageio_ffmpeg/binaries/ffmpeg*")):
        hits = [p for p in Path(ROOT).glob(pattern) if p.is_file()]
        if hits:
            datas.append((str(hits[0]), "imageio_ffmpeg/binaries"))
            print(f"[spec] FFmpeg (yedek tarama) pakete ekleniyor: {hits[0]}")
            break

# imageio_ffmpeg paket verisi (varsa)
try:
    datas += collect_data_files("imageio_ffmpeg")
except Exception:
    pass

# --- Qt eklentileri (qwindows / offscreen / stiller / görüntü formatları) ------
# --- PyInstaller sürüm uyumluluğu -------------------------------------------
# PyInstaller >= 6 bu iki anahtarı KALDIRDI ve verilirse hata veriyor; <= 5 ise
# kabul ediyor. Sürüme göre koşullu ekliyoruz.
def _analysis_accepts(name: str) -> bool:
    try:
        import inspect

        from PyInstaller.building.build_main import Analysis

        return name in inspect.signature(Analysis.__init__).parameters
    except Exception:  # pragma: no cover
        return False


SPEC_COMPAT = {}
if _analysis_accepts("win_no_prefer_redirects"):
    SPEC_COMPAT["win_no_prefer_redirects"] = False
if _analysis_accepts("win_private_assemblies"):
    SPEC_COMPAT["win_private_assemblies"] = False

hiddenimports = [
    # "Ön dinle": QtMultimedia + arka uç eklentileri (windowsmediafoundation/ffmpeg)
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PIL._tkinter_finder",
    "imageio_ffmpeg",
    "imageio_ffmpeg.binaries",
    # SVG simgeler: QSvgRenderer + Qt SVG eklenti motoru
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
]
try:
    from PyInstaller.utils.hooks import collect_submodules

    hiddenimports += collect_submodules("imageio_ffmpeg")
except Exception:
    pass

# Qt Multimedia eklentileri (medya arka uçları: windowsmediafoundation, ffmpeg).
# PyInstaller'ın PySide6 kancası bunları çoğu zaman getirir; yine de açıkça
# topluyoruz ki kurulu .exe'de "Ön dinle" ve video önizleme sessiz kalmasın.
#
# DİKKAT: ``binaries`` listesi burada **oluşturulur**; sonradan ``binaries = []``
# ile sıfırlanırsa toplanan Qt6Multimedia* DLL'leri sessizce kaybolur (v1.1.0'da
# bu hata vardı: döngü NameError'a düşüp yutuluyordu).
binaries = []
try:
    from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

    for pkg in ("PySide6",):
        # ``imageformats`` → SVG okuyucu, ``iconengines`` → QIcon SVG motoru
        for pattern in ("plugins/multimedia/*", "plugins/tls/*",
                        "plugins/imageformats/*", "plugins/iconengines/*"):
            try:
                datas += collect_data_files(pkg, includes=[pattern])
            except Exception:
                pass
        try:
            binaries += collect_dynamic_libs(pkg, search_patterns=["Qt6Multimedia*"])
        except Exception:
            pass
except Exception as exc:  # pragma: no cover
    print(f"[spec] UYARI: Qt Multimedia eklentileri: {exc}")

try:
    binaries += collect_dynamic_libs("cv2")
except Exception as exc:  # pragma: no cover
    print(f"[spec] UYARI: cv2 dinamik kutuphaneleri: {exc}")

a = Analysis(
    ["launcher.py"],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter", "matplotlib", "pandas", "scipy", "IPython", "notebook",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
        "PySide6.QtQuick", "PySide6.QtQml",
        # DİKKAT: PySide6.QtMultimedia **hariç tutulmamalı** — "Ön dinle"
        # düğmeleri buna bağlı (v1.0.3'te yanlışlıkla dışlanmıştı, ses çıkmıyordu).
        "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtNetworkAuth",
        "PySide6.QtBluetooth", "PySide6.QtSql", "PySide6.QtTest",
        "PySide6.Qt3DCore", "PySide6.Qt3DRender",
    ],
    # PyInstaller 4-5 uyumluluğu için yalnızca destekleniyorsa eklenir
    **SPEC_COMPAT,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MuslimStudio",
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
    name="MuslimStudio",
)

# NOT: Paket içeriği doğrulaması BURADA YAPILMAZ.
# Spec dosyası, derleme başlamadan ÖNCE değerlendirilir; dist/ o an henüz oluşmamıştır.
# Doğrulama derleme bittikten sonra yapılır:
#   * build_windows.bat  → exe + fontlar + FFmpeg + qwindows.dll kontrolü, smoke test
#   * .github/workflows/release.yml → aynı kontroller + exe --selftest
