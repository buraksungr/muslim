"""Anlatım efektleri: sentetik oda yankısı (FFT convolution + gecikme) ve ducking.

Kullanıcı isteği (v1.2.0):

* **Yankı** kaydırıcısı %0–100 (varsayılan %35).
  - Sentetik oda impuls cevabı (RT60 ≈ 1,8–2,5 sn, yüksek frekanslar sönümlü).
  - FFT ile evrişim + hafif geri beslemeli gecikme (~220 ms, 2–3 tekrar,
    alçak geçiren). Islak/kuru oranı kaydırıcıdan.
  - Kuyruk videonun sonundan **önce** biter (fade-out).
  - Yalnızca anlatıma uygulanır (müziğe değil) → önizleme = render.
* **Ducking**: anlatım varken müzik −7 dB, 300 ms attack, 800 ms release.
"""
from __future__ import annotations

import math

import numpy as np

#: Varsayılan oda parametreleri
ROOM_RT60 = 2.1          # saniye (1.8–2.5 aralığı)
ROOM_PREDELAY = 0.024    # saniye
DELAY_MS = 220.0         # geri beslemeli gecikme
DELAY_REPEATS = 3        # 2–3 tekrar
DELAY_FEEDBACK = 0.42
DELAY_LOWPASS_HZ = 3400.0
TAIL_GUARD = 0.35        # kuyruğun video sonundan önce bitmesi için pay (sn)


# --------------------------------------------------------------------------- #
# Yardımcılar
# --------------------------------------------------------------------------- #
def _next_pow2(value: int) -> int:
    return 1 << max(1, int(math.ceil(math.log2(max(2, value)))))


def fft_convolve(x: np.ndarray, ir: np.ndarray) -> np.ndarray:
    """FFT ile evrişim; çıktı ``x`` uzunluğunda (kuyruk kırpılır)."""
    x = np.asarray(x, dtype=np.float32)
    ir = np.asarray(ir, dtype=np.float32)
    if x.size == 0 or ir.size == 0:
        return np.zeros_like(x)
    n = x.size
    size = _next_pow2(n + ir.size - 1)
    spectrum = np.fft.rfft(x, size) * np.fft.rfft(ir, size)
    out = np.fft.irfft(spectrum, size)[:n]
    return out.astype(np.float32)


def synthetic_room_ir(sample_rate: int = 48000, *, rt60: float = ROOM_RT60,
                      predelay: float = ROOM_PREDELAY, seed: int = 11,
                      channels: int = 2) -> np.ndarray:
    """Sentetik oda impuls cevabı → ``(n, channels)`` float32, birim enerji.

    RT60 tanımı: genlik ``exp(-6.9078 * t / rt60)`` (60 dB düşüş). Yüksek
    frekanslar daha hızlı söner (HF damped) — hamam/taş salon hissi.
    """
    rng = np.random.default_rng(seed)
    length = max(0.2, float(rt60) * 1.02)
    n = max(64, int(sample_rate * length))
    t = np.arange(n, dtype=np.float32) / sample_rate
    decay = np.exp(-6.9078 * t / max(0.2, rt60)).astype(np.float32)

    # Erken yansımalar (seyrek, yumuşak)
    early = np.zeros(n, np.float32)
    for _ in range(9):
        pos = int(rng.uniform(0.006, 0.09) * sample_rate)
        if 0 <= pos < n:
            early[pos] += rng.uniform(0.25, 0.7) * (1.0 if rng.random() < 0.5 else -1.0)

    # Gövde: gürültü × üstel sönüm; iki bant (parlak hızlı, koyu yavaş)
    def band(low: float, high: float, slope: float) -> np.ndarray:
        noise = rng.standard_normal(n).astype(np.float32)
        spectrum = np.fft.rfft(noise)
        freqs = np.fft.rfftfreq(n, 1.0 / sample_rate)
        mask = np.zeros_like(freqs)
        inside = (freqs >= low) & (freqs <= high)
        mask[inside] = 1.0
        edge = max(1.0, high - low)
        lower = (freqs < low) & (freqs > max(0.0, low - edge))
        upper = (freqs > high) & (freqs < high + edge)
        mask[lower] = ((freqs[lower] - (low - edge)) / edge) ** slope
        mask[upper] = (1.0 - (freqs[upper] - high) / edge) ** slope
        return np.fft.irfft(spectrum * mask, n=n).astype(np.float32)

    body_dark = band(90.0, 1200.0, 1.0)
    body_mid = band(700.0, 4200.0, 1.0)
    body_hi = band(3000.0, 9000.0, 1.0)

    ir = np.zeros((n, max(1, channels)), np.float32)
    for ch in range(ir.shape[1]):
        shift = 0 if ch == 0 else 173          # kanallar arası dekorrelasyon
        dark = np.roll(body_dark, shift)
        mid = np.roll(body_mid, shift * 2)
        hi = np.roll(body_hi, shift * 3)
        fused = (0.85 * dark * np.exp(-4.2 * t / max(0.2, rt60))
                 + 0.40 * mid * np.exp(-6.0 * t / max(0.2, rt60))
                 + 0.12 * hi * np.exp(-11.0 * t / max(0.2, rt60))
                 + early * decay)
        # DC/rumble temizliği
        fused = _highpass(fused, sample_rate, 160.0)
        ir[:, ch] = fused
    # pre-delay
    pad = int(predelay * sample_rate)
    if pad > 0:
        ir = np.pad(ir, ((pad, 0), (0, 0)))[:n]
    energy = float(np.sqrt(np.mean(np.square(ir)))) or 1.0
    return (ir / energy).astype(np.float32)


