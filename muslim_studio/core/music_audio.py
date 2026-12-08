"""Ses dosyası hazırlama: süreye uydurma, döngü dikişsizliği, fade.

Render hattı bu modülü kullanır; böylece müzik **tam olarak video süresi kadar**
ve dikiş sesi duyulmadan hazırlanır:

* Kaynak videodan uzunsa → kırpılır.
* Kısaysa → sonu yumuşakça başa çapraz geçişle (crossfade) döngüye alınır;
  döngü dikişi duyulmaz.
* Sonra 1 sn fade-in / 1.5 sn fade-out uygulanır.
* İsteğe bağlı olarak WAV'a (16-bit stereo) yazılır — FFmpeg'e verilecek dosya.

FFmpeg tarafı yalnızca ses seviyesini uygular ve AAC 192k/48 kHz'e kodlar;
süre/fade/loop işi burada (deterministik ve test edilebilir) yapılır.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from . import subproc
from .music_library import write_wav

SAMPLE_RATE = 48000


def apply_fade(audio: np.ndarray, sr: int, fade_in: float, fade_out: float) -> np.ndarray:
    """Başlangıç ve bitiş fade'i (kopya üzerinde, yerinde değil)."""
    data = np.array(audio, dtype=np.float32, copy=True)
    n = data.shape[0]
    fi = min(int(sr * max(0.0, fade_in)), n // 2)
    fo = min(int(sr * max(0.0, fade_out)), n // 2)
    if fi > 0:
        data[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)[:, None]
    if fo > 0:
        data[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)[:, None]
    return data


def loop_to_duration(audio: np.ndarray, target_samples: int, sr: int,
                     crossfade: float = 0.6) -> np.ndarray:
    """Kaynağı hedef uzunluğa döngüyle uzatır; dikiş noktasında çapraz geçiş.

    Dikiş duyulmasın diye her döngü sınırında ``crossfade`` saniyelik **doğrusal**
    çapraz geçiş uygulanır. (Eşit güç/equal-power yerine doğrusal seçildi: aynı
    fazdaki sinyallerde equal-power +3 dB şişme yapar — dikişte duyulur bir
    "kabarma" olurdu. Doğrusal geçişte ağırlıkların toplamı 1 kalır.)
    """
    data = np.asarray(audio, dtype=np.float32)
    if data.ndim == 1:
        data = np.stack([data, data], axis=1)
    if data.shape[0] == 0 or target_samples <= 0:
        return np.zeros((max(0, target_samples), 2), np.float32)
    if data.shape[0] >= target_samples:
        return data[:target_samples].copy()

    xf = min(int(sr * max(0.05, crossfade)), data.shape[0] // 3)
    out = data.copy()
    if xf < 8:                       # aşırı kısa kaynak: düz tekrar
        while out.shape[0] < target_samples:
            out = np.concatenate([out, data], axis=0)
        return out[:target_samples].copy()

    w_out = np.linspace(1.0, 0.0, xf, dtype=np.float32)[:, None]
    w_in = np.linspace(0.0, 1.0, xf, dtype=np.float32)[:, None]
    while out.shape[0] < target_samples:
        tail = out[-xf:]
        # Doğrusal geçiş: ağırlıklar toplamı 1 → aynı fazda kazanç değişmez
        junction = tail * w_out + data[:xf] * w_in
        out = np.concatenate([out[:-xf], junction, data[xf:]], axis=0)
    peak = float(np.max(np.abs(out))) if out.size else 0.0
    if peak > 0.99:                  # dikişlerde bindirme olursa kırpma yerine ölçekle
        out = out * (0.99 / peak)
    return out[:target_samples].copy()


def prepare_file(source: str | Path, duration: float, out_path: str | Path, *,
                 sr: int = SAMPLE_RATE, fade_in: float = 1.0, fade_out: float = 1.5,
                 loop: bool = True) -> Path:
    """Ses dosyasını video süresine uydurup WAV olarak yazar (FFmpeg girişi)."""
    
    from .writer import resolve_ffmpeg

    exe = resolve_ffmpeg()
    if not exe:
        raise RuntimeError("FFmpeg bulunamadı; ses dosyası hazırlanamadı.")
    target = int(round(duration * sr))
    cmd = [exe, "-v", "error", "-y"]
    if loop:
        cmd += ["-stream_loop", "-1"]
    cmd += ["-i", str(source), "-t", f"{duration + 0.5:.3f}",
            "-f", "f32le", "-acodec", "pcm_f32le", "-ac", "2", "-ar", str(sr), "pipe:1"]
    proc = subproc.run(cmd, capture_output=True)
    if proc.returncode != 0 or not proc.stdout:
        msg = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError("Ses dosyası okunamadı: " + (msg[-1] if msg else "bilinmeyen hata"))
    raw = np.frombuffer(proc.stdout, dtype="<f4")
    frames = raw.size // 2
    audio = raw[: frames * 2].reshape(-1, 2).astype(np.float32)
    if audio.shape[0] < target:
        audio = loop_to_duration(audio, target, sr)
    audio = audio[:target]
    audio = apply_fade(audio, sr, fade_in, fade_out)
    write_wav(Path(out_path), audio, sr)
    return Path(out_path)
