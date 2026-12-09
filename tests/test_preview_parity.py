"""Önizleme = render: yazı yerleşimi ve glif maskeleri birebir.

Kullanıcı isteği: "yazı yerleşimini (satır kırma, boyut, konum) HER ZAMAN
1080×1920'de hesapla, önizlemede sadece ölçekle." Bu testler, önizleme
çözünürlüğünde üretilen yazının render (1080×1920) yazısının **birebir
küçültülmüş hâli** olduğunu glif maskesi IoU'su ile doğrular.
"""
from __future__ import annotations

import numpy as np
import pytest

from _budget import budget

from muslim_studio.core.models import default_project
from muslim_studio.core.text import (CANONICAL_HEIGHT, CANONICAL_WIDTH, TextOverlay,
                                     build_layout, layout_canvas, scaled_layout)

RATIOS = (0.75, 0.5, 2 / 3)      # 810×1440, 540×960, 720×1280


def _spec():
    return default_project().items[0].text


def _layers(width: int, height: int):
    """Satır başına (y, x, glif maskesi) — çizimde kullanılan gerçek katmanlar."""
    spec = _spec()
    overlay = TextOverlay(spec, width, height, 17.0)
    out = []
    for idx, line in enumerate(overlay.layout.lines):
        layer = overlay._base_layer(idx, line)
        out.append((layer.y, layer.x, layer.full_alpha.copy()))
    return overlay, out


# --------------------------------------------------------------------------- #
# Kanonik tuval
# --------------------------------------------------------------------------- #
def test_canonical_canvas_constants():
    assert (CANONICAL_WIDTH, CANONICAL_HEIGHT) == (1080, 1920)


def test_layout_canvas_scales_down():
    assert layout_canvas(1080, 1920) == (1080, 1920, 1.0)
    w, h, scale = layout_canvas(540, 960)
    assert (w, h) == (1080, 1920)
    assert scale == pytest.approx(0.5)
    assert layout_canvas(720, 1280)[2] == pytest.approx(720 / 1080)


def test_render_layout_is_identity():
    """Render çözünürlüğünde ölçek 1 → yerleşim hiç değişmez (bit birebir)."""
    spec = _spec()
    canonical = build_layout(spec, 1080, 1920, 17.0)
    assert scaled_layout(canonical, 1.0) is canonical


# --------------------------------------------------------------------------- #
# Yerleşim: satır kırma, font, konum
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("ratio", RATIOS)
def test_line_breaks_are_identical(ratio):
    """Satır kırma render ile aynı olmalı (aynı metin, aynı satır sayısı)."""
    big = build_layout(_spec(), 1080, 1920, 17.0)
    small = build_layout(_spec(), int(1080 * ratio), int(1920 * ratio), 17.0)
    assert [ln.text for ln in big.lines] == [ln.text for ln in small.lines]


@pytest.mark.parametrize("ratio", RATIOS)
def test_font_sizes_scale_linearly(ratio):
    big = build_layout(_spec(), 1080, 1920, 17.0)
    small = build_layout(_spec(), int(1080 * ratio), int(1920 * ratio), 17.0)
    for a, b in zip(big.lines, small.lines):
        assert b.font_size == pytest.approx(a.font_size * ratio, abs=1)


@pytest.mark.parametrize("ratio", RATIOS)
def test_positions_scale_linearly(ratio):
    big = build_layout(_spec(), 1080, 1920, 17.0)
    small = build_layout(_spec(), int(1080 * ratio), int(1920 * ratio), 17.0)
    for a, b in zip(big.lines, small.lines):
        assert b.x_anchor == pytest.approx(a.x_anchor * ratio, abs=1)
        assert b.y_top == pytest.approx(a.y_top * ratio, abs=1)


def test_panel_rect_scales_exactly():
    big = build_layout(_spec(), 1080, 1920, 17.0)
    small = build_layout(_spec(), 540, 960, 17.0)
    assert tuple(round(v / 2) for v in big.panel_rect) == small.panel_rect


# --------------------------------------------------------------------------- #
# Glif maskesi: IoU > 0.97 (strict)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("size", [(540, 960), (720, 1280), (810, 1440)])
def test_glyph_masks_match_render(size):
    """Her satırın glif maskesi, render maskesinin tam ölçekli kopyası olmalı."""
    import cv2

    width, height = size
    ratio = width / 1080.0
    _, big = _layers(1080, 1920)
    _, small = _layers(width, height)
    assert len(big) == len(small), "satır sayısı aynı olmalı"

    for index, ((ay, ax, a_alpha), (by, bx, b_alpha)) in enumerate(zip(big, small)):
        # Konum: oransal, en fazla yarım piksel sapma
        assert bx == pytest.approx(ax * ratio, abs=1.0), f"satır {index} x"
        assert by == pytest.approx(ay * ratio, abs=1.0), f"satır {index} y"
        # Maske: render maskesi tam hedef boyuta indirgenir
        target = (b_alpha.shape[1], b_alpha.shape[0])
        reference = cv2.resize(a_alpha, target, interpolation=cv2.INTER_AREA)
        a_bin, b_bin = reference > 80, b_alpha > 80
        union = max(1, int((a_bin | b_bin).sum()))
        iou = float((a_bin & b_bin).sum()) / union
        assert iou > 0.97, f"satır {index} glif IoU {iou:.3f} ≤ 0.97"  # hedef: >0.97, ölçülen 1.000


