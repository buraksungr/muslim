"""Sağ paneldeki bölümler: İçerik, Görünüm, Müzik, Taslaklar, Şablonlar, Ayarlar.

Her bölüm bağımsız bir ``QWidget``'tir; ana pencere bunları bir ``QStackedWidget``
içinde gösterir. Ortak kurallar:

* Yalnızca o bölüme ait ayarlar; az kullanılanlar **Gelişmiş** açılır grubunda.
* Düğmeler metne göre genişler (``minimumWidth`` zorlaması yok) — 125%/150%
  Windows ölçeklemesinde metin kesilmez.
* Tüm uzun açıklamalar ``role="hint"`` (soluk, 12 px).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QSize as QCoreSize, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGridLayout,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPlainTextEdit, QPushButton, QRadioButton, QScrollArea, QSizePolicy, QSlider,
    QSpinBox, QVBoxLayout, QWidget,
)

from ..core.models import FONT_FAMILIES, Project, VideoSpec
from . import theme

# --------------------------------------------------------------------------- #
# Yardımcılar
# --------------------------------------------------------------------------- #
def hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setProperty("role", "hint")
    return label


def caption(text: str) -> QLabel:
    label = QLabel(text)
    label.setProperty("role", "caption")
    return label


def button(text: str, accent: bool = False, tooltip: str = "") -> QPushButton:
    btn = QPushButton(text)
    if accent:
        btn.setProperty("accent", True)
    if tooltip:
        btn.setToolTip(tooltip)
    btn.setCursor(Qt.PointingHandCursor)
    btn.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)   # metne göre genişler
    return btn


def scroll_wrap(page: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(page)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    area.setFrameShape(QScrollArea.NoFrame)
    return area


def form() -> QFormLayout:
    layout = QFormLayout()
    layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    layout.setRowWrapPolicy(QFormLayout.DontWrapRows)
    layout.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    layout.setHorizontalSpacing(10)
    layout.setVerticalSpacing(10)
    return layout


def page_layout(title: str, subtitle: str = "") -> tuple[QWidget, QVBoxLayout]:
    page = QWidget()
    layout = QVBoxLayout(page)
    layout.setContentsMargins(18, 8, 18, 16)
    layout.setSpacing(12)
    heading = QLabel(title)
    heading.setProperty("role", "hero")
    layout.addWidget(heading)
    if subtitle:
        layout.addWidget(hint(subtitle))
    return page, layout


def advanced_box(title: str = "Gelişmiş") -> tuple[QGroupBox, QVBoxLayout]:
    box = QGroupBox(title)
    box.setCheckable(True)
    box.setChecked(False)
    inner = QVBoxLayout(box)
    inner.setContentsMargins(10, 12, 10, 8)
    inner.setSpacing(8)

    def _toggle(checked: bool) -> None:
        for i in range(inner.count()):
            item = inner.itemAt(i)
            widget = item.widget() if item else None
            if widget is not None:
                widget.setVisible(checked)

    box.toggled.connect(_toggle)
    return box, inner


class SectionPanel(QWidget):
    """Ortak taban: değişiklik sinyali + ``load``/``collect``."""

    changed = Signal()
    status = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._loading = False

    def load(self, project: Project, index: int = 0) -> None:   # noqa: B027
        """UI'yı projeden doldur (alt sınıflar uygular)."""

    def collect(self, spec: VideoSpec) -> None:               # noqa: B027
        """UI değerlerini spec'e yaz (alt sınıflar uygular)."""

    def _emit(self, *_args) -> None:
        if not self._loading:
            self.changed.emit()


# --------------------------------------------------------------------------- #
# 1) İçerik
# --------------------------------------------------------------------------- #
class ContentPanel(SectionPanel):
    request_quran = Signal()
    request_metadata = Signal()
    request_prompts = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        page, layout = page_layout("İçerik", "Videonun metni ve süresi.")

        box = QGroupBox("Video metni")
        f = form()
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Örn. İnşirah Suresi")
        self.subtitle_edit = QLineEdit()
        self.subtitle_edit.setPlaceholderText("Örn. (94. Sure)")
        self.body_edit = QPlainTextEdit()
        self.body_edit.setPlaceholderText("Her satır ayrı yazılır…")
        self.body_edit.setMinimumHeight(170)
        f.addRow("Başlık", self.title_edit)
        f.addRow("Alt başlık", self.subtitle_edit)
        f.addRow("Metin", self.body_edit)
        dur_row = QHBoxLayout()
        dur_row.setContentsMargins(0, 0, 0, 0)
        self.duration_slider = QSlider(Qt.Horizontal)
        # 15–60 sn: anlatım uzunluğuna göre otomatik uzatılabilir
        self.duration_slider.setRange(15, 60)
        self.duration_slider.setTickPosition(QSlider.TicksBelow)
        self.duration_slider.setTickInterval(1)
        self.duration_label = QLabel("17 sn")
        self.duration_label.setMinimumWidth(46)
        dur_row.addWidget(self.duration_slider, 1)
        dur_row.addWidget(self.duration_label)
        dur_widget = QWidget()
        dur_widget.setLayout(dur_row)
        f.addRow("Süre", dur_widget)
        self.duration_hint = hint("Anlatım eklendiğinde süre otomatik uzar "
                                 "(anlatım + giriş + kuyruk).")
        f.addRow(self.duration_hint)
        box.setLayout(f)
        layout.addWidget(box)

        self.btn_quran = button("Sure/ayet getir…", tooltip="api.alquran.cloud (anahtarsız)")
        self.btn_quran.clicked.connect(self.request_quran)
        quran_row = QHBoxLayout()
        quran_row.setContentsMargins(0, 0, 0, 0)
        quran_row.addWidget(self.btn_quran)
        quran_row.addWidget(hint("Kutsal metin yalnızca API'den alınır, yapay zekâ yazmaz."), 1)
        layout.addLayout(quran_row)

        meta = QGroupBox("Yayın metni (.txt)")
        mf = form()
        self.meta_title = QLineEdit()
        self.meta_title.setPlaceholderText("YouTube başlığı (boşsa video başlığı)")
        self.meta_desc = QPlainTextEdit()
        self.meta_desc.setFixedHeight(64)
        self.meta_tags = QLineEdit()
        self.meta_tags.setPlaceholderText("#shorts #ayet #inşirah")
        mf.addRow("Başlık", self.meta_title)
        mf.addRow("Açıklama", self.meta_desc)
        mf.addRow("Hashtag", self.meta_tags)
        meta.setLayout(mf)
        layout.addWidget(meta)

        gem = QGroupBox("Gemini (opsiyonel)")
        gv = QVBoxLayout(gem)
        gv.setContentsMargins(10, 12, 10, 8)
        gv.setSpacing(8)
        self.btn_gemini = button("Başlık/açıklama öner")
        self.btn_gemini.clicked.connect(self.request_metadata)
        self.btn_bg_variants = button("Prompt varyasyonu")
        self.btn_bg_variants.clicked.connect(self.request_prompts)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.addWidget(self.btn_gemini)
        buttons.addWidget(self.btn_bg_variants)
        buttons.addStretch(1)
        gv.addLayout(buttons)
        gv.addWidget(hint("Ücretsiz anahtar; kota dolarsa diğer model denetilir."))
        layout.addWidget(gem)
        layout.addStretch(1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_wrap(page))

        self.title_edit.textEdited.connect(self._emit)
        self.subtitle_edit.textEdited.connect(self._emit)
        self.body_edit.textChanged.connect(self._emit)
        self.meta_title.textEdited.connect(self._emit)
        self.meta_desc.textChanged.connect(self._emit)
        self.meta_tags.textEdited.connect(self._emit)
        self.duration_slider.valueChanged.connect(self._on_duration)

    def _on_duration(self, value: int) -> None:
        self.duration_label.setText(f"{value} sn")
        self._emit()

    def load(self, project: Project, index: int = 0) -> None:
        spec = project.items[index] if project.items else VideoSpec()
        self._loading = True
        try:
            self.title_edit.setText(spec.text.title)
            self.subtitle_edit.setText(spec.text.subtitle)
            self.body_edit.setPlainText(spec.text.body)
            self.duration_slider.setValue(int(round(spec.duration)))
            self.duration_label.setText(f"{spec.duration:.0f} sn")
            self.meta_title.setText(spec.overlay.title)
            self.meta_desc.setPlainText(spec.overlay.description)
            self.meta_tags.setText(" ".join(spec.overlay.hashtags or []))
        finally:
            self._loading = False

    def collect(self, spec: VideoSpec) -> None:
        spec.text.title = self.title_edit.text()
        spec.text.subtitle = self.subtitle_edit.text()
        spec.text.body = self.body_edit.toPlainText()
        spec.duration = float(self.duration_slider.value())
        spec.overlay.title = self.meta_title.text()
        spec.overlay.description = self.meta_desc.toPlainText()
        spec.overlay.hashtags = [t for t in self.meta_tags.text().replace(",", " ").split() if t]


