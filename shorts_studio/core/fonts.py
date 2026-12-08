"""Gömülü OFL fontların yönetimi ve Türkçe uyumlu satır sarma.

Projede ``assets/fonts`` altında iki serif aile gömülüdür (SIL OFL 1.1):
  * EB Garamond        — Regular / Medium / SemiBold / Italic
  * Cormorant Garamond — Regular / Italic

Tüm dosyalar İ, ı, ş, ğ, ç, ö, ü, â, î, û gliflerini içerir (test_fonts.py doğrular).
"""
from __future__ import annotations

import functools
from pathlib import Path

from PIL import ImageFont

from ..config import FONTS_DIR, app_home, bundle_dir
from .models import FONT_FAMILIES, FONT_WEIGHTS

_WEIGHT_FILES = {
    "EB Garamond": {
        "regular": "EBGaramond-Regular.ttf",
        "medium": "EBGaramond-Medium.ttf",
        "semibold": "EBGaramond-SemiBold.ttf",
        "italic": "EBGaramond-Italic.ttf",
    },
    "Cormorant Garamond": {
        "regular": "CormorantGaramond-Regular.ttf",
        "medium": "CormorantGaramond-Regular.ttf",
        "semibold": "CormorantGaramond-Regular.ttf",
        "italic": "CormorantGaramond-Italic.ttf",
    },
}

# Windows'ta Türkçe karakterleri kapsayan sistem yedekleri (gömülü font bulunamazsa)
_SYSTEM_FALLBACKS = [
    "C:/Windows/Fonts/georgia.ttf",
    "C:/Windows/Fonts/times.ttf",
    "C:/Windows/Fonts/timesbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "/System/Library/Fonts/Times.ttc",
]


def fonts_root() -> Path:
    """Gömülü font dizini (PyInstaller'da _MEIPASS/assets/fonts)."""
    return FONTS_DIR


def font_path(family: str = "EB Garamond", weight: str = "regular") -> Path | None:
    family = family if family in _WEIGHT_FILES else "EB Garamond"
    weight = weight if weight in FONT_WEIGHTS else "regular"
    candidate = fonts_root() / _WEIGHT_FILES[family][weight]
    if candidate.exists():
        return candidate
    # Geliştirme sırasında farklı bir kök kullanılıyorsa
    alt = bundle_dir() / "assets" / "fonts" / candidate.name
    if alt.exists():
        return alt
    bundled_user = app_home() / "assets" / "fonts" / candidate.name
    if bundled_user.exists():
        return bundled_user
    return None


def fallback_font_path() -> Path | None:
    for candidate in _SYSTEM_FALLBACKS:
        p = Path(candidate)
        if p.exists():
            return p
    return None


@functools.lru_cache(maxsize=64)
def load_font(family: str, weight: str, size: int) -> ImageFont.FreeTypeFont:
    """Önbellekli FreeType font yükleyici. ``size`` piksel cinsindendir."""
    size = max(6, int(size))
    path = font_path(family, weight) or fallback_font_path()
    if path is None:  # son çare: Pillow'un dahili fontu
        return ImageFont.load_default()
    return ImageFont.truetype(str(path), size)


def available_families() -> list[str]:
    return list(FONT_FAMILIES)


# --------------------------------------------------------------------------- #
# Metin ölçüm / sarma
# --------------------------------------------------------------------------- #
def text_width(font: ImageFont.FreeTypeFont, text: str) -> int:
    if not text:
        return 0
    return int(round(font.getlength(text)))


def wrap_text(text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    """Kelime bazlı satır sarma; tek kelime sığmazsa karakterden böler.

    Türkçe'de kesme işareti ve noktalama korunur; kelimeler bozulmaz.
    """
    text = (text or "").strip()
    if not text:
        return []
    lines: list[str] = []
    current = ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if text_width(font, trial) <= max_width or not current:
            if text_width(font, trial) <= max_width:
                current = trial
                continue
            # Tek kelime satırdan uzun → karakter karakter böl
            piece = ""
            for ch in word:
                if text_width(font, piece + ch) <= max_width or not piece:
                    piece += ch
                else:
                    if current:
                        lines.append(current)
                        current = ""
                    lines.append(piece)
                    piece = ch
            current = piece
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def fit_font_size(
    text: str,
    family: str,
    weight: str,
    max_width: int,
    max_height: int,
    start_size: int,
    line_spacing: float,
    min_size: int = 22,
) -> tuple[int, list[str]]:
    """Metni verilen kutuya sığdıran en büyük font boyutunu ve satırları döndürür."""
    size = start_size
    while size > min_size:
        font = load_font(family, weight, size)
        lines = wrap_text(text, font, max_width)
        line_h = int(size * line_spacing)
        if len(lines) * line_h <= max_height:
            return size, lines
        size -= 2
    font = load_font(family, weight, min_size)
    return min_size, wrap_text(text, font, max_width)
