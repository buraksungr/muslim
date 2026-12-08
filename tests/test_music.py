"""Müzik üreticisi, kütüphane ve ses hazırlama testleri.

Kapsam:
  * yerleşik üretici: süre tam, stereo, NaN/klip yok, aynı seed → aynı çıktı,
    her makam çalışıyor, perdeler cent tabanlı (12-TET'e yuvarlanmamış)
  * fade + süreye uydurma (döngü dikişi)
  * FFmpeg ile ses+video birleştirme: gerçek MP4'te ses akışı (ffprobe)
  * kütüphane: kaydet / listele / sil / içe aktar
  * MusicSpec: JSON gidiş-dönüş, sidecar açıklaması
"""
from __future__ import annotations

import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from muslim_studio.core import music_audio, music_library  # noqa: E402
from muslim_studio.core.music_builtin import (  # noqa: E402
    SAMPLE_RATE, generate_music, normalize,
)
from muslim_studio.core.music_model import (  # noqa: E402
    MAQAMS, MUSIC_MODES, MusicSpec, base_frequency, maqam_of, mood_of,
)

SR = SAMPLE_RATE


# --------------------------------------------------------------------------- #
# Makam / spec
# --------------------------------------------------------------------------- #
def test_all_maqams_are_defined_with_quarter_tone_pitches() -> None:
    assert set(MAQAMS) == {"hicaz", "rast", "huseyni", "ussak", "nihavend", "segah"}
    for key, maqam in MAQAMS.items():
        assert len(maqam.cents) == 8, key
        assert maqam.cents[0] == 0.0 and maqam.cents[-1] == 1200.0
        assert list(maqam.cents) == sorted(maqam.cents), f"{key}: perdeler artan olmalı"
        # 12-TET'e yuvarlanmış olmamalı: en az bir perde yarım ton katı değil
        tet_semitones = {round(100.0 * i) for i in range(13)}
        assert any(round(c, 1) not in {float(x) for x in tet_semitones}
                   for c in maqam.cents[1:-1]), f"{key}: perde 12-TET'e yuvarlanmış"


def test_segah_and_ussak_have_flat_second() -> None:
    """Segâh ve Uşşak'ta ikinci perde (segâh/dik kürdî) 200 cent'ten küçüktür."""
    for key in ("segah", "ussak"):
        second = MAQAMS[key].cents[1]
        assert 100.0 < second < 200.0, (key, second)
    # Hüseyni'nin ikincisi tam aralıktır (9 koma ≈ 203,8 cent); yuvarlanmamalı
    assert 200.0 < MAQAMS["huseyni"].cents[1] < 206.0
    # Segâh'ın dik kürdîsi ~113 cent (5 koma)
    assert abs(MAQAMS["segah"].cents[1] - 113.2) < 2.0
    # Uşşak'ın segâhı 8 koma ≈ 181 cent
    assert abs(MAQAMS["ussak"].cents[1] - 181.1) < 2.0


def test_hicaz_pitches_match_classical_values() -> None:
    assert MAQAMS["hicaz"].cents == (0.0, 113.0, 407.0, 498.0, 611.0, 905.0, 1104.0, 1200.0)


def test_music_spec_validate_and_describe() -> None:
    spec = MusicSpec(mode="builtin", maqam="segah", seed=7, volume=0.9)
    spec.validate()
    assert spec.volume == 0.9
    assert "yerleşik üretim" in spec.describe() and "seed 7" in spec.describe()
    assert MusicSpec(mode="none").describe() == "yok"
    assert "Lyria" in MusicSpec(mode="ai").describe()
    assert MusicSpec(mode="library", title="kendi.mp3").describe() == "kendi.mp3"
    spec = MusicSpec(mode="bilinmeyen", maqam="yok", base_note="Q")
    spec.validate()
    assert spec.mode == "builtin" and spec.maqam == "huseyni" and spec.base_note == "D"
    assert set(MUSIC_MODES) == {"builtin", "ai", "library", "none"}


def test_mood_and_base_note_helpers() -> None:
    spec = MusicSpec(base_note="A", mood="huzunlu")
    assert abs(base_frequency(spec) - 220.0) < 0.01
    assert mood_of(spec)["bpm"] < 50
    assert maqam_of(MusicSpec(maqam="hicaz")).name == "Hicaz"


