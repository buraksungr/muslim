"""Yazı blokları: seçim, taşıma, ölçekleme, mıknatıs ve geri al/yinele.

Neden ayrı modül?
-----------------
Bu, önizleme tuvalinin **etkileşim mantığıdır** ve tamamen Qt'den bağımsızdır.
Böylece tıklama / sürükleme / tutamaç / kılavuz / mıknatıs davranışı başsız
(headless) test edilebilir. Qt tarafı (`ui/preview.py`) yalnızca fare
olaylarını bu sınıfa çevirir ve sonucu çizer.

Koordinat sistemi
-----------------
Her şey **proje koordinatında** (1080×1920) tutulur. Tuval ölçeği, telefon
çerçevesinin boşlukları ve pencere büyüklüğü yalnızca dönüşümde kullanılır
(``Viewport``); böylece hit-test önizleme boyutundan bağımsız doğru çalışır ve
konumlar projeye **birebir** kaydedilir (render aynı sonucu verir).

Blok tipleri
------------
``title`` (başlık), ``subtitle`` (alt başlık), ``body`` (metin). Her blok düzen
hesabından gelen dikdörtgeni taşır; kullanıcı taşıdığında bloğun ``offset``
değeri güncellenir ve projeye normalize (0..1) olarak yazılır.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

#: Mıknatıs eşiği (proje pikseli; 1080 genişlikte ≈ 8 ekran pikseli)
SNAP_PX = 8.0
#: Ok tuşu adımı (proje pikseli) — Shift ile çarpılır
ARROW_STEP = 1.0
ARROW_STEP_SHIFT = 10.0
#: Tutamaç yarıçapı (ekran pikseli)
HANDLE_RADIUS = 5.0
#: Tutamaç yakalama toleransı (ekran pikseli)
HANDLE_GRAB = 11.0
#: Bir blok en az bu kadar büyük kalmalı (proje pikseli)
MIN_BLOCK_PX = 24.0
#: Kılavuz renkleri (Apple/Keynote tarzı ince turuncu-sarı)
GUIDE_COLOR = (255, 176, 46)
GUIDE_ALPHA = 235

BLOCK_KINDS = ("title", "subtitle", "body")
BLOCK_LABELS = {"title": "Başlık", "subtitle": "Alt başlık", "body": "Metin"}


# --------------------------------------------------------------------------- #
# Dönüşüm: proje → ekran
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Viewport:
    """Proje (1080×1920) ↔ tuval dönüşümü.

    ``x``, ``y``, ``w``, ``h``: tuval üzerindeki video dikdörtgeni (ekran px).
    """

    x: float
    y: float
    w: float
    h: float
    project_width: int = 1080
    project_height: int = 1920

    @property
    def scale_x(self) -> float:
        return self.w / max(1, self.project_width)

    @property
    def scale_y(self) -> float:
        return self.h / max(1, self.project_height)

    @property
    def scale(self) -> float:
        """Ölçek (dikey ve yatay aynı; 9:16 oranı korunur)."""
        return min(self.scale_x, self.scale_y)

    def to_screen(self, x: float, y: float) -> tuple[float, float]:
        return (self.x + x * self.scale_x, self.y + y * self.scale_y)

    def to_project(self, sx: float, sy: float) -> tuple[float, float]:
        return ((sx - self.x) / max(1e-6, self.scale_x),
                (sy - self.y) / max(1e-6, self.scale_y))

    def rect_to_screen(self, rect: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        x, y, w, h = rect
        sx, sy = self.to_screen(x, y)
        return (sx, sy, w * self.scale_x, h * self.scale_y)

    def rect_to_project(self, rect: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        x, y, w, h = rect
        px, py = self.to_project(x, y)
        return (px, py, w / max(1e-6, self.scale_x), h / max(1e-6, self.scale_y))


# --------------------------------------------------------------------------- #
# Blok
# --------------------------------------------------------------------------- #
@dataclass
class TextBlock:
    """Düzen içindeki tek bir yazı bloğu (başlık / alt başlık / metin)."""

    kind: str
    rect: tuple[float, float, float, float]      # proje koordinatı (x, y, w, h)
    lines: list[str] = field(default_factory=list)
    font_size: int = 56
    #: Kullanıcı bu bloğu sürüklediyse merkez ofseti (proje px); None = düzen
    offset: tuple[float, float] | None = None
    #: Ölçekleme (kullanıcı köşe tutamacıyla değiştirdiyse)
    scale: float = 1.0

    @property
    def label(self) -> str:
        return BLOCK_LABELS.get(self.kind, self.kind)

    @property
    def center(self) -> tuple[float, float]:
        x, y, w, h = self.rect
        return (x + w / 2, y + h / 2)

    def contains(self, x: float, y: float, pad: float = 0.0) -> bool:
        bx, by, bw, bh = self.rect
        return (bx - pad <= x <= bx + bw + pad) and (by - pad <= y <= by + bh + pad)

    def corners(self) -> list[tuple[float, float]]:
        """Dört köşe: sol-üst, sağ-üst, sağ-alt, sol-alt (proje koordinatı)."""
        x, y, w, h = self.rect
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


# --------------------------------------------------------------------------- #
# Kılavuzlar
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Guide:
    """Taşıma sırasında gösterilecek ince kılavuz çizgisi."""

    axis: str        # "v" (dikey çizgi) | "h" (yatay çizgi)
    pos: float       # proje koordinatı
    kind: str        # "center" | "margin" | "block"

    @property
    def is_snap(self) -> bool:
        return self.kind in {"center", "margin"}


def project_guides(project_w: int = 1080, project_h: int = 1920,
                   blocks: list[TextBlock] | None = None,
                   exclude: str | None = None) -> tuple[list[float], list[float]]:
    """Mıknatıs hedefleri: (dikey x'ler, yatay y'ler) — proje koordinatı.

    - **Merkez** (yatay + dikey ortalama)
    - **Kenar boşluğu** (güvenli alan) çizgileri
    - **Blok hizaları**: diğer blokların kenar ve merkezleri (8 px eşik)
    """
    xs = [project_w / 2.0, project_w * 0.06, project_w * 0.94]
    ys = [project_h / 2.0, project_h * 0.05, project_h * 0.95]
    for block in blocks or []:
        if block.kind == exclude:
            continue
        bx, by, bw, bh = block.rect
        xs.extend([bx, bx + bw / 2, bx + bw])
        ys.extend([by, by + bh / 2, by + bh])
    return (sorted(set(round(v, 3) for v in xs)),
            sorted(set(round(v, 3) for v in ys)))


def _edge_or_center_snap(center: float, half: float, targets: list[float],
                         threshold: float) -> tuple[float, float | None]:
    """Merkez ya da iki kenardan hangisi hedefe en yakınsa onu mıknatısla.

    Dönüş: ``(merkeze uygulanacak düzeltme, eşleşen hedef | None)``.
    """
    best_delta = 0.0
    best_target: float | None = None
    best_distance = threshold + 1.0
    for target in targets:
        for edge in (center, center - half, center + half):
            distance = abs(target - edge)
            if distance <= threshold and distance < best_distance:
                best_distance = distance
                best_target = target
                best_delta = target - edge
    return (best_delta, best_target)


def snap_value(value: float, targets: list[float], threshold: float) -> tuple[float, float | None]:
    """``value`` değerini en yakın hedefe mıknatısla; (yeni değer, hedef|None)."""
    best: float | None = None
    best_d = float("inf")
    for target in targets:
        d = abs(value - target)
        if d <= threshold and d < best_d:
            best, best_d = target, d
    return ((best, best) if best is not None else (value, None))


# --------------------------------------------------------------------------- #
# Düzenleyici (etkileşim durumu)
# --------------------------------------------------------------------------- #
class BlocksController:
    """Seçim + sürükleme + ölçekleme + geri al/yinele (saf mantık).

    Kullanım (Qt tarafı)::

        ctl = BlocksController(blocks)
        ctl.press(project_x, project_y, viewport=vp)   # tıklama
        ctl.move(project_x, project_y)                  # sürükleme
        ctl.release()                                   # bırakma
    """

    def __init__(self, blocks: list[TextBlock] | None = None,
                 project_width: int = 1080, project_height: int = 1920):
        self.blocks: list[TextBlock] = list(blocks or [])
        self.project_width = int(project_width)
        self.project_height = int(project_height)
        self.selected: str | None = None
        self.guides: list[Guide] = []
        #: Sürükleme/ölçekleme sırasında True — tuval ``update()`` çağırır
        self.dragging = False
        self._mode: str | None = None          # "move" | "scale"
        self._grab: tuple[float, float] = (0.0, 0.0)
        self._origin: tuple[float, float, float, float] | None = None
        self._handle: int | None = None        # 0..3 (köşe)
        self._undo: list[list[TextBlock]] = []
        self._redo: list[list[TextBlock]] = []
        self._snapshot_taken = False

    # ------------------------------------------------------------------ blok
    def block(self, kind: str) -> TextBlock | None:
        return next((b for b in self.blocks if b.kind == kind), None)

    @property
    def selected_block(self) -> TextBlock | None:
        return self.block(self.selected) if self.selected else None

    def set_blocks(self, blocks: list[TextBlock], *, keep_selection: bool = True) -> None:
        self.blocks = list(blocks)
        if not keep_selection or self.selected not in {b.kind for b in self.blocks}:
            self.selected = None
        self._undo.clear()
        self._redo.clear()

    def select(self, kind: str | None) -> bool:
        if kind is not None and kind not in {b.kind for b in self.blocks}:
            return False
        self.selected = kind
        self.guides = []
        return True

    def clear_selection(self) -> None:
        self.selected = None
        self.guides = []
        self.dragging = False
        self._mode = None

    # -------------------------------------------------------------- hit-test
    def hit(self, x: float, y: float, *, viewport: Viewport | None = None) -> str | None:
        """Proje koordinatındaki noktada hangi blok var? (üstte olan kazanır)"""
        grab = self._grab_px(viewport)
        for block in reversed(self.blocks):
            if block.contains(x, y, pad=grab * 0.5):
                return block.kind
        return None

    def hit_handle(self, x: float, y: float, *,
                   viewport: Viewport | None = None) -> int | None:
        """Seçili bloğun köşe tutamacına isabet (0..3) veya None."""
        block = self.selected_block
        if block is None:
            return None
        tol = self._grab_px(viewport)
        for index, (cx, cy) in enumerate(block.corners()):
            if abs(x - cx) <= tol and abs(y - cy) <= tol:
                return index
        return None

    def _grab_px(self, viewport: Viewport | None) -> float:
        """Ekran pikseli toleransını proje koordinatına çevir."""
        scale = viewport.scale if viewport and viewport.scale > 1e-6 else 1.0
        return HANDLE_GRAB / scale

    # ------------------------------------------------------------ etkileşim
    def press(self, x: float, y: float, *, viewport: Viewport | None = None) -> str | None:
        """Basış: tutamaç → ölçekleme, blok → sürükleme, boşluk → seçimi bırak."""
        handle = self.hit_handle(x, y, viewport=viewport)
        if handle is not None and self.selected_block is not None:
            self._mode = "scale"
            self._handle = handle
            self._origin = self.selected_block.rect
            self._grab = (x, y)
            self.dragging = True
            self._snapshot()
            return self.selected
        kind = self.hit(x, y, viewport=viewport)
        if kind is None:
            self.clear_selection()
            return None
        self.selected = kind
        block = self.block(kind) or self.blocks[0]
        bx, by, bw, bh = block.rect
        self._mode = "move"
        self._grab = (x - (bx + bw / 2), y - (by + bh / 2))
        self._origin = block.rect
        self.dragging = True
        self._snapshot()
        return kind

    def move(self, x: float, y: float) -> bool:
        """Sürükleme: bloğu taşı (mıknatıslı) veya tutamaçla ölçekle."""
        block = self.selected_block
        if block is None or self._mode is None:
            return False
        if self._mode == "move":
            return self._move_to(x - self._grab[0], y - self._grab[1])
        if self._mode == "scale":
            return self._scale_to(x, y)
        return False

    def release(self) -> bool:
        """Bırakma: kılavuzlar kaybolur. Değişiklik olduysa True."""
        changed = self.dragging
        self.dragging = False
        self._mode = None
        self._handle = None
        self._origin = None
        self._snapshot_taken = False
        self.guides = []
        return changed

    # --------------------------------------------------------------- taşıma
    def _move_to(self, center_x: float, center_y: float) -> bool:
        block = self.selected_block
        if block is None:
            return False
        _bx, _by, bw, bh = block.rect
        # Ekran pikseli eşiğini proje pikseline çevirmeden karşılaştırıyoruz:
        # SNAP_PX zaten proje ölçeğinde tanımlı (1080 genişlikte ≈ 8 ekran px).
        xs, ys = project_guides(self.project_width, self.project_height,
                                self.blocks, exclude=block.kind)
        # Kenar VEYA merkez mıknatıslanabilir (Keynote gibi): blok, başka bir
        # bloğun kenarına/markazına ya da tuval merkezine hizalanır.
        offset_x, target_x = _edge_or_center_snap(center_x, bw / 2, xs, SNAP_PX)
        offset_y, target_y = _edge_or_center_snap(center_y, bh / 2, ys, SNAP_PX)

        guides: list[Guide] = []
        if target_x is not None:
            kind = "center" if abs(target_x - self.project_width / 2) < 0.5 else "margin"
            guides.append(Guide("v", target_x, kind))
        if target_y is not None:
            kind = "center" if abs(target_y - self.project_height / 2) < 0.5 else "margin"
            guides.append(Guide("h", target_y, kind))

        new_x = center_x + offset_x - bw / 2
        new_y = center_y + offset_y - bh / 2
        # Tuval içinde kal
        new_x = max(0.0, min(self.project_width - bw, new_x))
        new_y = max(0.0, min(self.project_height - bh, new_y))
        block.rect = (new_x, new_y, bw, bh)
        block.offset = (block.rect[0] + bw / 2, block.rect[1] + bh / 2)
        self.guides = guides
        return True

    # ------------------------------------------------------------ ölçekleme
    def _scale_to(self, x: float, y: float) -> bool:
        """Köşe tutamacıyla ölçekle; yazı boyutu orantılı değişir."""
        block = self.selected_block
        if block is None or self._origin is None or self._handle is None:
            return False
        ox, oy, ow, oh = self._origin
        # Sabit köşe: sürüklenen köşenin çaprazı
        anchor_x = ox + ow if self._handle in (0, 3) else ox
        anchor_y = oy + oh if self._handle in (0, 1) else oy
        width = abs(x - anchor_x)
        height = abs(y - anchor_y)
        scale = max(MIN_BLOCK_PX / max(1.0, ow), width / max(1.0, ow))
        # Oranı koru: yükseklik de aynı oranda büyüsün
        if height / max(1.0, oh) > scale:
            scale = height / max(1.0, oh)
        new_w, new_h = ow * scale, oh * scale
        new_x = anchor_x - new_w if self._handle in (0, 3) else anchor_x
        new_y = anchor_y - new_h if self._handle in (0, 1) else anchor_y
        new_x = max(0.0, min(self.project_width - new_w, new_x))
        new_y = max(0.0, min(self.project_height - new_h, new_y))
        block.rect = (new_x, new_y, new_w, new_h)
        block.scale = scale
        block.offset = (new_x + new_w / 2, new_y + new_h / 2)
        return True

    def scale_by(self, factor: float) -> bool:
        """Klavye/kenar çubuğu ile oransal büyütme (merkez sabit)."""
        block = self.selected_block
        if block is None:
            return False
        bx, by, bw, bh = block.rect
        cx, cy = bx + bw / 2, by + bh / 2
        new_w = max(MIN_BLOCK_PX, bw * factor)
        new_h = max(MIN_BLOCK_PX, bh * factor)
        ratio = new_w / max(1.0, bw)
        block.rect = (cx - new_w / 2, cy - new_h / 2, new_w, new_h)
        block.scale = block.scale * ratio
        block.offset = (cx, cy)
        return True

    # ------------------------------------------------------------- klavye
    def nudge(self, dx: float, dy: float, *, shift: bool = False) -> bool:
        block = self.selected_block
        if block is None:
            return False
        step_x = dx * (ARROW_STEP_SHIFT if shift else ARROW_STEP)
        step_y = dy * (ARROW_STEP_SHIFT if shift else ARROW_STEP)
        bx, by, bw, bh = block.rect
        block.rect = (max(0.0, min(self.project_width - bw, bx + step_x)),
                      max(0.0, min(self.project_height - bh, by + step_y)), bw, bh)
        block.offset = (block.rect[0] + bw / 2, block.rect[1] + bh / 2)
        return True

    # ------------------------------------------------------- geri al/yinele
    def _snapshot(self) -> None:
        if self._snapshot_taken:
            return
        self._undo.append([replace(b) for b in self.blocks])
        if len(self._undo) > 100:
            self._undo.pop(0)
        self._redo.clear()
        self._snapshot_taken = True

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append([replace(b) for b in self.blocks])
        self.blocks = self._undo.pop()
        self.guides = []
        self._mode = None
        self.dragging = False
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append([replace(b) for b in self.blocks])
        self.blocks = self._redo.pop()
        self.guides = []
        return True

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    # ------------------------------------------------------- projeye yazma
    def normalized_offset(self, kind: str) -> tuple[float, float] | None:
        """Bloğun merkezini proje normalize (0..1) değerine çevir."""
        block = self.block(kind)
        if block is None:
            return None
        cx, cy = block.center
        return (cx / max(1, self.project_width), cy / max(1, self.project_height))


# --------------------------------------------------------------------------- #
# Düzenden bloklara
# --------------------------------------------------------------------------- #
def blocks_from_layout(layout, *, height: int | None = None) -> list[TextBlock]:
    """``core.text.Layout`` → ``TextBlock`` listesi (başlık/alt başlık/metin).

    Panelli düzen için panel dikdörtgeni kullanılır; panelsiz düzende satırlar
    kendi tiplerine göre gruplanır. Kullanıcının kaydettiği ofset varsa korunur.
    """
    blocks: list[TextBlock] = []
    if layout is None:
        return blocks
    panel = getattr(layout, "panel_rect", None)
    by_kind: dict[str, list] = {}
    for line in getattr(layout, "lines", []):
        by_kind.setdefault(line.kind, []).append(line)
    if panel and len(by_kind) > 1:
        # Panel içinde: her tip kendi satırlarının dikey aralığını alır
        px, py, pw, ph = panel
        for kind in BLOCK_KINDS:
            lines = by_kind.get(kind)
            if not lines:
                continue
            top = min(line.y_top for line in lines)
            bottom = max(line.y_top + line.line_height for line in lines)
            rect = (px, top, pw, max(MIN_BLOCK_PX, bottom - top))
            blocks.append(TextBlock(kind=kind, rect=rect,
                                    lines=[line.text for line in lines],
                                    font_size=int(lines[0].font_size)))
        return blocks
    for kind in BLOCK_KINDS:
        lines = by_kind.get(kind)
        if not lines:
            continue
        top = min(line.y_top for line in lines)
        bottom = max(line.y_top + line.line_height for line in lines)
        left = min(line.x_anchor for line in lines)
        right = max(line.x_anchor for line in lines)
        width = max(MIN_BLOCK_PX, right - left)
        rect = (left, top, width, max(MIN_BLOCK_PX, bottom - top))
        blocks.append(TextBlock(kind=kind, rect=rect,
                                lines=[line.text for line in lines],
                                font_size=int(lines[0].font_size)))
    return blocks


def describe_snap(block: TextBlock, project_width: int = 1080) -> str:
    """Kenar çubuğu göstergesi için kısa konum metni."""
    cx, cy = block.center
    return f"%{cx / project_width * 100:.0f} · %{cy / max(1, project_width) * 100:.0f}"


__all__ = [
    "ARROW_STEP", "ARROW_STEP_SHIFT", "BLOCK_KINDS", "BLOCK_LABELS", "BlocksController",
    "GUIDE_ALPHA", "GUIDE_COLOR", "Guide", "HANDLE_GRAB", "HANDLE_RADIUS",
    "MIN_BLOCK_PX", "SNAP_PX", "TextBlock", "Viewport", "blocks_from_layout",
    "describe_snap", "project_guides", "snap_value",
]
