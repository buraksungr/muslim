"""Paket içeriğini doğrular (Windows'ta PyInstaller çıktısı için).

Kullanım::

    python tools/verify_bundle.py dist/ShortsStudio

Kontroller:
  * ``ShortsStudio.exe`` var mı
  * FFmpeg ikilisi pakette mi (imageio_ffmpeg/binaries/ffmpeg*.exe)
  * gömülü OFL fontlar (Türkçe destekli) pakette mi
  * Qt platform eklentisi (qwindows.dll) pakette mi
  * ``assets/check.png`` (QSS onay kutusu) pakette mi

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
    "assets/icon.png",
    "assets/check.png",
]


def check(dist: Path) -> list[str]:
    problems: list[str] = []
    if not (dist / "ShortsStudio.exe").is_file():
        problems.append("ShortsStudio.exe yok")
    for rel in REQUIRED_DATA:
        if not (dist / rel).is_file():
            problems.append(f"eksik veri: {rel}")
    if not any((dist / "imageio_ffmpeg" / "binaries").glob("ffmpeg*")):
        problems.append("FFmpeg ikilisi pakette yok (imageio_ffmpeg/binaries)")
    if not list(dist.rglob("qwindows.dll")):
        problems.append("Qt platform eklentisi qwindows.dll pakette yok")
    return problems


def main(argv: list[str]) -> int:
    dist = Path(argv[1] if len(argv) > 1 else "dist/ShortsStudio")
    if not dist.is_dir():
        print(f"[HATA] Klasör yok: {dist}", file=sys.stderr)
        return 1
    problems = check(dist)
    size_mb = sum(f.stat().st_size for f in dist.rglob("*") if f.is_file()) / 1024 / 1024
    files = sum(1 for f in dist.rglob("*") if f.is_file())
    if problems:
        for p in problems:
            print(f"[HATA] {p}", file=sys.stderr)
        return 1
    print(f"[OK] Paket doğrulandı: {files} dosya, {size_mb:.1f} MB ({dist})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
