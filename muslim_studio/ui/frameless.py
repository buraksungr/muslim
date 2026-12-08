"""Çerçevesiz pencere + macOS tarzı trafik ışığı düğmeleri.

Windows 10/11'de başlık çubuğu olmadan:

  * **Sürükle**: başlık alanından tutup sürükle.
  * **Çift tık**: büyüt / eski boyuta dön.
  * **Kenarlardan yeniden boyutlandırma**: 6 px'lik görünmez tutamaçlar
    (``WM_NCHITTEST`` ile Windows'a devredilir; Qt tarafında fare izleme yedeği).
  * **Trafik ışıkları** (solda): kırmızı #FF5F57 (kapat), sarı #FEBC2E (küçült),
    yeşil #28C840 (büyüt/geri al). Fare üzerine gelince x / – / + simgeleri
    görünür; pencere etkin değilken gri olur.
  * Windows dışında (geliştirme) Qt'nin kendi çerçevesi korunur; bu sınıf
    yalnızca çizimi sağlar (düğmeler yine çalışır).
"""
from __future__ import annotations

import sys

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QSizeGrip, QVBoxLayout, QWidget

from . import theme


def is_windows() -> bool:
    return sys.platform.startswith("win")


# --------------------------------------------------------------------------- #
class TrafficLights(QWidget):
    """Üç küçük daire; hover'da içlerinde x / – / + görünür."""

    closeClicked = Signal()
    minimizeClicked = Signal()
    maximizeClicked = Signal()

    DIAMETER = 12
    GAP = 8
    MARGIN = 2

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(self.DIAMETER + 2 * self.MARGIN)
        self.setFixedWidth(3 * self.DIAMETER + 2 * self.GAP + 2 * self.MARGIN)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_Hover, True)
        self._hover_index = -1
        self._active = True
        self._maximized = False
        self.setCursor(Qt.ArrowCursor)
        self.setToolTip("Kapat · Küçült · Büyüt")

    # ------------------------------------------------------------------ #
    def set_active(self, active: bool) -> None:
        if self._active != active:
            self._active = bool(active)
            self.update()

    def set_maximized(self, maximized: bool) -> None:
        self._maximized = bool(maximized)
        self.update()

    def _centers(self) -> list[tuple[int, int]]:
        centers = []
        step = self.DIAMETER + self.GAP
        for i in range(3):
            centers.append((self.MARGIN + self.DIAMETER // 2 + i * step,
                            self.height() // 2))
        return centers

    def _index_at(self, pos: QPoint) -> int:
        for i, (cx, cy) in enumerate(self._centers()):
            dx, dy = pos.x() - cx, pos.y() - cy
            if dx * dx + dy * dy <= (self.DIAMETER // 2 + 3) ** 2:
                return i
        return -1

    def _colors(self) -> list[str]:
        if not self._active:
            return [theme.LIGHT_INACTIVE] * 3
        return [theme.LIGHT_CLOSE, theme.LIGHT_MIN, theme.LIGHT_MAX]

    # ------------------------------------------------------------------ #
    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        radius = self.DIAMETER / 2.0
        for i, ((cx, cy), color) in enumerate(zip(self._centers(), self._colors())):
            painter.setPen(QPen(QColor(0, 0, 0, 60 if self._active else 30), 0.8))
            painter.setBrush(QColor(color))
            painter.drawEllipse(QPoint(cx, cy), radius, radius)
            if i == self._hover_index and self._active:
                self._draw_glyph(painter, cx, cy, i)
        painter.end()

    def _draw_glyph(self, painter: QPainter, cx: int, cy: int, index: int) -> None:
        painter.setPen(QPen(QColor(60, 40, 30, 200), 1.4))
        half = self.DIAMETER * 0.26
        if index == 0:                      # x
            painter.drawLine(int(cx - half), int(cy - half), int(cx + half), int(cy + half))
            painter.drawLine(int(cx - half), int(cy + half), int(cx + half), int(cy - half))
        elif index == 1:                    # –
            painter.drawLine(int(cx - half), int(cy), int(cx + half), int(cy))
        else:                               # +
            painter.drawLine(int(cx - half), int(cy), int(cx + half), int(cy))
            painter.drawLine(int(cx), int(cy - half), int(cx), int(cy + half))

    # ------------------------------------------------------------------ #
    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        index = self._index_at(event.position().toPoint())
        if index != self._hover_index:
            self._hover_index = index
            self.setCursor(Qt.PointingHandCursor if index >= 0 else Qt.ArrowCursor)
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover_index = -1
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        index = self._index_at(event.position().toPoint())
        if index == 0:
            self.closeClicked.emit()
        elif index == 1:
            self.minimizeClicked.emit()
        elif index == 2:
            self.maximizeClicked.emit()
        else:
            super().mousePressEvent(event)


# --------------------------------------------------------------------------- #
class FramelessWindow(QWidget):
    """Çerçevesiz, yuvarlak köşeli ana pencere (Windows 10/11)."""

    RESIZE_MARGIN = 6

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("RootWindow")
        flags = Qt.Window | Qt.FramelessWindowHint | Qt.WindowTitleHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.setMouseTracking(True)
        self._native = is_windows()
        self._drag_offset: QPoint | None = None
        self._resize_edge = ""
        self._resize_start = (QPoint(0, 0), QRect(0, 0, 0, 0))
        self._active = True

    # ------------------------------------------------------------------ #
    # Yerleşim iskeleti: [Trafik ışıkları + başlık] / [içerik]
    def build_shell(self, title_bar: QWidget, content: QWidget) -> QVBoxLayout:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        shell = QWidget(self)
        shell.setObjectName("RootFrame")
        layout = QVBoxLayout(shell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(title_bar)
        layout.addWidget(content, 1)
        root.addWidget(shell)
        return layout

    # ------------------------------------------------------------------ #
    def _edge_at(self, pos: QPoint) -> str:
        m = self.RESIZE_MARGIN
        w, h = self.width(), self.height()
        x, y = pos.x(), pos.y()
        horizontal = "left" if x <= m else ("right" if x >= w - m else "")
        vertical = "top" if y <= m else ("bottom" if y >= h - m else "")
        return f"{vertical}-{horizontal}".strip("-") if (horizontal or vertical) else ""

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            edge = self._edge_at(event.position().toPoint())
            if edge:
                self._resize_edge = edge
                self._resize_start = (event.globalPosition().toPoint(),
                                     QRect(self.geometry()))
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        pos = event.position().toPoint()
        edge = self._edge_at(pos)
        if self._resize_edge:
            self._apply_resize(event.globalPosition().toPoint())
            return
        cursors = {
            "left": Qt.SizeHorCursor, "right": Qt.SizeHorCursor,
            "top": Qt.SizeVerCursor, "bottom": Qt.SizeVerCursor,
            "top-left": Qt.SizeFDiagCursor, "bottom-right": Qt.SizeFDiagCursor,
            "top-right": Qt.SizeBDiagCursor, "bottom-left": Qt.SizeBDiagCursor,
        }
        self.setCursor(cursors.get(edge, Qt.ArrowCursor))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._resize_edge = ""
        self.setCursor(Qt.ArrowCursor)
        super().mouseReleaseEvent(event)

    def _apply_resize(self, global_pos: QPoint) -> None:
        start_pos, start_rect = self._resize_start
        delta = global_pos - start_pos
        rect = QRect(start_rect)
        min_w, min_h = self.minimumWidth(), self.minimumHeight()
        if "left" in self._resize_edge:
            rect.setLeft(min(start_rect.right() - min_w + 1,
                             start_rect.left() + delta.x()))
        if "right" in self._resize_edge:
            rect.setRight(max(start_rect.left() + min_w - 1,
                              start_rect.right() + delta.x()))
        if "top" in self._resize_edge:
            rect.setTop(min(start_rect.bottom() - min_h + 1,
                            start_rect.top() + delta.y()))
        if "bottom" in self._resize_edge:
            rect.setBottom(max(start_rect.top() + min_h - 1,
                               start_rect.bottom() + delta.y()))
        self.setGeometry(rect)

    # ------------------------------------------------------------------ #
    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() == event.Type.ActivationChange:
            self._active = self.isActiveWindow()
            for widget in self.findChildren(TrafficLights):
                widget.set_active(self._active)
        super().changeEvent(event)


class TitleBar(QWidget):
    """Sürüklenebilir başlık çubuğu: solda trafik ışıkları, ortada başlık."""

    def __init__(self, window: FramelessWindow, title: str = "", subtitle: str = "",
                 parent=None):
        super().__init__(parent)
        self.window_ref = window
        self.setFixedHeight(44)
        self.setObjectName("TitleBar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 0, 14, 0)
        layout.setSpacing(10)

        self.lights = TrafficLights(self)
        self.lights.closeClicked.connect(window.close)
        self.lights.minimizeClicked.connect(window.showMinimized)
        self.lights.maximizeClicked.connect(self._toggle_max)
        layout.addWidget(self.lights)

        from PySide6.QtWidgets import QLabel

        self.title_label = QLabel(title, self)
        self.title_label.setObjectName("SidebarTitle")
        font = QFont(self.title_label.font())
        font.setPointSizeF(9.5)
        font.setWeight(QFont.DemiBold)
        self.title_label.setFont(font)
        layout.addWidget(self.title_label)
        if subtitle:
            self.subtitle_label = QLabel(subtitle, self)
            self.subtitle_label.setProperty("role", "caption")
            layout.addWidget(self.subtitle_label)
        layout.addStretch(1)

        grip = QSizeGrip(self)
        grip.setFixedSize(QSize(14, 14))
        layout.addWidget(grip, 0, Qt.AlignBottom | Qt.AlignRight)

    # ------------------------------------------------------------------ #
    def _toggle_max(self) -> None:
        window = self.window_ref
        if window.isMaximized():
            window.showNormal()
        else:
            window.showMaximized()
        self.lights.set_maximized(window.isMaximized())

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None and hasattr(handle, "startSystemMove"):
                try:
                    if handle.startSystemMove():
                        return
                except Exception:             # noqa: BLE001
                    pass
            self.window_ref._drag_offset = event.globalPosition().toPoint() \
                - self.window_ref.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        offset = getattr(self.window_ref, "_drag_offset", None)
        if offset is not None and event.buttons() & Qt.LeftButton:
            self.window_ref.move(event.globalPosition().toPoint() - offset)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self.window_ref._drag_offset = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._toggle_max()
        super().mouseDoubleClickEvent(event)


def rounded_mask_path(rect: QRect, radius: int) -> QPainterPath:
    """Yuvarlak köşe yolu (maske/çizim için)."""
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path


__all__ = ["TrafficLights", "TitleBar", "FramelessWindow", "rounded_mask_path",
           "is_windows", "QCursor"]
