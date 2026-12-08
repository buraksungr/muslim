"""Metin katmanı: düzen (layout), süslemeler ve daktilo (typewriter) efekti.

Tasarım:
  * Düzen bir kez hesaplanır. Her satır için glif maskesi (L modu) yalnızca
    "açığa çıkan karakter sayısı" değiştiğinde yeniden üretilir ve önbelleğe
    alınır (premultiplied RGB + alpha).
  * Karede satır başına tek bir ``out = dst*(1-a) + premul`` birleştirmesi
    yapılır; yani ton başına maliyet düşüktür.

Zamanlama: toplam yazma süresi videonun ``done_ratio`` (varsayılan %75) anında
bitecek şekilde otomatik hesaplanır; satır aralarında kısa duraklama vardır.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .effects import smoothstep
from .safe_draw import blend_over, intersect_roi
from .fonts import load_font
from .models import TextSpec
from .text_wrap import wrap_balanced

# Layout sabitleri (1080x1920 referans; oransal çalışır)
PANEL_MAX_H_RATIO = 0.86
#: Metin bloğu genişliği ≈ kare genişliğinin %80'i (kullanıcı isteği).
PANEL_W_RATIO = {"right": 0.80, "center": 0.80, "left": 0.80}
PANEL_MARGIN_RATIO = 0.048
PANEL_PAD_RATIO = 0.045         # panel iç boşluk (genişliğe oranı)
#: Telefonda okunur en küçük boyutlar (1080×1920'de piksel)
MIN_TITLE_PX = 84
MIN_BODY_PX = 54
#: Satır yüksekliği ≈ 1,35 (kullanıcı isteği)


def hex_to_rgb(value: str, fallback: tuple[int, int, int] = (243, 228, 194)) -> tuple[int, int, int]:
    try:
        value = value.lstrip("#")
        return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except (ValueError, AttributeError, IndexError):
        return fallback


# --------------------------------------------------------------------------- #
@dataclass
class TextLine:
    """Tek bir metin satırı (başlık, alt başlık veya gövde satırı)."""

    text: str
    kind: str                       # title | subtitle | body
    font_size: int
    weight: str
    y_top: int                      # çerçeve koordinatı (ascender üstü)
    x_anchor: int                   # çerçeve koordinatı
    anchor: str                     # "la" | "ma" | "ra"
    line_height: int
    reveal_start: float = 0.0       # bu satırın ilk karakterinin zamanı
    char_times: list[float] = field(default_factory=list)  # mutlak zamanlar
    statik_alpha_time: float = 0.0  # statik (harf harf olmayan) satırlar için

    def char_count(self) -> int:
        return len(self.text)


@dataclass
class Layout:
    width: int
    height: int
    lines: list[TextLine]
    panel_rect: tuple[int, int, int, int] | None
    ornament_tops: list[tuple[int, int]]   # (x0, x1) ve y bir sonraki listede
    ornament_y: list[int]
    color: tuple[int, int, int]
    accent: tuple[int, int, int]
    duration: float
    fade_out: float
    cursor: bool
    cursor_height: int
    cursor_x0: int
    body_font_size: int
    #: Gövde metni panele sığmadı ve "…" ile kısaltıldı (kullanıcı uyarılır)
    body_overflow: bool = False


# --------------------------------------------------------------------------- #
# Düzen hesaplama
# --------------------------------------------------------------------------- #
def build_layout(spec: TextSpec, width: int, height: int, duration: float) -> Layout:
    spec.validate()
    color = hex_to_rgb(spec.color)
    accent = hex_to_rgb(spec.accent_color, (201, 162, 39))

    panel_w = int(width * PANEL_W_RATIO.get(spec.position, 0.715))
    margin = int(width * PANEL_MARGIN_RATIO)
    pad = int(panel_w * PANEL_PAD_RATIO)
    if spec.position == "right":
        panel_x = width - margin - panel_w
    elif spec.position == "left":
        panel_x = margin
    else:
        panel_x = (width - panel_w) // 2
    # Serbest konum (kullanıcı önizlemede sürüklediyse): panel merkezi taşınır,
    # çerçeve içinde kalacak şekilde sınırlanır. Önizleme = render.
    if spec.offset_x >= 0.0:
        panel_x = int(round(spec.offset_x * width - panel_w / 2))
        panel_x = max(margin // 2, min(width - panel_w - margin // 2, panel_x))
    content_w = panel_w - 2 * pad
    # Küçük önizleme çözünürlüklerinde (ör. 360×640) boyutları oransal küçült;
    # 1080×1920'de ise telefon-okunur tabanlar geçerli.
    scale = min(1.0, width / 1080.0)
    title_size = max(28, int(round(max(spec.title_size, MIN_TITLE_PX) * scale)))
    subtitle_size = max(18, int(round(spec.subtitle_size * scale)))
    min_body = max(20, int(round(MIN_BODY_PX * scale)))

    anchor = {"left": "la", "center": "ma", "right": "ra"}[spec.align]
    if spec.align == "left":
        content_x = panel_x + pad
    elif spec.align == "right":
        content_x = panel_x + panel_w - pad
    else:
        content_x = panel_x + panel_w // 2

    # --- Başlık ---
    title_font = load_font(spec.font_family, "semibold", title_size)
    title_lines_raw: list[str] = []
    if spec.title.strip():
        title_lines_raw = wrap_balanced(spec.title.strip(), title_font, content_w)[:2]
    sub_font = load_font(spec.font_family, "regular", subtitle_size)
    sub_lines_raw: list[str] = []
    if spec.subtitle.strip():
        sub_lines_raw = wrap_balanced(spec.subtitle.strip(), sub_font, content_w)[:2]

    title_h = len(title_lines_raw) * int(title_size * 1.28)
    sub_h = len(sub_lines_raw) * int(subtitle_size * 1.35)
    ornament_h = int(title_size * 0.95) if spec.ornament and title_lines_raw else 0
    head_h = title_h + sub_h + ornament_h

    max_body_h = int(height * PANEL_MAX_H_RATIO) - head_h - 2 * pad - int(height * 0.02)
    max_body_h = max(80, max_body_h)

    body_size = max(min_body, int(round(max(spec.body_size, MIN_BODY_PX) * scale)))
    body_font = load_font(spec.font_family, spec.font_weight, body_size)
    wrapped = [wrap_balanced(line, body_font, content_w) for line in spec.lines()]
    flat = [ln for group in wrapped for ln in group]
    line_h = int(body_size * spec.line_spacing)
    # Sığmıyorsa gövde fontunu küçült — ama telefon-okunur tabanın altına inme
    while flat and len(flat) * line_h > max_body_h and body_size > max(26, min_body):
        body_size -= 2
        body_font = load_font(spec.font_family, spec.font_weight, body_size)
        wrapped = [wrap_balanced(line, body_font, content_w) for line in spec.lines()]
        flat = [ln for group in wrapped for ln in group]
        line_h = int(body_size * spec.line_spacing)
    body_overflow = len(flat) * line_h > max_body_h
    if body_overflow and flat:
        keep = max(1, max_body_h // max(line_h, 1))
        flat = flat[:keep]
        if flat:
            flat[-1] = flat[-1].rstrip(" .") + "…"

    body_h = len(flat) * line_h
    panel_h = head_h + body_h + 2 * pad + int(height * 0.012)
    panel_h = min(panel_h, int(height * PANEL_MAX_H_RATIO))
    if spec.offset_x >= 0.0 or spec.offset_y != 0.5:
        # Dikey konum: kullanıcı seçimi (0 = üst, 1 = alt), çerçevede sınırlı
        panel_y = int(round(spec.offset_y * height - panel_h / 2))
        panel_y = max(int(height * 0.03), min(height - panel_h - int(height * 0.03),
                                              panel_y))
    else:
        panel_y = max(int(height * 0.06), (height - panel_h) // 2)

    lines: list[TextLine] = []
    y = panel_y + pad

    for text in title_lines_raw:
        lines.append(TextLine(text, "title", title_size, "semibold", y, content_x,
                              anchor, int(title_size * 1.28)))
        y += int(title_size * 1.28)
    # Başlık ile alt başlık arası nefes payı
    if title_lines_raw and sub_lines_raw:
        y += int(subtitle_size * 0.15)
    for text in sub_lines_raw:
        lines.append(TextLine(text, "subtitle", subtitle_size, "regular", y, content_x,
                              anchor, int(subtitle_size * 1.35)))
        y += int(subtitle_size * 1.35)

    ornament_centers: list[int] = []
    ornament_spans: list[tuple[int, int]] = []
    if ornament_h:
        oy = y + ornament_h // 2
        ornament_centers.append(oy)
        half = min(int(content_w * 0.36), int(panel_w * 0.34)) // 2
        ornament_spans.append((content_x - half, content_x + half))
        y += ornament_h

    y += int(height * 0.012)
    body_start_y = y

    # --- Daktilo zamanlaması ---
    total_chars = sum(len(t) for t in flat)
    pauses = max(0, len(flat) - 1) * spec.line_pause
    start_t = max(0.35, duration * spec.body_start_ratio)
    end_t = max(start_t + 0.5, duration * spec.done_ratio)
    span = max(0.4, end_t - start_t - pauses)
    per_char = span / max(1, total_chars)
    # Çok kısa sürelerde bile okunabilir bir alt sınır koy (yazı yine de %75'te biter)
    per_char = max(per_char, 0.012)

    t_cursor = start_t
    body_lines: list[TextLine] = []
    for row, text in enumerate(flat):
        if row > 0:
            t_cursor += spec.line_pause
        times = [t_cursor + i * per_char for i in range(len(text))]
        t_cursor += len(text) * per_char
        body_lines.append(
            TextLine(text, "body", body_size, spec.font_weight,
                     body_start_y + row * line_h, content_x, anchor, line_h,
                     reveal_start=times[0] if times else t_cursor,
                     char_times=times)
        )
    lines.extend(body_lines)

    return Layout(
        width=width, height=height, lines=lines,
        panel_rect=(panel_x, panel_y, panel_w, panel_h) if spec.panel else None,
        ornament_tops=ornament_spans, ornament_y=ornament_centers,
        color=color, accent=accent, duration=duration, fade_out=spec.fade_out,
        cursor=spec.cursor, cursor_height=int(body_size * 0.92),
        cursor_x0=content_x, body_font_size=body_size, body_overflow=body_overflow,
    )


# --------------------------------------------------------------------------- #
# Panel (statik, bir kez üretilir)
# --------------------------------------------------------------------------- #
def build_panel_layer(rect: tuple[int, int, int, int], width: int, height: int,
                      strength: float, accent: tuple[int, int, int]) -> tuple[np.ndarray, np.ndarray, int, int]:
    """Yarı saydam koyu gradyan panel → (alpha uint8, premul uint8 RGB, x, y).

    Panelin tüm kenarları yumuşakça söner (feather); böylece sert dikdörtgen
    kenarı görünmez ve metin bloğu arka plana "oturur".
    """
    x, y, w, h = rect
    x = max(0, x)
    y = max(0, y)
    w = min(w, width - x)
    h = min(h, height - y)
    if w <= 4 or h <= 4:
        return np.zeros((1, 1), np.uint8), np.zeros((1, 1, 3), np.uint8), 0, 0

    strength = float(np.clip(strength, 0.0, 0.95))
    feather = max(24.0, min(w, h) * 0.09)

    # Yumuşak kenar alanı: her kenardan uzaklığa göre 0..1
    xs = np.arange(w, dtype=np.float32)
    ys = np.arange(h, dtype=np.float32)
    fx = np.minimum(xs, w - 1 - xs) / feather
    fy = np.minimum(ys, h - 1 - ys) / feather
    ex = np.clip(fx, 0, 1)[None, :]
    ey = np.clip(fy, 0, 1)[:, None]
    edge = (ex * ey) ** 0.85
    edge = edge * edge * (3.0 - 2.0 * edge)          # smoothstep

    # Dikey gradyan: üstte daha şeffaf, altta daha koyu (metin okunabilirliği)
    grad = np.linspace(0.68, 1.0, h, dtype=np.float32)[:, None]
    alpha = edge * grad * strength
    alpha8 = np.clip(alpha * 255.0, 0, 255).astype(np.uint8)

    panel_color = np.array([10, 9, 8], dtype=np.uint16)
    premul = (alpha8[..., None].astype(np.uint16) * panel_color // 255).astype(np.uint8)

    # Üst kenarda ince kehribar çizgi (blok hissi) — yalnızca iç kısımda, yumuşak
    line = np.zeros((h, w), np.float32)
    ly = int(max(8, h * 0.012))
    if ly + 2 < h:
        line[ly:ly + 2, :] = 1.0
        line = cv2.GaussianBlur(line, (0, 0), max(2.0, w * 0.004))
        line *= edge
    line_a = np.clip(line * 255.0 * 0.22 * (strength / 0.55), 0, 255).astype(np.uint8)
    premul_line = (line_a[..., None].astype(np.uint16) * np.array(accent, dtype=np.uint16) // 255).astype(np.uint8)
    alpha8 = np.maximum(alpha8, line_a)
    premul = np.maximum(premul, premul_line)
    return alpha8, premul, x, y


def build_scrim_layer(rect: tuple[int, int, int, int], width: int, height: int,
                      strength: float = 1.0) -> tuple[np.ndarray, np.ndarray, int, int]:
    """Metnin arkasına yumuşak **gradyan karartma** (scrim).

    Panelden farkı: dikdörtgen değil, üstten alta ve kenarlara doğru tamamen
    sönen bir gradyan. Amaç okunabilirlik; panel kapalıyken bile yazının
    arkasında hafif bir karartma kalır (kullanıcı isteği).
    """
    x, y, w, h = rect
    # Kenarlarda taşma payı (yumuşak sönüm için)
    pad_x = int(w * 0.10)
    pad_y = int(h * 0.16)
    x0 = max(0, x - pad_x)
    y0 = max(0, y - pad_y)
    x1 = min(width, x + w + pad_x)
    y1 = min(height, y + h + pad_y)
    ww, hh = max(1, x1 - x0), max(1, y1 - y0)
    ys = np.arange(hh, dtype=np.float32)[:, None]
    xs = np.arange(ww, dtype=np.float32)[None, :]
    edge_x = np.minimum(xs, ww - 1 - xs) / max(1.0, pad_x + w * 0.35)
    edge_y = np.minimum(ys, hh - 1 - ys) / max(1.0, pad_y + h * 0.30)
    edge = np.clip(edge_x, 0, 1) ** 0.75 * np.clip(edge_y, 0, 1) ** 0.75
    edge = edge * edge * (3.0 - 2.0 * edge)
    # Dikey: üstte hafif, altta biraz daha koyu
    grad = np.linspace(0.72, 1.0, hh, dtype=np.float32)[:, None]
    alpha = edge * grad * float(np.clip(strength, 0.0, 1.0)) * 0.62
    alpha8 = np.clip(alpha * 255.0, 0, 255).astype(np.uint8)
    premul = (alpha8[..., None].astype(np.uint16) * np.array([8, 7, 7], np.uint16) // 255
              ).astype(np.uint8)
    return alpha8, premul, x0, y0


def build_ornament_layer(span: tuple[int, int], center_y: int, width: int,
                         accent: tuple[int, int, int], scale: int) -> tuple[np.ndarray, np.ndarray, int, int]:
    """Başlık altındaki ince çizgi + ortada elmas süsü (Pillow ile çizilir)."""
    x0, x1 = span
    half_h = max(14, int(scale * 0.42))
    w = max(8, x1 - x0)
    h = half_h * 2
    img = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(img)
    cy = half_h
    # Sol/sağ incelen çizgi: küçük parçalarla "fade"
    segments = 60
    for i in range(segments):
        fx0 = int(w * i / segments)
        fx1 = int(w * (i + 1) / segments) + 1
        dist = abs((i + 0.5) / segments - 0.5) * 2.0  # 0 merkez, 1 uç
        a = int(230 * (1.0 - dist ** 2.2))
        d.rectangle((fx0, cy - 1, fx1, cy), fill=max(0, min(255, a)))
    # Ortada elmas + iki küçük nokta
    r = max(5, int(scale * 0.085))
    cx = w // 2
    d.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=255)
    for sign in (-1, 1):
        dot = max(1, r // 3)
        dx = cx + sign * int(r * 2.2)
        d.rectangle((dx - dot, cy - dot, dx + dot, cy + dot), fill=200)
    a8 = np.asarray(img)
    premul = (a8[..., None].astype(np.uint16) * np.array(accent, dtype=np.uint16) // 255).astype(np.uint8)
    return a8, premul, x0, center_y - half_h


# --------------------------------------------------------------------------- #
# Satır katmanı önbelleği
# --------------------------------------------------------------------------- #
class _LineLayer:
    """Bir satır için önbelleklenmiş alfalar."""

    __slots__ = ("key", "alpha", "premul", "x", "y")

    def __init__(self) -> None:
        self.key: tuple | None = None
        self.alpha = np.zeros((1, 1), np.uint8)
        self.premul = np.zeros((1, 1, 3), np.uint8)
        self.x = 0
        self.y = 0


class TextOverlay:
    """Düzen + daktilo efektini karelere uygular."""

    def __init__(self, spec: TextSpec, width: int, height: int, duration: float):
        self.spec = spec
        self.layout = build_layout(spec, width, height, duration)
        lay = self.layout
        self._layers: dict[int, _LineLayer] = {}
        self._panel_cache = None
        self._ornament_cache = None
        self._scrim_cache = None

        # Metnin arkasında yumuşak okunabilirlik karartması (scrim).
        # Panel kapalıyken de yazı zeminden ayrışsın diye her zaman hazırlanır.
        if spec.scrim and lay.panel_rect:
            scrim_strength = 1.0 if not spec.panel else 0.55
            self._scrim_cache = build_scrim_layer(lay.panel_rect, width, height,
                                                  scrim_strength)
        if lay.panel_rect:
            self._panel_cache = build_panel_layer(
                lay.panel_rect, width, height, spec.panel_strength, lay.accent)
        if lay.ornament_tops:
            span = lay.ornament_tops[0]
            cy = lay.ornament_y[0]
            # Süsleme ölçüsü düzendeki (ölçeklenmiş) başlık boyutundan alınır
            title_px = next((ln.font_size for ln in lay.lines if ln.kind == "title"),
                            spec.title_size)
            self._ornament_cache = build_ornament_layer(span, cy, width, lay.accent, title_px)

        # Başlık/alt başlık statik: bir kez tamamen çizilir, sadece alfa animasyonu uygulanır.
        self._static = [i for i, ln in enumerate(lay.lines) if ln.kind != "body"]

    # -- yardımcılar ---------------------------------------------------------
    @property
    def duration(self) -> float:
        return self.layout.duration

    def _global_fade(self, t: float) -> float:
        fade = self.layout.fade_out
        if fade <= 0:
            return 1.0
        start = max(0.0, self.layout.duration - fade)
        if t <= start:
            return 1.0
        return max(0.0, 1.0 - (t - start) / fade)

    def _line_bbox(self, line: TextLine, font) -> tuple[int, int, int, int]:
        pad_x = max(8, line.font_size // 3)
        top = line.y_top - int(line.font_size * 0.35)
        bottom = line.y_top + line.line_height + int(line.font_size * 0.45)
        if line.anchor[0] == "l":
            x0 = line.x_anchor - pad_x
            x1 = line.x_anchor + int(font.getlength(line.text) or 1) + pad_x
        elif line.anchor[0] == "r":
            x0 = line.x_anchor - int(font.getlength(line.text) or 1) - pad_x
            x1 = line.x_anchor + pad_x
        else:
            w = int(font.getlength(line.text) or 1)
            x0 = line.x_anchor - w // 2 - pad_x
            x1 = line.x_anchor + w // 2 + pad_x + 2
        # Gölge payı (+x, +y)
        x0 -= 2
        x1 += 6
        bottom += 8
        # Çerçeve sınırları
        x0 = max(0, x0)
        top = max(0, top)
        x1 = min(self.layout.width, max(x0 + 4, x1))
        bottom = min(self.layout.height, max(top + 4, bottom))
        return x0, top, x1, bottom

    def _draw_masks(self, line: TextLine, n_chars: int, alpha_first: float,
                    fade: float) -> tuple[np.ndarray, np.ndarray]:
        """Satırın o anki metin ve gölge maskelerini üretir (L, uint8)."""
        font = load_font(self.spec.font_family, line.weight, line.font_size)
        x0, y0, x1, y1 = self._line_bbox(line, font)
        w, h = max(1, x1 - x0), max(1, y1 - y0)
        mask = Image.new("L", (w, h), 0)
        d = ImageDraw.Draw(mask)
        # Çizim koordinatları: satır x/y → bbox içi
        if line.anchor[0] == "l":
            tx = line.x_anchor - x0
        elif line.anchor[0] == "r":
            tx = line.x_anchor - x0
        else:
            tx = line.x_anchor - x0
        ty = line.y_top - y0
        anchor = line.anchor
        text = line.text
        if n_chars > 0:
            d.text((tx, ty), text[:n_chars], font=font, fill=255, anchor=anchor)
        if alpha_first > 0.0 and n_chars < len(text):
            d.text((tx, ty), text[n_chars], font=font, fill=int(round(255 * alpha_first)), anchor=anchor)
        arr = np.asarray(mask)
        if fade >= 0.999:
            alpha = arr
        else:
            alpha = (arr.astype(np.uint16) * int(round(fade * 255)) // 255).astype(np.uint8)
        # Gölge: hafif kaydırılmış, %45 yoğunlukta kopya
        shadow = np.zeros_like(alpha)
        if self.spec.shadow:
            dy, dx = max(2, line.font_size // 22), max(1, line.font_size // 40)
            if dy < h and dx < w:
                shadow[dy:, dx:] = (alpha[:-dy, :-dx].astype(np.uint16) * 46 // 100).astype(np.uint8)
        return alpha, shadow

    def _compose_layer(self, line: TextLine, key: tuple, n_chars: int,
                       alpha_first: float, fade: float) -> _LineLayer:
        alpha, shadow = self._draw_masks(line, n_chars, alpha_first, fade)
        # Toplam alfa ve premultiplied renk: tek geçişli birleştirme
        at = alpha.astype(np.uint16)
        ast = shadow.astype(np.uint16)
        combined = np.minimum(255, at + ast).astype(np.uint8)
        color = np.array(self.layout.color, dtype=np.uint16)
        shadow_color = np.array((6, 5, 4), dtype=np.uint16)
        premul = ((at[..., None] * color + ast[..., None] * shadow_color) // 255).astype(np.uint8)
        font = load_font(self.spec.font_family, line.weight, line.font_size)
        x0, y0, _, _ = self._line_bbox(line, font)
        layer = _LineLayer()
        layer.key = key
        layer.alpha = combined
        layer.premul = premul
        layer.x = x0
        layer.y = y0
        return layer

    @staticmethod
    def _blend(frame: np.ndarray, alpha: np.ndarray, premul: np.ndarray, x: int, y: int) -> None:
        """Katmanı güvenli bindirir.

        ÖNEMLİ: ``x``/``y`` negatifse (panel/satır ekran dışına taştıysa)
        ``frame[y:y1, x:x1]`` boş bir dilim üretir (Python negatif indeksi
        "sondan say" olarak yorumlar) ve ``cv2.multiply`` OpenCV 5'te
        ``arithm.cpp`` assert'i ile çöker. Bu yüzden kırpma ``blend_over``
        içinde yapılır; asla boş ROI ile cv2 çağrılmaz.
        """
        blend_over(frame, alpha, premul, int(x), int(y))

    def _state_for(self, line: TextLine, t: float, fade: float) -> tuple[int, int]:
        """(tam yazılmış karakter sayısı, ilk kısmi karakterin alfa kademesi)."""
        if line.kind != "body":
            return len(line.text), 0
        n_full = 0
        partial = 0
        for i, rt in enumerate(line.char_times):
            e = (t - rt) / max(1e-3, self.spec.char_fade)
            if e >= 1.0:
                n_full = i + 1
            elif e > 0.0:
                partial = int(round(255 * (0.5 - 0.5 * math.cos(math.pi * min(1.0, e))))) // 16
                break
            else:
                break
        return n_full, min(15, partial)

    def composite(self, frame: np.ndarray, t: float) -> None:
        lay = self.layout
        fade = self._global_fade(t)

        # 0) Scrim (yumuşak okunabilirlik karartması) — panelden ÖNCE
        if self._scrim_cache is not None:
            a, p, x, y = self._scrim_cache
            self._blend(frame, a, p, x, y)

        # 1) Panel
        if self._panel_cache is not None:
            a, p, x, y = self._panel_cache
            self._blend(frame, a, p, x, y)

        # 2) Ornamentler — başlıkla **birlikte** belirir (tek başına görünmez)
        if self._ornament_cache is not None:
            reveal = smoothstep((t - 0.25) / 0.8)
            if reveal > 0.0:
                a, p, x, y = self._ornament_cache
                if fade < 0.999:
                    a = (a.astype(np.uint16) * int(round(fade * 255)) // 255).astype(np.uint8)
                if reveal < 0.999:
                    a = (a.astype(np.uint16) * int(round(reveal * 255)) // 255).astype(np.uint8)
                self._blend(frame, a, p, x, y)

        # 3) Satırlar
        cursor_drawn = False
        for idx, line in enumerate(lay.lines):
            if line.kind != "body":
                reveal = smoothstep((t - 0.25) / 0.8)
                if reveal <= 0.0:
                    continue
                key = ("s", idx, int(round(reveal * 255)) // 8)
                if reveal >= 0.999:
                    key = ("s", idx, 255)
                layer = self._layers.get(idx)
                if layer is None or layer.key != key:
                    layer = self._compose_layer(line, key, len(line.text), 0.0, reveal)
                    self._layers[idx] = layer
                if fade < 0.999:
                    self._apply_with_fade(frame, layer, fade)
                else:
                    self._blend(frame, layer.alpha, layer.premul, layer.x, layer.y)
                continue

            n_full, partial_bucket = self._state_for(line, t, fade)
            if n_full == 0 and partial_bucket == 0:
                continue
            partial_alpha = partial_bucket * 16 / 255.0
            fade_bucket = int(round(fade * 255)) // 8 if fade < 0.999 else 63
            key = (n_full, partial_bucket, fade_bucket)
            layer = self._layers.get(idx)
            if layer is None or layer.key != key:
                layer = self._compose_layer(line, key, n_full, partial_alpha,
                                            fade if fade < 0.999 else 1.0)
                self._layers[idx] = layer
            self._blend(frame, layer.alpha, layer.premul, layer.x, layer.y)

            # İmleç: son yazılan karakterin hemen ardında
            if self.spec.cursor and not cursor_drawn and n_full < len(line.text):
                self._draw_cursor(frame, line, n_full, t, fade)
                cursor_drawn = True
            elif self.spec.cursor and not cursor_drawn and idx == self._last_body_index() and n_full >= len(line.text):
                self._draw_cursor(frame, line, len(line.text), t, fade, after_end=True)
                cursor_drawn = True

    def _last_body_index(self) -> int:
        for i in range(len(self.layout.lines) - 1, -1, -1):
            if self.layout.lines[i].kind == "body":
                return i
        return -1

    def _apply_with_fade(self, frame: np.ndarray, layer: _LineLayer, fade: float) -> None:
        a = (layer.alpha.astype(np.uint16) * int(round(fade * 255)) // 255).astype(np.uint8)
        p = (layer.premul.astype(np.uint16) * int(round(fade * 255)) // 255).astype(np.uint8)
        self._blend(frame, a, p, layer.x, layer.y)

    def _draw_cursor(self, frame: np.ndarray, line: TextLine, n_chars: int, t: float,
                     fade: float, after_end: bool = False) -> None:
        font = load_font(self.spec.font_family, line.weight, line.font_size)
        prefix = line.text[:n_chars]
        advance = float(font.getlength(prefix))
        gap = max(2.0, line.font_size * 0.06)
        if line.anchor[0] == "l":
            x = line.x_anchor + advance + gap
        elif line.anchor[0] == "r":
            x = line.x_anchor - float(font.getlength(line.text)) + advance + gap
        else:
            x = line.x_anchor - float(font.getlength(line.text)) / 2 + advance + gap
        # Yanıp sönme (yumuşak)
        blink = 0.45 + 0.55 * (0.5 + 0.5 * math.sin(2 * math.pi * 1.1 * t))
        alpha = int(230 * blink * fade)
        if after_end:
            alpha = int(alpha * 0.75)
        if alpha <= 3:
            return
        cx = int(round(x))
        cy = line.y_top + int(line.font_size * 0.12)
        h = self.layout.cursor_height
        w = max(2, int(line.font_size * 0.055))
        geom = intersect_roi(cx, cy, w, h, frame.shape[1], frame.shape[0])
        if geom is None:
            return
        x0, y0, x1, y1, _sx, _sy = geom
        color = np.array(self.layout.color, dtype=np.uint16)
        roi = frame[y0:y1, x0:x1].astype(np.uint16)
        out = (roi * (255 - alpha) + color * alpha) // 255
        frame[y0:y1, x0:x1] = out.astype(np.uint8)


def render_text_preview(spec: TextSpec, width: int, height: int, duration: float,
                        t: float, size: tuple[int, int] | None = None) -> np.ndarray:
    """Belirli bir anın metin önizlemesi (test/README amaçlı)."""
    overlay = TextOverlay(spec, width, height, duration)
    frame = np.zeros((height, width, 3), np.uint8)
    # okunabilirlik için koyu bir arka plan tonu
    frame[:] = (26, 22, 18)
    overlay.composite(frame, t)
    if size:
        frame = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
    return frame
