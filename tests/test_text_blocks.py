"""Yazı blokları: hit-test, taşıma, mıknatıs, ölçekleme, geri al/yinele.

Bu testler **Qt gerektirmez** (``core.text_blocks`` saf mantıktır); başsız
ortamda da koşar.
"""
from __future__ import annotations

import pytest

from muslim_studio.core.text_blocks import (BLOCK_KINDS, SNAP_PX, BlocksController,
                                            TextBlock, Viewport, blocks_from_layout,
                                            project_guides, snap_value)


def _blocks() -> list[TextBlock]:
    return [
        TextBlock("title", (300.0, 300.0, 480.0, 120.0), ["Başlık"], font_size=88),
        TextBlock("subtitle", (340.0, 440.0, 400.0, 60.0), ["Alt başlık"], font_size=46),
        TextBlock("body", (280.0, 560.0, 520.0, 700.0), ["Metin"], font_size=56),
    ]


# --------------------------------------------------------------------------- #
# Viewport: proje ↔ ekran dönüşümü
# --------------------------------------------------------------------------- #
def test_viewport_roundtrip_is_identity():
    vp = Viewport(x=120.0, y=40.0, w=270.0, h=480.0)      # 540×960 → yarı ölçek
    for px, py in [(0, 0), (1080, 1920), (300, 800), (37.5, 1234.5)]:
        sx, sy = vp.to_screen(px, py)
        rx, ry = vp.to_project(sx, sy)
        assert rx == pytest.approx(px, abs=1e-6)
        assert ry == pytest.approx(py, abs=1e-6)


def test_viewport_reports_scale_from_actual_size():
    """Ölçek, tuval ölçüsünden türetilir — pencere büyüklüğü yanlış eşlemez."""
    small = Viewport(x=0, y=0, w=270, h=480)      # 0.25
    big = Viewport(x=10, y=20, w=405, h=720)      # 0.375
    assert small.scale == pytest.approx(0.25)
    assert big.scale == pytest.approx(0.375)
    # Aynı proje noktası farklı tuval ölçülerinde farklı ekran noktasına düşer,
    # ama hit-test proje koordinatında yapıldığı için sonuç aynıdır.
    ctl = BlocksController(_blocks())
    for vp in (small, big):
        sx, sy = vp.to_screen(540, 360)          # başlığın içinde bir nokta
        px, py = vp.to_project(sx, sy)
        assert ctl.hit(px, py) == "title"


def test_hit_test_uses_project_coordinates_not_window_size():
    """Pencere/çerçeve boşluğu değişse de hit-test doğru kalır."""
    ctl = BlocksController(_blocks())
    assert ctl.hit(540, 360) == "title"          # başlığın tam ortası
    assert ctl.hit(540, 470) == "subtitle"
    assert ctl.hit(540, 900) == "body"
    assert ctl.hit(20, 20) is None               # boş alan


# --------------------------------------------------------------------------- #
# Seçim ve taşıma
# --------------------------------------------------------------------------- #
def test_press_selects_block_and_drag_moves_it():
    ctl = BlocksController(_blocks())
    assert ctl.press(540, 360) == "title"
    assert ctl.selected == "title"
    assert ctl.dragging is True
    before = ctl.block("title").rect
    ctl.move(560, 380)
    ctl.release()
    after = ctl.block("title").rect
    assert after[0] == pytest.approx(before[0] + 20, abs=SNAP_PX + 0.5)
    assert after[1] == pytest.approx(before[1] + 20, abs=SNAP_PX + 0.5)
    assert ctl.dragging is False


def test_click_on_empty_area_clears_selection():
    ctl = BlocksController(_blocks())
    ctl.select("body")
    assert ctl.selected == "body"
    ctl.press(10, 10)
    assert ctl.selected is None


def test_each_block_can_be_selected_separately():
    """Başlık, alt başlık ve metin ayrı ayrı tıklanabilir."""
    ctl = BlocksController(_blocks())
    targets = {"title": (540, 360), "subtitle": (540, 470), "body": (540, 900)}
    for kind, (x, y) in targets.items():
        ctl.clear_selection()
        assert ctl.press(x, y) == kind, f"{kind} seçilemedi"
        assert ctl.selected == kind


def test_drag_stays_inside_canvas():
    ctl = BlocksController(_blocks())
    ctl.press(540, 360)
    ctl.move(-5000, -5000)                        # tuval dışına
    ctl.release()
    x, y, w, h = ctl.block("title").rect
    assert x >= 0 and y >= 0
    ctl.press(x + w / 2, y + h / 2)
    ctl.move(99999, 99999)
    ctl.release()
    x, y, w, h = ctl.block("title").rect
    assert x + w <= 1080 + 0.5
    assert y + h <= 1920 + 0.5


