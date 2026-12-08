"""Simge testleri (v1.2.1) — glif/emoji yok, gömülü SVG var.

Kullanıcı kabul ölçütleri:
* Hiçbir düğmenin simgesi ``isNull()`` değil.
* Simge gerçekten piksel üretir (boş saydam görsel değil).
* Simgeler oynat → durdur, hover ve pasif durumda da görünür.
* Depoda glif/emoji simge **yok** (kaynak taraması).
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QSize  # noqa: E402
from PySide6.QtGui import QIcon  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from muslim_studio.ui import icons  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
#: v1.2.0'da kullanılan ve artık **yasak** olan glifler
FORBIDDEN_GLYPHS = ["♪", "◫", "✦", "▤", "✎", "◉", "◍", "❐", "⚙", "★", "▶", "❚", "⟳",
                    "🔊", "🔇"]


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    yield instance


def alpha_sum(pixmap) -> int:
    image = pixmap.toImage()
    total = 0
    for x in range(image.width()):
        for y in range(image.height()):
            total += image.pixelColor(x, y).alpha()
    return total


# --------------------------------------------------------------------------- #
# Simge dosyaları
# --------------------------------------------------------------------------- #
def test_icon_folder_bundled():
    names = icons.available_icons()
    assert len(names) >= 20, names
    for required in ("play", "pause", "music", "render", "settings", "volume", "mute"):
        assert required in names


def test_svg_files_are_single_color():
    """SVG'ler tek renkli: yalnızca currentColor/stroke tanımı olmalı."""
    folder = icons.icons_dir()
    for path in folder.glob("*.svg"):
        text = path.read_text()
        assert "currentColor" in text or "stroke=" in text
        # Çok renkli/dolgu karışımı olmasın (tek renk ilkesi)
        fills = set(re.findall(r'fill="([^"]+)"', text)) - {"none", "currentColor"}
        assert not fills, f"{path.name}: çok renkli dolgu {fills}"


def test_no_glyph_icons_in_source():
    """Kaynakta glif/emoji simge kalmadı."""
    offenders = []
    for path in (ROOT / "muslim_studio").rglob("*.py"):
        if path.name == "icons.py":          # açıklama metninde geçebilir
            continue
        text = path.read_text(encoding="utf-8")
        for glyph in FORBIDDEN_GLYPHS:
            if glyph in text:
                offenders.append(f"{path.relative_to(ROOT)}: {glyph!r}")
    assert not offenders, offenders


# --------------------------------------------------------------------------- #
# QIcon davranışı
# --------------------------------------------------------------------------- #
def test_every_icon_is_non_null_with_pixels(app):
    for name in icons.available_icons():
        icon: QIcon = icons.icon(name)
        assert not icon.isNull(), name
        pixmap = icon.pixmap(QSize(24, 24))
        assert not pixmap.isNull(), name
        assert alpha_sum(pixmap) > 0, f"{name}: simge saydam/boş"


def test_unknown_icon_falls_back_to_visible_icon(app):
    icon = icons.icon("bu-simge-yok")
    assert not icon.isNull()
    assert alpha_sum(icon.pixmap(QSize(24, 24))) > 0


def test_hover_and_disabled_states_differ(app):
    normal = icons.render_pixmap("play", 24, icons.COLOR_NORMAL).toImage()
    hover = icons.render_pixmap("play", 24, icons.COLOR_HOVER).toImage()
    disabled = icons.render_pixmap("play", 24, icons.COLOR_DISABLED).toImage()
    assert normal != hover
    assert normal != disabled
    # Pasif simge de görünür (tamamen saydam olmamalı)
    assert alpha_sum(icons.render_pixmap("play", 24, icons.COLOR_DISABLED)) > 0


def test_icon_has_multiple_sizes_for_hidpi(app):
    sizes = [size.width() for size in icons.icon("play").availableSizes()]
    assert max(sizes) >= 48


# --------------------------------------------------------------------------- #
# Gerçek düğmeler
# --------------------------------------------------------------------------- #
def _all_buttons(widget):
    from PySide6.QtWidgets import QPushButton

    return widget.findChildren(QPushButton)


def test_sidebar_buttons_have_icons(app):
    from muslim_studio.ui.sidebar import Sidebar

    sidebar = Sidebar()
    assert sidebar.buttons
    for key, button in sidebar.buttons.items():
        assert not button.icon().isNull(), key
        assert button.iconSize().width() > 0


def test_player_widget_icons_survive_play_stop(app):
    from muslim_studio.ui.player_widget import PlayerWidget

    widget = PlayerWidget()
    assert not widget.btn_play.icon().isNull()
    widget._set_playing_label(True)
    assert not widget.btn_play.icon().isNull()
    assert "Durdur" in widget.btn_play.text()
    widget._set_playing_label(False)
    assert not widget.btn_play.icon().isNull()
    assert "Oynat" in widget.btn_play.text()
    widget.cleanup()


def test_video_player_icons(app):
    from muslim_studio.ui.video_player import VideoPreviewPlayer

    player = VideoPreviewPlayer()
    for name, button in (("play", player.btn_play), ("döngü", player.loop_btn),
                         ("ses", player.mute_btn)):
        assert not button.icon().isNull(), name
    player._set_play_icon(True)
    assert not player.btn_play.icon().isNull()
    player._set_play_icon(False)
    assert not player.btn_play.icon().isNull()


def test_main_window_buttons_have_icons(app, monkeypatch, tmp_path):
    monkeypatch.setenv("MUSLIM_STUDIO_HOME", str(tmp_path))
    from muslim_studio.ui.main_window import MainWindow

    window = MainWindow()
    try:
        for label, button in (("müzik", window.btn_music), ("önizle", window.btn_preview),
                              ("render", window.btn_render)):
            assert not button.icon().isNull(), label
        for button in _all_buttons(window):
            # Metinde glif kalmadı
            for glyph in FORBIDDEN_GLYPHS:
                assert glyph not in button.text()
    finally:
        window.close()
        for worker in list(getattr(window, "_workers", [])):
            try:
                worker.wait(2000)
            except Exception:                # noqa: BLE001
                pass
        if hasattr(window, "cleanup"):
            window.cleanup()
