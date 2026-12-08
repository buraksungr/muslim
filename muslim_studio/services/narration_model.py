"""Seslendirme (anlatım) ayarları ve metin hazırlama.

Tek yol: Gemini **``gemini-3.8-flash-tts``** ve yalnızca **Fola** sesi.
Başka TTS servisi, yerel TTS ya da yedek seslendirici YOKTUR. Model erişilemezse
video müziksiz/sessiz değil, **yalnızca müzikle** üretilir ve kullanıcıya açık
bir mesaj gösterilir.

Metin kuralları (kullanıcı isteği):

* Yalnızca **Türkçe** metin okunur.
* Ayet numarası, sure numarası, Arapça metin **okunmaz**.
* Başlık okunabilir (``İnşirah Suresi`` gibi); alt başlıktaki "(94. Sure)"
  okunmaz.
* Okunuşu bozan işaretler temizlenir (parantez içi sayılar, ``*``, ``/``,
  ayet numarası önekleri, Latin dışı alfabeler).
"""
from __future__ import annotations

import re
import hashlib
from dataclasses import dataclass, field, fields

#: Model adı — kullanıcı isteğiyle sabit (otomatik seçim YOK).
TTS_MODEL = "gemini-3.8-flash-tts"
#: Tek izinli ses.
TTS_VOICE = "Fola"
#: Sesin aranacağı genişletilmiş ses kütüphanesi sorgusu (küçük harfe çevrilir).
VOICE_SEARCH = "fola"

#: Sakin, huşu dolu, yavaş, derin ve sıcak belgesel anlatıcısı.
DEFAULT_STYLE = (
    "calm, awe-filled, slow, deep warm documentary narrator; reverent and intimate, "
    "long meaningful pauses between sentences, gentle low register, no hurry, no drama"
)

#: Giriş/çıkış payları (saniye)
LEAD_IN = 1.5
TAIL = 2.5


@dataclass
class NarrationSpec:
    """Bir videonun seslendirme ayarları."""

    enabled: bool = True
    #: Okunacak metin. Boşsa video metninden otomatik hazırlanır.
    text: str = ""
    voice: str = TTS_VOICE
    style: str = DEFAULT_STYLE
    #: Üretilen/önbelleğe alınan WAV yolu
    path: str = ""
    #: Bilgi amaçlı: sesin süresi (saniye) ve kullanılan metin
    duration: float = 0.0
    spoken_text: str = ""
    #: Yankı miktarı (0..100 %)
    echo: float = 35.0
    #: Müzik ducking (dB, negatif)
    duck_db: float = -7.0
    #: Videonun başındaki sessiz pay (sn)
    lead_in: float = LEAD_IN
    #: Sesin bitiminden sonraki kuyruk/yankı payı (sn)
    tail: float = TAIL
    #: Kullanıcı süreyi elle ayarladıysa otomatik uzatma yapılmaz
    duration_locked: bool = False
    #: Son hata (kota vb.) — kullanıcıya gösterilir; video yine üretilir
    error: str = ""
    #: Önbellek anahtarı (metin + ses + stil)
    cache_key: str = ""

    # ---------------------------------------------------------------- #
    def validate(self) -> None:
        self.voice = (self.voice or TTS_VOICE).strip() or TTS_VOICE
        self.style = (self.style or DEFAULT_STYLE).strip()
        if not self.style:
            self.style = DEFAULT_STYLE
        self.text = (self.text or "").strip()
        self.echo = max(0.0, min(100.0, float(self.echo or 0.0)))
        self.duck_db = max(-24.0, min(0.0, float(self.duck_db or 0.0)))
        self.lead_in = max(0.0, min(6.0, float(self.lead_in or 0.0)))
        self.tail = max(0.5, min(8.0, float(self.tail or TAIL)))
        self.duration = max(0.0, float(self.duration or 0.0))
        if self.path and not self.path.strip():
            self.path = ""

    @property
    def active(self) -> bool:
        """Seslendirme gerçekten kullanılacak mı?"""
        return bool(self.enabled)

    def echo_amount(self) -> float:
        return max(0.0, min(1.0, self.echo / 100.0))

    def key_for(self, text: str) -> str:
        """Önbellek anahtarı: metin + ses + stil (+ model)."""
        payload = f"{TTS_MODEL}|{self.voice}|{self.style}|{text}"
        return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @classmethod
    def from_dict(cls, data: object) -> "NarrationSpec":
        spec = cls()
        if not isinstance(data, dict):
            return spec
        known = {f.name for f in fields(cls)}
        for key, value in data.items():
            if key not in known:
                continue
            current = getattr(spec, key)
            try:
                if isinstance(current, bool):
                    setattr(spec, key, bool(value))
                elif isinstance(current, float):
                    setattr(spec, key, float(value))
                elif isinstance(current, str):
                    setattr(spec, key, str(value or ""))
            except (TypeError, ValueError):
                continue
        spec.validate()
        return spec


# --------------------------------------------------------------------------- #
# Metin hazırlama
# --------------------------------------------------------------------------- #
#: Arapça/Hintçe vb. bloklar (Arapça: 0600-06FF, Arapça Sunum: FB50-FDFF, FE70-FEFF)
_NON_LATIN = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF"
                        r"\u0590-\u05FF\u0900-\u097F\u4E00-\u9FFF]")
