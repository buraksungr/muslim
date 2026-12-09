"""Sesleri videodan **bağımsız** dinleme: anlatım / müzik / karışım.

Kullanıcı isteği
----------------
* Seslendirme ve Müzik sekmelerinde ayrı oynatıcılar: "Sesi dinle" (yalnızca
  anlatım + yankı), "Müziği dinle" (yalnızca müzik), "Karışımı dinle"
  (anlatım + müzik + ducking + yankı + son seviye).
* Video render etmeden, proxy üretmeden, **yalnızca ses** (WAV) üretip çal.
* **Yankı kaydırıcısı Gemini'yi tekrar çağırmamalı**: TTS ham sesi diske
  önbelleklenir; yankı/ducking/seviye işlemleri yerelde (< 1 sn) uygulanır.

Neden ayrı modül?
-----------------
Karışım mantığı Qt'den bağımsız olmalı ki başsız (headless) ölçülebilsin:
"yankı değişti → Gemini çağrılmadı, ses < 1 sn'de hazır" şartı ancak böyle
doğrulanabilir. Qt tarafı (`ui/audio_panel.py`) yalnızca düğme ve çalar.

TTS ham sesi nerede?
--------------------
``services.gemini_tts`` üretilen WAV'ı önbelleğe yazar (metin + ses + stil
anahtarıyla). Bu modül o **ham dosyayı** okur ve efektleri yerelde uygular;
Gemini yalnızca "Seslendirme üret" / "Yeniden üret" düğmesine basılınca ve
metin/ses/stil değişmişse çağrılır.
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .music_library import write_wav

SAMPLE_RATE = 48000
#: Yerel efekt uygulama bütçesi (sn) — kullanıcı isteği: < 1 sn
LOCAL_EFFECT_BUDGET_S = 1.0

#: Dinleme türleri
KIND_NARRATION = "narration"
KIND_MUSIC = "music"
KIND_MIX = "mix"
KINDS = (KIND_NARRATION, KIND_MUSIC, KIND_MIX)
KIND_LABELS = {
    KIND_NARRATION: "Sesi dinle",
    KIND_MUSIC: "Müziği dinle",
    KIND_MIX: "Karışımı dinle",
}


# --------------------------------------------------------------------------- #
# Ses dosyası okuma
# --------------------------------------------------------------------------- #
def read_wav(path: str | Path, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """WAV'ı float32 (-1..1) stereo dizi olarak okur.

    ``imageio-ffmpeg`` yoksa saf ``wave`` modülü kullanılır (16/24/32 bit PCM).
    Kanallar: mono → stereo'ya çoğaltılır.
    """
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(str(path))
    try:
        return _read_with_ffmpeg(path, sample_rate)
    except Exception:                          # noqa: BLE001 - saf yedek
        return _read_with_wave(path, sample_rate)


def _read_with_wave(path: Path, sample_rate: int) -> np.ndarray:
    import wave

    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        frames = handle.getnframes()
        raw = handle.readframes(frames)
    if width == 2:
        data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 1:
        data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 4:
        data = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    elif width == 3:
        raw8 = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        ints = (raw8[:, 0].astype(np.int32)
                | (raw8[:, 1].astype(np.int32) << 8)
                | (raw8[:, 2].astype(np.int32) << 16))
        ints = np.where(ints >= 1 << 23, ints - (1 << 24), ints)
        data = ints.astype(np.float32) / float(1 << 23)
    else:
        raise ValueError(f"Desteklenmeyen WAV örnek genişliği: {width}")
    if channels > 1:
        data = data.reshape(-1, channels)
        if channels > 2:
            data = data[:, :2]
        elif channels == 1:
            data = np.repeat(data, 2, axis=1)
    if channels == 1:
        data = np.repeat(data[:, None], 2, axis=1)
    if rate != sample_rate and data.size:
        data = _resample(data, rate, sample_rate)
    return data.astype(np.float32)


def _read_with_ffmpeg(path: Path, sample_rate: int) -> np.ndarray:
    """FFmpeg ile oku (24-bit ve farklı örnekleme oranları için güvenli)."""
    from . import subproc
    from .writer import resolve_ffmpeg

    exe = resolve_ffmpeg()
    if not exe:
        raise RuntimeError("FFmpeg yok")
    cmd = [exe, "-v", "error", "-i", str(path), "-f", "f32le", "-acodec", "pcm_f32le",
           "-ac", "2", "-ar", str(sample_rate), "pipe:1"]
    proc = subproc.run(cmd, capture_output=True)
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError("Ses okunamadı")
    data = np.frombuffer(proc.stdout, dtype="<f4")
    frames = data.size // 2
    return data[: frames * 2].reshape(-1, 2).astype(np.float32)


def _resample(data: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    if src_rate == dst_rate or data.size == 0:
        return data
    try:
        import cv2

        frames = int(round(data.shape[0] * dst_rate / float(src_rate)))
        return cv2.resize(data, (data.shape[1], frames),
                          interpolation=cv2.INTER_LINEAR).astype(np.float32)
    except Exception:                          # noqa: BLE001
        ratio = dst_rate / float(src_rate)
        index = (np.arange(int(data.shape[0] * ratio)) / ratio).astype(np.int64)
        index = np.clip(index, 0, data.shape[0] - 1)
        return data[index]


# --------------------------------------------------------------------------- #
# Yerel efektler (Gemini'ye GİTMEZ)
# --------------------------------------------------------------------------- #
def narration_with_echo(raw: np.ndarray, sample_rate: int = SAMPLE_RATE, *,
                        echo: float = 0.35, total_seconds: float = 0.0,
                        lead_in: float = 0.0) -> np.ndarray:
    """Anlatım + yankı (yerel). ``echo=0`` → ham ses.

    ``echo`` 0..1 arası; oda yankısı + geri beslemeli gecikme karışımı.
    ``core.mix.prepare_narration`` ile **aynı** DSP'yi kullanır (render birebir).

    Yalnızca anlatımı dinlerken giriş payı (``lead_in``) varsayılan 0'dır: ses
    hemen başlar; toplam süre verilirse sonuna sessizlik eklenir.
    """
    from .mix import prepare_narration_from_array

    return prepare_narration_from_array(raw, sample_rate, echo_amount=float(echo),
                                        total_seconds=float(total_seconds),
                                        lead_in=float(lead_in))


def music_prepared(music: np.ndarray, total_seconds: float,
                   sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Müziği hedef süreye uydur (döngü/fade) — render ile aynı."""
    from .mix import prepare_music_array

    return prepare_music_array(music, total_seconds, sample_rate)


