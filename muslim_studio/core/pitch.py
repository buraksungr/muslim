"""Perde izleme (YIN) ve melodi çeşitliliği ölçümleri.

Kullanıcı geri bildirimi: "müzik tek notaya yapışmış". Üreticiyi düzeltmek
kadar **ölçmek** de gerekiyor; bu modül YIN (de Cheveigné & Kawahara, 2002)
yöntemiyle perde izler ve şu metrikleri verir:

* ``distinct_pitches`` — 17 sn'de kaç farklı perde (yarım ton) duyuluyor
* ``phrase_count`` — sessizliklerle ayrılmış cümle sayısı
* ``breath_ratio`` — nefes (sessiz/çok kıt) kare oranı

YIN, otokorelasyonun "ilk anlamlı çukur" yorumudur; tek notalı sinüslerde de
güvenilir, harmonikli ney'de de.
"""
from __future__ import annotations

import math

import numpy as np

#: Arama aralığı (Hz): ney + drone bölgesi
MIN_HZ = 80.0
MAX_HZ = 1400.0
#: Çerçeve: 40 ms, hop 20 ms
FRAME_SECONDS = 0.040
HOP_SECONDS = 0.020
#: YIN eşiği (aperiyodisite)
THRESHOLD = 0.16


def _mono(audio: np.ndarray) -> np.ndarray:
    data = np.asarray(audio, dtype=np.float32)
    return data.mean(axis=1) if data.ndim > 1 else data