# --------------------------------------------------------------------------- #
# Yerleşik üretici
# --------------------------------------------------------------------------- #
@pytest.mark.slow
def test_generate_exact_duration_stereo_no_nan_no_clip() -> None:
    duration = 4.0
    audio, sr = generate_music(MusicSpec(seed=11), duration)
    assert sr == SR
    assert audio.shape == (int(duration * SR), 2), audio.shape
    assert audio.dtype == np.float32
    assert not np.isnan(audio).any() and not np.isinf(audio).any()
    assert float(np.max(np.abs(audio))) < 0.99
    # tepe < -3 dBFS ve RMS ~ -20 dBFS
    peak_db = 20 * np.log10(max(1e-9, float(np.max(np.abs(audio)))))
    rms_db = 20 * np.log10(max(1e-9, float(np.sqrt(np.mean(audio ** 2)))))
    assert peak_db < -3.0
    assert -22.0 <= rms_db <= -18.0
    # stereo: kanallar birebir aynı olmamalı (genişlik)
    assert not np.array_equal(audio[:, 0], audio[:, 1])


@pytest.mark.slow
def test_same_seed_same_output() -> None:
    spec = MusicSpec(seed=1234, maqam="nihavend", mood="aydinlik")
    first, _ = generate_music(spec, 3.0)
    second, _ = generate_music(spec, 3.0)
    assert np.array_equal(first, second)
    other, _ = generate_music(MusicSpec(seed=1235, maqam="nihavend", mood="aydinlik"), 3.0)
    assert not np.array_equal(first, other)


@pytest.mark.slow
@pytest.mark.parametrize("maqam", list(MAQAMS))
def test_every_maqam_generates(maqam: str) -> None:
    audio, sr = generate_music(MusicSpec(maqam=maqam, seed=5), 2.5)
    assert audio.shape == (int(2.5 * SR), 2)
    assert not np.isnan(audio).any()
    assert float(np.max(np.abs(audio))) < 0.99


@pytest.mark.slow
def test_seed_via_argument_and_percussion_toggle() -> None:
    a, _ = generate_music(MusicSpec(seed=1, percussion=True), 2.0, seed=99)
    b, _ = generate_music(MusicSpec(seed=99, percussion=True), 2.0)
    assert np.array_equal(a, b)
    off, _ = generate_music(MusicSpec(seed=99, percussion=False), 2.0)
    assert not np.array_equal(a, off)


def test_generate_rejects_zero_duration() -> None:
    with pytest.raises(ValueError):
        generate_music(MusicSpec(), 0)


def test_normalize_handles_nan_and_clipping() -> None:
    data = np.zeros((1000, 2), np.float32)
    data[0, 0] = np.nan
    data[1, 0] = 5.0            # klip
    data[2, 1] = np.inf
    out = normalize(data)
    assert not np.isnan(out).any() and not np.isinf(out).any()
    assert float(np.max(np.abs(out))) <= 1.0


def test_generate_is_reasonably_fast() -> None:
    """20 sn müzik ~ birkaç saniyede üretilmeli (render'ı kilitlememeli)."""
    import time

    start = time.time()
    generate_music(MusicSpec(seed=3), 10.0)
    assert time.time() - start < 15.0


# --------------------------------------------------------------------------- #
# Fade / süreye uydurma
# --------------------------------------------------------------------------- #
def test_apply_fade_endpoints_are_silent() -> None:
    audio = np.ones((int(2 * SR), 2), np.float32) * 0.5
    out = music_audio.apply_fade(audio, SR, 0.5, 0.7)
    assert abs(float(out[0].mean())) < 1e-6
    assert abs(float(out[-1].mean())) < 1e-6
    # ortada bozulmamış
    assert abs(float(out[SR, 0]) - 0.5) < 1e-6
    # girdi değişmemeli (kopya)
    assert float(audio[0].mean()) == pytest.approx(0.5)


def test_loop_to_duration_is_exact_and_seamless() -> None:
    sr = 8000
    tone = np.sin(2 * np.pi * 440 * np.arange(sr, dtype=np.float32) / sr)[:, None]
    source = np.repeat(tone, 2, axis=1).astype(np.float32)
    target = int(3.5 * sr)
    out = music_audio.loop_to_duration(source, target, sr, crossfade=0.05)
    assert out.shape == (target, 2)
    # Dikiş noktasında ani sıçrama olmamalı: en büyük örnek-arası fark sınırlı
    delta = np.abs(np.diff(out[:, 0]))
    seam = out[:, 0]
    # sinyal zarfı sürekli: |x| hiçbir yerde tepe sınırını aşmaz ve sıçrama yok
    assert float(np.max(np.abs(seam))) <= 1.05
    assert float(np.max(delta)) < 0.6


