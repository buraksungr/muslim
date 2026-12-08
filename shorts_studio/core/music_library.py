"""Üretilen / içe aktarılan müziklerin kütüphanesi.

Dosyalar ``%APPDATA%\\ShortsStudio\\music\\`` altında tutulur (program klasörüne
yazılmaz). Her müzik için isim, makam, seed, süre ve kaynak bir JSON dizininde
saklanır; böylece arayüzde listelenip **tekrar kullanılabilir**.

Dosya adları okunabilir: ``huseyni-seed94-sakin-17s-<kısa>.wav``.
"""
from __future__ import annotations

import json
import re
import time
import unicodedata
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path


def music_dir() -> Path:
    from ..config import app_home

    path = app_home() / "music"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _catalog_path() -> Path:
    return music_dir() / "catalog.json"


def slugify(text: str, max_len: int = 40) -> str:
    """Türkçe karakterleri ASCII'ye indirip dosya adı üretir."""
    text = unicodedata.normalize("NFKD", text or "")
    text = text.replace("ı", "i").replace("İ", "I").replace("ş", "s").replace("Ş", "S")
    text = text.replace("ğ", "g").replace("Ğ", "G").replace("ç", "c").replace("Ç", "C")
    text = text.replace("ö", "o").replace("Ö", "O").replace("ü", "u").replace("Ü", "U")
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return (text or "muzik")[:max_len]


@dataclass
class MusicTrack:
    """Kütüphanedeki tek bir müzik."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    title: str = ""
    filename: str = ""
    source: str = "builtin"          # builtin | ai | file
    maqam: str = ""
    seed: int = 0
    mood: str = ""
    duration: float = 0.0
    sample_rate: int = 48000
    created: float = field(default_factory=time.time)
    note: str = ""

    @property
    def path(self) -> Path:
        return music_dir() / self.filename

    @property
    def exists(self) -> bool:
        return bool(self.filename) and self.path.is_file()

    def label(self) -> str:
        """Arayüz listesinde görünen satır."""
        bits = [self.title or self.filename]
        if self.maqam:
            bits.append(self.maqam.capitalize())
        if self.seed:
            bits.append(f"seed {self.seed}")
        if self.duration:
            bits.append(f"{self.duration:.0f} sn")
        return " · ".join(bits)

    def describe(self) -> str:
        """Sidecar (.txt) için kaynak açıklaması."""
        if self.source == "builtin":
            return f"yerleşik üretim (telifsiz) — {self.maqam or 'makam'}, seed {self.seed}"
        if self.source == "ai":
            return "Lyria RealTime (yapay zekâ, deneysel)"
        return self.title or self.filename

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "MusicTrack":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in (data or {}).items() if k in known})


# --------------------------------------------------------------------------- #
# Dizin (catalog.json)
# --------------------------------------------------------------------------- #
def load_catalog() -> list[MusicTrack]:
    path = _catalog_path()
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = raw.get("tracks") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []
    tracks = [MusicTrack.from_dict(item) for item in items if isinstance(item, dict)]
    # Var olmayan dosyaları listeleme
    return [t for t in tracks if t.exists]


def save_catalog(tracks: list[MusicTrack]) -> None:
    path = _catalog_path()
    payload = {"schema": 1, "tracks": [t.to_dict() for t in tracks]}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def add_track(track: MusicTrack) -> MusicTrack:
    """Dizine ekler (aynı id varsa günceller)."""
    tracks = [t for t in load_catalog() if t.id != track.id]
    tracks.insert(0, track)
    save_catalog(tracks)
    return track


def remove_track(track_id: str, *, delete_file: bool = True) -> None:
    tracks = load_catalog()
    kept: list[MusicTrack] = []
    for track in tracks:
        if track.id == track_id:
            if delete_file and track.exists:
                try:
                    track.path.unlink()
                except OSError:
                    pass
        else:
            kept.append(track)
    save_catalog(kept)


def unique_filename(base: str, suffix: str = ".wav") -> str:
    name = f"{slugify(base)}{suffix}"
    path = music_dir() / name
    if not path.exists():
        return name
    return f"{slugify(base)}-{uuid.uuid4().hex[:4]}{suffix}"


# --------------------------------------------------------------------------- #
# Yazma
# --------------------------------------------------------------------------- #
def write_wav(path: Path, audio, sample_rate: int) -> None:
    """Stereo float32 diziyi 16-bit PCM WAV olarak yazar (ses kütüphaneleri gerekmez)."""
    import wave

    import numpy as np

    data = np.asarray(audio, dtype=np.float32)
    if data.ndim == 1:
        data = np.stack([data, data], axis=1)
    if data.shape[1] != 2:
        data = np.repeat(data[:, :1], 2, axis=1)
    pcm = np.clip(data, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(int(sample_rate))
        handle.writeframes(pcm.tobytes())


def save_generated(audio, sample_rate: int, *, spec, title: str = "") -> MusicTrack:
    """Üretilen müziği kütüphaneye yazar ve dizine ekler."""
    from .music_model import MAQAMS, MOODS

    maqam = MAQAMS.get(spec.maqam)
    mood = MOODS.get(spec.mood, {})
    duration = len(audio) / float(sample_rate or 48000)
    name = title or f"{maqam.name if maqam else spec.maqam} {mood.get('label', '')}".strip()
    base = f"{spec.maqam or 'makam'}-seed{spec.seed}-{spec.mood}-{duration:.0f}s"
    filename = unique_filename(base)
    path = music_dir() / filename
    write_wav(path, audio, sample_rate)
    track = MusicTrack(
        title=name or "Yerleşik müzik", filename=filename, source="builtin",
        maqam=maqam.name if maqam else spec.maqam, seed=int(spec.seed),
        mood=mood.get("label", ""), duration=round(duration, 2),
        sample_rate=int(sample_rate or 48000),
    )
    return add_track(track)


def save_ai_audio(audio, sample_rate: int, *, prompt: str = "",
                  duration: float = 0.0) -> MusicTrack:
    """Lyria çıktısını kütüphaneye yazar."""
    filename = unique_filename(f"lyria-{int(time.time())}")
    path = music_dir() / filename
    write_wav(path, audio, sample_rate)
    track = MusicTrack(
        title="Lyria RealTime", filename=filename, source="ai",
        duration=round(duration or (len(audio) / float(sample_rate or 48000)), 2),
        sample_rate=int(sample_rate or 48000), note=prompt[:200],
    )
    return add_track(track)


def import_file(source: str | Path) -> MusicTrack:
    """Kullanıcı dosyasını kütüphaneye kopyalar (telif sorumluluğu kullanıcıda)."""
    import shutil

    src = Path(source)
    if not src.is_file():
        raise FileNotFoundError(f"Dosya bulunamadı: {src}")
    suffix = src.suffix.lower()
    filename = unique_filename(src.stem, suffix=suffix)
    target = music_dir() / filename
    shutil.copy2(src, target)
    track = MusicTrack(
        title=src.stem, filename=filename, source="file",
        duration=0.0, note="Kullanıcı dosyası — telif sorumluluğu kullanıcıda",
    )
    return add_track(track)
