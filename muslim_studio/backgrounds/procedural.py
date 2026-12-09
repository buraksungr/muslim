"""Prosedürel (internetsiz) arka plan ressamı.

Referans atmosfer: sıcak, loş, kehribar tonlu, fenerli ve tarihi taş kapılı
sinematik sahne; sağ taraf metin için görece sakin bırakılır.

Tamamı Pillow + NumPy ile çizilir; hiçbir ağ isteği yoktur ve deterministiktir
(``seed`` aynıysa aynı görüntü üretilir).

Katmanlar (arkadan öne): taş duvar → kemer çerçevesi → kapı aralığından gelen
sıcak ışık → ahşap kapı → zemin → ışık huzmeleri → fenerler → bloom → vinyet →
filmik renk düzenlemesi.
"""
from __future__ import annotations

import math
import zlib

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

PRESETS = {
    "archway": "Taş kemerli kapı (kehribar ışık)",
    "lanterns": "Fenerli taş koridor",
    "night": "Gece, hilal ve kubbe silueti",
}

SS = 1.05          # süper örnekleme (kenar yumuşaklığı)


# --------------------------------------------------------------------------- #
# Yardımcılar
# --------------------------------------------------------------------------- #
def _seed_rng(seed: int) -> np.random.Generator:
    return np.random.default_rng(abs(int(seed)) % (2 ** 32) + 17)


def _vertical_gradient(height: int, width: int, stops: list[tuple[float, tuple[int, int, int]]]
                       ) -> np.ndarray:
    ys = np.linspace(0.0, 1.0, height, dtype=np.float32)
    stops = sorted(stops, key=lambda s: s[0])
    out = np.empty((height, width, 3), dtype=np.float32)
    for c in range(3):
        xs = [s[0] for s in stops]
        cols = [float(s[1][c]) for s in stops]
        out[:, :, c] = np.interp(ys, xs, cols)[:, None]
    return out


def _clamp8(value: float) -> int:
    """Skaler 0..255 kırpma — ``np.clip`` yerine (numpy çağrı yükü yok)."""
    if value <= 0.0:
        return 0
    if value >= 255.0:
        return 255
    return int(value)


def _radial(height: int, width: int, cx: float, cy: float, radius: float,
            power: float = 2.0) -> np.ndarray:
    """0..1 arası yumuşak radyal alan (H, W, 1).

    x/y koordinatları ayrı vektörler olarak tutulur (bellek dostu: tam mesh yok).
    """
    xs = np.arange(width, dtype=np.float32) - float(cx)
    ys = np.arange(height, dtype=np.float32) - float(cy)
    dist = np.sqrt((xs * xs)[None, :] + (ys * ys)[:, None]) * (1.0 / max(radius, 1.0))
    np.clip(dist, 0.0, 1.0, out=dist)
    out = 1.0 - dist
    np.power(out, power, out=out)
    return out[..., None]


def _multiscale_noise(height: int, width: int, rng: np.random.Generator,
                      scales=(0.02, 0.08, 0.35), weights=(0.5, 0.3, 0.2)) -> np.ndarray:
    acc = np.zeros((height, width), np.float32)
    for s, w in zip(scales, weights):
        small_h = max(2, int(height * s))
        small_w = max(2, int(width * s))
        layer = rng.random((small_h, small_w)).astype(np.float32)
        layer = cv2.resize(layer, (width, height), interpolation=cv2.INTER_CUBIC)
        acc += layer * w
    return np.clip(acc, 0, 1)


def pointed_arch_polygon(cx: float, half_w: float, y_bottom: float, y_spring: float,
                         apex_y: float, steps: int = 40) -> list[tuple[float, float]]:
    """İki merkezli sivri kemer dış hattı (görüntü koordinatları, y aşağı).

    Sol yay merkezi ``(cx + d, y_spring)``, sağ yay merkezi ``(cx - d, y_spring)``;
    ``d = r - a``, ``r = (a² + h²) / (2a)``.
    """
    a = float(half_w)
    h = max(1.0, float(y_spring - apex_y))
    r = (a * a + h * h) / (2.0 * a)
    d = r - a
    phi = math.atan2(h, d)
    pts: list[tuple[float, float]] = [(cx - a, y_bottom)]
    # Sol yay: π → π + phi
    for i in range(steps + 1):
        ang = math.pi + phi * (i / steps)
        pts.append((cx + d + r * math.cos(ang), y_spring + r * math.sin(ang)))
    # Sağ yay: -phi → 0
    for i in range(steps + 1):
        ang = -phi + phi * (i / steps)
        pts.append((cx - d + r * math.cos(ang), y_spring + r * math.sin(ang)))
    pts.append((cx + a, y_bottom))
    return pts


