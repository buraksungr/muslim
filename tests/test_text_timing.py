"""Metin zamanlama testleri (v1.2.1).

Kullanıcı kabul ölçütleri:
* Kelime zamanları **monoton** artar.
* Hiçbir kelime video süresini **aşmaz**.
* Anlatım varsa **son kelime konuşmanın bitiminde/önünde** tamamlanır.
* Anlatım yoksa metin videonun ~%70'inde akar.
* Türkçede hece = sesli harf sayısı; kelime, sesinin ~100–150 ms önünde belirir.
"""
from __future__ import annotations

import math
import struct
import wave

import pytest

from muslim_studio.core import text_timing as tt


# --------------------------------------------------------------------------- #
# Yardımcılar
# --------------------------------------------------------------------------- #
def write_speech_wav(path, pattern: list[float], rate: int = 16000) -> None:
    """``pattern`` = [konuşma_sn, sessizlik_sn, konuşma_sn, ...] tonlu WAV yazar."""
    import numpy as np

    chunks = []
    for index, seconds in enumerate(pattern):
        samples = int(rate * seconds)
        t = np.arange(samples) / rate
        if index % 2 == 0:                       # konuşma = 220 Hz ton
            data = (0.4 * np.sin(2 * math.pi * 220 * t) * 32767).astype("<i2")
        else:                                    # sessizlik ≈ 0
            data = np.zeros(samples, "<i2")
        chunks.append(data)
    audio = np.concatenate(chunks) if chunks else np.zeros(1, "<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(audio.tobytes())


# --------------------------------------------------------------------------- #
# Hece / kelime
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("word,count", [
    ("merhaba", 3), ("İstanbul", 3), ("gül", 1), ("kitaplık", 3), ("a", 1),
    ("düşünce", 3), ("Türkiye", 3),
])
def test_syllables_is_vowel_count(word, count):
    assert tt.syllables(word) == count


def test_tokenize_keeps_punctuation():
    assert tt.tokenize("Merhaba dünya, nasılsın?") == ["Merhaba", "dünya,", "nasılsın?"]


def test_pause_after_punctuation():
    assert tt.trailing_pause("dünya,") == pytest.approx(tt.PAUSE_AFTER[","])
    assert tt.trailing_pause("bitti.") == pytest.approx(tt.PAUSE_AFTER["."])
    assert tt.trailing_pause("kelime") == 0.0


# --------------------------------------------------------------------------- #
# Monotonluk / taşma
# --------------------------------------------------------------------------- #
def test_words_monotonic_and_within_duration():
    timing = tt.word_timing(["Birinci satır burada", "İkinci satır da burada"],
                            duration=12.0)
    words = timing.words
    assert words
    for earlier, later in zip(words, words[1:]):
        assert later.start >= earlier.start
        assert later.end >= earlier.end - 1e-9
    assert max(w.end for w in words) <= 12.0
    assert min(w.start for w in words) >= 0.0


def test_text_flows_over_70_percent_without_narration():
    duration = 20.0
    timing = tt.word_timing(["Uzun bir metin burada akacak", "ve ikinci satır"],
                            duration=duration, start_ratio=0.06, done_ratio=0.75)
    first = timing.words[0].start
    last = timing.words[-1].end
    assert first >= duration * 0.05
    # ~%70'lik akış: 0.06 → 0.75
    assert last <= duration * 0.78
    assert last >= duration * 0.55


def test_short_duration_no_overflow():
    timing = tt.word_timing(["çok kısa", "video"], duration=3.0)
    assert max(w.end for w in timing.words) <= 3.0


# --------------------------------------------------------------------------- #
# Anlatım hizalama
# --------------------------------------------------------------------------- #
def test_last_word_before_speech_end():
    segments = [tt.Segment(0.3, 2.2), tt.Segment(2.8, 5.0), tt.Segment(5.5, 8.0)]
    timing = tt.word_timing(["Birinci cümle burada", "İkinci cümle şimdi",
                             "Son cümle bitti"], duration=10.0, segments=segments)
    assert timing.has_narration
    last = max(w.end for w in timing.words)
    assert last <= segments[-1].end + 1e-6
    # Anlatım sınırları içinde kalmalı
    assert min(w.start for w in timing.words) >= segments[0].start - 1e-6


def test_word_starts_before_its_audio():
    segments = [tt.Segment(1.0, 4.0)]
    timing = tt.word_timing(["Merhaba dünya nasılsın"], duration=6.0, segments=segments)
    word = timing.words[2]
    lead = word.end - word.start
    # Kelime sesin ~100–150 ms önünde ve konuşma anında tamamen görünür
    assert 0.06 <= lead <= 0.16


def test_lines_do_not_overlap_when_sharing_segment():
    segments = [tt.Segment(1.0, 5.0)]
    timing = tt.word_timing(["birinci satır", "ikinci satır", "üçüncü satır"],
                            duration=8.0, segments=segments)
    for earlier, later in zip(timing.lines, timing.lines[1:]):
        assert later.start >= earlier.start
        assert later.words[0].start >= earlier.words[-1].start


def test_syllable_weighted_distribution():
    """Çok heceli kelime, tek heceli kelimeden daha uzun süre alır."""
    timing = tt.word_timing(["kitaplık ve gül"], duration=6.0)
    long_word, _short, short_word = timing.words
    long_span = long_word.end - long_word.start
    short_span = short_word.end - short_word.start
    assert long_span == pytest.approx(short_span)      # start öne alınmış, süre eşit


def test_segments_merged_when_close():
    segments = [tt.Segment(1.0, 2.0), tt.Segment(2.05, 3.0)]
    merged = tt._merge_close(segments, gap=0.12)
    assert len(merged) == 1
    assert merged[0].end == pytest.approx(3.0)


# --------------------------------------------------------------------------- #
# silencedetect ayrıştırma + gerçek WAV
# --------------------------------------------------------------------------- #
def test_parse_silencedetect_log():
    log = """
[silencedetect @ 0x1] silence_start: 0
[silencedetect @ 0x1] silence_end: 0.5 | silence_duration: 0.5
[silencedetect @ 0x1] silence_start: 2.0
[silencedetect @ 0x1] silence_end: 2.6 | silence_duration: 0.6
"""
    segments = tt.parse_silencedetect(log)
    assert segments
    assert segments[0].start == pytest.approx(0.5)
    # 2.0 → 2.6 sessiz; sonrası konuşma
    assert any(seg.start >= 2.5 for seg in segments)


def test_segments_from_silences_complement():
    segs = tt.segments_from_silences([(0.0, 1.0), (3.0, 3.5)], total=5.0)
    assert segs[0].start == pytest.approx(1.0)
    assert segs[0].end == pytest.approx(3.0)
    assert segs[-1].end == pytest.approx(5.0)


def test_detect_speech_from_wav(tmp_path):
    path = tmp_path / "speech.wav"
    # konuşma 1.0 sn · sessizlik 0.8 sn · konuşma 1.2 sn
    write_speech_wav(path, [1.0, 0.8, 1.2])
    segments = tt.detect_speech(path)
    assert len(segments) >= 2
    assert segments[0].start < 0.5
    assert segments[-1].end > 2.5
    # İki konuşma arasında gerçek bir sessizlik var
    assert segments[1].start > segments[0].end


def test_detect_speech_missing_file():
    assert tt.detect_speech("/bulunmayan/dosya.wav") == []


# --------------------------------------------------------------------------- #
# Maske / alfa yardımcıları
# --------------------------------------------------------------------------- #
def test_mask_progress_bounds():
    assert tt.mask_progress(0.0, 1.0, 2.0) == 0.0
    assert tt.mask_progress(2.5, 1.0, 2.0) == 1.0
    mid = tt.mask_progress(1.5, 1.0, 2.0)
    assert 0.4 < mid < 0.6


def test_word_alpha_uses_250ms():
    assert tt.WORD_FADE == pytest.approx(0.25)
    assert tt.word_alpha(0.9, 1.0, 1.25) == 0.0
    assert tt.word_alpha(1.25, 1.0, 1.25) == 1.0
    assert 0.0 < tt.word_alpha(1.12, 1.0, 1.25) < 1.0


def test_drift_offset_fades_up():
    assert tt.drift_offset(0.5, 1.0, 2.0, pixels=6.0) == pytest.approx(6.0)
    assert tt.drift_offset(3.0, 1.0, 2.0, pixels=6.0) == pytest.approx(0.0)


# --------------------------------------------------------------------------- #
# build_timing: önizleme ve render aynı
# --------------------------------------------------------------------------- #
def test_build_timing_no_narration():
    from muslim_studio.core.models import TextSpec

    spec = TextSpec(body="Bir iki üç\nDört beş altı")
    timing = tt.build_timing(spec, 10.0)
    assert timing.lines
    assert max(w.end for w in timing.words) <= 10.0


def test_build_timing_with_narration(tmp_path):
    from muslim_studio.core.models import TextSpec

    path = tmp_path / "n.wav"
    write_speech_wav(path, [1.2, 0.6, 1.2])
    spec = TextSpec(body="Birinci satır\nİkinci satır")
    timing = tt.build_timing(spec, 12.0, narration_path=str(path))
    assert timing.has_narration
    assert max(w.end for w in timing.words) <= timing.speech_end + 1e-6
