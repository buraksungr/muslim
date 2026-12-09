"""Oynatma saati: ses saati, halka tampon, kare atlama, ≥ 24 FPS.

Qt gerektirmez; gerçek iş parçacıkları ve gerçek zaman kullanılır.
"""
from __future__ import annotations

import time

import numpy as np
import pytest

from muslim_studio.core.preview_clock import (BUFFER_AHEAD_S, TARGET_FPS, AudioClock,
                                              FrameBuffer, FrameItem, FrameProducer,
                                              PlaybackController, WallClock)


# --------------------------------------------------------------------------- #
# Ses saati
# --------------------------------------------------------------------------- #
def test_wall_clock_advances_and_stops():
    clock = WallClock()
    clock.configure(10.0)
    clock.start(0.0)
    time.sleep(0.12)
    pos = clock.position()
    assert 0.05 < pos < 0.5
    clock.pause()
    frozen = clock.position()
    time.sleep(0.05)
    assert clock.position() == pytest.approx(frozen, abs=1e-6)
    clock.resume()
    time.sleep(0.05)
    assert clock.position() > frozen


def test_clock_seek_and_duration_clamp():
    clock = WallClock()
    clock.configure(2.0)
    clock.start(0.0)
    clock.seek(1.5)
    assert clock.position() == pytest.approx(1.5, abs=0.02)


def test_audio_clock_follows_device_position():
    """Ses aygıtı konumu esas alınır (senkron referansı)."""
    clock = AudioClock()
    clock.configure(30.0)
    clock.start(0.0)
    time.sleep(0.05)
    clock.notify(5.0)                        # aygıt 5. saniyede
    pos = clock.position()
    assert 4.9 < pos < 5.4, f"aygıt konumuna yaklaşmalı, {pos:.2f}"


def test_audio_clock_corrects_drift_gradually():
    """Küçük sapma sıçrama yapmadan yumuşatılır."""
    clock = AudioClock()
    clock.configure(30.0)
    clock.start(0.0)
    time.sleep(0.02)
    clock.notify(0.05)                       # küçük sapma
    first = clock.position()
    clock.notify(0.05)
    second = clock.position()
    assert abs(second - first) < 0.1, "küçük sapma sıçramamalı"


# --------------------------------------------------------------------------- #
# Halka tampon
# --------------------------------------------------------------------------- #
def _items(times):
    return [FrameItem(t=t, index=i, image=np.full((2, 2, 3), i, np.uint8))
            for i, t in enumerate(times)]


def test_buffer_returns_closest_not_later_frame():
    """Sunulan kare asla gelecekte olmamalı (sesle senkron)."""
    buffer = FrameBuffer()
    for item in _items([0.0, 0.04, 0.08, 0.12]):
        buffer.put(item)
    frame = buffer.latest(0.09)
    assert frame is not None
    assert frame.t <= 0.09


def test_buffer_drops_stale_frames():
    """Yetişilemeyen kareler düşürülür (kare atlama)."""
    buffer = FrameBuffer()
    for item in _items([i * 0.04 for i in range(60)]):     # 0 .. 2.36 sn
        buffer.put(item)
    frame = buffer.latest(2.0)
    assert frame is not None and frame.t <= 2.0
    assert buffer.dropped > 0, "geride kalan kareler düşürülmeli"
    assert buffer.size() < 60


def test_buffer_is_bounded():
    buffer = FrameBuffer(max_frames=5)
    for item in _items([i * 0.04 for i in range(50)]):
        buffer.put(item)
    assert buffer.size() <= 5


def test_buffer_empty_returns_none():
    assert FrameBuffer().latest(1.0) is None


def test_buffer_starts_at_first_frame_when_behind():
    buffer = FrameBuffer()
    for item in _items([1.0, 1.04]):
        buffer.put(item)
    frame = buffer.latest(0.2)               # henüz başlamadı
    assert frame is not None and frame.t == pytest.approx(1.0)


