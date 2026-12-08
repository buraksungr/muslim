"""Sol kenar çubuğu: dar, sade, tek vurgu rengi (altın)."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from . import icons, theme

#: (anahtar, etiket, simge adı — ``assets/icons`` içindeki SVG)
NAV_ITEMS = [
    ("content", "İçerik", "content"),
    ("look", "Görünüm", "look"),
    ("music", "Müzik", "music"),
    ("narration", "Seslendirme", "narration"),
    ("drafts", "Taslaklar", "drafts"),
    ("templates", "Şablonlar", "templates"),
    ("settings", "Ayarlar", "settings"),
]


class Sidebar(QWidget):
    section_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(196)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 16, 12, 12)
        layout.setSpacing(4)

        # Sürüm bilgisi başlık çubuğunda; burada yalnızca nefes payı
        layout.addSpacing(10)

        self.buttons: dict[str, QPushButton] = {}
        for key, label, icon in NAV_ITEMS:
            button = QPushButton(self)
            button.setObjectName("NavItem")
            # Simge: gömülü SVG (glif/emoji değil) — her temada görünür
            button.setText(f"   {label}")
            button.setIcon(icons.icon(icon))
            button.setIconSize(icons.icon_size(18))
            button.setCheckable(True)
            button.setAutoExclusive(False)
            button.setFlat(True)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button.setMinimumHeight(36)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, k=key: self.select(k))
            self.buttons[key] = button
            layout.addWidget(button)

        layout.addStretch(1)

        # Alt: proje adı / durum
        self.project_label = QLabel("Yeni taslak")
        self.project_label.setProperty("role", "caption")
        self.project_label.setWordWrap(True)
        layout.addWidget(self.project_label)

        self.new_button = QPushButton("  Yeni proje")
        self.new_button.setIcon(icons.icon("add"))
        self.new_button.setIconSize(icons.icon_size(16))
        self.new_button.setProperty("flat", True)
        self.new_button.setCursor(Qt.PointingHandCursor)
        layout.addWidget(self.new_button)

    # ------------------------------------------------------------------ #
    def select(self, key: str) -> None:
        for name, button in self.buttons.items():
            button.setChecked(name == key)
        self.section_changed.emit(key)

    def set_project_title(self, title: str) -> None:
        self.project_label.setText(title[:60])

    def sizeHint(self) -> QSize:              # noqa: N802
        return QSize(196, 600)


def divider() -> QWidget:
    """1 px ince ayırıcı."""
    line = QWidget()
    line.setFixedHeight(1)
    line.setStyleSheet(f"background-color: {theme.BORDER_SOFT};")
    return line


def row(*widgets, spacing: int = 8) -> QWidget:
    """Yatay sarmalayıcı (düğmeler metne göre genişler)."""
    box = QWidget()
    layout = QHBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    for widget in widgets:
        layout.addWidget(widget)
    return box


__all__ = ["Sidebar", "NAV_ITEMS", "divider", "row"]
