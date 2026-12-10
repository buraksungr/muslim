"""Telifsiz müzik arama: **Openverse** (anahtarsız) + **Freesound** (ücretsiz anahtar).

Kullanıcı isteği
----------------
* Sorgular: sufi, ney, oud, ambient islamic, meditation, middle eastern, spiritual
* "instrumental / no vocals" tercih edilir.
* **Katı lisans filtresi**: yalnızca

  - **CC0 / Public Domain** → atıf gerekmez
  - **CC-BY** → atıf gerekir; indirince yanına otomatik ``.txt`` (başlık, sanatçı,
    lisans, bağlantı) yazılır.

  **NC (ticari olmayan), ND (türetilemez), paid** sonuçlar **tamamen çıkarılır**.
* Jamendo / Pixabay **kullanılmaz**.
* Ağ yoksa / yer yoksa / sonuç yoksa → yerleşik üreticiye düşülür (çağıran karar verir).
* UI sırası: Telifsiz müzik bul → Yerleşik üretici → Lyria (deneysel) →
  Kendi dosyam → Müzik yok.
* Kullanıcıya not: lisans ve Content ID sorumluluğu kullanıcıdadır.

API biçimleri (savunmacı ayrıştırma — alanlar eksik/bozuk olabilir):

* Openverse: ``GET https://api.openverse.org/v1/audio/?q=..&license=cc0,pdm,by``
  → ``{"results": [{"title","creator","duration" (ms),"license","license_version",
  "foreign_landing_url","url","filesize"}]}``
* Freesound: ``GET https://freesound.org/apiv2/search/text/?query=..&token=..
  &fields=id,name,username,duration,license,previews``
  → ``{"results": [{"name","username","duration" (sn),"license","previews":{...}}]}``
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import requests

OPENVERSE_URL = "https://api.openverse.org/v1/audio/"
FREESOUND_URL = "https://freesound.org/apiv2/search/text/"
USER_AGENT = "MuslimStudio/1.2 (royalty-free music search)"

#: Varsayılan arama sorguları — **öncelik sırası** (kullanıcı isteği):
#: önce enstrümantal/tasavvufi tınılar, sonra genel ambiyans.
DEFAULT_QUERIES = (
    "ney",
    "sufi",
    "ambient",
    "meditation",
    "oud",
    "handpan",
    "drone",
    "middle eastern instrumental",
    "spiritual instrumental",
)

#: Elenen sonuç sözcükleri (başlık / etiket / açıklama içinde geçerse).
#: Kullanıcı isteğiyle birebir; **vokal, konuşma, ezan, ilahi, ders** vb. istenmez.
EXCLUDED_TERMS = (
    # ezan / ibadet çağrısı
    "call to prayer", "adhan", "azan", "ezan", "salah", "salat",
    # konuşma / ders / sohbet
    "speaking", "speech", "talk", "lecture", "sermon", "interview", "podcast",
    "sohbet", "vaaz", "konuşma",
    # kıraat / Kur'an
    "recitation", "quran", "quraan", "tilawat", "dua", "dua'",
    # vokal müzik
    "vocal", "voice", "chant", "singing", "song", "lyrics", "a cappella",
    "nasheed", "ilahi", "sözlü",
    # ses efekti / zamanlayıcı
    "sfx", "sound effect", "timer", "alarm", "buzzer",
)
#: Geriye dönük ad (eski testler/çağrılar): aynı liste.
VOCAL_HINTS = EXCLUDED_TERMS

#: Süre süzgeci (saniye): 30 sn altı ve süresi **bilinmeyen** parçalar elenir.
MIN_DURATION = 30.0
#: Tercih edilen üst sınır: 15 dk üstü elenmez ama geriye düşer.
PREFERRED_MAX_DURATION = 15 * 60.0
#: Amaçlanan döngü uzunluğu (sıralamada ideal süre)
IDEAL_LOOP_SECONDS = 90.0
#: İzinli lisans kodları (Openverse biçimi)
ALLOWED_LICENSES = ("cc0", "pdm", "by")
#: Yasak lisans kodları (NC/ND ve "sampling plus" gibi)
BLOCKED_LICENSE_PARTS = ("nc", "nd", "sampling", "plus", "noncommercial", "noderiv")

#: İndirme üst sınırı (bayt) — disk dolmasın
MAX_DOWNLOAD_BYTES = 40 * 1024 * 1024
#: Disk için asgari boş alan (bayt)
MIN_FREE_BYTES = 200 * 1024 * 1024


class MusicSearchError(RuntimeError):
    """Arama/indirme başarısız (ağ, lisans, yer...)."""

    def __init__(self, message: str, *, kind: str = "error"):
        super().__init__(message)
        #: ``network`` | ``empty`` | ``license`` | ``space`` | ``auth`` | ``other``
        self.kind = kind


@dataclass
class AudioResult:
    """Arama sonucu (tek parça)."""

    source: str                       # "openverse" | "freesound"
    id: str = ""
    title: str = ""
    artist: str = ""
    duration: float = 0.0             # saniye
    license: str = ""                 # "cc0" | "pdm" | "by"
    license_version: str = ""
    license_url: str = ""
    page_url: str = ""
    audio_url: str = ""
    filesize: int = 0
    genres: list = field(default_factory=list)
    requires_attribution: bool = False

    # ---------------------------------------------------------------- #
    def key(self) -> str:
        return f"{self.source}:{self.id or self.audio_url}"

    def label(self) -> str:
        minutes = int(self.duration) // 60
        seconds = int(self.duration) % 60
        bits = [self.title or "Adsız", self.artist or "Bilinmeyen"]
        bits.append(f"{minutes}:{seconds:02d}")
        bits.append(self.license_label())
        return " · ".join(bits)

    def license_label(self) -> str:
        code = (self.license or "").lower()
        mapping = {"cc0": "CC0", "pdm": "Kamu malı", "by": "CC BY"}
        label = mapping.get(code, code.upper() or "?")
        if self.license_version and code == "by":
            label += f" {self.license_version}"
        return label

    def attribution_text(self) -> str:
        """Yan dosya (``.txt``) içeriği — CC-BY için zorunlu atıf."""
        link = self.page_url or self.audio_url
        license_url = self.license_url or {
            "cc0": "https://creativecommons.org/publicdomain/zero/1.0/",
            "pdm": "https://creativecommons.org/publicdomain/mark/1.0/",
            "by": "https://creativecommons.org/licenses/by/4.0/",
        }.get((self.license or "").lower(), "")
        lines = [
            "MÜZİK ATIF BİLGİSİ (CC BY)",
            "",
            f"Eser: {self.title or 'Adsız'}",
            f"Sanatçı: {self.artist or 'Bilinmeyen'}",
            f"Lisans: {self.license_label()}",
        ]
        if license_url:
            lines.append(f"Lisans bağlantısı: {license_url}")
        if link:
            lines.append(f"Kaynak: {link}")
        lines += [
            "",
            "Bu eser Creative Commons Atıf (CC BY) koşuluyla kullanılmıştır.",
            "Videoyu yayınlarken bu atfı açıklama alanına ekleyin.",
            "",
            "Lisans uygunluğu ve Content ID sorumluluğu kullanıcıya aittir.",
        ]
        return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- #
# Lisans filtresi (saf fonksiyonlar → test edilebilir)
# --------------------------------------------------------------------------- #
def normalize_license(value: str) -> str:
    """Lisans alanını tek biçime indirger: ``cc0`` | ``pdm`` | ``by`` | diğer."""
    raw = (value or "").strip().lower().replace("_", "-").replace(" ", "-")
    if not raw:
        return ""
    if raw in ("cc0", "cc-0", "zero", "publicdomainzero"):
        return "cc0"
    if raw in ("pdm", "pd", "publicdomain", "public-domain", "mark"):
        return "pdm"
    if raw in ("by", "cc-by", "attribution", "ccby"):
        return "by"
    # "cc-by-4.0" gibi ekler
    if raw.startswith("cc-by-") or raw.startswith("by-"):
        # NC/ND ekleri burada yakalanır
        if any(part in raw for part in BLOCKED_LICENSE_PARTS):
            return raw
        return "by"
    return raw


def license_is_allowed(license_code: str, license_url: str = "") -> bool:
    """Yalnızca CC0 / PD / CC-BY kabul; NC, ND, paid **reddedilir**."""
    text = f"{license_code or ''} {license_url or ''}".lower()
    if "publicdomain/zero" in text or "publicdomain/mark" in text:
        return True
    if "creativecommons.org/licenses/by/" in text:
        return True
    if any(part in text for part in BLOCKED_LICENSE_PARTS):
        return False
    return normalize_license(license_code) in ALLOWED_LICENSES


def _haystack(title: str, tags: list | None = None, description: str = "") -> str:
    """Arama/eleme için normalize edilmiş metin: başlık + etiket + açıklama."""
    parts = [title or "", description or ""] + [str(tag or "") for tag in (tags or [])]
    text = " ".join(parts).lower()
    # Tire/alt çizgi/noktalama sözcükleri bölmesin: "sound-effect" → "sound effect"
    text = re.sub(r"[-_/|]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return f" {text} "


def matches_excluded(text: str) -> str:
    """Yasak sözcüklerden **eşleşeni** döndürür (yoksa boş)."""
    haystack = _haystack(text)
    for term in EXCLUDED_TERMS:
        needle = f" {term} "
        if needle in haystack or (len(term) > 3 and f"{term}s " in haystack):
            return term
    return ""


def is_excluded(title: str, tags: list | None = None, description: str = "") -> bool:
    return bool(matches_excluded(_haystack(title, tags, description)))


def looks_instrumental(title: str, genres: list | None = None) -> bool:
    """Vokal/konuşma ipucu yoksa ``True`` (başlık + etiket)."""
    return not is_excluded(title, genres)


def duration_ok(duration: float) -> bool:
    """30 sn altı **ve** süresi bilinmeyen (0:00) parçalar kabul edilmez."""
    return duration >= MIN_DURATION


def relevance_score(result: "AudioResult", query: str = "") -> float:
    """Sorgu alaka puanı (0–1): başlık/etiket eşleşmesi + enstrüman ipuçları."""
    text = _haystack(result.title, result.genres)
    score = 0.0
    words = [w for w in re.split(r"\s+", (query or "").lower()) if len(w) > 2]
    for word in words:
        if f" {word} " in text or f" {word}s " in text:
            score += 0.5
    # Enstrümantal/tasavvufi ipuçları ek puan (sıralamada öne çıkar)
    for hint in ("ney", "oud", "sufi", "handpan", "drone", "ambient", "meditation",
                 "instrumental", "spiritual"):
        if f" {hint} " in text or f" {hint}s " in text:
            score += 0.25
    return min(score, 2.0)


def duration_score(duration: float) -> float:
    """Süre tercihi: 30 sn–15 dk **tam** puan; döngü için ~90 sn ideal.

    15 dk üstü elenmez ama puanı düşer (uzun parçalar kesmek gerekir).
    """
    if duration < MIN_DURATION:
        return 0.0
    if duration > PREFERRED_MAX_DURATION:
        return 0.2
    # 90 sn civarı en iyi; 30 sn ve 15 dk uçlarında daha düşük.
    span = max(duration - IDEAL_LOOP_SECONDS, 0.0) if duration > IDEAL_LOOP_SECONDS \
        else max(IDEAL_LOOP_SECONDS - duration, 0.0)
    return max(0.4, 1.0 - span / PREFERRED_MAX_DURATION)


def filter_result(item: "AudioResult") -> bool:
    """Sonuç **tutulmalı** mı? (eleme sözcükleri, süre, lisans)"""
    if not license_is_allowed(item.license, item.license_url):
        return False
    if is_excluded(item.title, item.genres):
        return False
    return duration_ok(item.duration)


def filter_results(results: list["AudioResult"]) -> list["AudioResult"]:
    """Sağlayıcıdan gelen her şeyi tek yerden geçirir (savunmalı)."""
    return [item for item in results if filter_result(item)]


def rank_results(results: list["AudioResult"], query: str = "") -> list["AudioResult"]:
    """Alaka + süre + lisans sırasına göre **kararlı** sıralama.

    Lisans önce (CC0/PD atıf gerektirmez), sonra alaka, sonra süre uygunluğu.
    """
    order = {"cc0": 0, "pdm": 0, "by": 1}

    def key(item: "AudioResult") -> tuple:
        return (order.get(item.license, 2),
                -relevance_score(item, query),
                -duration_score(item.duration),
                item.title.lower())

    return sorted(results, key=key)


def _seconds(value) -> float:
    """Süre alanı ms veya sn olabilir → saniye."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number <= 0:
        return 0.0
    return number / 1000.0 if number > 600 else number


