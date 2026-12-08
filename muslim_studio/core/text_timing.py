"""Metin/zamanlama motoru (v1.2.1) — **imleç yok, harf harf yazma yok**.

Kullanıcı isteği
----------------
"İmleç (``|``) ve harf harf daktilo efekti tamamen kaldırılsın. Varsayılan
**Akıcı**: her satır soldan sağa yumuşak kenarlı bir maske ile açılsın, hafif
yukarı kayma + kararma ile; yarım harf görünmesin. Seçenek **Kelime kelime**:
her kelime 250 ms'de belirsin."

Bu modül *saf* zamanlama üretir (Qt/OpenCV yok, test edilebilir):

* :func:`speech_segments` — anlatım WAV'ından konuşma aralıkları
  (önce ffmpeg ``silencedetect``; yoksa numpy enerji analizi).
* :func:`word_timing` — cümleleri segmentlere eşler, kelimeleri **hece
  sayısına** göre (Türkçede hece = sesli harf sayısı) dağıtır, noktalama sonrası
  kısa duraklama ekler.
* :func:`build_timing` — ``TextSpec`` + süre (+ varsa anlatım) → satır/kelime
  zamanları. Önizleme ve render **aynı** fonksiyonu kullanır.

Kurallar
--------
* Kelime, sesinin ~120 ms **önünde** görünmeye başlar ve konuşma anında tamamen
  görünür (``lead``).
* Her kelime zamanı monoton artar; hiçbir kelime video/anlatım sonunu aşmaz.
* Anlatım yoksa metin videonun ~%70'inde akar (``body_start_ratio`` … ``done_ratio``).
* Anlatım varsa: son kelime konuşma bitiminden **önce** tamamlanır.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

# --------------------------------------------------------------------------- #
# Sabitler
# --------------------------------------------------------------------------- #
VOWELS = "aeıioöuüâîûAEIİOÖUÜÂÎÛ"
#: Konuşma öncesi görünme payı (saniye) — kelime sesin ~120 ms önünde belirir
WORD_LEAD = 0.12
#: "Kelime kelime" modunda tek kelimenin belirme süresi
WORD_FADE = 0.25
#: "Akıcı" maskede yumuşak kenar genişliği (piksel cinsinden oran: font boyu × ORAN)
MASK_EDGE_RATIO = 0.35
#: Noktalama sonrası ek duraklama (saniye)
PAUSE_AFTER = {",": 0.16, ";": 0.22, ":": 0.22, ".": 0.30, "!": 0.30, "?": 0.30,
               "…": 0.34, "—": 0.18, "-": 0.10}
#: Anlatım yoksa metnin akacağı oran (video süresine göre)
DEFAULT_START_RATIO = 0.06
DEFAULT_DONE_RATIO = 0.75
#: Sesin bittiği yerden sonra metnin tamamlanması için pay (saniye)
SPEECH_TAIL_PAD = 0.25


# --------------------------------------------------------------------------- #
# Hece / kelime yardımcıları
# --------------------------------------------------------------------------- #
def syllables(word: str) -> int:
    """Türkçede hece ≈ sesli harf sayısı (en az 1)."""
    count = sum(1 for ch in word if ch in VOWELS)
    return max(1, count)


def tokenize(text: str) -> list[str]:
    """Satırı kelimelere ayırır (noktalama kelimeye bağlı kalır)."""
    return [tok for tok in re.findall(r"\S+", text or "")]


def trailing_pause(word: str) -> float:
    """Kelimenin sonundaki noktalama için ek duraklama."""
    stripped = (word or "").rstrip("”’\"')]»")
    if not stripped:
        return 0.0
    return PAUSE_AFTER.get(stripped[-1], 0.0)


def speech_weight(word: str) -> float:
    """Konuşma süresi ağırlığı: hece + uzun kelime payı."""
    syl = syllables(word)
    length = len(re.sub(r"[^\w]", "", word))
    return syl + 0.02 * max(0, length - 6)


# --------------------------------------------------------------------------- #
# Konuşma segmentleri
# --------------------------------------------------------------------------- #
@dataclass
class Segment:
    """Konuşma aralığı (saniye)."""

    start: float
    end: float

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


def parse_silencedetect(log: str) -> list[Segment]:
    """ffmpeg ``silencedetect`` çıktısını segmentlere çevirir.

    ``silence_start: 1.2`` / ``silence_end: 2.4 | silence_duration: 1.2``
    """
    starts: list[float] = []
    ends: list[float] = []
    for match in re.finditer(r"silence_start:\s*(-?\d+(?:\.\d+)?)", log or ""):
        starts.append(max(0.0, float(match.group(1))))
    for match in re.finditer(r"silence_end:\s*(-?\d+(?:\.\d+)?)", log or ""):
        ends.append(max(0.0, float(match.group(1))))
    pairs = []
    for index, start in enumerate(starts):
        end = ends[index] if index < len(ends) else start
        pairs.append((start, end))
    return segments_from_silences(pairs, None)


def segments_from_silences(silences, total: float | None = None) -> list[Segment]:
    """Sessizlik aralıklarının **tümleyeni** → konuşma segmentleri.

    ``silences``: ``[(start, end), …]`` ya da :class:`Segment` listesi.
    """
    pairs = []
    for item in silences or []:
        if isinstance(item, Segment):
            pairs.append((item.start, item.end))
        else:
            pairs.append((float(item[0]), float(item[1])))
    clean = sorted((max(0.0, a), max(0.0, b)) for a, b in pairs if b > a)
    result: list[Segment] = []
    cursor = 0.0
    for start, end in clean:
        if start - cursor > MIN_SPEECH:
            result.append(Segment(cursor, start))
        cursor = max(cursor, end)
    if total is None or total - cursor > MIN_SPEECH:
        result.append(Segment(cursor, total if total is not None else cursor + 1.0))
    return result


#: Bundan kısa "konuşma" parçaları gürültüdür
MIN_SPEECH = 0.18


def detect_speech(wav_path: str | Path, *, silence_db: float = -38.0,
                  min_silence: float = 0.28) -> list[Segment]:
    """Anlatım WAV'ından konuşma segmentleri.

    1. ffmpeg ``silencedetect`` (varsa) — gerçek üretimde kullanılan yol.
    2. numpy enerji analizi — ffmpeg yoksa (ve testlerde).
    """
    path = Path(wav_path)
    if not path.is_file():
        return []
    segments = _detect_with_ffmpeg(path, silence_db=silence_db, min_silence=min_silence)
    if segments:
        return segments
    return _detect_with_numpy(path, silence_db=silence_db, min_silence=min_silence)


def _detect_with_ffmpeg(path: Path, *, silence_db: float, min_silence: float) -> list[Segment]:
    try:
        from . import subproc
        from .writer import ffmpeg_path
    except Exception:                            # noqa: BLE001 - test ortamı
        return []
    try:
        binary = ffmpeg_path()
    except Exception:                            # noqa: BLE001
        return []
    if not binary:
        return []
    cmd = [binary, "-hide_banner", "-nostats", "-i", str(path),
           "-af", f"silencedetect=noise={silence_db}dB:d={min_silence}",
           "-f", "null", "-"]
    try:
        result = subproc.run(cmd, capture_output=True, text=True, timeout=120, check=False)
    except (OSError, Exception):                 # noqa: BLE001 - numpy'ye düş
        return []
    log = (result.stderr or "") + (result.stdout or "")
    starts = [max(0.0, float(m)) for m in re.findall(
        r"silence_start:\s*(-?\d+(?:\.\d+)?)", log)]
    ends = [max(0.0, float(m)) for m in re.findall(
        r"silence_end:\s*(-?\d+(?:\.\d+)?)", log)]
    try:
        total = _wav_seconds(path)
    except Exception:                            # noqa: BLE001
        total = None
    silences = []
    for index, start in enumerate(starts):
        end = ends[index] if index < len(ends) else (total or start)
        silences.append((start, end))
    if not silences:
        # Hiç sessizlik yok → tek segment (dosyanın tamamı)
        return [Segment(0.0, total)] if total else []
    return segments_from_silences(silences, total)


def _wav_seconds(path: Path) -> float:
    import wave

    with wave.open(str(path), "rb") as handle:
        return handle.getnframes() / float(handle.getframerate() or 1)


def _detect_with_numpy(path: Path, *, silence_db: float, min_silence: float) -> list[Segment]:
    """Enerji tabanlı segmentasyon (ffmpeg olmadan) — saf numpy/wave."""
    try:
        import wave

        import numpy as np
    except Exception:                            # noqa: BLE001
        return []
    try:
        with wave.open(str(path), "rb") as handle:
            rate = handle.getframerate()
            channels = handle.getnchannels()
            width = handle.getsampwidth()
            raw = handle.readframes(handle.getnframes())
    except (wave.Error, OSError):
        return []
    if width != 2 or not raw:
        return []
    data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    if data.size == 0 or rate <= 0:
        return []
    hop = max(1, int(rate * 0.02))               # 20 ms pencere
    frames = data[: (data.size // hop) * hop].reshape(-1, hop)
    if frames.size == 0:
        return []
    rms = np.sqrt((frames ** 2).mean(axis=1) + 1e-12)
    db = 20.0 * np.log10(rms + 1e-12)
    # Gürültü tabanına göre eşik: sessizlik eşiği ile taban arasında
    floor = float(np.percentile(db, 10))
    peak = float(np.percentile(db, 95))
    threshold = max(silence_db, floor + 0.25 * (peak - floor))
    loud = db > threshold
    segments: list[Segment] = []
    min_len = max(1, int(round(min_silence / 0.02)))
    start_index = None
    quiet_run = 0
    for index, is_loud in enumerate(loud):
        if is_loud:
            if start_index is None:
                start_index = max(0, index - 1)
            quiet_run = 0
        else:
            quiet_run += 1
            if start_index is not None and quiet_run >= min_len:
                end_index = index - quiet_run + 1
                if end_index - start_index > 2:
                    segments.append(Segment(start_index * 0.02, end_index * 0.02))
                start_index = None
                quiet_run = 0
    if start_index is not None:
        segments.append(Segment(start_index * 0.02, len(loud) * 0.02))
    return [seg for seg in segments if seg.duration >= MIN_SPEECH]


# --------------------------------------------------------------------------- #
# Kelime zamanlaması
# --------------------------------------------------------------------------- #
@dataclass
class WordSlot:
    """Bir kelimenin görünme zamanı."""

    index: int                 # satır içi kelime indeksi
    text: str
    start: float               # görünmeye başladığı an (sesin ~120 ms önü)
    end: float                 # tamamen görünür olduğu an (= konuşma anı)
    line_index: int = 0


@dataclass
class LineTiming:
    """Bir metin satırının zamanlaması."""

    index: int
    text: str
    words: list[WordSlot] = field(default_factory=list)
    start: float = 0.0
    end: float = 0.0

    @property
    def reveal_done(self) -> float:
        return max((w.end for w in self.words), default=self.end)


@dataclass
class Timing:
    """Tüm metnin zamanlaması."""

    lines: list[LineTiming] = field(default_factory=list)
    speech_start: float = 0.0
    speech_end: float = 0.0
    has_narration: bool = False
    segments: list[Segment] = field(default_factory=list)

    @property
    def words(self) -> list[WordSlot]:
        return [w for line in self.lines for w in line.words]

    def line_at(self, t: float) -> list[LineTiming]:
        return [line for line in self.lines if line.start <= t]


def _assign_to_segments(lines: list[list[str]], segments: list[Segment]) -> list[tuple[int, int]]:
    """Her satırı bir segmente ata → ``[(segment_index, satır_başına_ağırlık), …]``.

    Konuşma segmenti sayısı satır sayısından azsa satırlar segmentlere oransal
    olarak paylaştırılır; çoksa segmentler satırlara **sırayla** dağıtılır.
    """
    count = len(lines)
    if not segments or count == 0:
        return [(-1, 0.0)] * count
    # Segmentleri içerdikleri "konuşma ağırlığı"na göre sırala (zaman sırası korunur)
    if count <= len(segments):
        # Satır başına bir segment: en uzun segmenti en uzun satıra ver
        order = sorted(range(len(segments)), key=lambda i: segments[i].start)
        chosen = [order[min(len(order) - 1, int(i * len(order) / count))]
                  for i in range(count)]
        return [(chosen[i], 0.0) for i in range(count)]
    # Satır sayısı fazla: her satırı toplam süreye oransal yerleştir
    total = sum(seg.duration for seg in segments) or 1.0
    result: list[tuple[int, float]] = []
    for i in range(count):
        position = (i + 0.5) / count
        acc = 0.0
        picked = len(segments) - 1
        for index, seg in enumerate(segments):
            acc += seg.duration / total
            if position <= acc:
                picked = index
                break
        result.append((picked, 0.0))
    return result


def word_timing(lines: list[str], *, duration: float,
                segments: list[Segment] | None = None,
                speech_start: float = 0.0, speech_end: float = 0.0,
                start_ratio: float = DEFAULT_START_RATIO,
                done_ratio: float = DEFAULT_DONE_RATIO,
                lead: float = WORD_LEAD,
                line_gap: float = 0.10) -> Timing:
    """Satırları ve kelimeleri zamanla.

    * ``segments`` verilmişse (anlatım var): her satır bir segmente eşlenir;
      aynı segmente düşen satırlar segmenti **paylaşır** (üst üste binmez).
    * Verilmemişse: tüm metin ``start_ratio`` … ``done_ratio`` aralığına
      sırayla yayılır (video süresinin ~%70'i) — satırlar art arda akar.
    """
    tokens = [tokenize(line) for line in lines]
    if len(tokens) != len(lines):
        tokens = [tokenize(line) for line in (lines or [])]
    timing = Timing(has_narration=bool(segments), segments=list(segments or []),
                    speech_start=speech_start, speech_end=speech_end)
    if not any(tokens):
        return timing

    # --- satır → zaman aralığı ---
    if segments:
        timing.speech_start = segments[0].start
        timing.speech_end = segments[-1].end
        spans = _line_spans_for_segments(tokens, segments, line_gap=line_gap)
    else:
        timing.speech_start = duration * start_ratio
        timing.speech_end = duration * done_ratio
        span = timing.speech_end - timing.speech_start
        weights = [max(1.0, sum(speech_weight(w) for w in words)) for words in tokens]
        gaps = line_gap * max(0, len(tokens) - 1)
        usable = max(0.1, span - gaps)
        total = sum(weights) or 1.0
        spans = []
        cursor = timing.speech_start
        for weight in weights:
            length = usable * weight / total
            spans.append((cursor, cursor + length))
            cursor += length + line_gap

    # --- kelime zamanları ---
    clamp = None if segments else timing.speech_end
    for line_index, (words, (start, end)) in enumerate(zip(tokens, spans)):
        if not words:
            continue
        line_obj = LineTiming(index=line_index, text=lines[line_index])
        line_obj.words = _distribute(words, line_index, start, end, lead,
                                     clamp_end=clamp)
        line_obj.start = line_obj.words[0].start
        line_obj.end = line_obj.words[-1].end
        timing.lines.append(line_obj)

    # Güvenlik: hiçbir kelime video süresini aşmasın; sıra bozulmasın
    limit = max(0.2, duration - 0.05)
    previous_end = 0.0
    for line in timing.lines:
        for word in line.words:
            word.start = max(min(word.start, limit), previous_end)
            word.end = min(max(word.start + 0.02, word.end), limit)
            previous_end = word.end
        line.start = line.words[0].start
        line.end = line.words[-1].end
    return timing


def _line_spans_for_segments(tokens: list[list[str]], segments: list[Segment], *,
                             line_gap: float = 0.10) -> list[tuple[float, float]]:
    """Her satıra bir zaman aralığı: segment ataması + paylaşım (üst üste binmez)."""
    lines_count = len(tokens)
    assignment = _assign_to_segments(tokens, segments)
    # Aynı segmente düşen satırları grupla, segmenti ağırlıklarına göre paylaş
    groups: dict[int, list[int]] = {}
    for line_index, (segment_index, _w) in enumerate(assignment):
        groups.setdefault(segment_index, []).append(line_index)

    spans: list[tuple[float, float]] = [(0.0, 0.0)] * lines_count
    for segment_index, members in groups.items():
        if segment_index < 0 or segment_index >= len(segments):
            continue
        seg = segments[segment_index]
        weights = [max(1.0, sum(speech_weight(w) for w in tokens[i])) for i in members]
        gaps = line_gap * max(0, len(members) - 1)
        usable = max(0.05, seg.duration - gaps)
        total = sum(weights) or 1.0
        cursor = seg.start
        for member, weight in zip(members, weights):
            length = usable * weight / total
            spans[member] = (cursor, cursor + length)
            cursor += length + line_gap
    # Atanamayan satırlar (güvenlik): metnin sonuna yay
    fallback_start = segments[-1].end if segments else 0.0
    for index, span in enumerate(spans):
        if span[1] <= span[0]:
            spans[index] = (fallback_start, fallback_start + 0.4)
    return spans


def _distribute(words: list[str], line_index: int, start: float, end: float,
                lead: float, *, clamp_end: float | None = None) -> list[WordSlot]:
    """Kelime listesini ``[start, end]`` aralığına ağırlıklı (hece) dağıtır."""
    weights = [speech_weight(word) for word in words]
    pauses = [trailing_pause(word) for word in words[:-1]] + [0.0]
    total_pause = sum(pauses)
    span = max(0.05, (end - start) - total_pause)
    total_weight = sum(weights) or 1.0
    slots: list[WordSlot] = []
    cursor = start
    # Satır arası boşluk: süre varsa hafif gecikme (üst üste binmesin)
    for index, (word, weight, pause) in enumerate(zip(words, weights, pauses)):
        length = span * weight / total_weight
        # Konuşma anı: kelimenin tamamen görünür olduğu an
        spoken = cursor + length
        if clamp_end is not None:
            spoken = min(spoken, clamp_end)
        word_start = max(start, spoken - lead)
        slots.append(WordSlot(index=index, text=word, start=word_start,
                              end=max(word_start + 0.02, spoken), line_index=line_index))
        cursor = spoken + pause
    return slots


def build_timing(text_spec, duration: float, *, narration_path: str = "",
                 lines: list[str] | None = None) -> Timing:
    """``TextSpec`` + süre (+ anlatım dosyası) → :class:`Timing`.

    Önizleme ve render bu fonksiyonu **paylaşır** (kullanıcı isteği).
    """
    if lines is None:
        lines = _wrapped_lines(text_spec, duration)
    segments: list[Segment] = []
    if narration_path and Path(narration_path).is_file():
        segments = detect_speech(narration_path)
        # Çok kısa/kırıntı segmentleri birleştir
        segments = _merge_close(segments)
    return word_timing(
        lines, duration=duration, segments=segments or None,
        start_ratio=float(getattr(text_spec, "body_start_ratio", DEFAULT_START_RATIO)),
        done_ratio=float(getattr(text_spec, "done_ratio", DEFAULT_DONE_RATIO)),
    )


_MERGE_GAP = 0.12


def _merge_close(segments: list[Segment], gap: float = _MERGE_GAP) -> list[Segment]:
    """Birbirine çok yakın segmentleri birleştir (kelime ortasında kopmasın)."""
    if not segments:
        return []
    merged = [Segment(segments[0].start, segments[0].end)]
    for seg in segments[1:]:
        last = merged[-1]
        if seg.start - last.end <= gap:
            last.end = max(last.end, seg.end)
        else:
            merged.append(Segment(seg.start, seg.end))
    return merged


def _wrapped_lines(text_spec, duration: float) -> list[str]:
    """Satırları gerçek düzenden al (kelime zamanları ekrandaki satırlarla eşleşsin)."""
    try:
        from .text import build_layout

        layout = build_layout(text_spec, 1080, 1920, duration)
        return [line.text for line in layout.lines]
    except Exception:                            # noqa: BLE001 - Qt/font yok
        return list(text_spec.lines())


# --------------------------------------------------------------------------- #
# Maske / kelime alfa yardımcıları (render tarafı bunları kullanır)
# --------------------------------------------------------------------------- #
def smoothstep(x: float) -> float:
    x = max(0.0, min(1.0, float(x)))
    return x * x * (3.0 - 2.0 * x)


def mask_progress(t: float, start: float, end: float) -> float:
    """0 → 1 arası maske ilerlemesi (yumuşak)."""
    if t <= start:
        return 0.0
    if t >= end:
        return 1.0
    return smoothstep((t - start) / max(1e-4, end - start))


def word_alpha(t: float, start: float, end: float) -> float:
    """Kelime kelime modunda 0 → 1 (250 ms'lik yumuşak geçiş)."""
    if t <= start:
        return 0.0
    if t >= end:
        return 1.0
    return smoothstep((t - start) / max(1e-4, end - start))


def drift_offset(t: float, start: float, end: float, pixels: float = 6.0) -> float:
    """Hafif yukarı kayma: satır belirirken ``pixels`` kadar aşağıdan gelir."""
    progress = mask_progress(t, start, end)
    return (1.0 - progress) * pixels


__all__ = [
    "VOWELS", "WORD_LEAD", "WORD_FADE", "MASK_EDGE_RATIO", "Segment", "WordSlot",
    "LineTiming", "Timing", "syllables", "tokenize", "trailing_pause", "speech_weight",
    "parse_silencedetect", "segments_from_silences", "detect_speech", "word_timing",
    "build_timing", "smoothstep", "mask_progress", "word_alpha", "drift_offset",
    "PAUSE_AFTER", "DEFAULT_START_RATIO", "DEFAULT_DONE_RATIO",
]