#: "(94. Sure)", "(94:5)", "[5]" gibi numaralı parantezler
_NUMBERED_PARENS = re.compile(r"[\(\[\{][^\)\]\}]*\d[^\)\]\}]*[\)\]\}]")
#: Satır başındaki ayet numarası: "5.", "12)", "3 -", "•"
_LINE_NUMBER = re.compile(r"^\s*(?:[•\-–—*]\s*)?\d{1,3}\s*(?:[\.\)]|[\-–—])\s*")
#: "94:5 -", "2:255 —" gibi sure:ayet önekleri
_VERSE_PREFIX = re.compile(r"^\s*\d{1,3}\s*[:\-/]\s*\d{1,3}\s*[\-–—\.:)]?\s*")
#: Okunuşu bozan simgeler
_NOISE = re.compile(r"[*_#|<>\[\]{}~^`\"“”«»]")
_MULTI_SPACE = re.compile(r"[ \t]{2,}")


def strip_arabic(text: str) -> str:
    """Arapça (ve diğer Latin dışı) blokları kaldırır."""
    return _NON_LATIN.sub(" ", text or "")


def clean_for_speech(text: str, *, keep_numbers: bool = False) -> str:
    """Metni seslendirmeye hazırlar (Türkçe, okunabilir).

    * Arapça ve diğer Latin dışı yazılar atılır.
    * Parantez içinde sayı varsa ("(94. Sure)") tamamen atılır.
    * Satır başındaki numaralandırma ("5.") atılır.
    * Çoklu boşluk ve okunmayan simgeler temizlenir.
    """
    cleaned = strip_arabic(text or "")
    lines = []
    for raw_line in re.split(r"[\r\n]+", cleaned):
        line = raw_line.strip()
        if not line:
            continue
        if not keep_numbers:
            # "94:5 - ..." (ayet numarası öneki) önce atılır
            line = _VERSE_PREFIX.sub("", line)
            # satır başındaki madde işareti + numara: "• 5.", "12)"
            line = _LINE_NUMBER.sub("", line) if _LINE_NUMBER.match(line) else line
            if _LINE_NUMBER.match(line):
                line = _LINE_NUMBER.sub("", line)
        line = _NUMBERED_PARENS.sub(" ", line)
        line = line.lstrip("•\-–—* ").strip()
        if line:
            lines.append(line)
    cleaned = " ".join(lines)
    cleaned = _NOISE.sub(" ", cleaned)
    cleaned = _MULTI_SPACE.sub(" ", cleaned)
    # Yalnızca noktalama kaldıysa at
    if not re.search(r"[A-Za-zÇĞİÖŞÜçğıöşü0-9]", cleaned):
        return ""
    return cleaned.strip(" -–—,;:")


def narration_lines(title: str, subtitle: str, body: str) -> list[str]:
    """Videoda okunacak satırlar (Türkçe; numara/Arapça yok)."""
    lines: list[str] = []
    title_clean = clean_for_speech(title)
    if title_clean:
        lines.append(title_clean)
    # Alt başlık yalnızca sayı/harf karışımı değilse okunur — "(94. Sure)"
    # temizlendikten sonra genellikle boş kalır ve okunmaz.
    sub_clean = clean_for_speech(subtitle)
    if sub_clean and not re.fullmatch(r"[\d\s\.,:;()\[\]-]+", sub_clean):
        if sub_clean.lower() not in (l.lower() for l in lines):
            lines.append(sub_clean)
    for raw in re.split(r"[\r\n]+", body or ""):
        clean = clean_for_speech(raw)
        if clean:
            lines.append(clean)
    return lines


def narration_text(title: str, subtitle: str, body: str) -> str:
    """Seslendirilecek tam metin (tek istekte okunur)."""
    return ". ".join(_strip_trailing_dots(line) for line in narration_lines(title, subtitle, body)
                     ).strip(" .") + "."


def _strip_trailing_dots(text: str) -> str:
    return text.strip().rstrip(".,;:").strip()


def split_sentences(text: str) -> list[str]:
    """Cümlelere böler (Türkçe kısaltmalara toleranslı, basit)."""
    pieces = re.split(r"(?<=[\.\!\?…])\s+", (text or "").strip())
    return [p.strip() for p in pieces if p.strip()]


# --------------------------------------------------------------------------- #
# Süre hesabı
# --------------------------------------------------------------------------- #
def duration_for(narration_seconds: float, spec: NarrationSpec) -> float:
    """Video süresi = anlatım + giriş payı + kuyruk (yankı sonu)."""
    seconds = max(0.0, float(narration_seconds or 0.0))
    return round(seconds + float(spec.lead_in) + float(spec.tail), 2)


def text_spec_for(narration_seconds: float, spec: NarrationSpec) -> dict:
    """Daktilo zamanlaması için ipuçları: (başlangıç, bitiş) oranları."""
    total = duration_for(narration_seconds, spec)
    if total <= 0:
        return {"body_start_ratio": 0.06, "done_ratio": 0.75}
    start = float(spec.lead_in) / total
    end = (float(spec.lead_in) + max(0.1, narration_seconds * 0.97)) / total
    return {
        "body_start_ratio": max(0.02, min(0.5, start)),
        "done_ratio": max(0.3, min(0.97, end)),
    }


__all__ = [
    "TTS_MODEL", "TTS_VOICE", "DEFAULT_STYLE", "LEAD_IN", "TAIL", "NarrationSpec",
    "clean_for_speech", "strip_arabic", "narration_text", "narration_lines",
    "split_sentences", "duration_for", "text_spec_for", "VOICE_SEARCH",
]