def parse_openverse(payload: object) -> list[AudioResult]:
    """Openverse yanıtını filtrelenmiş ``AudioResult`` listesine çevirir."""
    results: list[AudioResult] = []
    items = []
    if isinstance(payload, dict):
        value = payload.get("results")
        if isinstance(value, list):
            items = value
    elif isinstance(payload, list):
        items = payload
    for item in items:
        if not isinstance(item, dict):
            continue
        code = normalize_license(str(item.get("license") or ""))
        license_url = str(item.get("license_url") or "")
        if not license_is_allowed(code, license_url):
            continue
        audio_url = str(item.get("url") or "")
        if not audio_url.startswith("http"):
            continue
        title = str(item.get("title") or "").strip()
        genres = item.get("genres") or []
        if isinstance(genres, str):
            genres = [genres]
        genres = [str(g) for g in genres if g]
        description = str(item.get("description") or "")
        raw_tags = item.get("tags")
        if isinstance(raw_tags, list):
            tag_names = [str(t.get("name") if isinstance(t, dict) else t)
                         for t in raw_tags]
        else:
            tag_names = [str(raw_tags or "")]
        duration = _seconds(item.get("duration"))
        # Eleme: konuşma/ezan/vokal/ses efekti + 30 sn altı ya da süresi bilinmeyen
        if is_excluded(title, genres + tag_names, description):
            continue
        if not duration_ok(duration):
            continue
        results.append(AudioResult(
            source="openverse",
            id=str(item.get("id") or ""),
            title=title,
            artist=str(item.get("creator") or "").strip(),
            duration=duration,
            license=code,
            license_version=str(item.get("license_version") or ""),
            license_url=license_url,
            page_url=str(item.get("foreign_landing_url") or ""),
            audio_url=audio_url,
            filesize=int(item.get("filesize") or 0),
            genres=genres[:6],
        ))
        results[-1].requires_attribution = code == "by"
    return results