def _mask_from_polygon(width: int, height: int, pts: list[tuple[float, float]],
                       blur: float = 1.0) -> np.ndarray:
    img = Image.new("L", (width, height), 0)
    ImageDraw.Draw(img).polygon([(float(x), float(y)) for x, y in pts], fill=255)
    if blur > 0:
        img = img.filter(ImageFilter.GaussianBlur(blur))
    return np.asarray(img).astype(np.float32) / 255.0


def _stone_texture(width: int, height: int, rng: np.random.Generator,
                   base: tuple[int, int, int] = (74, 58, 44),
                   brick_h: int = 64, mortar: float = 0.55) -> np.ndarray:
    """Taş duvar dokusu: düzensiz bloklar, derzler, gürültü ve ince çatlaklar."""
    img = Image.new("RGB", (width, height), base)
    d = ImageDraw.Draw(img)
    y = -int(rng.integers(0, brick_h))
    while y < height:
        h = int(brick_h * rng.uniform(0.82, 1.18))
        x = -int(rng.integers(0, int(brick_h * 2.2)))
        while x < width:
            w = int(brick_h * rng.uniform(1.6, 3.6))
            jitter = rng.uniform(-11, 11)
            col = tuple(_clamp8(c + jitter) for c in base)
            pad = max(1, brick_h // 18)
            x0, y0 = x + pad, y + pad
            x1, y1 = x + w - pad, y + h - pad
            if x1 <= x0 or y1 <= y0:
                x += max(2, w)
                continue
            d.rounded_rectangle((x0, y0, x1, y1), radius=max(1, min(pad * 2, (y1 - y0) // 2)), fill=col)
            d.line((x0, y0, x1, y0),
                   fill=tuple(_clamp8(c + 14) for c in col), width=max(1, pad // 2))
            d.line((x0, y1, x1, y1),
                   fill=tuple(_clamp8(c - 18) for c in col), width=max(1, pad // 2))
            x += w
        y += h
    arr = np.asarray(img).astype(np.float32)
    tex = _multiscale_noise(height, width, rng, scales=(0.015, 0.06, 0.5), weights=(0.45, 0.33, 0.22))
    arr *= (0.70 + 0.55 * tex[..., None])
    crack = Image.new("L", (width, height), 0)
    dc = ImageDraw.Draw(crack)
    for _ in range(max(5, width * height // 400000)):
        x0 = int(rng.integers(0, width))
        y0 = int(rng.integers(0, height))
        pts = [(x0, y0)]
        for _step in range(int(rng.integers(3, 9))):
            x0 += int(rng.integers(-26, 27))
            y0 += int(rng.integers(10, 44))
            pts.append((x0, y0))
        dc.line(pts, fill=int(rng.integers(60, 120)), width=max(1, int(width * 0.0016)))
    crack_arr = np.asarray(crack.filter(ImageFilter.GaussianBlur(0.7))).astype(np.float32) / 255.0
    arr *= (1.0 - crack_arr[..., None] * mortar)
    return np.clip(arr, 0, 255)


def _lantern_sprite(size: int, tint: tuple[int, int, int] = (255, 206, 142)
                    ) -> tuple[np.ndarray, np.ndarray]:
    """Fener sprite'ı: (RGB uint8, alpha uint8).

    v1.2.0: kullanıcı geri bildirimi — küçük fenerler "küçük kareler" gibi
    görünüyordu, hale zayıftı. Bu sürümde:

    * **Yuvarlak hatlı siluet**: armut biçimli cam gövde (üç elips birleşimi),
      kavisli külah, ince askı halkası — sert dikdörtgen yok.
    * **Belirgin bronz çerçeve**: cam siluetinden türetilen halka (dilate−silhouette)
      + boyun/ayak kayıtları; küçültünce bile okunur.
    * **Geniş, yumuşak hale**: çekirdekten dışa doğru üstel sönüm; sprite'ın
      içinde, böylece sahne kompozisyonunda da yumuşak.
    * Alev çekirdeği (sıcak, hafif uzun) + cam gradyanı.
    """
    body_w = max(6.0, float(size))
    body_h = body_w * 1.32
    pad = body_w * 2.4
    W = int(body_w * 2 + pad * 2)
    H = int(body_h + pad * 2.2)
    cx = W / 2.0
    top = pad * 1.25
    bottom = top + body_h
    belly_y = top + body_h * 0.62

    # --- cam silueti (L maske): armut biçimi ---------------------------------
    glass = Image.new("L", (W, H), 0)
    dg = ImageDraw.Draw(glass)
    hw = body_w * 0.94
    dg.ellipse((cx - hw * 0.74, top + body_h * 0.10, cx + hw * 0.74, top + body_h * 0.42), fill=255)
    dg.ellipse((cx - hw, belly_y - body_h * 0.24, cx + hw, belly_y + body_h * 0.32), fill=255)
    dg.ellipse((cx - hw * 0.90, top + body_h * 0.28, cx + hw * 0.90, belly_y + body_h * 0.10),
               fill=255)
    glass = glass.filter(ImageFilter.GaussianBlur(max(0.8, body_w * 0.045)))
    glass_a = np.asarray(glass).astype(np.float32) / 255.0

    # --- bronz çerçeve: siluetin dış halkası ---------------------------------
    import cv2 as _cv2

    binary = (glass_a > 0.45).astype(np.uint8) * 255
    rim_px = max(2, int(round(body_w * 0.085)))
    kernel = _cv2.getStructuringElement(_cv2.MORPH_ELLIPSE, (rim_px * 2 + 1, rim_px * 2 + 1))
    dilated = _cv2.dilate(binary, kernel)
    ring = np.clip(dilated.astype(np.float32) - binary.astype(np.float32), 0, 255) / 255.0
    ring = _cv2.GaussianBlur(ring, (0, 0), max(0.6, body_w * 0.03))

    # --- külah + halka -------------------------------------------------------
    cap = Image.new("L", (W, H), 0)
    dc = ImageDraw.Draw(cap)
    cap_top = top - body_h * 0.02
    cap_bottom = top + body_h * 0.12
    dc.polygon([(cx - body_w * 1.02, cap_bottom), (cx + body_w * 1.02, cap_bottom),
                (cx + body_w * 0.26, cap_top), (cx - body_w * 0.26, cap_top)], fill=255)
    dc.ellipse((cx - body_w * 1.02, cap_bottom - body_h * 0.05,
                cx + body_w * 1.02, cap_bottom + body_h * 0.05), fill=255)
    cap = cap.filter(ImageFilter.GaussianBlur(max(0.5, body_w * 0.02)))
    r_ring = body_w * 0.24
    dc.arc((cx - r_ring, cap_top - r_ring * 2.5, cx + r_ring, cap_top - r_ring * 0.1),
           195, 345, fill=255, width=max(2, int(round(body_w * 0.09))))
    cap_a = np.asarray(cap).astype(np.float32) / 255.0

    # --- ışık: alev çekirdeği + iç ışıma ------------------------------------
    core = Image.new("L", (W, H), 0)
    ImageDraw.Draw(core).ellipse(
        (cx - body_w * 0.62, belly_y - body_w * 0.62, cx + body_w * 0.62, belly_y + body_w * 0.72),
        fill=255)
    core = core.filter(ImageFilter.GaussianBlur(body_w * 0.30))
    core_a = np.asarray(core).astype(np.float32)[..., None] / 255.0

    flame = Image.new("L", (W, H), 0)
    df = ImageDraw.Draw(flame)
    fr = body_w * 0.20
    df.ellipse((cx - fr, belly_y - fr * 1.6, cx + fr, belly_y + fr * 0.7), fill=255)
    df.polygon([(cx, belly_y - fr * 3.4), (cx + fr * 0.5, belly_y - fr * 0.8),
                (cx - fr * 0.5, belly_y - fr * 0.8)], fill=255)
    flame = flame.filter(ImageFilter.GaussianBlur(body_w * 0.07))
    flame_a = np.asarray(flame).astype(np.float32)[..., None] / 255.0

    # --- renk katmanları ----------------------------------------------------
    ys = np.clip((np.arange(H, dtype=np.float32) - top) / max(1.0, bottom - top), 0.0, 1.0)
    grad = ys[:, None, None]
    tint_top = np.array([min(255, tint[0]), min(255, tint[1]), min(255, tint[2])], np.float32)
    tint_bot = np.array([max(60, tint[0] - 40), max(40, tint[1] - 92), max(20, tint[2] - 104)],
                        np.float32)
    glass_rgb = tint_top[None, None, :] * (1.0 - grad) + tint_bot[None, None, :] * grad
    glass_rgb = 0.62 * glass_rgb + 0.38 * np.array([255, 244, 214], np.float32)[None, None, :]
    glass_rgb = glass_rgb * (1.0 - 0.55 * core_a) + np.array([255, 238, 200], np.float32) * (0.55 * core_a)
    glass_rgb = glass_rgb * (1.0 - flame_a) + np.array([255, 250, 236], np.float32) * flame_a

    bronze = np.array([112, 78, 42], np.float32)
    bronze_hi = np.array([206, 160, 100], np.float32)
    cap_rgb = (bronze_hi * 0.55 + bronze * 0.45)[None, None, :]

    rgb = np.zeros((H, W, 3), np.float32)
    alpha = np.zeros((H, W), np.float32)
    for layer_a, layer_rgb in (
        (glass_a[..., None], glass_rgb),
        (np.maximum(ring, cap_a)[..., None] * 0.98,
         np.where((ring > cap_a)[..., None], bronze_hi[None, None, :], cap_rgb)),
    ):
        rgb = rgb * (1.0 - layer_a) + layer_rgb * layer_a
        alpha = np.maximum(alpha, layer_a[..., 0] * 255.0)

    # --- geniş yumuşak hale (alfa ile, sprite içinde) ------------------------
    halo = Image.new("L", (W, H), 0)
    dh = ImageDraw.Draw(halo)
    hr = body_w * 2.6
    dh.ellipse((cx - hr, belly_y - hr, cx + hr, belly_y + hr), fill=110)
    hr2 = body_w * 1.35
    dh.ellipse((cx - hr2, belly_y - hr2, cx + hr2, belly_y + hr2), fill=175)
    halo = halo.filter(ImageFilter.GaussianBlur(body_w * 0.62))
    halo_a = np.asarray(halo).astype(np.float32)
    halo_rgb = np.array([min(255, tint[0]), int(tint[1] * 0.70), int(tint[2] * 0.40)], np.float32)
    ha = (halo_a / 255.0)[..., None] * 0.72
    rgb = rgb * (1.0 - ha) + halo_rgb[None, None, :] * ha
    alpha = np.maximum(alpha, np.minimum(150.0, halo_a * 0.62))

    return (np.clip(rgb, 0, 255).astype(np.uint8),
            np.clip(alpha, 0, 255).astype(np.uint8))


def _composite(base: np.ndarray, rgb: np.ndarray, alpha: np.ndarray, x: int, y: int,
               gain: float = 1.0) -> None:
    """(x, y) sol-üst köşesine alfa karışımı (yerinde)."""
    if gain <= 0:
        return
    h, w = alpha.shape
    H, W = base.shape[:2]
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + w), min(H, y + h)
    if x1 <= x0 or y1 <= y0:
        return
    a = alpha[y0 - y:y1 - y, x0 - x:x1 - x].astype(np.float32)[..., None] / 255.0
    if gain < 1.0:
        a = a * gain
    src = rgb[y0 - y:y1 - y, x0 - x:x1 - x].astype(np.float32)
    roi = base[y0:y1, x0:x1]
    roi *= (1.0 - a)
    roi += src * a


_FILMIC_TABLE: np.ndarray | None = None


def _filmic(x: np.ndarray, contrast: float = 0.32) -> np.ndarray:
    """Hafif S eğrisi (film hissi) — 256 girişlik LUT ile (çok daha hızlı)."""
    global _FILMIC_TABLE
    if _FILMIC_TABLE is None:
        t = np.arange(256, dtype=np.float32) / 255.0
        s_curve = t * t * (3.0 - 2.0 * t)
        _FILMIC_TABLE = np.clip((t * (1.0 - contrast) + s_curve * contrast) * 255.0, 0, 255).astype(np.uint8)
    idx = np.clip(x, 0, 255).astype(np.uint8)
    return _FILMIC_TABLE[idx].astype(np.float32)


def _add_star(img: np.ndarray, x: int, y: int, radius: int, brightness: float) -> None:
    """Küçük bir yıldız noktası (tam kare dizi oluşturmadan)."""
    H, W = img.shape[:2]
    pad = radius * 3
    x0, x1 = max(0, x - pad), min(W, x + pad + 1)
    y0, y1 = max(0, y - pad), min(H, y + pad + 1)
    if x1 <= x0 or y1 <= y0:
        return
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    dist = np.sqrt((xx - x) ** 2 + (yy - y) ** 2) / max(radius, 1.0)
    glow = np.clip(1.0 - dist, 0, 1) ** 2.2
    img[y0:y1, x0:x1] += glow[..., None] * np.array((255, 250, 235), np.float32) * brightness


# --------------------------------------------------------------------------- #
# Ana sahne
# --------------------------------------------------------------------------- #
def render(preset: str = "archway", width: int = 1080, height: int = 1920,
           seed: int = 94, supersample: float | None = None
           ) -> tuple[np.ndarray, list[list[float]]]:
    """Prosedürel arka planı üretir.

    Döndürür: ``(RGB uint8 görüntü (height, width, 3), glow noktaları [[x, y]])``
    Glow noktaları normalize (0..1) koordinatlardır ve arayüzde düzenlenebilir.
    """
    if preset not in PRESETS:
        preset = "archway"
    rng = _seed_rng(seed + zlib.crc32(preset.encode()) % 9973)
    k = float(supersample or SS)
    W, H = int(width * k), int(height * k)
    night = preset == "night"

    # ---------------------------------------------------------------- duvar --
    stone_base = (30, 25, 21) if night else (52, 40, 30)
    wall = _stone_texture(W, H, rng, base=stone_base, brick_h=int(H * (0.028 if night else 0.031)))
    # uzaklık: üst köşeler daha karanlık, ortada hafif açılma
    wall *= _vertical_gradient(H, W, [(0.0, (58, 56, 54)), (0.50, (104, 100, 96)), (1.0, (34, 32, 30))]) / 70.0

    # -------------------------------------------------------------- geometri --
    cx = W * 0.30
    half_w = W * 0.175
    y_bottom = H * 1.01
    y_spring = H * 0.475
    apex_y = H * 0.175
    ring = W * 0.040

    inner_pts = pointed_arch_polygon(cx, half_w, y_bottom, y_spring, apex_y)
    outer_pts = pointed_arch_polygon(cx, half_w + ring, y_bottom, y_spring - ring * 0.10, apex_y - ring * 1.15)
    opening = _mask_from_polygon(W, H, inner_pts, blur=k * 1.1)
    outer = _mask_from_polygon(W, H, outer_pts, blur=k * 1.1)
    arch_ring = np.clip(outer - opening, 0.0, 1.0)

    # --- kapı aralığından gelen ışık (loş, kehribar) ---
    interior = _vertical_gradient(H, W, [
        (0.00, (255, 226, 178)),
        (0.14, (255, 206, 148)),
        (0.42, (246, 184, 118)),
        (0.66, (208, 146, 88)),
        (0.84, (122, 82, 50)),
        (1.00, (52, 36, 24)),
    ])
    # aralıkta sıcak parlama (küçük, kontrollü)
    interior += _radial(H, W, cx + half_w * 0.3, H * 0.54, W * 0.30, 2.2) * np.array((34, 24, 14), np.float32)

    # --- ahşap kapı: aralığın sol ~%62'si, sağda ışık yarığı ---
    door_r = cx - half_w + 2 * half_w * 0.64
    door_img = Image.new("RGB", (W, H), (0, 0, 0))
    dd = ImageDraw.Draw(door_img)
    door_y0 = 0.0  # kapı maskesi kemerle kırpılır; üstte düz kesik oluşmasın
    planks = 7
    for i in range(planks):
        px0 = cx - half_w + (door_r - (cx - half_w)) * i / planks
        px1 = cx - half_w + (door_r - (cx - half_w)) * (i + 1) / planks
        jitter = rng.uniform(-6, 8)
        col = tuple(int(np.clip(c + jitter, 0, 255)) for c in (44, 28, 16))
        dd.rectangle((px0, door_y0, px1, y_bottom), fill=col)
        dd.line((px1, door_y0, px1, y_bottom), fill=(20, 12, 7), width=max(2, int(W * 0.0022)))
        for _v in range(3):
            vx = rng.uniform(px0 + 2, max(px0 + 3, px1 - 2))
            dd.line((vx, door_y0, vx, y_bottom), fill=(32, 20, 11), width=1)
    stud = max(3, int(W * 0.0045))
    for i in range(planks):
        pxc = cx - half_w + (door_r - (cx - half_w)) * (i + 0.5) / planks
        for yy in np.arange(y_spring, y_bottom, H * 0.078):
            for off in (-stud, stud):
                dd.ellipse((pxc + off - stud * 0.8, yy - stud * 0.8, pxc + off + stud * 0.8, yy + stud * 0.8),
                           fill=(22, 16, 11))
    for yy in (y_spring + (y_bottom - y_spring) * 0.26, y_spring + (y_bottom - y_spring) * 0.74):
        dd.rectangle((cx - half_w, yy - stud * 0.55, door_r, yy + stud * 0.55), fill=(32, 23, 15))

    door_mask_img = Image.new("L", (W, H), 0)
    dmi = ImageDraw.Draw(door_mask_img)
    dmi.polygon(inner_pts, fill=255)
    dmi.rectangle((int(door_r), 0, W, H), fill=0)
    door_mask = np.asarray(door_mask_img.filter(ImageFilter.GaussianBlur(k * 0.8))).astype(np.float32) / 255.0
    door_mask = np.clip(door_mask, 0, 1) * opening
    door_rgb = np.asarray(door_img).astype(np.float32)
    # kapının ışığa bakan kenarında sıcak kenar ışığı
    edge = np.exp(-((np.arange(W)[None, :] - door_r) / (W * 0.010)) ** 2) * opening
    door_rgb += edge[..., None] * np.array((255, 176, 104), np.float32) * 0.30

    # ---------------------------------------------------------------- birleştir
    img = wall * (1.0 - opening[..., None]) + interior * opening[..., None]
    img = img * (1.0 - door_mask[..., None]) + door_rgb * door_mask[..., None]

    # --- kemer çerçevesi (taş) ---
    ring_tex = _stone_texture(W, H, _seed_rng(seed + 31), base=(96, 78, 60), brick_h=int(H * 0.019))
    ring_lit = _radial(H, W, cx + W * 0.03, H * 0.50, W * 0.50, 1.35)
    ring_col = ring_tex * (0.72 + 0.85 * ring_lit)
    # iç kenar gölgesi (derinlik) ve dış kenarda ince ışık
    inner_shadow = np.clip(_mask_from_polygon(
        W, H, pointed_arch_polygon(cx, half_w + ring * 0.30, y_bottom, y_spring, apex_y),
        blur=k * 1.6) - opening, 0, 1)[..., None]
    ring_col *= (1.0 - inner_shadow * 0.62)
    outer_hi = np.clip(outer - _mask_from_polygon(
        W, H, pointed_arch_polygon(cx, half_w + ring * 0.72, y_bottom, y_spring - ring * 0.06, apex_y - ring * 0.8),
        blur=k * 1.6), 0, 1)[..., None]
    ring_col += outer_hi * np.array((120, 92, 62), np.float32)
    img = img * (1.0 - arch_ring[..., None]) + ring_col * arch_ring[..., None]

    # kemer taş derzleri
    joints = Image.new("L", (W, H), 0)
    dj = ImageDraw.Draw(joints)
    for i in range(1, 5):
        off = ring * i / 5.0
        pts = pointed_arch_polygon(cx, half_w + off, y_bottom * 0.60, y_spring - off * 0.10, apex_y - off * 1.15)
        dj.line(pts, fill=80, width=max(1, int(W * 0.0015)))
    for ang_deg in range(-72, 74, 10):
        ang = math.radians(ang_deg)
        for r0, r1 in ((half_w * 0.99, half_w + ring * 0.99),):
            x0 = cx + math.sin(ang) * r0
            y0 = y_spring - math.cos(ang) * r0
            x1 = cx + math.sin(ang) * r1
            y1 = y_spring - math.cos(ang) * r1
            if y0 < y_spring - half_w * 0.20:
                dj.line((x0, y0, x1, y1), fill=70, width=max(1, int(W * 0.0013)))
    joint_a = np.asarray(joints.filter(ImageFilter.GaussianBlur(k * 0.6))).astype(np.float32) / 255.0
    img *= (1.0 - (joint_a * arch_ring * 0.55)[..., None])

    # kemer çevresindeki ışık sızması (duvara vuran sıcak hale)
    halo = _radial(H, W, cx, H * 0.52, W * 0.55, 2.6)
    img += halo * np.array((58, 36, 20), np.float32) * (1.0 - opening[..., None])

    # ---------------------------------------------------------------- zemin ---
    floor_y = int(H * 0.895)
    floor_tex = _stone_texture(W, H, _seed_rng(seed + 77), base=(42, 32, 25), brick_h=int(H * 0.026))
    floor_grad = _vertical_gradient(H, W, [(0.0, (96, 88, 80)), (0.45, (52, 47, 42)), (1.0, (14, 12, 10))])
    floor_arr = floor_tex * (floor_grad / 64.0)
    band = np.clip((np.arange(H) - floor_y) / (H * 0.018), 0, 1)[:, None, None]
    img = img * (1 - band) + floor_arr * band
    # zemine düşen ışık havuzu
    img += _radial(H, W, cx, floor_y + H * 0.03, W * 0.42, 2.4) * np.array((110, 74, 44), np.float32)

    # ------------------------------------------------------------ ışık huzmesi
    rays = Image.new("L", (W, H), 0)
    dr = ImageDraw.Draw(rays)
    origin = (cx + W * 0.015, H * 0.44)
    for _ in range(6):
        ang = math.radians(rng.uniform(6, 28))
        length = W * rng.uniform(0.80, 1.15)
        spread = rng.uniform(0.010, 0.030)
        p1 = (origin[0] + math.cos(ang - spread) * length, origin[1] + math.sin(ang - spread) * length)
        p2 = (origin[0] + math.cos(ang + spread) * length, origin[1] + math.sin(ang + spread) * length)
        dr.polygon([origin, p1, p2], fill=int(rng.uniform(22, 44)))
    rays_a = np.asarray(rays.filter(ImageFilter.GaussianBlur(W * 0.028))).astype(np.float32) / 255.0
    img += rays_a[..., None] * np.array((255, 196, 132), np.float32) * 0.42

    # ---------------------------------------------------------------- fenerler
    if night:
        lantern_specs = [(0.115, 0.400, 0.0215), (0.845, 0.340, 0.0230), (0.575, 0.640, 0.0170)]
    elif preset == "lanterns":
        lantern_specs = [(0.135, 0.295, 0.0225), (0.435, 0.285, 0.0195), (0.700, 0.320, 0.0220),
                         (0.880, 0.425, 0.0180), (0.640, 0.600, 0.0180), (0.875, 0.695, 0.0160)]
    else:
        lantern_specs = [(0.128, 0.298, 0.0215), (0.462, 0.232, 0.0175), (0.742, 0.350, 0.0230),
                         (0.888, 0.520, 0.0185), (0.585, 0.688, 0.0155)]

    glow_points: list[list[float]] = []
    glow_acc = np.zeros((H, W, 3), np.float32)
    chain_layer = Image.new("L", (W, H), 0)
    dch = ImageDraw.Draw(chain_layer)
    for (fx, fy, fs) in lantern_specs:
        px = int(W * fx)
        py = int(H * fy)
        size = max(8.0, W * fs)
        sprite_rgb, sprite_a = _lantern_sprite(size, (255, 200, 136) if not night else (255, 182, 112))
        sh, sw = sprite_a.shape
        _composite(img, sprite_rgb.astype(np.float32), sprite_a, px - sw // 2, py - sh // 2)
        # ışıma: yakın sıcak çekirdek + geniş, zayıf hale
        glow_acc += _radial(H, W, px, py, size * 5.2, 2.9) * np.array((150, 96, 48), np.float32)
        glow_acc += _radial(H, W, px, py, size * 2.0, 1.9) * np.array((140, 96, 52), np.float32)
        # zincir
        dch.line((px, 0, px, py - sh // 2 + size * 0.3), fill=70, width=max(2, int(W * 0.0020)))
        glow_points.append([round(float(fx), 4), round(float(fy), 4)])

    img += glow_acc
    chain_a = np.asarray(chain_layer.filter(ImageFilter.GaussianBlur(0.8))).astype(np.float32) / 255.0
    img *= (1.0 - chain_a[..., None] * 0.75)

    # ------------------------------------------------------------- gece sahnesi
    if night:
        sil = Image.new("L", (W, H), 0)
        ds = ImageDraw.Draw(sil)
        # büyük kubbe + kasnak
        ds.rectangle((W * 0.560, H * 0.742, W * 1.02, H * 1.02), fill=255)
        ds.ellipse((W * 0.545, H * 0.700, W * 1.03, H * 0.800), fill=255)
        ds.ellipse((W * 0.610, H * 0.606, W * 0.965, H * 0.712), fill=255)
        ds.rectangle((W * 0.616, H * 0.652, W * 0.960, H * 0.720), fill=255)
        # alem (kubbe tepesinde ince)
        ds.polygon([(W * 0.780, H * 0.606), (W * 0.796, H * 0.606), (W * 0.788, H * 0.566)], fill=255)
        # minare: ince gövde + şerefe + külah
        mx0, mx1 = W * 0.512, W * 0.532
        ds.rectangle((mx0, H * 0.520, mx1, H * 0.980), fill=255)
        ds.rectangle((W * 0.505, H * 0.612, W * 0.539, H * 0.628), fill=255)
        ds.polygon([(W * 0.501, H * 0.520), (W * 0.543, H * 0.520), (W * 0.522, H * 0.462)], fill=255)
        sil_a = np.asarray(sil.filter(ImageFilter.GaussianBlur(k * 0.9))).astype(np.float32) / 255.0 * 0.95
        img = img * (1 - sil_a[..., None]) + np.array((9, 10, 15), np.float32) * sil_a[..., None]

        moon = Image.new("L", (W, H), 0)
        dm_ = ImageDraw.Draw(moon)
        mx, my, mr = int(W * 0.815), int(H * 0.150), int(W * 0.050)
        dm_.ellipse((mx - mr, my - mr, mx + mr, my + mr), fill=255)
        dm_.ellipse((mx - int(mr * 0.45), my - int(mr * 1.15), mx + int(mr * 1.5), my + int(mr * 0.85)), fill=0)
        moon_a = np.asarray(moon.filter(ImageFilter.GaussianBlur(k * 0.8))).astype(np.float32) / 255.0
        img = img * (1 - moon_a[..., None] * 0.96) + np.array((255, 244, 214), np.float32) * (moon_a[..., None] * 0.96)
        img += _radial(H, W, mx, my, mr * 9, 2.8) * np.array((255, 236, 190), np.float32) * 0.22
        for _ in range(55):
            _add_star(img, int(rng.integers(0, W)), int(rng.integers(0, int(H * 0.46))),
                      max(1, int(W * rng.uniform(0.0007, 0.0018))), float(rng.uniform(18, 52)))

    # ------------------------------------------------------- metin alanını sakinleştir
    calm = _radial(H, W, W * 0.80, H * 0.50, W * 0.80, 1.4)
    img *= (1.0 - np.clip(calm * 0.26, 0, 0.34))

    # ------------------------------------------------------------- atmosfer/bloom
    img = np.clip(img, 0, 255)
    bright = np.clip((img - 205.0) / 70.0, 0, 1)
    bloom = cv2.GaussianBlur(bright, (0, 0), W * 0.020)
    img = np.clip(img + bloom * 52.0, 0, 255)

    # vinyet
    vign = _radial(H, W, W * 0.42, H * 0.46, max(W, H) * 0.82, 1.9)
    img *= (1.0 - np.clip((1.0 - vign) * 0.58, 0, 0.68))

    # filmik renk + grain
    img = _filmic(img, 0.30)
    grain = rng.normal(0, 3.0, (H, W, 1)).astype(np.float32)
    img = np.clip(img + grain, 0, 255)

    out = cv2.resize(img.astype(np.uint8), (width, height), interpolation=cv2.INTER_AREA)
    return out, glow_points