# --------------------------------------------------------------------------- #
# 2) Görünüm
# --------------------------------------------------------------------------- #
class LookPanel(SectionPanel):
    """Arka plan + hareket + yazı stili + güvenli alan + hizalama."""

    request_generate = Signal()
    request_pick_image = Signal()
    request_refresh_gallery = Signal()
    request_use_gallery = Signal()
    request_delete_gallery = Signal()
    request_restore_prompt = Signal()
    request_detect_points = Signal()
    request_auto_place = Signal()
    image_dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        page, layout = page_layout("Görünüm", "Arka plan, hareket ve yazı biçimi.")

        # --- Arka plan ---
        bg_box = QGroupBox("Arka plan")
        bf = form()
        self.mode_ai = QRadioButton("Yapay zekâ (Cloudflare)")
        self.mode_image = QRadioButton("Kendi görselim")
        self.mode_proc = QRadioButton("Prosedürel (internetsiz)")
        modes = QVBoxLayout()
        modes.setContentsMargins(0, 0, 0, 0)
        modes.setSpacing(4)
        for radio in (self.mode_ai, self.mode_image, self.mode_proc):
            modes.addWidget(radio)
        bf.addRow("Mod", self._wrap_layout(modes))

        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setFixedHeight(66)
        self.prompt_edit.setPlaceholderText("Arka plan promptu (İngilizce daha iyi sonuç verir)")
        bf.addRow("Prompt", self.prompt_edit)

        self.preset_combo = QComboBox()
        self.preset_combo.addItem("Kemer (archway)", "archway")
        self.preset_combo.addItem("Fenerler (lanterns)", "lanterns")
        self.preset_combo.addItem("Gece (night)", "night")
        bf.addRow("Sahne", self.preset_combo)

        self.seed_spin = QSpinBox()
        self.seed_spin.setRange(0, 999999)
        bf.addRow("Tohum", self.seed_spin)

        self.fit_combo = QComboBox()
        self.fit_combo.addItem("Doldur (kırp, sürükleyerek konumlandır)", "fill")
        self.fit_combo.addItem("Blur'lı genişlet", "blur")
        bf.addRow("Görsel yerleşimi", self.fit_combo)

        gen_row = QHBoxLayout()
        gen_row.setContentsMargins(0, 0, 0, 0)
        self.btn_generate = button("Arka planı üret", accent=True)
        self.btn_generate.clicked.connect(self.request_generate)
        self.btn_pick_image = button("Görsel seç…")
        self.btn_pick_image.clicked.connect(self.request_pick_image)
        gen_row.addWidget(self.btn_generate)
        gen_row.addWidget(self.btn_pick_image)
        gen_row.addStretch(1)
        bf.addRow(self._wrap_layout(gen_row))
        self.image_label = QLabel("—")
        self.image_label.setProperty("role", "hint")
        self.image_label.setWordWrap(True)
        bf.addRow("Seçili görsel", self.image_label)
        bf.addRow(hint("Görseli buraya sürükleyip bırakabilir veya panodan "
                       "yapıştırabilirsiniz (Ctrl+V)."))
        bg_box.setLayout(bf)
        layout.addWidget(bg_box)

        # --- Hareket ---
        motion_box = QGroupBox("Hareket ve efektler")
        mf = form()
        self.motion_check = QCheckBox("Ken Burns (çok yavaş zoom)")
        mf.addRow(self.motion_check)
        self.zoom_end = QDoubleSpinBox()
        self.zoom_end.setRange(1.0, 1.4)
        self.zoom_end.setSingleStep(0.01)
        self.zoom_end.setDecimals(2)
        mf.addRow("Zoom bitişi", self.zoom_end)
        self.pan_y = QDoubleSpinBox()
        self.pan_y.setRange(-0.03, 0.03)
        self.pan_y.setSingleStep(0.002)
        self.pan_y.setDecimals(3)
        mf.addRow("Dikey kayma", self.pan_y)
        self.particles = QSpinBox()
        self.particles.setRange(0, 200)
        mf.addRow("Toz parçacığı", self.particles)
        motion_box.setLayout(mf)
        layout.addWidget(motion_box)

        # --- Yazı biçimi ---
        text_box = QGroupBox("Yazı")
        tf = form()
        self.font_combo = QComboBox()
        for family in FONT_FAMILIES:
            self.font_combo.addItem(family, family)
        tf.addRow("Font", self.font_combo)
        self.weight_combo = QComboBox()
        self.weight_combo.addItem("Normal", "regular")
        self.weight_combo.addItem("Orta", "medium")
        self.weight_combo.addItem("Yarı kalın", "semibold")
        self.weight_combo.addItem("İtalik", "italic")
        tf.addRow("Ağırlık", self.weight_combo)
        # Metin açığa çıkarma: v1.2.1 — imleç/daktilo yok, yalnızca bu iki biçim
        from ..core.models import REVEAL_MODES

        self.reveal_combo = QComboBox()
        for key, label in REVEAL_MODES.items():
            self.reveal_combo.addItem(label, key)
        self.reveal_combo.setToolTip(
            "Akıcı: satır soldan sağa yumuşak bir maske ile açılır.\n"
            "Kelime kelime: her kelime 250 ms'de belirir.")
        tf.addRow("Yazı akışı", self.reveal_combo)
        self.body_size = QSpinBox()
        self.body_size.setRange(20, 120)
        tf.addRow("Metin boyutu", self.body_size)
        self.align_combo = QComboBox()
        for label, key in (("Sol", "left"), ("Orta", "center"), ("Sağ", "right")):
            self.align_combo.addItem(label, key)
        tf.addRow("Hizalama", self.align_combo)
        self.position_combo = QComboBox()
        for label, key in (("Sağ", "right"), ("Orta", "center"), ("Sol", "left")):
            self.position_combo.addItem(label, key)
        tf.addRow("Konum ön ayarı", self.position_combo)
        self.panel_check = QCheckBox("Yazı paneli (yarı saydam zemin)")
        tf.addRow(self.panel_check)
        panel_row = QHBoxLayout()
        panel_row.setContentsMargins(0, 0, 0, 0)
        self.panel_strength = QSlider(Qt.Horizontal)
        self.panel_strength.setRange(0, 100)
        self.panel_strength.setValue(55)
        self.panel_strength_label = QLabel("%55")
        self.panel_strength_label.setMinimumWidth(40)
        panel_row.addWidget(self.panel_strength, 1)
        panel_row.addWidget(self.panel_strength_label)
        tf.addRow("Panel yoğunluğu", self._wrap_layout(panel_row))
        self.scrim_check = QCheckBox("Okunabilirlik için karartma (scrim)")
        tf.addRow(self.scrim_check)
        self.btn_auto_place = button("Metni otomatik yerleştir",
                                     tooltip="Metin bloğunu ışık noktalarından uzak, "
                                             "güvenli alana yerleştirir")
        self.btn_auto_place.clicked.connect(lambda: self.request_auto_place.emit())
        tf.addRow(self.btn_auto_place)
        self.overflow_label = hint("")
        self.overflow_label.setProperty("role", "error")
        self.overflow_label.setVisible(False)
        tf.addRow(self.overflow_label)
        self.safe_area_check = QCheckBox("Güvenli alan göster (Shorts arayüz taşması)")
        tf.addRow(self.safe_area_check)
        self.reset_position_btn = button("Konumu ortala")
        self.reset_position_btn.clicked.connect(self._center_text)
        tf.addRow(self.reset_position_btn)
        text_box.setLayout(tf)
        layout.addWidget(text_box)

        # --- Gelişmiş ---
        adv, adv_layout = advanced_box("Gelişmiş")
        self.zoom_start = QDoubleSpinBox()
        self.zoom_start.setRange(1.0, 1.4)
        self.zoom_start.setSingleStep(0.01)
        self.zoom_start.setDecimals(2)
        self.pan_x = QDoubleSpinBox()
        self.pan_x.setRange(-0.03, 0.03)
        self.pan_x.setSingleStep(0.002)
        self.pan_x.setDecimals(3)
        self.glow_strength = QDoubleSpinBox()
        self.glow_strength.setRange(0.0, 2.0)
        self.glow_strength.setSingleStep(0.1)
        advf = form()
        advf.addRow("Zoom başlangıcı", self.zoom_start)
        advf.addRow("Yatay kayma", self.pan_x)
        advf.addRow("Işıma gücü", self.glow_strength)
        adv_layout.addLayout(advf)
        self.show_points_check = QCheckBox("Noktaları göster (hata ayıklama)")
        adv_layout.addWidget(self.show_points_check)
        self.btn_detect_points = button("Işık noktalarını yeniden bul")
        self.btn_detect_points.clicked.connect(self.request_detect_points)
        adv_layout.addWidget(self.btn_detect_points)
        adv_layout.addWidget(hint("Fener/ışık noktaları arka plandan otomatik bulunur; "
                                 "işaretlemeniz gerekmez."))
        layout.addWidget(adv)
        layout.addStretch(1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_wrap(page))

        self._connect()

    # ------------------------------------------------------------------ #
    @staticmethod
    def _wrap_layout(layout) -> QWidget:
        widget = QWidget()
        layout.setContentsMargins(0, 0, 0, 0)
        widget.setLayout(layout)
        return widget

    def _connect(self) -> None:
        for radio in (self.mode_ai, self.mode_image, self.mode_proc):
            radio.toggled.connect(self._emit)
        self.prompt_edit.textChanged.connect(self._emit)
        self.preset_combo.currentIndexChanged.connect(self._emit)
        self.seed_spin.valueChanged.connect(self._emit)
        self.fit_combo.currentIndexChanged.connect(self._emit)
        self.motion_check.toggled.connect(self._emit)
        self.zoom_end.valueChanged.connect(self._emit)
        self.zoom_start.valueChanged.connect(self._emit)
        self.pan_x.valueChanged.connect(self._emit)
        self.pan_y.valueChanged.connect(self._emit)
        self.particles.valueChanged.connect(self._emit)
        self.glow_strength.valueChanged.connect(self._emit)
        self.font_combo.currentIndexChanged.connect(self._emit)
        self.weight_combo.currentIndexChanged.connect(self._emit)
        self.body_size.valueChanged.connect(self._emit)
        self.align_combo.currentIndexChanged.connect(self._emit)
        self.position_combo.currentIndexChanged.connect(self._emit)
        self.reveal_combo.currentIndexChanged.connect(self._emit)
        self.safe_area_check.toggled.connect(self._emit)
        self.panel_check.toggled.connect(self._emit)
        self.panel_strength.valueChanged.connect(self._on_panel_strength)
        self.scrim_check.toggled.connect(self._emit)

    def _on_panel_strength(self, value: int) -> None:
        self.panel_strength_label.setText(f"%{value}")
        self._emit()

    def set_overflow_warning(self, text: str) -> None:
        """Metin bloğu paneli taşıyorsa kullanıcıyı uyar (sessiz taşma yok)."""
        self.overflow_label.setText(text)
        self.overflow_label.setVisible(bool(text))

    def _center_text(self) -> None:
        self.position_combo.setCurrentIndex(self.position_combo.findData("center"))
        self.text_centered = True
        self._emit()

    # ------------------------------------------------------------------ #
    def set_gallery(self, assets: list) -> None:
        self._gallery = list(assets or [])

    def load(self, project: Project, index: int = 0) -> None:
        spec = project.items[index] if project.items else VideoSpec()
        self._loading = True
        try:
            bg = spec.background
            self.mode_ai.setChecked(bg.mode == "ai")
            self.mode_image.setChecked(bg.mode == "image")
            self.mode_proc.setChecked(bg.mode not in ("ai", "image"))
            self.prompt_edit.setPlainText(bg.prompt)
            idx = self.preset_combo.findData(bg.procedural_preset)
            self.preset_combo.setCurrentIndex(max(0, idx))
            self.seed_spin.setValue(int(bg.seed))
            self.fit_combo.setCurrentIndex(max(0, self.fit_combo.findData(bg.fit_mode)))
            self.image_label.setText(Path(bg.image_path).name if bg.image_path else "—")
            motion = spec.motion
            self.motion_check.setChecked(motion.enabled)
            self.zoom_start.setValue(float(motion.zoom_start))
            self.zoom_end.setValue(float(motion.zoom_end))
            self.pan_x.setValue(float(motion.pan_x))
            self.pan_y.setValue(float(motion.pan_y))
            self.particles.setValue(int(motion.particles))
            self.glow_strength.setValue(float(motion.glow_strength))
            text = spec.text
            self.panel_check.setChecked(bool(text.panel))
            self.panel_strength.setValue(int(round(float(text.panel_strength) * 100)))
            self.panel_strength_label.setText(f"%{int(round(float(text.panel_strength) * 100))}")
            self.scrim_check.setChecked(bool(getattr(text, "scrim", True)))
            text = spec.text
            self.font_combo.setCurrentIndex(max(0, self.font_combo.findData(text.font_family)))
            self.weight_combo.setCurrentIndex(max(0, self.weight_combo.findData(text.font_weight)))
            self.reveal_combo.setCurrentIndex(
                max(0, self.reveal_combo.findData(getattr(text, "reveal_mode", "flow"))))
            self.body_size.setValue(int(text.body_size))
            self.align_combo.setCurrentIndex(max(0, self.align_combo.findData(text.align)))
            self.position_combo.setCurrentIndex(
                max(0, self.position_combo.findData(text.position)))
            self.safe_area_check.setChecked(bool(text.safe_area))
        finally:
            self._loading = False

    def collect(self, spec: VideoSpec) -> None:
        bg = spec.background
        if self.mode_ai.isChecked():
            bg.mode = "ai"
        elif self.mode_image.isChecked():
            bg.mode = "image"
        else:
            bg.mode = "procedural"
        bg.prompt = self.prompt_edit.toPlainText()
        bg.procedural_preset = self.preset_combo.currentData() or "archway"
        bg.seed = int(self.seed_spin.value())
        bg.fit_mode = self.fit_combo.currentData() or "fill"
        m = spec.motion
        m.enabled = self.motion_check.isChecked()
        m.zoom_start = float(self.zoom_start.value())
        m.zoom_end = float(self.zoom_end.value())
        m.pan_x = float(self.pan_x.value())
        m.pan_y = float(self.pan_y.value())
        m.particles = int(self.particles.value())
        m.glow_strength = float(self.glow_strength.value())
        spec.text.font_family = self.font_combo.currentData() or "EB Garamond"
        spec.text.font_weight = self.weight_combo.currentData() or "regular"
        spec.text.reveal_mode = self.reveal_combo.currentData() or "flow"
        spec.text.body_size = int(self.body_size.value())
        spec.text.align = self.align_combo.currentData() or "center"
        spec.text.position = self.position_combo.currentData() or "right"
        spec.text.safe_area = self.safe_area_check.isChecked()
        spec.text.panel = self.panel_check.isChecked()
        spec.text.panel_strength = float(self.panel_strength.value()) / 100.0
        spec.text.scrim = self.scrim_check.isChecked()
        if getattr(self, "text_centered", False):
            spec.text.offset_x = 0.5
            spec.text.offset_y = 0.5

    # sürükle-bırak: görseli doğrudan arka plan yap
    def dragEnterEvent(self, event) -> None:      # noqa: N802
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.toLocalFile().lower().endswith((".png", ".jpg", ".jpeg", ".webp",
                                                       ".bmp")):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event) -> None:           # noqa: N802
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path:
                self.image_dropped.emit(path)
                event.acceptProposedAction()
                return
        event.ignore()