def _highpass(x: np.ndarray, sample_rate: int, cutoff: float) -> np.ndarray:
    n = x.size
    if n < 8:
        return x
    spectrum = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(n, 1.0 / sample_rate)
    gain = 1.0 / np.sqrt(1.0 + (cutoff / np.maximum(freqs, 1e-3)) ** 4)
    return np.fft.irfft(spectrum * gain, n=n).astype(np.float32)


def _lowpass(x: np.ndarray, sample_rate: int, cutoff: float) -> np.ndarray:
    n = x.size
    if n < 8:
        return x
    spectrum = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(n, 1.0 / sample_rate)
    gain = 1.0 / np.sqrt(1.0 + (freqs / max(1.0, cutoff)) ** 4)
    return np.fft.irfft(spectrum * gain, n=n).astype(np.float32)


# --------------------------------------------------------------------------- #
# Yankı
# --------------------------------------------------------------------------- #
def feedback_delay(x: np.ndarray, sample_rate: int, *, ms: float = DELAY_MS,
                   repeats: int = DELAY_REPEATS, feedback: float = DELAY_FEEDBACK,
                   lowpass_hz: float = DELAY_LOWPASS_HZ) -> np.ndarray:
    """Geri beslemeli, alçak geçiren gecikme (2–3 duyulabilir tekrar)."""
    x = np.asarray(x, dtype=np.float32)
    n = x.size
    if n == 0:
        return x
    delay = max(1, int(sample_rate * ms / 1000.0))
    out = x.copy()
    tap_edge = 0.004          # 4 ms kenar yumuşatma (tık yok)
    edge = max(1, int(sample_rate * tap_edge))
    repeats = max(0, min(4, int(repeats)))
    for index in range(repeats):
        offset = delay * (index + 1)
        if offset >= n:
            break
        gain = float(feedback) ** (index + 1)
        tap = np.zeros(n, np.float32)
        tap[offset:] = x[: n - offset] * gain
        # kenarı yumuşat
        if edge > 1:
            tap[offset:offset + edge] *= np.linspace(0.0, 1.0, edge, dtype=np.float32)
        tap = _lowpass(tap, sample_rate, lowpass_hz)
        out = out + tap
    return out.astype(np.float32)


def apply_echo(x: np.ndarray, sample_rate: int, *, amount: float = 0.35,
               rt60: float = ROOM_RT60, repeats: int = DELAY_REPEATS,
               seed: int = 11) -> np.ndarray:
    """Islak/kuru karışım: ``amount`` 0 → kuru, 1 → tamamen ıslak.

    Konvolüsyon yankısı + gecikme; ikisi de ıslak sinyale girer, kuru sinyal
    korunur → ``out = (1-a)*dry + a*wet``.
    """
    x = np.asarray(x, dtype=np.float32)
    if x.ndim > 1:
        x = x.mean(axis=1)
    amount = float(max(0.0, min(1.0, amount)))
    if x.size < sample_rate // 20 or amount <= 0.001:
        return x.copy()
    ir = synthetic_room_ir(sample_rate, rt60=rt60, seed=seed)
    wet = np.zeros(x.size, np.float32)
    for ch in range(ir.shape[1]):
        wet += fft_convolve(x, ir[:, ch])
    wet /= float(ir.shape[1])
    wet += feedback_delay(x, sample_rate, repeats=repeats) * 0.35
    # Islak sinyali kuru ile aynı RMS'e getir (oran gerçekten "miktar" olsun)
    dry_rms = float(np.sqrt(np.mean(np.square(x)))) or 1e-9
    wet_rms = float(np.sqrt(np.mean(np.square(wet)))) or 1e-9
    wet *= dry_rms / wet_rms
    return ((1.0 - amount) * x + amount * wet).astype(np.float32)


