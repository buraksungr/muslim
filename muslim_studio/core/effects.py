"""Kare efektleri: Ken Burns dönüşümü, fener ışıması, toz, vinyet, grain.

Tasarım kuralı: pahalı işler bir kez, kare döngüsünden ÖNCE hazırlanır:

  * ``OversizeSource`` : arka plan, Ken Burns'ün en büyük zoom + kaymasını
    karşılayacak kadar büyük tutulur (kırpma/kenar boşluğu oluşmaz).
  * Vinyet çarpanı, grain gürültüsü, ışıma sprite'ları ve toz parçacıkları
    bir kez üretilir; karede yalnızca dönüşüm + toplama uygulanır.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from .safe_draw import add_layer, intersect_roi, safe_add_weighted

# --------------------------------------------------------------------------- #
# Yumuşatma eğrileri
# --------------------------------------------------------------------------- #


def ease_in_out(t: float) -> float:
    """0..1 → 0..1, sinüs tabanlı yumuşak giriş/çıkış (Ken Burns için doğal)."""
    t = min(1.0, max(0.0, t))
    return 0.5 - 0.5 * math.cos(math.pi * t)


def ease_out(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return 1.0 - (1.0 - t) ** 3


def smoothstep(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return t * t * (3.0 - 2.0 * t)


EASINGS = {"linear": lambda t: min(1.0, max(0.0, t)), "inout": ease_in_out, "out": ease_out}


# --------------------------------------------------------------------------- #
# Ken Burns
# --------------------------------------------------------------------------- #
@dataclass
class KenBurns:
    """Yavaş zoom + kayma. Kare indeksinden matris üretir."""

    width: int
    height: int
    zoom_start: float = 1.0
    zoom_end: float = 1.07
    pan_x: float = 0.006      # görüntü genişliğinin oranı
    pan_y: float = -0.01
    ease: str = "inout"
    source_scale: float = 1.0  # oversize görselin ölçeği (üst kaynak piksel / çıktı piksel)
    source_size: tuple[int, int] = (0, 0)

    @property
    def max_zoom(self) -> float:
        return max(self.zoom_start, self.zoom_end)

    @property
    def min_zoom(self) -> float:
        return min(self.zoom_start, self.zoom_end)

    def required_margin(self) -> float:
        """Oversize kaynağın en az kaç katı olması gerektiği."""
        pan = max(abs(self.pan_x), abs(self.pan_y))
        return self.max_zoom * (1.0 + 2.0 * pan)

    def matrix(self, t: float) -> np.ndarray:
        """t ∈ [0,1] için çıktı boyutuna uygulanacak afin matrisi (kaynak = oversize)."""
        fn = EASINGS.get(self.ease, ease_in_out)
        e = fn(t)
        zoom = self.zoom_start + (self.zoom_end - self.zoom_start) * e
        ox = self.pan_x * self.width * (e * 2.0 - 1.0)
        oy = self.pan_y * self.height * (e * 2.0 - 1.0)
        # oversize kaynak → çıktı: önce ölçek, sonra merkezle, sonra zoom
        s = zoom / max(self.source_scale, 1e-6)
        cx = self.source_size[0] / 2.0
        cy = self.source_size[1] / 2.0
        tx = self.width / 2.0 - cx * s + ox
        ty = self.height / 2.0 - cy * s + oy
        return np.array([[s, 0.0, tx], [0.0, s, ty]], dtype=np.float32)


class OversizeSource:
    """Ken Burns için hazırlanmış büyük arka plan.

    Kaynak görsel, gerekli marj kadar büyütülür; her karede
    ``cv2.warpAffine`` ile pencereye kırpılır.
    """

    def __init__(self, image: np.ndarray, out_width: int, out_height: int,
                 zoom_start: float, zoom_end: float, pan_x: float, pan_y: float,
                 ease: str = "inout"):
        self.out_size = (int(out_width), int(out_height))
        kb = KenBurns(out_width, out_height, zoom_start, zoom_end, pan_x, pan_y, ease)
        need = kb.required_margin()
        base_w = max(1, int(round(out_width * need)) + 2)
        base_h = max(1, int(round(out_height * need)) + 2)
        src = image
        if src.shape[1] != base_w or src.shape[0] != base_h:
            # Yumuşak büyütme (LANCZOS) — tek seferlik maliyet
            scale = max(base_w / src.shape[1], base_h / src.shape[0])
            new_w = max(base_w, int(round(src.shape[1] * scale)))
            new_h = max(base_h, int(round(src.shape[0] * scale)))
            src = cv2.resize(src, (new_w, new_h), interpolation=cv2.INTER_LANCZOS4)
            # Merkezden kırp
            x0 = max(0, (new_w - base_w) // 2)
            y0 = max(0, (new_h - base_h) // 2)
            src = np.ascontiguousarray(src[y0:y0 + base_h, x0:x0 + base_w])
        self.source = src
        self.source_scale = src.shape[1] / float(out_width)
        self.kb = KenBurns(out_width, out_height, zoom_start, zoom_end, pan_x, pan_y, ease,
                           source_scale=self.source_scale, source_size=(src.shape[1], src.shape[0]))
        # Önceden hesaplanmış matrisler (her kare için hızlı seçim)
        self.kb.source_size = (src.shape[1], src.shape[0])

    def render(self, t: float, out: np.ndarray | None = None) -> np.ndarray:
        mat = self.kb.matrix(min(1.0, max(0.0, t)))
        return cv2.warpAffine(
            self.source, mat, self.out_size,
            dst=out, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE,
        )


# --------------------------------------------------------------------------- #
# Fener ışıması (additive radial glow, yavaş sinüs "alev" titreşimi)
# --------------------------------------------------------------------------- #
class GlowField:
    """Kullanıcının işaretlediği noktalarda toplamalı (additive) yumuşak ışıma."""

    def __init__(self, points_norm: list, width: int, height: int, strength: float = 1.0,
                 seed: int = 7, damp_rect: tuple[int, int, int, int] | None = None,
                 damp_factor: float = 0.45):
        self.width = width
        self.height = height
        self.strength = max(0.0, float(strength))
        self.damp_rect = damp_rect
        self.damp_factor = max(0.0, min(1.0, float(damp_factor)))
        self.sprites: list[tuple[np.ndarray, int, int, float, float]] = []
        rng = np.random.default_rng(seed)
        for point in points_norm or []:
            try:
                px = int(round(float(point[0]) * width))
                py = int(round(float(point[1]) * height))
            except (TypeError, ValueError, IndexError):
                continue
            radius = int(rng.uniform(0.085, 0.13) * width)
            radius = max(40, radius)
            sprite = make_glow_sprite(radius, tint=(255, 196, 120))
            # Faz ve frekanslar: her fener farklı ritimde titresin
            phase = float(rng.uniform(0, 2 * math.pi))
            freq = float(rng.uniform(0.55, 1.05))
            gain = 1.0
            if self.damp_rect is not None:
                rx, ry, rw, rh = self.damp_rect
                pad = int(rw * 0.10)
                if rx - pad <= px <= rx + rw + pad and ry - pad <= py <= ry + rh + pad:
                    gain = self.damp_factor
            self.sprites.append((sprite, px, py, phase, freq, gain))
        self._roi = None

    def apply(self, frame: np.ndarray, t_seconds: float) -> None:
        if self.strength <= 0.0:
            return
        h, w = frame.shape[:2]
        for sprite, px, py, phase, freq, damp in self.sprites:
            # Çok yavaş sinüs + küçük ikinci harmonik → "alev" hissi
            pulse = 0.72 + 0.20 * math.sin(2 * math.pi * freq * t_seconds + phase) \
                + 0.08 * math.sin(2 * math.pi * freq * 2.7 * t_seconds + phase * 1.7)
            gain = max(0.0, pulse) * self.strength * damp
            sh, sw = sprite.shape[:2]
            x0 = px - sw // 2
            y0 = py - sh // 2
            geom = intersect_roi(x0, y0, sw, sh, w, h)
            if geom is None:          # tamamen ekran dışında: boş ROI'ye cv2 çağırma
                continue
            _fx0, _fy0, _fx1, _fy1, sx0, sy0 = geom
            sub = sprite[sy0:sy0 + (_fy1 - _fy0), sx0:sx0 + (_fx1 - _fx0)]
            if gain >= 0.999:
                scaled = sub
            else:
                scaled = np.clip(sub.astype(np.float32) * gain, 0, 255).astype(np.uint8)
            if scaled.shape[:2] != (_fy1 - _fy0, _fx1 - _fx0):
                continue
            add_layer(frame, scaled, _fx0, _fy0)


def make_glow_sprite(radius: int, tint: tuple[int, int, int] = (255, 196, 120)) -> np.ndarray:
    """Çok yumuşak, toplamalı radial sprite (BGR? hayır: RGB çerçeveye eklenecek)."""
    size = radius * 2 | 1
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    cx = cy = (size - 1) / 2.0
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / max(radius, 1)
    falloff = np.clip(1.0 - dist, 0.0, 1.0)
    profile = falloff ** 2.4
    sprite = np.empty((size, size, 3), dtype=np.float32)
    for c in range(3):
        sprite[..., c] = profile * tint[c]
    return np.ascontiguousarray(np.round(sprite).astype(np.uint8))


# --------------------------------------------------------------------------- #
# Toz parçacıkları (ışık huzmesinde yavaşça süzülen, bulanık)
# --------------------------------------------------------------------------- #
class DustField:
    """Az sayıda, yumuşak toz parçacığı. Karede yalnızca toplama yapılır."""

    def __init__(self, count: int, width: int, height: int, seed: int = 11,
                 strength: float = 1.0):
        self.width = width
        self.height = height
        self.strength = max(0.0, float(strength))
        self.particles = []
        rng = np.random.default_rng(seed)
        count = int(max(0, count))
        for i in range(count):
            radius = int(rng.uniform(5, 13))
            sprite = make_dust_sprite(radius)
            # Başlangıç konumu: ağırlıklı olarak ışık huzmesi bölgesi (sol-orta)
            x = rng.uniform(0.05, 0.95) * width
            y = rng.uniform(0.05, 0.95) * height
            speed = rng.uniform(0.004, 0.016) * height   # piksel/sn (çok yavaş)
            sway_amp = rng.uniform(6.0, 22.0)
            sway_freq = rng.uniform(0.05, 0.18)
            phase = rng.uniform(0, 2 * math.pi)
            base_alpha = rng.uniform(0.25, 0.7) * self.strength
            tint = rng.uniform(0.75, 1.0, size=3)
            self.particles.append(
                (sprite, x, y, speed, sway_amp, sway_freq, phase, base_alpha, tint)
            )

    def apply(self, frame: np.ndarray, t_seconds: float) -> None:
        if not self.particles or self.strength <= 0:
            return
        h, w = frame.shape[:2]
        for (sprite, x0, y0, speed, sway_amp, sway_freq, phase, alpha, tint) in self.particles:
            y = (y0 - speed * t_seconds) % (h + 80) - 40
            x = x0 + sway_amp * math.sin(2 * math.pi * sway_freq * t_seconds + phase)
            sh, sw = sprite.shape[:2]
            x = int(x) - sw // 2
            y = int(y) - sh // 2
            if not (0 <= x <= w - 1 and 0 <= y <= h - 1):
                # kenarda/ekran dışında: kırpılmış küçük parça hesaplanacaksa devam et
                if intersect_roi(x, y, sw, sh, w, h) is None:
                    continue
            glow = np.clip(sprite.astype(np.float32) * (alpha * tint).reshape(1, 1, 3),
                           0, 255).astype(np.uint8)
            add_layer(frame, glow, x, y)


def make_dust_sprite(radius: int) -> np.ndarray:
    """Bulanık, çok yumuşak küçük bir ışık zerresi."""
    size = max(4, radius * 2)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    cx = cy = (size - 1) / 2.0
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / max(radius, 1)
    profile = np.clip(1.0 - dist, 0.0, 1.0) ** 1.6
    sprite = np.repeat((profile * 210.0)[..., None], 3, axis=2)
    soft = cv2.GaussianBlur(sprite, (0, 0), max(1.0, radius * 0.45))
    return np.ascontiguousarray(np.round(soft).astype(np.uint8))


# --------------------------------------------------------------------------- #
# Vinyet
# --------------------------------------------------------------------------- #
def make_vignette(width: int, height: int, strength: float = 0.55,
                  power: float = 2.2) -> np.ndarray | None:
    """Merkeze göre eliptik karartma çarpanı (uint8, (H,W,3)).

    3 kanallı tutulur: ``cv2.multiply`` 1 kanallı maskeyle yavaş yol kullanır;
    3 kanallı çarpım ~10 kat daha hızlıdır.
    """
    if strength <= 0:
        return None
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    cx, cy = width / 2.0, height / 2.0
    nx = (xx - cx) / cx
    ny = (yy - cy) / cy
    r = np.sqrt(nx * nx + ny * ny) / math.sqrt(2.0)
    mask = 1.0 - strength * np.clip(r, 0.0, 1.0) ** power
    m8 = np.round(mask * 255.0).astype(np.uint8)[..., None]
    return np.ascontiguousarray(np.repeat(m8, 3, axis=2))


# --------------------------------------------------------------------------- #
# Film grain
# --------------------------------------------------------------------------- #
class GrainField:
    """Yumuşak, düşük yoğunluklu film grain. Hazır gürültü kareleri döndürülür."""

    def __init__(self, width: int, height: int, amount: float = 0.05,
                 frames: int = 4, seed: int = 3):
        self.amount = max(0.0, float(amount))
        self.frames: list[np.ndarray] = []
        if self.amount <= 0:
            return
        rng = np.random.default_rng(seed)
        for _ in range(max(1, frames)):
            noise = rng.normal(0.0, 1.0, (height, width)).astype(np.float32)
            noise = cv2.GaussianBlur(noise, (0, 0), 0.7)
            # Düşük yoğunluk: ±amount*255 civarı, -amount*255 ofsetle toplamalı
            scaled = np.clip(noise * self.amount * 255.0 + 128.0, 0, 255).astype(np.uint8)
            self.frames.append(np.repeat(scaled[..., None], 3, axis=2))

    def apply(self, frame: np.ndarray, frame_index: int) -> None:
        if not self.frames or self.amount <= 0:
            return
        noise = self.frames[frame_index % len(self.frames)]
        if noise.shape != frame.shape:      # boyut uyuşmazlığı: sessizce atla
            return
        # addWeighted(out = f + a*(noise-128)) → 0.5/0.5 karışım + ofset ile aynı etki
        out = safe_add_weighted(frame, noise, 1.0, self.amount * 0.5,
                                -128.0 * self.amount * 0.5)
        if out is not frame:
            frame[:] = out


# --------------------------------------------------------------------------- #
# Renk uyumu
# --------------------------------------------------------------------------- #
def amber_grade(image: np.ndarray) -> np.ndarray:
    """Hafif sıcak/kehribar tonlama: gölgeler serin, ışıklar sıcak."""
    img = image.astype(np.float32) * (1.0 / 255.0)
    lum = 0.299 * img[..., 0] + 0.587 * img[..., 1] + 0.114 * img[..., 2]
    shadow_tint = np.array([0.94, 0.97, 1.04], dtype=np.float32)   # hafif mavi gölge
    light_tint = np.array([1.06, 1.01, 0.92], dtype=np.float32)     # sıcak ışık
    w = lum[..., None]
    out = img * (shadow_tint * (1 - w) + light_tint * w)
    # Hafif S eğrisi (film hissi)
    out = np.clip(out, 0.0, 1.0)
    out = out * out * (3.0 - 2.0 * out) * 0.35 + out * 0.65
    return np.ascontiguousarray(np.clip(out * 255.0, 0, 255).astype(np.uint8))


def blur_fill_to_vertical(image: np.ndarray, width: int, height: int) -> np.ndarray:
    """Kare/portre olmayan görseli 9:16'ya blur'lı yansıtma ile genişletir.

    Yöntem: arka planda ortalanmış, bulanıklaştırılmış+karartılmış büyük kopya,
    önde en-boy oranı korunmuş asıl görsel (lettersize).
    """
    img = image
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)
    elif img.shape[2] == 4:
        img = cv2.cvtColor(img, cv2.COLOR_BGRA2RGB)

    target_ar = width / height
    src_ar = img.shape[1] / img.shape[0]

    # Arka plan: dolduracak şekilde kırp-ölçekle
    scale = max(width / img.shape[1], height / img.shape[0])
    bw, bh = int(round(img.shape[1] * scale)), int(round(img.shape[0] * scale))
    big = cv2.resize(img, (bw, bh), interpolation=cv2.INTER_AREA)
    x0 = max(0, (bw - width) // 2)
    y0 = max(0, (bh - height) // 2)
    canvas = np.ascontiguousarray(big[y0:y0 + height, x0:x0 + width])
    if canvas.shape[0] != height or canvas.shape[1] != width:
        canvas = cv2.resize(canvas, (width, height), interpolation=cv2.INTER_LINEAR)
    # Bulanık + karartılmış arka plan
    k = max(31, (width // 10) | 1)
    canvas = cv2.GaussianBlur(canvas, (k, k), 0)
    canvas = cv2.convertScaleAbs(canvas, alpha=0.55, beta=-8)

    # Ön plan: oranı koru
    if src_ar > target_ar:
        fw = width
        fh = int(round(width / src_ar))
    else:
        fh = height
        fw = int(round(height * src_ar))
    fw, fh = max(1, fw), max(1, fh)
    front = cv2.resize(img, (fw, fh), interpolation=cv2.INTER_AREA)
    fx = (width - fw) // 2
    fy = (height - fh) // 2
    _fx, _fy = max(0, fx), max(0, fy)
    _fw = min(fw, canvas.shape[1] - _fx)
    _fh = min(fh, canvas.shape[0] - _fy)
    if _fw > 0 and _fh > 0:
        canvas[_fy:_fy + _fh, _fx:_fx + _fw] = front[:_fh, :_fw]
    return canvas


def fit_cover(image: np.ndarray, width: int, height: int,
              focus_x: float = 0.5, focus_y: float = 0.5) -> np.ndarray:
    """Oranı koruyarak kutuyu tamamen dolduracak şekilde kırp-ölçekle.

    ``focus_x``/``focus_y`` (0..1): kırpma merkezini kaydırır (kullanıcı görseli
    sürükleyerek konumlandırır). 0.5 = ortalı.
    """
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2RGB)
    elif image.shape[2] == 4:
        image = cv2.cvtColor(image, cv2.COLOR_BGRA2RGB)
    scale = max(width / image.shape[1], height / image.shape[0])
    nw = int(round(image.shape[1] * scale))
    nh = int(round(image.shape[0] * scale))
    resized = cv2.resize(image, (nw, nh), interpolation=cv2.INTER_LANCZOS4 if scale > 1 else cv2.INTER_AREA)
    fx = float(min(1.0, max(0.0, focus_x)))
    fy = float(min(1.0, max(0.0, focus_y)))
    x0 = int(round((nw - width) * fx))
    y0 = int(round((nh - height) * fy))
    x0 = max(0, min(nw - width, x0))
    y0 = max(0, min(nh - height, y0))
    out = resized[y0:y0 + height, x0:x0 + width]
    if out.shape[0] != height or out.shape[1] != width:
        out = cv2.resize(out, (width, height))
    return np.ascontiguousarray(out)
