"""Yerleşik (internetsiz) müzik üreticisi — NumPy ile sentez.

SADECE enstrümantal, tasavvufî ruhta: ney benzeri solo + drone + çok hafif
def/bendir + uzun yumuşak yankı. Tohumla (seed) **tekrarlanabilir**: aynı seed ve
ayarlar aynı dalga formunu üretir.

Katmanlar
---------
1. **Drone** — karar sesi + beşli; tanpura benzeri harmonik zengin pad, çok yavaş
   genlik (nefes) ve hafif detune.
2. **Ney** — sinüs + zayıf harmonikler + bant geçiren nefes gürültüsü, yavaş
   attack, 5–6 Hz doğal vibrato, uzun notalar ve cümle arası nefes boşlukları.
   Melodi makamın perdeleri üzerinde **kısıtlı rastgele yürüyüş** (küçük aralıklar).
3. **Def/bendir** — ~50–60 BPM, seyrek vuruşlar; filtrelenmiş gürültü + alçak
   rezonans. İsteğe bağlı kapatılabilir.
4. **Yankı** — Schroeder (comb + allpass) yankı, hafif stereo genişlik.

Çıktı: ``(n, 2)`` float32, tepe < -3 dBFS, NaN yok, klip yok, süre tam.
"""
from __future__ import annotations

import math

import numpy as np

from .music_model import Maqam, MusicSpec, base_frequency, maqam_of, mood_of

SAMPLE_RATE = 48000
#: Hedef ses düzeyi (yaklaşık -20 LUFS; tepe < -3 dBFS)
TARGET_RMS_DBFS = -20.0
PEAK_CEILING_DBFS = -3.0


# --------------------------------------------------------------------------- #
# Yardımcılar
# --------------------------------------------------------------------------- #
def _db_to_gain(db: float) -> float:
    return float(10.0 ** (db / 20.0))


def cents_to_ratio(cents: float) -> float:
    return float(2.0 ** (cents / 1200.0))


