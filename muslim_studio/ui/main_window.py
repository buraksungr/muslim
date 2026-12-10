"""Ana pencere: kenar çubuğu + büyük 9:16 önizleme + sağ ayar paneli.

Yerleşim (v1.1.0)::

    ┌──────────────────────────────────────────────────────────────┐
    │ ● ● ●  Muslim Studio                              (başlık)   │
    ├──────────┬───────────────────────────────┬───────────────────┤
    │ İçerik   │                               │  seçili bölümün    │
    │ Görünüm  │      büyük telefon çerçevesi   │  sade ayar paneli  │
    │ Müzik    │        (9:16, ölçeklenir)     │  (Gelişmiş ile)    │
    │ Taslaklar│                               │                    │
    │ Şablonlar│  [Önizle]  An ──●──  [Render]  │                    │
    │ Ayarlar  │  ▓▓▓▓▓░░░░  ilerleme  [İptal]  │                    │
    └──────────┴───────────────────────────────┴───────────────────┘

Kuyruk yoktur: tek **Render** düğmesi, ilerleme çubuğu, İptal ve bitince
"Klasörde göster". Her proje otomatik taslak olarak kaydedilir.
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication, QImage, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QSlider, QStackedWidget,
    QTabWidget, QVBoxLayout, QWidget,
)

from .. import APP_NAME, APP_VERSION
from ..config import app_home, default_output_dir, load_settings, save_settings
from ..core import drafts as drafts_mod
from ..core import templates as templates_mod
from ..core.models import Project, VideoSpec, default_project
from ..core.renderer import preview_frame
from . import icons
from .dialogs import AboutDialog, QuranDialog, SettingsDialog
from .frameless import FramelessWindow, TitleBar
from .panels import (ContentPanel, DraftsPanel, LookPanel, MusicPanel,
                     NarrationPanel, SettingsPanel, TemplatesPanel, button)
from .player_widget import PlayerWidget
from .preview import VideoPreview
from .preview_engine import PreviewEngine
from .video_player import VideoPreviewPlayer, qt_multimedia_available
from .sidebar import Sidebar
from .workers import FunctionWorker, RenderWorker

PREVIEW_SIZES = {"low": (360, 640), "medium": (540, 960), "high": (720, 1280)}
AUTOSAVE_MS = 1200


def _error_box(parent, title: str, summary: str, detail: str = "") -> None:
    """Sade, kopyalanabilir hata kutusu: kısa özet + “Ayrıntıyı göster”."""
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setIcon(QMessageBox.Warning)
    box.setText(summary)
    if detail:
        box.setDetailedText(detail)          # Qt otomatik "Ayrıntıyı göster" ekler
    box.setStandardButtons(QMessageBox.Ok)
    box.setTextInteractionFlags(Qt.TextSelectableByMouse)
    box.exec()


class MainWindow(FramelessWindow):
    def __init__(self) -> None:
        super().__init__()
        self.settings = load_settings()
        self.project: Project = default_project()
        self.project.name = "Yeni proje"
        self.draft_id: str = ""
        self.dirty = False
        self._loading = False
        self._workers: list = []
        self.render_worker: RenderWorker | None = None
        self._preview_worker: FunctionWorker | None = None
        self._bg_worker: FunctionWorker | None = None
        self._started_at = 0.0
        self._last_video: Path | None = None
        self._section = "content"
        #: Kapanış başladı mı? Çalışan işler bu bayrağı görüp erken çıkar.
        self._closing = False

        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        self.resize(1360, 900)
        self.setMinimumSize(1080, 720)

        self._build_ui()
        self._connect_signals()
        self._build_shortcuts()

        # Otomatik taslak: değişiklikten 1,2 sn sonra diske yaz
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(AUTOSAVE_MS)
        self._autosave_timer.timeout.connect(self._autosave)

        # Anlık önizleme motoru: 80 ms debounce + iptal, katman önbelleği,
        # ses saatli canlı oynatma. **Tam video (proxy) varsayılan akışta yok.**
        self.preview_engine = PreviewEngine(self)
        self.preview_engine.frame_ready.connect(self._on_engine_frame)
        self.preview_engine.status.connect(self._set_status)
        self.preview_engine.playing_changed.connect(self._on_engine_playing)

        self._setup_audition()
        self._open_existing_or_new()
        self.sidebar.select("content")
        self._set_status("Hazır.")
        QTimer.singleShot(150, self._bootstrap_preview)

    # ------------------------------------------------------- ses dinleme
    def _setup_audition(self) -> None:
        """Ses dinleme motorunu panellere bağla (yerel, Gemini YOK)."""
        from ..core.audio_monitor import AudioMonitor
        from ..config import app_home

        try:
            self.audition_monitor = AudioMonitor(app_home() / "cache")
        except OSError as exc:
            self.audition_monitor = None
            self._log(f"Ses dinleme önbelleği açılamadı: {exc}")
        for panel in (self.narration_panel, self.music_panel):
            if self.audition_monitor is not None:
                panel.set_audition_monitor(self.audition_monitor)
            panel.audition.error.connect(self._on_audition_error)

    def _on_audition_error(self, title: str, detail: str) -> None:
        self._set_status(f"{title}.")
        _error_box(self, title, detail.splitlines()[0] if detail else title, detail)

    def _sync_audition_sources(self) -> None:
        """Dinleme panellerine **güncel** kaynakları ver (üretmez, sadece bağlar).

        Yankı kaydırıcısı değişince yalnızca parametre güncellenir; ses bir
        sonraki "dinle" isteğinde **yerelde** üretilir → Gemini kotası korunur.
        """
        spec = self.spec
        narration_path = spec.narration.path or ""
        music_path = spec.music.path or ""
        total = float(spec.duration or 0.0)
        echo = float(getattr(spec.audio, "narration_echo", 0.35))
        duck = float(getattr(spec.audio, "duck_db", -7.0))
        self.narration_panel.audition_source(wav_path=narration_path,
                                             music_path=music_path,
                                             total_seconds=total, echo=echo,
                                             duck_db=duck)
        self.music_panel.audition_source(music_path=music_path,
                                         narration_wav=narration_path,
                                         total_seconds=total, echo=echo,
                                         duck_db=duck)
        self._refresh_narration_badge()

    def _refresh_narration_badge(self) -> None:
        """'Ses güncel değil' rozeti — metin değişti, üretim YOK (kota korunur)."""
        from ..core.audio_monitor import NarrationState

        spec = self.spec
        current_text = self._narration_text()
        state = NarrationState(text=getattr(spec.narration, "text", "") or current_text,
                               voice=getattr(spec.narration, "voice", "") or "",
                               style=getattr(spec.narration, "style", "") or "",
                               wav_path=spec.narration.path or "")
        badge = state.stale_badge(text=current_text,
                                  voice=state.voice or "Fola", style=state.style)
        self.narration_panel.set_echo_badge(badge)

    # --------------------------------------------------- tuvalde blok düzenleme
    def _sync_blocks(self) -> None:
        """Tuval bloklarını güncel düzenden kur (1080×1920 koordinatlarıyla)."""
        from ..core.text import build_layout
        from ..core.text_blocks import BlocksController, blocks_from_layout

        try:
            layout = build_layout(self.spec.text, 1080, 1920, float(self.spec.duration))
            blocks = blocks_from_layout(layout)
        except Exception:                        # noqa: BLE001 - düzen kurulamazsa çizme
            self.preview.set_blocks(None)
            return
        if not blocks:
            self.preview.set_blocks(None)
            return
        controller = getattr(self.preview, "blocks", None)
        if controller is None:
            controller = BlocksController(blocks)
            self.preview.set_blocks(controller)
        else:
            controller.set_blocks(blocks)

    def _on_block_selected(self, kind: str) -> None:
        labels = {"title": "Başlık", "subtitle": "Alt başlık", "body": "Metin"}
        if kind:
            self._set_status(f"{labels.get(kind, kind)} seçildi — sürükleyin, ok "
                             "tuşları 1 px (Shift 10 px), çift tık düzenle.")
        else:
            self._set_status("Seçim kaldırıldı.")

    def _on_block_changed(self, kind: str, rect) -> None:
        """Blok taşındı/ölçeklendi: ofseti projeye yaz (render ile aynı)."""
        if len(rect) != 4 or not kind:
            return
        x, y, w, h = (float(v) for v in rect)
        center_x = (x + w / 2) / 1080.0
        center_y = (y + h / 2) / 1920.0
        if kind == "title":
            self.spec.text.offset_x = max(0.0, min(1.0, center_x))
            self.spec.text.offset_y = max(0.0, min(1.0, center_y))
        self.preview.set_panel((x / 1080.0, y / 1920.0, w / 1080.0, h / 1920.0))
        self.dirty = True
        self._refresh_header()
        self._sync_panels_from_block(kind, rect)
        self.preview_engine.set_spec(self.spec,
                                     ratio=self.ratio_slider.value() / 100.0)

    def _sync_panels_from_block(self, kind: str, rect) -> None:
        """Kenar çubuğundaki metin alanlarını blok değişikliğiyle eşitle."""
        x, y, w, h = (float(v) for v in rect)
        panel = self.content_panel
        for name, value in (("block_x_spin", x), ("block_y_spin", y),
                            ("block_w_spin", w), ("block_h_spin", h)):
            spin = getattr(panel, name, None)
            if spin is not None and not spin.hasFocus():
                self._loading = True
                try:
                    spin.setValue(value)
                finally:
                    self._loading = False
        self._autosave_timer.start()

    # ---------------------------------------------------- anlık önizleme
    def _bootstrap_preview(self) -> None:
        """İlk kare: **anlık** önizleme (proxy video yok)."""
        self.preview_engine.set_quality(self.settings.get("preview_quality", "fast"))
        self._sync_blocks()
        self._sync_audition_sources()
        self.preview_engine.set_spec(self.spec, ratio=self.ratio_slider.value() / 100.0)

    def _on_engine_frame(self, frame) -> None:
        """Önizleme motorundan gelen kare (canlı oynatma veya tek kare)."""
        self.preview.set_frame(frame)

    def _on_engine_playing(self, playing: bool) -> None:
        self.btn_preview.setText("  Durdur" if playing else "  Önizle")
        self.btn_preview.setToolTip("Anlık önizlemeyi duraklat" if playing
                                    else "Anlık önizlemeyi oynat (Ctrl+P)")

    def _toggle_instant_preview(self) -> None:
        """Önizle düğmesi: kareleri **anında** üretip oynatır (proxy yok)."""
        self._collect_spec()
        engine = self.preview_engine
        if engine.playing:
            engine.pause()
            return
        engine.set_spec(self.spec, ratio=self.ratio_slider.value() / 100.0)
        engine.play()

    def _render_full_quality(self) -> None:
        """**Yalnızca** bu düğme tam video (proxy) üretir."""
        self.preview_engine.request_full_quality()
        self._render_preview_async()

    # ================================================================== UI
    def _build_ui(self) -> None:
        self.title_bar = TitleBar(self, APP_NAME, f"v{APP_VERSION}")
        content = QWidget()
        self.build_shell(self.title_bar, content)

        row = QHBoxLayout(content)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        # --- sol: kenar çubuğu ---
        self.sidebar = Sidebar()
        row.addWidget(self.sidebar)

        # --- orta: önizleme + eylemler ---
        center = QWidget()
        center_layout = QVBoxLayout(center)
        center_layout.setContentsMargins(18, 10, 18, 14)
        center_layout.setSpacing(8)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        self.item_label = QLabel("Yeni proje")
        self.item_label.setProperty("role", "section")
        header.addWidget(self.item_label)
        header.addStretch(1)
        self.btn_music = QPushButton()
        self.btn_music.setIcon(icons.icon("music"))
        self.btn_music.setIconSize(icons.icon_size(16))
        self.btn_music.setCheckable(True)
        self.btn_music.setToolTip("Önizlerken müziği de çal")
        self.btn_music.setMinimumWidth(44)      # 150% ölçekte metin kesilmesin
        self.btn_music.setCursor(Qt.PointingHandCursor)
        header.addWidget(self.btn_music)
        self.btn_preview = button("Önizle", accent=True,
                                  tooltip="Anlık önizlemeyi oynat (Ctrl+P) — kareler "
                                          "anında üretilir, video kodlanmaz")
        self.btn_preview.setIcon(icons.icon("play"))
        self.btn_preview.setIconSize(icons.icon_size(15))
        header.addWidget(self.btn_preview)
        self.ratio_slider = QSlider(Qt.Horizontal)
        self.ratio_slider.setRange(0, 100)
        self.ratio_slider.setValue(78)
        self.ratio_slider.setFixedWidth(150)
        self.ratio_label = QLabel("%78")
        self.ratio_label.setMinimumWidth(38)
        header.addWidget(QLabel("An:"))
        header.addWidget(self.ratio_slider)
        header.addWidget(self.ratio_label)
        center_layout.addLayout(header)

        # Kare ↔ Video: "Önizle" proxy videosu üretir (sesli), Kare anlık still
        self.center_tabs = QTabWidget()
        self.center_tabs.setDocumentMode(True)
        self.preview = VideoPreview()
        self.preview.block_selected.connect(self._on_block_selected)
        self.preview.block_changed.connect(self._on_block_changed)
        self.center_tabs.addTab(self.preview, "Kare")
        self.video_player = VideoPreviewPlayer()
        self.center_tabs.addTab(self.video_player, "Video")
        self.center_layout = center_layout
        center_layout.addWidget(self.center_tabs, 1)

        # --- alt eylem çubuğu ---
        actions = QFrame()
        actions.setObjectName("Card")
        action_layout = QVBoxLayout(actions)
        action_layout.setContentsMargins(12, 10, 12, 10)
        action_layout.setSpacing(8)

        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        self.btn_render = QPushButton("  Render")
        self.btn_render.setObjectName("RenderButton")
        self.btn_render.setIcon(icons.icon("render"))
        self.btn_render.setIconSize(icons.icon_size(16))
        self.btn_render.setCursor(Qt.PointingHandCursor)
        self.btn_render.setToolTip("1080×1920 videoyu üret (Ctrl+R)")
        line.addWidget(self.btn_render, 2)
        self.btn_cancel = button("İptal")
        self.btn_cancel.setEnabled(False)
        line.addWidget(self.btn_cancel, 0)
        self.btn_show = button("Klasörde göster")
        self.btn_show.setIcon(icons.icon("folder"))
        self.btn_show.setIconSize(icons.icon_size(14))
        self.btn_show.setEnabled(False)
        line.addWidget(self.btn_show, 0)
        self.btn_output = button("Çıktı klasörü…")
        self.btn_output.setIcon(icons.icon("open"))
        self.btn_output.setIconSize(icons.icon_size(14))
        line.addWidget(self.btn_output, 0)
        action_layout.addLayout(line)

        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        action_layout.addWidget(self.progress)

        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        self.render_status = QLabel("Hazır")
        self.render_status.setProperty("role", "hint")
        self.render_status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        status_row.addWidget(self.render_status, 1)
        self.output_label = QLabel("")
        self.output_label.setProperty("role", "caption")
        self.output_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        status_row.addWidget(self.output_label, 1)
        action_layout.addLayout(status_row)
        center_layout.addWidget(actions)

        row.addWidget(center, 1)

        # --- sağ: ayar panelleri ---
        right = QWidget()
        right.setMinimumWidth(360)
        right.setMaximumWidth(470)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 10, 14, 14)

        self.stack = QStackedWidget()
        self.content_panel = ContentPanel()
        self.look_panel = LookPanel()
        self.music_panel = MusicPanel()
        self.narration_panel = NarrationPanel()
        self.drafts_panel = DraftsPanel()
        self.templates_panel = TemplatesPanel()
        self.settings_panel = SettingsPanel()
        self.player = PlayerWidget()
        self.music_panel.set_player_widget(self.player)

        self._panels = {
            "content": self.content_panel,
            "look": self.look_panel,
            "music": self.music_panel,
            "narration": self.narration_panel,
            "drafts": self.drafts_panel,
            "templates": self.templates_panel,
            "settings": self.settings_panel,
        }
        for panel in self._panels.values():
            self.stack.addWidget(panel)
        right_layout.addWidget(self.stack)
        row.addWidget(right)

        self._refresh_output_label()
        self._refresh_library()
        self._refresh_templates()
        self._refresh_settings_summary()

    # ------------------------------------------------------------ sinyaller
    def _connect_signals(self) -> None:
        self.sidebar.section_changed.connect(self._show_section)
        self.sidebar.new_button.clicked.connect(self._new_project)

        for panel in (self.content_panel, self.look_panel, self.music_panel):
            panel.changed.connect(self._on_edited)

        self.content_panel.request_quran.connect(self._open_quran)
        self.content_panel.request_metadata.connect(self._suggest_metadata)
        self.content_panel.request_prompts.connect(self._suggest_prompts)

        look = self.look_panel
        look.request_generate.connect(self._generate_background)
        look.request_pick_image.connect(self._pick_image)
        look.request_detect_points.connect(lambda: self._detect_points(notify=True))
        look.image_dropped.connect(self._apply_image_path)
        look.show_points_check.toggled.connect(self.preview.set_show_points)
        look.safe_area_check.toggled.connect(self.preview.set_show_safe_area)
        look.safe_area_check.toggled.connect(self._on_edited)
        look.preset_combo.currentIndexChanged.connect(self._refresh_preview_soon)
        look.request_auto_place.connect(self._auto_place_text)

        narration = self.narration_panel
        narration.changed.connect(self._on_edited)
        narration.request_preview.connect(self._narration_preview)
        narration.request_regenerate.connect(self._narration_regenerate)
        narration.request_voices.connect(self._narration_fetch_voices)

        music = self.music_panel
        music.request_generate.connect(self._generate_music)
        music.request_music_search.connect(self._search_free_music)
        music.request_music_preview.connect(self._preview_free_music)
        music.request_music_use.connect(self._use_free_music)
        music.request_ai_generate.connect(self._generate_ai_music)
        music.request_import.connect(self._import_music_file)
        music.request_delete.connect(self._delete_music_track)
        music.request_use_selected.connect(self._use_selected_track)
        # Yalnızca çift tık / "Dinle" ön izleme yükler (ok tuşlarıyla gezinirken
        # her satırda yeni ses yüklenmesin).
        music.track_list.itemDoubleClicked.connect(lambda *_: self._preview_track())

        drafts = self.drafts_panel
        drafts.open_requested.connect(self._open_draft)
        drafts.delete_requested.connect(self._delete_draft)
        drafts.rename_requested.connect(self._rename_draft)
        drafts.duplicate_requested.connect(self._duplicate_draft)
        drafts.new_requested.connect(self._new_project)

        templates = self.templates_panel
        templates.apply_requested.connect(self._apply_template)
        templates.export_requested.connect(self._export_template)
        templates.import_requested.connect(self._import_template)

        settings = self.settings_panel
        settings.open_dialogs.connect(self._open_settings)
        settings.open_data.connect(lambda: self._open_path(app_home()))
        settings.open_logs.connect(self._open_logs)
        settings.open_about.connect(self._open_about)
        settings.check_audio.connect(self._test_audio)
        settings.preview_quality_changed.connect(self._on_preview_quality_changed)
        settings.load_preview_quality(self.settings.get("preview_quality", "standard"))

        self.preview.text_moved.connect(self._on_text_moved)
        self.preview.drag_started.connect(lambda: self.preview.clear_text_drag())
        self.preview.drag_finished.connect(self._on_edited)

        self.btn_preview.clicked.connect(self._toggle_instant_preview)
        self.btn_music.toggled.connect(self._toggle_preview_music)
        self.btn_render.clicked.connect(self._render_video)
        self.btn_cancel.clicked.connect(self._cancel_render)
        self.btn_show.clicked.connect(self._show_in_folder)
        self.btn_output.clicked.connect(self._pick_output_dir)
        self.ratio_slider.valueChanged.connect(self._on_ratio_changed)

    def _build_shortcuts(self) -> None:
        for keys, slot in (
            ("Ctrl+P", self._toggle_instant_preview),
            ("Ctrl+R", self._render_video),
            ("Ctrl+N", self._new_project),
            ("Ctrl+Q", self._open_quran),
            ("Ctrl+,", self._open_settings),
        ):
            action = QAction(self)
            action.setShortcut(QKeySequence(keys))
            action.triggered.connect(slot)
            self.addAction(action)
        paste = QAction(self)
        paste.setShortcut(QKeySequence.Paste)
        paste.triggered.connect(self._paste_image)
        self.addAction(paste)

    # ------------------------------------------------------------ bölümler
    def _show_section(self, key: str) -> None:
        panel = self._panels.get(key)
        if panel is None:
            return
        self._section = key
        self.stack.setCurrentWidget(panel)
        if key == "drafts":
            self._refresh_drafts()
        elif key == "templates":
            self._refresh_templates()
        elif key == "settings":
            self._refresh_settings_summary()
        elif key == "music":
            self._refresh_library()

    # ============================================================== proje
    @property
    def spec(self) -> VideoSpec:
        return self.project.items[0]

    def _open_existing_or_new(self) -> None:
        """Son taslağı aç; yoksa yeni proje + teması."""
        drafts = drafts_mod.load_index()
        if drafts:
            project = drafts_mod.load_project(drafts[0].id)
            if project is not None:
                self.project = project
                self.draft_id = drafts[0].id
                self._load_into_ui()
                self._set_status(f"Son taslak açıldı: {drafts[0].title}")
                self._refresh_drafts()
                return
        self.draft_id = ""
        self._load_into_ui()
        self._refresh_drafts()

    def _new_project(self) -> None:
        self._autosave()
        self.project = default_project()
        self.project.name = "Yeni proje"
        self.draft_id = ""
        self.dirty = False
        self._load_into_ui()
        self.sidebar.select("content")
        self.preview.clear_text_drag()
        self._refresh_drafts()
        self._render_preview_async()
        self._set_status("Yeni proje. Her değişiklik otomatik taslak olarak kaydedilir.")

    def _load_into_ui(self) -> None:
        self._loading = True
        try:
            for panel in (self.content_panel, self.look_panel, self.music_panel):
                panel.load(self.project)
            self._detect_points(notify=False)          # otomatik fener noktaları
            self.preview.set_glow_points(self.spec.background.glow_points)
            self.preview.set_show_safe_area(self.spec.text.safe_area)
            self.narration_panel.load(self.project, 0)
            self._update_panel_geometry()
            self._refresh_header()
        finally:
            self._loading = False

    def _collect_spec(self) -> VideoSpec:
        """Panellerdeki değerleri projeye yazar."""
        spec = self.spec
        if self._loading:
            return spec
        self.content_panel.collect(spec)
        self.look_panel.collect(spec)
        self.music_panel.collect(spec)
        self.narration_panel.collect(spec)
        spec.validate()
        return spec

    def _on_edited(self, *_args) -> None:
        if self._loading:
            return
        self._collect_spec()
        self.dirty = True
        self._refresh_header()
        self._update_panel_geometry()
        self._autosave_timer.start()
        # Tuval blokları + dinleme kaynakları güncel düzenden
        self._sync_blocks()
        self._sync_audition_sources()
        # Anlık önizleme: 80 ms debounce + iptal (tam video render YOK)
        self.preview_engine.set_spec(self.spec,
                                     ratio=self.ratio_slider.value() / 100.0)

    def _refresh_preview_soon(self, *_args) -> None:
        self._collect_spec()
        self.preview_engine.set_spec(self.spec,
                                     ratio=self.ratio_slider.value() / 100.0)

    def _refresh_header(self) -> None:
        spec = self.spec
        title = spec.text.title.strip() or "Yeni proje"
        self.item_label.setText(f"{title} · {spec.duration:.0f} sn")
        suffix = " ·" if self.dirty else ""
        self.sidebar.set_project_title(title + suffix)
        self.setWindowTitle(f"{APP_NAME} {APP_VERSION} — {title}")

    def _on_ratio_changed(self, value: int) -> None:
        self.ratio_label.setText(f"%{value}")
        ratio = value / 100.0
        self.preview_engine.set_ratio(ratio)
        self._refresh_preview_soon()

    # ---------------------------------------------------------- taslaklar
    def _autosave(self) -> None:
        if self._loading:
            return
        try:
            self._collect_spec()
            thumb = self._thumbnail_bytes()
            info = drafts_mod.save_project(self.project, self.draft_id or None,
                                           thumb=thumb)
            self.draft_id = info.id
            self.dirty = False
            self._refresh_header()
            self._refresh_drafts()
        except (OSError, ValueError) as exc:
            self._log(f"Otomatik kaydetme hatası: {exc}")

    def _thumbnail_bytes(self) -> bytes | None:
        """Küçük resim: önizleme karesini 180×320'ye küçültüp PNG'ye çevir."""
        try:
            frame = preview_frame(self.project.items[0], self.ratio_slider.value() / 100.0,
                                  size=(180, 320), fast=True)
            arr = np.ascontiguousarray(frame)
            img = QImage(arr.data, arr.shape[1], arr.shape[0], 3 * arr.shape[1],
                         QImage.Format_RGB888).copy()
            from PySide6.QtCore import QBuffer, QByteArray, QIODevice

            data = QByteArray()
            buffer = QBuffer(data)
            buffer.open(QIODevice.WriteOnly)
            img.save(buffer, "PNG")
            buffer.close()
            return bytes(data)
        except Exception:                       # noqa: BLE001 - küçük resim opsiyonel
            return None

    def _refresh_drafts(self) -> None:
        try:
            self.drafts_panel.set_drafts(drafts_mod.load_index())
        except OSError:
            pass

    def _open_draft(self, draft_id: str) -> None:
        self._autosave()
        project = drafts_mod.load_project(draft_id)
        if project is None:
            _error_box(self, "Taslak açılamadı", "Taslak dosyası okunamadı.",
                       f"Kimlik: {draft_id}")
            return
        self.project = project
        self.draft_id = draft_id
        self.dirty = False
        self._load_into_ui()
        self._render_preview_async()
        self._set_status("Taslak açıldı.")

    def _delete_draft(self, draft_id: str) -> None:
        if drafts_mod.delete(draft_id):
            if draft_id == self.draft_id:
                self.draft_id = ""
            self._refresh_drafts()
            self._set_status("Taslak silindi.")

    def _rename_draft(self, draft_id: str, title: str) -> None:
        if drafts_mod.rename(draft_id, title):
            if draft_id == self.draft_id:
                self.spec.text.title = title
                self._load_into_ui()
            self._refresh_drafts()
            self._set_status("Taslak yeniden adlandırıldı.")

    def _duplicate_draft(self, draft_id: str) -> None:
        info = drafts_mod.duplicate(draft_id)
        self._refresh_drafts()
        if info is not None:
            self._set_status(f"Kopyalandı: {info.title}")

    # ---------------------------------------------------------- şablonlar
    def _refresh_templates(self) -> None:
        entries = [("builtin", "Varsayılan · Sıcak kemer (Hicaz)")]
        for path in templates_mod.list_local_templates():
            entries.append((str(path), path.stem))
        self.templates_panel.set_templates(entries)

    def _export_template(self) -> None:
        self._collect_spec()
        default_name = f"{self.project.name or 'sablon'}.mstemplate"
        path, _ = QFileDialog.getSaveFileName(
            self, "Şablonu dışa aktar", str(Path.home() / default_name),
            "Muslim Studio şablonu (*.mstemplate)")
        if not path:
            return
        try:
            template = templates_mod.from_project(self.project, Path(path).stem)
            template.save(path)
            templates_mod.list_local_templates()      # klasörü hazırla
            self._refresh_templates()
            self._set_status(f"Şablon kaydedildi: {Path(path).name}")
        except OSError as exc:
            _error_box(self, "Şablon kaydedilemedi", "Dosya yazılamadı.", str(exc))

    def _import_template(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Şablon içe aktar", "", "Muslim Studio şablonu (*.mstemplate)")
        if path:
            self._apply_template(path)

    def _apply_template(self, key: str) -> None:
        try:
            if key == "builtin":
                template = templates_mod.builtin_template()
            else:
                template = templates_mod.Template.load(key)
        except (OSError, ValueError) as exc:
            _error_box(self, "Şablon yüklenemedi", "Şablon dosyası okunamadı.", str(exc))
            return
        spec = self.spec
        template.apply_to(spec)
        image_path = templates_mod.install_template_image(template)
        if image_path:
            spec.background.mode = "image"
            spec.background.image_path = image_path
        self._load_into_ui()
        self._on_edited()
        self._render_preview_async()
        self._set_status(f"Şablon uygulandı: {template.name} (metin korundu)")

    # --------------------------------------------------------- önizleme
    def _render_preview_async(self) -> None:
        """**Tam kalite** videosu (proxy): yalnızca açık istekte çalışır.

        Kullanıcı isteği: proxy **varsayılan akışta olmayacak**. Ayar değişikliği
        bu yolu tetiklemez; anlık önizleme ``preview_engine`` üzerinden çalışır.
        Bu yol sadece "Tam kalite" düğmesiyle (``_render_full_quality``) çağrılır.
        """
        if self._preview_worker is not None and self._preview_worker.isRunning():
            return
        if self.render_worker is not None and self.render_worker.isRunning():
            return
        self._collect_spec()
        spec = self.spec.copy()
        still_quality = {"fast": "low", "standard": "medium", "sharp": "high"}.get(
            str(self.settings.get("preview_quality", "standard")).lower(),
            self.settings.get("preview_quality", "medium"))
        size = PREVIEW_SIZES.get(still_quality, PREVIEW_SIZES["medium"])
        ratio = self.ratio_slider.value() / 100.0
        fast = still_quality != "high"
        quality = str(self.settings.get("preview_quality", "standard")).lower()
        # Eski değerler (low/medium/high) ve yeni değerler (fast/standard/sharp)
        proxy_size = {"low": "fast", "fast": "fast", "sharp": "sharp",
                      "high": "sharp"}.get(quality, "standard")
        settings_snapshot = dict(self.settings)
        self.btn_preview.setEnabled(False)
        self._set_status("Önizleme hazırlanıyor…")
        self.video_player.status.setText("Önizleme hazırlanıyor…")
        self.progress.setValue(0)
        self.progress.setVisible(True)

        def job(ctx):
            from ..core.preview_video import build_proxy
            from ..core.renderer import build_render_mix, resolve_music, resolve_narration
            from ..core.runner import CancelledError

            if self._closing:
                raise CancelledError("Kapanış")
            still = preview_frame(spec, ratio, size=size, fast=fast)
            # Seslendirme: önizleme de render ile **aynı** hattı kullanır
            try:
                resolve_narration(spec, settings_snapshot, ctx)
            except Exception:                     # noqa: BLE001 - sessiz önizleme de olur
                pass
            # Müzik hazırlığı: yerleşik üretim de önizlemede duyulmalı
            try:
                music_path, _source = resolve_music(spec, ctx)
                if music_path and not Path(spec.music.path or "").is_file():
                    spec.music.path = music_path
            except Exception:                     # noqa: BLE001 - sessiz önizleme de olur
                pass
            ctx.progress(6.0, "Ses karışımı…", force=True)
            mix_path = ""
            try:
                mix_path, warns = build_render_mix(spec, ctx)
            except Exception:                     # noqa: BLE001 - sessiz proxy de olur
                mix_path, warns = "", []
            if self._closing:
                raise CancelledError("Kapanış")
            ctx.progress(10.0, "Video önizlemesi kodlanıyor…", force=True)
            proxy = build_proxy(spec, size_name=proxy_size, mix_path=mix_path,
                                ctx=ctx, settings=settings_snapshot)
            return still, proxy, warns

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(self._on_preview_bundle_ready)
        worker.failed.connect(self._on_preview_failed)
        worker.finished.connect(lambda: self.btn_preview.setEnabled(True))
        worker.progress.connect(self._on_preview_progress)
        self._preview_worker = worker
        self._workers.append(worker)
        worker.start()

    def _on_preview_progress(self, value: float, message: str = "") -> None:
        self.progress.setValue(int(max(0.0, min(100.0, value)) * 10))
        if message:
            self._set_status(message)

    def _on_preview_bundle_ready(self, bundle) -> None:
        """(kare, proxy, uyarılar) → Kare sekmesi + Video sekmesi (otomatik oynat)."""
        still, proxy, warnings = bundle if len(bundle) == 3 else (bundle, None, [])
        self._on_preview_ready(still)
        if proxy is None:
            return
        if getattr(proxy, "from_cache", False):
            note = f"Önizleme önbellekten açıldı ({proxy.elapsed:.1f} sn)"
        else:
            note = (f"Önizleme {proxy.elapsed:.1f} sn'de hazır · "
                    f"{proxy.width}×{proxy.height} · {proxy.fps} fps")
        self._set_status(note)
        self.video_player.status.setText(note)
        self.progress.setVisible(False)
        self.progress.setValue(1000)
        # Otomatik oynat (Video sekmesine geç)
        self.center_tabs.setCurrentWidget(self.video_player)
        ok = self.video_player.load(proxy.path, autoplay=True, duration=proxy.duration)
        self._last_proxy = proxy
        if not ok:
            self._set_status(note + " · uygulama içi oynatıcı yok")
        if warnings:
            self._set_status(note + " · " + " ".join(str(w) for w in warnings[:2]))

    def _toggle_preview_music(self, on: bool) -> None:
        """Önizleme sırasında müziği çal/durdur (video önizlemesi müzikle)."""
        if not on:
            self.player.player.stop()
            return
        path = self.spec.music.path
        if not path:
            self.btn_music.setChecked(False)
            self._set_status("Önce Müzik bölümünden bir müzik üretin veya seçin.")
            return
        if self.player.load_file(path):
            ok = self.player.player.play()
            if not ok:
                self.btn_music.setChecked(False)
                _error_box(self, "Müzik çalınamadı",
                           "Bu sistemde ses oynatıcı bulunamadı.",
                           self.player.player.error or "Qt Multimedia / winsound yok.")
        else:
            self.btn_music.setChecked(False)
            _error_box(self, "Müzik yüklenemedi", "Ses dosyası açılamadı.", path)

    def _on_preview_ready(self, frame: np.ndarray) -> None:
        self.preview.set_frame(frame)
        self.preview.set_glow_points(self.spec.background.glow_points)
        self._update_panel_geometry()
        self._set_status("Önizleme hazır")

    def _on_preview_failed(self, message: str) -> None:
        if self._closing:
            return
        first = message.splitlines()[0] if message else "bilinmeyen hata"
        self._set_status("Önizleme başarısız: " + first)
        self._log("Önizleme hatası: " + first)

    def _update_panel_geometry(self) -> None:
        """Önizlemedeki yazı bloğu dikdörtgenini metin düzeninden al."""
        try:
            from ..core.text import build_layout

            spec = self.spec
            layout = build_layout(spec.text, spec.width, spec.height, spec.duration)
            rect = layout.panel_rect
            if rect:
                self.preview.set_panel((rect[0] / spec.width, rect[1] / spec.height,
                                        rect[2] / spec.width, rect[3] / spec.height))
            else:
                self.preview.set_panel(None)
            # Taşma uyarısı: gövde panele sığmadıysa "…" ile kısaltıldı
            if getattr(layout, "body_overflow", False):
                self.look_panel.set_overflow_warning(
                    "Metin seçili panel yüksekliğine sığmadı; son satır “…” ile "
                    "kısaltıldı. Metni kısaltın, punto küçültün veya süreyi artırın.")
            else:
                self.look_panel.set_overflow_warning("")
        except Exception:                        # noqa: BLE001
            self.preview.set_panel(None)

    def _on_text_moved(self, nx: float, ny: float) -> None:
        """Önizlemede yazı bloğu sürüklendi → projeye yaz (render aynı sonucu verir)."""
        if self._loading:
            return
        self.spec.text.offset_x = float(nx)
        self.spec.text.offset_y = float(ny)
        self.dirty = True
        self._autosave_timer.start()

    # -------------------------------------------------------- arka plan
    def _detect_points(self, notify: bool = False) -> None:
        """Arka plandan fener/ışık noktalarını otomatik bulur."""
        spec = self.spec
        try:
            from ..core.light_points import find_light_points
            from ..core.renderer import _quick_background
            from ..core.text import build_layout

            image = _quick_background(spec.background, 1080, 1920)
            layout = build_layout(spec.text, spec.width, spec.height, spec.duration)
            top_ratio = 0.0
            if layout.panel_rect:
                top_ratio = layout.panel_rect[1] / spec.height
            points = find_light_points(image, max_points=8, exclude_top=top_ratio)
            spec.background.glow_points = [[round(p.x, 4), round(p.y, 4)] for p in points]
            self.preview.set_glow_points(spec.background.glow_points)
            if notify:
                self._set_status(f"{len(points)} ışık noktası bulundu.")
        except Exception as exc:                 # noqa: BLE001
            self._log(f"Işık noktası bulunamadı: {exc}")
            if notify:
                self._set_status("Işık noktası bulunamadı (arka plan çok karanlık olabilir).")

    def _generate_background(self) -> None:
        if self._bg_worker is not None and self._bg_worker.isRunning():
            return
        self._collect_spec()
        spec = self.spec.copy()
        settings = dict(self.settings)
        self.look_panel.btn_generate.setEnabled(False)
        self._set_status("Arka plan üretiliyor (Cloudflare)…")

        def job(ctx):
            from ..core.renderer import resolve_background

            prepared = resolve_background(spec.background, settings, ctx, 1080, 1920)
            return prepared

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(self._on_background_ready)
        worker.failed.connect(self._on_background_failed)
        worker.finished.connect(lambda: self.look_panel.btn_generate.setEnabled(True))
        self._bg_worker = worker
        self._workers.append(worker)
        worker.start()

    def _on_background_ready(self, prepared) -> None:
        spec = self.spec
        if prepared.source_path:
            spec.background.image_path = prepared.source_path
            if prepared.used_mode in ("ai", "image"):
                spec.background.mode = prepared.used_mode
        if prepared.warning:
            self._log("⚠ " + prepared.warning)
            self._set_status(prepared.warning)
        self._load_into_ui()
        self._detect_points()
        self._on_edited()
        self._render_preview_async()

    def _on_background_failed(self, message: str) -> None:
        first = message.splitlines()[0] if message else "bilinmeyen hata"
        self._log("Arka plan hatası: " + first)
        self._set_status("Arka plan üretilemedi")
        _error_box(self, "Arka plan üretilemedi",
                   "Yapay zekâ arka planı oluşturulamadı. Prosedürel modu deneyebilirsiniz.",
                   message)

    def _pick_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Arka plan görseli", "",
            "Görseller (*.png *.jpg *.jpeg *.webp *.bmp)")
        if path:
            self._apply_image_path(path)

    def _apply_image_path(self, path: str) -> None:
        if not Path(path).is_file():
            return
        try:
            from ..backgrounds import store

            asset = store.import_image(path)
            target = str(asset.path)
        except (OSError, ValueError):
            target = path
        self.spec.background.mode = "image"
        self.spec.background.image_path = target
        self.look_panel.image_label.setText(Path(target).name)
        self._load_into_ui()
        self._detect_points()
        self._on_edited()
        self._render_preview_async()
        self._set_status(f"Görsel kullanılıyor: {Path(target).name}")

    def _paste_image(self) -> None:
        """Panodan görsel yapıştır (Ctrl+V).

        Metin alanına yapıştırmayı engellemez: odak bir metin alanındaysa
        kısayol devre dışı kalır, normal yapıştırma olur.
        """
        focus = self.focusWidget()
        if isinstance(focus, (QLineEdit, QPlainTextEdit)):
            focus.paste()
            return
        image = QGuiApplication.clipboard().image()
        if image.isNull():
            self._set_status("Panoda görsel yok.")
            return
        import tempfile

        path = Path(tempfile.gettempdir()) / f"muslim_pano_{int(time.time())}.png"
        if image.save(str(path), "PNG"):
            self._apply_image_path(str(path))

    # =============================================================== müzik
    def _refresh_library(self) -> None:
        from ..core.music_library import load_catalog

        tracks = load_catalog()
        self._tracks = {track.id: track for track in tracks}
        labels = []
        for track in tracks:
            labels.append((track.id, track.label()))
        self.music_panel.set_library(labels)

    def _current_track(self):
        track_id = self.music_panel.selected_track_id()
        return getattr(self, "_tracks", {}).get(track_id)

    def _preview_track(self) -> None:
        track = self._current_track()
        if track is not None and track.exists:
            self.player.load_file(track.path)

    def _generate_music(self) -> None:
        from ..core.music_builtin import generate_music

        if self.music_panel.btn_generate.isEnabled() is False:
            return
        self._collect_spec()
        music = self.spec.music
        duration = float(self.spec.duration)
        seed = int(music.seed)
        self.music_panel.btn_generate.setEnabled(False)
        self._set_status("Müzik üretiliyor (yerleşik)…")

        def job(ctx):
            ctx.progress(20.0, "Sentezleniyor…")
            from ..core.music_library import save_generated

            audio, sr = generate_music(music, duration, seed=seed)
            track = save_generated(audio, sr, spec=music)
            return track

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(self._on_music_generated)
        worker.failed.connect(lambda msg: _error_box(self, "Müzik üretilemedi",
                                                     "Müzik sentezlenemedi.", msg))
        worker.finished.connect(lambda: self.music_panel.btn_generate.setEnabled(True))
        self._workers.append(worker)
        worker.start()

    def _on_music_generated(self, track) -> None:
        self._refresh_library()
        # üretilen müziği seç ve kullan
        for i in range(self.music_panel.track_list.count()):
            item = self.music_panel.track_list.item(i)
            if item.data(Qt.UserRole) == track.id:
                self.music_panel.track_list.setCurrentItem(item)
                break
        self.spec.music.path = str(track.path)
        self.spec.music.title = track.title
        self.spec.music.source = track.describe()
        self.music_panel.mode_combo.setCurrentIndex(
            self.music_panel.mode_combo.findData("library"))
        if track.source == "builtin":
            self.spec.music.seed = int(track.seed or self.spec.music.seed)
            for key, label in self._maqam_labels().items():
                if label.lower() == str(track.maqam or "").lower():
                    self.spec.music.maqam = key
                    break
        self._on_edited()
        if self.player.load_file(track.path):
            self.player.toggle()
        self._set_status(f"✓ Müzik hazır: {track.label()}")

    @staticmethod
    def _maqam_labels() -> dict[str, str]:
        from ..core.music_model import MAQAM_CHOICES

        return dict(MAQAM_CHOICES)

    def _generate_ai_music(self) -> None:
        from ..services import lyria

        if not self.settings.get("gemini_api_key", ""):
            _error_box(self, "Gemini anahtarı gerekli",
                       "Lyria mevcut Gemini anahtarını kullanır (ek anahtar gerekmez).",
                       "Ayarlar → API Anahtarları bölümünden ücretsiz anahtarınızı girin.")
            return
        self._collect_spec()
        prompt = (self.music_panel.lyria_prompt.toPlainText().strip()
                  or lyria.DEFAULT_PROMPTS[0])
        duration = float(self.spec.duration)
        key = self.settings.get("gemini_api_key", "")
        music = self.spec.music
        self.music_panel.btn_ai.setEnabled(False)
        self._set_status("Lyria müziği isteniyor (deneysel)…")

        def job(ctx):
            from ..core.music_builtin import apply_reverb, normalize
            from ..core.music_library import save_ai_audio
            from ..core.music_model import mood_of

            ctx.progress(10.0, "Lyria bağlanıyor…")
            result = lyria.generate(prompt, duration, api_key=key,
                                    bpm=int(mood_of(music)["bpm"]))
            audio = normalize(apply_reverb(result.audio, result.sample_rate, mix=0.25))
            return save_ai_audio(audio, result.sample_rate, prompt=result.prompt,
                                 duration=duration)

        def failed(message: str) -> None:
            self.music_panel.btn_ai.setEnabled(True)
            self._set_status("Lyria kullanılamadı — yerleşik üreticiye geçildi")
            self._log(f"Lyria: {message}")
            _error_box(self, "Lyria kullanılamıyor",
                       "Deneysel model erişilemedi; yerleşik üretici ile devam ediliyor.",
                       message)
            self.music_panel.mode_combo.setCurrentIndex(
                self.music_panel.mode_combo.findData("builtin"))
            self._generate_music()

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(self._on_music_generated)
        worker.failed.connect(failed)
        worker.finished.connect(lambda: self.music_panel.btn_ai.setEnabled(True))
        self._workers.append(worker)
        worker.start()

    def _use_selected_track(self) -> None:
        track = self._current_track()
        if track is None:
            self._set_status("Kütüphaneden bir müzik seçin.")
            return
        self.spec.music.path = str(track.path)
        self.spec.music.title = track.title
        self.spec.music.source = track.describe()
        self.spec.music.mode = "library"
        self.music_panel.mode_combo.setCurrentIndex(
            self.music_panel.mode_combo.findData("library"))
        self._on_edited()
        self._set_status(f"Müzik: {track.label()}")

    def _import_music_file(self) -> None:
        from ..core.music_library import import_file

        path, _ = QFileDialog.getOpenFileName(
            self, "Müzik dosyası", "", "Ses dosyaları (*.mp3 *.wav *.ogg *.m4a *.aac)")
        if not path:
            return
        try:
            track = import_file(path)
        except (OSError, ValueError) as exc:
            _error_box(self, "Müzik eklenemedi", "Dosya kütüphaneye kopyalanamadı.", str(exc))
            return
        self._refresh_library()
        self._set_status(f"Eklendi: {track.title} — telif sorumluluğu sizde.")

    def _delete_music_track(self) -> None:
        from ..core.music_library import remove_track

        track = self._current_track()
        if track is None:
            return
        if QMessageBox.question(self, "Müziği sil",
                                f"“{track.title or track.filename}” silinsin mi?",
                                QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) != QMessageBox.Yes:
            return
        remove_track(track.id)
        self._refresh_library()
        self._set_status("Müzik silindi.")

    def _test_audio(self) -> None:
        from .audio_player import describe_backends

        self._refresh_settings_summary()
        self._set_status(describe_backends())

    # ============================================================== render
    def _refresh_output_label(self) -> None:
        out = self.settings.get("output_dir") or str(default_output_dir())
        self.output_label.setText(f"Çıktı: {out}")
        self.output_label.setToolTip(out)

    def _pick_output_dir(self) -> None:
        current = self.settings.get("output_dir") or str(default_output_dir())
        path = QFileDialog.getExistingDirectory(self, "Çıktı klasörü", current)
        if path:
            self.settings["output_dir"] = path
            try:
                save_settings(self.settings)
            except OSError:
                pass
            self._refresh_output_label()
            self._set_status(f"Çıktı klasörü: {path}")

    def _render_video(self) -> None:
        if self.render_worker is not None and self.render_worker.isRunning():
            return
        self._autosave()
        spec = self.spec.copy()
        out_dir = self.settings.get("output_dir") or str(default_output_dir())
        settings = dict(self.settings)
        settings["output_dir"] = out_dir
        self._log(f"Render: {spec.text.title or 'adsız'} → {out_dir}")
        self.progress.setValue(0)
        self._set_rendering(True, "Render başlıyor…")
        self._started_at = time.time()
        self._last_video = None
        self.btn_show.setEnabled(False)

        worker = RenderWorker(spec, out_dir, settings,
                              crf=int(self.settings.get("crf", 18)),
                              preset=self.settings.get("encoder_preset", "fast"),
                              parent=self)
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

    def _set_rendering(self, running: bool, label: str = "") -> None:
        self.btn_render.setEnabled(not running)
        self.btn_cancel.setEnabled(running)
        self.btn_preview.setEnabled(not running)
        self.look_panel.btn_generate.setEnabled(not running)
        if label:
            self.render_status.setText(label)

    def _cancel_render(self) -> None:
        if self.render_worker is not None and self.render_worker.isRunning():
            self.render_worker.request_cancel()
            self.render_status.setText("İptal ediliyor…")
            self.btn_cancel.setEnabled(False)
            self._log("İptal istendi")

    def _on_progress(self, value: float, message: str) -> None:
        self.progress.setValue(int(max(0.0, min(100.0, value)) * 10))
        if message:
            self.render_status.setText(message)

    def _on_render_done(self, result) -> None:
        self.progress.setValue(1000)
        self.render_status.setText(f"Bitti: {result.video_path.name} "
                                   f"({result.elapsed:.0f} sn)")
        self._log(f"✓ {result.video_path} · {result.frames} kare · {result.elapsed:.1f} sn")
        for warning in result.warnings:
            self._log("⚠ " + warning)
        self._last_video = Path(result.video_path)
        self.btn_show.setEnabled(self._last_video.exists())
        self._set_status(f"Video hazır: {self._last_video.name}")
        # taslağı "Tamamlandı" işaretle
        try:
            drafts_mod.save_project(self.project, self.draft_id or None, done=True)
            self._refresh_drafts()
        except OSError:
            pass
        if self.settings.get("auto_open_output", False):
            self._open_path(self._last_video.parent)
        if result.warnings:
            _error_box(self, "Video üretildi (uyarılar var)",
                       f"{self._last_video.name} üretildi; bazı uyarılar var.",
                       "\n".join(f"• {w}" for w in result.warnings))

    def _on_render_failed(self, message: str) -> None:
        first = message.splitlines()[0] if message else "bilinmeyen hata"
        self.render_status.setText("Render başarısız")
        self.progress.setValue(0)
        self._log("✗ Render hatası: " + first)
        _error_box(self, "Render tamamlanamadı",
                   "Video üretilemedi. Ayarları kontrol edip yeniden deneyin "
                   "(günlük dosyasında ayrıntı var).", message)

    def _on_render_cancelled(self) -> None:
        self.render_status.setText("İptal edildi")
        self.progress.setValue(0)
        self._set_status("Render iptal edildi.")

    def _show_in_folder(self) -> None:
        if self._last_video is None:
            return
        import sys

        from ..core import subproc

        if sys.platform.startswith("win"):
            # explorer: konsol penceresi açılmadan (tek geçiş noktası)
            if not subproc.detach(["explorer", "/select,", str(self._last_video)]):
                self._open_path(self._last_video.parent)
        else:
            self._open_path(self._last_video.parent)

    # ------------------------------------------------- metin otomatik yerleşim
    def _auto_place_text(self) -> None:
        """Metni ışık noktalarından uzak, güvenli alana otomatik yerleştirir.

        Arka planın parlama/detay haritası üzerinden ``core.placement`` skoru
        kullanılır; sonuç sürükleme ile aynı normalize (0–1) koordinatlara yazılır.
        """
        from ..core.placement import suggest_offsets
        from ..core.runner import JobContext
        from ..core.renderer import resolve_background

        self._collect_spec()
        spec = self.spec.copy()
        ctx = JobContext()
        self._set_status("Metin yerleşimi hesaplanıyor…")

        def job(_ctx):
            prepared = resolve_background(spec.background, self.settings, ctx, 540, 960)
            image = prepared.image
            if image is None:
                from ..backgrounds import procedural

                image, _points = procedural.render(spec.background.procedural_preset,
                                                   540, 960, spec.background.seed)
            cx, cy = suggest_offsets(image)
            return cx, cy

        def ok(pair) -> None:
            cx, cy = pair
            self.spec.text.offset_x = float(cx)
            self.spec.text.offset_y = float(cy)
            self._update_panel_geometry()
            self.dirty = True
            self._refresh_header()
            self._refresh_preview_soon()
            self._autosave_timer.start()
            self._set_status(f"Metin otomatik yerleştirildi (%{cx * 100:.0f}, %{cy * 100:.0f}).")

        def failed(message: str) -> None:
            self._set_status("Otomatik yerleşim: " + message.splitlines()[0])

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(ok)
        worker.failed.connect(failed)
        self._workers.append(worker)
        worker.start()

    # ========================================================== seslendirme
    def _narration_panel_state(self):
        """Paneldeki ayarları spec'e yazar; anahtar kontrolü için değer döner."""
        self._collect_spec()
        narration = self.spec.narration
        narration.voice = "Fola"
        return narration

    def _narration_text(self) -> str:
        from ..services.narration_model import narration_text

        spec = self.spec
        return narration_text(spec.text.title, spec.text.subtitle, spec.text.body)

    def _narration_generate(self, force: bool = False) -> None:
        """Seslendirmeyi üretir (tek yol: ``services.narration_service``).

        Arayüz servis katmanının **yalnızca** :mod:`narration_service` içindeki
        fonksiyonlarını çağırır; iç hata metinleri kullanıcıya gösterilmez
        ("Ayrıntıyı göster" altında tutulur).
        """
        from ..services import narration_service
        from ..services.keys import load_keys

        narration = self._narration_panel_state()
        if not narration.enabled:
            self._set_status("Seslendirme kapalı.")
            self.narration_panel.set_status("Seslendirme kapalı.", error=False)
            return
        text = self._narration_text()
        if not text.strip():
            self.narration_panel.set_status("Okunacak metin boş.", error=True)
            return
        if not load_keys(self.settings):
            self.narration_panel.set_status(
                "Gemini API anahtarı yok. Ayarlar → API Anahtarları.", error=True)
            _error_box(self, "Gemini anahtarı yok",
                       "Seslendirme için ücretsiz Gemini API anahtarı gerekli.",
                       "Ayarlar → API Anahtarları → Gemini anahtarları → Ekle")
            return
        if force:
            # "Yeniden üret": disk önbelleğini atla
            narration.path = ""

        self.narration_panel.set_status("Ses üretiliyor…")
        self._set_status("Seslendirme üretiliyor…")
        settings_snapshot = dict(self.settings)
        voice = narration.voice or "Fola"
        style = narration.style

        def job(ctx):
            ctx.progress(3.0, "Gemini'ye bağlanılıyor…", force=True)
            return narration_service.synthesize(text, settings_snapshot, voice=voice,
                                               style=style, use_cache=not force)

        def ok(outcome) -> None:
            if getattr(outcome, "ok", False) and outcome.path:
                self.spec.narration.path = str(outcome.path)
                self.spec.narration.duration = float(outcome.duration)
                self.spec.narration.spoken_text = text
                self.spec.narration.error = ""
                self.narration_panel.text_preview.setPlainText(text)
                if not self.spec.narration.duration_locked:
                    new_duration = min(60.0, max(3.0, outcome.duration
                                                 + self.spec.narration.lead_in
                                                 + self.spec.narration.tail))
                    if abs(new_duration - self.spec.duration) > 0.1:
                        self.spec.duration = new_duration
                        slider = self.content_panel.duration_slider
                        slider.blockSignals(True)
                        slider.setValue(int(round(new_duration)))
                        slider.blockSignals(False)
                        self.content_panel.duration_label.setText(f"{new_duration:.0f} sn")
                self.dirty = True
                self._refresh_header()
                extra = f" · {outcome.key_used}" if outcome.key_used else ""
                self.narration_panel.set_status(
                    f"Hazır · {outcome.duration:.1f} sn · {outcome.voice}{extra}"
                    + (" · önbellek" if outcome.cached else ""))
                self._set_status("Seslendirme hazır.")
                for warning in getattr(outcome, "warnings", []) or []:
                    _error_box(self, "Seslendirme uyarısı", warning)
                self._autosave_timer.start()
                self._refresh_preview_soon()
                return
            # Başarısız: kullanıcı dostu mesaj + ayrıntı
            self.spec.narration.error = getattr(outcome, "message", "") or "Seslendirme yapılmadı"
            self.narration_panel.set_status(self.spec.narration.error, error=True)
            self._set_status("Seslendirme yapılmadı (video müzikle üretilecek).")
            _error_box(self, "Seslendirme yapılamadı",
                       getattr(outcome, "message", "") or "Seslendirme yapılmadı.",
                       getattr(outcome, "detail", "") or "")

        def failed(message: str) -> None:
            # Servis istisna atmaz; buraya yalnızca beklenmedik hata düşer.
            from ..services.narration_service import friendly_error

            summary, detail, _kind, _q = friendly_error(RuntimeError(message.splitlines()[0]))
            self.narration_panel.set_status(summary, error=True)
            self._set_status("Seslendirme: " + summary)
            _error_box(self, "Seslendirme yapılamadı", summary, detail + "\n\n" + message)

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(ok)
        worker.failed.connect(failed)
        worker.progress.connect(
            lambda v, m="": self.narration_panel.set_status(m or "Ses üretiliyor…"))
        self._workers.append(worker)
        worker.start()

    def _narration_preview(self) -> None:
        self._narration_generate()

    def _narration_regenerate(self) -> None:
        self._narration_generate(force=True)

    def _narration_fetch_voices(self) -> None:
        """``GET /v1beta/voices`` — “Fola” büyük/küçük harf duyarsız aranır."""
        from ..services import narration_service
        from ..services.keys import load_keys

        if not load_keys(self.settings):
            self.narration_panel.set_voice_warning("Ses listesi için Gemini anahtarı gerekli.")
            return
        self.narration_panel.set_voice_warning("")
        self.narration_panel.btn_voices.setEnabled(False)
        self.narration_panel.set_status("Ses listesi alınıyor…")
        settings_snapshot = dict(self.settings)

        def job(_ctx):
            return narration_service.list_voices(settings_snapshot)

        def ok(outcome) -> None:
            if not getattr(outcome, "ok", False):
                self.narration_panel.set_voice_warning(outcome.message)
                self.narration_panel.set_status(outcome.message, error=True)
                return
            count = len(outcome.voices)
            self.spec.narration.voice = outcome.voice or "Fola"
            label = self.spec.narration.voice
            self.narration_panel.voice_label.setText(f"{label}  ({count} ses bulundu)")
            if outcome.voice_found:
                self.narration_panel.set_voice_warning("")
                self.narration_panel.set_status(outcome.message)
            else:
                self.narration_panel.set_voice_warning(" · ".join(outcome.warnings))
                self.narration_panel.set_status("Ses listesi alındı; “Fola” bulunamadı.",
                                                error=True)

        def failed(message: str) -> None:
            from ..services.narration_service import friendly_error

            summary, _detail, _kind, _q = friendly_error(RuntimeError(message.splitlines()[0]))
            self.narration_panel.set_voice_warning(summary)

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(ok)
        worker.failed.connect(failed)
        worker.finished.connect(lambda: self.narration_panel.btn_voices.setEnabled(True))
        self._workers.append(worker)
        worker.start()

    # ==================================================== telifsiz müzik arama
    def _search_free_music(self) -> None:
        from ..services.music_search import MusicSearchError, search_all

        self.music_panel.btn_search_music.setEnabled(False)
        self._set_status("Telifsiz müzik aranıyor…")
        key = self.settings.get("freesound_api_key", "")

        def job(ctx):
            ctx.progress(1.0, "Aranıyor…", force=True)
            return search_all(freesound_key=key)

        def ok(payload) -> None:
            results, warnings = payload
            self.music_panel.set_search_results(results)
            if results:
                self._set_status(f"{len(results)} telifsiz parça bulundu.")
            else:
                self._set_status("Sonuç yok — ağ bağlantısını kontrol edin.")
            if warnings:
                self._log("Müzik arama uyarıları: " + "; ".join(warnings))

        def failed(message: str) -> None:
            self._set_status("Müzik araması: " + message.splitlines()[0])

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(ok)
        worker.failed.connect(failed)
        worker.finished.connect(lambda: self.music_panel.btn_search_music.setEnabled(True))
        self._workers.append(worker)
        worker.start()

    def _preview_free_music(self) -> None:
        result = self.music_panel.selected_search_result()
        if result is None:
            self._set_status("Önce listeden bir parça seçin.")
            return
        self.player.load_url(result.audio_url)

    def _use_free_music(self) -> None:
        """Seçili sonucu indirir, kütüphaneye ekler ve projeye müzik yapar."""
        from ..services.music_search import download, write_attribution
        from ..core.music_library import music_dir

        result = self.music_panel.selected_search_result()
        if result is None:
            self._set_status("Önce listeden bir parça seçin.")
            return
        self.music_panel.btn_use_result.setEnabled(False)
        self._set_status("Parça indiriliyor…")

        def job(ctx):
            path = download(result, music_dir() / "telifsiz")
            note = write_attribution(result, path)
            return path, note

        def ok(payload) -> None:
            path, note = payload
            spec = self.spec
            spec.music.mode = "search"
            spec.music.path = str(path)
            spec.music.title = result.title
            spec.music.volume = max(0.1, spec.music.volume)
            spec.music.fade_in = 1.5
            spec.music.fade_out = 2.5
            self.music_panel.mode_combo.setCurrentIndex(
                max(0, self.music_panel.mode_combo.findData("search")))
            self._refresh_library()
            self._on_edited()
            self._set_status(f"Telifsiz parça kullanılıyor: {result.title}"
                             + (" · atıf dosyası yazıldı" if note else ""))
            if result.requires_attribution:
                _error_box(self, "Atıf gerekli (CC BY)",
                           "Bu parça CC BY lisanslı: videonun açıklamasına atıf ekleyin.",
                           f"{result.title} — {result.creator} ({result.source})\n"
                           f"{result.page_url}\n"
                           + (f"Atıf dosyası: {note}" if note else ""))

        def failed(message: str) -> None:
            self._set_status("İndirme başarısız: " + message.splitlines()[0])

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(ok)
        worker.failed.connect(failed)
        worker.finished.connect(lambda: self.music_panel.btn_use_result.setEnabled(True))
        self._workers.append(worker)
        worker.start()

    # ============================================================ diyaloglar
    def _open_settings(self) -> None:
        dialog = SettingsDialog(self.settings, parent=self)
        if dialog.exec():
            # SettingsDialog değerleri kendisi yazar; diski yeniden okuyoruz
            self.settings = load_settings()
            self._refresh_settings_summary()
            self._refresh_output_label()
            self._set_status("Ayarlar kaydedildi.")

    def _open_quran(self) -> None:
        dialog = QuranDialog(parent=self)
        if dialog.exec() and (dialog.result_title or dialog.result_body):
            if dialog.result_title:
                self.spec.text.title = dialog.result_title
            if dialog.result_subtitle:
                self.spec.text.subtitle = dialog.result_subtitle
            if dialog.result_body:
                self.spec.text.body = dialog.result_body
            self._load_into_ui()
            self._on_edited()
            self._render_preview_async()
            self._set_status("Metin getirildi — kontrol edip düzenleyebilirsiniz.")

    def _suggest_metadata(self) -> None:
        from ..services.gemini import GeminiClient

        key = self.settings.get("gemini_api_key", "")
        if not key:
            _error_box(self, "Gemini anahtarı yok",
                       "Meta veri önerisi için ücretsiz Gemini anahtarı gerekli.",
                       "Ayarlar → API Anahtarları")
            return
        client = GeminiClient(key, preferred_model=self.settings.get("gemini_model", ""))
        spec = self.spec
        self.content_panel.btn_gemini.setEnabled(False)
        self._set_status("Gemini öneri hazırlıyor…")

        def job(_ctx):
            return client.suggest_metadata(spec.text.title, spec.text.subtitle)

        def ok(suggestion) -> None:
            self.content_panel.meta_title.setText(suggestion.title)
            self.content_panel.meta_desc.setPlainText(suggestion.description)
            self.content_panel.meta_tags.setText(" ".join(suggestion.hashtags))
            self._on_edited()
            self._set_status("Öneri uygulandı.")

        def failed(message: str) -> None:
            first = message.splitlines()[0] if message else "bilinmeyen hata"
            self._set_status("Gemini: " + first)
            if "limit = 0" in message or "limit 0" in message:
                # Bu model anahtara kapalı; diğer modeller servis katmanında denendi.
                _error_box(self, "Gemini modeli kullanılamıyor",
                           "Seçili model ücretsiz anahtarınızda kullanılamıyor (günlük "
                           "limit 0). Ayarlar → Gemini modelini değiştirin.", message)
                return
            _error_box(self, "Gemini önerisi alınamadı", first, message)

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(ok)
        worker.failed.connect(failed)
        worker.finished.connect(lambda: self.content_panel.btn_gemini.setEnabled(True))
        self._workers.append(worker)
        worker.start()

    def _suggest_prompts(self) -> None:
        from ..services.gemini import GeminiClient

        key = self.settings.get("gemini_api_key", "")
        if not key:
            _error_box(self, "Gemini anahtarı yok", "Prompt varyasyonu için anahtar gerekli.",
                       "Ayarlar → API Anahtarları")
            return
        client = GeminiClient(key, preferred_model=self.settings.get("gemini_model", ""))
        base = self.look_panel.prompt_edit.toPlainText().strip()
        self.content_panel.btn_bg_variants.setEnabled(False)

        def job(_ctx):
            return client.suggest_background_prompts(base, count=3)

        def ok(prompts) -> None:
            choice, accepted = QInputDialog.getItem(
                self, "Prompt varyasyonu", "Bir varyasyon seçin:", list(prompts), 0, False)
            if accepted and choice:
                self.look_panel.prompt_edit.setPlainText(choice)
                self._on_edited()
            self._set_status("Prompt varyasyonları hazır.")

        def failed(message: str) -> None:
            first = message.splitlines()[0] if message else "bilinmeyen hata"
            _error_box(self, "Prompt varyasyonu alınamadı", first, message)

        worker = FunctionWorker(job, parent=self)
        worker.finished_ok.connect(ok)
        worker.failed.connect(failed)
        worker.finished.connect(lambda: self.content_panel.btn_bg_variants.setEnabled(True))
        self._workers.append(worker)
        worker.start()

    def _open_about(self) -> None:
        AboutDialog(parent=self).exec()

    def _open_logs(self) -> None:
        from ..logging_setup import current_log_path

        # ``current_log_path`` bir **modül değişkeni** (Path | None); çağrılamaz.
        path = current_log_path() if callable(current_log_path) else current_log_path
        if path is not None and Path(path).exists():
            self._open_path(Path(path).parent)
        else:
            self._open_path(app_home() / "logs")

    def _on_preview_quality_changed(self, value: str) -> None:
        self.settings["preview_quality"] = value
        try:
            save_settings(self.settings)
        except OSError as exc:
            self._log(f"Ayar kaydedilemedi: {exc}")
        self.preview_engine.set_quality(value)
        self._set_status(f"Önizleme kalitesi: {value}")

    def _refresh_settings_summary(self) -> None:
        from .audio_player import describe_backends

        settings = self.settings
        keys = []
        keys.append("Cloudflare: " + ("girildi" if settings.get("cloudflare_api_token")
                                      else "yok"))
        keys.append("Gemini: " + ("girildi" if settings.get("gemini_api_key") else "yok"))
        model = settings.get("gemini_model") or "otomatik"
        keys.append(f"Gemini modeli: {model}")
        from ..config import config_path

        paths = (f"Veri: {app_home()}\n"
                 f"Ayar dosyası: {config_path()}\n"
                 f"Çıktı: {settings.get('output_dir') or default_output_dir()}")
        self.settings_panel.set_summary(" · ".join(keys), paths,
                                        "Ses: " + describe_backends())

    # ============================================================== yardımcı
    def _set_status(self, text: str) -> None:
        self._status_text = text
        if hasattr(self, "render_status") and not self.btn_cancel.isEnabled():
            self.render_status.setText(text)

    def _log(self, text: str) -> None:
        try:
            from ..logging_setup import log_line

            log_line(text)
        except Exception:                        # noqa: BLE001
            pass

    def _open_path(self, path) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        if path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    # ============================================================== olaylar
    def dragEnterEvent(self, event) -> None:      # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event) -> None:           # noqa: N802
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path and path.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp")):
                self._apply_image_path(path)
                event.acceptProposedAction()
                return
            if path and path.lower().endswith(".mstemplate"):
                self._apply_template(path)
                event.acceptProposedAction()
                return
        super().dropEvent(event)

    def closeEvent(self, event) -> None:          # noqa: N802
        # Kapanış bayrağı: çalışan önizleme/ses işleri bir sonraki adımda çıkar.
        self._closing = True
        if self.render_worker is not None and self.render_worker.isRunning():
            answer = QMessageBox.question(
                self, "Render sürüyor", "Render sürüyor. Yine de kapatılsın mı?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            self.render_worker.request_cancel()
        try:
            self._collect_spec()
            drafts_mod.save_project(self.project, self.draft_id or None)
        except (OSError, ValueError):
            pass
        self.player.cleanup()
        try:
            self.video_player.cleanup()          # QMediaPlayer + kaynağı bırak
        except Exception:                        # noqa: BLE001 - kapanışı engellemesin
            pass
        # Zamanlayıcıları durdur, çalışan işçileri bekle:
        # pencere kapanırken QThread'in yok edilmesi çökme sebebidir.
        self._autosave_timer.stop()
        try:
            self.preview_engine.shutdown()
        except Exception:                        # noqa: BLE001 - kapanışı engellemesin
            pass
        for worker in list(self._workers):
            try:
                if worker.isRunning():
                    request_cancel = getattr(worker, "request_cancel", None)
                    if request_cancel is not None:
                        request_cancel()
                    wait = getattr(worker, "wait", None)
                    if wait is not None:
                        wait(20000)
            except RuntimeError:
                pass
        super().closeEvent(event)

    def showEvent(self, event) -> None:           # noqa: N802
        super().showEvent(event)
        self._refresh_drafts()


__all__ = ["MainWindow", "PREVIEW_SIZES"]
