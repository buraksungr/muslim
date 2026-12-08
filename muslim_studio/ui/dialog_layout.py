"""Ekrana sığan, kaydırılabilir diyalog/panel iskeleti.

Kullanıcı geri bildirimi (v1.2.0 → v1.2.1)
------------------------------------------
"Ayarlar penceresi kaydırılamıyor, Kaydet/İptal ekranın dışında kalıyor."
Pencere ekrandan uzun olduğunda düğmeler görünmüyordu ve **anahtar
kaydedilemiyordu**. Aynı sorun Seslendirme/Müzik gibi uzun ayar panellerinde de
görülüyordu.

Çözüm
-----
* İçerik **QScrollArea** içinde: dikey kaydırma çubuğu + fare tekerleği.
* **Birincil eylem düğmeleri sabit alt çubukta**: kaydırmadan bağımsız, pencere
  içinde her zaman görünür (``QDialogButtonBox`` yerine kendi ``QFrame``'i).
* Pencere boyutu: ``QScreen.availableGeometry()``'nin **en fazla %85'i**, ekrana
  sığacak şekilde **ortalanır**, yeniden boyutlandırılabilir, makul minimum.
* Enter = birincil eylem, Esc = kapat.
* ``DialogScaffold`` tüm diyaloglarda ortak; paneller için ``ScrollPage``.

Testler (``tests/test_dialog_layout.py``) 1366×768 ve 1920×1080 ekran
boyutlarında, %100/%125/%150 ölçekte birincil düğmenin **pencere ve ekran
sınırları içinde** olduğunu doğrular.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QPushButton, QScrollArea,
                               QSizePolicy, QVBoxLayout, QWidget)

#: Pencere, kullanılabilir ekran alanının en fazla bu oranı kadar olur
MAX_SCREEN_RATIO = 0.85
#: Kenar boşluğu (pencere ekran kenarına yapışmasın)
SCREEN_MARGIN = 24
#: Makul minimum (Windows %150 ölçekte de sığar)
MIN_DIALOG_SIZE = (420, 320)
#: Tercih edilen boyut (ekran elverdiğince)
PREFERRED_SIZE = (720, 660)


def screen_available_for(widget: QWidget | None = None) -> QRect:
    """Widget'ın bulunduğu ekranın kullanılabilir alanı (görev çubuğu hariç)."""
    from PySide6.QtGui import QGuiApplication

    screen = None
    if widget is not None:
        handle = widget.windowHandle()
        if handle is not None:
            screen = handle.screen()
        if screen is None:
            screen = widget.screen()
    if screen is None:
        screen = QGuiApplication.primaryScreen()
    if screen is None:                            # pragma: no cover - Qt yok
        return QRect(0, 0, 1280, 720)
    return screen.availableGeometry()


