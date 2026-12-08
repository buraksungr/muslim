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
        self.setToolTip("Yazı bloğunu sürükleyerek konumlandırın "
                        "(merkeze yaklaşınca kılavuz belirir).")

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

        # Yazı bloğu (sürükleme sırasında) + hizalama kılavuzları
        panel = self._panel_rect_px()
        if panel is not None:
            if self._dragging:
                painter.setPen(QPen(QColor(201, 162, 39, 210), 1.2, Qt.DashLine))
                painter.setBrush(QColor(201, 162, 39, 22))
                painter.drawRoundedRect(panel, 8, 8)
            self._paint_guides(painter, vr, panel)

        painter.end()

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
        if self._dragging and self._drag_offset is not None:
            self._move_panel_to(pos - self._drag_offset)
            return
        if self._ready:
            self.setCursor(Qt.OpenHandCursor if self._hit_panel(pos) else Qt.ArrowCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._dragging:
            self._dragging = False
            self._drag_offset = None
            self._guides = (False, False)
            self.setCursor(Qt.OpenHandCursor)
            self.drag_finished.emit()
            self.update()
            return
        super().mouseReleaseEvent(event)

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
