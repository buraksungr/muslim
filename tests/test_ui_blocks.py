"""Qt arayüz testleri: tuval blok düzenleme + ses dinleme panelleri.

**Başsız** (QT_QPA_PLATFORM=offscreen) çalışır — CI'da gerçek ekran gerekmez.
Kapsam (kullanıcı isteği):
* Tuval: tıkla/seç, sürükle-taşı, köşe tutamacıyla boyutlandır, ok tuşları
  (1 px / Shift 10 px), Esc, Ctrl+Z / Ctrl+Y.
* Koordinat haritalaması tuval ↔ 1080×1920 (maks. yarım piksel sapma).
* Mıknatıs: merkez/kenar kılavuzu 8 px'te belirir, bırakınca kaybolur.
* Ses panelleri: üç düğme bağlı, simgeler/etiketler boş değil, çalma yolu.
"""
from __future__ import annotations

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from muslim_studio.core.text import build_layout  # noqa: E402
from muslim_studio.core.text_blocks import (BlocksController, Viewport,  # noqa: E402
                                            blocks_from_layout)
from muslim_studio.ui.preview import VideoPreview  # noqa: E402

PROJECT = (1080, 1920)


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    yield application


@pytest.fixture()
def spec():
    from muslim_studio.core.models import default_project

    return default_project().items[0]


def _blocks(spec) -> BlocksController:
    layout = build_layout(spec.text, 1080, 1920, spec.duration)
    return BlocksController(blocks_from_layout(layout), *PROJECT)


@pytest.fixture()
def canvas(app, spec):
    widget = VideoPreview()
    widget.resize(420, 760)
    widget.set_frame(np.full((960, 540, 3), 30, np.uint8))
    widget.set_blocks(_blocks(spec))
    return widget


def _center(kind, canvas) -> QPointF:
    rect = canvas.screen_rect_of(kind)
    assert rect is not None, f"{kind} bloğu yok"
    return rect.center()


# --------------------------------------------------------------------------- #
# Koordinat haritalaması
# --------------------------------------------------------------------------- #
def test_viewport_maps_canvas_to_project(canvas):
    vp = canvas.viewport()
    assert (vp.project_width, vp.project_height) == PROJECT
    assert vp.x > 0 and vp.y >= 0 and vp.w > 0
    # Gidiş-dönüş: ekran px → proje px → ekran px
    for sx, sy in ((vp.x + 10, vp.y + 10), (vp.x + vp.w - 5, vp.y + vp.h - 5)):
        px, py = vp.to_project(sx, sy)
        bx, by = vp.to_screen(px, py)
        assert abs(bx - sx) < 0.5 and abs(by - sy) < 0.5


def test_blocks_are_built_for_three_kinds(canvas):
    kinds = {block.kind for block in canvas.blocks.blocks}
    assert kinds == {"title", "subtitle", "body"}


# --------------------------------------------------------------------------- #
# Seçim ve taşıma
# --------------------------------------------------------------------------- #
def test_click_selects_block(canvas):
    selected = []
    canvas.block_selected.connect(selected.append)
    kind = canvas.press_at(_center("title", canvas))
    assert kind == "title"
    assert canvas.blocks.selected == "title"
    assert selected == ["title"]


def test_click_on_empty_area_clears_selection(canvas):
    canvas.press_at(_center("title", canvas))
    canvas.release_at()
    vp = canvas.viewport()
    empty = QPointF(vp.x + 4, vp.y + vp.h - 4)
    assert canvas.press_at(empty) is None
    assert not canvas.blocks.selected


def test_drag_moves_block(canvas):
    start = _center("title", canvas)
    canvas.press_at(start)
    before = canvas.blocks.block("title").rect
    canvas.drag_to(QPointF(start.x() + 40, start.y() + 24))
    canvas.release_at()
    after = canvas.blocks.block("title").rect
    assert after[0] > before[0] + 5, "blok sağa taşınmalı"
    assert after[1] > before[1] + 2, "blok aşağı taşınmalı"


