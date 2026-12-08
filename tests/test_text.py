"""Metin düzeni, daktilo zamanlaması ve Türkçe font testleri."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from muslim_studio.core.fonts import font_path, load_font, wrap_text  # noqa: E402
from muslim_studio.core.models import TextSpec  # noqa: E402
from muslim_studio.core.text import TextOverlay, build_layout, hex_to_rgb  # noqa: E402

W, H = 1080, 1920

TURKISH_SPECIAL = "İıŞşĞğÇçÖöÜüÂâÎîÛû"


def test_fonts_exist() -> None:
    assert font_path("EB Garamond", "regular") is not None
    assert font_path("Cormorant Garamond", "regular") is not None
    assert font_path("EB Garamond", "italic") is not None


def test_font_has_turkish_glyphs() -> None:
    """İnşirah ve tüm özel harfler fontta bulunmalı (gömülü OFL font)."""
    for family in ("EB Garamond", "Cormorant Garamond"):
        font = load_font(family, "regular", 48)
        width_insirah = font.getlength("İnşirah")
        assert width_insirah > 60, f"{family}: İnşirah çizilemedi"
        for ch in TURKISH_SPECIAL:
            assert font.getlength(ch) > 0, f"{family}: '{ch}' glifi eksik"


def test_hex_to_rgb() -> None:
    assert hex_to_rgb("#F3E4C2") == (243, 228, 194)
    assert hex_to_rgb("bozuk") == (243, 228, 194)


def test_wrap_text_respects_width() -> None:
    font = load_font("EB Garamond", "regular", 52)
    text = "Rabbin seni terk etmedi ve sana darılmadı; şüphesiz güçlükle beraber kolaylık vardır."
    lines = wrap_text(text, font, 560)
    assert len(lines) >= 2
    for line in lines:
        assert font.getlength(line) <= 560 + 1
    assert " ".join(lines).replace("  ", " ") == text


def test_wrap_single_long_word() -> None:
    font = load_font("EB Garamond", "regular", 80)
    lines = wrap_text("Muhakkak", font, 120)
    assert len(lines) > 1
    for line in lines:
        assert font.getlength(line) <= 121


def test_layout_contains_all_lines() -> None:
    spec = TextSpec(body="bir\niki\nüç")
    layout = build_layout(spec, W, H, 17.0)
    bodies = [ln for ln in layout.lines if ln.kind == "body"]
    assert [ln.text for ln in bodies] == ["bir", "iki", "üç"]
    assert layout.panel_rect is not None


def test_layout_shrinks_to_fit() -> None:
    spec = TextSpec(body="\n".join(["Uzun bir ayet satırı burada tekrar ediyor."] * 18), body_size=60)
    layout = build_layout(spec, W, H, 17.0)
    assert layout.body_font_size < 60
    for ln in layout.lines:
        assert ln.y_top + ln.line_height <= H, "satır çerçevenin dışına taştı"


def test_typewriter_finishes_at_75_percent() -> None:
    spec = TextSpec()
    duration = 17.0
    layout = build_layout(spec, W, H, duration)
    bodies = [ln for ln in layout.lines if ln.kind == "body"]
    last_char_time = max(ln.char_times[-1] for ln in bodies if ln.char_times)
    # Son karakter, hedefin (0.75*duration) hemen altında ya da civarında bitmeli
    assert last_char_time <= duration * 0.75 + spec.char_fade + 0.01
    assert last_char_time >= duration * 0.45
    # Karakterler kronolojik
    for ln in bodies:
        assert ln.char_times == sorted(ln.char_times)


def test_char_fade_duration_is_015() -> None:
    assert TextSpec().char_fade == 0.15


def test_composite_changes_pixels_and_fades() -> None:
    spec = TextSpec()
    overlay = TextOverlay(spec, W, H, 17.0)
    frame_mid = np.zeros((H, W, 3), np.uint8)
    overlay.composite(frame_mid, 12.0)
    assert frame_mid.sum() > 0
    # Yazı başlamadan önce gövde metni olmamalı (panel hariç)
    frame_early = np.zeros((H, W, 3), np.uint8)
    overlay.composite(frame_early, 0.0)
    assert frame_early.sum() > 0  # başlık/panel var
    # Son saniyede kararma: son kare metin bakımından daha koyu
    frame_end = np.zeros((H, W, 3), np.uint8)
    overlay.composite(frame_end, 17.0)
    assert frame_end.sum() < frame_mid.sum()


def test_long_body_does_not_crash() -> None:
    spec = TextSpec(body="çok uzun metin " * 400)
    overlay = TextOverlay(spec, W, H, 17.0)
    frame = np.zeros((H, W, 3), np.uint8)
    for t in (0.0, 2.0, 8.0, 13.0, 16.9):
        overlay.composite(frame, t)
    assert frame.sum() > 0