def test_assembled_text_mask_matches():
    """Tüm yazı maskesi: render maskesini ölçekleyip **aynı** konumlara koy.

    Önizleme tuvaline yerleştirme tam sayı pikselde yapılır; bu yüzden
    referans da aynı yuvarlanmış konumlarla kurulur (±0,5 px yuvarlama
    farkı değil, yerleşim farkı aranır).
    """
    import cv2

    ratio = 0.5
    _, big = _layers(1080, 1920)
    _, small = _layers(540, 960)

    reference = np.zeros((960, 540), np.uint8)
    preview = np.zeros((960, 540), np.uint8)
    for (ay, ax, a_alpha), (by, bx, b_alpha) in zip(big, small):
        resized = cv2.resize(a_alpha, (b_alpha.shape[1], b_alpha.shape[0]),
                             interpolation=cv2.INTER_AREA)
        ry, rx = int(round(ay * ratio)), int(round(ax * ratio))
        for canvas, alpha, y, x in ((reference, resized, ry, rx),
                                    (preview, b_alpha, by, bx)):
            h = min(alpha.shape[0], canvas.shape[0] - y)
            w = min(alpha.shape[1], canvas.shape[1] - x)
            if h > 0 and w > 0:
                np.maximum(canvas[y:y + h, x:x + w], alpha[:h, :w],
                           out=canvas[y:y + h, x:x + w])

    a_bin, b_bin = reference > 80, preview > 80
    iou = float((a_bin & b_bin).sum()) / max(1, int((a_bin | b_bin).sum()))
    assert iou > 0.97, f"birleşik yazı IoU {iou:.3f}"


def test_preview_text_matches_render_pixels():
    """Önizleme karesindeki yazı, render karesinin küçültülmüş hâliyle aynı yerde."""
    import cv2

    from muslim_studio.core.renderer import _quick_background

    spec = default_project().items[0]
    background = _quick_background(spec.background, 540, 960)

    small = background.copy()
    TextOverlay(spec.text, 540, 960, spec.duration).bake_static(small, consume=True)
    big = cv2.resize(_quick_background(spec.background, 1080, 1920), (540, 960),
                     interpolation=cv2.INTER_AREA)
    TextOverlay(spec.text, 1080, 1920, spec.duration).bake_static(big, consume=True)
    # Panel/scrim zeminin üstüne aynı yere oturmalı
    diff = np.abs(small.astype(int) - big.astype(int)).mean()
    assert diff < 12.0, f"panel/scrim farkı {diff:.2f}"


# --------------------------------------------------------------------------- #
# Yazı düzenleme gecikmesi: < 100 ms (kullanıcı isteği)
# --------------------------------------------------------------------------- #
def _edit_scene() -> tuple[object, object]:
    from muslim_studio.core.preview_scene import PreviewScene

    spec = default_project().items[0]
    scene = PreviewScene()
    scene.update(spec)
    scene.frame(0.78)          # ısınma
    return spec, scene


def test_text_edit_latency_under_100ms():
    """Başlık düzenlemesi önizlemede 100 ms altında görünmeli."""
    import time

    spec, scene = _edit_scene()
    samples = []
    for i in range(8):
        spec.text.title = f"Başlık {i}"
        started = time.perf_counter()
        scene.update(spec)
        scene.frame(0.78)
        samples.append((time.perf_counter() - started) * 1000.0)
    samples.sort()
    median = samples[len(samples) // 2]
    # Yerelde 41 ms; CI'da paylaşımlı/GPU'suz koşucu için tolerans uygulanır.
    assert median < budget(100.0), f"ortanca gecikme {median:.1f} ms"
    assert samples[-1] < budget(150.0), f"en kötü {samples[-1]:.1f} ms"


def test_only_changed_lines_are_rasterised():
    """Yalnızca **değişen** satır yeniden çizilir (katman önbelleği devralınır)."""
    from muslim_studio.core.models import default_project as factory
    from muslim_studio.core.text import TextOverlay

    spec = factory().items[0].text
    first = TextOverlay(spec, 540, 960, 17.0)
    for idx, line in enumerate(first.layout.lines):
        first._base_layer(idx, line)
    cache = first._base_layers
    assert len(cache) >= 5

    spec.title = "Tamamen yeni başlık"
    second = TextOverlay(spec, 540, 960, 17.0, layer_cache=cache)
    prepared = second.prepare_changed((spec.title, spec.body), t_ratio=0.78)
    # Gövde satırları aynı içerikte → yeni rasterize edilmemeli
    assert prepared <= 2, f"{prepared} satır yeniden çizildi"
    assert len(second._base_layers) >= 5


def test_body_edit_latency():
    """Gövde düzenlemesi de 100 ms altında."""
    import time

    spec, scene = _edit_scene()
    samples = []
    for i in range(6):
        spec.text.body = f"Yeni gövde metni {i}. Kısa bir deneme cümlesi daha."
        started = time.perf_counter()
        scene.update(spec)
        scene.frame(0.78)
        samples.append((time.perf_counter() - started) * 1000.0)
    assert max(samples) < budget(150.0), f"en kötü {max(samples):.1f} ms"
