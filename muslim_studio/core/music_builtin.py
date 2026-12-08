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
#: Hedef ses düzeyi (tek başına müzik ≈ -20 LUFS; tepe ≤ -3 dBFS)
TARGET_LUFS = -20.0
TARGET_RMS_DBFS = -20.0          # kaba ön ayar (RMS)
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
    # v1.2.0: 55 Hz altı bas **yok**; drone 90–300 Hz bandında kalır.
    out = _highpass_fft(out, sr, 68.0)
    out = _lowpass_fft(out, sr, 420.0)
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
    # v1.2.0: başta "ölü sessizlik" olmasın — ilk cümle ~0,4–1,0 sn'de başlar
    # (1 sn fade-in ile birlikte müzik hemen duyulur).
    t = rng.uniform(0.35, 1.0)
    while t < duration - 1.0:
        # v1.2.0: daha uzun cümleler (5–7 sn) + daha uzun nefes (2,2–3,6 sn)
        length = rng.uniform(4.8, 7.2) * tempo_scale
        length = min(length, duration - t - 0.4)
        if length < 1.5:
            break
        phrases.append((t, length))
        gap = rng.uniform(2.2, 3.6) * tempo_scale
        t += length + gap
    return phrases


def _melody_notes(rng: np.random.Generator, maqam: Maqam, length: float,
                  mood: dict) -> list[tuple[float, float, int]]:
    """Bir cümle için (offset, süre, perde_indeksi + 7*oktav) listesi.

    **v1.2.0 — "tek nota" hatasının kökü:** eski sürüm ``index`` değişkenini
    cümle içinde güncelliyordu ama ``pitch`` her adımda aynı ``index``'ten
    türetildiği için yürüyüş çoğu zaman tek perdeye kilitleniyordu; cümle
    sonunda ``cadence`` seçimi de aynı perdeye düşünce parça tek notaya
    yapışıyordu. Yeni üretici:

    * **Cümle = 4–7 nota** (duygu yoğunluğuna göre).
    * **Seyir yönü**: makam ``descends`` ise yüksekten karara iniş (asma kalış
      ile), değilse karardan yukarı çıkış. Her cümle en az 3 farklı perde
      kullanır (garanti).
    * **Aralık dağılımı**: ağırlıklı küçük aralıklar (0/±1/±2 derece), ara sıra
      ±3-4 (uzun cümlelerde) — rastgele yürüyüş yerine yön eğilimli.
    * **Karara dönüş**: son nota her zaman makamın cadence perdelerinden biri;
      cümle uzunsa son 2 nota karara yaklaşır.
    * **Nefes**: notalar arasında 0,02–0,18 sn artikülasyon; cümleler arasında
      1,2–2,8 sn boşluk (``_phrase_plan``).
    """
    notes: list[tuple[float, float, int]] = []
    density = float(mood.get("density", 0.45))
    # v1.2.0: cümleler 5–8 nota (4–7 yerine); vibrato ve perde çeşitliliği artar
    count = int(max(5, min(8, round(5 + density * 3.0 + rng.uniform(-0.6, 0.6)))))
    # Ney, drone kararının **bir oktav üstünde** (yaklaşık 293–590 Hz) gezer:
    # ney'in tiz/orta kaydı; 55 Hz altı bas üretilmez.
    base_octave = int(mood.get("octave", 0)) + 1

    scale = list(maqam.cents)
    highest = len(scale) - 1                       # 7 (oktav)

    # --- seyir planı -----------------------------------------------------
    if maqam.descends:
        # yüksekten karara iniş: 5–7 arası başlangıç, karar 0 hedef
        start_index = int(rng.integers(4, highest + 1))
        target_index = int(rng.choice(maqam.cadence)) if maqam.cadence else 0
        ascend_first = rng.random() < 0.35          # bazen önce bir tırmanış
    else:
        start_index = int(rng.integers(0, 3))
        target_index = int(rng.choice(maqam.cadence)) if maqam.cadence else highest - 1
        ascend_first = True

    # --- perde dizisi (derece + oktav) -----------------------------------
    degrees: list[tuple[int, int]] = []
    index, octave = start_index, base_octave
    if ascend_first:
        peak = min(highest, index + int(rng.integers(1, 3)))
        for step in range(min(2, count - 2)):
            degrees.append((index, octave))
            index = min(highest, index + max(1, (peak - index) // max(1, 2 - step)))
        if degrees and degrees[-1] != (index, octave):
            degrees.append((index, octave))
    elif count > 2:
        degrees.append((index, octave))

    # Hedefe doğru kademeli iniş/çıkış (kalan notalar).
    # NOT: döngü sayaçla sınırlı — adım 0 çıkarsa (aynı perde) sonsuz döngü
    # olmasın; tekrar eden perde en fazla bir kez art arda gelir.
    guard_steps = 0
    while len(degrees) < count - 1 and guard_steps < 32:
        guard_steps += 1
        remaining = (count - 1) - len(degrees)
        gap = (index - target_index) % 7 if maqam.descends else (target_index - index) % 7
        if maqam.descends:
            options = [0, -1, -1, -2, -2, -3, 1] if gap >= 2 else [0, -1, 1, -1]
        else:
            options = [0, 1, 1, 2, 2, 3, -1] if gap >= 2 else [0, 1, -1, 1]
        step = int(rng.choice(options))
        if remaining == 1:
            delta = target_index - index
            step = delta if abs(delta) <= 3 else int(np.sign(delta) * 3)
        new_index, new_octave = index + step, octave
        while new_index < 0:
            new_index += 7
            new_octave -= 1
        while new_index > 7:
            new_index -= 7
            new_octave += 1
        index, octave = new_index, new_octave
        # Art arda aynı perde: bir kez tekrar kabul, ikincisinde zorla kaydır
        if degrees and degrees[-1] == (index, octave):
            if remaining > 1:
                index = max(0, min(7, index + (1 if rng.random() < 0.5 else -1)))
        degrees.append((index, octave))

    # --- son nota: karar (cadence) ---------------------------------------
    end_octave = base_octave
    degrees.append((max(0, min(7, target_index)), end_octave))

    # --- en az 3 farklı perde garantisi ----------------------------------
    unique = {degree for degree, _ in degrees}
    guard = 0
    while len(unique) < min(3, len(degrees)) and guard < 24:
        guard += 1
        position = int(rng.integers(1, max(1, len(degrees) - 1))) if len(degrees) > 2 else 1
        degree, octave_value = degrees[position]
        candidates = [d for d in (degree - 1, degree + 1, degree - 2, degree + 2)
                      if 0 <= d <= 7]
        if not candidates:
            continue
        degrees[position] = (int(rng.choice(candidates)), octave_value)
        unique = {degree for degree, _ in degrees}

    # --- süreler: uzun kalışlar + kısa geçişler --------------------------
    remaining = float(length)
    total_slots = len(degrees)
    base_duration = max(0.45, (remaining - 0.10 * total_slots) / max(1, total_slots))
    for i, (degree, octave_value) in enumerate(degrees):
        is_last = i == total_slots - 1
        factor = 1.0
        if is_last:
            factor = 1.45                       # karar uzun tutulur
        elif i == 0:
            factor = 1.15
        else:
            factor = float(rng.uniform(0.75, 1.2))
        duration = min(remaining, max(0.28, base_duration * factor))
        if i == total_slots - 1:
            duration = max(duration, min(remaining, 1.1))
        notes.append((length - remaining, round(duration, 4),
                      degree + 7 * octave_value))
        remaining -= duration + float(rng.uniform(0.02, 0.14))
        if remaining <= 0.20:
            break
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
            # v1.2.0: eski kod burada ``octave - 1`` kullanıyordu → tüm ney bir
            # oktav pest çalıyor, 90–150 Hz'e düşüyordu.
            freq = _note_freq(base, maqam.cents[idx], octave)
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
            # v1.2.0: belirgin vibrato (7→16 cent) — "düz tek nota" hissi kırılır
            vib_depth = np.linspace(7.0, 16.0, i1 - i0)
            vib = np.sin(2 * math.pi * vib_rate * local_t)
            # frekans modülasyonu: faz integrali
            cents = vib_depth * vib
            phase = 2 * math.pi * freq * local_t + np.cumsum(
                2 * math.pi * freq * (np.exp(cents * math.log(2) / 1200.0) - 1.0) / sr)
            tone = (np.sin(phase) + 0.20 * np.sin(2 * phase) + 0.08 * np.sin(3 * phase)
                    + 0.03 * np.sin(4 * phase)).astype(np.float32)
            # ney'in hafif "üfleme" gürültüsü (nota boyunca, attack'ta daha çok).
            # v1.2.0: enerji 1–5 kHz'e taşınıyor (eskiden 1,5 kHz üstü neredeyse
            # yoktu → boğuk, "tek nota" gibi duyuluyordu).
            breath = _bandpass_noise(rng, i1 - i0, sr, max(1400.0, freq * 2.6),
                                     max(5200.0, freq * 7.0))
            breath_env = env * (0.10 + 0.22 * np.exp(-local_t / 0.45))
            out[i0:i1] += tone * env * rng.uniform(0.16, 0.24)
            breath_total[i0:i1] += breath * breath_env.astype(np.float32) * 0.75
            # 1–5 kHz bant dolgusu: yumuşak "hava" katmanı (harmonik zarf)
            air = (0.16 * np.sin(2 * phase) + 0.11 * np.sin(3 * phase)
                   + 0.07 * np.sin(4 * phase) + 0.05 * np.sin(5 * phase)).astype(np.float32)
            out[i0:i1] += air * env * rng.uniform(0.05, 0.09)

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
            # v1.2.0: gövde rezonansı 96–118 Hz (eskiden 58–74 Hz idi → alt bas)
            body = np.sin(2 * math.pi * rng.uniform(96.0, 118.0) * local) * np.exp(-local / 0.13)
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
              peak_ceiling_db: float = PEAK_CEILING_DBFS,
              target_lufs: float = TARGET_LUFS) -> np.ndarray:
    """Sesi **LUFS** hedefine çeker (≈ −20 LUFS), tepeyi tavana sınırlar.

    v1.2.0: RMS hedefi geniş bantlı sinyalde yanıltıcı (−20 dBFS RMS ≈ −17 LUFS).
    Artık BS.1770 entegre yüksekliği ölçülüp hedefe çekilir; tepe ≤ −3 dBFS.
    Klip/NaN yok.
    """
    data = np.nan_to_num(np.asarray(audio, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    if data.ndim == 1:
        data = np.stack([data, data], axis=1)
    if data.size == 0:
        return data.astype(np.float32)
    rms = float(np.sqrt(np.mean(np.square(data, dtype=np.float64))))
    if rms <= 1e-9:
        return np.clip(data, -1.0, 1.0).astype(np.float32)
    # 1) kaba RMS ayarı (LUFS ölçümü için yeterli seviye)
    data = data * (_db_to_gain(target_rms_db) / rms)
    # 2) LUFS ince ayarı
    try:
        from .loudness import integrated_lufs

        current = integrated_lufs(data, SAMPLE_RATE)
        if current == current and current > -70.0:          # NaN/inf koruması
            data = (data * _db_to_gain(target_lufs - current)).astype(np.float32)
    except Exception:                # noqa: BLE001 - ölçüm başarısızsa RMS yeterli
        pass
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
    # v1.2.0: 55 Hz altı bas yok (drone 90–300 Hz'de)
    mix = _highpass_fft(mix, sr, 60.0)
    mix = normalize(mix)
    mix = _fade(mix, sr, 1.0, 0.6)
    # Süre tam: yuvarlama farkını kırp
    if mix.shape[0] > n:
        mix = mix[:n]
    elif mix.shape[0] < n:
        mix = np.pad(mix, ((0, n - mix.shape[0]), (0, 0)))
    return np.ascontiguousarray(mix, dtype=np.float32), sr
