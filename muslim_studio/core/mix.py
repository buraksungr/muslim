"""Ses karışımı: müzik + anlatım (yankı, ducking) → video süresine tam oturan WAV.

Akış (önizleme ve render **aynı** fonksiyonları kullanır):

1. Anlatım WAV'ı (Gemini TTS, tek istek) okunur; yankı uygulanır (yalnızca
   anlatım), kuyruk videonun sonundan önce biter.
2. Anlatım giriş payı (``lead_in``) kadar geciktirilir.
3. Müzik: süreye döngü/kırp → fade-in/out. Anlatım varsa ducking (−7 dB,
   300 ms attack, 800 ms release).
4. Karışım yazılır; tepe sınırlanır (klip yok). FFmpeg tarafında son
   ``loudnorm`` (≈ −14 LUFS, −1,5 dBTP) uygulanır.

Ses yoksa (``None``) video sessiz üretilir.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


from . import subproc
from .music_audio import apply_fade, loop_to_duration
from .music_library import write_wav
from .narration_audio import (ROOM_RT60, apply_ducking, apply_echo, apply_echo_tail,
                              duck_curve, place_narration)

SAMPLE_RATE = 48000
#: Karışımın tepe sınırı (dBFS): loudnorm öncesi güvenli pay
MIX_PEAK_CEILING_DBFS = -3.0
#: Final hedef (ffmpeg loudnorm)
TARGET_LUFS = -14.0
TARGET_TRUE_PEAK = -1.5


@dataclass
class MixResult:
    path: Path
    duration: float
    sample_rate: int
    has_narration: bool = False
    has_music: bool = False
    narration_duration: float = 0.0
    warnings: list = field(default_factory=list)


# --------------------------------------------------------------------------- #
# Anlatım hazırlığı
# --------------------------------------------------------------------------- #
def prepare_narration(wav_path: str | Path, sample_rate: int, *, echo_amount: float,
                      total_seconds: float, lead_in: float,
                      fade_out: float = 1.2) -> np.ndarray:
    """Anlatımı yankılar, kuyruğu kısar ve zaman çizgisine yerleştirir."""
    from ..services.gemini_tts import read_wav_mono

    audio, rate = read_wav_mono(wav_path)
    if rate != sample_rate:
        audio = _resample(audio, rate, sample_rate)
    return prepare_narration_from_array(audio, sample_rate, echo_amount=echo_amount,
                                        total_seconds=total_seconds, lead_in=lead_in,
                                        fade_out=fade_out)


def prepare_narration_from_array(audio: np.ndarray, sample_rate: int, *,
                                 echo_amount: float = 0.35,
                                 total_seconds: float = 0.0, lead_in: float = 1.5,
                                 fade_out: float = 1.2) -> np.ndarray:
    """``prepare_narration`` ile **aynı** DSP, ama hazır dizi üzerinde.

    Ses dinleme (``core.audio_monitor``) bunu kullanır: yankı kaydırıcısı
    değişince Gemini'ye gitmeden, yerelde aynı sonucu üretir.
    """
    mono = np.asarray(audio, dtype=np.float32)
    if mono.ndim > 1:
        mono = mono.mean(axis=1)
    wet = apply_echo(mono, sample_rate, amount=float(echo_amount), rt60=ROOM_RT60)
    wet = apply_echo_tail(wet, sample_rate, fade_out=fade_out)
    if total_seconds <= 0:
        return wet
    return place_narration(wet, sample_rate, lead_in=float(lead_in),
                           total_seconds=float(total_seconds))


def _resample(data: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    if src_rate == dst_rate or data.size == 0:
        return data
    duration = data.size / float(src_rate)
    target = max(1, int(round(duration * dst_rate)))
    x_old = np.linspace(0.0, 1.0, data.size, endpoint=False)
    x_new = np.linspace(0.0, 1.0, target, endpoint=False)
    return np.interp(x_new, x_old, data).astype(np.float32)


# --------------------------------------------------------------------------- #
# Müzik hazırlığı
# --------------------------------------------------------------------------- #
def prepare_music_file(path: str | Path, total_seconds: float, sample_rate: int, *,
                       fade_in: float = 1.0, fade_out: float = 1.5,
                       loop: bool = True) -> np.ndarray:
    """Kaynak dosyayı süreye uydurur (döngü/kırp) ve fade uygular."""
    data = _read_audio(path, sample_rate)
    target = int(round(total_seconds * sample_rate))
    if data.shape[0] < target and loop:
        data = loop_to_duration(data, target, sample_rate)
    data = data[:target]
    if data.shape[0] < target:
        data = np.pad(data, ((0, target - data.shape[0]), (0, 0)))
    return apply_fade(data, sample_rate, fade_in, fade_out)


def prepare_music_array(audio: np.ndarray, total_seconds: float, sample_rate: int, *,
                        fade_in: float = 1.0, fade_out: float = 1.5) -> np.ndarray:
    data = np.asarray(audio, dtype=np.float32)
    if data.ndim == 1:
        data = np.stack([data, data], axis=1)
    target = int(round(total_seconds * sample_rate))
    if data.shape[0] < target:
        data = loop_to_duration(data, target, sample_rate)
    data = data[:target]
    return apply_fade(data, sample_rate, fade_in, fade_out)


def _read_audio(path: str | Path, sample_rate: int) -> np.ndarray:
    """Ses dosyasını float32 stereo olarak okur (ffmpeg ile)."""
    from .music_audio import prepare_file  # noqa: F401  (döngüsel importu önler)

    from .writer import resolve_ffmpeg

    exe = resolve_ffmpeg()
    if not exe:
        raise RuntimeError("FFmpeg bulunamadı; müzik okunamadı.")
    cmd = [exe, "-v", "error", "-i", str(path), "-f", "f32le", "-acodec", "pcm_f32le",
           "-ac", "2", "-ar", str(sample_rate), "pipe:1"]
    proc = subproc.run(cmd, capture_output=True)
    if proc.returncode != 0 or not proc.stdout:
        message = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError("Ses dosyası okunamadı: " +
                           (message[-1] if message else "bilinmeyen hata"))
    raw = np.frombuffer(proc.stdout, dtype="<f4")
    frames = raw.size // 2
    return raw[: frames * 2].reshape(-1, 2).astype(np.float32)


# --------------------------------------------------------------------------- #
# Karışım
# --------------------------------------------------------------------------- #
def _limit_peak(mix: np.ndarray, ceiling_db: float = MIX_PEAK_CEILING_DBFS) -> np.ndarray:
    ceiling = 10.0 ** (ceiling_db / 20.0)
    peak = float(np.max(np.abs(mix))) if mix.size else 0.0
    if peak > ceiling:
        mix = mix * (ceiling / peak)
    return np.clip(mix, -1.0, 1.0).astype(np.float32)


def build_mix(output: str | Path, *, total_seconds: float,
              music_path: str | Path | None = None,
              music_audio: np.ndarray | None = None,
              narration_wav: str | Path | None = None,
              narration_echo: float = 0.35,
              narration_lead_in: float = 1.5,
              music_gain: float = 1.0,
              duck_db: float = -7.0,
              sample_rate: int = SAMPLE_RATE) -> MixResult:
    """Müzik + anlatım karışımını yazar.

    * Anlatım yoksa yalnız müzik (ya da tamamen sessiz dosya).
    * Anlatım varsa ducking uygulanır — önizleme = render.
    """
    total = max(0.2, float(total_seconds))
    target = int(round(total * sample_rate))
    warnings: list[str] = []

    narration: np.ndarray | None = None
    narration_duration = 0.0
    if narration_wav and Path(narration_wav).is_file():
        narration = prepare_narration(narration_wav, sample_rate,
                                      echo_amount=narration_echo,
                                      total_seconds=total,
                                      lead_in=narration_lead_in)
        from ..services.gemini_tts import wav_duration

        narration_duration = wav_duration(narration_wav)
    elif narration_wav:
        warnings.append("Seslendirme dosyası bulunamadı; video müzikle üretiliyor.")

    music: np.ndarray | None = None
    if music_audio is not None:
        music = prepare_music_array(music_audio, total, sample_rate)
    elif music_path and Path(music_path).is_file():
        try:
            music = prepare_music_file(music_path, total, sample_rate)
        except RuntimeError as exc:
            warnings.append(f"Müzik okunamadı: {exc}")
    elif music_path:
        warnings.append("Müzik dosyası bulunamadı; yalnızca seslendirme kullanıldı.")

    if music is not None and music_gain != 1.0:
        music = (music * float(music_gain)).astype(np.float32)

    if music is not None and narration is not None:
        curve = duck_curve(narration, sample_rate, target, duck_db=duck_db)
        music = apply_ducking(music, curve)
    if music is not None:
        # Sesi hiç bastırmamak için ducking sonrası hafif telafi
        mix = music.copy()
        if narration is not None:
            mix = mix + narration[:, None] if music.ndim == 2 else mix + narration
    elif narration is not None:
        mix = narration[:, None].repeat(2, axis=1)
    else:
        mix = np.zeros((target, 2), np.float32)

    if mix.ndim == 1:
        mix = np.stack([mix, mix], axis=1)
    if mix.shape[0] < target:
        mix = np.pad(mix, ((0, target - mix.shape[0]), (0, 0)))
    mix = mix[:target]
    mix = _limit_peak(mix)

    path = Path(output)
    write_wav(path, mix, sample_rate)
    return MixResult(path=path, duration=total, sample_rate=sample_rate,
                     has_narration=narration is not None,
                     has_music=music is not None,
                     narration_duration=narration_duration, warnings=warnings)


def mix_arrays(narration: np.ndarray | None, music: np.ndarray | None, *,
               total_seconds: float, sample_rate: int = SAMPLE_RATE,
               echo: float = 0.35, lead_in: float = 1.5, music_gain: float = 1.0,
               duck_db: float = -7.0, peak_ceiling_db: float = MIX_PEAK_CEILING_DBFS
               ) -> np.ndarray:
    """Anlatım + müzik karışımı — ``build_mix`` ile **birebir aynı** adımlar.

    ``build_mix`` bu çekirdeği kullanır; ses dinleme (``audio_monitor``) de aynı
    çekirdeği çağırır. Böylece "Karışımı dinle" ne duyuyorsa render da onu yazar.
    """
    total = max(0.2, float(total_seconds))
    target = int(round(total * sample_rate))
    wet: np.ndarray | None = None
    if narration is not None:
        wet = prepare_narration_from_array(narration, sample_rate,
                                           echo_amount=echo, total_seconds=total,
                                           lead_in=lead_in)
    prepared: np.ndarray | None = None
    if music is not None:
        prepared = prepare_music_array(music, total, sample_rate)
        if music_gain != 1.0:
            prepared = (prepared * float(music_gain)).astype(np.float32)
    if prepared is not None and wet is not None:
        curve = duck_curve(wet, sample_rate, target, duck_db=duck_db)
        prepared = apply_ducking(prepared, curve)
    if prepared is not None and wet is not None:
        mix = prepared + wet[:, None] if prepared.ndim == 2 else prepared + wet
    elif prepared is not None:
        mix = prepared.copy()
    elif wet is not None:
        mix = np.repeat(wet[:, None], 2, axis=1)
    else:
        mix = np.zeros((target, 2), np.float32)
    if mix.ndim == 1:
        mix = np.stack([mix, mix], axis=1)
    if mix.shape[0] < target:
        mix = np.pad(mix, ((0, target - mix.shape[0]), (0, 0)))
    return _limit_peak(mix[:target], ceiling_db=peak_ceiling_db)


# --------------------------------------------------------------------------- #
# Loudness normalizasyonu (ffmpeg loudnorm, iki geçişli)
# --------------------------------------------------------------------------- #
def loudnorm_filter(target_lufs: float = TARGET_LUFS,
                    true_peak: float = TARGET_TRUE_PEAK,
                    measured: dict | None = None) -> str:
    """``loudnorm`` filtre metni.

    İki geçişli kullanım için ``measured`` sözlüğü (input_i, input_tp, input_lra,
    input_thresh, target_offset) verilebilir.
    """
    base = (f"loudnorm=I={target_lufs:g}:TP={true_peak:g}:LRA=11:print_format=json")
    if not measured:
        return base
    parts = [f"I={target_lufs:g}", f"TP={true_peak:g}", "LRA=11",
             "print_format=json"]
    mapping = (("input_i", "measured_I"), ("input_tp", "measured_TP"),
               ("input_lra", "measured_LRA"), ("input_thresh", "measured_thresh"))
    for source_key, target_key in mapping:
        value = measured.get(source_key)
        if value in (None, ""):
            continue
        parts.append(f"{target_key}={value}")
    offset = measured.get("target_offset")
    if offset not in (None, ""):
        parts.append(f"offset={offset}")
    else:
        parts.append("offset=0")
    parts.append("linear=true")
    return "loudnorm=" + ":".join(parts)


def measure_loudness(path: str | Path) -> dict:
    """``loudnorm`` JSON ölçümünü alır (hata olursa boş sözlük)."""
    import json

    from .writer import resolve_ffmpeg

    exe = resolve_ffmpeg()
    if not exe:
        return {}
    cmd = [exe, "-hide_banner", "-nostdin", "-i", str(path), "-af",
           loudnorm_filter(), "-f", "null", "-"]
    try:
        proc = subproc.run(cmd, capture_output=True, text=True, timeout=180)
    except (OSError, subproc.SubprocessError):
        return {}
    text = proc.stderr or ""
    start = text.rfind("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def normalize_loudness(source: str | Path, target: str | Path,
                       *, target_lufs: float = TARGET_LUFS,
                       true_peak: float = TARGET_TRUE_PEAK) -> Path:
    """Karışımı ≈ hedef LUFS / tepe değerine normalize eder (iki geçiş)."""
    from .writer import resolve_ffmpeg

    exe = resolve_ffmpeg()
    if not exe:
        raise RuntimeError("FFmpeg bulunamadı; ses normalizasyonu yapılamadı.")
    measured = measure_loudness(source)
    filter_text = loudnorm_filter(target_lufs, true_peak, measured or None)
    cmd = [exe, "-y", "-hide_banner", "-nostdin", "-loglevel", "error",
           "-i", str(source), "-af", filter_text, "-ar", "48000", "-ac", "2",
           "-c:a", "pcm_s16le", str(target)]
    proc = subproc.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not Path(target).is_file():
        lines = (proc.stderr or "").strip().splitlines()
        raise RuntimeError("Ses normalizasyonu başarısız: "
                           + (lines[-1] if lines else "bilinmeyen hata"))
    return Path(target)


__all__ = [
    "SAMPLE_RATE", "TARGET_LUFS", "TARGET_TRUE_PEAK", "MIX_PEAK_CEILING_DBFS",
    "MixResult", "prepare_narration", "prepare_music_file", "prepare_music_array",
    "build_mix", "loudnorm_filter", "measure_loudness", "normalize_loudness",
]
