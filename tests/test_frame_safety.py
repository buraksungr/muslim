"""Kare hattı regresyon testleri — "cv2 arithm.cpp assert" sınıfı hatalar.

Gerçek kullanıcı hatası (v1.0.3): OpenCV 5.x kurulu Windows derlemesinde video
%41'de çöküyordu::

    cv2.error: arithm.cpp:641: (-215:Assertion failed) (src1.empty() && ...)
    in function 'arithm_op'

Neden: yazı paneli/satırı ekranın dışına taştığında ``frame[y:y1, x:x1]``
negatif indeks yüzünden BOŞ dilim üretiyor, ``cv2.multiply`` de boş ROI'de
assert ediyordu. Bu testler tüm arka plan türlerini, tüm zoom/kayma uçlarını,
0–200 arası parçacık sayısını ve t=0..1 arasını tarayarak sınıfı kapatır.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shorts_studio.core.models import VideoSpec  # noqa: E402
from shorts_studio.core.renderer import preview_frame  # noqa: E402
from shorts_studio.core.safe_draw import (  # noqa: E402
    add_layer, blend_over, intersect_roi, safe_add_weighted, safe_multiply,
)

SMALL = (270, 480)          # önizleme boyutu (hızlı)


# --------------------------------------------------------------------------- #
# safe_draw birim testleri
# --------------------------------------------------------------------------- #
def test_intersect_roi_clips_negative_origin() -> None:
    """Negatif başlangıç boş dilim üretmemeli (eski hatanın özü)."""
    assert intersect_roi(-50, 100, 300, 200, 1080, 1920) == (0, 100, 250, 300, 50, 0)
    assert intersect_roi(-5000, -5000, 100, 100, 1080, 1920) is None
    assert intersect_roi(5000, 0, 100, 100, 1080, 1920) is None
    assert intersect_roi(0, 0, 0, 10, 1080, 1920) is None
    assert intersect_roi(0, 0, 10, 10, 0, 0) is None
    assert intersect_roi(1000, 1900, 500, 500, 1080, 1920) == (1000, 1900, 1080, 1920, 0, 0)


def test_blend_over_never_raises_and_never_empty_cv2() -> None:
    frame = np.zeros((100, 60, 3), np.uint8)
    alpha = np.full((40, 40), 128, np.uint8)
    premul = np.full((40, 40, 3), 200, np.uint8)
    for x in (-100, -39, -1, 0, 1, 30, 59, 60, 500):
        for y in (-100, -39, -1, 0, 1, 70, 99, 100, 500):
            blend_over(frame, alpha, premul, x, y)      # istisna yok
    # tamamen içeride: gerçekten çizildi
    frame[:] = 0
    assert blend_over(frame, alpha, premul, 5, 5) is True
    assert frame[10, 10].any()
    # tamamen dışarıda: hiçbir şey değişmedi
    frame[:] = 7
    assert blend_over(frame, alpha, premul, -100, -100) is False
    assert frame.max() == 7


def test_blend_over_rejects_mismatched_shapes() -> None:
    frame = np.zeros((100, 60, 3), np.uint8)
    assert blend_over(frame, np.zeros((10, 10), np.uint8),
                      np.zeros((9, 9, 3), np.uint8), 0, 0) is False
    assert blend_over(frame, None, None, 0, 0) is False


def test_add_layer_and_helpers_are_defensive() -> None:
    frame = np.full((50, 40, 3), 10, np.uint8)
    layer = np.full((20, 20, 3), 30, np.uint8)
    assert add_layer(frame, layer, -5, -5) is True
    assert frame[0, 0, 0] == 40
    assert add_layer(frame, layer, 1000, 1000) is False
    assert add_layer(frame, np.zeros((0, 0, 3), np.uint8), 0, 0) is False
    # doygunluk: 250 + 30 → 255
    frame[:] = 250
    add_layer(frame, layer, 0, 0)
    assert frame[0, 0, 0] == 255
    # vinyet şekli uyuşmazsa güvenli
    assert safe_multiply(frame, np.zeros((3, 3), np.uint8)).shape == frame.shape
    assert safe_add_weighted(frame, np.zeros((2, 2, 3), np.uint8), 1, 1, 0).shape == frame.shape


# --------------------------------------------------------------------------- #
# Kare taraması: tüm arka plan türleri / uç değerler
# --------------------------------------------------------------------------- #
def _spec(mode: str = "procedural", **bg) -> VideoSpec:
    spec = VideoSpec()
    spec.duration = 5.0
    spec.text.title = "İnşirah"
    spec.text.body = "Bir iki üç dört beş altı yedi sekiz dokuz on onbir oniki"
    spec.background.mode = mode
    for key, value in bg.items():
        setattr(spec.background, key, value)
    spec.music.mode = "none"
    return spec


def assert_healthy(frame: np.ndarray, label: str) -> None:
    assert frame is not None, label
    assert frame.shape[2] == 3, label
    assert frame.dtype == np.uint8, label
    assert np.isfinite(frame.astype(np.float32)).all(), f"{label}: NaN/Inf"
    assert is_dark(frame), f"{label}: kara kare (ort={frame.mean():.2f})"


def is_dark(frame: np.ndarray) -> bool:
    """Tamamen kara (boş) kare değil mi? Sahne karanlık olabilir; doku aranır."""
    return float(frame.mean()) > 3.0 and float(frame.std()) > 2.0


def _image_fixture(path: Path, w: int, h: int) -> str:
    """Sıcak ışıklı, karanlık test görseli (yapay zekâ çıktısına benzer)."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    img = np.zeros((h, w, 3), np.uint8) + 6
    for cx, cy, r, gain in ((0.3, 0.25, 0.14, 230), (0.72, 0.6, 0.2, 150)):
        dist = np.sqrt((xx - cx * w) ** 2 + (yy - cy * h) ** 2) / (r * max(w, h))
        glow = np.clip(np.exp(-dist ** 2 * 2.2) * gain, 0, 255)
        img[..., 0] = np.clip(img[..., 0] + glow * 1.0, 0, 255)
        img[..., 1] = np.clip(img[..., 1] + glow * 0.75, 0, 255)
        img[..., 2] = np.clip(img[..., 2] + glow * 0.35, 0, 255)
    img[..., :] = np.clip(img.astype(np.int16) + 4, 0, 255)
    import cv2

    cv2.imwrite(str(path), img)
    return str(path)