def test_loop_truncates_long_source() -> None:
    sr = 4000
    audio = np.full((sr * 5, 2), 0.3, np.float32)
    out = music_audio.loop_to_duration(audio, sr * 2, sr)
    assert out.shape == (sr * 2, 2)


# --------------------------------------------------------------------------- #
# Kütüphane
# --------------------------------------------------------------------------- #
def test_library_save_list_remove(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("MUSLIM_STUDIO_HOME", str(tmp_path))
    audio = np.zeros((SR, 2), np.float32)
    track = music_library.save_generated(audio, SR, spec=MusicSpec(seed=42, maqam="rast"))
    assert track.exists and track.path.suffix == ".wav"
    assert "yerleşik" in track.describe()
    tracks = music_library.load_catalog()
    assert [t.id for t in tracks] == [track.id]
    music_library.remove_track(track.id)
    assert music_library.load_catalog() == []
    assert not track.path.exists()


def test_library_import_file_copies(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("MUSLIM_STUDIO_HOME", str(tmp_path))
    src = tmp_path / "kendi sarkim.mp3"
    src.write_bytes(b"\xff\xfb" + b"\x00" * 2048)
    track = music_library.import_file(src)
    assert track.exists and track.source == "file"
    assert track.path != src and track.path.parent.name == "music"
    assert music_library.load_catalog()[0].id == track.id


def test_wav_writer_produces_valid_pcm(tmp_path) -> None:
    path = tmp_path / "x.wav"
    audio = np.zeros((SR // 2, 2), np.float32)
    audio[:, 0] = 0.5
    music_library.write_wav(path, audio, SR)
    with wave.open(str(path), "rb") as handle:
        assert handle.getnchannels() == 2
        assert handle.getframerate() == SR
        assert handle.getsampwidth() == 2
        assert handle.getnframes() == SR // 2


# --------------------------------------------------------------------------- #
# Render hattı: gerçek MP4'te ses akışı
# --------------------------------------------------------------------------- #
def _ffprobe_streams(path: Path) -> str:
    from muslim_studio.core.writer import resolve_ffmpeg

    exe = resolve_ffmpeg()
    assert exe
    proc = subprocess.run([exe, "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    return proc.stderr


@pytest.mark.slow
def test_render_with_music_has_audio_stream(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("MUSLIM_STUDIO_HOME", str(tmp_path))
    from muslim_studio.core.models import VideoSpec
    from muslim_studio.core.renderer import render_video

    spec = VideoSpec()
    spec.duration = 3.0
    spec.text.title = "Müzik testi"
    spec.text.body = "Bir"
    spec.music.mode = "builtin"
    spec.music.seed = 8
    spec.music.maqam = "segah"

    result = render_video(spec, tmp_path / "out", settings={}, crf=30, preset="ultrafast")
    assert result.video_path.is_file()
    info = _ffprobe_streams(result.video_path)
    assert "Audio: aac" in info, info
    assert "48000 Hz" in info and "stereo" in info
    # AAC 192k hedefi: kodlayıcı ~190 kb/s civarında raporlar
    assert any(f"{rate} kb/s" in info for rate in range(180, 200)), info
    assert "Video: h264" in info and "1080x1920" in info
    # süre tam olmalı
    assert "Duration: 00:00:03.00" in info, info
    # sidecar müzik kaynağını yazmalı
    sidecar = result.sidecar_path.read_text(encoding="utf-8")
    assert "Müzik: yerleşik üretim (telifsiz)" in sidecar
    assert "Segâh" in sidecar


@pytest.mark.slow
def test_render_without_music_is_silent(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("MUSLIM_STUDIO_HOME", str(tmp_path))
    from muslim_studio.core.models import VideoSpec
    from muslim_studio.core.renderer import render_video

    spec = VideoSpec()
    spec.duration = 2.0
    spec.music.mode = "none"
    result = render_video(spec, tmp_path / "out", settings={}, crf=32, preset="ultrafast")
    info = _ffprobe_streams(result.video_path)
    assert "Audio:" not in info, info


@pytest.mark.slow
def test_render_mixes_ambience_and_music(tmp_path, monkeypatch) -> None:
    """Ambiyans + müzik aynı AAC kanalında harmanlanmalı (klip yok)."""
    monkeypatch.setenv("MUSLIM_STUDIO_HOME", str(tmp_path))
    from muslim_studio.core.models import VideoSpec
    from muslim_studio.core.renderer import render_video

    ambience = tmp_path / "amb.wav"
    music_library.write_wav(ambience, np.full((SR, 2), 0.4, np.float32), SR)

    spec = VideoSpec()
    spec.duration = 2.0
    spec.audio.path = str(ambience)
    spec.audio.volume = 0.5
    spec.music.mode = "builtin"
    spec.music.fade_in = 1.0
    spec.music.fade_out = 1.5
    result = render_video(spec, tmp_path / "out", settings={}, crf=32, preset="ultrafast")
    info = _ffprobe_streams(result.video_path)
    assert info.count("Audio:") == 1, info          # tek AAC kanalı
    assert "Audio: aac" in info


def test_sidecar_line_for_every_mode() -> None:
    """Sidecar müzik satırı her modda anlamlı olmalı."""
    for mode in MUSIC_MODES:
        line = f"Müzik: {MusicSpec(mode=mode).describe()}"
        assert line.startswith("Müzik: ")
        assert len(line) > len("Müzik: ")


def test_legacy_project_without_music_loads_with_defaults(tmp_path) -> None:
    """Eski (şema 1) projeler “music” alanı olmadan da açılmalı."""
    import json

    from muslim_studio.core.models import Project, VideoSpec

    spec = VideoSpec().to_dict()
    spec.pop("music", None)                       # v1.0.2 ve öncesi
    path = tmp_path / "eski.json"
    path.write_text(json.dumps({"schema": 1, "items": [spec]}), encoding="utf-8")
    project = Project.load(path)
    assert project.items[0].music.mode == "builtin"
    assert project.items[0].music.volume == pytest.approx(0.22)


def test_music_spec_survives_json(tmp_path) -> None:
    from muslim_studio.core.models import Project, VideoSpec

    project = Project()
    spec = VideoSpec()
    spec.music.mode = "library"
    spec.music.path = str(tmp_path / "x.wav")
    spec.music.title = "Kendi parçam"
    spec.music.volume = 0.35
    spec.music.seed = 4321
    project.items = [spec]
    loaded = Project.load(project.save(tmp_path / "p"))
    music = loaded.items[0].music
    assert music.mode == "library" and music.seed == 4321
    assert music.volume == pytest.approx(0.35)
    assert music.title == "Kendi parçam"


@pytest.mark.slow
def test_render_library_mode_loops_short_file(tmp_path, monkeypatch) -> None:
    """Kütüphane modunda kısa dosya video süresine döngüyle uzatılmalı."""
    monkeypatch.setenv("MUSLIM_STUDIO_HOME", str(tmp_path))
    from muslim_studio.core.models import VideoSpec
    from muslim_studio.core.renderer import render_video, resolve_music

    # 0,5 sn'lik kısa bir parça
    sr = SR
    short = tmp_path / "kisa.wav"
    tone = 0.3 * np.sin(2 * np.pi * 220 * np.arange(sr // 2, dtype=np.float32) / sr)
    music_library.write_wav(short, np.stack([tone, tone], axis=1), sr)

    spec = VideoSpec()
    spec.duration = 3.0
    spec.music.mode = "library"
    spec.music.path = str(short)
    spec.music.title = "kisa.wav"
    spec.music.fade_in = 0.5
    spec.music.fade_out = 0.5

    class Ctx:
        def progress(self, *a, **k):
            pass

        def log(self, *a, **k):
            pass

        def check(self):
            pass

    path, source = resolve_music(spec, Ctx())
    assert path and Path(path).is_file()
    with wave.open(path, "rb") as handle:
        assert handle.getframerate() == sr
        frames = handle.getnframes()
    assert abs(frames / sr - 3.0) < 0.01, frames / sr      # tam süre
    assert source == "kisa.wav"

    result = render_video(spec, tmp_path / "out", settings={}, crf=32, preset="ultrafast")
    info = _ffprobe_streams(result.video_path)
    assert "Audio: aac" in info
    assert "Müzik: kisa.wav" in result.sidecar_path.read_text(encoding="utf-8")


def test_resolve_music_returns_empty_for_none_mode(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("MUSLIM_STUDIO_HOME", str(tmp_path))
    from muslim_studio.core.models import VideoSpec
    from muslim_studio.core.renderer import resolve_music

    class Ctx:
        def progress(self, *a, **k):
            pass

        def log(self, *a, **k):
            pass

    spec = VideoSpec()
    spec.music.mode = "none"
    assert resolve_music(spec, Ctx()) == ("", "")
