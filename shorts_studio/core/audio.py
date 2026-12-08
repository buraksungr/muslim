"""Ambiyans/müzik karıştırma yardımcıları.

Ses yoksa video sessiz üretilir. Ses varsa 1 sn fade-in / fade-out ve
kullanıcının seçtiği ses seviyesi uygulanır. Ses kaynağı videodan kısa ise
döngüye alınır (``aloop``) ve tam süreye kırpılır.
"""
from __future__ import annotations

from pathlib import Path

AUDIO_EXTENSIONS = {
    ".mp3", ".wav", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".wma", ".aiff", ".aif",
}

# FFmpeg -filter_complex zinciri: [1:a] (ses girişi) → [aout]
#   volume  : kullanıcı ses düzeyi
#   atrim   : video süresine kırp
#   afade   : 1 sn fade-in / fade-out
#   asetpts : zaman damgalarını yeniden üret (döngülü kaynakta şart)
# {index} = ses girişinin FFmpeg indeksi (müzik varsa ambiyans 1, müzik 2 olur)
AUDIO_PIPELINE = (
    "[{index}:a]volume={volume},"
    "atrim=0:{duration},"
    "afade=t=in:st=0:d={fade_in},"
    "afade=t=out:st={fade_out_start}:d={fade_out},"
    "asetpts=N/SR/TB[aout]"
)


def is_audio_file(path: str | Path | None) -> bool:
    if not path:
        return False
    p = Path(path)
    return p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS


def normalize_loop_flag(loop: bool) -> str:
    return "-stream_loop -1" if loop else ""


def validate_audio(path: str | Path | None) -> tuple[bool, str]:
    """Ses dosyasını hızlıca doğrular (uzantı + boyut)."""
    if not path:
        return False, "Ses dosyası seçilmedi."
    p = Path(path)
    if not p.exists():
        return False, f"Ses dosyası bulunamadı: {p.name}"
    if p.suffix.lower() not in AUDIO_EXTENSIONS:
        return False, f"Desteklenmeyen ses biçimi: {p.suffix}"
    if p.stat().st_size < 1024:
        return False, "Ses dosyası çok küçük / bozuk görünüyor."
    return True, ""