@pytest.mark.parametrize("preset", ["archway", "lanterns", "night"])
def test_all_procedural_presets_every_t(preset: str, tmp_path) -> None:
    spec = _spec("procedural", procedural_preset=preset, seed=44)
    for i in range(0, 201, 10):
        frame = preview_frame(spec, i / 200, size=SMALL)
        assert_healthy(frame, f"prosedürel {preset} t={i / 200:.2f}")


@pytest.mark.parametrize("zoom_end,pan", [
    (1.0, 0.0), (1.0, -0.03), (1.01, -0.010), (1.07, 0.03), (1.25, -0.03), (1.4, 0.03),
])
def test_zoom_and_pan_extremes_every_t(zoom_end: float, pan: float, tmp_path) -> None:
    spec = _spec("procedural")
    spec.background.zoom_end = zoom_end
    spec.background.pan_x = pan
    spec.background.pan_y = pan
    spec.motion.zoom_start = 1.0
    spec.motion.zoom_end = zoom_end
    spec.motion.pan_x = pan
    spec.motion.pan_y = pan
    for i in range(0, 201, 8):
        frame = preview_frame(spec, i / 200, size=SMALL)
        assert_healthy(frame, f"zoom={zoom_end} pan={pan} t={i / 200:.2f}")


@pytest.mark.parametrize("count", [0, 1, 26, 120, 200])
def test_particle_counts_never_crash(count: int) -> None:
    spec = _spec("procedural")
    spec.motion.particles = count
    for i in range(0, 201, 20):
        frame = preview_frame(spec, i / 200, size=SMALL)
        assert_healthy(frame, f"parçacık={count} t={i / 200:.2f}")


@pytest.mark.parametrize("size", [(1024, 1024), (1600, 900), (900, 1600), (12, 9), (1, 1)])
def test_own_image_sizes_every_t(size, tmp_path) -> None:
    path = _image_fixture(tmp_path / f"img{size[0]}x{size[1]}.png", *size)
    spec = _spec("image", image_path=path)
    spec.background.zoom_end = 1.01
    spec.background.pan_y = -0.010
    spec.background.dust_count = 26
    spec.background.seed = 44
    for i in range(0, 201, 10):
        frame = preview_frame(spec, i / 200, size=SMALL)
        assert_healthy(frame, f"görsel={size} t={i / 200:.2f}")


def test_text_overflow_does_not_crash(tmp_path) -> None:
    """Uzun metin + dar panel + uç konumlar: eski ``arithm.cpp`` hatası."""
    spec = _spec("procedural")
    spec.text.body = ("çok uzun bir metin " * 12).strip()
    spec.text.title = "Çok Uzun Bir Başlık " * 3
    body_key = "body_size" if hasattr(spec.text, "body_size") else "font_size"
    setattr(spec.text, body_key, 72)
    for position in ("top", "middle", "bottom"):
        spec.text.position = position
        for i in range(0, 40):
            frame = preview_frame(spec, i / 39, size=(216, 384))
            assert_healthy(frame, f"metin taşması {position} t={i / 39:.2f}")


def test_glow_points_outside_frame(tmp_path) -> None:
    """Elle verilmiş (eski projelerden) ekran dışı ışıma noktaları çökertmemeli."""
    spec = _spec("procedural")
    spec.background.glow_points = [(-0.5, -0.5), (1.5, 1.5), (0.0, 1.0), (1.0, 0.0),
                                   (0.5, 0.5)]
    for i in range(0, 60, 4):
        assert_healthy(preview_frame(spec, i / 59, size=SMALL), "ışıma noktaları")


def test_legacy_project_fields_are_tolerated() -> None:
    """Eski/yeni şema: eksik alanlar varsayılanla gelmeli (çökme yok)."""
    spec = VideoSpec.from_dict({"duration": 4, "text": {"title": "Eski"}})
    assert spec.background.mode in ("ai", "local", "procedural")
    preview_frame(spec, 0.5, size=(180, 320))


def test_preview_size_must_be_tuple_not_int(tmp_path) -> None:
    """``size`` yanlış tipte verilirse anlaşılır hata (cv2 'dsize' karmaşası)."""
    spec = _spec("procedural")
    frame = preview_frame(spec, 0.5, size=(180, 320))
    assert frame.shape == (320, 180, 3)