def parse_freesound(payload: object) -> list[AudioResult]:
    """Freesound yanıtını (CC0/CC-BY) ``AudioResult`` listesine çevirir."""
    results: list[AudioResult] = []
    items = []
    if isinstance(payload, dict):
        value = payload.get("results")
        if isinstance(value, list):
            items = value
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_license = str(item.get("license") or "")
        lowered = raw_license.lower()
        if "zero" in lowered or "public domain" in lowered:
            code = "cc0"
        elif "attribution" in lowered and "noncommercial" not in lowered:
            code = "by"
        else:
            continue                            # NC / sampling+ / bilinmeyen → at
        previews = item.get("previews") or {}
        audio_url = ""
        if isinstance(previews, dict):
            for key in ("preview-hq-mp3", "preview-lq-mp3", "preview-hq-ogg", "preview-lq-ogg"):
                candidate = previews.get(key)
                if isinstance(candidate, str) and candidate.startswith("http"):
                    audio_url = candidate
                    break
        if not audio_url:
            continue
        title = str(item.get("name") or "").strip()
        tags = item.get("tags") or []
        if isinstance(tags, str):
            tags = [tags]
        tag_names = [str(t) for t in tags if t]
        description = str(item.get("description") or "")
        duration = _seconds(item.get("duration"))
        # Eleme: konuşma/ezan/vokal/ses efekti + 30 sn altı ya da süresi bilinmeyen
        if is_excluded(title, tag_names, description):
            continue
        if not duration_ok(duration):
            continue
        results.append(AudioResult(
            source="freesound",
            id=str(item.get("id") or ""),
            title=title,
            artist=str(item.get("username") or "").strip(),
            duration=duration,
            license=code,
            license_version="4.0" if code == "by" else "",
            license_url=("https://creativecommons.org/publicdomain/zero/1.0/" if code == "cc0"
                         else "https://creativecommons.org/licenses/by/4.0/"),
            page_url=f"https://freesound.org/s/{item.get('id')}/" if item.get("id") else "",
            audio_url=audio_url,
            filesize=int(item.get("filesize") or 0),
        ))
        results[-1].requires_attribution = code == "by"
    return results


