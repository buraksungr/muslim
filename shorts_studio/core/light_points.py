"""Otomatik fener / ışık noktası bulma.

Kullanıcı artık nokta işaretlemez. Bir arka plan seçildiğinde/üretildiğinde
sıcak ve parlak bölgeler OpenCV ile bulunur:

1. Görsel hedef çözünürlüğe indirilir (hız için).
2. Parlaklık + **sıcaklık** (R−B farkı) maskesi eşiklenir → mum/fener ışığı
   gibi kehribar bölgeler seçilir, soğuk mavi ışıklar elenir.
3. Bağlı bileşenler çıkarılır (``connectedComponentsWithStats``).
4. Yazı panelinin kapladığı üst/alt bölge hariç tutulur.
5. Alan ve parlaklığa göre sıralanır, en fazla 8 nokta döndürülür; her biri
   için normalize konum, yarıçap (görsel genişliğinin oranı) ve parlaklık
   tahmin edilir.

Sonuç deterministiktir (aynı görsel → aynı noktalar).
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

MAX_POINTS = 8
MIN_AREA_RATIO = 0.00005      # toplam pikselin binde 0.05'i
MAX_AREA_RATIO = 0.35         # bundan büyük "bölge" ışık değil, genel aydınlık


@dataclass
class LightPoint:
    """Normalize (0..1) konum + yarıçap (genişlik oranı) + parlaklık (0..1)."""

    x: float
    y: float
    radius: float = 0.09
    brightness: float = 0.5
    area: int = 0

    def as_pair(self) -> list:
        return [round(self.x, 4), round(self.y, 4)]


def _to_rgb_uint8(image: np.ndarray) -> np.ndarray:
    if image is None or getattr(image, "size", 0) == 0:
        raise ValueError("Görsel boş")
    img = np.asarray(image)
    if img.dtype != np.uint8:
        img = np.clip(img, 0, 255).astype(np.uint8)
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)
    elif img.shape[2] == 4:
        img = cv2.cvtColor(img, cv2.COLOR_BGRA2RGB)
    return img


def find_light_points(image: np.ndarray, *, max_points: int = MAX_POINTS,
                      exclude_top: float = 0.0, exclude_bottom: float = 0.0,
                      min_brightness: float = 0.45, work_width: int = 480,
                      threshold: float | None = None) -> list[LightPoint]:
    """Sıcak/parlak bölgeleri bulur; en fazla ``max_points`` nokta döndürür.

    Parametreler:
      image           : RGB (veya gri) numpy dizisi
      exclude_top     : 0..1 — bu oranın üstündeki şerit (yazı paneli) atlanır
      exclude_bottom  : 0..1 — bu oranın altındaki şerit atlanır
      min_brightness  : eşik tabanı (0..1); otomatik eşik bunun altına inmez
    """
    rgb = _to_rgb_uint8(image)
    h, w = rgb.shape[:2]
    if h < 4 or w < 4:
        return []
    scale = min(1.0, float(work_width) / float(w))
    if scale < 1.0:
        rgb = cv2.resize(rgb, (max(4, int(round(w * scale))), max(4, int(round(h * scale)))),
                         interpolation=cv2.INTER_AREA)
    hh, ww = rgb.shape[:2]

    f = rgb.astype(np.float32)
    lum = 0.299 * f[..., 0] + 0.587 * f[..., 1] + 0.114 * f[..., 2]
    warmth = f[..., 0] - f[..., 2]                     # kırmızı > mavi → sıcak

    # Yazı panelinin olduğu şeritleri dışla (metin ışık sayılmasın)
    mask_zone = np.ones((hh, ww), np.uint8)
    top = int(round(max(0.0, min(1.0, exclude_top)) * hh))
    bottom = int(round(max(0.0, min(1.0, exclude_bottom)) * hh))
    if top > 0:
        mask_zone[:top, :] = 0
    if bottom > 0:
        mask_zone[hh - bottom:, :] = 0
    if not mask_zone.any():
        return []

    # Otomatik eşik: parlak kısımların üst dilimi (en az min_brightness)
    usable = lum[mask_zone > 0]
    if usable.size == 0:
        return []
    auto = float(np.percentile(usable, 97.5))
    level = max(min_brightness * 255.0, auto) if threshold is None else float(threshold)
    bright = ((lum >= level) & (warmth >= 6.0)).astype(np.uint8)
    bright &= mask_zone
    if not bright.any():
        return []

    bright = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(bright, 8)
    if count <= 1:
        return []

    total = float(hh * ww)
    candidates: list[LightPoint] = []
    for idx in range(1, count):
        x, y, bw, bh, area = (int(v) for v in stats[idx])
        if area < max(9, int(total * MIN_AREA_RATIO)) or area > total * MAX_AREA_RATIO:
            continue
        cx, cy = float(centroids[idx][0]), float(centroids[idx][1])
        # Yarıçap: eşdeğer daire yarıçapı, biraz büyütülmüş (ışıma taşsın)
        radius_px = float(np.sqrt(area / np.pi)) * 1.9
        sub = lum[y:y + bh, x:x + bw]
        brightness = float(sub.max()) / 255.0 if sub.size else 0.0
        candidates.append(LightPoint(
            x=cx / ww, y=cy / hh,
            radius=float(np.clip(radius_px / ww, 0.035, 0.22)),
            brightness=float(np.clip(brightness, 0.0, 1.0)),
            area=area,
        ))

    if not candidates:
        return []
    # Alan (görsel ağırlığı) ve parlaklığa göre sırala → en güçlü ışıklar önce
    candidates.sort(key=lambda p: (p.area * (0.5 + p.brightness)), reverse=True)
    chosen = candidates[:max(1, int(max_points))]
    # Okunabilirlik için konuma göre sırala (deterministik çıktı)
    chosen.sort(key=lambda p: (round(p.y, 3), round(p.x, 3)))
    return chosen


def sample_brightness(image: np.ndarray, x: float, y: float, radius: float = 0.05) -> float:
    """Bir noktadaki ortalama parlaklık (0..1) — hata ayıklama/test için."""
    rgb = _to_rgb_uint8(image)
    h, w = rgb.shape[:2]
    px, py = int(x * w), int(y * h)
    r = max(2, int(radius * w))
    x0, x1 = max(0, px - r), min(w, px + r)
    y0, y1 = max(0, py - r), min(h, py + r)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    patch = rgb[y0:y1, x0:x1].astype(np.float32)
    lum = 0.299 * patch[..., 0] + 0.587 * patch[..., 1] + 0.114 * patch[..., 2]
    return float(lum.mean()) / 255.0