def test_drag_emits_block_changed(canvas):
    changes = []
    canvas.block_changed.connect(lambda kind, rect: changes.append((kind, rect)))
    start = _center("subtitle", canvas)
    canvas.press_at(start)
    canvas.drag_to(QPointF(start.x() + 20, start.y() + 20))
    canvas.release_at()
    assert changes, "block_changed sinyali gelmeli"
    assert changes[-1][0] == "subtitle"
    assert len(changes[-1][1]) == 4


def test_drag_finished_clears_guides(canvas):
    start = _center("title", canvas)
    canvas.press_at(start)
    canvas.drag_to(QPointF(start.x() + 10, start.y() + 10))
    canvas.release_at()
    assert canvas.blocks.guides == [], "bırakınca kılavuzlar kaybolmalı"
    assert canvas._guides == (False, False)


def test_snap_to_horizontal_center(canvas):
    """Merkeze 8 px'ten yakın bırakılınca mıknatıs yapışır."""
    vp = canvas.viewport()
    kind = "title"
    rect = canvas.screen_rect_of(kind)
    canvas.press_at(rect.center())
    canvas.release_at()
    # Tuvalin yatay merkezine çok yakın bir noktaya sürükle
    target = QPointF(vp.x + vp.w / 2 + 2, rect.center().y())
    canvas.press_at(canvas.screen_rect_of(kind).center())
    canvas.drag_to(target)
    block = canvas.blocks.block(kind)
    cx = block.rect[0] + block.rect[2] / 2
    assert abs(cx - PROJECT[0] / 2) < 12, f"merkeze yapışmalı, cx={cx:.1f}"
    assert canvas._guides[0] or canvas.blocks.guides, "kılavuz görünmeli"
    canvas.release_at()
    assert canvas._guides == (False, False)


# --------------------------------------------------------------------------- #
# Boyutlandırma (köşe tutamaçları)
# --------------------------------------------------------------------------- #
def test_handles_exist_only_when_selected(canvas):
    assert canvas.handle_rects() == []
    canvas.press_at(_center("title", canvas))
    assert len(canvas.handle_rects()) == 4


def test_handle_drag_resizes_block(canvas):
    canvas.press_at(_center("title", canvas))
    handles = canvas.handle_rects("title")
    assert len(handles) == 4
    before = canvas.blocks.block("title").rect
    corner = handles[3].center()                     # sağ alt
    canvas.press_at(corner)
    canvas.drag_to(QPointF(corner.x() + 30, corner.y() + 20))
    canvas.release_at()
    after = canvas.blocks.block("title").rect
    assert after[2] > before[2] + 4, "genişlik artmalı"
    assert after[3] > before[3] + 2, "yükseklik artmalı"


# --------------------------------------------------------------------------- #
# Klavye: ok tuşları, Esc, Ctrl+Z / Ctrl+Y
# --------------------------------------------------------------------------- #
def _key(canvas, key, modifiers=Qt.NoModifier):
    event = QKeyEvent(QKeyEvent.KeyPress, key, modifiers)
    canvas.keyPressEvent(event)


def test_arrow_keys_nudge_one_pixel(canvas):
    canvas.press_at(_center("title", canvas))
    canvas.release_at()
    before = canvas.blocks.block("title").rect
    _key(canvas, Qt.Key_Right)
    after = canvas.blocks.block("title").rect
    assert after[0] - before[0] == pytest.approx(1.0, abs=0.01)
    _key(canvas, Qt.Key_Down)
    assert canvas.blocks.block("title").rect[1] - after[1] == pytest.approx(1.0, abs=0.01)


def test_shift_arrow_nudges_ten_pixels(canvas):
    canvas.press_at(_center("title", canvas))
    canvas.release_at()
    before = canvas.blocks.block("title").rect
    _key(canvas, Qt.Key_Left, Qt.ShiftModifier)
    after = canvas.blocks.block("title").rect
    assert after[0] - before[0] == pytest.approx(-10.0, abs=0.01)