# --------------------------------------------------------------------------- #
# Arama
# --------------------------------------------------------------------------- #
def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    return session


def search_openverse(query: str, *, limit: int = 12, session: requests.Session | None = None,
                     timeout: float = 20.0) -> list[AudioResult]:
    """Openverse'te tek sorgu (anahtarsız)."""
    session = session or _session()
    params = {
        "q": query,
        "page_size": max(1, min(50, limit)),
        "license": ",".join(ALLOWED_LICENSES),
        "category": "music",
    }
    try:
        response = session.get(OPENVERSE_URL, params=params, timeout=timeout)
    except requests.exceptions.RequestException as exc:
        raise MusicSearchError(
            f"Telifsiz müzik araması başarısız (ağ): {exc.__class__.__name__}",
            kind="network") from None
    if response.status_code == 429:
        raise MusicSearchError(
            "Openverse istek sınırına takıldı; bir dakika sonra yeniden deneyin.",
            kind="network")
    if response.status_code != 200:
        raise MusicSearchError(f"Openverse hatası (HTTP {response.status_code}).", kind="other")
    try:
        payload = response.json()
    except (ValueError, TypeError):
        raise MusicSearchError("Openverse yanıtı okunamadı.", kind="other") from None
    return parse_openverse(payload)


def search_freesound(query: str, api_key: str, *, limit: int = 12,
                     session: requests.Session | None = None,
                     timeout: float = 20.0) -> list[AudioResult]:
    """Freesound'da tek sorgu (ücretsiz anahtar gerekir)."""
    if not (api_key or "").strip():
        raise MusicSearchError("Freesound anahtarı girilmemiş.", kind="auth")
    session = session or _session()
    params = {
        "query": query,
        "token": api_key.strip(),
        "fields": "id,name,username,duration,license,previews,filesize,tags,description",
        "page_size": max(1, min(50, limit)),
        "filter": 'license:("Creative Commons 0" OR "Attribution")',
    }
    try:
        response = session.get(FREESOUND_URL, params=params, timeout=timeout)
    except requests.exceptions.RequestException as exc:
        raise MusicSearchError(
            f"Freesound araması başarısız (ağ): {exc.__class__.__name__}",
            kind="network") from None
    if response.status_code in (401, 403):
        raise MusicSearchError("Freesound anahtarı geçersiz.", kind="auth")
    if response.status_code != 200:
        raise MusicSearchError(f"Freesound hatası (HTTP {response.status_code}).", kind="other")
    try:
        payload = response.json()
    except (ValueError, TypeError):
        raise MusicSearchError("Freesound yanıtı okunamadı.", kind="other") from None
    return parse_freesound(payload)


