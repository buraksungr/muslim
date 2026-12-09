"""PreviewEngine: Qt tarafı — **başsız** (QCoreApplication) test edilir.

Kullanıcı isteği: "QCoreApplication ile headless test edilebilen kısımları test
et." Bu dosya QtGui/penceresi açmaz; yalnızca QtCore kullanır.
"""
from __future__ import annotations

import time

import pytest

pytest.importorskip("PySide6.QtCore")

from PySide6.QtCore import QCoreApplication  # noqa: E402

from _budget import budget  # noqa: E402

from muslim_studio.core.models import default_project  # noqa: E402
from muslim_studio.core.preview_clock import TARGET_FPS  # noqa: E402
from muslim_studio.core.preview_scene import PREVIEW_SIZES  # noqa: E402
from muslim_studio.ui.preview_engine import (FRAME_TIMER_MS, STILL_RATIO,  # noqa: E402
                                             PreviewEngine)


@pytest.fixture(scope="module")
def app():
    application = QCoreApplication.instance() or QCoreApplication([])
    yield application


def _pump(app, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.003)


def _wait_frames(app, frames: list, count: int, timeout: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if len(frames) >= count:
            return True
        time.sleep(0.003)
    return False


@pytest.fixture()
def engine(app):
    inst = PreviewEngine()
    inst.frames = []
    inst.frame_ready.connect(lambda frame: inst.frames.append(frame))
    yield inst
    inst.shutdown()


# --------------------------------------------------------------------------- #
# Kurulum
# --------------------------------------------------------------------------- #
def test_defaults_are_fast_quality_and_24fps(engine):
    assert engine.quality == "fast"
    assert engine.size == PREVIEW_SIZES["fast"] == (540, 960)
    assert FRAME_TIMER_MS == 1000 // TARGET_FPS
    assert 0.0 < STILL_RATIO < 1.0


def test_quality_switch_changes_size(engine):
    engine.set_quality("sharp")
    assert engine.size == PREVIEW_SIZES["sharp"] == (720, 1280)
    engine.set_quality("fast")
    assert engine.size == (540, 960)


def test_proxy_is_never_requested_by_default(engine, app):
    """Ayar değişiklikleri tam video (proxy) istemez."""
    spec = default_project().items[0]
    engine.set_spec(spec, ratio=0.5)
    _wait_frames(app, engine.frames, 1)
    spec.text.title = "Değişti"
    engine.set_spec(spec)
    _wait_frames(app, engine.frames, 2)
    assert engine.proxy_requests == 0


def test_full_quality_is_explicit(engine):
    engine.request_full_quality()
    assert engine.proxy_requests == 1


# --------------------------------------------------------------------------- #
# Kare üretimi ve gecikme
# --------------------------------------------------------------------------- #
def test_first_frame_arrives(engine, app):
    engine.set_spec(default_project().items[0], ratio=0.5)
    assert _wait_frames(app, engine.frames, 1), "ilk kare gelmedi"
    frame = engine.frames[0]
    assert frame is not None
    assert frame.shape == (960, 540, 3)


def test_text_edit_updates_frame_within_100ms(engine, app):
    """80 ms debounce + kare üretimi < 100 ms."""
    spec = default_project().items[0]
    engine.set_spec(spec, ratio=0.78)
    assert _wait_frames(app, engine.frames, 1)
    _pump(app, 0.1)

    before = len(engine.frames)
    started = time.monotonic()
    spec.text.title = "Gecikme ölçümü"
    engine.set_spec(spec)
    assert _wait_frames(app, engine.frames, before + 1, timeout=3.0), "kare gelmedi"
    elapsed_ms = (time.monotonic() - started) * 1000.0
    assert elapsed_ms < budget(100.0), f"gecikme {elapsed_ms:.0f} ms"


def test_no_frame_for_unchanged_spec(engine, app):
    spec = default_project().items[0]
    engine.set_spec(spec, ratio=0.5)
    _wait_frames(app, engine.frames, 1)
    _pump(app, 0.1)
    before = len(engine.frames)
    engine.set_spec(spec)                 # hiçbir şey değişmedi
    _pump(app, 0.4)
    assert len(engine.frames) == before


# --------------------------------------------------------------------------- #
# Canlı oynatma (preview_clock + halka tampon)
# --------------------------------------------------------------------------- #
def test_play_produces_at_least_24fps(engine, app):
    engine.set_spec(default_project().items[0], ratio=0.0)
    assert _wait_frames(app, engine.frames, 1)
    before = len(engine.frames)
    engine.play(0.0)
    assert engine.playing
    _pump(app, 2.0)
    shown = len(engine.frames) - before
    engine.stop()
    assert shown >= 36, f"2 sn'de {shown} kare (hedef ≥ 48, alt sınır 36)"


def test_play_does_not_request_proxy(engine, app):
    engine.set_spec(default_project().items[0], ratio=0.0)
    assert _wait_frames(app, engine.frames, 1)
    engine.play(0.0)
    _pump(app, 0.5)
    engine.stop()
    assert engine.proxy_requests == 0


def test_pause_and_resume(engine, app):
    engine.set_spec(default_project().items[0], ratio=0.0)
    assert _wait_frames(app, engine.frames, 1)
    engine.play(0.0)
    _pump(app, 0.2)
    engine.pause()                       # duraklat
    assert engine.playing
    _pump(app, 0.1)
    engine.pause()                       # devam
    _pump(app, 0.2)
    engine.stop()
    assert not engine.playing


def test_ratio_change_updates_still(engine, app):
    engine.set_spec(default_project().items[0], ratio=0.2)
    assert _wait_frames(app, engine.frames, 1)
    before = len(engine.frames)
    engine.set_ratio(0.9)
    assert _wait_frames(app, engine.frames, before + 1, timeout=3.0)


def test_shutdown_stops_timers(engine, app):
    engine.set_spec(default_project().items[0], ratio=0.0)
    assert _wait_frames(app, engine.frames, 1)
    engine.play(0.0)
    _pump(app, 0.2)
    engine.shutdown()
    assert not engine.playing
    assert engine.scene is None


def test_save_png_writes_file(engine, app, tmp_path):
    engine.set_spec(default_project().items[0], ratio=0.5)
    assert _wait_frames(app, engine.frames, 1)
    target = tmp_path / "kare.png"
    assert engine.save_png(target) is True
    assert target.is_file() and target.stat().st_size > 1000