def yin(frame: np.ndarray, sample_rate: int, *, threshold: float = THRESHOLD,
        min_hz: float = MIN_HZ, max_hz: float = MAX_HZ) -> float:
    """Tek çerçeve için F0 (Hz); belirsizse 0.

    YIN adımları: fark fonksiyonu → kümülatif ortalama normalizasyonu (CMND) →
    **mutlak** eşik altındaki ilk çukur → parabolik iyileştirme.
    """
    x = np.asarray(frame, dtype=np.float64)
    if x.size < 64:
        return 0.0
    x = x - x.mean()
    tau_min = max(2, int(sample_rate / max_hz))
    tau_max = min(x.size // 2, int(sample_rate / min_hz))
    if tau_max <= tau_min + 2:
        return 0.0
    n = x.size
    size = 1 << int(math.ceil(math.log2(2 * n)))
    spectrum = np.fft.rfft(x, size)
    correlation = np.fft.irfft(spectrum * np.conj(spectrum), size)[:n]
    if correlation[0] <= 1e-12:
        return 0.0
    # Kümülatif kare toplamları (hızlı enerji terimleri)
    cumulative_sq = np.concatenate(([0.0], np.cumsum(x ** 2)))
    total = cumulative_sq[-1]
    taus = np.arange(1, tau_max + 1)
    # d(τ) = Σ_{j=0}^{n-τ-1} x_j² + Σ_{j=τ}^{n-1} x_j² − 2·r(τ)
    head = total - cumulative_sq[taus]          # Σ_{j=0}^{n-τ-1}
    tail = total - cumulative_sq[taus]          # Σ_{j=τ}^{n-1}
    energy = head + tail
    difference = np.maximum(energy - 2.0 * correlation[1: tau_max + 1], 0.0)
    # CMND
    running = np.cumsum(difference)
    normalized = np.ones(tau_max)
    denom = running / taus
    with np.errstate(divide="ignore", invalid="ignore"):
        normalized[1:] = np.where(denom[1:] > 1e-12, difference[1:] / denom[1:], 1.0)
    normalized = np.nan_to_num(normalized, nan=1.0, posinf=1.0)
    search = normalized[tau_min - 1: tau_max]
    candidates = np.where(search < threshold)[0]
    if candidates.size == 0:
        return 0.0
    tau = int(candidates[0]) + tau_min             # 1-tabanlı indeks
    # ilk çukurun dibine in (yerel minimum)
    while tau < tau_max and normalized[tau] < normalized[tau - 1]:
        tau += 1
    position = tau - 1                             # 0-tabanlı
    if 1 <= position < tau_max - 1:
        left, center, right = normalized[position - 1], normalized[position], normalized[position + 1]
        denominator = left - 2 * center + right
        if abs(denominator) > 1e-12:
            tau = tau + 0.5 * (left - right) / denominator
    return float(sample_rate / tau) if tau > 0 else 0.0


def track_pitch(audio: np.ndarray, sample_rate: int, *, threshold_db: float = -45.0,
                min_hz: float = MIN_HZ, max_hz: float = MAX_HZ) -> list[tuple[float, float]]:
    """(zaman, F0) listesi; sessiz/kararsız çerçeveler atlanır."""
    data = _mono(audio)
    frame = max(64, int(FRAME_SECONDS * sample_rate))
    hop = max(32, int(HOP_SECONDS * sample_rate))
    threshold = 10.0 ** (threshold_db / 20.0)
    result: list[tuple[float, float]] = []
    for start in range(0, max(1, data.size - frame), hop):
        chunk = data[start:start + frame]
        if chunk.size < frame // 2:
            break
        if float(np.sqrt(np.mean(chunk ** 2))) < threshold:
            continue
        hz = yin(chunk, sample_rate, threshold=THRESHOLD, min_hz=min_hz, max_hz=max_hz)
        if hz > 0:
            result.append((start / sample_rate, hz))
    return result


def to_midi(hz: float) -> float:
    return 12.0 * math.log2(hz / 440.0) + 69.0 if hz > 0 else 0.0


def distinct_pitches(track: list[tuple[float, float]], tolerance: float = 0.55) -> int:
    """Yarım ton çözünürlüğünde farklı perde sayısı."""
    if not track:
        return 0
    values = sorted(to_midi(hz) for _, hz in track)
    distinct = 1
    reference = values[0]
    for value in values[1:]:
        if value - reference > tolerance:
            distinct += 1
            reference = value
    return distinct


def median_pitch(track: list[tuple[float, float]]) -> float:
    if not track:
        return 0.0
    return float(np.median([hz for _, hz in track]))


def pitch_range_semitones(track: list[tuple[float, float]]) -> float:
    if not track:
        return 0.0
    values = [to_midi(hz) for _, hz in track]
    return float(max(values) - min(values))


def breaths(audio: np.ndarray, sample_rate: int, *, threshold_db: float = -38.0,
            min_gap: float = 0.20) -> tuple[float, int]:
    """(sessizlik oranı, nefes aralığı sayısı) — 20 ms kareler."""
    data = _mono(audio)
    hop = max(1, int(0.020 * sample_rate))
    frames = max(1, data.size // hop)
    silent = np.zeros(frames, dtype=bool)
    threshold = 10.0 ** (threshold_db / 20.0)
    for index in range(frames):
        chunk = data[index * hop:(index + 1) * hop]
        silent[index] = float(np.sqrt(np.mean(chunk ** 2))) < threshold
    ratio = float(silent.mean()) if frames else 0.0
    # sessiz blokları say
    count = 0
    run = 0
    minimum = max(1, int(min_gap / 0.020))
    for flag in silent:
        if flag:
            run += 1
        else:
            if run >= minimum:
                count += 1
            run = 0
    if run >= minimum:
        count += 1
    return ratio, count


def quiet_ratio(audio: np.ndarray, sample_rate: int, *, below_db: float = -15.0) -> float:
    """Medyanın ``below_db`` altındaki karelerin oranı (müzikal nefes ölçümü).

    Drone sürekli olduğu için mutlak sessizlik ölçmek yanıltıcıdır; "nefes"
    medyana göre belirgin kısılmış bölgelerdir.
    """
    data = _mono(audio)
    hop = max(1, int(0.020 * sample_rate))
    frames = max(1, data.size // hop)
    levels = np.empty(frames)
    for index in range(frames):
        chunk = data[index * hop:(index + 1) * hop]
        levels[index] = float(np.sqrt(np.mean(chunk ** 2))) if chunk.size else 0.0
    levels_db = 20.0 * np.log10(np.maximum(levels, 1e-9))
    median = float(np.median(levels_db))
    return float((levels_db < median + below_db).mean())


__all__ = ["yin", "track_pitch", "distinct_pitches", "to_midi", "median_pitch",
           "pitch_range_semitones", "breaths", "quiet_ratio", "FRAME_SECONDS"]
