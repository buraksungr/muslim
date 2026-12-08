"""ITU-R BS.1770-4 uyumlu **entegre ses yüksekliği** (LUFS) ve tepe ölçümü.

Neden kendi uygulaması? Testlerde ve müzik üreticisinde ffmpeg çağırmadan,
hızlı ve deterministik ölçüm gerekiyor (``loudnorm`` yalnızca final karışımda
kullanılır). Bu modül K-ağırlıklı filtre + kapılı (gated) blok ortalamasını
uygular — ffmpeg/ebur128 ile ±0,3 LU içinde uyuşur.

Kullanım::

    from muslim_studio.core.loudness import integrated_lufs, true_peak_dbfs
    integrated_lufs(audio, 48000)       # ör. -20.1
    true_peak_dbfs(audio, 48000)        # ör. -3.4
"""
from __future__ import annotations

import math

import numpy as np

#: Mutlak kapı (LUFS) — bundan sessiz bloklar sayılmaz
ABSOLUTE_GATE = -70.0
#: Göreli kapı: ortalama − 10 LU altındaki bloklar sayılmaz
RELATIVE_GATE = -10.0
#: Blok süresi (sn) ve örtüşme (%75)
BLOCK_SECONDS = 0.400


def _biquad_response(freqs: np.ndarray, coeffs: tuple[float, float, float],
                     feedback: tuple[float, float, float]) -> np.ndarray:
    """Biquad'ın frekans yanıtı (|H|). ``freqs`` **normalize** (f/fs, 0..0.5)."""
    b0, b1, b2 = coeffs
    a0, a1, a2 = feedback
    z = np.exp(-2j * np.pi * freqs)
    numerator = b0 + b1 * z + b2 * z * z
    denominator = a0 + a1 * z + a2 * z * z
    return np.abs(numerator / denominator)


def _k_weighting_coeffs(sample_rate: int) -> tuple[tuple, tuple]:
    """BS.1770 K-ağırlık filtre katsayıları (48 kHz referans, yeniden ölçeklenir)."""
    # Yüksek raf: fc ≈ 1682 Hz, +4 dB
    f0 = 1681.9744509555319
    gain_db = 3.99984385397
    q = 0.7071752369554196
    k = math.tan(math.pi * f0 / sample_rate)
    vh = 10.0 ** (gain_db / 20.0)
    vb = vh ** 0.499666774155
    a0 = 1.0 + k / q + k * k
    shelf = ((vh + vb * k / q + k * k) / a0, 2.0 * (k * k - vh) / a0,
             (vh - vb * k / q + k * k) / a0,
             1.0, 2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0)
    # Yüksek geçiren: fc ≈ 38 Hz
    f1 = 38.13547087613982
    q1 = 0.5003270373238773
    k1 = math.tan(math.pi * f1 / sample_rate)
    a1_0 = 1.0 + k1 / q1 + k1 * k1
    highpass = (1.0, -2.0, 1.0,
                a1_0, 2.0 * (k1 * k1 - 1.0) / a1_0, (1.0 - k1 / q1 + k1 * k1) / a1_0)
    return shelf, highpass


def _highpass_coeffs(sample_rate: int) -> tuple[float, float, float, float, float, float]:
    """BS.1770 "RLB" yüksek geçiren — kapalı biçimde örnekleme hızından türetilir.

    Filtre 48 kHz için verilmiş katsayılarla aynıdır; başka hızlarda fc = 38,13 Hz
    ve Q = 0,5003 olacak şekilde yeniden hesaplanır (kaynaktaki "tan" biçimi
    48 kHz'e özgüdür, doğrudan ölçeklenince yanlış sonuç veriyordu).
    """
    f0 = 38.13547087613982
    q = 0.5003270373238773
    w0 = 2.0 * math.pi * f0 / sample_rate
    alpha = math.sin(w0) / (2.0 * q)
    cos_w0 = math.cos(w0)
    b0 = (1.0 + cos_w0) / 2.0
    b1 = -(1.0 + cos_w0)
    b2 = (1.0 + cos_w0) / 2.0
    a0 = 1.0 + alpha
    a1 = -2.0 * cos_w0
    a2 = 1.0 - alpha
    return b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0


def k_weighted(audio: np.ndarray, sample_rate: int) -> np.ndarray:
    """K-ağırlıklı sinyal (FFT ile; kanallar bağımsız)."""
    data = np.asarray(audio, dtype=np.float64)
    if data.ndim == 1:
        data = data[:, None]
    n = data.shape[0]
    if n < 8:
        return data.copy()
    squeezed = False
    if data.ndim > 2:                 # (n, 1) gibi fazla eksenleri at
        data = data.reshape(n, -1)
    del squeezed
    shelf = _k_weighting_coeffs(sample_rate)[0]
    hp = _highpass_coeffs(sample_rate)
    highpass = (hp[0], hp[1], hp[2], hp[3], hp[4], hp[5])
    freqs = np.fft.rfftfreq(n)          # normalize (0..0.5) — z = e^{-j2πf}
    response = (_biquad_response(freqs, shelf[:3], shelf[3:])
                * _biquad_response(freqs, highpass[:3], highpass[3:]))
    spectrum = np.fft.rfft(data, axis=0) * response.reshape(-1, *([1] * (data.ndim - 1)))
    return np.fft.irfft(spectrum, n=n, axis=0)


