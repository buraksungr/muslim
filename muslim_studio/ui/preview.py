"""Önizleme tuvali.

* 9:16 videoyu alana sığdırır (siyah zemin, yuvarlatılmış çerçeve).
* LMB tık → fener ışıma noktası ekler; sağ tık → son noktayı siler.
* Sürükleyerek (drag) birden fazla nokta eklenebilir.
* Noktalar normalize (0..1) koordinat olarak rapor edilir.
"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

ASPECT = 1080 / 1920


class VideoPreview(QWidget):
    point_added = Signal(float, float)
    point_removed = Signal()
    points_cleared = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMinimumSize(200, 300)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self._pixmap: QPixmap | None = None
        self._placeholder = "Önizleme için “Önizle” düğmesine basın"
        self._glow_points: list[list[float]] = []
        self._show_points = True
        self._dragging = False
        self._last_drag_pos: QPointF | None = None
        self.setToolTip(
            "Sol tık: fener ışıma noktası ekle · Sol tık + sürükle: birden fazla nokta · "
            "Sağ tık: son noktayı sil · Orta tık: tümünü sil"
        )

    # ------------------------------------------------------------------ API
    def set_frame(self, frame: np.ndarray | None) -> None:
        """RGB uint8 numpy kareyi göster."""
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
        self._show_points = bool(visible)
        self.update()

    def set_placeholder(self, text: str) -> None:
        self._placeholder = text
        self.update()

    # ------------------------------------------------------------- geometri
    def video_rect(self) -> QRectF:
        margin = 10.0
        avail_w = max(10.0, self.width() - 2 * margin)
        avail_h = max(10.0, self.height() - 2 * margin)
        w = min(avail_w, avail_h * ASPECT)
        h = w / ASPECT
        if h > avail_h:
            h = avail_h
            w = h * ASPECT
        x = (self.width() - w) / 2.0
        y = (self.height() - h) / 2.0
        return QRectF(x, y, w, h)

    def _to_norm(self, pos: QPointF) -> tuple[float, float] | None:
        rect = self.video_rect()
        if not rect.contains(pos):
            return None
        x = (pos.x() - rect.x()) / rect.width()
        y = (pos.y() - rect.y()) / rect.height()
        return max(0.0, min(1.0, x)), max(0.0, min(1.0, y))

    # --------------------------------------------------------------- olaylar
    def mousePressEvent(self, event) -> None:
        pos = event.position()
        if event.button() == Qt.LeftButton:
            norm = self._to_norm(pos)
            if norm is not None:
                self._dragging = True
                self._last_drag_pos = pos
                self._glow_points.append([round(norm[0], 4), round(norm[1], 4)])
                self.point_added.emit(*self._glow_points[-1])
                self.update()
                event.accept()
                return
        elif event.button() == Qt.RightButton:
            if self._glow_points:
                self._glow_points.pop()
                self.point_removed.emit()
                self.update()
            event.accept()
            return
        elif event.button() == Qt.MiddleButton:
            if self._glow_points:
                self._glow_points.clear()
                self.points_cleared.emit()
                self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        if self._dragging and self._last_drag_pos is not None:
            if (pos - self._last_drag_pos).manhattanLength() > 34:
                norm = self._to_norm(pos)
                if norm is not None:
                    self._glow_points.append([round(norm[0], 4), round(norm[1], 4)])
                    self.point_added.emit(*self._glow_points[-1])
                    self._last_drag_pos = pos
                    self.update()
            event.accept()
            return
        if self._to_norm(pos) is not None:
            self.setCursor(Qt.CrossCursor)
        else:
            self.unsetCursor()

    def mouseReleaseEvent(self, event) -> None:
        self._dragging = False
        self._last_drag_pos = None
        super().mouseReleaseEvent(event)

    # ---------------------------------------------------------------- boyama
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#0B0A09"))
        rect = self.video_rect()

        clip = QPainterPath()
        clip.addRoundedRect(rect, 12, 12)
        painter.save()
        painter.setClipPath(clip)
        painter.fillRect(rect, QColor("#141210"))
        if self._pixmap is not None:
            painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
            painter.drawPixmap(rect, self._pixmap, QRectF(self._pixmap.rect()))
        else:
            painter.setPen(QColor("#6E6557"))
            painter.drawText(rect, Qt.AlignCenter | Qt.TextWordWrap, self._placeholder)
        painter.restore()

        painter.setPen(QPen(QColor("#332D24"), 1.4))
        painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)

        if self._show_points and self._glow_points:
            painter.setRenderHint(QPainter.Antialiasing, True)
            for i, (nx, ny) in enumerate(self._glow_points, start=1):
                cx = rect.x() + nx * rect.width()
                cy = rect.y() + ny * rect.height()
                painter.setPen(QPen(QColor(255, 210, 130, 220), 2))
                painter.setBrush(QColor(255, 196, 110, 55))
                painter.drawEllipse(QPointF(cx, cy), 11, 11)
                painter.setPen(QColor(255, 235, 200))
                painter.drawText(QRectF(cx - 24, cy - 26, 48, 14), Qt.AlignCenter, str(i))