def build_monitor_mix(narration: np.ndarray | None, music: np.ndarray | None,
                      *, total_seconds: float, sample_rate: int = SAMPLE_RATE,
                      echo: float = 0.35, lead_in: float = 1.5,
                      music_gain: float = 1.0, duck_db: float = -7.0,
                      peak_ceiling_db: float = -3.0) -> np.ndarray:
    """Anlatım + müzik karışımı (ducking + yankı + son seviye) — **render ile aynı**.

    Render hattı (``core.mix.build_mix``) ile birebir aynı adımlar: anlatım yankı
    ve ön gecikmeyle yerleştirilir, müzik süreye uydurulur, konuşma sırasında
    ducking uygulanır, tepe sınırı konur.
    """
    from .mix import mix_arrays

    return mix_arrays(narration, music, total_seconds=total_seconds,
                      sample_rate=sample_rate, echo=echo, lead_in=lead_in,
                      music_gain=music_gain, duck_db=duck_db,
                      peak_ceiling_db=peak_ceiling_db)


# --------------------------------------------------------------------------- #
# Ön izleme dosyası (yalnızca ses)
# --------------------------------------------------------------------------- #
@dataclass
class AudioPreview:
    """Dinleme için üretilmiş ses: dosya yolu + süre + kaynak bilgisi."""

    path: Path
    duration: float
    kind: str
    elapsed_ms: float = 0.0
    cached: bool = False
    has_narration: bool = False
    has_music: bool = False

    @property
    def label(self) -> str:
        return KIND_LABELS.get(self.kind, self.kind)