# --------------------------------------------------------------------------- #
# 3) Müzik
# --------------------------------------------------------------------------- #
class MusicPanel(SectionPanel):
    request_generate = Signal()
    request_ai_generate = Signal()
    request_import = Signal()
    request_delete = Signal()
    request_use_selected = Signal()
    request_music_search = Signal()
    request_music_preview = Signal()
    request_music_use = Signal()
    toggle_playback = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        page, layout = page_layout("Müzik", "Çok alçak seviyede, sözsüz, telifsiz.")

        mode_box = QGroupBox("Kaynak")
        mf = form()
        self.mode_combo = QComboBox()
        # Sıra kullanıcı isteğiyle: Telifsiz müzik bul → Yerleşik → Lyria →
        # Kendi dosyam → Müziksiz
        from ..core.music_model import MODE_ORDER, MUSIC_MODES

        for key in MODE_ORDER:
            self.mode_combo.addItem(MUSIC_MODES[key], key)
        mf.addRow("Mod", self.mode_combo)
        self.mode_hint = hint("")
        mf.addRow(self.mode_hint)
        mode_box.setLayout(mf)
        layout.addWidget(mode_box)

        # telifsiz arama (Openverse / Freesound)
        self.search_box = QGroupBox("Telifsiz müzik bul")
        sv = QVBoxLayout(self.search_box)
        sv.setContentsMargins(10, 12, 10, 8)
        sv.setSpacing(8)
        search_row = QHBoxLayout()
        search_row.setContentsMargins(0, 0, 0, 0)
        self.btn_search_music = button("Telifsiz müzik bul", accent=True,
                                       tooltip="Openverse (anahtarsız) + Freesound "
                                               "(ücretsiz anahtar, Ayarlar)")
        self.btn_search_music.clicked.connect(self.request_music_search)
        search_row.addWidget(self.btn_search_music)
        search_row.addStretch(1)
        sv.addLayout(search_row)
        self.search_list = QListWidget()
        self.search_list.setMinimumHeight(120)
        self.search_list.setSelectionMode(QAbstractItemView.SingleSelection)
        # Sinyal **çağrılmaz**, yayınlanır (.emit). Doğrudan çağrı
        # "native Qt signal instance is not callable" hatası veriyordu.
        self.search_list.itemDoubleClicked.connect(
            lambda *_: self.request_music_use.emit())
        sv.addWidget(self.search_list)
        from .audio_panel import MusicAudition

        audition_box = QGroupBox("Dinle (video üretilmez)")
        audition_layout = QVBoxLayout(audition_box)
        audition_layout.setContentsMargins(10, 12, 10, 8)
        audition_layout.setSpacing(6)
        self.audition = MusicAudition()
        audition_layout.addWidget(self.audition)
        self.audition_status = QLabel("")
        self.audition_status.setProperty("role", "muted")
        self.audition_status.setWordWrap(True)
        audition_layout.addWidget(self.audition_status)
        self.audition.status.connect(self.audition_status.setText)
        self.audition.error.connect(self._on_audition_error)
        layout.addWidget(audition_box)

        result_row = QGridLayout()
        result_row.setContentsMargins(0, 0, 0, 0)
        self.btn_preview_result = button("Dinle", tooltip="Parçayı indirmeden dinle")
        self.btn_preview_result.clicked.connect(self.request_music_preview)
        self.btn_use_result = button("Kullan (kütüphaneye indir)")
        self.btn_use_result.clicked.connect(self.request_music_use)
        result_row.addWidget(self.btn_preview_result, 0, 0)
        result_row.addWidget(self.btn_use_result, 0, 1)
        sv.addLayout(result_row)
        from ..services.music_search import license_note

        sv.addWidget(hint(license_note()))
        layout.addWidget(self.search_box)

        # yerleşik
        self.builtin_box = QGroupBox("Yerleşik üretici")
        bf = form()
        self.maqam_combo = QComboBox()
        self.base_combo = QComboBox()
        self.mood_combo = QComboBox()
        bf.addRow("Makam", self.maqam_combo)
        bf.addRow("Karar", self.base_combo)
        bf.addRow("Duygu", self.mood_combo)
        seed_row = QHBoxLayout()
        seed_row.setContentsMargins(0, 0, 0, 0)
        self.seed_spin = QSpinBox()
        self.seed_spin.setRange(0, 999999)
        seed_rand = button("Rastgele")
        seed_rand.clicked.connect(self._random_seed)
        seed_row.addWidget(self.seed_spin, 1)
        seed_row.addWidget(seed_rand)
        bf.addRow("Tohum", self._wrap_layout(seed_row))
        self.percussion_check = QCheckBox("Hafif def/bendir (~50–60 BPM)")
        bf.addRow(self.percussion_check)
        self.btn_generate = button("Müzik üret", accent=True)
        self.btn_generate.clicked.connect(self.request_generate)
        bf.addRow(self.btn_generate)
        bf.addRow(hint("6 makam, cent tabanlı (dörtte bir sesler korunur). "
                       "Aynı tohum aynı müziği verir."))
        self.builtin_box.setLayout(bf)
        layout.addWidget(self.builtin_box)

        # Lyria
        self.ai_box = QGroupBox("Lyria RealTime (deneysel)")
        af = QVBoxLayout(self.ai_box)
        af.setContentsMargins(10, 12, 10, 8)
        self.lyria_prompt = QPlainTextEdit()
        self.lyria_prompt.setFixedHeight(66)
        self.lyria_prompt.setPlainText("sufi ney, ambient, meditative, instrumental, "
                                       "no vocals, slow, reverb")
        af.addWidget(self.lyria_prompt)
        self.lyria_note = hint("")
        af.addWidget(self.lyria_note)
        self.btn_ai = button("Yapay zekâ müziği üret")
        self.btn_ai.clicked.connect(self.request_ai_generate)
        af.addWidget(self.btn_ai)
        layout.addWidget(self.ai_box)

        # kütüphane
        self.library_box = QGroupBox("Kütüphane")
        lv = QVBoxLayout(self.library_box)
        lv.setContentsMargins(10, 12, 10, 8)
        self.track_list = QListWidget()
        self.track_list.setMinimumHeight(130)
        self.track_list.setSelectionMode(QAbstractItemView.SingleSelection)
        lv.addWidget(self.track_list)
        lib_row = QGridLayout()
        lib_row.setContentsMargins(0, 0, 0, 0)
        self.btn_use = button("Bu müziği kullan")
        self.btn_use.clicked.connect(self.request_use_selected)
        self.btn_import = button("Dosyadan ekle…")
        self.btn_import.clicked.connect(self.request_import)
        self.btn_delete = button("Sil")
        self.btn_delete.setProperty("danger", True)
        self.btn_delete.clicked.connect(self.request_delete)
        lib_row.addWidget(self.btn_use, 0, 0, 1, 2)
        lib_row.addWidget(self.btn_import, 1, 0)
        lib_row.addWidget(self.btn_delete, 1, 1)
        lv.addLayout(lib_row)
        lv.addWidget(hint("Kendi müziğinizde telif sorumluluğu size aittir. "
                          "Süre video süresine kırpılır/döngüye alınır, dikiş duyulmaz."))
        layout.addWidget(self.library_box)

        # çalar (ortak bileşen — ana pencere yerleştirir)
        player_box = QGroupBox("Ön dinleme")
        self.player_slot = QVBoxLayout(player_box)
        self.player_slot.setContentsMargins(10, 12, 10, 8)
        self.player_slot.setSpacing(6)
        layout.addWidget(player_box)

        # ses düzeyi
        vol_box = QGroupBox("Seviye")
        vf = form()
        vol_row = QHBoxLayout()
        vol_row.setContentsMargins(0, 0, 0, 0)
        self.volume_slider = QSlider(Qt.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_label = QLabel("22%")
        self.volume_label.setMinimumWidth(42)
        vol_row.addWidget(self.volume_slider, 1)
        vol_row.addWidget(self.volume_label)
        vf.addRow("Müzik", self._wrap_layout(vol_row))
        vf.addRow(hint("Varsayılan çok alçak: yazıyı ve atmosferi bastırmaz. "
                       "1 sn fade-in / 1,5 sn fade-out."))
        vol_box.setLayout(vf)
        layout.addWidget(vol_box)
        layout.addStretch(1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_wrap(page))

        self.mode_combo.currentIndexChanged.connect(self._on_mode)
        self.mode_combo.currentIndexChanged.connect(self._emit)
        self.maqam_combo.currentIndexChanged.connect(self._emit)
        self.base_combo.currentIndexChanged.connect(self._emit)
        self.mood_combo.currentIndexChanged.connect(self._emit)
        self.seed_spin.valueChanged.connect(self._emit)
        self.percussion_check.toggled.connect(self._emit)
        self.lyria_prompt.textChanged.connect(self._emit)
        self.volume_slider.valueChanged.connect(self._on_volume)

    @staticmethod
    def _wrap_layout(layout) -> QWidget:
        widget = QWidget()
        layout.setContentsMargins(0, 0, 0, 0)
        widget.setLayout(layout)
        return widget

    def set_player_widget(self, widget: QWidget) -> None:
        """Ortak çalar bileşenini yerleştirir (oynat/durdur, süre, ilerleme)."""
        self.player_slot.addWidget(widget)

    # ------------------------------------------------- dinleme (video yok)
    def _on_audition_error(self, title: str, detail: str) -> None:
        self.audition_status.setText(f"{title} · {detail.splitlines()[0]}")

    def audition_source(self, *, music_path: str = "", narration_wav: str = "",
                        total_seconds: float = 0.0, echo: float = 0.35,
                        duck_db: float = -7.0) -> None:
        """Dinleme panelinin kaynaklarını güncelle (ana pencere çağırır)."""
        self.audition.set_source(music_path=music_path, narration_wav=narration_wav,
                                 total_seconds=total_seconds, echo=echo,
                                 duck_db=duck_db)

    def set_audition_monitor(self, monitor) -> None:
        self.audition.set_monitor(monitor)

    def _random_seed(self) -> None:
        self.seed_spin.setValue(int(np.random.randint(0, 999999)))

    def _on_volume(self, value: int) -> None:
        self.volume_label.setText(f"{value}%")
        self._emit()

    def _on_mode(self, *_args) -> None:
        mode = self.mode_combo.currentData() or "builtin"
        self.search_box.setVisible(mode == "search")
        self.builtin_box.setVisible(mode == "builtin")
        self.ai_box.setVisible(mode == "ai")
        self.library_box.setVisible(mode in ("library", "builtin", "ai", "search"))
        hints = {
            "search": ("Openverse (anahtarsız) ve Freesound (ücretsiz anahtar) aranır; "
                       "yalnızca CC0/kamu malı ve CC BY sonuçlar listelenir."),
            "builtin": "Ücretsiz, internetsiz, sözsüz — yedek kaynak.",
            "ai": "Deneysel: mevcut Gemini anahtarı. Erişim yoksa yerleşik üreticiye düşer.",
            "library": "Kütüphaneden seçin veya kendi dosyanızı ekleyin.",
            "none": "Video sessiz üretilir.",
        }
        self.mode_hint.setText(hints.get(mode, ""))

    # --- arama sonuçları -------------------------------------------------- #
    def set_search_results(self, results: list) -> None:
        """Sonuç listesini doldurur (``AudioResult`` nesneleri)."""
        self._search_results = list(results or [])
        self.search_list.clear()
        for index, item in enumerate(self._search_results):
            row = QListWidgetItem(item.label())
            row.setData(Qt.UserRole, index)
            row.setToolTip(f"{item.license_label()} · {item.source} · "
                           f"{item.page_url or item.audio_url}")
            self.search_list.addItem(row)

    def selected_search_result(self):
        item = self.search_list.currentItem()
        if item is None:
            return None
        index = item.data(Qt.UserRole)
        results = getattr(self, "_search_results", [])
        return results[index] if isinstance(index, int) and index < len(results) else None

    # ------------------------------------------------------------------ #
    def set_library(self, labels: list[tuple[str, str]]) -> None:   # (id, metin)
        self.track_list.clear()
        for track_id, text in labels:
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, track_id)
            self.track_list.addItem(item)

    def selected_track_id(self) -> str:
        item = self.track_list.currentItem()
        return item.data(Qt.UserRole) if item else ""

    def load(self, project: Project, index: int = 0) -> None:
        from ..core.music_model import BASE_NOTE_LABELS, MAQAM_CHOICES, MOODS, MUSIC_MODES

        spec = project.items[index] if project.items else VideoSpec()
        music = spec.music
        self._loading = True
        try:
            if self.maqam_combo.count() == 0:
                for key, name in MAQAM_CHOICES.items():
                    self.maqam_combo.addItem(name, key)
                for key, label in BASE_NOTE_LABELS.items():
                    self.base_combo.addItem(label, key)
                for key, meta in MOODS.items():
                    self.mood_combo.addItem(meta.get("label", key), key)
            self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(
                music.mode if music.mode in MUSIC_MODES else "builtin")))
            self.maqam_combo.setCurrentIndex(max(0, self.maqam_combo.findData(music.maqam)))
            self.base_combo.setCurrentIndex(max(0, self.base_combo.findData(music.base_note)))
            self.mood_combo.setCurrentIndex(max(0, self.mood_combo.findData(music.mood)))
            self.seed_spin.setValue(int(music.seed))
            self.percussion_check.setChecked(bool(music.percussion))
            self.volume_slider.setValue(int(round(music.volume * 100)))
            self.volume_label.setText(f"{int(round(music.volume * 100))}%")
            self._on_mode()
        finally:
            self._loading = False

    def collect(self, spec: VideoSpec) -> None:
        music = spec.music
        music.mode = self.mode_combo.currentData() or "builtin"
        if self.maqam_combo.count():
            music.maqam = self.maqam_combo.currentData() or music.maqam
            music.base_note = self.base_combo.currentData() or music.base_note
            music.mood = self.mood_combo.currentData() or music.mood
        music.seed = int(self.seed_spin.value())
        music.percussion = self.percussion_check.isChecked()
        music.volume = self.volume_slider.value() / 100.0