def apply_echo_tail(x: np.ndarray, sample_rate: int, *, fade_out: float = 1.2,
                    tail_guard: float = TAIL_GUARD) -> np.ndarray:
    """Kuyruğu videonun sonundan önce bitirir (yumuşak fade-out)."""
    x = np.array(x, dtype=np.float32, copy=True)
    n = x.size
    guard = int(sample_rate * max(0.05, tail_guard))
    fade = int(sample_rate * max(0.1, fade_out))
    end = max(1, n - guard)
    start = max(0, end - fade)
    if start < end:
        x[start:end] *= np.linspace(1.0, 0.0, end - start, dtype=np.float32)
    x[end:] = 0.0
    return x


# --------------------------------------------------------------------------- #
# Ducking (müzik seviyesi)
# --------------------------------------------------------------------------- #
def voice_envelope(narration: np.ndarray, sample_rate: int, *, frame_ms: float = 20.0,
                   threshold_db: float = -42.0) -> np.ndarray:
    """Anlatımın "konuşma var mı" zarfı (0/1, kare çözünürlüğünde)."""
    hop = max(1, int(sample_rate * frame_ms / 1000.0))
    data = np.asarray(narration, dtype=np.float32)
    if data.ndim > 1:
        data = data.mean(axis=1)
    frames = max(1, int(math.ceil(data.size / hop)))
    active = np.zeros(frames, np.float32)
    threshold = 10.0 ** (threshold_db / 20.0)
    for index in range(frames):
        chunk = data[index * hop:(index + 1) * hop]
        if chunk.size and float(np.sqrt(np.mean(np.square(chunk)))) > threshold:
            active[index] = 1.0
    return active


def duck_curve(narration: np.ndarray | None, sample_rate: int, total_samples: int, *,
               duck_db: float = -7.0, attack: float = 0.3, release: float = 0.8,
               lead_in: float = 1.5) -> np.ndarray:
    """Müzik için zamanla değişen kazanç eğrisi (0..1).

    Anlatım yoksa tümüyle 1.0 (ducking yok). Anlatım varsa 300 ms attack ile
    ``duck_db`` seviyesine iner, 800 ms release ile geri çıkar.
    """
    total = max(1, int(total_samples))
    curve = np.ones(total, np.float32)
    if narration is None or duck_db >= -0.01:
        return curve
    hop = max(1, int(sample_rate * 0.01))
    env = voice_envelope(narration, sample_rate, frame_ms=10.0)
    # zarfı örnek çözünürlüğüne yay
    frames = env.size
    frame_index = np.minimum(frames - 1, (np.arange(total) * frames // total).astype(np.int32))
    gate = env[frame_index]
    # attack/release tek kutuplu yumuşatma
    target = 1.0 - (1.0 - 10.0 ** (duck_db / 20.0)) * gate
    a_att = math.exp(-1.0 / max(1e-3, attack) / sample_rate)
    a_rel = math.exp(-1.0 / max(1e-3, release) / sample_rate)
    smooth = np.empty(total, np.float32)
    prev = float(target[0])
    for i in range(total):
        coeff = a_att if target[i] < prev else a_rel
        prev = coeff * prev + (1.0 - coeff) * float(target[i])
        smooth[i] = prev
    curve = np.clip(smooth, 10.0 ** (duck_db / 20.0), 1.0)
    del hop
    return curve


def apply_ducking(music: np.ndarray, curve: np.ndarray) -> np.ndarray:
    """Kazanç eğrisini müziğe uygular (kanal sayısı korunur)."""
    data = np.asarray(music, dtype=np.float32)
    if data.ndim == 1:
        return (data * curve.astype(np.float32)).astype(np.float32)
    return (data * curve.astype(np.float32)[:, None]).astype(np.float32)


def place_narration(narration: np.ndarray, sample_rate: int, *, lead_in: float,
                    total_seconds: float) -> np.ndarray:
    """Anlatımı giriş payı kadar geciktirip toplam süreye yerleştirir."""
    data = np.asarray(narration, dtype=np.float32)
    if data.ndim > 1:
        data = data.mean(axis=1)
    total = int(round(max(0.1, total_seconds) * sample_rate))
    out = np.zeros(total, np.float32)
    offset = int(round(max(0.0, lead_in) * sample_rate))
    end = min(total, offset + data.size)
    if end > offset:
        out[offset:end] = data[: end - offset]
    return out


__all__ = [
    "ROOM_RT60", "DELAY_MS", "DELAY_REPEATS", "TAIL_GUARD",
    "fft_convolve", "synthetic_room_ir", "feedback_delay", "apply_echo",
    "apply_echo_tail", "voice_envelope", "duck_curve", "apply_ducking",
    "place_narration",
]