def integrated_lufs(audio: np.ndarray, sample_rate: int) -> float:
    """Entegre ses yüksekliği (LUFS). Sessiz/geçersiz girişte ``-inf``."""
    data = np.asarray(audio, dtype=np.float64)
    if data.size == 0:
        return -math.inf
    if data.ndim == 1:
        data = data[:, None]
    weighted = k_weighted(data, sample_rate)
    block = max(1, int(round(BLOCK_SECONDS * sample_rate)))
    step = max(1, block // 4)
    count = max(1, 1 + (weighted.shape[0] - block) // step) if weighted.shape[0] >= block else 1
    # Kanal ağırlıkları: L/R = 1.0 (merkez/LFE yok)
    powers = np.empty(count, dtype=np.float64)
    for index in range(count):
        start = index * step
        chunk = weighted[start:start + block]
        if chunk.size == 0:
            powers[index] = 0.0
            continue
        powers[index] = float(np.mean(np.sum(chunk ** 2, axis=1)))
    with np.errstate(divide="ignore"):
        loudness = -0.691 + 10.0 * np.log10(np.maximum(powers, 1e-20))
    above_absolute = loudness > ABSOLUTE_GATE
    if not np.any(above_absolute):
        return -math.inf
    relative = -0.691 + 10.0 * math.log10(float(np.mean(powers[above_absolute]))) + RELATIVE_GATE
    gated = above_absolute & (loudness > relative)
    if not np.any(gated):
        return -math.inf
    mean_power = float(np.mean(powers[gated]))
    return -0.691 + 10.0 * math.log10(max(mean_power, 1e-20))


def sample_peak_dbfs(audio: np.ndarray) -> float:
    peak = float(np.max(np.abs(np.asarray(audio, dtype=np.float64)))) if np.size(audio) else 0.0
    return 20.0 * math.log10(peak) if peak > 0 else -math.inf


def true_peak_dbfs(audio: np.ndarray, sample_rate: int, oversample: int = 4) -> float:
    """Gerçek tepe (dBTP) — 4× oversampling ile yaklaşıklanır.

    Örneklenmiş tepe ile gerçek tepe arasındaki fark (inter-sample peak) kulakla
    duyulan kırpılmayı belirler; ffmpeg ``loudnorm`` TP ölçümüyle uyumludur.
    """
    data = np.asarray(audio, dtype=np.float64)
    if data.size == 0:
        return -math.inf
    if data.ndim == 1:
        data = data[:, None]
    peak = float(np.max(np.abs(data)))
    for channel in range(data.shape[1]):
        signal = data[:, channel]
        if signal.size < 8:
            continue
        spectrum = np.fft.rfft(signal)
        upsampled = np.fft.irfft(spectrum, signal.size * oversample) * oversample
        peak = max(peak, float(np.max(np.abs(upsampled))))
    return 20.0 * math.log10(peak) if peak > 0 else -math.inf


def gain_to_reach(audio: np.ndarray, sample_rate: int, target_lufs: float) -> float:
    """Hedef LUFS'e ulaşmak için gereken **lineer** kazanç (1.0 = değişiklik yok)."""
    current = integrated_lufs(audio, sample_rate)
    if not math.isfinite(current):
        return 1.0
    return float(10.0 ** ((target_lufs - current) / 20.0))


def normalize_lufs(audio: np.ndarray, sample_rate: int, target_lufs: float = -20.0,
                   peak_ceiling_dbtp: float = -3.0) -> np.ndarray:
    """Sesi hedef LUFS'e çeker, gerçek tepeyi tavana sınırlar."""
    data = np.asarray(audio, dtype=np.float32).copy()
    gain = gain_to_reach(data, sample_rate, target_lufs)
    data = (data * gain).astype(np.float32)
    peak = true_peak_dbfs(data, sample_rate)
    ceiling = 10.0 ** (peak_ceiling_dbtp / 20.0)
    current_peak = 10.0 ** (peak / 20.0) if math.isfinite(peak) else 0.0
    if current_peak > ceiling:
        data = (data * (ceiling / current_peak)).astype(np.float32)
    return np.clip(data, -1.0, 1.0).astype(np.float32)


def silence_ratio(audio: np.ndarray, sample_rate: int, threshold_db: float = -40.0) -> float:
    """Sessiz kare oranı (0..1) — müzikte "nefes" payı ölçümü."""
    data = np.asarray(audio, dtype=np.float32)
    if data.ndim > 1:
        data = data.mean(axis=1)
    hop = max(1, int(sample_rate * 0.02))
    frames = max(1, data.size // hop)
    threshold = 10.0 ** (threshold_db / 20.0)
    silent = 0
    for index in range(frames):
        chunk = data[index * hop:(index + 1) * hop]
        if chunk.size == 0 or float(np.sqrt(np.mean(chunk ** 2))) < threshold:
            silent += 1
    return silent / float(frames)


def band_ratio(audio: np.ndarray, sample_rate: int, low: float, high: float,
               reference: tuple[float, float] = (0.0, 12000.0)) -> float:
    """Bir banttaki enerjinin referans banda oranı (spektral denge testleri)."""
    data = np.asarray(audio, dtype=np.float32)
    if data.ndim > 1:
        data = data.mean(axis=1)
    if data.size < 64:
        return 0.0
    windowed = data * np.hanning(data.size)
    spectrum = np.abs(np.fft.rfft(windowed))
    freqs = np.fft.rfftfreq(data.size, 1.0 / sample_rate)
    total = float(spectrum[(freqs >= reference[0]) & (freqs < reference[1])].sum()) or 1e-12
    part = float(spectrum[(freqs >= low) & (freqs < high)].sum())
    return part / total


__all__ = [
    "ABSOLUTE_GATE", "integrated_lufs", "sample_peak_dbfs", "true_peak_dbfs",
    "gain_to_reach", "normalize_lufs", "k_weighted", "silence_ratio", "band_ratio",
]