# --------------------------------------------------------------------------- #
# 4) Taslaklar
# --------------------------------------------------------------------------- #
class DraftsPanel(SectionPanel):
    open_requested = Signal(str)
    delete_requested = Signal(str)
    rename_requested = Signal(str, str)
    duplicate_requested = Signal(str)
    new_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        page, layout = page_layout("Taslaklar", "Her proje otomatik kaydedilir.")

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        self.btn_new = button("+  Yeni taslak", accent=True)
        self.btn_new.clicked.connect(self.new_requested)
        top.addWidget(self.btn_new)
        top.addStretch(1)
        layout.addLayout(top)

        self.list = QListWidget()
        self.list.setAlternatingRowColors(False)
        self.list.setSpacing(3)
        self.list.itemDoubleClicked.connect(self._open_current)
        layout.addWidget(self.list, 1)

        actions = QGridLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        self.btn_open = button("Aç")
        self.btn_open.clicked.connect(self._open_current)
        self.btn_dup = button("Çoğalt")
        self.btn_dup.clicked.connect(self._duplicate_current)
        self.btn_rename = button("Yeniden adlandır")
        self.btn_rename.clicked.connect(self._rename_current)
        self.btn_delete = button("Sil")
        self.btn_delete.setProperty("danger", True)
        self.btn_delete.clicked.connect(self._delete_current)
        actions.addWidget(self.btn_open, 0, 0)
        actions.addWidget(self.btn_dup, 0, 1)
        actions.addWidget(self.btn_rename, 1, 0)
        actions.addWidget(self.btn_delete, 1, 1)
        layout.addLayout(actions)
        layout.addWidget(hint("Çift tık: aç. “Tamamlandı” etiketi render bitince eklenir."))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(page)

    # ------------------------------------------------------------------ #
    def set_drafts(self, drafts: list) -> None:
        current = self.selected_id()
        self.list.clear()
        for info in drafts:
            item = QListWidgetItem()
            sub = info.subtitle()
            item.setText(f"{info.title}\n{sub}")
            item.setData(Qt.UserRole, info.id)
            item.setToolTip(f"{info.title}\n{sub}")
            item.setSizeHint(item.sizeHint().expandedTo(QCoreSize(0, 52)))
            self.list.addItem(item)
            if info.id == current:
                self.list.setCurrentItem(item)

    def selected_id(self) -> str:
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item else ""

    def _open_current(self, *_args) -> None:
        draft_id = self.selected_id()
        if draft_id:
            self.open_requested.emit(draft_id)

    def _duplicate_current(self) -> None:
        draft_id = self.selected_id()
        if draft_id:
            self.duplicate_requested.emit(draft_id)

    def _rename_current(self) -> None:
        draft_id = self.selected_id()
        if not draft_id:
            return
        from PySide6.QtWidgets import QInputDialog

        item = self.list.currentItem()
        current = item.text().splitlines()[0] if item else ""
        title, ok = QInputDialog.getText(self, "Yeniden adlandır", "Yeni ad:", text=current)
        if ok and title.strip():
            self.rename_requested.emit(draft_id, title.strip())

    def _delete_current(self) -> None:
        draft_id = self.selected_id()
        if not draft_id:
            return
        if QMessageBox.question(self, "Taslağı sil", "Bu taslak kalıcı olarak silinsin mi?",
                                QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) != QMessageBox.Yes:
            return
        self.delete_requested.emit(draft_id)


