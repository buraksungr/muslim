"""Arayüz testleri: çerçevesiz pencere, önizleme sürükleme/mıknatıs, paneller.

Qt başsız (offscreen) çalıştırılır; sistemde Qt yoksa testler atlanır.
Bu dosya, v1.1.0'da değişen **davranışı** doğrular:

* Önizleme yalnızca 9:16 ve pencere yüksekliğini doldurur.
* Yazı bloğu sürüklenince normalize konum üretilir; merkeze yaklaşınca mıknatıs
  yapışır (0.5) ve kılavuz belirir.
* Render aynı konumu kullanır: ``text.build_layout`` paneli, sürükleme sonucu
  oluşan ``offset_x/offset_y`` ile **aynı** yere koyar (önizleme == render).
* Kenar çubuğunda 6 bölüm vardır ve kuyruk düğmesi yoktur.
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PySide6 = pytest.importorskip("PySide6")

_CREATED: list = []          # testlerde açılan pencereler (temizlik için)

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from muslim_studio.core.text import build_layout  # noqa: E402
from muslim_studio.core.models import VideoSpec  # noqa: E402


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    yield application
    # Kapanışta hâlâ çalışan iş parçacıklarını bekle: aksi hâlde Qt
    # "QThread: Destroyed while thread is still running" uyarısı verir.
    for widget in _CREATED:
        for worker in getattr(widget, "_workers", []):
            try:
                if worker.isRunning():
                    worker.wait(15000)
            except RuntimeError:
                pass


@pytest.fixture()
def preview(app):
    from muslim_studio.ui.preview import VideoPreview

    widget = VideoPreview()
    widget.resize(700, 900)
    widget.set_panel((0.24, 0.24, 0.5, 0.5))
    widget.show()
    app.processEvents()
    yield widget
    widget.close()


def test_preview_is_vertical_and_fills_height(preview):
    rect = preview.video_rect()
    assert rect.height() == pytest.approx(900 - 12, abs=1.5)   # yüksekliği doldurur
    assert rect.width() / rect.height() == pytest.approx(1080 / 1920, rel=1e-3)


def test_preview_snaps_to_center_with_guides(preview):
    vr = preview.video_rect()
    center = QPointF(vr.center().x() + 3, vr.center().y() - 2)
    preview._move_panel_to(center)
    assert preview._panel[0] == pytest.approx(0.25)          # merkezlenmiş panel
    assert preview._panel[1] == pytest.approx(0.25)
    assert preview._guides == (True, True)


def test_preview_reports_normalized_center(preview):
    received: list[tuple[float, float]] = []
    preview.text_moved.connect(lambda x, y: received.append((x, y)))
    vr = preview.video_rect()
    preview._move_panel_to(QPointF(vr.x() + vr.width() * 0.4,
                                   vr.y() + vr.height() * 0.7))
    assert received
    nx, ny = received[-1]
    assert 0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0


def test_preview_clamps_inside_frame(preview):
    vr = preview.video_rect()
    preview._move_panel_to(QPointF(vr.x() - 500, vr.y() + vr.height() + 500))
    x, y, w, h = preview._panel
    assert x >= -1e-6 and y >= -1e-6
    assert x + w <= 1.0 + 1e-6 and y + h <= 1.0 + 1e-6


def test_drag_position_matches_render_layout():
    """Önizlemede sürüklenen konum, render'daki panel dikdörtgeniyle aynı olmalı."""
    spec = VideoSpec()
    spec.text.offset_x = 0.42
    spec.text.offset_y = 0.68
    layout = build_layout(spec.text, spec.width, spec.height, spec.duration)
    rect = layout.panel_rect
    assert rect is not None
    cx = (rect[0] + rect[2] / 2) / spec.width
    cy = (rect[1] + rect[3] / 2) / spec.height
    assert cx == pytest.approx(0.42, abs=0.01)
    assert cy == pytest.approx(0.68, abs=0.01)


def test_main_window_has_sections_and_no_queue(app, monkeypatch, tmp_path):
    monkeypatch.setenv("MUSLIM_STUDIO_HOME", str(tmp_path))
    from muslim_studio.ui.main_window import MainWindow
    from muslim_studio.ui.sidebar import NAV_ITEMS

    window = MainWindow()
    window.resize(1360, 900)
    _CREATED.append(window)
    window.show()
    app.processEvents()
    try:
        # "narration": Seslendirme bölümü — v1.2.0
        assert [key for key, _label, _icon in NAV_ITEMS] == [
            "content", "look", "music", "narration", "drafts", "templates", "settings"]
        for key, _label, _icon in NAV_ITEMS:
            window.sidebar.select(key)
            app.processEvents()
            assert window.stack.currentWidget() is window._panels[key]
        labels = " ".join(b.text().lower() for b in window.findChildren(QPushButton))
        for banned in ("kuyruk", "sıradaki", "önceki video", "sonraki video"):
            assert banned not in labels
        # tek render düğmesi + iptal + klasörde göster
        assert window.btn_render.isEnabled()
        assert not window.btn_cancel.isEnabled()
        assert not window.btn_show.isEnabled()
    finally:
        window.close()
        for worker in list(window._workers):
            try:
                if worker.isRunning():
                    worker.wait(20000)
            except RuntimeError:
                pass


def test_editing_text_creates_draft(app, monkeypatch, tmp_path):
    monkeypatch.setenv("MUSLIM_STUDIO_HOME", str(tmp_path))
    from muslim_studio.core import drafts
    from muslim_studio.ui.main_window import MainWindow

    window = MainWindow()
    _CREATED.append(window)
    window.show()
    app.processEvents()
    try:
        window.content_panel.body_edit.setPlainText("Yeni gövde metni")
        window._autosave()
        index = drafts.load_index()
        assert index and index[0].id == window.draft_id
    finally:
        window.close()
        for worker in list(window._workers):
            try:
                if worker.isRunning():
                    worker.wait(20000)
            except RuntimeError:
                pass