# --------------------------------------------------------------------------- #
# Mıknatıs ve kılavuzlar
# --------------------------------------------------------------------------- #
def test_snap_value_respects_threshold():
    value, target = snap_value(538.0, [540.0], SNAP_PX)
    assert target == 540.0 and value == 540.0
    value, target = snap_value(500.0, [540.0], SNAP_PX)
    assert target is None and value == 500.0


def test_horizontal_center_snaps_and_reports_guide():
    """Merkeze 8 px içinde yaklaşınca mıknatıs yapışır ve kılavuz çıkar."""
    ctl = BlocksController(_blocks())
    ctl.press(540, 360)
    ctl.move(545, 360)                            # merkeze 5 px yakın
    guides = [g for g in ctl.guides if g.axis == "v"]
    assert guides, "dikey merkez kılavuzu çıkmadı"
    assert guides[0].pos == pytest.approx(540.0)
    assert guides[0].kind == "center"
    cx = ctl.block("title").center[0]
    assert cx == pytest.approx(540.0, abs=1e-6)


def test_guides_disappear_on_release():
    ctl = BlocksController(_blocks())
    ctl.press(540, 360)
    ctl.move(545, 960)                            # hem yatay hem dikey merkez
    assert ctl.guides
    ctl.release()
    assert ctl.guides == []


def test_vertical_center_guide():
    ctl = BlocksController(_blocks())
    ctl.press(540, 360)
    ctl.move(540, 956)                            # dikey merkez 960'a 4 px
    horizontal = [g for g in ctl.guides if g.axis == "h"]
    assert horizontal and horizontal[0].pos == pytest.approx(960.0)


def test_snaps_to_other_block_alignment():
    """Bloklar arası hizalama: alt blok, üst bloğun sol kenarına yapışır."""
    blocks = _blocks()
    xs, _ys = project_guides(1080, 1920, blocks, exclude="subtitle")
    assert 300.0 in xs                            # başlığın sol kenarı hedef
    ctl = BlocksController(blocks)
    ctl.press(540, 470)                           # alt başlık (genişlik 400)
    ctl.move(544, 470)                            # sol kenar 344; 340 hedefine 4 px
    left = ctl.block("subtitle").rect[0]
    assert left == pytest.approx(340.0, abs=1e-6), "sol kenar bloğa hizalanmalı"


def test_no_snap_outside_threshold():
    """Kenar/merkez hiçbir hedefe 8 px içinde değilse mıknatıs olmaz."""
    ctl = BlocksController(_blocks())
    ctl.press(540, 360)                           # başlık: genişlik 480
    # merkez 540, kenarlar 300 ve 780; 540+30 → kenarlar 330/810, hepsi uzak
    ctl.move(540 + 30, 360)
    assert [g for g in ctl.guides if g.axis == "v"] == []


def test_guide_colors_are_warm():
    from muslim_studio.core.text_blocks import GUIDE_COLOR

    r, g, b = GUIDE_COLOR
    assert r > g > b, "kılavuz sarı/turuncu tonda olmalı"
    assert r >= 200


# --------------------------------------------------------------------------- #
# Ölçekleme
# --------------------------------------------------------------------------- #
def test_handle_hit_detection():
    ctl = BlocksController(_blocks())
    ctl.select("title")
    # sağ-alt köşe (780, 420)
    assert ctl.hit_handle(781, 421) == 2
    assert ctl.hit_handle(540, 360) is None       # merkez tutamaç değil


def test_scale_from_corner_keeps_aspect_and_grows_font():
    ctl = BlocksController(_blocks())
    ctl.select("title")
    before = ctl.block("title").rect
    ctl.press(780, 420)                           # sağ-alt tutamaç
    assert ctl.selected == "title"
    ctl.move(900, 500)                            # dışa sürükle
    ctl.release()
    x, y, w, h = ctl.block("title").rect
    assert w > before[2] and h > before[3]
    # Oran korunur (orijinal w/h = 4.0)
    assert (w / h) == pytest.approx(before[2] / before[3], rel=1e-6)
    assert ctl.block("title").scale > 1.0


def test_scale_by_keyboard_keeps_center():
    ctl = BlocksController(_blocks())
    ctl.select("title")
    cx, cy = ctl.block("title").center
    ctl.scale_by(1.2)
    ncx, ncy = ctl.block("title").center
    assert ncx == pytest.approx(cx) and ncy == pytest.approx(cy)
    assert ctl.block("title").rect[2] > 480.0


def test_handle_only_for_selected_block():
    ctl = BlocksController(_blocks())
    ctl.select("body")
    # başlığın köşesi: seçili blok 'body' olduğu için tutamaç yok
    assert ctl.hit_handle(300, 300) is None


# --------------------------------------------------------------------------- #
# Klavye
# --------------------------------------------------------------------------- #
def test_arrow_nudge_one_pixel_and_ten_with_shift():
    ctl = BlocksController(_blocks())
    ctl.select("title")
    x0, y0 = ctl.block("title").rect[:2]
    ctl.nudge(1, 0)
    assert ctl.block("title").rect[0] == pytest.approx(x0 + 1)
    ctl.nudge(0, 1, shift=True)
    assert ctl.block("title").rect[1] == pytest.approx(y0 + 10)


