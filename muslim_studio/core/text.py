"""Metin katmanı: düzen (layout), süslemeler ve **akıcı maske** açığa çıkarma.

v1.2.1 — kullanıcı isteği:
  * İmleç (``|``) ve harf harf daktilo efekti **tamamen kaldırıldı**.
  * Varsayılan **Akıcı**: her satır soldan sağa yumuşak (gradyan) kenarlı bir
    maske ile açılır; hafif yukarı kayma + kararma eşlik eder; **yarım harf
    görünmez** (maske kenarı glifleri yumuşakça keser, opaklık kademesi yok).
  * Seçenek **Kelime kelime**: her kelime 250 ms'de belirir.

Tasarım:
  * Düzen bir kez hesaplanır; satırların alfaları önbelleğe alınır.
  * Karede satır başına tek ``out = dst*(1-a) + premul`` birleştirmesi yapılır.

Zamanlama :mod:`core.text_timing` üretir (anlatım varsa konuşma segmentlerine
hizalı; yoksa videonun ~%70'inde akar). Önizleme ve render **aynı** zamanlamayı
kullanır.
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
from .text_timing import MASK_EDGE_RATIO, drift_offset, word_alpha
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
    #: Satırın açılmaya başladığı an (maske soldan girer)
    reveal_start: float = 0.0
    #: Maskenin sağ kenarı satırı tamamen geçtiği an (satır tamamen görünür)
    reveal_end: float = 0.0
    #: Kelime kelime modu için kelime zamanları (``[(başlangıç, bitiş), …]``)
    word_times: list[tuple[float, float]] = field(default_factory=list)
    #: Kelime sınırları: ``[(x0, x1), …]`` (maske/kelime çizimi için)
    word_spans: list[tuple[int, int]] = field(default_factory=list)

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
    reveal_mode: str = "flow"      # flow | word
    body_font_size: int = 56
    #: Gövde metni panele sığmadı ve "…" ile kısaltıldı (kullanıcı uyarılır)
    body_overflow: bool = False


# --------------------------------------------------------------------------- #
# Zamanlama (core.text_timing ile aynı kurallar; saf, Qt'siz test edilebilir)
# --------------------------------------------------------------------------- #
def _build_line_timing(spec: TextSpec, flat: list[str], duration: float,
                       layout_lines: list[str] | None = None,
                       narration_path: str = "") -> list[tuple]:
    """Satır başına ``(reveal_start, reveal_end, word_times, word_spans)``.

    Anlatım varsa konuşma segmentlerine hizalanır; yoksa metin videonun
    ``body_start_ratio`` … ``done_ratio`` aralığında (≈ %70) akar.
    """
    from .text_timing import build_timing

    timing = build_timing(spec, duration, narration_path=narration_path,
                          lines=list(flat))
    font = load_font(spec.font_family, spec.font_weight,
                     max(20, getattr(spec, "body_size", 56)))
    result: list[tuple] = []
    # Satırlar **sırayla** eşlenir (aynı metin birden çok satırda olabilir)
    by_text: dict[str, list] = {}
    for row in timing.lines:
        by_text.setdefault(row.text, []).append(row)
    seen = {key: 0 for key in by_text}
    for line in flat:
        bucket = by_text.get(line) or []
        index = seen.get(line, 0)
        match = bucket[index] if index < len(bucket) else None
        if match is not None:
            seen[line] = index + 1
        if match is None:
            fallback_start = duration * float(getattr(spec, "body_start_ratio", 0.06))
            result.append((fallback_start, fallback_start + 0.5, [], []))
            continue
        words = match.words
        word_times = [(w.start, w.end) for w in words]
        # Kelime sınırları: metin içi konumlardan hesaplanır (piksel değil karakter)
        spans: list[tuple[int, int]] = []
        cursor = 0
        for token in line.split(" "):
            if not token:
                continue
            start_index = line.find(token, cursor)
            if start_index < 0:
                start_index = cursor
            spans.append((start_index, start_index + len(token)))
            cursor = start_index + len(token)
        result.append((match.start, max(match.end, match.start + 0.05),
                       word_times, spans))
    _ = font
    return result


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

    # --- Zamanlama (v1.2.1: maske / kelime; imleç ve daktilo yok) ---
    timing = _build_line_timing(spec, flat, duration)
    body_lines: list[TextLine] = []
    for row, text in enumerate(flat):
        line_timing = timing[row] if row < len(timing) else (0.0, 0.5, [], [])
        reveal_start, reveal_end, word_times, word_spans = line_timing
        body_lines.append(
            TextLine(text, "body", body_size, spec.font_weight,
                     body_start_y + row * line_h, content_x, anchor, line_h,
                     reveal_start=reveal_start, reveal_end=reveal_end,
                     word_times=word_times, word_spans=word_spans))
    lines.extend(body_lines)

    return Layout(
        width=width, height=height, lines=lines,
        panel_rect=(panel_x, panel_y, panel_w, panel_h) if spec.panel else None,
        ornament_tops=ornament_spans, ornament_y=ornament_centers,
        color=color, accent=accent, duration=duration, fade_out=spec.fade_out,
        reveal_mode=getattr(spec, "reveal_mode", "flow"),
        body_font_size=body_size, body_overflow=body_overflow,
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

    def _glyph_masks(self, line: TextLine) -> tuple[np.ndarray, np.ndarray]:
        """Satırın tamamı için glif maskesi + gölge (bir kez üretilip önbelleğe alınır)."""
        font = load_font(self.spec.font_family, line.weight, line.font_size)
        x0, y0, x1, y1 = self._line_bbox(line, font)
        w, h = max(1, x1 - x0), max(1, y1 - y0)
        mask = Image.new("L", (w, h), 0)
        draw = ImageDraw.Draw(mask)
        tx = line.x_anchor - x0
        ty = line.y_top - y0
        draw.text((tx, ty), line.text, font=font, fill=255, anchor=line.anchor)
        alpha = np.asarray(mask).copy()
        shadow = np.zeros_like(alpha)
        if self.spec.shadow:
            dy, dx = max(2, line.font_size // 22), max(1, line.font_size // 40)
            if dy < h and dx < w:
                shadow[dy:, dx:] = (alpha[:-dy, :-dx].astype(np.uint16) * 46 // 100
                                    ).astype(np.uint8)
        return alpha, shadow

    def _reveal_map(self, line: TextLine, t: float) -> np.ndarray | None:
        """Satırın o anki görünürlük haritası (0..255, maske/kelime).

        * Akıcı (``flow``): soldan sağa yumuşak gradyanlı maske; yarım harf yok.
        * Kelime kelime (``word``): her kelime kendi 250 ms'lik geçişiyle belirir.

        Hiç görünür değilse ``None``.
        """
        font = load_font(self.spec.font_family, line.weight, line.font_size)
        x0, _y0, x1, _y1 = self._line_bbox(line, font)
        w = max(1, x1 - x0)
        mode = getattr(self.layout, "reveal_mode", "flow")
        length = max(1, int(font.getlength(line.text) or 1))

        if mode == "word" and line.word_times:
            alphas = [word_alpha(t, start, end) for start, end in line.word_times]
            if max(alphas, default=0.0) <= 0.0:
                return None
            ramp = np.zeros(w, np.float32)
            ramp[:] = 0.0
            for (cx0, cx1), value in zip(line.word_spans, alphas):
                if value <= 0.0:
                    continue
                left = int(font.getlength(line.text[:cx0]))
                right = int(font.getlength(line.text[:cx1]))
                if right <= left:
                    right = left + 1
                # Yumuşak kelime kenarı (kalem dokunuşu gibi)
                edge = max(2, int(line.font_size * 0.12))
                ramp[left:right] = np.maximum(ramp[left:right], value)
                if left - edge >= 0:
                    ramp[left - edge:left] = np.maximum(
                        ramp[left - edge:left], value * np.linspace(0.0, 1.0, edge))
                if right + edge <= w:
                    ramp[right:right + edge] = np.maximum(
                        ramp[right:right + edge], value * np.linspace(1.0, 0.0, edge))
            map_ = (np.clip(ramp, 0.0, 1.0) * 255).astype(np.uint8)
        else:
            if t <= line.reveal_start:
                return None
            span = max(1e-3, line.reveal_end - line.reveal_start)
            progress = smoothstep((t - line.reveal_start) / span)
            if progress >= 1.0:
                return None if False else np.full(w, 255, np.uint8)
            # Yumuşak kenar: metin genişliğinin ~%18'i + font payı
            edge = max(6.0, line.font_size * MASK_EDGE_RATIO, length * 0.10)
            # Kenar, satırı tamamen geçer: x = progress*(length+edge) - edge/2
            head = progress * (length + edge)
            x = np.arange(w, dtype=np.float32)
            linear = np.clip((head - x) / edge, 0.0, 1.0)
            # smoothstep (vektör): yumuşak, düz kenar yerine gradyan kenar
            eased = linear * linear * (3.0 - 2.0 * linear)
            map_ = (eased * 255).astype(np.uint8)
        # Tam görünürse haritaya gerek yok
        if map_.min(initial=255) >= 255:
            return None
        return map_

    def _compose_layer(self, line: TextLine, key: tuple) -> _LineLayer:
        """Satır katmanını (önbelleklenmiş glif + maske) üretir."""
        full_alpha, shadow = self._line_glyphs(line)
        reveal = getattr(self, "_reveal_cache", {}).get(id(line), None)
        alpha = full_alpha
        if reveal is not None:
            alpha = (full_alpha.astype(np.uint16) * reveal.astype(np.uint16)[None, :]
                     // 255).astype(np.uint8)
            shadow = (shadow.astype(np.uint16) * reveal.astype(np.uint16)[None, :]
                      // 255).astype(np.uint8)
        # Toplam alfa ve premultiplied renk: tek geçişli birleştirme
        at = alpha.astype(np.uint16)
        ast = shadow.astype(np.uint16)
        combined = np.minimum(255, at + ast).astype(np.uint8)
        color = np.array(self.layout.color, dtype=np.uint16)
        shadow_color = np.array((6, 5, 4), dtype=np.uint16)
        premul = ((at[..., None] * color + ast[..., None] * shadow_color) // 255
                  ).astype(np.uint8)
        font = load_font(self.spec.font_family, line.weight, line.font_size)
        x0, y0, _, _ = self._line_bbox(line, font)
        layer = _LineLayer()
        layer.key = key
        layer.alpha = combined
        layer.premul = premul
        layer.x = x0
        layer.y = y0
        return layer

    def _line_glyphs(self, line: TextLine) -> tuple[np.ndarray, np.ndarray]:
        """Tam satır glif maskesi (önbellekli)."""
        cache = getattr(self, "_glyph_cache", None)
        if cache is None:
            cache = self._glyph_cache = {}
        key = id(line)
        if key not in cache:
            cache[key] = self._glyph_masks(line)
        return cache[key]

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
        for idx, line in enumerate(lay.lines):
            if line.kind != "body":
                reveal = smoothstep((t - 0.25) / 0.8)
                if reveal <= 0.0:
                    continue
                key = ("s", idx, min(31, int(round(reveal * 31))))
                layer = self._layers.get(idx)
                if layer is None or layer.key != key:
                    self._reveal_cache = {}
                    layer = self._compose_layer(line, key)
                    # Statik satırlarda alfa animasyonu katmana uygulanır
                    if reveal < 0.999:
                        layer.alpha = (layer.alpha.astype(np.uint16)
                                       * int(round(reveal * 255)) // 255).astype(np.uint8)
                        layer.premul = (layer.premul.astype(np.uint16)
                                        * int(round(reveal * 255)) // 255).astype(np.uint8)
                    self._layers[idx] = layer
                if fade < 0.999:
                    self._apply_with_fade(frame, layer, fade)
                else:
                    self._blend(frame, layer.alpha, layer.premul, layer.x, layer.y)
                continue

            # --- Gövde: akıcı maske veya kelime kelime ---
            reveal = self._reveal_map(line, t)
            if reveal is None and t < line.reveal_start:
                continue
            # Hafif yukarı kayma: satır belirirken 6 px aşağıdan gelir
            drift = drift_offset(t, line.reveal_start, line.reveal_end, pixels=6.0)
            state_key = int(round(t * 12))            # 1/12 sn kare anahtarı
            key = ("b", idx, state_key, int(round(fade * 63)))
            self._reveal_cache = {id(line): reveal}
            layer = self._compose_layer(line, key)
            if fade < 0.999:
                self._apply_with_fade(frame, layer, fade, dy=int(round(drift)))
            else:
                self._blend(frame, layer.alpha, layer.premul, layer.x,
                            layer.y + int(round(drift)))

    def _last_body_index(self) -> int:
        for i in range(len(self.layout.lines) - 1, -1, -1):
            if self.layout.lines[i].kind == "body":
                return i
        return -1

    def _apply_with_fade(self, frame: np.ndarray, layer: _LineLayer, fade: float,
                         dy: int = 0) -> None:
        a = (layer.alpha.astype(np.uint16) * int(round(fade * 255)) // 255).astype(np.uint8)
        p = (layer.premul.astype(np.uint16) * int(round(fade * 255)) // 255).astype(np.uint8)
        self._blend(frame, a, p, layer.x, layer.y + int(dy))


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