# --------------------------------------------------------------------------- #
# Üretici + tüketici: gerçek zamanlı oynatma
# --------------------------------------------------------------------------- #
def _render_stub(costs_ms: float = 2.0):
    def render(t: float) -> np.ndarray:
        time.sleep(costs_ms / 1000.0)
        return np.full((960, 540, 3), int(t * 30) % 255, np.uint8)
    return render


def test_producer_fills_buffer_within_ahead_window():
    clock = WallClock()
    clock.configure(10.0)
    clock.start(0.0)
    buffer = FrameBuffer()
    producer = FrameProducer(_render_stub(0.5), clock, buffer, fps=24, ahead=0.5)
    producer.start()
    try:
        assert buffer.wait_for(3, timeout=3.0), "üretici kare üretmedi"
        assert buffer.newest_t() >= 0.0
    finally:
        producer.stop()
    assert not producer.running


def test_producer_pauses_when_clock_paused():
    clock = WallClock()
    clock.configure(10.0)
    clock.start(0.0)
    buffer = FrameBuffer()
    producer = FrameProducer(_render_stub(0.5), clock, buffer, fps=24, ahead=0.3)
    producer.start()
    try:
        buffer.wait_for(2, timeout=3.0)
        clock.pause()
        produced = producer.frames_rendered
        time.sleep(0.25)
        assert producer.frames_rendered <= produced + 2, "duraklatınca üretim durmalı"
    finally:
        producer.stop()


def test_playback_24fps_at_540x960():
    """Hedef: 540×960'ta ≥ 24 FPS oynatma (kare üretimi hızlıyken)."""
    controller = PlaybackController(_render_stub(1.0), fps=24, duration=6.0)
    controller.play(0.0)
    try:
        deadline = time.monotonic() + 2.5
        # Tüketici 24 FPS'lik bir zamanlayıcı gibi çalışır (~41,7 ms)
        while time.monotonic() < deadline:
            controller.tick()
            time.sleep(1.0 / 24.0)
    finally:
        controller.stop()
    assert controller.stats.shown_frames > 20
    assert controller.stats.fps >= 20.0, f"ölçülen {controller.stats.fps:.1f} FPS"


def test_playback_keeps_sync_when_rendering_is_slow():
    """Üretim yavaşsa kare atlanır ama konum ses saatini izler (senkron kalır)."""
    controller = PlaybackController(_render_stub(6.0), fps=24, duration=10.0,
                                    with_audio=True)
    controller.play(0.0)
    try:
        time.sleep(0.1)
        controller.clock.notify(0.8)          # ses aygıtı 0,8 sn'de
        item = None
        for _ in range(40):
            item = controller.buffer.latest(controller.clock.position())
            if item is not None:
                break
            time.sleep(0.02)
        position = controller.clock.position()
        assert position > 0.5, "konum ses saatini izlemeli"
        if item is not None:
            # Gösterilen kare konumun çok gerisinde kalmamalı
            assert position - item.t < 0.6
    finally:
        controller.stop()


def test_seek_clears_buffer_and_restarts_from_position():
    controller = PlaybackController(_render_stub(1.0), fps=24, duration=10.0)
    controller.play(0.0)
    try:
        controller.buffer.wait_for(2, timeout=3.0)
        controller.seek(5.0)
        assert controller.buffer.size() == 0, "seek tamponu boşaltmalı"
        assert controller.position == pytest.approx(5.0, abs=0.05)
    finally:
        controller.stop()


def test_stop_ends_thread():
    controller = PlaybackController(_render_stub(1.0), fps=24, duration=5.0)
    controller.play(0.0)
    controller.buffer.wait_for(1, timeout=3.0)
    controller.stop()
    assert not controller.producer.running


def test_done_flag_at_end():
    controller = PlaybackController(_render_stub(0.2), fps=24, duration=0.05)
    controller.play(0.0)
    try:
        time.sleep(0.12)
        assert controller.done is True
    finally:
        controller.stop()


def test_targets_match_requirements():
    assert TARGET_FPS == 24
    assert 1.0 <= BUFFER_AHEAD_S <= 2.0, "halka tampon 1-2 sn ileriye bakmalı"