def _fade(x: np.ndarray, sr: int, fade_in: float, fade_out: float) -> np.ndarray:
    """Baş/son fade (klik olmaması için)."""
    n = x.shape[0]
    fi = min(int(sr * max(0.0, fade_in)), n // 2)
    fo = min(int(sr * max(0.0, fade_out)), n // 2)
    if fi > 0:
        x[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)[:, None]
    if fo > 0:
        x[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)[:, None]
    return x


def _soft_clip(x: np.ndarray) -> np.ndarray:
    return np.tanh(x).astype(np.float32)


def _highpass_fft(x: np.ndarray, sr: int, cutoff: float) -> np.ndarray:
    """Basit FFT yüksek geçiren (drone'un DC/rumble'ını temizler)."""
    n = x.shape[0]
    spectrum = np.fft.rfft(x, axis=0)
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    spectrum[freqs < cutoff] *= 0.0
    return np.fft.irfft(spectrum, n=n, axis=0).astype(np.float32)


def _bandpass_noise(rng: np.random.Generator, n: int, sr: int, low: float, high: float,
                    slope: float = 1.0) -> np.ndarray:
    """FFT ile bant geçiren gürültü (tek kanal)."""
    noise = rng.standard_normal(n).astype(np.float32)
    spectrum = np.fft.rfft(noise)
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    mask = np.zeros_like(freqs)
    band = (freqs >= low) & (freqs <= high)
    # yumuşak kenar: bandın içinde 1, dışında hızla 0
    mask[band] = 1.0
    edge = max(1.0, high - low)
    lower = (freqs < low) & (freqs > max(0.0, low - edge))
    upper = (freqs > high) & (freqs < high + edge)
    mask[lower] = ((freqs[lower] - (low - edge)) / edge) ** slope
    mask[upper] = (1.0 - (freqs[upper] - high) / edge) ** slope
    return np.fft.irfft(spectrum * mask, n=n).astype(np.float32)


def _note_freq(base_hz: float, cents: float, octave: int = 0) -> float:
    """Makam perdesi → Hz (cent tabanlı; 12-TET'e yuvarlanmaz)."""
    return float(base_hz * cents_to_ratio(cents + 1200.0 * octave))


# --------------------------------------------------------------------------- #
# 1) Drone
# --------------------------------------------------------------------------- #
#: Karışım kazançları (test ve dokümantasyon için tek kaynak)
DRONE_GAIN = 0.30
NEY_GAIN = 1.60
PERC_GAIN = 0.55


def _fifth_shift_curve(duration: float, n: int, sr: int,
                       rng: np.random.Generator) -> np.ndarray:
    """Drone'un beşliye kayıp geri döndüğü yumuşak (0..1) eğri.

    Klasik seyirde karar uzun süre sabit kalır, sonra beşliye (dominant) açılır
    ve karara döner. Uzun parçalarda bir kez, çok uzun parçalarda iki kez olur.
    """
    t = np.arange(n, dtype=np.float32) / sr
    curve = np.zeros(n, np.float32)
    if duration < 8.0:
        return curve
    count = 1 if duration < 32.0 else 2
    for step in range(count):
        centre = duration * (0.34 + 0.55 * (step + rng.uniform(0.0, 0.2)) / max(1, count))
        length = min(duration * 0.28, rng.uniform(4.0, 7.5))
        start = max(0.0, centre - length / 2.0)
        stop = min(duration, start + length)
        if stop - start < 2.0:
            continue
        # raised-cosine giriş/çıkış (tık yok, tempo değişimi duyulmaz)
        span = stop - start
        fade = span * 0.3
        window = np.ones(n, np.float32)
        window[t < start] = 0.0
        window[t > stop] = 0.0
        rising = (t >= start) & (t < start + fade)
        falling = (t > stop - fade) & (t <= stop)
        window[rising] = (0.5 - 0.5 * np.cos(np.pi * (t[rising] - start) / fade))
        window[falling] = (0.5 - 0.5 * np.cos(np.pi * (stop - t[falling]) / fade))
        curve = np.maximum(curve, window)
    return curve


def render_drone(spec: MusicSpec, duration: float, rng: np.random.Generator,
                 sr: int = SAMPLE_RATE) -> np.ndarray:
    """Karar + beşli; yavaş nefes alan, detune'lu harmonik pad (stereo).

    v1.1.0: pad ara sıra **beşliye kayar** (karar → dominant → karar): tek düze
    bir org noktası değil, seyir duygusu veren bir yatak.
    """
    n = int(round(duration * sr))
    t = np.arange(n, dtype=np.float32) / sr
    base = base_frequency(spec)
    maqam = maqam_of(spec)
    mood = mood_of(spec)

    # Karar + beşli (701.9 cent = tam beşli) + oktav
    # (frekans, kazanç, karar ailesi mi?)
    voices = [
        (base, 1.00, True),
        (base * cents_to_ratio(701.9), 0.55, False),
        (base * 2.0, 0.30, True),
        (base * cents_to_ratio(maqam.cents[1]), 0.18, True),  # 2. perde (renk)
    ]
    shift = _fifth_shift_curve(duration, n, sr, rng)
    out = np.zeros((n, 2), np.float32)
    for freq, gain, is_root in voices:
        # Kayma sırasında karar ailesi geri çekilir, beşli öne çıkar
        if is_root:
            weight = (1.0 - 0.72 * shift)
        else:
            weight = (1.0 + 1.30 * shift)
        for channel in (0, 1):
            # hafif detune (kanal başına farklı, çok küçük): genişlik ve canlılık
            detune = 1.0 + (channel * 2 - 1) * rng.uniform(0.0006, 0.0018)
            phase_offset = rng.uniform(0.0, 2 * math.pi)
            block = np.zeros(n, np.float32)
            # harmonik zenginlik: 1,2,3,4,5 (azalan genlik, yumuşak)
            for h, hg in ((1, 1.0), (2, 0.28), (3, 0.14), (4, 0.07), (5, 0.035)):
                w = 2 * math.pi * freq * h * detune
                block += (hg * np.sin(w * t + phase_offset * h)).astype(np.float32)
            out[:, channel] += (gain * weight * block).astype(np.float32)

    # Çok yavaş genlik (nefes): 0.06–0.11 Hz, iki farklı hız → çırpınma
    breath1 = 0.82 + 0.18 * np.sin(2 * math.pi * rng.uniform(0.055, 0.085) * t
                                   + rng.uniform(0, 2 * math.pi))
    breath2 = 0.90 + 0.10 * np.sin(2 * math.pi * rng.uniform(0.017, 0.031) * t
                                   + rng.uniform(0, 2 * math.pi))
    env = (breath1 * breath2).astype(np.float32)
    out *= env[:, None]
    # hafif parlaklık: duyguya göre yüksek harmonikleri kıs
    if mood["brightness"] < 0.4:
        out = _lowpass_fft(out, sr, 1800.0)
    out = _highpass_fft(out, sr, 45.0)
    peak = float(np.max(np.abs(out))) or 1.0
    return (0.42 * out / peak).astype(np.float32)


def _lowpass_fft(x: np.ndarray, sr: int, cutoff: float) -> np.ndarray:
    n = x.shape[0]
    spectrum = np.fft.rfft(x, axis=0)
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    # yumuşak iniş (butterworth benzeri eğim)
    gain = 1.0 / np.sqrt(1.0 + (freqs / max(1.0, cutoff)) ** 4)
    return np.fft.irfft(spectrum * gain[:, None], n=n, axis=0).astype(np.float32)


# --------------------------------------------------------------------------- #
# 2) Ney
# --------------------------------------------------------------------------- #
def _phrase_plan(rng: np.random.Generator, duration: float, mood: dict) -> list[tuple[float, float]]:
    """(başlangıç, uzunluk) cümle listesi üretir — aralarda nefes boşluğu."""
    tempo_scale = 60.0 / max(40.0, mood["bpm"])
    phrases: list[tuple[float, float]] = []
    t = rng.uniform(1.5, 3.0)
    while t < duration - 1.0:
        length = rng.uniform(4.0, 7.5) * tempo_scale
        length = min(length, duration - t - 0.4)
        if length < 1.5:
            break
        phrases.append((t, length))
        gap = rng.uniform(1.2, 2.8) * tempo_scale
        t += length + gap
    return phrases


def _melody_notes(rng: np.random.Generator, maqam: Maqam, length: float,
                  mood: dict) -> list[tuple[float, float, int]]:
    """Bir cümle için (offset, süre, perde_indeksi+oktav) listesi.

    Kısıtlı rastgele yürüyüş: küçük aralıklar, seyir yönü makama uygun
    (Hicaz'da yükselip karara iniş), cümle sonunda asma kalış.
    """
    notes: list[tuple[float, float, int]] = []
    count = max(2, int(round(len(maqam.cents) - 1) * mood["density"] * 1.6))
    # Başlangıç perdesi: makamın orta-üst bölgesi
    index = rng.choice([3, 4, 5])
    octave = mood["octave"]
    step_choices = [-2, -1, -1, 1, 1, 2] if not maqam.descends else [-2, -1, -1, 0, 1]
    remaining = length
    for i in range(count):
        if remaining <= 0.25:
            break
        dur = min(remaining, float(rng.uniform(0.75, 1.9)))
        # Cümle sonuna doğru karara iniş / asma kalış
        if i >= count - 1 or remaining - dur < 0.6:
            target = int(rng.choice(maqam.cadence)) if maqam.cadence else 0
            index, octave = target, (mood["octave"] if target > 0 else mood["octave"])
            dur = min(remaining, float(rng.uniform(1.2, 2.4)))
        notes.append((length - remaining, dur, index + 8 * (octave + 0)))
        remaining -= dur + float(rng.uniform(0.02, 0.18))   # nefes/artikülasyon
        if i < count - 2:
            index += int(rng.choice(step_choices))
            while index < 0:
                index += 7
                octave -= 1
            while index > 6:
                index -= 7
                octave += 1
    return notes


def render_ney(spec: MusicSpec, duration: float, rng: np.random.Generator,
               sr: int = SAMPLE_RATE) -> np.ndarray:
    """Ney benzeri solo: sinüs + zayıf harmonikler + nefes gürültüsü."""
    n = int(round(duration * sr))
    t = np.arange(n, dtype=np.float32) / sr
    base = base_frequency(spec)
    maqam = maqam_of(spec)
    mood = mood_of(spec)
    out = np.zeros(n, np.float32)
    breath_total = np.zeros(n, np.float32)

    for start, length in _phrase_plan(rng, duration, mood):
        notes = _melody_notes(rng, maqam, length, mood)
        for offset, note_len, pitch in notes:
            begin = start + offset
            if begin + note_len > duration:
                note_len = max(0.05, duration - begin)
            i0 = int(begin * sr)
            i1 = min(n, int((begin + note_len) * sr))
            if i1 - i0 < 64:
                continue
            idx = pitch % 7
            octave = pitch // 7
            freq = _note_freq(base, maqam.cents[idx], octave - 1)
            local_t = t[i0:i1] - begin
            # yavaş attack, yumuşak release
            attack = min(0.55, note_len * 0.42)
            release = min(0.45, note_len * 0.45)
            env = np.ones(i1 - i0, np.float32)
            na = max(1, int(attack * sr))
            nr = max(1, int(release * sr))
            env[:na] = np.linspace(0.0, 1.0, na) ** 0.7
            env[-nr:] *= np.linspace(1.0, 0.0, nr) ** 0.9
            # Uzun (kalış) notalar hafif pes/çalgısal sapma: ney'de doğal
            if note_len >= 1.4:
                freq *= 1.0 + rng.uniform(-0.004, 0.004)
            # doğal vibrato: 5–6 Hz, süreyle artan derinlik (ney'de tipik)
            vib_rate = rng.uniform(5.0, 6.2)
            vib_depth = np.linspace(3.0, 11.0, i1 - i0)       # cent
            vib = np.sin(2 * math.pi * vib_rate * local_t)
            # frekans modülasyonu: faz integrali
            cents = vib_depth * vib
            phase = 2 * math.pi * freq * local_t + np.cumsum(
                2 * math.pi * freq * (np.exp(cents * math.log(2) / 1200.0) - 1.0) / sr)
            tone = (np.sin(phase) + 0.20 * np.sin(2 * phase) + 0.08 * np.sin(3 * phase)
                    + 0.03 * np.sin(4 * phase)).astype(np.float32)
            # ney'in hafif "üfleme" gürültüsü (nota boyunca, attack'ta daha çok)
            breath = _bandpass_noise(rng, i1 - i0, sr, freq * 1.6, freq * 4.2)
            breath_env = env * (0.05 + 0.10 * np.exp(-local_t / 0.5))
            out[i0:i1] += tone * env * rng.uniform(0.16, 0.24)
            breath_total[i0:i1] += breath * breath_env.astype(np.float32) * 0.5

    # Solo kanalı hafifçe sağa, nefes sola (genişlik)
    stereo = np.stack([out * 0.85 + breath_total, out + breath_total * 0.7], axis=1)
    return stereo.astype(np.float32)


# --------------------------------------------------------------------------- #
# 3) Def / bendir
# --------------------------------------------------------------------------- #
def render_percussion(spec: MusicSpec, duration: float, rng: np.random.Generator,
                      sr: int = SAMPLE_RATE) -> np.ndarray:
    """Seyrek, yumuşak def/bendir vuruşları (stereo)."""
    n = int(round(duration * sr))
    out = np.zeros((n, 2), np.float32)
    if not spec.percussion:
        return out
    bpm = mood_of(spec)["bpm"]
    beat = 60.0 / max(40.0, bpm)
    # ~2 vuruşta bir, hafif zamanlama insaniliği
    time = rng.uniform(1.0, 2.0)
    while time < duration - 0.6:
        i0 = int(time * sr)
        length = int(0.42 * sr)
        i1 = min(n, i0 + length)
        if i1 - i0 > 256:
            local = np.arange(i1 - i0, dtype=np.float32) / sr
            # alçak rezonanslı gövde + filtrelenmiş gürültü (deri sesi)
            body = np.sin(2 * math.pi * rng.uniform(58.0, 74.0) * local) * np.exp(-local / 0.13)
            skin = _bandpass_noise(rng, i1 - i0, sr, 180.0, 900.0) * np.exp(-local / 0.035)
            hit = (0.55 * body + 0.45 * skin).astype(np.float32)
            hit *= min(1.0, (i1 - i0) / 512.0)
            pan = rng.uniform(0.35, 0.65)
            out[i0:i1, 0] += hit * math.sqrt(1.0 - pan) * rng.uniform(0.05, 0.10)
            out[i0:i1, 1] += hit * math.sqrt(pan) * rng.uniform(0.05, 0.10)
        time += beat * float(rng.choice([1.0, 1.0, 2.0, 2.0, 3.0])) + rng.uniform(-0.03, 0.03)
    return out


# --------------------------------------------------------------------------- #
# 4) Reverb (Schroeder)
# --------------------------------------------------------------------------- #
def _fft_convolve(x: np.ndarray, ir: np.ndarray) -> np.ndarray:
    """FFT ile hızlı evrişim (scipy gerekmez). Çıktı ilk kanal uzunluğunda."""
    n, ch = x.shape
    m = ir.shape[0]
    size = 1 << int(math.ceil(math.log2(n + m - 1)))
    out = np.zeros((n, ch), np.float32)
    xf = np.fft.rfft(x, size, axis=0)
    irf = np.fft.rfft(ir, size, axis=0)
    if irf.shape[1] != ch:                       # mono IR → her kanala uygula
        irf = np.repeat(irf, ch, axis=1)
    out = np.fft.irfft(xf * irf, size, axis=0)[:n]
    return out.astype(np.float32)


def _synthetic_ir(sr: int, seed: int = 7, length: float = 1.9, decay: float = 0.85,
                  predelay: float = 0.022) -> np.ndarray:
    """Sentetik impuls cevabı: uzun yumuşak salon/hamam yankısı.

    Erken yansımalar + iki bantlı (parlak hızlı, koyu yavaş sönen) üstel kuyruk.
    """
    rng = np.random.default_rng(seed)
    n = int(sr * length)
    t = np.arange(n, dtype=np.float32) / sr
    tail = np.exp(-t / max(0.05, decay)).astype(np.float32)
    # koyu kısım daha uzun sürer (yüksek frekanslar daha çabuk söner)
    bright = _bandpass_noise(rng, n, sr, 900.0, 9000.0)
    dark = _bandpass_noise(rng, n, sr, 120.0, 1200.0)
    ir = np.zeros((n, 2), np.float32)
    for ch in range(2):
        noise_b = bright if ch == 0 else np.roll(bright, 137)
        noise_d = dark if ch == 0 else np.roll(dark, 271)
        fused = (0.55 * noise_b * np.exp(-t / 0.32)
                 + 0.85 * noise_d * tail
                 + 0.25 * noise_b * tail)
        # erken yansımalar (yumuşak, seyrek)
        for _ in range(7):
            pos = int(rng.uniform(0.008, 0.11) * sr)
            if pos < n:
                fused[pos] += rng.uniform(0.25, 0.6) * (1.0 if rng.random() < 0.5 else -1.0)
        ir[:, ch] = _lowpass_fft_signal(fused, sr, 6500.0)
    # pre-delay
    pad = int(predelay * sr)
    ir = np.pad(ir, ((pad, 0), (0, 0)))[:n]
    energy = float(np.sqrt(np.mean(np.square(ir)))) or 1.0
    return (ir / energy * 0.06).astype(np.float32).copy(order="C")


def _lowpass_fft_signal(x: np.ndarray, sr: int, cutoff: float) -> np.ndarray:
    """Tek kanal yumuşak alçak geçiren."""
    n = x.shape[0]
    spectrum = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    gain = 1.0 / np.sqrt(1.0 + (freqs / max(1.0, cutoff)) ** 4)
    return np.fft.irfft(spectrum * gain, n=n).astype(np.float32)


def apply_reverb(x: np.ndarray, sr: int = SAMPLE_RATE, *, mix: float = 0.34,
                 decay: float = 0.95, seed: int = 7) -> np.ndarray:
    """Uzun, yumuşak salon/hamam yankısı (sentetik impuls cevabı ile)."""
    if x.shape[0] < sr // 4:
        return x
    ir = _synthetic_ir(sr, seed=seed, decay=decay)
    wet = _fft_convolve(x, ir)
    # stereo genişlik: kanalları hafifçe çapraz besle
    wet = np.stack([wet[:, 0] + 0.15 * wet[:, 1], wet[:, 1] + 0.15 * wet[:, 0]], axis=1)
    return (x * (1.0 - mix) + wet * mix).astype(np.float32)


# --------------------------------------------------------------------------- #
# Normalizasyon + ana giriş
# --------------------------------------------------------------------------- #
def normalize(audio: np.ndarray, *, target_rms_db: float = TARGET_RMS_DBFS,
              peak_ceiling_db: float = PEAK_CEILING_DBFS) -> np.ndarray:
    """RMS'i hedefe çeker, tepeyi tavana sınırlar. Klip/NaN yok."""
    data = np.nan_to_num(np.asarray(audio, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    if data.ndim == 1:
        data = np.stack([data, data], axis=1)
    if data.size == 0:
        return data.astype(np.float32)
    rms = float(np.sqrt(np.mean(np.square(data, dtype=np.float64))))
    if rms > 1e-9:
        data *= _db_to_gain(target_rms_db) / rms
    peak = float(np.max(np.abs(data)))
    ceiling = _db_to_gain(peak_ceiling_db)
    if peak > ceiling:
        data *= ceiling / peak
    return np.clip(data, -1.0, 1.0).astype(np.float32)


def generate_music(spec: MusicSpec, duration_sec: float, seed: int | None = None,
                   maqam: str | None = None, sr: int = SAMPLE_RATE) -> tuple[np.ndarray, int]:
    """Yerleşik üreticinin ortak arayüzü: (stereo float32, örnekleme hızı).

    Aynı ``(spec, duration, seed)`` her zaman **aynı** dalga formunu üretir.
    """
    duration = float(duration_sec)
    if duration <= 0:
        raise ValueError("Süre 0'dan büyük olmalı")
    if maqam:
        spec = MusicSpec(**{**spec.__dict__, "maqam": maqam})
    if seed is not None:
        spec = MusicSpec(**{**spec.__dict__, "seed": int(seed)})
    spec.validate()
    n = int(round(duration * sr))
    # Tohum: aynı seed → aynı çıktı (NumPy Generator deterministik)
    rng_master = np.random.default_rng(spec.seed)
    seeds = rng_master.integers(0, 2 ** 32 - 1, size=4)

    drone = render_drone(spec, duration, np.random.default_rng(int(seeds[0])), sr)
    ney = render_ney(spec, duration, np.random.default_rng(int(seeds[1])), sr)
    perc = render_percussion(spec, duration, np.random.default_rng(int(seeds[2])), sr)

    # Seviye dengesi (v1.1.0 hedefi: ney ≈ -14 dB, drone ≈ -22 dB).
    # Drone kesintisiz, ney ise nefeslerle kesildiği için **tüm parça** RMS'i
    # tek başına yanıltıcı; cümle (aktif) pencerelerinde ölçüm:
    #   DRONE_GAIN*drone + NEY_GAIN*ney + PERC_GAIN*perc → ney drone'un
    #   ~12 dB üstünde, tüm-parça RMS farkı ~9 dB — solo önde, drone yatak.
    mix = DRONE_GAIN * drone + NEY_GAIN * ney + PERC_GAIN * perc
    mix = apply_reverb(mix, sr, mix=0.32)
    mix = _highpass_fft(mix, sr, 38.0)
    mix = normalize(mix)
    mix = _fade(mix, sr, 0.35, 0.6)
    # Süre tam: yuvarlama farkını kırp
    if mix.shape[0] > n:
        mix = mix[:n]
    elif mix.shape[0] < n:
        mix = np.pad(mix, ((0, n - mix.shape[0]), (0, 0)))
    return np.ascontiguousarray(mix, dtype=np.float32), sr
