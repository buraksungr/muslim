"""Paket içeriğini doğrular (Windows'ta PyInstaller çıktısı için).

Kullanım::

    python tools/verify_bundle.py dist/MuslimStudio

Kontroller:
  * ``MuslimStudio.exe`` var mı
  * FFmpeg ikilisi pakette mi (imageio_ffmpeg/binaries/ffmpeg*.exe)
  * gömülü OFL fontlar (Türkçe destekli) pakette mi
  * Qt platform eklentisi (qwindows.dll) pakette mi
  * **Qt Multimedia** (``QtMultimedia.pyd`` + ``multimedia/windows`` eklentisi) —
    v1.0.3'te eksikti ve "Ön dinle" sessizce başarısız oluyordu
  * gömülü Inter arayüz fontu (``assets/fonts/InterVariable.ttf``, OFL)
  * ``assets/check.png`` (QSS onay kutusu) pakette mi
  * **SVG simge seti** (``assets/icons/*.svg``) pakette mi ve Qt SVG motoru
    (``imageformats/qsvg.dll`` + ``iconengines/qsvgicon.dll``) var mı —
    v1.2.0'da glif simgeler Windows'ta boş görünüyordu (v1.2.1 düzeltmesi)

PyInstaller 6 tek klasör düzeninde veri dosyaları ``_internal/`` altına konur
(``sys._MEIPASS`` de orayı gösterir), PyInstaller 5 ise köke koyar. Bu yüzden
arama hem kökte hem ``_internal/`` altında yapılır.

Eksik varsa çıkış kodu 1'dir; CI bunu derleme hatası sayar.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Windows konsolu (cp1252/cp437) Türkçe karakterleri kodlayamaz:
#   UnicodeEncodeError: 'charmap' codec can't encode character '\u011f'
# CI ve build_windows.bat çıktısı bozulmasın / betik çökmesin diye stdout+stderr
# her zaman UTF-8'e ayarlanır (hata toleranslı).
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        pass

REQUIRED_DATA = [
    "assets/fonts/EBGaramond-Regular.ttf",
    "assets/fonts/EBGaramond-SemiBold.ttf",
    "assets/fonts/CormorantGaramond-Regular.ttf",
    "assets/fonts/InterVariable.ttf",       # arayüz fontu (OFL 1.1)
    "assets/icon.png",
    "assets/check.png",
    "assets/icons/play.svg",
    "assets/icons/pause.svg",
    "assets/icons/music.svg",
    "assets/icons/render.svg",
]

#: Pakette bulunması gereken simge sayısı (tek simge eksikse düğme boş kalır)
MIN_ICON_FILES = 20

#: PyInstaller 6: ``dist/App/_internal/...``, PyInstaller 5: ``dist/App/...``
SEARCH_ROOTS = ("", "_internal")


def _find(dist: Path, rel: str) -> Path | None:
    for root in SEARCH_ROOTS:
        candidate = dist / root / rel if root else dist / rel
        if candidate.is_file():
            return candidate
    return None


def _find_glob(dist: Path, pattern: str):
    for root in SEARCH_ROOTS:
        base = dist / root if root else dist
        hits = sorted(p for p in base.glob(pattern) if p.is_file())
        if hits:
            return hits
    return []


def check(dist: Path) -> list[str]:
    problems: list[str] = []
    if not (dist / "MuslimStudio.exe").is_file():
        problems.append("MuslimStudio.exe yok")

    for rel in REQUIRED_DATA:
        if _find(dist, rel) is None:
            problems.append(f"eksik veri: {rel} (kök ve _internal altında arandı)")

    if not _find_glob(dist, "imageio_ffmpeg/binaries/ffmpeg*"):
        # Bazı sürümlerde ikili doğrudan kökte olur
        if not _find_glob(dist, "ffmpeg*.exe"):
            problems.append("FFmpeg ikilisi pakette yok (imageio_ffmpeg/binaries)")

    if not list(dist.rglob("qwindows.dll")):
        problems.append("Qt platform eklentisi qwindows.dll pakette yok")

    # Qt Multimedia: "Ön dinle" ve video önizlemesinde müzik buna bağlı.
    # Windows'ta modül "Qt6Multimedia.dll" + "multimedia/windows/..." eklentisi
    # olarak gelir; Linux'ta "libQt6Multimedia.so.6".
    multimedia_core = (list(dist.rglob("Qt6Multimedia.dll"))
                       or list(dist.rglob("libQt6Multimedia.so*"))
                       or list(dist.rglob("QtMultimedia.pyd")))
    if not multimedia_core:
        problems.append("Qt Multimedia modülü pakette yok (Qt6Multimedia.dll) — "
                        "Ön dinle sessiz kalır")
    elif not list(dist.rglob("multimedia/*")):
        problems.append("Qt Multimedia eklentisi pakette yok (multimedia/windows)")

    # --- SVG simgeler (v1.2.1) ------------------------------------------- #
    icons = _find_glob(dist, "assets/icons/*.svg")
    if len(icons) < MIN_ICON_FILES:
        problems.append(f"SVG simge seti eksik: {len(icons)} dosya "
                        f"(en az {MIN_ICON_FILES}) — assets/icons")

    # Qt SVG motoru: QSvgRenderer (Qt6Svg.dll) + imageformats/iconengines eklentileri
    svg_core = (list(dist.rglob("Qt6Svg.dll")) or list(dist.rglob("libQt6Svg.so*"))
                or list(dist.rglob("QtSvg.pyd")))
    if not svg_core:
        problems.append("Qt SVG modülü pakette yok (Qt6Svg.dll) — simgeler boş kalır")
    image_plugins = [p.name for p in dist.rglob("imageformats/*")]
    if not any("svg" in name.lower() for name in image_plugins):
        problems.append("imageformats/qsvg eklentisi pakette yok — SVG okunamaz")
    icon_engines = [p.name for p in dist.rglob("iconengines/*")]
    if not any("svg" in name.lower() for name in icon_engines):
        problems.append("iconengines/qsvgicon eklentisi pakette yok — QIcon SVG çizemez")

    return problems


def main(argv: list[str]) -> int:
    dist = Path(argv[1] if len(argv) > 1 else "dist/MuslimStudio")
    if not dist.is_dir():
        print(f"[HATA] Klasör yok: {dist}", file=sys.stderr)
        return 1
    problems = check(dist)
    if problems:
        for problem in problems:
            print(f"[HATA] {problem}", file=sys.stderr)
        return 1
    size_mb = sum(f.stat().st_size for f in dist.rglob("*") if f.is_file()) / 1024 / 1024
    files = sum(1 for f in dist.rglob("*") if f.is_file())
    print(f"[OK] Paket doğrulandı: {files} dosya, {size_mb:.1f} MB ({dist})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
