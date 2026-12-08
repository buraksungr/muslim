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


def test_reveal_finishes_near_75_percent() -> None:
    """v1.2.1: daktilo/imleç yok — satırlar maske ile akar, ~%75'te biter."""
    spec = TextSpec()
    duration = 17.0
    layout = build_layout(spec, W, H, duration)
    bodies = [ln for ln in layout.lines if ln.kind == "body"]
    assert bodies
    last_end = max(ln.reveal_end for ln in bodies)
    assert last_end <= duration * 0.75 + 0.05
    assert last_end >= duration * 0.45
    # Satırlar kronolojik ve üst üste binmez
    starts = [ln.reveal_start for ln in bodies]
    assert starts == sorted(starts)
    for earlier, later in zip(bodies, bodies[1:]):
        assert later.reveal_start >= earlier.reveal_start


def test_no_cursor_and_no_char_times() -> None:
    """İmleç alanı ve harf zamanları tamamen kaldırıldı."""
    spec = TextSpec()
    assert not hasattr(spec, "cursor")
    assert not hasattr(spec, "char_fade")
    layout = build_layout(spec, W, H, 17.0)
    assert not hasattr(layout, "cursor")
    for line in layout.lines:
        assert not hasattr(line, "char_times")


def test_reveal_modes() -> None:
    from muslim_studio.core.models import REVEAL_MODES

    assert REVEAL_MODES["flow"] == "Akıcı"
    assert REVEAL_MODES["word"] == "Kelime kelime"
    spec = TextSpec(reveal_mode="word")
    overlay = TextOverlay(spec, W, H, 12.0)
    frame = np.zeros((H, W, 3), np.uint8)
    overlay.composite(frame, 8.0)
    assert frame.sum() > 0


def test_flow_mask_has_soft_edge() -> None:
    """Maske kenarı yumuşak olmalı: aynı satırda kısmi opaklıkta pikseller."""
    import numpy as np

    spec = TextSpec(body="Merhaba dünya bu bir deneme satırıdır gerçekten")
    overlay = TextOverlay(spec, W, H, 17.0)
    lay = overlay.layout
    line = next(ln for ln in lay.lines if ln.kind == "body")
    mid = line.reveal_start + 0.55 * (line.reveal_end - line.reveal_start)
    frame_a = np.zeros((H, W, 3), np.uint8)
    overlay.composite(frame_a, mid)
    assert frame_a.sum() > 0
    reveal = overlay._reveal_map(line, mid)
    assert reveal is not None
    # Kenarda 0 < alpha < 255 olan pikseller var (yarım harf değil, gradyan)
    assert ((reveal > 8) & (reveal < 248)).any()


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
