"""Sesleri videodan bağımsız dinleme: anlatım / müzik / karışım.

Kullanıcı şartları:
* Üç ayrı dinleme (Sesi dinle / Müziği dinle / Karışımı dinle), yalnızca ses.
* Video render ETMEDEN, proxy ÜRETMEDEN çalışır.
* Yankı değişince Gemini TEKRAR ÇAĞRILMAZ (yerel DSP < 1 sn).
* "Ses güncel değil" rozeti (kota boşa gitmesin).

Qt gerektirmez.
"""
from __future__ import annotations

import numpy as np
import pytest

from muslim_studio.core.audio_monitor import (KIND_LABELS, KIND_MIX, KIND_MUSIC,
                                              KIND_NARRATION, KINDS,
                                              LOCAL_EFFECT_BUDGET_S, AudioMonitor,
                                              NarrationState, read_wav, wav_seconds)
from muslim_studio.core.music_library import write_wav

SR = 48000


# --------------------------------------------------------------------------- #
# Yardımcılar
# --------------------------------------------------------------------------- #
def _tone(freq: float, seconds: float, amp: float = 0.3) -> np.ndarray:
    t = np.linspace(0.0, seconds, int(SR * seconds), endpoint=False, dtype=np.float32)
    mono = (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    return np.stack([mono, mono], axis=1)


@pytest.fixture()
def voices(tmp_path):
    raw = tmp_path / "raw.wav"          # ham TTS çıktısı
    music = tmp_path / "music.wav"
    write_wav(raw, _tone(220.0, 2.0), SR)
    write_wav(music, _tone(110.0, 3.0), SR)
    return raw, music


@pytest.fixture()
def monitor(tmp_path):
    return AudioMonitor(tmp_path / "cache")


# --------------------------------------------------------------------------- #
# API ve etiketler
# --------------------------------------------------------------------------- #
def test_three_kinds_with_turkish_labels():
    assert KINDS == (KIND_NARRATION, KIND_MUSIC, KIND_MIX)
    assert KIND_LABELS[KIND_NARRATION] == "Sesi dinle"
    assert KIND_LABELS[KIND_MUSIC] == "Müziği dinle"
    assert KIND_LABELS[KIND_MIX] == "Karışımı dinle"


def test_unknown_kind_is_rejected(monitor):
    with pytest.raises(ValueError):
        monitor.build("kamera", total_seconds=1.0)


# --------------------------------------------------------------------------- #
# Yalnızca ses: video/proxy YOK
# --------------------------------------------------------------------------- #
def test_builds_audio_file_only(monitor, voices):
    raw, music = voices
    preview = monitor.build(KIND_MIX, narration_wav=raw, music_path=music,
                            total_seconds=4.0)
    assert preview.path.is_file()
    assert preview.path.suffix == ".wav"
    assert preview.duration == pytest.approx(4.0, abs=0.05)
    assert preview.has_narration and preview.has_music


def test_narration_only_has_no_music(monitor, voices):
    raw, _music = voices
    preview = monitor.build(KIND_NARRATION, narration_wav=raw, total_seconds=5.0)
    assert preview.has_narration
    assert not preview.has_music
    audio = read_wav(preview.path, SR)
    # Müzik yok: 3 saniyeden sonra sessiz olmalı (anlatım 2 sn)
    tail = audio[int(SR * 3.0):]
    assert np.abs(tail).max() < 0.02


def test_music_only_has_no_narration(monitor, voices):
    _raw, music = voices
    preview = monitor.build(KIND_MUSIC, music_path=music, total_seconds=4.0)
    assert preview.has_music
    assert not preview.has_narration
    assert wav_seconds(preview.path) == pytest.approx(4.0, abs=0.1)


def test_missing_files_give_silence_not_crash(monitor, tmp_path):
    preview = monitor.build(KIND_MIX, narration_wav=tmp_path / "yok.wav",
                            music_path=tmp_path / "yok2.wav", total_seconds=2.0)
    assert preview.path.is_file()
    audio = read_wav(preview.path, SR)
    assert np.abs(audio).max() < 1e-6


# --------------------------------------------------------------------------- #
# Yankı değişince Gemini ÇAĞRILMAZ, ses < 1 sn
# --------------------------------------------------------------------------- #
def test_echo_change_never_calls_gemini(monitor, voices, monkeypatch):
    """Yankı kaydırıcısı Gemini'yi tetiklememeli — ağ hiç kullanılmamalı."""
    raw, _music = voices

    calls = []

    def forbidden(*args, **kwargs):          # pragma: no cover - çağrılmamalı
        calls.append(args)
        raise AssertionError("Gemini çağrıldı! Yankı yerel olmalı")

    import muslim_studio.services.gemini_tts as tts
    import muslim_studio.services.narration_service as narration

    for name in ("synthesize", "generate_speech", "prepare_for_render",
                 "request_narration"):
        if hasattr(tts, name):
            monkeypatch.setattr(tts, name, forbidden, raising=False)
        if hasattr(narration, name):
            monkeypatch.setattr(narration, name, forbidden, raising=False)

    for echo in (0.0, 0.25, 0.5, 0.75, 1.0):
        preview = monitor.build(KIND_NARRATION, narration_wav=raw,
                                total_seconds=4.0, echo=echo, use_cache=False)
        assert preview.path.is_file()
    assert calls == [], "yankı değişikliği Gemini çağırmamalı"


def test_echo_change_is_fast(monitor, voices):
    """Yerel efekt bütçesi: < 1 sn (kullanıcı isteği)."""
    raw, _music = voices
    monitor.build(KIND_NARRATION, narration_wav=raw, total_seconds=4.0, echo=0.1)
    for echo in (0.3, 0.6, 0.9):
        monitor.build(KIND_NARRATION, narration_wav=raw, total_seconds=4.0,
                      echo=echo, use_cache=False)
    slowest = max(p.elapsed_ms for p in monitor._memory.values())
    assert slowest < LOCAL_EFFECT_BUDGET_S * 1000, f"{slowest:.0f} ms"


def test_echo_actually_changes_sound(monitor, tmp_path):
    """Yankı gerçekten duyulmalı: konuşma bitince ıslak seste kuyruk kalır."""
    # Kısa ses + sessizlik: yankı kuyruğu sessizlik bölgesine taşar
    burst = _tone(220.0, 0.5)
    padded = np.concatenate([burst, np.zeros((int(SR * 1.5), 2), np.float32)])
    raw = tmp_path / "burst.wav"
    write_wav(raw, padded, SR)

    dry = monitor.build(KIND_NARRATION, narration_wav=raw, total_seconds=1.8,
                        echo=0.0, use_cache=False)
    wet = monitor.build(KIND_NARRATION, narration_wav=raw, total_seconds=1.8,
                        echo=0.8, use_cache=False)
    a = read_wav(dry.path, SR)
    b = read_wav(wet.path, SR)
    window = slice(int(SR * 0.6), int(SR * 1.2))        # konuşma bitti, sessizlik
    tail_a = float(np.abs(a[window]).max())
    tail_b = float(np.abs(b[window]).max())
    assert tail_a < 1e-3, "kuru seste kuyruk olmamalı"
    assert tail_b > 0.005, f"yankı kuyruğu duyulmalı (ölçülen {tail_b:.4f})"


# --------------------------------------------------------------------------- #
# Önbellek: aynı parametre anında döner
# --------------------------------------------------------------------------- #
def test_same_parameters_hit_cache(monitor, voices):
    raw, music = voices
    first = monitor.build(KIND_MIX, narration_wav=raw, music_path=music,
                          total_seconds=4.0, echo=0.4)
    assert first.cached is False
    second = monitor.build(KIND_MIX, narration_wav=raw, music_path=music,
                           total_seconds=4.0, echo=0.4)
    assert second.cached is True
    assert monitor.hits >= 1


def test_different_echo_misses_cache(monitor, voices):
    raw, _music = voices
    monitor.build(KIND_NARRATION, narration_wav=raw, total_seconds=4.0, echo=0.2)
    preview = monitor.build(KIND_NARRATION, narration_wav=raw, total_seconds=4.0,
                            echo=0.5)
    assert preview.cached is False, "farklı yankı ayrı dosya olmalı"


def test_clear_removes_cache_files(monitor, voices):
    raw, _music = voices
    monitor.build(KIND_NARRATION, narration_wav=raw, total_seconds=2.0)
    removed = monitor.clear()
    assert removed >= 1
    assert list((monitor.cache_dir).glob("*.wav")) == []


# --------------------------------------------------------------------------- #
# Karışım = render ile aynı DSP
# --------------------------------------------------------------------------- #
def test_mix_matches_render_pipeline(monitor, voices, tmp_path):
    """'Karışımı dinle' ile render karışımı **aynı** sonucu vermeli."""
    raw, music = voices
    total = 5.0
    preview = monitor.build(KIND_MIX, narration_wav=raw, music_path=music,
                            total_seconds=total, echo=0.35, duck_db=-7.0)

    from muslim_studio.core.mix import build_mix

    render_result = build_mix(tmp_path / "render_mix.wav", total_seconds=total,
                              narration_wav=raw, music_path=music,
                              narration_echo=0.35, narration_lead_in=1.5,
                              duck_db=-7.0)
    a = read_wav(preview.path, SR)
    b = read_wav(render_result.path, SR)
    n = min(len(a), len(b))
    assert n > 0
    diff = np.abs(a[:n] - b[:n]).max()
    assert diff < 0.02, f"dinleme karışımı render'dan farklı (maks {diff:.3f})"


def test_mix_has_ducking(monitor, voices):
    """Konuşma sırasında müzik kısılmalı (ducking)."""
    raw, music = voices
    dry = monitor.build(KIND_MUSIC, music_path=music, total_seconds=4.0,
                        use_cache=False)
    mixed = monitor.build(KIND_MIX, narration_wav=raw, music_path=music,
                          total_seconds=4.0, use_cache=False)
    a = read_wav(dry.path, SR)
    b = read_wav(mixed.path, SR)
    # Anlatımın olduğu bölgede müzik enerjisi düşer (anlatım eklenmesine rağmen)
    window = slice(int(SR * 2.0), int(SR * 2.6))       # konuşma sonrası
    assert np.abs(b[window]).mean() < np.abs(a[window]).mean() * 1.2


# --------------------------------------------------------------------------- #
# "Ses güncel değil" rozeti (kota koruması)
# --------------------------------------------------------------------------- #
def test_stale_badge_when_text_changed(tmp_path):
    raw = tmp_path / "raw.wav"
    write_wav(raw, _tone(220.0, 1.0), SR)
    state = NarrationState(text="eski metin", voice="Fola", style="warm",
                           wav_path=str(raw))
    assert state.has_audio
    assert state.is_current(text="eski metin", voice="Fola", style="warm")
    badge = state.stale_badge(text="yeni metin", voice="Fola", style="warm")
    assert "güncel değil" in badge.lower()


def test_badge_empty_when_current(tmp_path):
    raw = tmp_path / "raw.wav"
    write_wav(raw, _tone(220.0, 1.0), SR)
    state = NarrationState(text="aynı", voice="Fola", style="warm",
                           wav_path=str(raw))
    assert state.stale_badge(text="aynı", voice="Fola", style="warm") == ""


def test_badge_voice_or_style_change_marks_stale(tmp_path):
    raw = tmp_path / "raw.wav"
    write_wav(raw, _tone(220.0, 1.0), SR)
    state = NarrationState(text="metin", voice="Fola", style="warm",
                           wav_path=str(raw))
    assert state.stale_badge(text="metin", voice="Kore", style="warm") != ""
    assert state.stale_badge(text="metin", voice="Fola", style="sert") != ""


def test_badge_when_no_audio_yet():
    state = NarrationState()
    badge = state.stale_badge(text="metin", voice="Fola", style="")
    assert "üretilmedi" in badge


# --------------------------------------------------------------------------- #
# Okuma dayanıklılığı
# --------------------------------------------------------------------------- #
def test_read_wav_handles_mono_and_stereo(tmp_path):
    mono = _tone(200.0, 0.3)[:, 0]
    write_wav(tmp_path / "mono.wav", mono, SR)
    audio = read_wav(tmp_path / "mono.wav", SR)
    assert audio.ndim == 2 and audio.shape[1] == 2
    assert audio.shape[0] == pytest.approx(0.3 * SR, rel=0.02)


def test_read_wav_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_wav(tmp_path / "yok.wav", SR)


def test_wav_seconds_on_missing_file_is_zero(tmp_path):
    assert wav_seconds(tmp_path / "yok.wav") == 0.0
