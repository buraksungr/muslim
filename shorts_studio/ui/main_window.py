"""Ana pencere: düzenleyici, önizleme, kuyruk, render ve proje yönetimi."""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox,
    QFileDialog, QFormLayout, QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QScrollArea, QSizePolicy, QSlider, QSpinBox, QSplitter, QTabWidget,
    QToolButton, QVBoxLayout, QWidget,
)

from .. import APP_NAME, APP_VERSION
from ..backgrounds import procedural, store
from ..config import app_home, default_output_dir, load_settings, save_settings
from ..core.models import (
    FONT_FAMILIES, FONT_WEIGHTS, TEXT_POSITIONS, Project, VideoSpec, default_project,
)
from ..core.renderer import preview_frame
from ..services.cloudflare import CloudflareClient
from ..services.gemini import GeminiClient
from .dialogs import AboutDialog, QuranDialog, SettingsDialog, TextSuggestionDialog
from .preview import VideoPreview
from .workers import FunctionWorker, QueueWorker, RenderWorker

PREVIEW_SIZES = {"low": (540, 960), "medium": (720, 1280), "high": (1080, 1920)}


def _maqam_map() -> dict[str, str]:
    """{anahtar: görünen ad} — kütüphane kaydından makam anahtarına dönmek için."""
    from ..core.music_model import MAQAMS

    return {key: maqam.name for key, maqam in MAQAMS.items()}


# --------------------------------------------------------------------------- #
# Küçük yardımcılar
# --------------------------------------------------------------------------- #
def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setProperty("role", "hint")
    return label


def _section(text: str) -> QLabel:
    label = QLabel(text)
    label.setProperty("role", "section")
    return label


def _button(text: str, accent: bool = False, tooltip: str = "") -> QPushButton:
    btn = QPushButton(text)
    if accent:
        btn.setProperty("accent", True)
    if tooltip:
        btn.setToolTip(tooltip)
    return btn


class ColorButton(QPushButton):
    """Renk seçici + hex girişi."""

    def __init__(self, color: str, parent: QWidget | None = None):
        super().__init__(parent)
        self._color = color
        self.setFixedHeight(30)
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(self._pick)
        self._update_style()

    def _update_style(self) -> None:
        self.setText(self._color.upper())
        self.setStyleSheet(
            f"QPushButton {{ background-color:{self._color}; color:#111; font-weight:700;"
            f" border:1px solid #00000055; border-radius:7px; }}"
        )

    def color(self) -> str:
        return self._color

    def set_color(self, value: str) -> None:
        if value and value.startswith("#") and len(value) == 7:
            self._color = value.lower()
            self._update_style()

    def _pick(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._color), self, "Renk seç")
        if chosen.isValid():
            self.set_color(chosen.name())