def fit_dialog(dialog: QDialog, *, preferred: tuple[int, int] = PREFERRED_SIZE,
               minimum: tuple[int, int] = MIN_DIALOG_SIZE,
               ratio: float = MAX_SCREEN_RATIO,
               margin: int = SCREEN_MARGIN) -> QRect:
    """Pencereyi ekrana sığdırır ve **ortalar**; uygulanan geometriyi döndürür.

    * Genişlik/yükseklik: ``availableGeometry`` × ``ratio`` ile sınırlı.
    * ``minimum`` ekrana sığmıyorsa küçültülür (asla ekrandan taşmaz).
    * Pencere merkezi ekran merkezine hizalanır.
    """
    area = screen_available_for(dialog)
    max_w = max(320, int(area.width() * ratio) - margin)
    max_h = max(240, int(area.height() * ratio) - margin)
    # QDialog çerçevesi de hesaba katılsın diye tercih edilenden biraz pay bırakılır
    width = min(max(preferred[0], minimum[0]), max_w)
    height = min(max(preferred[1], minimum[1]), max_h)
    min_w = min(minimum[0], width, max_w)
    min_h = min(minimum[1], height, max_h)
    dialog.setMinimumSize(min_w, min_h)
    dialog.resize(width, height)
    x = area.x() + max(0, (area.width() - width) // 2)
    y = area.y() + max(0, (area.height() - height) // 2)
    target = QRect(x, y, width, height)
    dialog.setGeometry(target)
    return target


class DialogScaffold:
    """Bir ``QDialog`` için: kaydırılan içerik + sabit alt eylem çubuğu.

    Kullanım::

        scaffold = DialogScaffold(self)
        scaffold.add_content(widget)          # veya row / stetch
        scaffold.add_primary("Kaydet", self._save)
        scaffold.add_secondary("İptal", self.reject)
        scaffold.finish()                     # Enter/Esc bağlar + boyutlandırır
    """

    def __init__(self, dialog: QDialog, *,
                 preferred: tuple[int, int] = PREFERRED_SIZE,
                 minimum: tuple[int, int] = MIN_DIALOG_SIZE):
        self.dialog = dialog
        self._preferred = preferred
        self._minimum = minimum
        self.primary: QPushButton | None = None
        self.secondary: QPushButton | None = None

        outer = QVBoxLayout(dialog)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)

        # --- kaydırılan içerik ---
        self.scroll = QScrollArea(dialog)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setFocusPolicy(Qt.StrongFocus)
        self._content = QWidget()
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setContentsMargins(2, 2, 8, 2)
        self._content_layout.setSpacing(10)
        self.scroll.setWidget(self._content)
        outer.addWidget(self.scroll, 1)

        # --- sabit alt çubuk (kaydırmadan bağımsız) ---
        self.footer = QFrame(dialog)
        self.footer.setObjectName("DialogFooter")
        footer_layout = QHBoxLayout(self.footer)
        footer_layout.setContentsMargins(2, 6, 2, 0)
        footer_layout.setSpacing(8)
        self._footer_layout = footer_layout
        footer_layout.addStretch(1)
        # Alt çubuk içerikten ayrılsın diye ince çizgi
        self.footer.setFrameShape(QFrame.NoFrame)
        outer.addWidget(self.footer, 0)

        self._hint_label = None

    # ------------------------------------------------------------------ #
    @property
    def content_layout(self) -> QVBoxLayout:
        """İçeriğin yerleştirileceği düzen (kaydırılan alan)."""
        return self._content_layout

    def add_content(self, widget: QWidget, stretch: int = 0) -> QWidget:
        self._content_layout.addWidget(widget, stretch)
        return widget

    def add_layout(self, layout, stretch: int = 0):
        self._content_layout.addLayout(layout, stretch)
        return layout

    def add_stretch(self, stretch: int = 1) -> None:
        self._content_layout.addStretch(stretch)

    def add_footer_widget(self, widget: QWidget) -> QWidget:
        """Alt çubukta **sol** tarafa küçük bir bilgi/etiket ekler."""
        self._footer_layout.insertWidget(0, widget, 0)
        return widget

    def add_primary(self, text: str, slot, *, default: bool = True) -> QPushButton:
        button = QPushButton(text, self.dialog)
        button.setProperty("accent", True)
        button.setDefault(default)
        button.setAutoDefault(True)
        button.clicked.connect(slot)
        button.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
        self._footer_layout.addWidget(button, 0)
        self.primary = button
        return button

    def add_secondary(self, text: str, slot) -> QPushButton:
        button = QPushButton(text, self.dialog)
        button.setProperty("flat", True)
        button.clicked.connect(slot)
        button.setAutoDefault(False)
        button.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
        self._footer_layout.addWidget(button, 0)
        self.secondary = button
        return button

    def finish(self) -> None:
        """Boyutlandırır, ortalar; Enter/Esc bağlar."""
        dialog = self.dialog
        if self.primary is not None:
            self.primary.setDefault(True)
            self.primary.setAutoDefault(True)
            self.primary.raise_()
        if self.secondary is not None:
            self.secondary.setAutoDefault(False)
        fit_dialog(dialog, preferred=self._preferred, minimum=self._minimum)
        # Enter → birincil, Esc → ikincil (yoksa reject)
        if self.primary is not None:
            self.primary.setShortcut("Return")
        dialog.setSizeGripEnabled(True)


def scrollable_page(title: str = "", subtitle: str = "") -> tuple[QWidget, QVBoxLayout, QScrollArea]:
    """Panel içeriği için kaydırılan sayfa → (sayfa, düzen, scroll alanı).

    Paneller ``QStackedWidget`` içinde gösterildiğinden pencere yüksekliği
    değişebilir; birincil eylem düğmeleri panelin **üstünde/altında sabit**
    kalmalıdır (çağıran taraf bunu ``panel_layout`` ile yapar).
    """
    page = QWidget()
    layout = QVBoxLayout(page)
    layout.setContentsMargins(18, 8, 18, 16)
    layout.setSpacing(12)
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(page)
    area.setFrameShape(QFrame.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    return page, layout, area


__all__ = ["DialogScaffold", "fit_dialog", "screen_available_for", "scrollable_page",
           "MAX_SCREEN_RATIO", "PREFERRED_SIZE", "MIN_DIALOG_SIZE"]
