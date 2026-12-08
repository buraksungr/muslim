"""Türkçe meal: api.alquran.cloud (anahtarsız, ücretsiz).

Kutsal metin hiçbir zaman bir LLM ile ÜRETİLMEZ; yalnızca bu API'den indirilir
ve kullanıcı düzenleyip onaylar.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import requests

BASE_URL = "https://api.alquran.cloud/v1"

# alquran.cloud üzerindeki Türkçe mealler (anahtar yok)
TURKISH_EDITIONS = {
    "tr.diyanet": "Diyanet İşleri (Türkçe)",
    "tr.ates": "Süleyman Ateş",
    "tr.bulac": "Ali Bulaç",
    "tr.ozturk": "Yaşar Nuri Öztürk",
    "tr.vakfi": "Diyanet Vakfı",
    "tr.yazir": "Elmalılı Hamdi Yazır",
    "tr.erhan": "Erhan Aktaş",
}


class QuranError(RuntimeError):
    """Meal indirilemedi (ağ, doğrulama veya API hatası)."""


@dataclass
class Ayah:
    number: int          # surah içindeki numara
    text: str

    def to_dict(self) -> dict:
        return {"number": self.number, "text": self.text}


@dataclass
class Surah:
    number: int
    name: str                 # Arapça ad
    turkish_name: str          # "İnşirah"
    english_name: str
    revelation: str
    ayahs: list[Ayah] = field(default_factory=list)
    edition: str = "tr.diyanet"

    @property
    def title(self) -> str:
        return f"{self.turkish_name} Suresi"

    @property
    def subtitle(self) -> str:
        return f"({self.number}. Sure)"

    def text_for_range(self, start: int = 1, end: int | None = None) -> str:
        """Seçilen ayah aralığını (1 tabanlı, dahil) tek metin olarak döndürür."""
        end = len(self.ayahs) if end is None else end
        chosen = [a for a in self.ayahs if start <= a.number <= end]
        return "\n".join(a.text.strip() for a in chosen)


def _turkish_name_from_english(english: str) -> str:
    mapping = {
        "Al-Faatiha": "Fâtiha", "Al-Fatiha": "Fâtiha", "Al-Ikhlaas": "İhlâs",
        "Al-Falaq": "Felak", "An-Naas": "Nâs", "Al-Asr": "Asr", "Ad-Dhuha": "Duhâ",
        "Ash-Sharh": "İnşirah", "Al-Inshirah": "İnşirah", "At-Tin": "Tîn",
        "Al-Alaq": "Alak", "Al-Qadr": "Kadir", "Al-Kawthar": "Kevser",
        "Al-Kaafiroon": "Kâfirûn", "An-Nasr": "Nasr", "Al-Masad": "Tebbet",
        "Al-Maun": "Mâûn", "Quraysh": "Kureyş", "Al-Fil": "Fil", "Al-Humaza": "Hümeze",
        "Al-Asr": "Asr", "Al-Kahf": "Kehf", "Yaseen": "Yâsîn", "Yasin": "Yâsîn",
        "Ar-Rahman": "Rahmân", "Al-Mulk": "Mülk",
    }
    if english in mapping:
        return mapping[english]
    # "Al-Insyirah" gibi bilinmeyenler için: tireyi kaldır, baş harfi büyüt
    name = english.replace("Al-", "").replace("An-", "").replace("Ash-", "").replace("At-", "")
    name = name.replace("Ar-", "").replace("Ad-", "").replace("As-", "").replace("-", " ")
    return name.strip().title()


def fetch_surah(number: int, edition: str = "tr.diyanet",
                session: requests.Session | None = None, timeout: float = 25.0) -> Surah:
    """Surah numarasını (1..114) Türkçe mealle indirir."""
    if not 1 <= int(number) <= 114:
        raise QuranError("Sure numarası 1 ile 114 arasında olmalı.")
    if edition not in TURKISH_EDITIONS:
        edition = "tr.diyanet"
    url = f"{BASE_URL}/surah/{int(number)}/{edition}"
    sess = session or requests.Session()
    try:
        resp = sess.get(url, timeout=timeout, headers={"User-Agent": "MuslimStudio/1.0"})
    except requests.exceptions.Timeout:
        raise QuranError("api.alquran.cloud zaman aşımına uğradı. İnternetinizi kontrol edin.")
    except requests.exceptions.RequestException as exc:
        raise QuranError(f"Meal indirilemedi (bağlantı hatası): {exc.__class__.__name__}")
    if resp.status_code != 200:
        raise QuranError(f"api.alquran.cloud HTTP {resp.status_code} döndürdü.")
    try:
        payload = resp.json()
    except ValueError:
        raise QuranError("API yanıtı okunamadı (geçersiz JSON).")
    if not payload.get("status"):
        raise QuranError("API hata döndürdü: " + str(payload.get("data", ""))[:160])
    data = payload.get("data") or {}
    ayahs = [
        Ayah(number=int(a.get("numberInSurah", i + 1)), text=str(a.get("text", "")).strip())
        for i, a in enumerate(data.get("ayahs", []))
    ]
    if not ayahs:
        raise QuranError("Seçilen meal için ayet bulunamadı (bu sürüm mevcut olmayabilir).")
    english = str(data.get("englishName", "")).strip()
    return Surah(
        number=int(data.get("number", number)),
        name=str(data.get("name", "")),
        turkish_name=_turkish_name_from_english(english),
        english_name=english,
        revelation=str(data.get("revelationType", "")),
        ayahs=ayahs,
        edition=edition,
    )


def fetch_surah_list(timeout: float = 20.0) -> list[dict]:
    """Sure listesi (numara + ad). Ağ yoksa boş liste döner."""
    try:
        resp = requests.get(f"{BASE_URL}/surah", timeout=timeout,
                            headers={"User-Agent": "MuslimStudio/1.0"})
        data = resp.json().get("data") or []
        return [{"number": int(s["number"]), "name": str(s.get("englishName", "")),
                 "turkish": _turkish_name_from_english(str(s.get("englishName", "")))}
                for s in data if isinstance(s, dict) and "number" in s]
    except (requests.RequestException, ValueError, KeyError):
        return []