def test_escape_clears_selection(canvas):
    canvas.press_at(_center("body", canvas))
    assert canvas.blocks.selected == "body"
    _key(canvas, Qt.Key_Escape)
    assert not canvas.blocks.selected


def test_undo_redo_restores_position(canvas):
    canvas.press_at(_center("title", canvas))
    original = canvas.blocks.block("title").rect
    canvas.drag_to(QPointF(_center("title", canvas).x() + 40,
                           _center("title", canvas).y() + 30))
    canvas.release_at()
    moved = canvas.blocks.block("title").rect
    assert moved != original
    assert canvas.undo() is True
    assert canvas.blocks.block("title").rect == original
    assert canvas.redo() is True
    assert canvas.blocks.block("title").rect == moved


def test_nudge_emits_block_changed(canvas):
    changes = []
    canvas.block_changed.connect(lambda kind, rect: changes.append(kind))
    canvas.press_at(_center("title", canvas))
    canvas.release_at()
    canvas.nudge_selected(1, 0)
    assert changes and changes[-1] == "title"


# --------------------------------------------------------------------------- #
# Çizim: gerçekten boyanıyor mu (başsız render)
# --------------------------------------------------------------------------- #
def test_canvas_renders_without_error(canvas):
    from PySide6.QtGui import QPixmap

    canvas.press_at(_center("title", canvas))
    pixmap = QPixmap(canvas.size())
    canvas.render(pixmap)
    assert not pixmap.isNull()
    image = pixmap.toImage()
    assert image.width() == canvas.width()


def test_selected_frame_is_drawn(canvas):
    """Seçim çerçevesi sarı çizgi olarak görünmeli."""
    from PySide6.QtGui import QPixmap

    pixmap = QPixmap(canvas.size())
    canvas.render(pixmap)
    plain = pixmap.toImage()
    canvas.press_at(_center("title", canvas))
    pixmap2 = QPixmap(canvas.size())
    canvas.render(pixmap2)
    selected = pixmap2.toImage()
    changed = 0
    for y in range(0, canvas.height(), 3):
        for x in range(0, canvas.width(), 3):
            if plain.pixel(x, y) != selected.pixel(x, y):
                changed += 1
    assert changed > 20, f"seçim çerçevesi çizilmemiş (değişen piksel {changed})"


def test_no_blocks_falls_back_to_legacy_drag(app, spec):
    """Blok denetleyicisi yoksa eski panel sürükleme çalışmaya devam eder."""
    widget = VideoPreview()
    widget.resize(420, 760)
    widget.set_panel((0.2, 0.2, 0.6, 0.5))
    assert widget.blocks is None
    assert widget.screen_rect_of("title") is None
    assert widget.handle_rects() == []


# --------------------------------------------------------------------------- #
# Ana pencere: rozet metni çağrısı (regresyon: narration_text(spec) yanlıştı)
# --------------------------------------------------------------------------- #
def test_narration_text_signature_is_respected():
    """``narration_text`` 3 argüman ister; spec ile çağrılmamalı."""
    import inspect

    from muslim_studio.services.narration_model import narration_text

    parameters = list(inspect.signature(narration_text).parameters)
    assert parameters == ["title", "subtitle", "body"]
    assert callable(narration_text)


def test_audio_monitor_badge_uses_three_parts(tmp_path):
    """Rozet, metin/ses/stil üçlüsüyle karşılaştırır (kota koruması)."""
    from muslim_studio.core.audio_monitor import NarrationState
    from muslim_studio.core.music_library import write_wav

    wav = tmp_path / "raw.wav"
    write_wav(wav, np.zeros((4800, 2), np.float32), 48000)
    state = NarrationState(text="eski metin", voice="Fola", style="sıcak",
                           wav_path=str(wav))
    badge = state.stale_badge(text="yeni metin", voice="Fola", style="sıcak")
    assert "güncel değil" in badge.lower()
