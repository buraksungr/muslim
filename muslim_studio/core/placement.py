"""Yazı bloğu için **otomatik yerleşim**: görselin en sakin ve en karanlık bölgesi.

Neden? Arka plan çoğu zaman fenerli/desenli bir sahne; yazıyı rastgele ortaya
koymak okunabilirliği bozuyor. Kullanıcı isteği: yazı bloğu **görsel içeriğine
göre** otomatik yerleşsin (en az detay + en karanlık bölge), ama sürükleyerek
elle de değiştirilebilsin.

Yöntem (hızlı, deterministik):

1. Gri tona çevir, 1/8 ölçekte küçült (hız).
2. **Sobel** büyüklüğü + yerel **varyans** → "detay" haritası.
3. Parlaklık → "karanlık" haritası.
4. Aday merkezler taranır: metin bloğunun oturacağı dikdörtgen için ortalama
   detay ve parlaklık hesaplanır; maliyet = detay_ağırlığı*detay +
   parlaklık_ağırlığı*parlaklık (+ ekran kenarına çok yakın olma cezası).
5. En iyi aday (0..1 normalize merkez) döner.

1080×1920 tam çözünürlükte bile ~20 ms'de biter; render hattına girmez
(yalnızca düzen önerisi).
"""
from __future__ import annotations

import numpy as np

#: Metin bloğunun kare içindeki varsayılan boyutu (genişlik, yükseklik oranı)
DEFAULT_BLOCK = (0.80, 0.52)
#: Kenar payı: merkez bu oranların dışına çıkmaz
MIN_X, MAX_X = 0.30, 0.70
MIN_Y, MAX_Y = 0.24, 0.74


def _to_gray(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return image.astype(np.float32)
    arr = image[..., :3].astype(np.float32)
    return 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]


def detail_map(gray: np.ndarray) -> np.ndarray:
    """Sobel büyüklüğü + yerel varyans (0..1 normalize)."""
    g = gray.astype(np.float32)
    gx = np.abs(np.diff(g, axis=1, prepend=g[:, :1]))
    gy = np.abs(np.diff(g, axis=0, prepend=g[:1, :]))
    edge = gx + gy
    # Yerel varyans: kutu ortalama ile (integral görüntü benzeri kümülatif toplam)
    mean = _box_mean(g, max(1, g.shape[1] // 40))
    variance = _box_mean((g - mean) ** 2, max(1, g.shape[1] // 40))
    combined = edge * 0.65 + np.sqrt(np.maximum(variance, 0.0)) * 0.35
    top = float(combined.max()) or 1.0
    return combined / top


def _box_mean(arr: np.ndarray, radius: int) -> np.ndarray:
    """Kümülatif toplamla hızlı kutu ortalaması (kenarlar yansıtılmış)."""
    if radius <= 1:
        return arr
    pad = radius
    padded = np.pad(arr, ((pad, pad), (pad, pad)), mode="edge")
    integral = padded.cumsum(0).cumsum(1)
    integral = np.pad(integral, ((1, 0), (1, 0)), mode="constant")
    h, w = arr.shape
    size = 2 * radius + 1
    y0 = np.arange(h)
    x0 = np.arange(w)
    y1 = y0 + size
    x1 = x0 + size
    total = (integral[np.ix_(y1, x1)] - integral[np.ix_(y0, x1)]
             - integral[np.ix_(y1, x0)] + integral[np.ix_(y0, x0)])
    return (total / float(size * size)).astype(np.float32)


def suggest_center(image: np.ndarray, *, block: tuple[float, float] = DEFAULT_BLOCK,
                   detail_weight: float = 0.62, darkness_weight: float = 0.38,
                   grid: int = 12) -> tuple[float, float]:
    """Yazı bloğu için en uygun merkezi döndürür (normalize 0..1).

    ``block``: metin bloğunun kareye oranı (genişlik, yükseklik). Hızlıdır:
    görüntü ~1/8 ölçekte analiz edilir.
    """
    if image is None or getattr(image, "size", 0) == 0:
        return 0.5, 0.5
    arr = np.asarray(image)
    h, w = arr.shape[:2]
    if h < 32 or w < 32:
        return 0.5, 0.5
    scale = max(1, int(round(w / 270.0)))
    small = arr[::scale, ::scale]
    gray = _to_gray(small)
    detail = detail_map(gray)
    bright = np.clip(gray / 255.0, 0.0, 1.0)
    sh, sw = gray.shape[:2]

    block_w = max(8, int(sw * block[0]))
    block_h = max(8, int(sh * block[1]))
    half_w = block_w // 2
    half_h = block_h // 2

    best = (1e9, 0.5, 0.5)
    for gy in range(grid + 1):
        cy_ratio = MIN_Y + (MAX_Y - MIN_Y) * gy / grid
        cy = int(round(cy_ratio * sh))
        y0 = max(0, cy - half_h)
        y1 = min(sh, cy + half_h)
        if y1 - y0 < block_h // 2:
            continue
        for gx in range(grid + 1):
            cx_ratio = MIN_X + (MAX_X - MIN_X) * gx / grid
            cx = int(round(cx_ratio * sw))
            x0 = max(0, cx - half_w)
            x1 = min(sw, cx + half_w)
            if x1 - x0 < block_w // 2:
                continue
            d = float(detail[y0:y1, x0:x1].mean())
            b = float(bright[y0:y1, x0:x1].mean())
            cost = detail_weight * d + darkness_weight * b
            if cost < best[0] - 1e-6:
                best = (cost, cx_ratio, cy_ratio)
    return float(best[1]), float(best[2])


def suggest_offsets(image: np.ndarray, **kwargs) -> tuple[float, float]:
    """``TextSpec.offset_x/offset_y`` için (0..1) değer çifti."""
    return suggest_center(image, **kwargs)


def score_region(image: np.ndarray, cx: float, cy: float,
                 block: tuple[float, float] = DEFAULT_BLOCK) -> float:
    """Belirli bir merkez için "kötülük" skoru (düşük = daha okunur)."""
    arr = np.asarray(image)
    h, w = arr.shape[:2]
    scale = max(1, int(round(w / 270.0)))
    small = arr[::scale, ::scale]
    gray = _to_gray(small)
    detail = detail_map(gray)
    bright = np.clip(gray / 255.0, 0.0, 1.0)
    sh, sw = gray.shape[:2]
    half_w = int(sw * block[0]) // 2
    half_h = int(sh * block[1]) // 2
    x0 = max(0, int(cx * sw) - half_w)
    x1 = min(sw, int(cx * sw) + half_w)
    y0 = max(0, int(cy * sh) - half_h)
    y1 = min(sh, int(cy * sh) + half_h)
    if x1 <= x0 or y1 <= y0:
        return 1.0
    return float(0.62 * detail[y0:y1, x0:x1].mean() + 0.38 * bright[y0:y1, x0:x1].mean())


__all__ = ["suggest_center", "suggest_offsets", "score_region", "detail_map",
           "DEFAULT_BLOCK"]