def search_all(queries: tuple | list = DEFAULT_QUERIES, *, freesound_key: str = "",
               per_query: int = 6, limit: int = 30,
               session: requests.Session | None = None) -> tuple[list[AudioResult], list[str]]:
    """Tüm sorguları dener → (sonuçlar, uyarılar).

    Ağ hataları tek tek yutulur (uyarı olarak döner); hiç sonuç yoksa
    ``MusicSearchError(kind="empty")``.
    """
    session = session or _session()
    results: list[AudioResult] = []
    warnings: list[str] = []
    seen: set[str] = set()
    for query in queries:
        for provider, call in (
            ("openverse", lambda: search_openverse(query, limit=per_query, session=session)),
            ("freesound", (lambda: search_freesound(query, freesound_key, limit=per_query,
                                                    session=session))
             if freesound_key else None),
        ):
            if call is None:
                continue
            try:
                found = call()
            except MusicSearchError as exc:
                if exc.kind == "auth":
                    warnings.append("Freesound anahtarı geçersiz — yalnızca Openverse kullanıldı.")
                    if freesound_key:
                        # anahtarı bir daha denemeyelim
                        session.headers["X-Skip-Freesound"] = "1"
                        freesound_key = ""
                elif exc.kind != "empty":
                    warnings.append(f"{provider} ({query}): {exc}")
                continue
            for item in found:
                if item.key() in seen:
                    continue
                seen.add(item.key())
                results.append(item)
        if len(results) >= limit:
            break
    if not results:
        raise MusicSearchError(
            "Telifsiz müzik bulunamadı (ağ yok ya da uygun lisanslı sonuç yok). "
            "Yerleşik üretici kullanılabilir.", kind="empty")
    # Sıralama: lisans (CC0/PD önce) → **alaka** → **süre uygunluğu**.
    # Kısa parçalar döngüyle uzatılır; uzun parçalar kesilir.
    kept = filter_results(results)
    if not kept:
        raise MusicSearchError(
            "Telifsiz müzik bulunamadı (yalnızca konuşma/ezan/kısa sonuçlar geldi). "
            "Yerleşik üretici kullanılabilir.", kind="empty")
    ranked = rank_results(kept, " ".join(queries) if isinstance(queries, (list, tuple)) else "")
    return ranked[:limit], warnings