def _signature(*parts) -> str:
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


class AudioMonitor:
    """Üç dinleme türünü yerel olarak üretir (Gemini'ye **hiç** gitmez).

    Kullanım::

        monitor = AudioMonitor(cache_dir)
        preview = monitor.build(KIND_MIX, narration_wav=..., music_path=...,
                                total_seconds=17, echo=0.35)

    Aynı parametrelerle ikinci çağrı önbellekten döner (``cached=True``).
    """

    def __init__(self, cache_dir: str | Path, sample_rate: int = SAMPLE_RATE):
        self.cache_dir = Path(cache_dir) / "audition"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.sample_rate = int(sample_rate)
        self._memory: dict[str, AudioPreview] = {}
        #: Kaç kez diskten/hafızadan döndü (testler için)
        self.hits = 0
        self.misses = 0

    # ------------------------------------------------------------------ API
    def build(self, kind: str, *, narration_wav: str | Path | None = None,
              narration_raw: np.ndarray | None = None,
              music_path: str | Path | None = None,
              music_audio: np.ndarray | None = None,
              total_seconds: float = 0.0,
              echo: float = 0.35, lead_in: float = 1.5,
              music_gain: float = 1.0, duck_db: float = -7.0,
              use_cache: bool = True) -> AudioPreview:
        """İstenen dinleme türünü üret (yoksa) ve döndür.

        Not: ``echo``/``duck_db`` yalnızca **yerel** işlemlerdir; bu çağrı asla
        ağa çıkmaz ve Gemini'yi çağırmaz.
        """
        if kind not in KINDS:
            raise ValueError(f"Bilinmeyen dinleme türü: {kind}")
        started = time.perf_counter()

        signature = _signature(kind, _file_stamp(narration_wav),
                               _file_stamp(music_path),
                               round(float(total_seconds), 3),
                               round(float(echo), 3), round(float(lead_in), 3),
                               round(float(music_gain), 3), round(float(duck_db), 2),
                               self.sample_rate,
                               "arr" if narration_raw is not None else "",
                               "arr" if music_audio is not None else "")
        target = self.cache_dir / f"{kind}-{signature}.wav"
        if use_cache:
            hit = self._memory.get(signature)
            if hit is not None and hit.path.is_file():
                self.hits += 1
                return AudioPreview(hit.path, hit.duration, kind, elapsed_ms=0.0,
                                    cached=True, has_narration=hit.has_narration,
                                    has_music=hit.has_music)
            if target.is_file():
                self.hits += 1
                duration = wav_seconds(target)
                preview = AudioPreview(target, duration, kind, cached=True)
                self._memory[signature] = preview
                return preview

        self.misses += 1
        narration = self._load_narration(narration_wav, narration_raw)
        music = self._load_music(music_path, music_audio)
        total = float(total_seconds) or self._guess_total(narration, music)

        if kind == KIND_NARRATION:
            if narration is None:
                audio = np.zeros((int(self.sample_rate * max(0.2, total)), 2), np.float32)
            else:
                audio = narration_with_echo(narration, self.sample_rate, echo=echo,
                                            total_seconds=total, lead_in=0.0)
        elif kind == KIND_MUSIC:
            if music is None:
                audio = np.zeros((int(self.sample_rate * max(0.2, total)), 2), np.float32)
            else:
                audio = music_prepared(music, total, self.sample_rate)
                if music_gain != 1.0:
                    audio = (audio * float(music_gain)).astype(np.float32)
        else:                                   # KIND_MIX
            audio = build_monitor_mix(narration, music, total_seconds=total,
                                      sample_rate=self.sample_rate, echo=echo,
                                      lead_in=lead_in, music_gain=music_gain,
                                      duck_db=duck_db)

        write_wav(target, audio, self.sample_rate)
        duration = audio.shape[0] / float(self.sample_rate)
        preview = AudioPreview(target, duration, kind,
                               elapsed_ms=(time.perf_counter() - started) * 1000.0,
                               has_narration=narration is not None,
                               has_music=music is not None)
        self._memory[signature] = preview
        return preview

    # -------------------------------------------------------------- yükleme
    def _load_narration(self, path: str | Path | None,
                        array: np.ndarray | None) -> np.ndarray | None:
        if array is not None:
            return array.astype(np.float32)
        if path and Path(path).is_file():
            try:
                return read_wav(path, self.sample_rate)
            except (OSError, ValueError, RuntimeError):
                return None
        return None

    def _load_music(self, path: str | Path | None,
                    array: np.ndarray | None) -> np.ndarray | None:
        if array is not None:
            return array.astype(np.float32)
        if path and Path(path).is_file():
            try:
                return read_wav(path, self.sample_rate)
            except (OSError, ValueError, RuntimeError):
                return None
        return None

    def _guess_total(self, narration: np.ndarray | None,
                     music: np.ndarray | None) -> float:
        for source in (narration, music):
            if source is not None and len(source):
                return max(1.0, source.shape[0] / float(self.sample_rate))
        return 1.0

    # -------------------------------------------------------------- yönetim
    def clear(self) -> int:
        """Önbellek dosyalarını sil; silinen sayısını döndür."""
        removed = 0
        for path in self.cache_dir.glob("*.wav"):
            try:
                path.unlink()
                removed += 1
            except OSError:
                continue
        self._memory.clear()
        return removed


