"""v1.2.0 ses/seslendirme/önizleme testleri.

Ağ **kullanılmaz**: Openverse/Freesound/Gemini çağrıları sahte ``session`` ve
sahte yanıtlarla sınanır. Ses ölçümleri ``core.loudness`` ve ``core.pitch``
üzerinden sayısaldır (kullanıcı kabul ölçütleri).
"""
from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np
import pytest

from muslim_studio.core import loudness, pitch
from muslim_studio.core.models import VideoSpec

SR = 48000


# --------------------------------------------------------------------------- #
# Yardımcılar
# --------------------------------------------------------------------------- #
def _write_wav(path: Path, audio: np.ndarray, sample_rate: int = SR) -> Path:
    """(n,) veya (n,2) float32 → 16-bit PCM WAV."""
    data = np.asarray(audio, dtype=np.float32)
    if data.ndim == 1:
        data = np.stack([data, data], axis=1)
    pcm = np.clip(data, -1.0, 1.0)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes((pcm * 32767).astype("<i2").tobytes())
    return path


class FakeResponse:
    def __init__(self, payload=None, status: int = 200, content: bytes | None = None):
        self._payload = payload
        self.status_code = status
        self.content = content if content is not None else b"x" * 2048
        self.headers: dict = {}
        self._chunks = [self.content]

    def iter_content(self, chunk_size: int = 65536):
        yield from self._chunks

    def json(self):
        if self._payload is None:
            raise ValueError("json yok")
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeSession:
    """Kaydedilmiş istekleri döndüren, ağa çıkmayan oturum."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[tuple[str, dict]] = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if not self.responses:
            raise RuntimeError("beklenmeyen istek: " + url)
        return self.responses.pop(0)


# --------------------------------------------------------------------------- #
# loudness
# --------------------------------------------------------------------------- #
def test_integrated_lufs_matches_reference_sine():
    # 20 sn: BS.1770 400 ms bloklarının en az 10'u kapıdan geçmeli
    t = np.arange(int(20 * SR)) / SR
    left = 0.1 * np.sin(2 * math.pi * 1000 * t)       # −20 dBFS
    # BS.1770 referansı: iki kanalda −20 dBFS 1 kHz sinüs ≈ −20 LUFS
    stereo = np.stack([left, left], axis=1)
    assert loudness.integrated_lufs(stereo, SR) == pytest.approx(-20.0, abs=0.6)
    # Tek kanal aynı sinyal: −3,01 dB kanal farkı → ≈ −23 LUFS
    assert loudness.integrated_lufs(left, SR) == pytest.approx(-23.05, abs=0.6)
    assert loudness.sample_peak_dbfs(left) == pytest.approx(-20.0, abs=0.2)
    assert loudness.true_peak_dbfs(left, SR) <= loudness.sample_peak_dbfs(left) + 0.5


def test_k_weighting_matches_bs1770_curve():
    """K-ağırlık eğrisi referans değerlerle ±0,2 dB içinde olmalı."""
    def gain_db(hz: float) -> float:
        t = np.arange(int(2 * SR)) / SR
        sine = np.sin(2 * math.pi * hz * t)
        filtered = loudness.k_weighted(sine, SR).reshape(-1)
        return 20 * math.log10(np.sqrt(np.mean(filtered ** 2)) /
                               np.sqrt(np.mean(sine ** 2)))

    assert gain_db(1000) == pytest.approx(0.65, abs=0.2)     # referans +0,61
    assert gain_db(3000) == pytest.approx(3.75, abs=0.2)     # referans +3,73
    assert gain_db(100) == pytest.approx(-1.2, abs=0.3)      # referans −1,24


def test_normalize_lufs_hits_target_and_ceiling():
    rng = np.random.default_rng(3)
    noise = (rng.standard_normal(int(6 * SR)) * 0.02).astype(np.float32)
    out = loudness.normalize_lufs(noise, SR, target_lufs=-14.0, peak_ceiling_dbtp=-1.5)
    assert loudness.integrated_lufs(out, SR) == pytest.approx(-14.0, abs=1.0)
    assert loudness.true_peak_dbfs(out, SR) <= -1.4


def test_normalize_lufs_silent_input_is_safe():
    silence = np.zeros(SR, np.float32)
    out = loudness.normalize_lufs(silence, SR)
    assert np.allclose(out, 0.0)
    assert loudness.integrated_lufs(silence, SR) <= -60.0


def test_band_ratio_and_silence_ratio():
    t = np.arange(int(3 * SR)) / SR
    high = 0.2 * np.sin(2 * math.pi * 3000 * t)
    assert loudness.band_ratio(high, SR, 1500, 5000) > 0.8
    assert loudness.band_ratio(high, SR, 20, 55) < 0.01
    gated = np.concatenate([0.2 * np.sin(2 * math.pi * 440 * t), np.zeros(int(SR))])
    assert loudness.silence_ratio(gated, SR, -40) == pytest.approx(0.25, abs=0.05)


# --------------------------------------------------------------------------- #
# pitch
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("hz", [150.0, 300.0, 440.0, 587.0])
def test_yin_detects_exact_pitch(hz):
    frame = np.sin(2 * math.pi * hz * np.arange(2048) / SR).astype(np.float32)
    assert pitch.yin(frame, SR) == pytest.approx(hz, rel=0.02)


def test_pitch_helpers_on_two_note_signal():
    first = np.sin(2 * math.pi * 220 * np.arange(int(0.6 * SR)) / SR)
    second = np.sin(2 * math.pi * 330 * np.arange(int(0.6 * SR)) / SR)
    track = pitch.track_pitch(np.concatenate([first, second]).astype(np.float32), SR)
    notes = pitch.distinct_pitches(track)
    assert notes >= 1
    assert pitch.pitch_range_semitones(track) >= 6.0
    assert 180 <= pitch.median_pitch(track) <= 360
    assert pitch.to_midi(440.0) == pytest.approx(69.0, abs=0.01)


# --------------------------------------------------------------------------- #
# music_search (ağ yok: sahte oturum)
# --------------------------------------------------------------------------- #
def test_parse_openverse_filters_licences_and_vocals():
    from muslim_studio.services import music_search

    payload = {"results": [
        {"id": "1", "title": "Ney improvisation", "creator": "A", "duration": 63000,
         "genres": ["vocal"],
         "license": "cc0", "url": "https://x/1.mp3", "foreign_landing_url": "https://o/1"},
        {"id": "2", "title": "Oud taqsim", "creator": "B", "duration": 45000,
         "license": "by", "url": "https://x/2.mp3"},
        {"id": "3", "title": "Ambient pad", "creator": "C", "duration": 30000,
         "license": "by-nc", "url": "https://x/3.mp3"},
        {"id": "4", "title": "Spiritual", "creator": "D", "duration": 30000,
         "license": "pdm", "url": "https://x/4.mp3"},
    ]}
    results = music_search.parse_openverse(payload)
    titles = {r.title for r in results}
    assert "Ambient pad" not in titles                 # NC elenir
    assert "Ney improvisation" not in titles           # vokal türü → elenir (söz riski)
    assert "Oud taqsim" in titles and "Spiritual" in titles
    by = next(r for r in results if r.title == "Oud taqsim")
    assert by.requires_attribution is True             # CC BY → atıf
    pdm = next(r for r in results if r.title == "Spiritual")
    assert pdm.requires_attribution is False           # kamu malı


def test_parse_freesound_license_labels():
    from muslim_studio.services import music_search

    payload = {"results": [
        {"id": 9, "name": "ney solo", "username": "u", "duration": 20.5,
         "license": "Creative Commons 0",
         "previews": {"preview-hq-mp3": "https://f/9.mp3"}},
        {"id": 10, "name": "taqsim", "username": "v", "duration": 33.0,
         "license": "Attribution", "previews": {"preview-hq-mp3": "https://f/10.mp3"}},
        {"id": 11, "name": "pop", "username": "w", "duration": 10.0,
         "license": "Attribution Noncommercial",
         "previews": {"preview-hq-mp3": "https://f/11.mp3"}},
    ]}
    results = music_search.parse_freesound(payload)
    assert [r.title for r in results] == ["taqsim"]   # NC ve vokalli başlık elenir
    assert results[0].requires_attribution is True
    assert results[0].page_url.endswith("/s/10/")


def test_search_all_uses_session_and_reports_warnings():
    from muslim_studio.services import music_search

    session = FakeSession([
        FakeResponse({"results": [
            {"id": "1", "title": "ney solo", "creator": "A", "duration": 60000,
             "license": "cc0", "url": "https://x/1.mp3"},
        ]}),
        FakeResponse({"results": []}),
    ])
    results, warnings = music_search.search_all(queries=("ney", "oud"), per_query=4,
                                                limit=5, session=session)
    assert len(results) == 1 and results[0].source == "openverse"
    assert session.calls and "api.openverse.org" in session.calls[0][0]
    assert isinstance(warnings, list)


def test_download_rejects_oversized_and_writes_file(tmp_path):
    from muslim_studio.services import music_search

    result = music_search.AudioResult(
        source="openverse", title="ney", artist="A", license="cc0",
        license_version="1.0", audio_url="https://x/1.mp3",
        page_url="https://o/1", duration=17.0)
    session = FakeSession([FakeResponse(content=b"RIFF" + b"0" * 8000)])
    path = music_search.download(result, tmp_path, session=session)
    assert path.is_file() and path.stat().st_size > 1000
    assert path.suffix == ".mp3"

    # 40 MB sınırı: parça akarken iptal edilir (kısmi dosya silinir)
    huge = music_search.AudioResult(
        source="openverse", title="ney", artist="A", license="cc0",
        license_version="1.0", audio_url="https://x/2.mp3",
        page_url="https://o/2", duration=17.0)
    big = FakeResponse(content=b"0" * (1024 * 1024))
    big._chunks = [b"0" * (1024 * 1024)] * 50          # 50 MB
    with pytest.raises(music_search.MusicSearchError) as info:
        music_search.download(huge, tmp_path, session=FakeSession([big]))
    assert info.value.kind == "space"
    assert not list(tmp_path.glob("*.part"))


def test_write_attribution_only_for_cc_by(tmp_path):
    from muslim_studio.services import music_search

    cc0 = music_search.AudioResult(
        source="openverse", title="ney", artist="A", license="cc0",
        license_version="1.0", duration=1.0)
    audio = tmp_path / "parca.mp3"
    audio.write_bytes(b"x")
    assert music_search.write_attribution(cc0, audio) is None

    cc0.requires_attribution = True
    note = music_search.write_attribution(cc0, audio)
    assert note is not None and note.is_file()
    text = note.read_text(encoding="utf-8")
    assert "CC BY" in text and "ney" in text


# --------------------------------------------------------------------------- #
# narration_model
# --------------------------------------------------------------------------- #
def test_narration_text_cleans_verse_numbers():
    from muslim_studio.services.narration_model import (NarrationSpec, clean_for_speech,
                                                        narration_text)

    text = narration_text("İnşirah", "(94. Sure)",
                          "1. Rahatlatmadık mı?\n2. Yükünü indirmedik mi?")
    assert "1." not in text.split("\n")[0]
    assert "Rahatlatmadık mı?" in text
    assert clean_for_speech("94:5 - Sabret") == "Sabret"
    spec = NarrationSpec()
    assert spec.validate() is None and spec.voice == "Fola"
    assert 0.0 <= spec.echo_amount() <= 1.0


def test_duration_for_matches_targets():
    from muslim_studio.services.narration_model import (NarrationSpec, duration_for,
                                                        text_spec_for)

    spec = NarrationSpec()
    # Kullanıcı hedefi: anlatım + 1,5 sn giriş + 2,5 sn kuyruk
    assert duration_for(16.0, spec) == pytest.approx(20.0, abs=0.01)
    ratios = text_spec_for(16.0, spec)
    assert 0.0 < ratios["body_start_ratio"] < 0.2
    assert 0.5 < ratios["done_ratio"] < 1.0


# --------------------------------------------------------------------------- #
# mix: anlatım + müzik, ducking, yankı, süre
# --------------------------------------------------------------------------- #
def test_build_mix_extends_to_narration_and_ducks_music(tmp_path):
    from muslim_studio.core.mix import build_mix

    music = _write_wav(tmp_path / "music.wav",
                       0.15 * np.sin(2 * math.pi * 220 * np.arange(int(20 * SR)) / SR))
    voice = _write_wav(tmp_path / "voice.wav",
                       0.4 * np.sin(2 * math.pi * 180 * np.arange(int(6 * SR)) / SR))
    out = tmp_path / "mix.wav"
    result = build_mix(out, total_seconds=10.0, music_path=music,
                       narration_wav=voice, narration_echo=0.35)
    assert result.path == out and out.is_file()
    # Verilen süre korunur (kullanıcı 10 sn seçti); anlatım 8 sn'lik yerleşime sığar
    assert result.duration == pytest.approx(10.0, abs=0.05)
    assert result.has_narration and result.has_music

    with wave.open(str(out)) as handle:
        rate = handle.getframerate()
        data = np.frombuffer(handle.readframes(handle.getnframes()), "<i2")
    audio = data.reshape(-1, 2).astype(np.float32) / 32768.0
    # Seslendirme bölgesi müzik-only bölgeden yüksek olmalı (ducking çalışıyor)
    voice_span = audio[int(1.6 * rate):int(3.0 * rate)]
    tail_span = audio[int(6.6 * rate):int(7.6 * rate)]
    assert np.sqrt(np.mean(voice_span ** 2)) > np.sqrt(np.mean(tail_span ** 2)) * 1.5
    assert not np.isnan(audio).any()


def test_build_mix_without_narration_keeps_music(tmp_path):
    from muslim_studio.core.mix import build_mix

    music = _write_wav(tmp_path / "music.wav",
                       0.1 * np.sin(2 * math.pi * 300 * np.arange(int(6 * SR)) / SR))
    out = tmp_path / "mix2.wav"
    result = build_mix(out, total_seconds=6.0, music_path=music, narration_wav=None)
    assert out.is_file()
    assert result.duration == pytest.approx(6.0, abs=0.2)


def test_render_mix_writes_playable_file(tmp_path, monkeypatch):
    from muslim_studio.core import renderer
    from muslim_studio.core.runner import JobContext

    music = _write_wav(tmp_path / "music.wav",
                       0.1 * np.sin(2 * math.pi * 260 * np.arange(int(12 * SR)) / SR))
    voice = _write_wav(tmp_path / "voice.wav",
                       0.3 * np.sin(2 * math.pi * 160 * np.arange(int(5 * SR)) / SR))
    spec = VideoSpec(duration=12.0)
    spec.music.mode = "library"
    spec.music.path = str(music)
    spec.narration.enabled = True
    spec.narration.path = str(voice)
    spec.narration.duration = 5.0

    monkeypatch.setattr(renderer, "mix_cache_path", lambda _spec: tmp_path / "mix.wav")
    path, warnings = renderer.build_render_mix(spec, JobContext(), tmp_path)
    assert path and Path(path).is_file()
    assert not warnings or all(isinstance(w, str) for w in warnings)

    # Seslendirme yoksa ve müzik dosyası yoksa: eski davranış (sessiz)
    plain = VideoSpec(duration=12.0)
    assert renderer.build_render_mix(plain, JobContext(), tmp_path) == ("", [])


# --------------------------------------------------------------------------- #
# preview proxy
# --------------------------------------------------------------------------- #
def test_content_signature_stable_and_sensitive():
    from muslim_studio.core.preview_video import content_signature

    spec = VideoSpec(duration=17.0)
    first = content_signature(spec, size=(540, 960), fps=24)
    assert first == content_signature(spec, size=(540, 960), fps=24)
    spec.text.title = "Değişti"
    assert content_signature(spec, size=(540, 960), fps=24) != first
    assert content_signature(VideoSpec(duration=17.0), size=(360, 640),
                             fps=24) != first


def test_build_proxy_creates_video_with_audio(tmp_path, monkeypatch):
    from muslim_studio.core import preview_video
    from muslim_studio.core.runner import JobContext

    monkeypatch.setattr(preview_video, "preview_dir", lambda: tmp_path)
    music = _write_wav(tmp_path / "music.wav",
                       0.08 * np.sin(2 * math.pi * 240 * np.arange(int(5 * SR)) / SR))
    spec = VideoSpec(duration=4.0)
    spec.music.mode = "library"
    spec.music.path = str(music)
    spec.text.title = "Kısa"
    spec.text.body = "deneme"
    proxy = preview_video.build_proxy(spec, size_name="fast", mix_path=music,
                                      ctx=JobContext())
    assert proxy.path.is_file()
    info = preview_video.proxy_info(proxy.path)
    assert info.get("width") == 360 and info.get("height") == 640
    assert info.get("has_audio") is True
    assert info.get("duration", 0) == pytest.approx(4.0, abs=0.3)

    # Aynı içerik → önbellekten (0 s)
    again = preview_video.build_proxy(spec, size_name="fast", mix_path=music)
    assert again.from_cache is True and again.path == proxy.path


def test_prune_cache_keeps_newest(tmp_path, monkeypatch):
    from muslim_studio.core import preview_video

    monkeypatch.setattr(preview_video, "preview_dir", lambda: tmp_path)
    for index in range(5):
        path = tmp_path / f"p{index}.mp4"
        path.write_bytes(b"x" * 5000)
        import os
        os.utime(path, times=(1_700_000_000 + index, 1_700_000_000 + index))
    removed = preview_video.prune_cache(keep=2)
    assert removed == 3
    assert sorted(p.name for p in tmp_path.glob("*.mp4")) == ["p3.mp4", "p4.mp4"]


# --------------------------------------------------------------------------- #
# anahtar yönetimi
# --------------------------------------------------------------------------- #
def test_keys_roundtrip_and_masking():
    from muslim_studio.services import keys

    settings: dict = {}
    entries = [keys.ApiKey(key="AIza" + "a" * 33, label="birinci"),
               keys.ApiKey(key="AIza" + "b" * 33, label="ikinci")]
    keys.save_keys(settings, entries)
    assert settings["gemini_api_key"] == entries[0].key        # eski alan korunur
    loaded = keys.load_keys(settings)
    assert [e.label for e in loaded] == ["birinci", "ikinci"]
    masked = keys.mask(entries[0].key)
    assert masked.startswith("AIza") and "…" in masked
    assert entries[0].key not in masked               # tam anahtar sızmaz

    keys.move(loaded, 0, 1)
    assert loaded[0].label == "ikinci"

    keys.apply_status(loaded, entries[0].key, "quota")
    active = keys.active_key(loaded)                           # soğumadakini atlar
    assert active is not None and active.key == entries[1].key


def test_keys_migrates_legacy_single_key():
    from muslim_studio.services import keys

    settings = {"gemini_api_key": "AIza" + "c" * 33}
    loaded = keys.load_keys(settings)
    assert len(loaded) == 1 and loaded[0].key.endswith("c" * 33)