# --------------------------------------------------------------------------- #
class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.settings = load_settings()
        self.project = default_project()
        self.index = 0
        self.project_path: Path | None = None
        self.dirty = False
        self._loading_ui = False
        self._workers: list = []
        self.render_worker: RenderWorker | QueueWorker | None = None
        self._preview_worker: FunctionWorker | None = None
        self._bg_worker: FunctionWorker | None = None
        self._started_at = 0.0
        self._queue_running = False
        self._results: list = []

        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        self.resize(1500, 950)
        self.setMinimumSize(1150, 740)
        self._build_ui()
        self._build_menu()

        # Önizleme yenileme zamanlayıcısı (yazarken sürekli render etmemek için)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(650)
        self._preview_timer.timeout.connect(self._render_preview_async)

        self._load_spec_into_ui()
        self._refresh_queue_list()
        self._set_status("Hazır. Önizlemek için “Önizle”ye basın.")
        QTimer.singleShot(300, self._render_preview_async)

    # ==================================================================== UI
    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(10, 8, 10, 6)

        splitter = QSplitter(Qt.Horizontal, central)
        root.addWidget(splitter, 1)

        # ---------------- Sol: düzenleyici ----------------
        left = QWidget()
        left.setMinimumWidth(430)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 6, 0)

        top_row = QHBoxLayout()
        self.item_label = QLabel("Video 1/1")
        self.item_label.setProperty("role", "section")
        top_row.addWidget(self.item_label)
        top_row.addStretch(1)
        self.btn_prev = QToolButton()
        self.btn_prev.setText("◀")
        self.btn_prev.setToolTip("Önceki video")
        self.btn_prev.clicked.connect(lambda: self._goto_item(-1))
        self.btn_next = QToolButton()
        self.btn_next.setText("▶")
        self.btn_next.setToolTip("Sonraki video")
        self.btn_next.clicked.connect(lambda: self._goto_item(1))
        top_row.addWidget(self.btn_prev)
        top_row.addWidget(self.btn_next)
        left_layout.addLayout(top_row)

        self.tabs = QTabWidget()
        left_layout.addWidget(self.tabs, 1)
        self._build_tab_content()
        self._build_tab_background()
        self._build_tab_text()
        self._build_tab_music()

        splitter.addWidget(left)

        # ---------------- Sağ: önizleme + render ----------------
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(6, 0, 0, 0)

        preview_box = QGroupBox("Önizleme")
        preview_layout = QVBoxLayout(preview_box)
        preview_row = QHBoxLayout()
        preview_row.addStretch(1)
        self.preview = VideoPreview()
        self.preview.setMaximumWidth(560)
        self.preview.point_added.connect(lambda *_: self._on_content_edited())
        self.preview.point_removed.connect(lambda: self._on_content_edited())
        self.preview.points_cleared.connect(lambda: self._on_content_edited())
        preview_row.addWidget(self.preview, 3)
        preview_row.addStretch(1)
        preview_layout.addLayout(preview_row, 1)
        preview_box.setMinimumHeight(300)

        preview_controls = QHBoxLayout()
        self.btn_preview = _button("Önizle", accent=True, tooltip="Seçili anın karesini oluştur (Ctrl+P)")
        self.btn_preview.clicked.connect(self._render_preview_async)
        self.ratio_slider = QSlider(Qt.Horizontal)
        self.ratio_slider.setRange(0, 100)
        self.ratio_slider.setValue(80)
        self.ratio_slider.setToolTip("Önizleme anı (videonun yüzdesi)")
        self.ratio_slider.valueChanged.connect(self._on_ratio_changed)
        self.ratio_label = QLabel("80%")
        self.ratio_label.setMinimumWidth(38)
        self.show_points = QCheckBox("Noktaları göster")
        self.show_points.setChecked(True)
        self.show_points.toggled.connect(self.preview.set_show_points)
        preview_controls.addWidget(self.btn_preview)
        preview_controls.addWidget(QLabel("An:"))
        preview_controls.addWidget(self.ratio_slider, 1)
        preview_controls.addWidget(self.ratio_label)
        preview_controls.addWidget(self.show_points)
        preview_layout.addLayout(preview_controls)
        preview_layout.addWidget(_hint(
            "Fener ışıması için tuvale sol tıklayın (sürükleyerek birden fazla nokta), "
            "sağ tık son noktayı siler."))
        right_layout.addWidget(preview_box, 1)

        # Render / kuyruk
        render_box = QGroupBox("Render ve kuyruk")
        render_layout = QVBoxLayout(render_box)

        queue_buttons = QHBoxLayout()
        self.btn_add_queue = _button("Kuyruğa ekle", tooltip="Bu videonun kopyasını kuyruğa ekler")
        self.btn_add_queue.clicked.connect(self._add_to_queue)
        self.btn_remove_queue = _button("Seçileni sil")
        self.btn_remove_queue.clicked.connect(self._remove_selected_queue)
        self.btn_dup = _button("Çoğalt")
        self.btn_dup.clicked.connect(self._duplicate_current)
        queue_buttons.addWidget(self.btn_add_queue)
        queue_buttons.addWidget(self.btn_dup)
        queue_buttons.addWidget(self.btn_remove_queue)
        render_layout.addLayout(queue_buttons)

        self.queue_list = QListWidget()
        self.queue_list.setMaximumHeight(88)
        self.queue_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.queue_list.itemDoubleClicked.connect(lambda _i: self._activate_queue_selection())
        self.queue_list.setToolTip("Çift tık: bu videoyu düzenlemek için aç")
        render_layout.addWidget(self.queue_list)

        out_row = QHBoxLayout()
        self.output_edit = QLineEdit(self.settings.get("output_dir") or str(default_output_dir()))
        out_browse = _button("Klasör…")
        out_browse.clicked.connect(self._pick_output_dir)
        out_open = _button("Aç")
        out_open.setToolTip("Çıktı klasörünü aç")
        out_open.clicked.connect(lambda: self._open_path(self.output_edit.text()))
        out_row.addWidget(QLabel("Çıktı:"))
        out_row.addWidget(self.output_edit, 1)
        out_row.addWidget(out_browse)
        out_row.addWidget(out_open)
        render_layout.addLayout(out_row)

        action_row = QHBoxLayout()
        self.btn_render = _button("Bu videoyu üret", accent=True)
        self.btn_render.clicked.connect(self._render_current)
        self.btn_render_all = _button("Kuyruğu üret")
        self.btn_render_all.clicked.connect(self._render_queue)
        self.btn_cancel = _button("İptal", tooltip="Süren render'ı durdur")
        self.btn_cancel.setProperty("danger", True)
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel_render)
        action_row.addWidget(self.btn_render, 1)
        action_row.addWidget(self.btn_render_all, 1)
        action_row.addWidget(self.btn_cancel)
        render_layout.addLayout(action_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setFormat("%p%")
        render_layout.addWidget(self.progress)

        self.render_status = QLabel("Hazır")
        self.render_status.setProperty("role", "status")
        render_layout.addWidget(self.render_status)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(86)
        self.log_view.setPlaceholderText("Render günlüğü…")
        render_layout.addWidget(self.log_view)
        right_layout.addWidget(render_box)

        splitter.addWidget(right)
        splitter.setSizes([470, 1030])
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)

        self.statusBar().showMessage("Hazır")

    # -------------------------------------------------------------- İçerik
    def _build_tab_content(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 4)

        content_box = QGroupBox("Video metni")
        form = QFormLayout(content_box)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.DontWrapRows)
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Örn. İnşirah Suresi")
        self.subtitle_edit = QLineEdit()
        self.subtitle_edit.setPlaceholderText("Örn. (94. Sure)")
        self.body_edit = QPlainTextEdit()
        self.body_edit.setPlaceholderText("Her satır ayrı yazılır…")
        self.body_edit.setMinimumHeight(180)
        form.addRow("Başlık:", self.title_edit)
        form.addRow("Alt başlık:", self.subtitle_edit)
        self.body_edit.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        form.addRow("Metin:", self.body_edit)

        dur_row = QHBoxLayout()
        self.duration_slider = QSlider(Qt.Horizontal)
        self.duration_slider.setRange(15, 20)
        self.duration_slider.setTickInterval(1)
        self.duration_slider.setTickPosition(QSlider.TicksBelow)
        self.duration_label = QLabel("17 sn")
        self.duration_label.setMinimumWidth(48)
        dur_row.addWidget(self.duration_slider, 1)
        dur_row.addWidget(self.duration_label)
        dur_widget = QWidget()
        dur_row.setContentsMargins(0, 0, 0, 0)
        dur_widget.setLayout(dur_row)
        form.addRow("Süre:", dur_widget)
        layout.addWidget(content_box)

        quran_row = QHBoxLayout()
        self.btn_quran = _button("Sure/ayet getir…", accent=False,
                                 tooltip="api.alquran.cloud üzerinden Türkçe meal (anahtarsız)")
        self.btn_quran.clicked.connect(self._open_quran)
        quran_row.addWidget(self.btn_quran)
        quran_row.addWidget(_hint("Kutsal metin yalnızca API'den alınır, yapay zekâ ile üretilmez."), 1)
        layout.addLayout(quran_row)

        meta_box = QGroupBox("Yayın metni (.txt) — başlık / açıklama / hashtag")
        meta_form = QFormLayout(meta_box)
        self.meta_title = QLineEdit()
        self.meta_title.setPlaceholderText("YouTube başlığı (boşsa video başlığı kullanılır)")
        self.meta_desc = QPlainTextEdit()
        self.meta_desc.setFixedHeight(70)
        self.meta_tags = QLineEdit()
        self.meta_tags.setPlaceholderText("#shorts #ayet #inşirah")
        meta_form.addRow("Başlık:", self.meta_title)
        meta_form.addRow("Açıklama:", self.meta_desc)
        meta_form.addRow("Hashtag:", self.meta_tags)
        gem_row = QHBoxLayout()
        self.btn_gemini = _button("Gemini ile öner", tooltip="Başlık/açıklama/hashtag önerisi (opsiyonel)")
        self.btn_gemini.clicked.connect(self._suggest_metadata)
        self.btn_bg_variants = _button("Prompt varyasyonu", tooltip="Arka plan prompt varyasyonları (opsiyonel)")
        self.btn_bg_variants.clicked.connect(self._suggest_prompts)
        gem_row.addWidget(self.btn_gemini)
        gem_row.addWidget(self.btn_bg_variants)
        gem_row.addStretch(1)
        meta_form.addRow("Gemini:", self._wrap(gem_row))
        layout.addWidget(meta_box)

        layout.addStretch(1)
        self.tabs.addTab(self._scrollable(page), "1 · İçerik")
        self._connect_content_signals()

    def _connect_content_signals(self) -> None:
        self.title_edit.textEdited.connect(self._on_content_edited)
        self.subtitle_edit.textEdited.connect(self._on_content_edited)
        self.body_edit.textChanged.connect(self._on_content_edited)
        self.duration_slider.valueChanged.connect(self._on_duration_changed)
        self.meta_title.textEdited.connect(self._on_content_edited)
        self.meta_desc.textChanged.connect(self._on_content_edited)
        self.meta_tags.textEdited.connect(self._on_content_edited)

    # ----------------------------------------------------------- Arka plan
    def _build_tab_background(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 4)

        mode_box = QGroupBox("Arka plan modu")
        mode_form = QFormLayout(mode_box)
        self.mode_combo = QComboBox()
        for key, label in (("ai", "a) Yapay zekâ — Cloudflare Workers AI (ücretsiz)"),
                           ("image", "b) Kendi görselim"),
                           ("procedural", "c) Prosedürel — internetsiz yedek")):
            self.mode_combo.addItem(label, key)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        mode_form.addRow("Mod:", self.mode_combo)
        layout.addWidget(mode_box)

        ai_box = QGroupBox("Yapay zekâ arka planı")
        ai_form = QFormLayout(ai_box)
        self.prompt_edit = QPlainTextEdit(self.settings.get("last_background_prompt", ""))
        self.prompt_edit.setFixedHeight(136)
        self.prompt_edit.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.prompt_edit.textChanged.connect(self._on_content_edited)
        ai_form.addRow("Prompt (İngilizce önerilir):", self.prompt_edit)
        prompt_buttons = QHBoxLayout()
        self.btn_default_prompt = _button("Varsayılana dön")
        self.btn_default_prompt.clicked.connect(self._restore_default_prompt)
        self.btn_generate_bg = _button("Arka planı üret", accent=True)
        self.btn_generate_bg.clicked.connect(self._generate_background)
        prompt_buttons.addWidget(self.btn_default_prompt)
        prompt_buttons.addStretch(1)
        prompt_buttons.addWidget(self.btn_generate_bg)
        ai_form.addRow(self._wrap(prompt_buttons))
        ai_form.addRow(_hint(
            "Model: @cf/black-forest-labs/flux-1-schnell · Anahtarlar Ayarlar'dan girilir. "
            "Hata/kota/çevrimdışı durumunda otomatik olarak prosedürel yedek kullanılır."))
        layout.addWidget(ai_box)

        image_box = QGroupBox("Kendi görselim")
        image_layout = QVBoxLayout(image_box)
        image_row = QHBoxLayout()
        self.image_path_edit = QLineEdit()
        self.image_path_edit.setPlaceholderText("PNG/JPG/WebP seçin")
        self.image_path_edit.editingFinished.connect(self._on_image_path_changed)
        browse_img = _button("Seç…")
        browse_img.clicked.connect(self._pick_image)
        image_row.addWidget(self.image_path_edit, 1)
        image_row.addWidget(browse_img)
        image_layout.addLayout(image_row)
        image_layout.addWidget(_hint(
            "Kare görseller 9:16'ya blur'lı yansıtma ile genişletilir. Seçtiğiniz görsel "
            "kütüphaneye kopyalanır."))
        layout.addWidget(image_box)

        proc_box = QGroupBox("Prosedürel arka plan (internetsiz)")
        proc_form = QFormLayout(proc_box)
        self.preset_combo = QComboBox()
        for key, label in procedural.PRESETS.items():
            self.preset_combo.addItem(label, key)
        self.preset_combo.currentIndexChanged.connect(self._on_content_edited)
        self.seed_spin = QSpinBox()
        self.seed_spin.setRange(0, 9999)
        self.seed_spin.setValue(94)
        self.seed_spin.valueChanged.connect(self._on_content_edited)
        proc_form.addRow("Sahne:", self.preset_combo)
        proc_form.addRow("Tohum (seed):", self.seed_spin)
        layout.addWidget(proc_box)

        gallery_box = QGroupBox("Arka plan kütüphanesi (backgrounds/)")
        gallery_layout = QVBoxLayout(gallery_box)
        self.gallery_list = QListWidget()
        self.gallery_list.setViewMode(QListWidget.IconMode)
        self.gallery_list.setIconSize(QSize(58, 103))
        self.gallery_list.setResizeMode(QListWidget.Adjust)
        self.gallery_list.setGridSize(QSize(74, 128))
        self.gallery_list.setMovement(QListWidget.Static)
        self.gallery_list.setMaximumHeight(150)
        self.gallery_list.itemDoubleClicked.connect(lambda _i: self._use_gallery_selection())
        gallery_layout.addWidget(self.gallery_list)
        gal_row = QHBoxLayout()
        self.btn_use_gallery = _button("Seçili arka planı kullan")
        self.btn_use_gallery.clicked.connect(self._use_gallery_selection)
        self.btn_refresh_gallery = _button("Yenile")
        self.btn_refresh_gallery.clicked.connect(self._refresh_gallery)
        self.btn_delete_gallery = _button("Sil")
        self.btn_delete_gallery.setProperty("danger", True)
        self.btn_delete_gallery.clicked.connect(self._delete_gallery_selection)
        gal_row.addWidget(self.btn_use_gallery, 1)
        gal_row.addWidget(self.btn_refresh_gallery)
        gal_row.addWidget(self.btn_delete_gallery)
        gallery_layout.addLayout(gal_row)
        layout.addWidget(gallery_box)

        motion_box = QGroupBox("Hareket ve efektler")
        motion_form = QFormLayout(motion_box)
        self.motion_check = QCheckBox("Ken Burns (yavaş zoom + kayma)")
        self.motion_check.setChecked(True)
        self.motion_check.toggled.connect(self._on_content_edited)
        motion_form.addRow(self.motion_check)
        self.zoom_spin = QDoubleSpinBox()
        self.zoom_spin.setRange(1.0, 1.20)
        self.zoom_spin.setSingleStep(0.01)
        self.zoom_spin.setDecimals(2)
        self.zoom_spin.setValue(1.07)
        self.zoom_spin.valueChanged.connect(self._on_content_edited)
        self.pan_spin = QDoubleSpinBox()
        self.pan_spin.setRange(-0.03, 0.03)
        self.pan_spin.setSingleStep(0.002)
        self.pan_spin.setDecimals(3)
        self.pan_spin.setValue(-0.010)
        self.pan_spin.valueChanged.connect(self._on_content_edited)
        motion_form.addRow("Zoom bitişi:", self.zoom_spin)
        motion_form.addRow("Dikey kayma:", self.pan_spin)
        self.particles_spin = QSpinBox()
        self.particles_spin.setRange(0, 80)
        self.particles_spin.setValue(26)
        self.particles_spin.valueChanged.connect(self._on_content_edited)
        motion_form.addRow("Toz parçacığı:", self.particles_spin)
        layout.addWidget(motion_box)

        audio_box = QGroupBox("Ses (opsiyonel)")
        audio_form = QFormLayout(audio_box)
        audio_row = QHBoxLayout()
        self.audio_edit = QLineEdit()
        self.audio_edit.setPlaceholderText("Ambiyans / müzik dosyası (mp3, wav…)")
        self.audio_edit.editingFinished.connect(self._on_content_edited)
        audio_browse = _button("Seç…")
        audio_browse.clicked.connect(self._pick_audio)
        audio_clear = _button("Kaldır")
        audio_clear.clicked.connect(self._clear_audio)
        audio_row.addWidget(self.audio_edit, 1)
        audio_row.addWidget(audio_browse)
        audio_row.addWidget(audio_clear)
        audio_form.addRow("Dosya:", self._wrap(audio_row))
        self.volume_slider = QSlider(Qt.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(45)
        self.volume_label = QLabel("45%")
        self.volume_slider.valueChanged.connect(self._on_volume_changed)
        vol_row = QHBoxLayout()
        vol_row.addWidget(self.volume_slider, 1)
        vol_row.addWidget(self.volume_label)
        audio_form.addRow("Ses düzeyi:", self._wrap(vol_row))
        audio_form.addRow(_hint("Videoya 1 sn fade-in / 1 sn fade-out ile karıştırılır."))
        layout.addWidget(audio_box)

        layout.addStretch(1)
        self.tabs.addTab(self._scrollable(page), "2 · Arka Plan")

    # ---------------------------------------------------------------- Yazı
    def _build_tab_text(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 4)

        style_box = QGroupBox("Yazı stili")
        form = QFormLayout(style_box)
        self.font_combo = QComboBox()
        for key, label in FONT_FAMILIES.items():
            self.font_combo.addItem(label, key)
        self.font_combo.currentIndexChanged.connect(self._on_content_edited)
        self.weight_combo = QComboBox()
        for key, label in FONT_WEIGHTS.items():
            self.weight_combo.addItem(label, key)
        self.weight_combo.currentIndexChanged.connect(self._on_content_edited)
        form.addRow("Font:", self.font_combo)
        form.addRow("Ağırlık:", self.weight_combo)

        self.color_button = ColorButton("#F3E4C2")
        self.color_button.clicked.connect(lambda: self._on_content_edited())
        self.accent_button = ColorButton("#C9A227")
        self.accent_button.clicked.connect(lambda: self._on_content_edited())
        color_row = QHBoxLayout()
        color_row.addWidget(QLabel("Metin:"))
        color_row.addWidget(self.color_button, 1)
        color_row.addWidget(QLabel("Süs:"))
        color_row.addWidget(self.accent_button, 1)
        form.addRow("Renkler:", self._wrap(color_row))

        self.title_size_spin = self._size_spin(74, 20, 160)
        self.sub_size_spin = self._size_spin(44, 16, 120)
        self.body_size_spin = self._size_spin(52, 20, 120)
        form.addRow("Başlık boyutu:", self.title_size_spin)
        form.addRow("Alt başlık boyutu:", self.sub_size_spin)
        form.addRow("Metin boyutu:", self.body_size_spin)

        self.position_combo = QComboBox()
        for key, label in TEXT_POSITIONS.items():
            self.position_combo.addItem(label, key)
        self.position_combo.currentIndexChanged.connect(self._on_content_edited)
        self.align_combo = QComboBox()
        for key, label in (("center", "Ortalı"), ("left", "Sola dayalı"), ("right", "Sağa dayalı")):
            self.align_combo.addItem(label, key)
        self.align_combo.currentIndexChanged.connect(self._on_content_edited)
        form.addRow("Konum:", self.position_combo)
        form.addRow("Hizalama:", self.align_combo)
        layout.addWidget(style_box)

        opts_box = QGroupBox("Daktilo ve okunabilirlik")
        opts_form = QFormLayout(opts_box)
        self.panel_check = QCheckBox("Yarı saydam koyu panel")
        self.panel_check.toggled.connect(self._on_content_edited)
        self.shadow_check = QCheckBox("Metin gölgesi")
        self.shadow_check.toggled.connect(self._on_content_edited)
        self.ornament_check = QCheckBox("Süs çizgileri / ornament")
        self.ornament_check.toggled.connect(self._on_content_edited)
        self.cursor_check = QCheckBox("İmleç")
        self.cursor_check.toggled.connect(self._on_content_edited)
        opts_form.addRow(self.panel_check)
        opts_form.addRow(self.shadow_check)
        opts_form.addRow(self.ornament_check)
        opts_form.addRow(self.cursor_check)

        self.panel_strength = QSlider(Qt.Horizontal)
        self.panel_strength.setRange(0, 90)
        self.panel_strength.setValue(55)
        self.panel_strength.valueChanged.connect(self._on_content_edited)
        self.panel_label = QLabel("55%")
        ps_row = QHBoxLayout()
        ps_row.addWidget(self.panel_strength, 1)
        ps_row.addWidget(self.panel_label)
        opts_form.addRow("Panel yoğunluğu:", self._wrap(ps_row))

        self.done_ratio = QSlider(Qt.Horizontal)
        self.done_ratio.setRange(50, 90)
        self.done_ratio.setValue(75)
        self.done_ratio.valueChanged.connect(self._on_content_edited)
        self.done_label = QLabel("75%")
        dr_row = QHBoxLayout()
        dr_row.addWidget(self.done_ratio, 1)
        dr_row.addWidget(self.done_label)
        opts_form.addRow("Yazı bitiş anı:", self._wrap(dr_row))
        opts_form.addRow(_hint(
            "Yazma hızı süreye göre otomatik hesaplanır: tüm metin bu oranda biter, "
            "son 1 saniyede yumuşakça kararır. Her harf ~0,15 sn içinde belirir."))
        layout.addWidget(opts_box)

        layout.addStretch(1)
        self.tabs.addTab(self._scrollable(page), "3 · Yazı")

    # --------------------------------------------------------------- Müzik
    def _build_tab_music(self) -> None:
        """4 · Müzik — her video için ayrı: yerleşik üretim / Lyria / kütüphane / yok."""
        from ..core.music_model import BASE_NOTE_LABELS, MAQAM_CHOICES, MOODS, MUSIC_MODES

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 4)

        mode_box = QGroupBox("Müzik kaynağı (bu video için)")
        mode_form = QFormLayout(mode_box)
        self.music_mode = QComboBox()
        for key, label in MUSIC_MODES.items():
            mark = "  ·  deneysel" if key == "ai" else ""
            self.music_mode.addItem(f"{label}{mark}", key)
        self.music_mode.currentIndexChanged.connect(self._on_music_mode_changed)
        mode_form.addRow("Mod:", self.music_mode)
        self.music_hint = _hint("")
        mode_form.addRow(self.music_hint)
        layout.addWidget(mode_box)

        # --- a) yerleşik üretici ---
        self.builtin_box = QGroupBox("Yerleşik üretici — internetsiz, telifsiz, sözsüz")
        bform = QFormLayout(self.builtin_box)
        self.maqam_combo = QComboBox()
        for key, name in MAQAM_CHOICES.items():
            self.maqam_combo.addItem(name, key)
        self.maqam_combo.currentIndexChanged.connect(self._on_music_edited)
        bform.addRow("Makam:", self.maqam_combo)

        self.base_note_combo = QComboBox()
        for key, label in BASE_NOTE_LABELS.items():
            self.base_note_combo.addItem(label, key)
        self.base_note_combo.currentIndexChanged.connect(self._on_music_edited)
        bform.addRow("Karar (baz ses):", self.base_note_combo)

        self.mood_combo = QComboBox()
        for key, meta in MOODS.items():
            self.mood_combo.addItem(meta["label"], key)
        self.mood_combo.currentIndexChanged.connect(self._on_music_edited)
        bform.addRow("Duygu:", self.mood_combo)

        seed_row = QHBoxLayout()
        self.music_seed = QSpinBox()
        self.music_seed.setRange(0, 999999)
        self.music_seed.setValue(94)
        self.music_seed.valueChanged.connect(self._on_music_edited)
        seed_rand = _button("Rastgele")
        seed_rand.clicked.connect(
            lambda: self.music_seed.setValue(int(np.random.randint(0, 999999))))
        seed_row.addWidget(self.music_seed, 1)
        seed_row.addWidget(seed_rand)
        bform.addRow("Tohum (seed):", self._wrap(seed_row))

        self.percussion_check = QCheckBox("Çok hafif def/bendir ritmi (~50–60 BPM)")
        self.percussion_check.setChecked(True)
        self.percussion_check.toggled.connect(self._on_music_edited)
        bform.addRow(self.percussion_check)

        gen_row = QHBoxLayout()
        self.btn_music_generate = _button("♪ Müzik üret", accent=True)
        self.btn_music_generate.setToolTip(
            "Seçili makam/duygu/tohumla müzik üretir ve kütüphaneye kaydeder")
        self.btn_music_generate.clicked.connect(self._generate_music)
        self.btn_music_preview_toggle = _button("▶ Ön dinle")
        self.btn_music_preview_toggle.clicked.connect(self._toggle_music_preview)
        gen_row.addWidget(self.btn_music_generate, 1)
        gen_row.addWidget(self.btn_music_preview_toggle)
        bform.addRow(self._wrap(gen_row))
        bform.addRow(_hint(
            "Ney benzeri solo + drone (karar & beşli) + uzun yumuşak yankı. "
            "Perdeler cent cinsinden (dörtte bir ses dahil), 12-TET'e yuvarlanmaz. "
            "Aynı tohum her zaman aynı müziği verir."))
        layout.addWidget(self.builtin_box)

        # --- b) Lyria ---
        self.ai_box = QGroupBox("Yapay zekâ — Lyria RealTime (deneysel, mevcut Gemini anahtarı)")
        aform = QFormLayout(self.ai_box)
        self.lyria_prompt = QPlainTextEdit()
        self.lyria_prompt.setPlainText("sufi ney, ambient, meditative, instrumental, "
                                       "no vocals, slow, reverb")
        self.lyria_prompt.setMaximumHeight(74)
        self.lyria_prompt.textChanged.connect(self._on_music_edited)
        aform.addRow("Prompt (ağırlıklı):", self.lyria_prompt)
        from ..services import lyria

        self.lyria_note = _hint(lyria.availability_note() + " Ek API anahtarı gerekmez.")
        aform.addRow(self.lyria_note)
        self.btn_lyria_generate = _button("Yapay zekâ müziği üret (deneysel)")
        self.btn_lyria_generate.clicked.connect(self._generate_ai_music)
        aform.addRow(self.btn_lyria_generate)
        layout.addWidget(self.ai_box)

        # --- c) kütüphane / kendi dosyam ---
        self.library_box = QGroupBox("Müzik kütüphanesi / kendi dosyam")
        lform = QVBoxLayout(self.library_box)
        self.music_list = QListWidget()
        self.music_list.setMinimumHeight(150)
        self.music_list.currentItemChanged.connect(self._on_track_selected)
        lform.addWidget(self.music_list)
        lib_row = QHBoxLayout()
        self.btn_music_use = _button("Bu müziği kullan")
        self.btn_music_use.clicked.connect(self._use_selected_track)
        self.btn_music_lib_preview = _button("▶ Ön dinle")
        self.btn_music_lib_preview.clicked.connect(self._toggle_music_preview)
        self.btn_music_import = _button("Dosyadan ekle…")
        self.btn_music_import.setToolTip("mp3, wav, ogg, m4a — kütüphaneye kopyalanır")
        self.btn_music_import.clicked.connect(self._import_music_file)
        self.btn_music_delete = _button("Sil", tooltip="Seçili müziği kütüphaneden sil")
        self.btn_music_delete.setProperty("danger", True)
        self.btn_music_delete.clicked.connect(self._delete_music_track)
        lib_row.addWidget(self.btn_music_use, 1)
        lib_row.addWidget(self.btn_music_lib_preview)
        lib_row.addWidget(self.btn_music_import)
        lib_row.addWidget(self.btn_music_delete)
        lform.addLayout(lib_row)
        lform.addWidget(_hint(
            "Kendi müziğinizi kullanırsanız telif sorumluluğu size aittir. "
            "Süre video süresine kırpılır/döngüye alınır, dikiş duyulmaz."))
        layout.addWidget(self.library_box)

        # --- ortak: ses düzeyi ---
        mix_box = QGroupBox("Müzik ses düzeyi")
        mform = QFormLayout(mix_box)
        self.music_volume = QSlider(Qt.Horizontal)
        self.music_volume.setRange(0, 100)
        self.music_volume.setValue(22)
        self.music_volume_label = QLabel("22%")
        self.music_volume.valueChanged.connect(self._on_music_volume_changed)
        mvol_row = QHBoxLayout()
        mvol_row.addWidget(self.music_volume, 1)
        mvol_row.addWidget(self.music_volume_label)
        mform.addRow("Seviye:", self._wrap(mvol_row))
        mform.addRow(_hint(
            "Varsayılan çok alçaktır: yazıyı ve atmosferi bastırmaz. "
            "Her videoda 1 sn fade-in / 1,5 sn fade-out uygulanır."))
        layout.addWidget(mix_box)

        layout.addStretch(1)
        self.tabs.addTab(self._scrollable(page), "4 · Müzik")
        self._refresh_music_list()

    # ---------------------------------------------------------- müzik yardımcıları
    def _current_track(self):
        from ..core.music_library import load_catalog

        item = self.music_list.currentItem() if hasattr(self, "music_list") else None
        if item is None:
            return None
        track_id = item.data(Qt.UserRole)
        for track in load_catalog():
            if track.id == track_id:
                return track
        return None

    def _refresh_music_list(self) -> None:
        from ..core.music_library import load_catalog

        if not hasattr(self, "music_list"):
            return
        current = self._current_track()
        self.music_list.blockSignals(True)
        self.music_list.clear()
        for track in load_catalog():
            item = QListWidgetItem(track.label())
            item.setData(Qt.UserRole, track.id)
            icon = {"builtin": "♪", "ai": "✦", "file": "📁"}.get(track.source, "♪")
            item.setText(f"{icon}  {item.text()}")
            self.music_list.addItem(item)
            if current and track.id == current.id:
                self.music_list.setCurrentItem(item)
        self.music_list.blockSignals(False)

    def _on_track_selected(self, *_args) -> None:
        track = self._current_track()
        if track is not None:
            self._set_status(f"Seçili müzik: {track.label()}")

    def _on_music_mode_changed(self, *_args) -> None:
        mode = self.music_mode.currentData() if hasattr(self, "music_mode") else "builtin"
        self.builtin_box.setVisible(mode == "builtin")
        self.ai_box.setVisible(mode == "ai")
        self.library_box.setVisible(mode in ("library", "builtin", "ai"))
        hints = {
            "builtin": "Ücretsiz, internetsiz. Sadece enstrümantal; telifsiz.",
            "ai": "Lyria RealTime deneysel bir modeldir; erişim garanti değildir. "
                  "Erişim yoksa yerleşik üreticiye düşülür.",
            "library": "Kütüphaneden seçin veya kendi dosyanızı ekleyin.",
            "none": "Video sessiz (müzik yok) üretilir.",
        }
        self.music_hint.setText(hints.get(mode, ""))
        self._on_music_edited()

    def _on_music_volume_changed(self, value: int) -> None:
        if hasattr(self, "music_volume_label"):
            self.music_volume_label.setText(f"{value}%")
        self._on_music_edited()

    def _on_music_edited(self, *_args) -> None:
        if getattr(self, "_loading_ui", False):
            return
        self._collect_spec()
        self.dirty = True
        self._set_window_title()

    def _music_spec_values(self, spec=None):
        """UI'daki müzik alanlarını mevcut spec'e yazar (eller)."""
        spec = spec or self.spec
        music = spec.music
        music.mode = self.music_mode.currentData() or "builtin"
        music.maqam = self.maqam_combo.currentData() or "huseyni"
        music.base_note = self.base_note_combo.currentData() or "D"
        music.mood = self.mood_combo.currentData() or "sakin"
        music.seed = int(self.music_seed.value())
        music.percussion = self.percussion_check.isChecked()
        music.volume = self.music_volume.value() / 100.0
        music.fade_in = 1.0
        music.fade_out = 1.5
        if music.mode == "ai":
            music.title = music.title or "Lyria RealTime"
        return music

    def _generate_music(self) -> None:
        """Yerleşik üretici ile müzik üret → kütüphaneye kaydet."""
        from ..core.music_builtin import generate_music

        music = self._music_spec_values()
        duration = float(self.duration_slider.value())
        self.btn_music_generate.setEnabled(False)
        self._set_status("Müzik üretiliyor (yerleşik)…")

        def job(ctx):
            ctx.progress(20.0, "Sentezleniyor…")
            audio, sr = generate_music(music, duration, seed=music.seed)
            from ..core.music_library import save_generated

            track = save_generated(audio, sr, spec=music)
            return track, audio, sr

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(self._on_music_generated)
        worker.failed.connect(lambda msg: self._music_failed("Müzik üretilemedi", msg))
        worker.finished.connect(lambda: self.btn_music_generate.setEnabled(True))
        self._workers.append(worker)
        worker.start()

    def _on_music_generated(self, payload) -> None:
        track, audio, sr = payload
        self._refresh_music_list()
        # üretilen müziği otomatik seç ve kullan
        for row in range(self.music_list.count()):
            item = self.music_list.item(row)
            if item.data(Qt.UserRole) == track.id:
                self.music_list.setCurrentItem(item)
                break
        self._apply_track_to_spec(track)
        self._play_audio(audio, sr)
        self._set_status(f"✓ Müzik hazır: {track.label()} → {track.path.name}")

    def _generate_ai_music(self) -> None:
        """Lyria ile deneysel üretim; başarısızsa yerleşik üreticiye düşer."""
        from ..services import lyria

        if not self.settings.get("gemini_api_key", ""):
            QMessageBox.information(
                self, "Gemini anahtarı gerekli",
                "Lyria mevcut Gemini anahtarını kullanır (ek anahtar gerekmez).\n"
                "Ayarlar → API Anahtarları bölümünden girin ya da yerleşik üreticiyi kullanın.")
            return
        prompt = self.lyria_prompt.toPlainText().strip() or lyria.DEFAULT_PROMPTS[0]
        duration = float(self.duration_slider.value())
        key = self.settings.get("gemini_api_key", "")
        music = self._music_spec_values()
        self.btn_lyria_generate.setEnabled(False)
        self._set_status("Lyria müziği isteniyor (deneysel)…")

        def job(ctx):
            ctx.progress(10.0, "Lyria bağlanıyor…")
            from ..core.music_model import mood_of

            result = lyria.generate(prompt, duration, api_key=key,
                                    bpm=int(mood_of(music)["bpm"]))
            from ..core.music_builtin import apply_reverb, normalize
            from ..core.music_library import save_ai_audio

            audio = normalize(apply_reverb(result.audio, result.sample_rate, mix=0.25))
            track = save_ai_audio(audio, result.sample_rate, prompt=result.prompt,
                                  duration=duration)
            return track, audio, result.sample_rate, ""

        def fallback(reason: str):
            self._set_status("Lyria kullanılamadı — yerleşik üreticiye geçildi")
            self._log(f"Lyria: {reason}")
            QMessageBox.information(
                self, "Lyria kullanılamıyor",
                f"{reason}\n\nYerleşik üretici (internetsiz, telifsiz) ile devam ediliyor.")
            self.music_mode.setCurrentIndex(max(0, self.music_mode.findData("builtin")))
            self._generate_music()

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(self._on_ai_music_ok)
        worker.failed.connect(fallback)
        worker.finished.connect(lambda: self.btn_lyria_generate.setEnabled(True))
        self._workers.append(worker)
        worker.start()

    def _on_ai_music_ok(self, payload) -> None:
        track, audio, sr, _note = payload
        self._on_music_generated((track, audio, sr))

    def _maqam_map(self):
        return _maqam_map()

    def _music_failed(self, title: str, message: str) -> None:
        first = message.splitlines()[0] if message else "bilinmeyen hata"
        self._log(f"{title}: {first}")
        self._set_status(f"{title}: {first}")
        QMessageBox.warning(self, title, first)

    def _apply_track_to_spec(self, track) -> None:
        music = self.spec.music
        music.path = str(track.path)
        music.title = track.title
        music.source = track.describe()
        if track.source == "builtin":
            if track.maqam:
                for key, maqam in _maqam_map().items():
                    if maqam.lower() == str(track.maqam).lower():
                        music.maqam = key
                        break
            music.seed = int(track.seed or music.seed)
        music.mode = "library" if track.source == "file" else music.mode
        if track.source == "ai":
            music.mode = "library"          # üretilmiş dosya olarak kullan
            music.title = track.title or "Lyria RealTime"
        self._on_music_edited()

    def _use_selected_track(self) -> None:
        track = self._current_track()
        if track is None:
            QMessageBox.information(self, "Müzik", "Önce kütüphaneden bir müzik seçin.")
            return
        self._apply_track_to_spec(track)
        self._set_status(f"Müzik kullanılacak: {track.label()}")

    def _import_music_file(self) -> None:
        from ..core.music_library import import_file

        exts = " *.mp3 *.wav *.ogg *.m4a *.aac *.flac *.opus"
        path, _ = QFileDialog.getOpenFileName(
            self, "Müzik dosyası seç", "", f"Ses dosyaları ({exts.strip()})")
        if not path:
            return
        try:
            track = import_file(path)
        except (OSError, FileNotFoundError) as exc:
            QMessageBox.warning(self, "Müzik eklenemedi", str(exc))
            return
        self._refresh_music_list()
        self._set_status(f"Kütüphaneye eklendi: {track.title} — telif sorumluluğu sizde.")

    def _delete_music_track(self) -> None:
        from ..core.music_library import remove_track

        track = self._current_track()
        if track is None:
            return
        if QMessageBox.question(
                self, "Müziği sil", f"“{track.title or track.filename}” silinsin mi?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        remove_track(track.id)
        self._refresh_music_list()
        self._set_status("Müzik kütüphaneden silindi.")

    # ---------------------------------------------------------- ön dinleme
    def _play_audio(self, audio, sample_rate: int) -> None:
        """Üretilen diziyi geçici WAV'a yazıp çalar (Qt Multimedia varsa)."""
        import tempfile

        from ..core.music_library import write_wav

        path = Path(tempfile.gettempdir()) / "shorts_studio_preview.wav"
        try:
            write_wav(path, audio, sample_rate)
        except OSError as exc:
            self._set_status(f"Ön dinleme dosyası yazılamadı: {exc}")
            return
        self._play_file(path)

    def _play_file(self, path: Path) -> None:
        """Ön dinleme. Qt Multimedia yoksa/ses aygıtı yoksa sessizce atlar.

        Not: QMediaPlayer oluşturmak ses aygıtı yoksa (başsız CI, sanal makine)
        bloke edebilir; bu yüzden hatalar yutulur ve yalnızca dosya yolu gösterilir.
        """
        if not self.settings.get("music_preview_sound", True):
            self._set_status(f"Ön dinleme dosyası: {path}")
            return
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        except ImportError:
            self._set_status(f"Qt Multimedia yok — dosyayı kendiniz açabilirsiniz: {path}")
            return
        if getattr(self, "_player", None) is None:
            try:
                self._player = QMediaPlayer(self)
                self._audio_out = QAudioOutput(self)
                self._audio_out.setVolume(0.85)
                self._player.setAudioOutput(self._audio_out)
            except Exception as exc:  # noqa: BLE001 - ses aygıtı yok (başsız ortam)
                self._player = None
                self._audio_out = None
                self._log(f"Ön dinleme başlatılamadı: {exc}")
                self._set_status(f"Ön dinleme kullanılamıyor — dosya: {path}")
                return
        self._player.stop()
        self._player.setSource(QUrl.fromLocalFile(str(path)))
        self._player.play()
        self._set_status(f"Ön dinleme: {Path(path).name}")

    def _toggle_music_preview(self) -> None:
        """Üretilmiş/seçilmiş müziği ön dinlet (yoksa üretir)."""
        track = self._current_track()
        if track is not None and track.exists:
            self._play_file(track.path)
            return
        music = self._music_spec_values()
        from ..core.music_builtin import generate_music

        duration = float(self.duration_slider.value())
        audio, sr = generate_music(music, duration, seed=music.seed)
        self._play_audio(audio, sr)

    def _size_spin(self, value: int, low: int, high: int) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(low, high)
        spin.setValue(value)
        spin.valueChanged.connect(self._on_content_edited)
        return spin

    @staticmethod
    def _wrap(layout) -> QWidget:
        w = QWidget()
        layout.setContentsMargins(0, 0, 0, 0)
        w.setLayout(layout)
        return w

    @staticmethod
    def _scrollable(page: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(page)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        page.setMinimumWidth(0)
        page.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        return area

    # -------------------------------------------------------------- menü
    def _build_menu(self) -> None:
        bar = self.menuBar()

        m_project = bar.addMenu("&Proje")
        act_new = QAction("Yeni proje", self, shortcut=QKeySequence.New)
        act_new.triggered.connect(self._new_project)
        act_open = QAction("Proje aç…", self, shortcut=QKeySequence.Open)
        act_open.triggered.connect(self._open_project)
        act_save = QAction("Kaydet", self, shortcut=QKeySequence.Save)
        act_save.triggered.connect(self._save_project)
        act_save_as = QAction("Farklı kaydet…", self, shortcut=QKeySequence.SaveAs)
        act_save_as.triggered.connect(lambda: self._save_project(save_as=True))
        act_quit = QAction("Çıkış", self, shortcut=QKeySequence.Quit)
        act_quit.triggered.connect(self.close)
        for act in (act_new, act_open, None, act_save, act_save_as, None, act_quit):
            if act is None:
                m_project.addSeparator()
            else:
                m_project.addAction(act)

        m_tools = bar.addMenu("&Araçlar")
        act_settings = QAction("Ayarlar / API anahtarları…", self, shortcut="Ctrl+,")
        act_settings.triggered.connect(self._open_settings)
        act_quran = QAction("Sure/ayet getir…", self, shortcut="Ctrl+Q")
        act_quran.triggered.connect(self._open_quran)
        act_gallery = QAction("backgrounds klasörünü aç", self)
        act_gallery.triggered.connect(lambda: self._open_path(store.gallery_root()))
        m_tools.addAction(act_settings)
        m_tools.addAction(act_quran)
        m_tools.addAction(act_gallery)

        m_help = bar.addMenu("&Yardım")
        act_about = QAction("Hakkında", self)
        act_about.triggered.connect(lambda: AboutDialog(self).exec())
        m_help.addAction(act_about)

        # Kısayollar
        act_preview = QAction(self)
        act_preview.setShortcut(QKeySequence("Ctrl+P"))
        act_preview.triggered.connect(self._render_preview_async)
        self.addAction(act_preview)
        act_render = QAction(self)
        act_render.setShortcut(QKeySequence("Ctrl+R"))
        act_render.triggered.connect(self._render_current)
        self.addAction(act_render)

    # ============================================================ model <-> UI
    @property
    def spec(self) -> VideoSpec:
        return self.project.items[self.index]

    def _load_spec_into_ui(self) -> None:
        self._loading_ui = True
        try:
            spec = self.spec
            text = spec.text
            self.title_edit.setText(text.title)
            self.subtitle_edit.setText(text.subtitle)
            self.body_edit.setPlainText(text.body)
            self.duration_slider.setValue(int(round(spec.duration)))
            self.duration_label.setText(f"{int(round(spec.duration))} sn")
            self.meta_title.setText(spec.overlay.title)
            self.meta_desc.setPlainText(spec.overlay.description)
            self.meta_tags.setText(" ".join(spec.overlay.hashtags))

            idx = self.mode_combo.findData(spec.background.mode)
            self.mode_combo.setCurrentIndex(max(0, idx))
            self.prompt_edit.setPlainText(spec.background.prompt)
            self.image_path_edit.setText(spec.background.image_path)
            idx = self.preset_combo.findData(spec.background.procedural_preset)
            self.preset_combo.setCurrentIndex(max(0, idx))
            self.seed_spin.setValue(int(spec.background.seed or 94))

            motion = spec.motion
            self.motion_check.setChecked(motion.enabled)
            self.zoom_spin.setValue(motion.zoom_end)
            self.pan_spin.setValue(motion.pan_y)
            self.particles_spin.setValue(motion.particles)

            idx = self.font_combo.findData(text.font_family)
            self.font_combo.setCurrentIndex(max(0, idx))
            idx = self.weight_combo.findData(text.font_weight)
            self.weight_combo.setCurrentIndex(max(0, idx))
            self.color_button.set_color(text.color)
            self.accent_button.set_color(text.accent_color)
            self.title_size_spin.setValue(text.title_size)
            self.sub_size_spin.setValue(text.subtitle_size)
            self.body_size_spin.setValue(text.body_size)
            idx = self.position_combo.findData(text.position)
            self.position_combo.setCurrentIndex(max(0, idx))
            idx = self.align_combo.findData(text.align)
            self.align_combo.setCurrentIndex(max(0, idx))
            self.panel_check.setChecked(text.panel)
            self.shadow_check.setChecked(text.shadow)
            self.ornament_check.setChecked(text.ornament)
            self.cursor_check.setChecked(text.cursor)
            self.panel_strength.setValue(int(round(text.panel_strength * 100)))
            self.panel_label.setText(f"{int(round(text.panel_strength * 100))}%")
            self.done_ratio.setValue(int(round(text.done_ratio * 100)))
            self.done_label.setText(f"{int(round(text.done_ratio * 100))}%")

            self.audio_edit.setText(spec.audio.path)
            self.volume_slider.setValue(int(round(spec.audio.volume * 100)))
            self.volume_label.setText(f"{int(round(spec.audio.volume * 100))}%")

            music = spec.music
            idx = self.music_mode.findData(music.mode)
            self.music_mode.setCurrentIndex(max(0, idx))
            idx = self.maqam_combo.findData(music.maqam)
            self.maqam_combo.setCurrentIndex(max(0, idx))
            idx = self.base_note_combo.findData(music.base_note)
            self.base_note_combo.setCurrentIndex(max(0, idx))
            idx = self.mood_combo.findData(music.mood)
            self.mood_combo.setCurrentIndex(max(0, idx))
            self.music_seed.setValue(int(music.seed))
            self.percussion_check.setChecked(bool(music.percussion))
            self.music_volume.setValue(int(round(music.volume * 100)))
            self.music_volume_label.setText(f"{int(round(music.volume * 100))}%")
            self._on_music_mode_changed()
            self.preview.set_glow_points(spec.background.glow_points)

            self._update_mode_visibility()
            self.item_label.setText(f"Video {self.index + 1}/{len(self.project.items)} · {spec.display_name}")
            self._set_window_title()
        finally:
            self._loading_ui = False

    def _collect_spec(self) -> VideoSpec:
        """UI değerlerini mevcut spec'e yazar."""
        spec = self.spec
        spec.text.title = self.title_edit.text()
        spec.text.subtitle = self.subtitle_edit.text()
        spec.text.body = self.body_edit.toPlainText()
        spec.duration = float(self.duration_slider.value())
        spec.overlay.title = self.meta_title.text()
        spec.overlay.description = self.meta_desc.toPlainText()
        spec.overlay.hashtags = [t for t in self.meta_tags.text().replace(",", " ").split() if t]

        spec.background.mode = self.mode_combo.currentData()
        spec.background.prompt = self.prompt_edit.toPlainText().strip()
        spec.background.image_path = self.image_path_edit.text().strip()
        spec.background.procedural_preset = self.preset_combo.currentData()
        spec.background.seed = int(self.seed_spin.value())
        spec.background.glow_points = self.preview.glow_points()

        spec.motion.enabled = self.motion_check.isChecked()
        spec.motion.zoom_end = float(self.zoom_spin.value())
        spec.motion.pan_y = float(self.pan_spin.value())
        spec.motion.particles = int(self.particles_spin.value())

        text = spec.text
        text.font_family = self.font_combo.currentData()
        text.font_weight = self.weight_combo.currentData()
        text.color = self.color_button.color()
        text.accent_color = self.accent_button.color()
        text.title_size = self.title_size_spin.value()
        text.subtitle_size = self.sub_size_spin.value()
        text.body_size = self.body_size_spin.value()
        text.position = self.position_combo.currentData()
        text.align = self.align_combo.currentData()
        text.panel = self.panel_check.isChecked()
        text.shadow = self.shadow_check.isChecked()
        text.ornament = self.ornament_check.isChecked()
        text.cursor = self.cursor_check.isChecked()
        text.panel_strength = self.panel_strength.value() / 100.0
        text.done_ratio = self.done_ratio.value() / 100.0

        spec.audio.path = self.audio_edit.text().strip()
        spec.audio.volume = self.volume_slider.value() / 100.0
        self._music_spec_values(spec)
        spec.validate()
        return spec

    def _on_content_edited(self, *_args) -> None:
        if self._loading_ui:
            return
        self._collect_spec()
        self.dirty = True
        self._set_window_title()
        self._preview_timer.start()
        self._refresh_queue_list_labels()

    def _on_duration_changed(self, value: int) -> None:
        self.duration_label.setText(f"{value} sn")
        self._on_content_edited()

    def _on_volume_changed(self, value: int) -> None:
        self.volume_label.setText(f"{value}%")
        self._on_content_edited()

    def _on_ratio_changed(self, value: int) -> None:
        self.ratio_label.setText(f"{value}%")

    def _on_mode_changed(self, *_args) -> None:
        self._update_mode_visibility()
        self._on_content_edited()

    def _update_mode_visibility(self) -> None:
        mode = self.mode_combo.currentData()
        # Kutuları pasifleştir ama gizleme (kullanıcı anahtarları görsün)
        for widget in (self.prompt_edit, self.btn_generate_bg, self.btn_default_prompt,
                       self.btn_bg_variants):
            widget.setEnabled(True)
        self.image_path_edit.setEnabled(True)
        if mode == "ai":
            self.image_path_edit.setPlaceholderText("Üretilen/seçilen AI arka planı (otomatik dolar)")
        else:
            self.image_path_edit.setPlaceholderText("PNG/JPG/WebP seçin")

    def _set_window_title(self) -> None:
        star = " •" if self.dirty else ""
        name = self.project_path.name if self.project_path else "kaydedilmemiş proje"
        self.setWindowTitle(f"{APP_NAME} — {self.project.name} ({name}){star}")

    # ============================================================== önizleme
    def _render_preview_async(self) -> None:
        if self._preview_worker is not None and self._preview_worker.isRunning():
            return
        self._collect_spec()
        spec = self.spec.copy()
        size = PREVIEW_SIZES.get(self.settings.get("preview_quality", "medium"), (720, 1280))
        ratio = self.ratio_slider.value() / 100.0
        self.btn_preview.setEnabled(False)
        self._set_status("Önizleme oluşturuluyor…")

        fast = self.settings.get("preview_quality", "medium") != "high"

        def job(ctx):
            return preview_frame(spec, ratio, size=size, fast=fast)

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(self._on_preview_ready)
        worker.failed.connect(self._on_preview_failed)
        worker.finished.connect(lambda: self.btn_preview.setEnabled(True))
        self._preview_worker = worker
        worker.start()

    def _on_preview_ready(self, frame: np.ndarray) -> None:
        self.preview.set_frame(frame)
        self.preview.set_glow_points(self.spec.background.glow_points)
        self._set_status("Önizleme hazır")

    def _on_preview_failed(self, message: str) -> None:
        self._set_status("Önizleme başarısız: " + message.splitlines()[0])
        self._log("Önizleme hatası: " + message.splitlines()[0])

    # ================================================================ kuyruk
    def _refresh_queue_list(self) -> None:
        self.queue_list.clear()
        for i, spec in enumerate(self.project.items):
            text = f"{i + 1}. {spec.display_name} · {int(round(spec.duration))} sn"
            if spec.background.mode == "ai":
                text += " · AI"
            elif spec.background.mode == "image":
                text += " · görsel"
            else:
                text += " · prosedürel"
            if spec.audio.path:
                text += " · ses"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, spec.id)
            if i == self.index:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.queue_list.addItem(item)
        self.item_label.setText(f"Video {self.index + 1}/{len(self.project.items)} · {self.spec.display_name}")
        self.btn_prev.setEnabled(self.index > 0)
        self.btn_next.setEnabled(self.index < len(self.project.items) - 1)

    def _refresh_queue_list_labels(self) -> None:
        # Sadece etiketleri güncelle (seçim kaybolmasın)
        for i, spec in enumerate(self.project.items):
            if i < self.queue_list.count():
                item = self.queue_list.item(i)
                text = f"{i + 1}. {spec.display_name} · {int(round(spec.duration))} sn"
                if item.text() != text:
                    item.setText(text)

    def _goto_item(self, delta: int) -> None:
        new_index = max(0, min(len(self.project.items) - 1, self.index + delta))
        if new_index == self.index:
            return
        self._collect_spec()
        self.index = new_index
        self._load_spec_into_ui()
        self._refresh_queue_list()
        self._render_preview_async()

    def _add_to_queue(self) -> None:
        self._collect_spec()
        clone = self.spec.clone()
        clone.name = (clone.name or clone.text.title) + " (kopya)"
        self.project.items.append(clone)
        self.index = len(self.project.items) - 1
        self._load_spec_into_ui()
        self._refresh_queue_list()
        self.dirty = True
        self._set_status(f"Kuyruğa eklendi ({len(self.project.items)} video)")

    def _duplicate_current(self) -> None:
        self._collect_spec()
        clone = self.spec.clone()
        self.project.items.insert(self.index + 1, clone)
        self.index += 1
        self._load_spec_into_ui()
        self._refresh_queue_list()
        self.dirty = True
        self._set_window_title()

    def _remove_selected_queue(self) -> None:
        rows = sorted({self.queue_list.row(i) for i in self.queue_list.selectedItems()}, reverse=True)
        if not rows:
            rows = [self.index]
        if len(self.project.items) - len(rows) < 1:
            QMessageBox.information(self, "Kuyruk", "En az bir video kalmalı.")
            return
        for row in rows:
            del self.project.items[row]
        self.index = min(self.index, len(self.project.items) - 1)
        self._load_spec_into_ui()
        self._refresh_queue_list()
        self.dirty = True

    def _activate_queue_selection(self) -> None:
        rows = [self.queue_list.row(i) for i in self.queue_list.selectedItems()]
        if not rows:
            return
        self._collect_spec()
        self.index = rows[0]
        self._load_spec_into_ui()
        self._refresh_queue_list()
        self._render_preview_async()

    def _pick_output_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Çıktı klasörü", self.output_edit.text())
        if path:
            self.output_edit.setText(path)
            self.settings["output_dir"] = path
            try:
                save_settings(self.settings)
            except OSError:
                pass

    # ================================================================ render
    def _render_settings(self) -> dict:
        settings = dict(self.settings)
        settings["output_dir"] = self.output_edit.text().strip() or str(default_output_dir())
        settings["write_sidecar"] = self.settings.get("write_sidecar", True)
        return settings

    def _set_rendering(self, running: bool, label: str = "") -> None:
        self.btn_render.setEnabled(not running)
        self.btn_render_all.setEnabled(not running)
        self.btn_cancel.setEnabled(running)
        self.btn_add_queue.setEnabled(not running)
        self.btn_remove_queue.setEnabled(not running)
        self.btn_preview.setEnabled(not running)
        if label:
            self.render_status.setText(label)

    def _render_current(self) -> None:
        if self.render_worker is not None and self.render_worker.isRunning():
            return
        self._collect_spec()
        self._save_output_setting()
        spec = self.spec.copy()
        settings = self._render_settings()
        out_dir = settings["output_dir"]
        self._log(f"Render başlıyor: {spec.display_name} → {out_dir}")
        self.progress.setValue(0)
        self._set_rendering(True, "Render başlıyor…")
        self._started_at = time.time()

        worker = RenderWorker(spec, out_dir, settings,
                              crf=int(self.settings.get("crf", 18)),
                              preset=self.settings.get("encoder_preset", "fast"), parent=self)
        worker.progress.connect(self._on_progress)
        worker.log.connect(self._log)
        worker.preview.connect(lambda frame, _t: self.preview.set_frame(frame))
        worker.finished_ok.connect(self._on_render_done)
        worker.failed.connect(self._on_render_failed)
        worker.cancelled.connect(self._on_render_cancelled)
        worker.finished.connect(lambda: self._set_rendering(False))
        self.render_worker = worker
        self._workers.append(worker)
        worker.start()

    def _render_queue(self) -> None:
        if self.render_worker is not None and self.render_worker.isRunning():
            return
        self._collect_spec()
        self._save_output_setting()
        specs = [item.copy() for item in self.project.items]
        settings = self._render_settings()
        self._log(f"Kuyruk render: {len(specs)} video → {settings['output_dir']}")
        self.progress.setValue(0)
        self._set_rendering(True, f"Kuyruk render ({len(specs)} video)…")
        self._started_at = time.time()
        self._results = []

        worker = QueueWorker(specs, settings["output_dir"], settings,
                             crf=int(self.settings.get("crf", 18)),
                             preset=self.settings.get("encoder_preset", "fast"), parent=self)
        worker.progress.connect(self._on_progress)
        worker.log.connect(self._log)
        worker.preview.connect(lambda frame, _t: self.preview.set_frame(frame))
        worker.item_started.connect(lambda i, name: self._log(f"[{i + 1}/{len(specs)}] {name}"))
        worker.item_done.connect(self._on_queue_item_done)
        worker.all_done.connect(self._on_queue_done)
        worker.failed.connect(self._on_render_failed)
        worker.cancelled.connect(self._on_render_cancelled)
        worker.finished.connect(lambda: self._set_rendering(False))
        self.render_worker = worker
        self._workers.append(worker)
        worker.start()

    def _cancel_render(self) -> None:
        if self.render_worker is not None and self.render_worker.isRunning():
            self.render_worker.request_cancel()
            self.render_status.setText("İptal ediliyor…")
            self._log("İptal istendi")
            self.btn_cancel.setEnabled(False)

    def _on_progress(self, value: float, message: str) -> None:
        self.progress.setValue(int(max(0, min(100, value)) * 10))
        if message:
            self.render_status.setText(message)

    def _on_render_done(self, result) -> None:
        elapsed = result.elapsed
        self.progress.setValue(1000)
        self.render_status.setText(f"Bitti: {result.video_path.name} ({elapsed:.0f} sn)")
        self._log(f"✓ {result.video_path} · {result.frames} kare · {elapsed:.1f} sn")
        for warning in result.warnings:
            self._log("⚠ " + warning)
        self._set_status(f"Video hazır: {result.video_path}")
        self.dirty = False
        if result.video_path.exists():
            pixmap = QPixmap(str(result.video_path))
            _ = pixmap  # QPixmap video açamaz; sadece yol kontrolü
        if self.settings.get("auto_open_output", False):
            self._open_path(result.video_path.parent)
        if result.warnings:
            QMessageBox.information(
                self, "Video üretildi (uyarılar var)",
                f"{result.video_path}\n\n" + "\n".join(f"• {w}" for w in result.warnings)
            )

    def _on_queue_item_done(self, item) -> None:
        self._results.append(item)
        if item.error:
            self._log(f"✗ {item.spec_name}: {item.error.splitlines()[0]}")
        elif item.cancelled:
            self._log(f"⏹ {item.spec_name}: iptal")
        else:
            res = item.result
            self._log(f"✓ {res.video_path.name} · {res.elapsed:.1f} sn")

    def _on_queue_done(self, results: list) -> None:
        ok = [r for r in results if r.result is not None]
        errors = [r for r in results if r.error]
        cancelled = [r for r in results if r.cancelled]
        total_time = sum(r.result.elapsed for r in ok)
        summary = f"{len(ok)} video üretildi · {len(errors)} hata · {len(cancelled)} iptal"
        if ok:
            summary += f" · toplam {total_time:.0f} sn"
        self.render_status.setText(summary)
        self._log("Kuyruk bitti: " + summary)
        self._set_status(summary)
        if errors:
            QMessageBox.warning(self, "Kuyruk tamamlandı (hatalar var)",
                                summary + "\n\n" + "\n".join(f"• {e.spec_name}: {e.error.splitlines()[0]}" for e in errors))
        elif ok:
            QMessageBox.information(self, "Kuyruk tamamlandı", summary)
            if self.settings.get("auto_open_output", False) and ok[0].result:
                self._open_path(ok[0].result.video_path.parent)

    def _on_render_failed(self, message: str) -> None:
        self._set_rendering(False)
        self.render_status.setText("Hata: " + message.splitlines()[0])
        self._log("HATA: " + message.replace("\n", " | ")[:600])
        QMessageBox.critical(self, "Render hatası", message[:1500])

    def _on_render_cancelled(self) -> None:
        self.progress.setValue(0)
        self.render_status.setText("İptal edildi")
        self._log("Render iptal edildi")
        self._set_status("İptal edildi")

    # ============================================================ arka planlar
    def _generate_background(self) -> None:
        if self._bg_worker is not None and self._bg_worker.isRunning():
            return
        account = self.settings.get("cloudflare_account_id", "")
        token = self.settings.get("cloudflare_api_token", "")
        if not account or not token:
            answer = QMessageBox.question(
                self, "API anahtarı gerekli",
                "Yapay zekâ arka planı için Cloudflare Workers AI anahtarları gerekli.\n\n"
                "Şimdi Ayarlar'ı açmak ister misiniz?\n"
                "(Anahtarsız devam ederseniz prosedürel yedek arka plan kullanılır.)",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
            )
            if answer == QMessageBox.Yes:
                self._open_settings()
            return

        prompt = self.prompt_edit.toPlainText().strip()
        if not prompt:
            QMessageBox.information(self, "Prompt boş", "Önce bir arka plan prompt'u yazın.")
            return
        client = CloudflareClient(account, token, model=self.settings.get("cloudflare_model", ""))
        self.btn_generate_bg.setEnabled(False)
        self.render_status.setText("Arka plan üretiliyor…")
        self._log("Cloudflare Workers AI: görsel isteniyor…")

        def job(ctx):
            ctx.progress(5, "Cloudflare'a istek gönderildi…", force=True)
            image = client.generate(prompt, steps=4, ctx=ctx)
            ctx.progress(80, "Görsel kaydediliyor…", force=True)
            asset = store.save_bytes(image.data, source="ai", prompt=prompt,
                                     model="@cf/black-forest-labs/flux-1-schnell")
            return asset

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(self._on_background_ready)
        worker.failed.connect(self._on_background_failed)
        worker.finished.connect(lambda: self.btn_generate_bg.setEnabled(True))
        self._bg_worker = worker
        self._workers.append(worker)
        worker.start()

    def _on_background_ready(self, asset) -> None:
        if asset.width and asset.height and asset.width == asset.height:
            note = ("Model kare (1024×1024) görsel üretti. 9:16 için blur'lı yansıtma ile "
                    "genişletilecek; isterseniz Ayarlar'daki prompt'a “vertical composition” ekleyin.")
            self._log("⚠ " + note)
            QMessageBox.information(self, "Kare görsel", note)
        self.image_path_edit.setText(asset.path)
        idx = self.mode_combo.findData("ai")
        self.mode_combo.setCurrentIndex(max(0, idx))
        self._collect_spec()
        self._refresh_gallery()
        self.render_status.setText("Arka plan hazır")
        self._log(f"Arka plan üretildi: {asset.path}")
        self.dirty = True
        self._render_preview_async()

    def _on_background_failed(self, message: str) -> None:
        first = message.splitlines()[0]
        self.render_status.setText("Arka plan üretilemedi — yedek mod kullanılacak")
        self._log("Arka plan hatası: " + first)
        QMessageBox.warning(
            self, "Arka plan üretilemedi",
            f"{first}\n\nİnternet yok, kota dolmuş veya anahtar geçersiz olabilir.\n"
            "Render sırasında otomatik olarak prosedürel (internetsiz) arka plan kullanılacak."
        )
        # Otomatik yedek moda düş
        idx = self.mode_combo.findData("procedural")
        self.mode_combo.setCurrentIndex(max(0, idx))
        self._on_content_edited()

    def _refresh_gallery(self) -> None:
        self.gallery_list.clear()
        assets = store.list_assets()
        for asset in assets:
            item = QListWidgetItem(asset.title[:24] or Path(asset.path).stem)
            thumb = Path(asset.thumb) if asset.thumb else None
            if thumb and thumb.exists():
                item.setIcon(QIcon(QPixmap(str(thumb))))
            item.setData(Qt.UserRole, asset.path)
            item.setToolTip(f"{asset.title}\n{asset.source} · {asset.width}×{asset.height}\n{asset.prompt[:180]}")
            self.gallery_list.addItem(item)
        if not assets:
            item = QListWidgetItem("Henüz arka plan yok")
            item.setFlags(Qt.NoItemFlags)
            self.gallery_list.addItem(item)
        self._set_status(f"Arka plan kütüphanesi: {len(assets)} görsel")

    def _use_gallery_selection(self) -> None:
        items = self.gallery_list.selectedItems()
        if not items:
            return
        path = items[0].data(Qt.UserRole)
        if not path:
            return
        self.image_path_edit.setText(path)
        self._collect_spec()
        self.dirty = True
        self._render_preview_async()
        self._set_status("Arka plan seçildi: " + Path(path).name)

    def _delete_gallery_selection(self) -> None:
        items = self.gallery_list.selectedItems()
        if not items:
            return
        path = items[0].data(Qt.UserRole)
        if not path:
            return
        if QMessageBox.question(self, "Sil", f"Bu arka plan silinsin mi?\n{Path(path).name}") != QMessageBox.Yes:
            return
        asset = next((a for a in store.list_assets() if a.path == path), None)
        if asset is not None:
            store.delete_asset(asset)
        self._refresh_gallery()

    def _pick_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Arka plan görseli seç", "",
            "Görseller (*.png *.jpg *.jpeg *.webp *.bmp);;Tüm dosyalar (*)")
        if not path:
            return
        try:
            asset = store.import_image(path)
        except OSError as exc:
            QMessageBox.warning(self, "Görsel", str(exc))
            return
        self.image_path_edit.setText(asset.path)
        idx = self.mode_combo.findData("image")
        self.mode_combo.setCurrentIndex(max(0, idx))
        self._collect_spec()
        self.dirty = True
        self._refresh_gallery()
        self._render_preview_async()

    def _on_image_path_changed(self) -> None:
        path = self.image_path_edit.text().strip()
        if path and Path(path).exists() and self.mode_combo.currentData() == "procedural":
            idx = self.mode_combo.findData("image")
            self.mode_combo.setCurrentIndex(max(0, idx))
        self._on_content_edited()

    def _restore_default_prompt(self) -> None:
        from ..core.models import DEFAULT_BACKGROUND_PROMPT

        self.prompt_edit.setPlainText(DEFAULT_BACKGROUND_PROMPT)
        self._on_content_edited()

    def _pick_audio(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Ambiyans / müzik dosyası", "",
            "Ses (*.mp3 *.wav *.m4a *.aac *.ogg *.opus *.flac);;Tüm dosyalar (*)")
        if path:
            self.audio_edit.setText(path)
            self._on_content_edited()

    def _clear_audio(self) -> None:
        self.audio_edit.clear()
        self._on_content_edited()

    # ================================================================ diyalog
    def _open_settings(self) -> None:
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec():
            self.settings = dialog.settings
            self.output_edit.setText(self.settings.get("output_dir") or str(default_output_dir()))
            self._set_status("Ayarlar kaydedildi")
            self._refresh_prereqs()

    def _open_quran(self) -> None:
        try:
            current = int(self.subtitle_edit.text().strip("() .").split(".")[0])
        except (ValueError, IndexError):
            current = 94
        dialog = QuranDialog(self, default_surah=current)
        if dialog.exec():
            self.title_edit.setText(dialog.result_title)
            self.subtitle_edit.setText(dialog.result_subtitle)
            if dialog.result_body:
                self.body_edit.setPlainText(dialog.result_body)
            if not self.meta_title.text().strip():
                self.meta_title.setText(f"{dialog.result_title} {dialog.result_subtitle} #shorts")
            self._on_content_edited()
            self._set_status("Meal uygulandı. Metni düzenleyebilirsiniz.")

    def _suggest_metadata(self) -> None:
        key = self.settings.get("gemini_api_key", "")
        if not key:
            if QMessageBox.question(
                self, "Gemini anahtarı",
                "Gemini anahtarı girilmemiş. Ayarlar'ı açmak ister misiniz?\n"
                "(Bu özellik tamamen opsiyoneldir.)",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) == QMessageBox.Yes:
                self._open_settings()
            return
        client = GeminiClient(key, preferred_model=self.settings.get("gemini_model", ""))
        title = self.title_edit.text().strip() or "İnşirah Suresi"
        subtitle = self.subtitle_edit.text().strip()
        topic = self.meta_desc.toPlainText().strip()[:300]
        self._set_status("Gemini önerisi alınıyor…")
        self.btn_gemini.setEnabled(False)

        worker = FunctionWorker(lambda ctx: client.suggest_metadata(title, subtitle, topic), parent=self)
        worker.finished_ok.connect(self._on_metadata_suggestion)
        worker.failed.connect(self._on_gemini_failed)
        worker.finished.connect(lambda: self.btn_gemini.setEnabled(True))
        self._workers.append(worker)
        worker.start()

    def _on_metadata_suggestion(self, suggestion) -> None:
        dialog = TextSuggestionDialog(suggestion, self)
        if dialog.exec():
            title, desc, tags = dialog.values()
            self.meta_title.setText(title)
            self.meta_desc.setPlainText(desc)
            self.meta_tags.setText(" ".join(tags))
            self._on_content_edited()
            self._set_status("Yayın metni güncellendi")

    def _suggest_prompts(self) -> None:
        key = self.settings.get("gemini_api_key", "")
        if not key:
            self._open_settings()
            return
        client = GeminiClient(key, preferred_model=self.settings.get("gemini_model", ""))
        base = self.prompt_edit.toPlainText().strip()
        self.btn_bg_variants.setEnabled(False)
        self._set_status("Prompt varyasyonları isteniyor…")

        worker = FunctionWorker(lambda ctx: client.suggest_background_prompts(base, 3), parent=self)
        worker.finished_ok.connect(self._on_prompt_variants)
        worker.failed.connect(self._on_gemini_failed)
        worker.finished.connect(lambda: self.btn_bg_variants.setEnabled(True))
        self._workers.append(worker)
        worker.start()

    def _on_prompt_variants(self, prompts: list) -> None:
        if not prompts:
            self._set_status("Varyasyon üretilemedi")
            return
        from PySide6.QtWidgets import QInputDialog

        choice, ok = QInputDialog.getItem(
            self, "Prompt varyasyonları", "Bir varyasyon seçin:", prompts, 0, False)
        if ok and choice:
            self.prompt_edit.setPlainText(choice)
            self._on_content_edited()

    def _on_gemini_failed(self, message: str) -> None:
        first = message.splitlines()[0]
        self._log("Gemini: " + first)
        self._set_status("Gemini: " + first)
        QMessageBox.warning(self, "Gemini", first)

    def _refresh_prereqs(self) -> None:
        cf = bool(self.settings.get("cloudflare_account_id") and self.settings.get("cloudflare_api_token"))
        gem = bool(self.settings.get("gemini_api_key"))
        self.btn_generate_bg.setToolTip(
            "Cloudflare anahtarı hazır" if cf else "Cloudflare anahtarı yok — Ayarlar'dan girin")
        self.btn_gemini.setEnabled(True)
        self.btn_bg_variants.setEnabled(True)
        if not gem:
            self.btn_gemini.setToolTip("Gemini anahtarı yok — opsiyonel")
        else:
            self.btn_gemini.setToolTip("Gemini hazır")

    # ================================================================ proje
    def _maybe_save_changes(self) -> bool:
        if not self.dirty:
            return True
        answer = QMessageBox.question(
            self, "Kaydedilmemiş değişiklikler",
            "Projede kaydedilmemiş değişiklikler var. Kaydedilsin mi?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        if answer == QMessageBox.Save:
            return self._save_project()
        return answer == QMessageBox.Discard

    def _new_project(self) -> None:
        if not self._maybe_save_changes():
            return
        self.project = default_project()
        self.index = 0
        self.project_path = None
        self.dirty = False
        self._load_spec_into_ui()
        self._refresh_queue_list()
        self._render_preview_async()
        self._set_status("Yeni proje")

    def _open_project(self) -> None:
        if not self._maybe_save_changes():
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Proje aç", str(self.settings.get("last_project_dir") or app_home()),
            "Shorts Studio projesi (*.json);;Tüm dosyalar (*)")
        if not path:
            return
        try:
            project = Project.load(path)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Proje açılamadı", f"{path}\n\n{exc}")
            return
        self.project = project
        self.index = 0
        self.project_path = Path(path)
        self.dirty = False
        self.settings["last_project_dir"] = str(self.project_path.parent)
        try:
            save_settings(self.settings)
        except OSError:
            pass
        self._load_spec_into_ui()
        self._refresh_queue_list()
        self._render_preview_async()
        self._set_status(f"Proje açıldı: {self.project_path.name}")

    def _save_project(self, save_as: bool = False) -> bool:
        self._collect_spec()
        path = self.project_path
        if save_as or path is None:
            suggested = str(self.project_path or (app_home() / f"{self.project.name}.json"))
            chosen, _ = QFileDialog.getSaveFileName(
                self, "Projeyi kaydet", suggested, "Shorts Studio projesi (*.json)")
            if not chosen:
                return False
            path = Path(chosen)
        try:
            self.project.save(path)
        except OSError as exc:
            QMessageBox.critical(self, "Kaydedilemedi", str(exc))
            return False
        self.project_path = path
        self.dirty = False
        self._set_window_title()
        self._set_status(f"Kaydedildi: {path}")
        return True

    def _save_output_setting(self) -> None:
        out = self.output_edit.text().strip()
        if out and out != self.settings.get("output_dir"):
            self.settings["output_dir"] = out
            try:
                save_settings(self.settings)
            except OSError:
                pass

    # ================================================================ misc
    def _set_status(self, text: str) -> None:
        self.statusBar().showMessage(text, 12000)

    def _log(self, text: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        self.log_view.appendPlainText(f"[{stamp}] {text}")
        self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())

    def _open_path(self, path) -> None:
        if not path:
            return
        target = Path(path)
        if not target.exists():
            target = target.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not getattr(self, "_gallery_loaded", False):
            self._refresh_gallery()
            self._refresh_prereqs()
            self._gallery_loaded = True
        geometry = self.settings.get("window_geometry", "")
        if geometry and not getattr(self, "_geometry_loaded", False):
            try:
                from PySide6.QtCore import QByteArray

                self.restoreGeometry(QByteArray.fromBase64(geometry.encode()))
            except (ValueError, TypeError):
                pass
            self._geometry_loaded = True

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.render_worker is not None and self.render_worker.isRunning():
            answer = QMessageBox.question(
                self, "Render sürüyor",
                "Bir render sürüyor. İptal edip çıkmak istiyor musunuz?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            self.render_worker.request_cancel()
            self.render_worker.wait(6000)
        if not self._maybe_save_changes():
            event.ignore()
            return
        for worker in list(self._workers):
            try:
                if worker.isRunning():
                    worker.request_cancel()
                    worker.wait(3000)
            except RuntimeError:
                continue
        self.settings["window_geometry"] = bytes(self.saveGeometry().toBase64()).decode()
        self.settings["last_background_prompt"] = self.prompt_edit.toPlainText()
        self._save_output_setting()
        try:
            save_settings(self.settings)
        except OSError:
            pass
        event.accept()