# --------------------------------------------------------------------------- #
# 5) Şablonlar
# --------------------------------------------------------------------------- #
class TemplatesPanel(SectionPanel):
    apply_requested = Signal(str)      # "builtin" veya dosya yolu
    export_requested = Signal()
    import_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        page, layout = page_layout("Şablonlar",
                                   "Görünümü tek dosya (.mstemplate) olarak taşıyın. "
                                   "Metin değişmez.")
        top = QGridLayout()
        top.setContentsMargins(0, 0, 0, 0)
        self.btn_export = button("Dışa aktar…", accent=True)
        self.btn_export.clicked.connect(self.export_requested)
        self.btn_import = button("İçe aktar…")
        self.btn_import.clicked.connect(self.import_requested)
        top.addWidget(self.btn_export, 0, 0)
        top.addWidget(self.btn_import, 0, 1)
        layout.addLayout(top)

        self.list = QListWidget()
        self.list.setMinimumHeight(220)
        self.list.itemDoubleClicked.connect(self._apply_selected)
        layout.addWidget(self.list, 1)
        self.btn_apply = button("Şablonu uygula", accent=True)
        self.btn_apply.clicked.connect(self._apply_selected)
        layout.addWidget(self.btn_apply)
        layout.addWidget(hint("Şablon; yazı stili/konumu, hareket, müzik ve efektleri "
                              "uygular. Metniniz ve süresi korunur."))
        layout.addStretch(0)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(page)

    def set_templates(self, entries: list[tuple[str, str]]) -> None:  # (anahtar, etiket)
        self.list.clear()
        for key, label in entries:
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, key)
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)

    def _apply_selected(self, *_args) -> None:
        item = self.list.currentItem()
        if item:
            self.apply_requested.emit(item.data(Qt.UserRole))


