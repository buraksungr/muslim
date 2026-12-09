"""Qt testleri: ses dinleme panelleri (Sesi/Müziği/Karışımı dinle).

Başsız (QT_QPA_PLATFORM=offscreen) çalışır. Kapsam (kullanıcı isteği):
* Üç düğme var, **bağlı** (tıklanınca iş yapıyor), etiketleri boş değil.
* Kaynak yoksa düğme kapalı (kullanıcıya boş vaat yok).
* Çalma yolu: dosya üretilir, oynatıcıya yüklenir, ilerleme çubuğu güncellenir.
* Yankı değişikliği Gemini'yi çağırmaz (sayaçla doğrulanır).
* Hata olursa **nedeni** gösterilir (`winsound` yedeği mesajı dahil).
"""
from __future__ import annotations

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import QApplication  # noqa: E402

from muslim_studio.core.audio_monitor import (KIND_LABELS, KIND_MIX, KIND_MUSIC,  # noqa: E402
                                              KIND_NARRATION, AudioMonitor)
from muslim_studio.core.music_library import write_wav  # noqa: E402
from muslim_studio.ui.audio_panel import (AudioAuditionPanel, MusicAudition,  # noqa: E402
                                          NarrationAudition)

SR = 48000


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    yield application


def _tone(seconds: float = 1.5, freq: float = 220.0) -> np.ndarray:
    t = np.linspace(0.0, seconds, int(SR * seconds), endpoint=False, dtype=np.float32)
    mono = (0.3 * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    return np.stack([mono, mono], axis=1)


@pytest.fixture()
def sources(tmp_path):
    voice = tmp_path / "raw.wav"
    music = tmp_path / "music.wav"
    write_wav(voice, _tone(1.5), SR)
    write_wav(music, _tone(2.0, 110.0), SR)
    return voice, music


@pytest.fixture()
def panel(app, tmp_path):
    monitor = AudioMonitor(tmp_path / "cache")
    widget = AudioAuditionPanel(monitor=monitor)
    widget.errors = []
    widget.error.connect(lambda title, detail: widget.errors.append((title, detail)))
    yield widget
    widget.cleanup()


# --------------------------------------------------------------------------- #
# Düğmeler: var, bağlı, etiketli
# --------------------------------------------------------------------------- #
def test_three_buttons_exist_with_labels(panel):
    assert set(panel.buttons) == {KIND_NARRATION, KIND_MUSIC, KIND_MIX}
    for kind, button in panel.buttons.items():
        assert button.text().strip(), f"{kind} düğmesi etiketsiz"
        assert button.toolTip().strip(), f"{kind} düğmesinin ipucu yok"


def test_buttons_disabled_without_sources(panel):
    panel.set_source()
    for button in panel.buttons.values():
        assert not button.isEnabled(), "kaynak yokken düğme kapalı olmalı"


def test_buttons_enabled_with_sources(panel, sources):
    voice, music = sources
    panel.set_source(narration_wav=str(voice), music_path=str(music),
                     total_seconds=3.0)
    assert all(button.isEnabled() for button in panel.buttons.values())


def test_narration_panel_hides_music_button(app):
    widget = NarrationAudition()
    assert widget.buttons[KIND_MUSIC].isHidden(), "anlatım panelinde müzik düğmesi olmaz"
    widget.cleanup()


def test_music_panel_hides_narration_button(app):
    widget = MusicAudition()
    assert widget.buttons[KIND_NARRATION].isHidden()
    widget.cleanup()


# --------------------------------------------------------------------------- #
# Çalma akışı
# --------------------------------------------------------------------------- #
def test_toggle_builds_and_plays(panel, sources, app):
    voice, _music = sources
    panel.set_source(narration_wav=str(voice), total_seconds=2.0)
    statuses = []
    panel.status.connect(statuses.append)
    panel.toggle(KIND_NARRATION)
    for _ in range(60):                       # iş parçacığı + kuyruk bekle
        app.processEvents()
        if panel._previews.get(KIND_NARRATION) is not None:
            break
        import time

        time.sleep(0.05)
    preview = panel._previews.get(KIND_NARRATION)
    assert preview is not None, "ses üretilmedi"
    assert preview.path.is_file()
    assert statuses, "durum mesajı gelmedi"


def test_progress_and_time_labels(panel, sources):
    voice, _music = sources
    panel.set_source(narration_wav=str(voice), total_seconds=2.0)
    assert panel.progress.maximum() == 1000
    assert panel.progress.value() == 0
    assert panel.time_label.text() == "—"


def test_stop_resets(panel):
    panel.stop()
    assert panel.progress.value() == 0
    assert not panel.is_playing()


# --------------------------------------------------------------------------- #
# Yankı: Gemini çağrısı YOK
# --------------------------------------------------------------------------- #
def test_echo_change_does_not_call_gemini(panel, sources, monkeypatch):
    voice, _music = sources
    calls = []

    def forbidden(*args, **kwargs):           # pragma: no cover - çağrılmamalı
        calls.append(args)
        raise AssertionError("Gemini çağrıldı! Yankı yerel olmalı")

    import muslim_studio.services.gemini_tts as tts
    import muslim_studio.services.narration_service as narration

    targets = {
        tts: ("synthesize", "generate_speech", "request_speech"),
        narration: ("request_narration", "prepare_for_render"),
    }
    for module, names in targets.items():
        for name in names:
            if hasattr(module, name):
                monkeypatch.setattr(module, name, forbidden, raising=False)

    for echo in (0.0, 0.4, 0.9):
        panel.set_source(narration_wav=str(voice), total_seconds=1.5, echo=echo)
        preview = panel.monitor.build(KIND_NARRATION, narration_wav=str(voice),
                                      total_seconds=1.5, echo=echo, use_cache=False)
        assert preview.path.is_file()
    assert calls == []


# --------------------------------------------------------------------------- #
# Hata gösterimi
# --------------------------------------------------------------------------- #
def test_missing_monitor_reports_reason(app):
    widget = AudioAuditionPanel()
    errors = []
    widget.error.connect(lambda title, detail: errors.append((title, detail)))
    widget.toggle(KIND_NARRATION)
    assert errors, "hata bildirilmeli"
    assert "hazır değil" in errors[0][1].lower()
    widget.cleanup()


def test_play_failure_shows_backend_reason(panel, sources, monkeypatch):
    """Oynatıcı çalışmazsa neden (winsound yedeği dahil) gösterilmeli."""
    voice, _music = sources
    panel.set_source(narration_wav=str(voice), total_seconds=1.5)

    class _BrokenPlayer:
        error = "Qt Multimedia yok · winsound yedeği de başarısız"

        def load_file(self, path):
            return False

        def play(self):
            return False

        def stop(self):
            pass

        def cleanup(self):
            pass

        def is_playing(self):
            return False

        duration = 0.0
        position = 0.0

    panel._player = _BrokenPlayer()
    preview = panel.monitor.build(KIND_NARRATION, narration_wav=str(voice),
                                  total_seconds=1.5)
    panel._play(KIND_NARRATION, preview)
    assert panel.errors, "hata gösterilmeli"
    detail = panel.errors[-1][1]
    assert "winsound" in detail.lower() or "oynatıcı" in detail.lower()


def test_describe_reports_backends(panel):
    text = panel.describe()
    assert isinstance(text, str) and text


def test_cache_hit_is_instant(panel, sources):
    voice, _music = sources
    first = panel.monitor.build(KIND_NARRATION, narration_wav=str(voice),
                                total_seconds=1.5, echo=0.3)
    second = panel.monitor.build(KIND_NARRATION, narration_wav=str(voice),
                                 total_seconds=1.5, echo=0.3)
    assert first.path == second.path
    assert second.cached is True