def test_nudge_without_selection_is_noop():
    ctl = BlocksController(_blocks())
    assert ctl.nudge(1, 1) is False


# --------------------------------------------------------------------------- #
# Geri al / yinele
# --------------------------------------------------------------------------- #
def test_undo_redo_move():
    ctl = BlocksController(_blocks())
    start = ctl.block("title").rect
    ctl.press(540, 360)
    ctl.move(600, 420)
    ctl.release()
    moved = ctl.block("title").rect
    assert moved != start
    assert ctl.undo() is True
    assert ctl.block("title").rect == start
    assert ctl.redo() is True
    assert ctl.block("title").rect == moved


def test_undo_stack_is_bounded():
    ctl = BlocksController(_blocks())
    ctl.select("title")
    for _ in range(150):
        ctl.press(*ctl.block("title").center)
        ctl.move(ctl.block("title").center[0] + 2, ctl.block("title").center[1])
        ctl.release()
    assert len(ctl._undo) <= 100


def test_undo_without_history_returns_false():
    ctl = BlocksController(_blocks())
    assert ctl.undo() is False
    assert ctl.redo() is False


# --------------------------------------------------------------------------- #
# Projeye yazma (render birebir)
# --------------------------------------------------------------------------- #
def test_normalized_offset_matches_project_fraction():
    ctl = BlocksController(_blocks())
    ctl.press(540, 360)
    ctl.release()
    nx, ny = ctl.normalized_offset("title")
    assert 0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0
    assert nx == pytest.approx(ctl.block("title").center[0] / 1080)


def test_moved_position_is_stable_across_scale():
    """Aynı normalize ofset farklı çözünürlükte aynı konuma denk gelir."""
    ctl = BlocksController(_blocks())
    ctl.press(540, 360)
    ctl.move(600, 400)
    ctl.release()
    nx, ny = ctl.normalized_offset("title")
    assert int(round(nx * 1080)) == int(round(ctl.block("title").center[0]))
    assert int(round(ny * 1920)) == int(round(ctl.block("title").center[1]))


# --------------------------------------------------------------------------- #
# Düzenden bloklara
# --------------------------------------------------------------------------- #
class _Line:
    def __init__(self, text, kind, font_size, y_top, line_height, x_anchor=540):
        self.text = text
        self.kind = kind
        self.font_size = font_size
        self.y_top = y_top
        self.line_height = line_height
        self.x_anchor = x_anchor


class _Layout:
    def __init__(self, panel_rect=None, lines=None):
        self.panel_rect = panel_rect
        self.lines = lines or []


def test_blocks_from_layout_with_panel():
    layout = _Layout((280, 200, 520, 1200), [
        _Line("Başlık", "title", 88, 300, 112),
        _Line("Alt", "subtitle", 46, 440, 62),
        _Line("Metin", "body", 56, 600, 75),
    ])
    blocks = blocks_from_layout(layout)
    kinds = [b.kind for b in blocks]
    assert kinds == ["title", "subtitle", "body"]
    assert all(b.rect[2] == 520 for b in blocks)   # panel genişliği


def test_blocks_from_layout_without_panel():
    layout = _Layout(None, [
        _Line("Başlık", "title", 88, 300, 112, x_anchor=500),
        _Line("Metin", "body", 56, 600, 75, x_anchor=520),
    ])
    blocks = blocks_from_layout(layout)
    assert {b.kind for b in blocks} == {"title", "body"}
    assert all(b.rect[2] > 0 and b.rect[3] > 0 for b in blocks)


def test_blocks_from_empty_layout():
    assert blocks_from_layout(None) == []
    assert blocks_from_layout(_Layout(None, [])) == []


def test_block_labels_are_turkish():
    from muslim_studio.core.text_blocks import BLOCK_LABELS

    assert BLOCK_LABELS["title"] == "Başlık"
    assert BLOCK_LABELS["subtitle"] == "Alt başlık"
    assert BLOCK_LABELS["body"] == "Metin"
    assert set(BLOCK_KINDS) == set(BLOCK_LABELS)


def test_edge_snaps_to_canvas_margin():
    """Bloğun sol kenarı kenar boşluğu çizgisine (6%) yapışır."""
    ctl = BlocksController(_blocks())
    ctl.press(540, 470)                           # alt başlık, genişlik 400
    ctl.move(540 - 100, 470)                      # sol kenar 240 → 4 px? hayır
    margin = 1080 * 0.06                          # 64.8
    # sol kenarı 64.8'e oturtmak için merkez = 64.8 + 200
    ctl.move(margin + 200 + 3, 470)
    assert ctl.block("subtitle").rect[0] == pytest.approx(margin, abs=1e-6)
    assert any(g.pos == pytest.approx(margin) for g in ctl.guides)