# --------------------------------------------------------------------------- #
# 5b) Seslendirme
# --------------------------------------------------------------------------- #
class NarrationPanel(SectionPanel):
    """Gemini 3.8 Flash TTS (yalnızca Fola) ayarları.

    * Aç/kapat (varsayılan AÇIK)
    * Ses listesi (Fola otomatik seçilir; bulunamazsa uyarı + liste)
    * Stil (belgesel anlatıcı) — metin birebir okunur, stil ``speech_metadata``'da
    * Yankı kaydırıcısı (%0–100, varsayılan %35)
    * Okunacak metin önizlemesi + "Ön izleme" / "Yeniden üret"
    """

    request_preview = Signal()
    request_regenerate = Signal()
    request_voices = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        page, layout = page_layout("Seslendirme",
                                   "Gemini 3.8 Flash TTS · yalnızca “Fola” sesi.")
        box = QGroupBox("Anlatım")
        f = form()
        self.enabled_check = QCheckBox("Seslendirme yap (yalnızca Türkçe metin)")
        self.enabled_check.setChecked(True)
        f.addRow(self.enabled_check)

        voice_row = QHBoxLayout()
        voice_row.setContentsMargins(0, 0, 0, 0)
        self.voice_label = QLabel("Fola")
        self.voice_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.btn_voices = button("Sesleri getir", tooltip="GET /v1beta/voices — “Fola” aranır")
        self.btn_voices.clicked.connect(self.request_voices)
        voice_row.addWidget(self.voice_label, 1)
        voice_row.addWidget(self.btn_voices)
        holder = QWidget()
        holder.setLayout(voice_row)
        f.addRow("Ses", holder)
        self.voice_warning = hint("")
        self.voice_warning.setVisible(False)
        f.addRow(self.voice_warning)

        self.style_edit = QPlainTextEdit()
        self.style_edit.setFixedHeight(64)
        f.addRow("Stil", self.style_edit)

        echo_row = QHBoxLayout()
        echo_row.setContentsMargins(0, 0, 0, 0)
        self.echo_slider = QSlider(Qt.Horizontal)
        self.echo_slider.setRange(0, 100)
        self.echo_slider.setValue(35)
        self.echo_label = QLabel("%35")
        self.echo_label.setMinimumWidth(44)
        echo_row.addWidget(self.echo_slider, 1)
        echo_row.addWidget(self.echo_label)
        echo_holder = QWidget()
        echo_holder.setLayout(echo_row)
        f.addRow("Yankı", echo_holder)
        f.addRow(hint("Sentetik oda yankısı (RT60 ≈ 2 sn) + kısa gecikme; yalnızca "
                      "anlatıma uygulanır."))

        self.text_preview = QPlainTextEdit()
        self.text_preview.setReadOnly(True)
        self.text_preview.setFixedHeight(88)
        self.text_preview.setPlaceholderText("Okunacak metin burada görünür.")
        f.addRow("Okunacak metin", self.text_preview)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        self.btn_preview = button("Ön izleme", accent=True)
        self.btn_preview.clicked.connect(self.request_preview)
        self.btn_regenerate = button("Yeniden üret")
        self.btn_regenerate.clicked.connect(self.request_regenerate)
        buttons.addWidget(self.btn_preview)
        buttons.addWidget(self.btn_regenerate)
        buttons.addStretch(1)
        holder2 = QWidget()
        holder2.setLayout(buttons)
        f.addRow(holder2)

        self.status_label = hint("")
        f.addRow(self.status_label)
        box.setLayout(f)
        layout.addWidget(box)

        # --- Videodan bağımsız dinleme: "Sesi dinle" / "Karışımı dinle" ---
        from .audio_panel import NarrationAudition

        audition_box = QGroupBox("Dinle (video üretilmez)")
        audition_layout = QVBoxLayout(audition_box)
        audition_layout.setContentsMargins(10, 12, 10, 8)
        audition_layout.setSpacing(6)
        self.audition = NarrationAudition()
        audition_layout.addWidget(self.audition)
        self.audition_status = QLabel("")
        self.audition_status.setProperty("role", "muted")
        self.audition_status.setWordWrap(True)
        audition_layout.addWidget(self.audition_status)
        self.audition.status.connect(self.audition_status.setText)
        self.audition.error.connect(self._on_audition_error)
        self.audition_hint = QLabel("Yankı kaydırıcısı Gemini'yi çağırmaz: ham ses "
                                    "diskte saklanır, efekt yerelde uygulanır.")
        self.audition_hint.setProperty("role", "muted")
        self.audition_hint.setWordWrap(True)
        audition_layout.addWidget(self.audition_hint)
        layout.addWidget(audition_box)

        adv, adv_layout = advanced_box("Gelişmiş")
        af = form()
        self.lead_spin = QDoubleSpinBox()
        self.lead_spin.setRange(0.0, 6.0)
        self.lead_spin.setSingleStep(0.1)
        self.lead_spin.setDecimals(1)
        self.tail_spin = QDoubleSpinBox()
        self.tail_spin.setRange(0.5, 8.0)
        self.tail_spin.setSingleStep(0.1)
        self.tail_spin.setDecimals(1)
        self.duck_spin = QDoubleSpinBox()
        self.duck_spin.setRange(-24.0, 0.0)
        self.duck_spin.setSingleStep(0.5)
        self.duck_spin.setDecimals(1)
        af.addRow("Giriş payı (sn)", self.lead_spin)
        af.addRow("Kuyruk (sn)", self.tail_spin)
        af.addRow("Müzik ducking (dB)", self.duck_spin)
        self.lock_check = QCheckBox("Süreyi elle ayarla (otomatik uzatma yok)")
        adv_layout.addLayout(af)
        adv_layout.addWidget(self.lock_check)
        adv_layout.addWidget(hint("Süre = anlatım + giriş + kuyruk. Elle kilitlerseniz "
                                  "video süresi sabit kalır."))
        layout.addWidget(adv)
        layout.addStretch(1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_wrap(page))

        self.echo_slider.valueChanged.connect(self._on_echo)
        self.enabled_check.toggled.connect(self._emit)
        self.style_edit.textChanged.connect(self._emit)
        self.lead_spin.valueChanged.connect(self._emit)
        self.tail_spin.valueChanged.connect(self._emit)
        self.duck_spin.valueChanged.connect(self._emit)
        self.lock_check.toggled.connect(self._emit)

    def _on_echo(self, value: int) -> None:
        self.echo_label.setText(f"%{value}")
        self._emit()

    def set_status(self, text: str, error: bool = False) -> None:
        self.status_label.setText(text)
        self.status_label.setProperty("role", "error" if error else "hint")
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

    def set_voice_warning(self, text: str) -> None:
        self.voice_warning.setText(text)
        self.voice_warning.setVisible(bool(text))

    # ------------------------------------------------- dinleme (video yok)
    def _on_audition_error(self, title: str, detail: str) -> None:
        """Dinleme hatası: nedeni **panelde** göster (kutu açıp iş kesilmez)."""
        self.audition_status.setText(f"{title} · {detail.splitlines()[0]}")
        self.set_status(title, error=True)

    def audition_source(self, *, wav_path: str = "", total_seconds: float = 0.0,
                        echo: float = 0.35, music_path: str = "",
                        duck_db: float = -7.0) -> None:
        """Dinleme panelinin kaynaklarını güncelle (ana pencere çağırır)."""
        self.audition.set_source(narration_wav=wav_path, music_path=music_path,
                                 total_seconds=total_seconds, echo=echo,
                                 duck_db=duck_db)
        self.audition_hint.setVisible(bool(wav_path))

    def set_audition_monitor(self, monitor) -> None:
        self.audition.set_monitor(monitor)

    def set_echo_badge(self, text: str) -> None:
        """'Ses güncel değil' rozeti (metin değişti, üretim yok — kota korunur)."""
        self.audition_hint.setText(text or "Yankı kaydırıcısı Gemini'yi çağırmaz: "
                                           "ham ses diskte saklanır, efekt yerelde "
                                           "uygulanır.")
        self.audition_hint.setVisible(bool(text) or self.audition_hint.isVisible())

    def load(self, project: Project, index: int = 0) -> None:
        from ..services.narration_model import narration_text

        spec = project.items[index] if project.items else VideoSpec()
        narration = spec.narration
        self._loading = True
        try:
            self.enabled_check.setChecked(bool(narration.enabled))
            self.voice_label.setText(narration.voice or "Fola")
            self.style_edit.setPlainText(narration.style)
            self.echo_slider.setValue(int(round(narration.echo)))
            self.echo_label.setText(f"%{int(round(narration.echo))}")
            self.lead_spin.setValue(float(narration.lead_in))
            self.tail_spin.setValue(float(narration.tail))
            self.duck_spin.setValue(float(narration.duck_db))
            self.lock_check.setChecked(bool(narration.duration_locked))
            self.text_preview.setPlainText(
                narration.spoken_text or narration_text(spec.text.title, spec.text.subtitle,
                                                        spec.text.body))
        finally:
            self._loading = False

    def collect(self, spec: VideoSpec) -> None:
        narration = spec.narration
        narration.enabled = self.enabled_check.isChecked()
        narration.style = self.style_edit.toPlainText().strip()
        narration.echo = float(self.echo_slider.value())
        narration.lead_in = float(self.lead_spin.value())
        narration.tail = float(self.tail_spin.value())
        narration.duck_db = float(self.duck_spin.value())
        narration.duration_locked = self.lock_check.isChecked()
        narration.validate()