# --------------------------------------------------------------------------- #
# İndirme
# --------------------------------------------------------------------------- #
def free_space(path: Path) -> int:
    try:
        stat = os.statvfs(str(path))
        return int(stat.f_bavail * stat.f_frsize)
    except (AttributeError, OSError):
        try:
            import shutil

            return int(shutil.disk_usage(str(path)).free)
        except OSError:
            return MIN_FREE_BYTES


def safe_filename(text: str, suffix: str = ".mp3", max_len: int = 60) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9ğüşıöçĞÜŞİÖÇ\- ]+", "", text or "").strip()
    cleaned = re.sub(r"\s+", "-", cleaned).lower() or "muzik"
    return cleaned[:max_len] + suffix


def download(result: AudioResult, target_dir: str | Path, *,
             session: requests.Session | None = None, timeout: float = 60.0) -> Path:
    """Parçayı indirir; yer yoksa/çok büyükse hata verir."""
    folder = Path(target_dir)
    folder.mkdir(parents=True, exist_ok=True)
    if free_space(folder) < MIN_FREE_BYTES:
        raise MusicSearchError("Diskte yeterli boş alan yok (≥200 MB gerekli).",
                               kind="space")
    suffix = Path(result.audio_url.split("?")[0]).suffix.lower() or ".mp3"
    if suffix not in (".mp3", ".ogg", ".wav", ".m4a", ".flac", ".opus"):
        suffix = ".mp3"
    name = f"{result.source}-{result.id or int(time.time())}-{safe_filename(result.title, suffix)}"
    target = folder / name
    session = session or _session()
    try:
        response = session.get(result.audio_url, timeout=timeout, stream=True)
    except requests.exceptions.RequestException as exc:
        raise MusicSearchError(
            f"Parça indirilemedi (ağ): {exc.__class__.__name__}", kind="network") from None
    if response.status_code != 200:
        raise MusicSearchError(f"Parça indirilemedi (HTTP {response.status_code}).", kind="other")
    total = 0
    tmp = target.with_suffix(target.suffix + ".part")
    try:
        with tmp.open("wb") as handle:
            for chunk in response.iter_content(64 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_DOWNLOAD_BYTES:
                    raise MusicSearchError(
                        "Parça çok büyük (>40 MB); indirme iptal edildi.", kind="space")
                handle.write(chunk)
        if total < 4096:
            raise MusicSearchError("İndirilen dosya bozuk/çok küçük.", kind="other")
        tmp.replace(target)
    except MusicSearchError:
        tmp.unlink(missing_ok=True)
        raise
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise MusicSearchError(f"Dosya yazılamadı: {exc}", kind="space") from None
    return target


def write_attribution(result: AudioResult, audio_path: str | Path) -> Path | None:
    """CC-BY ise yanına ``.txt`` atıf dosyası yazar; CC0'da ``None``."""
    if not result.requires_attribution:
        return None
    path = Path(audio_path).with_suffix(".txt")
    path.write_text(result.attribution_text(), encoding="utf-8")
    return path


def license_note() -> str:
    """Arayüzde gösterilecek kısa sorumluluk notu."""
    return ("Lisans uygunluğu ve Content ID sorumluluğu kullanıcıya aittir. "
            "CC0/kamu malı atıf gerektirmez; CC BY seçilirse yanına atıf .txt yazılır. "
            "NC/ND kaynaklar listelenmez.")


def set_attribution(result: AudioResult) -> AudioResult:
    """``requires_attribution`` alanını lisansa göre doldurur."""
    result.requires_attribution = normalize_license(result.license) == "by"
    return result


__all__ = [
    "OPENVERSE_URL", "FREESOUND_URL", "DEFAULT_QUERIES", "ALLOWED_LICENSES",
    "AudioResult", "MusicSearchError", "license_is_allowed", "normalize_license",
    "looks_instrumental", "parse_openverse", "parse_freesound", "search_openverse",
    "search_freesound", "search_all", "download", "write_attribution",
    "license_note", "safe_filename", "free_space", "set_attribution",
]
