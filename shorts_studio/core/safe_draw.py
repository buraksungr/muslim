"""Görüntü katmanlarını güvenli biçimde hedefe bindirme yardımcıları.

Neden var? OpenCV 5.x'te ``cv2.multiply`` / ``cv2.add`` boş bir ROI ile
çağrıldığında sert hata verir::

    arithm.cpp:641: error: (-215:Assertion failed)
    (src1.empty() && src2.empty()) || (src1.empty() && isScalarArg(...))
    in function 'arithm_op'

Bu, negatif başlangıç koordinatlı (ekranın dışına taşan) yazı paneli ya da
sprite katmanlarında oluşur — çünkü ``frame[y:y1, x:x1]`` ifadesinde ``x < 0``
Python'da "sondan say" anlamına gelir ve genişlik 0 çıkar:

    frame[800:1100, -50:400]  →  şekil (300, 0, 3)   # BOŞ

Bu modül kaynak/hedef dikdörtgenlerini **kırpar** ve boş kalan durumlarda
hiç çizim yapmaz; böylece hiçbir kare çökmez.
"""
from __future__ import annotations

import numpy as np


def intersect_roi(x: int, y: int, w: int, h: int,
                  frame_w: int, frame_h: int) -> tuple[int, int, int, int, int, int] | None:
    """``(x, y, w, h)`` dikdörtgenini hedefe kırpar.

    Dönüş: ``(fx0, fy0, fx1, fy1, sx0, sy0)``; kullanılabilir alan yoksa ``None``.
    ``sx0/sy0`` kaynak katmandaki karşılık gelen başlangıçtır.
    """
    if w <= 0 or h <= 0 or frame_w <= 0 or frame_h <= 0:
        return None
    fx0 = max(0, int(x))
    fy0 = max(0, int(y))
    fx1 = min(int(frame_w), int(x) + int(w))
    fy1 = min(int(frame_h), int(y) + int(h))
    if fx1 <= fx0 or fy1 <= fy0:
        return None
    sx0 = fx0 - int(x)
    sy0 = fy0 - int(y)
    return fx0, fy0, fx1, fy1, sx0, sy0


def blend_over(frame: np.ndarray, alpha: np.ndarray, premul: np.ndarray,
               x: int, y: int) -> bool:
    """``premul`` (ön çarpımlı renk) katmanını ``alpha`` ile ``frame`` üzerine bindirir.

    Katman ekran dışına taşsa bile yalnızca görünen bölüm işlenir. Hiçbir zaman
    istisna fırlatmaz; çizim yapıldıysa ``True`` döndürür.
    """
    if frame is None or alpha is None or premul is None:
        return False
    if frame.ndim != 3 or frame.size == 0:
        return False
    h, w = alpha.shape[:2]
    if h == 0 or w == 0:
        return False
    fh, fw = frame.shape[:2]
    roi_geom = intersect_roi(x, y, w, h, fw, fh)
    if roi_geom is None:
        return False
    fx0, fy0, fx1, fy1, sx0, sy0 = roi_geom
    roi = frame[fy0:fy1, fx0:fx1]
    if roi.size == 0:
        return False
    a = alpha[sy0:sy0 + (fy1 - fy0), sx0:sx0 + (fx1 - fx0)]
    p = premul[sy0:sy0 + (fy1 - fy0), sx0:sx0 + (fx1 - fx0)]
    if a.shape[:2] != roi.shape[:2] or p.shape[:2] != roi.shape[:2]:
        return False
    if p.ndim == 2:                     # gri tonlu premultiplied renk
        p = np.repeat(p[..., None], 3, axis=2)
    if float(a.max(initial=0)) <= 0.0:  # tamamen saydam: iş yapma
        return False
    inv = np.repeat((255 - a)[..., None], 3, axis=2)
    # Tek geçişli bindirme: roi = roi*(1-a) + premul  (uint16 ara tampon)
    out = roi.astype(np.uint16) * np.asarray(inv, np.uint16)
    out = (out + 127) // 255
    out += p.astype(np.uint16)
    np.clip(out, 0, 255, out=out)
    roi[:] = out.astype(np.uint8)
    return True


def add_layer(frame: np.ndarray, layer: np.ndarray, x: int, y: int) -> bool:
    """Toplamalı (additive) katman: ``frame[roi] += layer[roi]`` (doygunlukla).

    Işıma ve toz parçacıkları için; katman kenarda olsa da taşma güvenli.
    """
    if frame is None or layer is None or frame.size == 0 or layer.size == 0:
        return False
    lh, lw = layer.shape[:2]
    fh, fw = frame.shape[:2]
    geom = intersect_roi(x, y, lw, lh, fw, fh)
    if geom is None:
        return False
    fx0, fy0, fx1, fy1, sx0, sy0 = geom
    sub = layer[sy0:sy0 + (fy1 - fy0), sx0:sx0 + (fx1 - fx0)]
    roi = frame[fy0:fy1, fx0:fx1]
    if sub.shape[:2] != roi.shape[:2]:
        return False
    np.maximum(roi, 0, out=roi)             # uint8 zaten ≥0; tip güvencesi
    tmp = roi.astype(np.uint16) + sub.astype(np.uint16)
    np.clip(tmp, 0, 255, out=tmp)
    roi[:] = tmp.astype(np.uint8)
    return True


def safe_multiply(frame: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """``frame * mask / 255`` (vinyet). Şekil uyuşmazsa çarpmadan döndürür."""
    if frame is None or mask is None or frame.size == 0 or mask.size == 0:
        return frame
    m = mask
    if m.ndim == 2:
        m = np.repeat(m[..., None], 3, axis=2)
    if m.shape[:2] != frame.shape[:2]:
        return frame
    out = frame.astype(np.uint16) * m.astype(np.uint16) // 255
    return out.astype(np.uint8)


def safe_add_weighted(frame: np.ndarray, other: np.ndarray, alpha: float,
                      beta: float, gamma: float) -> np.ndarray:
    """``cv2.addWeighted`` eşdeğeri; şekil uyuşmazsa ``frame`` döner."""
    if frame is None or other is None or frame.size == 0 or other.size == 0:
        return frame
    if other.shape != frame.shape:
        return frame
    out = frame.astype(np.float32) * alpha + other.astype(np.float32) * beta + gamma
    np.clip(out, 0, 255, out=out)
    return out.astype(np.uint8)