# --------------------------------------------------------------------------- #
# 6) Ayarlar
# --------------------------------------------------------------------------- #
class SettingsPanel(SectionPanel):
    open_dialogs = Signal()
    open_logs = Signal()
    open_data = Signal()
    open_about = Signal()
    check_audio = Signal()
    #: Önizleme kalitesi değişti (anahtar)
    preview_quality_changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        page, layout = page_layout("Ayarlar", "API anahtarları, klasörler, tanılama.")

        api = QGroupBox("API anahtarları (opsiyonel, ücretsiz)")
        av = QVBoxLayout(api)
        av.setContentsMargins(10, 12, 10, 8)
        self.keys_label = QLabel("—")
        self.keys_label.setWordWrap(True)
        self.keys_label.setProperty("role", "hint")
        av.addWidget(self.keys_label)
        self.btn_keys = button("Anahtarları ve modeli düzenle…", accent=True)
        self.btn_keys.clicked.connect(self.open_dialogs)
        av.addWidget(self.btn_keys)
        layout.addWidget(api)

        preview = QGroupBox("Önizleme ve önbellek")
        pv = QVBoxLayout(preview)
        pv.setContentsMargins(10, 12, 10, 8)
        pv.setSpacing(8)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("Video önizleme kalitesi"))
        self.preview_combo = QComboBox()
        self.preview_combo.addItem("Hızlı · 360×640", "fast")
        self.preview_combo.addItem("Dengeli · 540×960 (önerilen)", "standard")
        self.preview_combo.addItem("Keskin · 720×1280", "sharp")
        row.addWidget(self.preview_combo, 1)
        pv.addLayout(row)
        self.btn_clear_cache = button("Önizleme önbelleğini temizle",
                                      tooltip="cache/preview altındaki proxy dosyaları silinir")
        self.btn_clear_cache.clicked.connect(self.clear_preview_cache)
        pv.addWidget(self.btn_clear_cache)
        self.cache_label = hint("")
        pv.addWidget(self.cache_label)
        layout.addWidget(preview)

        folders = QGroupBox("Klasörler")
        fv = QVBoxLayout(folders)
        fv.setContentsMargins(10, 12, 10, 8)
        self.paths_label = QLabel("—")
        self.paths_label.setWordWrap(True)
        self.paths_label.setProperty("role", "hint")
        self.paths_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        fv.addWidget(self.paths_label)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        self.btn_data = button("Veri klasörü")
        self.btn_data.clicked.connect(self.open_data)
        self.btn_logs = button("Günlükler")
        self.btn_logs.clicked.connect(self.open_logs)
        row.addWidget(self.btn_data)
        row.addWidget(self.btn_logs)
        row.addStretch(1)
        fv.addLayout(row)
        layout.addWidget(folders)

        diag = QGroupBox("Tanılama")
        dv = QVBoxLayout(diag)
        dv.setContentsMargins(10, 12, 10, 8)
        self.audio_label = QLabel("Ses: —")
        self.audio_label.setWordWrap(True)
        self.audio_label.setProperty("role", "hint")
        dv.addWidget(self.audio_label)
        self.btn_audio = button("Ses oynatıcıyı sına")
        self.btn_audio.clicked.connect(self.check_audio)
        dv.addWidget(self.btn_audio)
        self.btn_about = button("Hakkında")
        self.btn_about.clicked.connect(self.open_about)
        dv.addWidget(self.btn_about)
        layout.addWidget(diag)
        layout.addStretch(1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_wrap(page))

    def load_preview_quality(self, value: str) -> None:
        index = self.preview_combo.findData(value)
        self.preview_combo.setCurrentIndex(max(0, index))
        self.preview_combo.currentIndexChanged.connect(
            lambda *_: self.preview_quality_changed.emit(
                self.preview_combo.currentData() or "standard"))

    def clear_preview_cache(self) -> int:
        """Önizleme proxy'lerini siler; kaç dosya silindiğini yazar."""
        from ..core.preview_video import preview_dir

        removed = 0
        folder = preview_dir()
        for path in folder.glob("*.mp4"):
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
        for path in folder.glob("*.part.mp4"):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                # Windows: başka süreç (ffmpeg/oynatıcı) dosyayı tutuyor
                # olabilir; temizlik asla çökertmez.
                pass
        self.cache_label.setText(f"{removed} önizleme dosyası silindi.")
        return removed

    def set_cache_label(self, text: str) -> None:
        self.cache_label.setText(text)

    def set_summary(self, keys: str, paths: str, audio: str) -> None:
        self.keys_label.setText(keys)
        self.paths_label.setText(paths)
        self.audio_label.setText(audio)


__all__ = ["ContentPanel", "LookPanel", "MusicPanel", "DraftsPanel", "TemplatesPanel",
           "NarrationPanel", "SettingsPanel", "SectionPanel", "hint", "caption", "button",
           "form", "page_layout", "advanced_box", "scroll_wrap", "theme"]