# --------------------------------------------------------------------------- #
# Ses güncelliği (kota koruması)
# --------------------------------------------------------------------------- #
@dataclass
class NarrationState:
    """Anlatımın metin/ses/stil ile güncel olup olmadığı.

    Kullanıcı isteği: "Metin değişince ses otomatik üretilmesin, kota boşa
    gitmesin; sadece 'Ses güncel değil' rozeti göster."
    """

    text: str = ""
    voice: str = ""
    style: str = ""
    wav_path: str = ""

    @property
    def has_audio(self) -> bool:
        return bool(self.wav_path) and Path(self.wav_path).is_file()

    def signature(self) -> str:
        return _signature(self.text.strip(), self.voice, self.style)

    def is_current(self, *, text: str, voice: str, style: str) -> bool:
        """Üretilmiş ses, verilen metin/ses/stiliği karşılıyor mu?"""
        return bool(self.wav_path) and self.signature() == _signature(
            text.strip(), voice, style)

    def stale_badge(self, *, text: str, voice: str, style: str) -> str:
        """Rozet metni: boş = güncel, aksi hâlde kullanıcıya gösterilecek metin."""
        if not self.wav_path:
            return "Ses henüz üretilmedi"
        if self.is_current(text=text, voice=voice, style=style):
            return ""
        return "Ses güncel değil — üretmek için “Seslendirme üret”e basın"


def _file_stamp(path) -> str:
    """Dosya imzası: yol + boyut + mtime (içerik değişince önbellek tazelenir)."""
    if not path:
        return ""
    try:
        target = Path(path)
        if not target.is_file():
            return f"{target}:yok"
        stat = target.stat()
        return f"{target.name}:{stat.st_size}:{int(stat.st_mtime)}"
    except OSError:
        return "hata"


def wav_seconds(path: str | Path) -> float:
    """WAV süresi (sn) — ffprobe olmadan."""
    try:
        import wave

        with wave.open(str(path), "rb") as handle:
            rate = handle.getframerate() or 1
            return handle.getnframes() / float(rate)
    except Exception:                          # noqa: BLE001 - bozuk dosya
        return 0.0


__all__ = [
    "AudioMonitor", "AudioPreview", "KINDS", "KIND_LABELS", "KIND_MIX", "KIND_MUSIC",
    "KIND_NARRATION", "LOCAL_EFFECT_BUDGET_S", "NarrationState", "SAMPLE_RATE",
    "build_monitor_mix", "music_prepared", "narration_with_echo", "read_wav",
    "wav_seconds",
]
