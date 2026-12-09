"""Önizleme: büyük, ortada, yuvarlak köşeli **telefon çerçevesi** (yalnızca 9:16).

v1.1.0 değişiklikleri:

* Yalnızca 1080×1920 dikey. Yatay ekran / siyah yan boşluk yok — çerçeve
  pencerenin yüksekliğini dolduracak şekilde büyür (pencereyle ölçeklenir).
* **Fener noktaları kullanıcı tarafından işaretlenmez** (arka plandan otomatik
  bulunur). Tıklayarak nokta ekleme kaldırıldı; "Noktaları göster" yalnızca
  Gelişmiş altında hata ayıklama seçeneği.
* **Yazı bloğu fare ile sürüklenebilir**: merkeze yaklaşınca (~8 px) ince
  kılavuz çizgileri belirir ve mıknatıs gibi yapışır (yatay + dikey merkez ve
  kenar boşlukları). Konum projeye normalize (0..1) olarak kaydedilir; render
  aynı değeri kullandığı için çıktı birebir aynıdır.
* İsteğe bağlı **güvenli alan** göstergesi (YouTube Shorts: altta ve sağda
  arayüz bindirmeleri).
"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QImage, QPainter, QPainterPath, QPen,
                           QPixmap, QRadialGradient)
from PySide6.QtWidgets import QSizePolicy, QWidget

ASPECT = 1080 / 1920
SNAP_PX = 8.0           # mıknatıs eşiği (ekran pikseli)
FRAME_RADIUS = 26


class VideoPreview(QWidget):
    """9:16 telefon çerçevesi; yazı bloğu sürüklenebilir."""

    #: (offset_x, offset_y) normalize 0..1 — yazı bloğu merkezi
    text_moved = Signal(float, float)
    #: Sürükleme başladı/bitti (autosave ve önizleme tazeleme için)
    drag_started = Signal()
    drag_finished = Signal()
    #: Blok seçimi değişti (kind veya "")
    block_selected = Signal(str)
    #: Bir blok taşındı/ölçeklendi: kind, (x, y, w, h) **proje** (1080×1920) px
    block_changed = Signal(str, object)
    #: Satır içi düzenleme bitti: kind, yeni metin
    text_edited = Signal(str, str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMinimumSize(220, 380)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self._pixmap: QPixmap | None = None
        self._placeholder = "Önizleme hazırlanıyor…"
        self._glow_points: list[list[float]] = []
        self._show_points = False
        self._show_safe_area = False
        # yazı bloğu (normalize panel dikdörtgeni) + sürükleme durumu
        self._panel: tuple[float, float, float, float] | None = None
        self._drag_offset: QPointF | None = None
        self._dragging = False
        self._guides: tuple[bool, bool] = (False, False)   # (dikey, yatay) kılavuz
        self._ready = False                # metin sürüklenebilir mi (kare var mı)
        # --- blok düzenleme (core.text_blocks) ---
        self.blocks = None                 # BlocksController | None
        self.editable = True               # blok düzenleme açık mı
        self._handle_size = 9.0            # tutamaç yarıçapı (ekran px)
        self._press_rect = None            # basış anındaki blok dikdörtgeni
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolTip("Yazı bloğuna tıklayıp sürükleyin · köşe tutamaçlarıyla "
                        "boyutlandırın · ok tuşları 1 px (Shift 10 px) · "
                        "çift tık satır içi düzenleme")

    # ------------------------------------------------------------------ API
    def set_frame(self, frame: np.ndarray | None) -> None:
        if frame is None:
            self._pixmap = None
            self.update()
            return
        arr = np.ascontiguousarray(frame)
        if arr.ndim == 2:
            arr = np.repeat(arr[..., None], 3, axis=2)
        h, w, _ = arr.shape
        img = QImage(arr.data, w, h, 3 * w, QImage.Format_RGB888).copy()
        self._pixmap = QPixmap.fromImage(img)
        self.update()

    def set_pixmap(self, pixmap: QPixmap | None) -> None:
        self._pixmap = pixmap
        self.update()

    def set_glow_points(self, points: list) -> None:
        self._glow_points = [[float(p[0]), float(p[1])] for p in (points or [])]
        self.update()

    def glow_points(self) -> list[list[float]]:
        return [list(p) for p in self._glow_points]

    def set_show_points(self, visible: bool) -> None:
        """Hata ayıklama: otomatik bulunan noktaları işaretle."""
        self._show_points = bool(visible)
        self.update()

    def set_show_safe_area(self, visible: bool) -> None:
        self._show_safe_area = bool(visible)
        self.update()

    def set_panel(self, rect_norm: tuple[float, float, float, float] | None) -> None:
        """Yazı panelinin normalize dikdörtgeni (x, y, w, h)."""
        self._panel = tuple(float(v) for v in rect_norm) if rect_norm else None
        self._ready = True
        self.update()

    def set_placeholder(self, text: str) -> None:
        self._placeholder = text
        self.update()

    def clear_text_drag(self) -> None:
        self._drag_offset = None
        self._dragging = False
        self._guides = (False, False)
        self.update()

    # ------------------------------------------------------- blok düzenleme
    def set_blocks(self, controller) -> None:
        """Blok denetleyicisini bağla (``core.text_blocks.BlocksController``)."""
        self.blocks = controller
        self._ready = controller is not None
        self.update()

    def viewport(self):
        """Tuval ↔ proje (1080×1920) dönüşümü."""
        from ..core.text_blocks import Viewport

        vr = self.video_rect()
        return Viewport(vr.x(), vr.y(), vr.width(), vr.height())

    def selected_block(self) -> str:
        return self.blocks.selected if self.blocks is not None else ""

    def screen_rect_of(self, kind: str) -> QRectF | None:
        """Bloğun tuval üzerindeki dikdörtgeni (çizim ve testler için)."""
        if self.blocks is None:
            return None
        block = self.blocks.block(kind)
        if block is None:
            return None
        vp = self.viewport()
        x, y, w, h = vp.rect_to_screen(block.rect)
        return QRectF(x, y, max(1.0, w), max(1.0, h))

    def handle_rects(self, kind: str | None = None) -> list[QRectF]:
        """Seçili bloğun köşe tutamaçları (ekran dikdörtgenleri)."""
        kind = kind or self.selected_block()
        rect = self.screen_rect_of(kind) if kind else None
        if rect is None:
            return []
        size = self._handle_size
        corners = (rect.topLeft(), rect.topRight(), rect.bottomLeft(),
                   rect.bottomRight())
        return [QRectF(pt.x() - size / 2, pt.y() - size / 2, size, size)
                for pt in corners]

    def _handle_at(self, pos: QPointF) -> int | None:
        for index, rect in enumerate(self.handle_rects()):
            if rect.adjusted(-3, -3, 3, 3).contains(pos):
                return index
        return None

    def block_from_press(self, pos: QPointF) -> str | None:
        """Basış: tutamaç/blok isabeti (Qt olayı olmadan da test edilebilir)."""
        if self.blocks is None:
            return None
        vp = self.viewport()
        px, py = vp.to_project(pos.x(), pos.y())
        # Tutamaç isabeti seçili blokta önceliklidir
        if self._handle_at(pos) is not None:
            return self.blocks.selected
        return self.blocks.hit(px, py, viewport=vp)

    def press_at(self, pos: QPointF) -> str | None:
        if self.blocks is None:
            return None
        block = self.blocks.selected_block
        self._press_rect = tuple(block.rect) if block is not None else None
        vp = self.viewport()
        px, py = vp.to_project(pos.x(), pos.y())
        kind = self.blocks.press(px, py, viewport=vp)
        self._sync_guides()
        self.block_selected.emit(kind or "")
        self.update()
        return kind

    def drag_to(self, pos: QPointF) -> bool:
        """Basılı tutup sürükleme (Qt olayı olmadan da test edilebilir)."""
        if self.blocks is None or not self.blocks.dragging:
            return False
        vp = self.viewport()
        px, py = vp.to_project(pos.x(), pos.y())
        changed = self.blocks.move(px, py)
        self._sync_guides()
        self.update()
        return changed

    def release_at(self) -> bool:
        if self.blocks is None:
            return False
        changed = self.blocks.release()
        self._sync_guides()
        block = self.blocks.selected_block
        rect = tuple(block.rect) if block is not None else None
        # Yalnızca **gerçekten** değiştiyse sinyal ver (boş tıklama gürültü yapmasın)
        moved = bool(changed and rect is not None and rect != self._press_rect)
        if moved:
            self.block_changed.emit(block.kind, rect)
            self.drag_finished.emit()
        self.update()
        return changed

    def _sync_guides(self) -> None:
        """Blok denetleyicisinin kılavuzlarını çizime aktar."""
        if self.blocks is None:
            self._guides = (False, False)
            return
        vertical = any(g.axis == "v" for g in self.blocks.guides)
        horizontal = any(g.axis == "h" for g in self.blocks.guides)
        self._guides = (vertical, horizontal)

    def nudge_selected(self, dx: float, dy: float, shift: bool = False) -> bool:
        if self.blocks is None:
            return False
        changed = self.blocks.nudge(dx, dy, shift=shift)
        if changed:
            block = self.blocks.selected_block
            if block is not None:
                self.block_changed.emit(block.kind, tuple(block.rect))
        self.update()
        return changed

    def undo(self) -> bool:
        changed = bool(self.blocks is not None and self.blocks.undo())
        self.update()
        return changed

    def redo(self) -> bool:
        changed = bool(self.blocks is not None and self.blocks.redo())
        self.update()
        return changed

    def clear_selection(self) -> None:
        if self.blocks is not None:
            self.blocks.clear_selection()
        self._guides = (False, False)
        self.block_selected.emit("")
        self.update()

    # ------------------------------------------------------------- geometri
    def video_rect(self) -> QRectF:
        margin = 6.0
        avail_w = max(10.0, self.width() - 2 * margin)
        avail_h = max(10.0, self.height() - 2 * margin)
        h = avail_h
        w = h * ASPECT
        if w > avail_w:
            w = avail_w
            h = w / ASPECT
        x = (self.width() - w) / 2.0
        y = (self.height() - h) / 2.0
        return QRectF(x, y, w, h)

    def _panel_rect_px(self) -> QRectF | None:
        if not self._panel:
            return None
        vr = self.video_rect()
        x, y, w, h = self._panel
        return QRectF(vr.x() + x * vr.width(), vr.y() + y * vr.height(),
                      w * vr.width(), h * vr.height())

    # ------------------------------------------------------------------ çizim
    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#0E0D11"))
        vr = self.video_rect()

        # Telefon gövdesi: yumuşak gölge + ince metal çerçeve
        shadow = QRadialGradient(vr.center(), max(vr.width(), vr.height()) * 0.72)
        shadow.setColorAt(0.72, QColor(0, 0, 0, 150))
        shadow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(shadow))
        painter.drawRoundedRect(vr.adjusted(-26, -26, 26, 26), FRAME_RADIUS + 26,
                                FRAME_RADIUS + 26)

        body = vr.adjusted(-7, -7, 7, 7)
        frame_path = QPainterPath()
        frame_path.addRoundedRect(body, FRAME_RADIUS + 7, FRAME_RADIUS + 7)
        painter.setBrush(QColor("#1C1A22"))
        painter.setPen(QPen(QColor("#3A3644"), 1.2))
        painter.drawPath(frame_path)

        # Ekran
        screen_path = QPainterPath()
        screen_path.addRoundedRect(vr, FRAME_RADIUS, FRAME_RADIUS)
        painter.save()
        painter.setClipPath(screen_path)
        painter.fillRect(vr, QColor("#08070A"))
        if self._pixmap is not None and not self._pixmap.isNull():
            painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
            painter.drawPixmap(vr.toRect(), self._pixmap)
        elif self._placeholder:
            painter.setPen(QColor("#6E6878"))
            font = painter.font()
            font.setPointSizeF(9.5)
            painter.setFont(font)
            painter.drawText(vr, Qt.AlignCenter, self._placeholder)

        # Hata ayıklama: otomatik bulunan ışık noktaları
        if self._show_points:
            painter.setRenderHint(QPainter.Antialiasing, True)
            for x, y in self._glow_points:
                cx = vr.x() + x * vr.width()
                cy = vr.y() + y * vr.height()
                painter.setPen(QPen(QColor(255, 196, 120, 210), 1.2))
                painter.setBrush(Qt.NoBrush)
                painter.drawEllipse(QPointF(cx, cy), 9, 9)
                painter.drawLine(QPointF(cx - 13, cy), QPointF(cx + 13, cy))
                painter.drawLine(QPointF(cx, cy - 13), QPointF(cx, cy + 13))

        # Güvenli alan (YouTube Shorts arayüz taşması)
        if self._show_safe_area:
            safe = QRectF(vr.x() + vr.width() * 0.05, vr.y() + vr.height() * 0.04,
                          vr.width() * 0.90, vr.height() * 0.80)
            painter.setPen(QPen(QColor(255, 255, 255, 70), 1.0, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(safe, 10, 10)
            painter.setPen(QColor(255, 255, 255, 90))
            painter.drawText(safe.adjusted(10, 6, -10, -6), Qt.AlignRight | Qt.AlignBottom,
                             "güvenli alan")
        painter.restore()

        # Blok düzenleme: seçim çerçevesi, tutamaçlar, mıknatıs kılavuzları
        if self.blocks is not None:
            self._paint_blocks(painter, vr)
        else:
            # Eski davranış: panel sürükleme + hizalama kılavuzları
            panel = self._panel_rect_px()
            if panel is not None:
                if self._dragging:
                    painter.setPen(QPen(QColor(201, 162, 39, 210), 1.2, Qt.DashLine))
                    painter.setBrush(QColor(201, 162, 39, 22))
                    painter.drawRoundedRect(panel, 8, 8)
                self._paint_guides(painter, vr, panel)

        painter.end()

    # ------------------------------------------------------------ blok çizimi
    def _paint_blocks(self, painter: QPainter, vr: QRectF) -> None:
        """Seçili bloğun çerçevesi + 4 köşe tutamacı + mıknatıs kılavuzları."""
        kind = self.blocks.selected
        if kind:
            rect = self.screen_rect_of(kind)
            if rect is not None:
                painter.setPen(QPen(QColor(201, 162, 39, 230), 1.4, Qt.DashLine))
                painter.setBrush(QColor(201, 162, 39, 26))
                painter.drawRoundedRect(rect, 6, 6)
                # Tutamaçlar: küçük kareler (köşe ölçekleme)
                painter.setBrush(QColor(249, 231, 178))
                painter.setPen(QPen(QColor(120, 92, 18), 1.0))
                for handle in self.handle_rects(kind):
                    painter.drawRect(handle)
        # Mıknatıs/merkez kılavuzları: ince sarı çizgi, bırakınca kaybolur
        if any(self._guides):
            pen = QPen(QColor(201, 162, 39, 235), 1.0, Qt.SolidLine)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            if self._guides[0]:
                cx = vr.x() + vr.width() / 2.0
                painter.drawLine(QPointF(cx, vr.y()), QPointF(cx, vr.y() + vr.height()))
            if self._guides[1]:
                cy = vr.y() + vr.height() / 2.0
                painter.drawLine(QPointF(vr.x(), cy), QPointF(vr.x() + vr.width(), cy))
            rect = self.screen_rect_of(kind) if kind else None
            if rect is not None:
                for guide in self.blocks.guides:
                    if guide.axis == "v":
                        x = vr.x() + guide.pos * vr.width()
                        painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
                    else:
                        y = vr.y() + guide.pos * vr.height()
                        painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))

    def _paint_guides(self, painter: QPainter, vr: QRectF, panel: QRectF) -> None:
        show_v, show_h = self._guides
        pen = QPen(QColor(255, 90, 140, 235), 1.0)
        painter.setPen(pen)
        if show_v:
            x = vr.x() + vr.width() / 2
            painter.drawLine(QPointF(x, vr.y() + 6), QPointF(x, vr.bottom() - 6))
        if show_h:
            y = vr.y() + vr.height() / 2
            painter.drawLine(QPointF(vr.x() + 6, y), QPointF(vr.right() - 6, y))
        # Kenar boşluğu kılavuzları: panelin kendi kenarı çerçeveye yakınsa
        margin_x = vr.width() * 0.06
        margin_y = vr.height() * 0.05
        painter.setPen(QPen(QColor(255, 255, 255, 90), 1.0, Qt.DotLine))
        for gx in (vr.x() + margin_x, vr.right() - margin_x):
            if abs(panel.left() - gx) < SNAP_PX or abs(panel.right() - gx) < SNAP_PX:
                painter.drawLine(QPointF(gx, vr.y() + 6), QPointF(gx, vr.bottom() - 6))
        for gy in (vr.y() + margin_y, vr.bottom() - margin_y):
            if abs(panel.top() - gy) < SNAP_PX or abs(panel.bottom() - gy) < SNAP_PX:
                painter.drawLine(QPointF(vr.x() + 6, gy), QPointF(vr.right() - 6, gy))

    # --------------------------------------------------------------- fare
    def _hit_panel(self, pos: QPointF) -> bool:
        panel = self._panel_rect_px()
        if panel is None:
            return False
        hit = panel.adjusted(-10, -10, 10, 10)   # biraz cömert
        return hit.contains(pos)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and self.blocks is not None:
            kind = self.press_at(event.position())
            if kind is not None:
                self.setFocus(Qt.MouseFocusReason)
                if self.blocks.dragging:
                    self.drag_started.emit()
                    self.setCursor(Qt.ClosedHandCursor)
                self.update()
            return
        if event.button() == Qt.LeftButton and self._ready and self._hit_panel(
                event.position()):
            panel = self._panel_rect_px()
            self._drag_offset = event.position() - panel.center()
            self._dragging = True
            self.setCursor(Qt.ClosedHandCursor)
            self.drag_started.emit()
            self.update()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        pos = event.position()
        if self.blocks is not None and self.blocks.dragging:
            self.drag_to(pos)
            self.block_changed.emit(self.blocks.selected or "",
                                    tuple(self.blocks.selected_block.rect)
                                    if self.blocks.selected_block else ())
            return
        if self.blocks is not None:
            on_handle = self._handle_at(pos) is not None
            over_block = self.block_from_press(pos) is not None
            if on_handle:
                self.setCursor(Qt.SizeFDiagCursor)
            elif over_block:
                self.setCursor(Qt.OpenHandCursor)
            else:
                self.setCursor(Qt.ArrowCursor)
        if self._dragging and self._drag_offset is not None:
            self._move_panel_to(pos - self._drag_offset)
            return
        if self._ready:
            self.setCursor(Qt.OpenHandCursor if self._hit_panel(pos) else Qt.ArrowCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self.blocks is not None and self.blocks.dragging:
            self.release_at()
            self.setCursor(Qt.ArrowCursor)
            return
        if self._dragging:
            self._dragging = False
            self._drag_offset = None
            self._guides = (False, False)
            self.setCursor(Qt.OpenHandCursor)
            self.drag_finished.emit()
            self.update()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        """Çift tık: bloğu satır içi düzenlemeye aç."""
        if event.button() == Qt.LeftButton and self.blocks is not None:
            kind = self.block_from_press(event.position())
            if kind:
                self.blocks.select(kind)
                self.block_selected.emit(kind)
                self.update()
                return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        """Ok tuşları (1 px, Shift ile 10 px), Esc, Ctrl+Z / Ctrl+Y."""
        if self.blocks is None:
            super().keyPressEvent(event)
            return
        key = event.key()
        mods = event.modifiers()
        if key == Qt.Key_Escape:
            self.clear_selection()
            return
        if key in (Qt.Key_Up, Qt.Key_Down, Qt.Key_Left, Qt.Key_Right):
            dx = -1.0 if key == Qt.Key_Left else (1.0 if key == Qt.Key_Right else 0.0)
            dy = -1.0 if key == Qt.Key_Up else (1.0 if key == Qt.Key_Down else 0.0)
            shift = bool(mods & Qt.ShiftModifier)
            self.nudge_selected(dx, dy, shift=shift)
            return
        if mods & Qt.ControlModifier and key == Qt.Key_Z:
            if mods & Qt.ShiftModifier:
                self.redo()
            else:
                self.undo()
            return
        if mods & Qt.ControlModifier and key == Qt.Key_Y:
            self.redo()
            return
        super().keyPressEvent(event)

    def _move_panel_to(self, center: QPointF) -> None:
        """Paneli imlece taşır; merkez/kenar kılavuzlarına mıknatısla yapışır."""
        vr = self.video_rect()
        if self._panel is None or vr.width() < 10:
            return
        _x, _y, pw, ph = self._panel
        # piksel → normalize
        nx = (center.x() - vr.x()) / vr.width()
        ny = (center.y() - vr.y()) / vr.height()
        # ekran pikseli cinsinden mıknatıs eşiği
        thr_x = SNAP_PX / max(1.0, vr.width())
        thr_y = SNAP_PX / max(1.0, vr.height())

        snap_targets_x = [0.5, 0.06 + pw / 2, 0.94 - pw / 2]
        snap_targets_y = [0.5, 0.05 + ph / 2, 0.95 - ph / 2]
        snapped_x = next((t for t in snap_targets_x if abs(nx - t) <= thr_x), None)
        snapped_y = next((t for t in snap_targets_y if abs(ny - t) <= thr_y), None)
        self._guides = (snapped_x == 0.5, snapped_y == 0.5)
        if snapped_x is not None:
            nx = snapped_x
        if snapped_y is not None:
            ny = snapped_y

        nx = min(1.0 - pw / 2, max(pw / 2, nx))
        ny = min(1.0 - ph / 2, max(ph / 2, ny))
        self._panel = (nx - pw / 2, ny - ph / 2, pw, ph)
        self.text_moved.emit(nx, ny)
        self.update()
