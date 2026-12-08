"""Seslendirme servisi — **tek** yüksek seviye giriş noktası.

Neden bu dosya var?
-------------------
v1.2.0'da arayüz, var olmayan fonksiyonları çağırıyordu::

    narration_model.list_voices(...)   # AttributeError
    gemini_tts.synthesize(...)         # AttributeError

Yani arayüz ile servis katmanı arasındaki sözleşme kopmuştu (yarım refactor).
Bu modül o sözleşmeyi **tek yerde** toplar; arayüz yalnızca buradaki dört
fonksiyonu bilir ve her biri **hiç istisna atmaz** (``NarrationOutcome`` döner):

* :func:`list_voices` — ``GET /v1beta/voices``, "Fola" büyük/küçük harf duyarsız.
* :func:`synthesize` — metni seslendirir, diske **önbelleğe** yazar.
* :func:`prepare_for_render` — render öncesi: gerekirse üretir; hata/kota
  durumunda videoyu **müzikle** devam ettirir (``path=""``) ve **nedenini**
  kullanıcıya Türkçe söyler.

Hata metinleri Python iç hatası (``module ... has no attribute``) **içermez**;
teknik ayrıntı ``detail`` alanındadır ve arayüzde "Ayrıntıyı göster" altında
gösterilir.

Zincir
------
``UI → narration_service → (keys.KeyRotator) → gemini_tts.GeminiTtsClient``
``                        → cache (cache_dir/narration) → mix/echo/ducking → render``
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from . import gemini_tts
from .keys import KeyRotator, apply_status, load_keys, mask
from .narration_model import (DEFAULT_STYLE, TTS_MODEL, TTS_VOICE, VOICE_SEARCH,
                              NarrationSpec, narration_text)

# --------------------------------------------------------------------------- #
# Sonuç nesnesi
# --------------------------------------------------------------------------- #
@dataclass
class NarrationOutcome:
    """Servis çağrısının sonucu — istisna yerine bu döner."""

    ok: bool = False
    #: Kullanıcıya gösterilecek **kısa** Türkçe mesaj (tek satır, dostça)
    message: str = ""
    #: Teknik ayrıntı ("Ayrıntıyı göster" altında) — ham Python hatası burada
    detail: str = ""
    #: Hata sınıfı: auth | quota | network | model | empty | input | config | other
    kind: str = ""
    #: Kota türü: daily | rate | zero_limit | unknown
    quota_kind: str = ""
    #: Üretilen/önbellekten gelen ses dosyası
    path: Path | None = None
    duration: float = 0.0
    #: Kullanılan ses (her zaman "Fola"; bulunamazsa uyarı ile)
    voice: str = TTS_VOICE
    #: Ses listesinde "Fola" bulundu mu? (bulunamazsa uyarı)
    voice_found: bool = True
    #: Önbellekten mi geldi
    cached: bool = False
    #: Ek uyarılar (kullanıcıya gösterilir)
    warnings: list = field(default_factory=list)
    #: Kullanılan anahtar (maskeli)
    key_used: str = ""
    #: Ses listesi (yalnızca :func:`list_voices` için)
    voices: list = field(default_factory=list)

    def short(self) -> str:
        return self.message or ("Hazır" if self.ok else "Seslendirme yapılmadı.")


# --------------------------------------------------------------------------- #
# Dostça hata mesajları (ham Python hatası **asla** gösterilmez)
# --------------------------------------------------------------------------- #
def friendly_error(exc: BaseException) -> tuple[str, str, str, str]:
    """``(kısa mesaj, ayrıntı, tür, kota türü)`` — kullanıcı dostu Türkçe."""
    detail = f"{type(exc).__name__}: {exc}"
    kind = str(getattr(exc, "kind", "") or "")
    quota_kind = str(getattr(exc, "quota_kind", "") or "")
    zero = bool(getattr(exc, "zero_limit", False))

    if isinstance(exc, AttributeError) or isinstance(exc, NameError) \
            or isinstance(exc, TypeError) or isinstance(exc, ImportError):
        # Programlama hatası: kullanıcıya iç metni gösterme, ayrıntıya koy.
        return ("Seslendirme servisi bu sürümde beklenmedik bir durumla karşılaştı. "
                "Lütfen uygulamayı yeniden başlatın; sorun sürerse günlüğü paylaşın.",
                detail, "other", "")

    # HTTP 400 "API key not valid" → anahtar sorunu (kota değil)
    if kind in ("auth", "invalid", "api_key"):
        return ("Gemini API anahtarı geçersiz veya yetkisiz. Ayarlar → API Anahtarları "
                "bölümünden anahtarı kontrol edin.", detail, "auth", quota_kind)
    if kind == "auth_unused":  # pragma: no cover - eski dal (uyumluluk)
        pass
        return ("Gemini API anahtarı geçersiz veya yetkisiz. Ayarlar → API Anahtarları "
                "bölümünden anahtarı kontrol edin.", detail, "auth", quota_kind)
    if kind == "quota" or zero:
        if zero or quota_kind == "zero_limit":
            return ("Bu anahtar için seslendirme modeli kapalı (günlük limit 0). Video "
                    "müzikle üretilecek; farklı bir anahtar ekleyebilirsiniz.",
                    detail, "quota", "zero_limit")
        if quota_kind == "rate":
            return ("Gemini hız sınırına takıldınız. Birkaç dakika sonra yeniden deneyin. "
                    "Video müzikle üretilecek.", detail, "quota", "rate")
        return ("Gemini günlük kotası doldu. Yarın yeniden deneyin veya başka bir anahtar "
                "ekleyin. Video müzikle üretilecek.", detail, "quota", quota_kind or "daily")
    if kind == "network":
        return ("Gemini'ye ulaşılamadı (ağ/timeout). İnternet bağlantınızı kontrol edip "
                "yeniden deneyin. Video müzikle üretilecek.", detail, "network", "")
    if kind == "model":
        return (f"Seslendirme modeli ({TTS_MODEL}) bu anahtarda bulunamadı. Video "
                "müzikle üretilecek.", detail, "model", "")
    if kind == "input":
        return ("Okunacak metin boş. İçerik bölümüne metin ekleyin.", detail, "input", "")
    if kind == "empty":
        return ("Gemini ses döndürmedi. Yeniden deneyin; sorun sürerse farklı bir metin "
                "deneyin.", detail, "empty", "")
    return ("Seslendirme yapılamadı → video müzikle üretilecek.", detail, kind or "other",
            quota_kind)


def _rotator(settings: dict | None, *, on_change=None) -> KeyRotator:
    keys = load_keys(settings or {})
    return KeyRotator(keys, on_change=on_change or _persist_keys(settings))


def _exhausted_detail(result) -> str:
    """Tükenmiş anahtarlarda **teknik** ayrıntı: sunucu mesajları + anahtar durumu."""
    parts = [result.error] if result.error else []
    for message in getattr(result, "errors", []) or []:
        if message and message not in parts:
            parts.append(message)
    return "\n".join(parts)


def _persist_keys(settings: dict | None):
    """Anahtar durumlarını (kota/geçersiz) ayar dosyasına yazar."""
    if settings is None:
        return None

    def _save(keys):
        try:
            from .keys import save_keys

            save_keys(settings, keys)
            from ..config import save_settings

            save_settings(settings)
        except Exception:                        # noqa: BLE001 - yazma isteğe bağlı
            pass

    return _save


# --------------------------------------------------------------------------- #
# 1) Ses listesi
# --------------------------------------------------------------------------- #
def list_voices(settings: dict | None = None, *, session=None,
                language_code: str = "") -> NarrationOutcome:
    """``GET /v1beta/voices`` → "Fola" aranır (büyük/küçük harf duyarsız).

    Hiç istisna atmaz. ``outcome.voices`` ``VoiceInfo`` listesidir;
    ``outcome.voice_found`` "Fola" bulundu mu?
    """
    outcome = NarrationOutcome()
    rotator = _rotator(settings)

    def attempt(key: str):
        client = gemini_tts.GeminiTtsClient(key, session=session)
        return client.list_voices()

    try:
        result = rotator.run(attempt)
    except Exception as exc:                     # noqa: BLE001 - ağ hatası
        message, detail, kind, quota = friendly_error(exc)
        return NarrationOutcome(ok=False, message=message, detail=detail, kind=kind,
                                quota_kind=quota)
    if not result.ok:
        if result.exhausted:
            return NarrationOutcome(
                ok=False, kind="auth", key_used="",
                message="Ses listesi alınamadı: kullanılabilir Gemini anahtarı yok. "
                        "Ayarlar → API Anahtarları.",
                detail=result.error)
        return NarrationOutcome(ok=False, message="Ses listesi alınamadı.",
                                detail=result.error, kind="other")

    voices = list(result.value or [])
    found = gemini_tts.find_voice(voices, VOICE_SEARCH)
    outcome.ok = True
    outcome.voices = voices
    outcome.voice = found.id if found is not None else TTS_VOICE
    outcome.voice_found = found is not None
    outcome.key_used = mask(result.key)
    if found is None:
        names = ", ".join(v.id for v in voices[:6]) or "—"
        outcome.warnings.append(
            f"Ses listesinde “{TTS_VOICE}” bulunamadı ({len(voices)} ses: {names} …). "
            "Seslendirme yine de “Fola” adıyla denenir; başka ses kullanılmaz.")
        outcome.message = (f"Ses listesinde “{TTS_VOICE}” yok — yalnızca Fola kullanılır, "
                           "başka sese geçilmez.")
    else:
        outcome.message = f"Ses listesi hazır · “{found.id}” bulundu ({len(voices)} ses)."
    return outcome


# --------------------------------------------------------------------------- #
# 2) Ses üretimi
# --------------------------------------------------------------------------- #
def synthesize(text: str, settings: dict | None = None, *, voice: str = TTS_VOICE,
               style: str = DEFAULT_STYLE, session=None,
               use_cache: bool = True) -> NarrationOutcome:
    """Metni seslendirir (önbellek varsa kullanır). **İstisna atmaz.**

    Dönüş: :class:`NarrationOutcome`; başarılıysa ``path`` dolu.
    """
    text = (text or "").strip()
    if not text:
        return NarrationOutcome(ok=False, kind="input",
                                message="Okunacak metin boş. İçerik bölümüne metin ekleyin.")
    style = (style or "").strip() or DEFAULT_STYLE
    voice = (voice or TTS_VOICE).strip() or TTS_VOICE

    key_hash = gemini_tts.cache_key(text, voice, style)
    if use_cache:
        cached = gemini_tts.load_cached(key_hash)
        if cached is not None:
            cached.voice = voice
            return NarrationOutcome(ok=True, path=cached.wav_path,
                                    duration=cached.duration, voice=voice,
                                    cached=True, voice_found=True,
                                    message=f"Ses hazır (önbellek) · {cached.duration:.1f} sn")

    rotator = _rotator(settings)
    warnings: list[str] = []

    def attempt(key: str):
        client = gemini_tts.GeminiTtsClient(key, session=session)
        return gemini_tts.synthesize_to_cache(client, text, voice=voice, style=style)

    try:
        result = rotator.run(attempt)
    except Exception as exc:                     # noqa: BLE001 - ağ hatası: anahtar suçlu değil
        message, detail, kind, quota = friendly_error(exc)
        return NarrationOutcome(ok=False, message=message, detail=detail, kind=kind,
                                quota_kind=quota, voice=voice)
    if not result.ok:
        if result.exhausted:
            detail = _exhausted_detail(result)
            if not [k for k in rotator.keys if k.key]:
                return NarrationOutcome(
                    ok=False, kind="config", voice=voice, key_used="",
                    message="Gemini API anahtarı girilmemiş → seslendirme yapılmadı. "
                            "Ayarlar → API Anahtarları bölümünden anahtar ekleyin; "
                            "video müzikle üretilecek.",
                    detail=detail)
            # Tüm anahtarlar denendi: son neden kotası mı, geçersiz mi?
            statuses = {k.status for k in rotator.keys if k.key}
            if statuses and "quota" not in statuses and "invalid" in statuses:
                return NarrationOutcome(
                    ok=False, kind="auth", voice=voice, key_used="",
                    message="Gemini API anahtarı geçersiz. Ayarlar → API Anahtarları "
                            "bölümünden anahtarı kontrol edin. Video müzikle üretilecek.",
                    detail=detail)
            return NarrationOutcome(
                ok=False, kind="quota", voice=voice, key_used="",
                message="Seslendirme yapılmadı: kullanılabilir anahtar kalmadı (kota/geçersiz). "
                        "Video müzikle üretilecek.",
                detail=detail)
        message, detail, kind, quota = friendly_error(RuntimeError(result.error))
        return NarrationOutcome(ok=False, message=message, detail=detail, kind=kind,
                                quota_kind=quota, voice=voice)

    produced = result.value
    return NarrationOutcome(ok=True, path=produced.wav_path,
                            duration=produced.duration, voice=produced.voice or voice,
                            cached=produced.cached, key_used=mask(result.key),
                            warnings=warnings,
                            message=f"Ses hazır · {produced.duration:.1f} sn · "
                                    f"{len(text)} karakter")


# --------------------------------------------------------------------------- #
# 3) Render öncesi hazırlık
# --------------------------------------------------------------------------- #
def prepare_for_render(spec, settings: dict | None = None, *,
                       ctx=None, session=None) -> tuple[str, list[str]]:
    """Render için anlatım WAV'ını hazırlar → ``(dosya yolu, uyarılar)``.

    * ``spec.narration`` kapalıysa → ``("", [])``
    * Metin boşsa → ``("", ["Seslendirme atlandı: okunacak metin yok."])``
    * Üretim başarısızsa → ``("", [dostça mesaj + ayrıntı])``: video **müzikle**
      üretilir (istisna atılmaz, render durmaz).
    * Başarılıysa → ``(yol, [])``; süre/`spoken_text` spec'e yazılır.
    """
    narration = getattr(spec, "narration", None)
    if narration is None or not getattr(narration, "enabled", False):
        return "", []
    path = str(getattr(narration, "path", "") or "")
    if path and Path(path).is_file():
        return path, []

    text = narration.spoken_text or narration_text(
        spec.text.title, spec.text.subtitle, spec.text.body)
    if not text.strip():
        narration.error = "okunacak metin yok"
        return "", ["Seslendirme atlandı: okunacak metin bulunamadı."]

    if ctx is not None:
        try:
            ctx.progress(3.0, "Seslendirme üretiliyor…", force=True)
        except Exception:                        # noqa: BLE001
            pass
    outcome = synthesize(text, settings, voice=narration.voice or TTS_VOICE,
                         style=narration.style, session=session)
    if not outcome.ok:
        narration.error = outcome.message
        warning = outcome.message
        if outcome.detail:
            warning += " (" + outcome.detail.splitlines()[0][:200] + ")"
        return "", [warning]
    narration.path = str(outcome.path)
    narration.duration = float(outcome.duration or 0.0)
    narration.spoken_text = text
    warnings = list(outcome.warnings)
    if not getattr(narration, "duration_locked", False) and narration.duration > 0:
        from .narration_model import duration_for

        target = duration_for(narration.duration, narration)
        if abs(target - float(spec.duration)) > 0.15:
            warnings.append(f"Video süresi anlatıma göre {target:.1f} sn olarak ayarlandı.")
            spec.duration = min(60.0, max(3.0, target))
    return str(outcome.path), warnings


# --------------------------------------------------------------------------- #
# 4) Sağlık kontrolü (Ayarlar / tanılama)
# --------------------------------------------------------------------------- #
def health(settings: dict | None = None, *, session=None) -> NarrationOutcome:
    """Anahtar + ses listesi + model erişimini tek seferde sınar."""
    voices = list_voices(settings, session=session)
    if not voices.ok:
        return voices
    outcome = NarrationOutcome(ok=True, voices=voices.voices, voice=voices.voice,
                               voice_found=voices.voice_found,
                               key_used=voices.key_used, warnings=list(voices.warnings))
    outcome.message = voices.message
    return outcome


__all__ = ["NarrationOutcome", "list_voices", "synthesize", "prepare_for_render",
           "health", "friendly_error"]
