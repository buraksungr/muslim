"""Gemini 3.8 Flash TTS köprüsü (yalnızca ``gemini-3.8-flash-tts`` + **Fola**).

Neden bu modül ayrı?
---------------------
Resmî belge (Gemini 3.8 TTS) iki şeyi değiştirdi:

1. **Metin birebir okunur.** "Yavaş ve derin oku" gibi yönergeler artık metne
   yazılmaz; ``generateContent`` stil alanını **desteklemez**, bu yüzden
   stil sessizce yok sayılır (``speech_metadata`` Interactions API'ye aittir).
   Metne yazılan yönerge sesli okunur (istenmeyen davranış).
2. **Unary yanıt varsayılan olarak WAV'dır** (``audio/wav``, 24 kHz, mono,
   16-bit PCM). Eski modeller başlıksız PCM (``audio/l16``) döndürüyordu;
   WAV'ı tekrar sarmalamak bozuk dosya üretir.

Bu yüzden:

* Tek istek, tüm metin (parçalama yok → ses kimliği tutarlı).
* Mime türü **istenmez** (``response_format`` generateContent'te geçersizdir);
  varsayılan çıktı WAV'dır; gelen baytlar
  doğrulanır — RIFF başlığı yoksa 24 kHz PCM olarak sarmalanır (savunmacı).
* Ses listesi ``GET /v1beta/voices`` ile çekilir, "Fola" **büyük/küçük harf
  duyarsız** aranır. Bulunursa varsayılan olur; bulunamazsa kullanıcı uyarılır
  ve listeden seçim yapabilir. **Başka ses/model kullanılmaz.**
* Hata/kota → ``NarrationUnavailable``; üst katman videoyu **müzikle** üretir
  ve açık mesaj gösterir. Sessiz başarısızlık yok.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import re
import struct
import wave
from dataclasses import dataclass, field
from pathlib import Path

import requests

_log = logging.getLogger(__name__)

from ..config import cache_dir
from .narration_model import TTS_MODEL, TTS_VOICE, VOICE_SEARCH

API_ROOT = "https://generativelanguage.googleapis.com/v1beta"
VOICES_URL = f"{API_ROOT}/voices"
#: Modelin tam adı (generateContent yolu)
MODEL_PATH = f"{API_ROOT}/models/{TTS_MODEL}"


def _join(root: str, path: str) -> str:
    """Mutlak ``path`` verilirse kökü yok say (testte sahte sunucu için)."""
    if path.startswith(("http://", "https://")):
        return path
    return f"{root.rstrip('/')}/{path.lstrip('/')}"


def _urls() -> tuple[str, str]:
    """``(voices_url, model_path)`` — ``API_ROOT`` her çağrıda okunur.

    Sabitler yerine fonksiyon: testler ``API_ROOT``'u değiştirip istekleri
    taşıma katmanında (gerçek HTTP) sahte bir sunucuya yönlendirebilsin.
    """
    return _join(API_ROOT, "/voices"), _join(API_ROOT, f"/models/{TTS_MODEL}")

#: Fallback örnekleme hızı (RIFF başlığı olmayan yanıtlar için)
PCM_FALLBACK_RATE = 24000


class NarrationError(RuntimeError):
    """Seslendirme üretilemedi (anahtar yok, kota, ağ...)."""

    def __init__(self, message: str, *, kind: str = "error",
                 quota_kind: str = "", zero_limit: bool = False):
        super().__init__(message)
        self.kind = kind               # auth | quota | network | model | other
        self.quota_kind = quota_kind   # daily | rate | zero_limit | unknown
        self.zero_limit = zero_limit


class NarrationUnavailable(NarrationError):
    """Kullanıcıya gösterilecek, videoyu engellemeyen durum.

    Mesaj her zaman ŞU cümleyi içerir: "seslendirme yapılmadı".
    """


@dataclass
class VoiceInfo:
    id: str
    display_name: str = ""
    description: str = ""
    languages: list = field(default_factory=list)

    def label(self) -> str:
        bits = [self.display_name or self.id]
        if self.id and self.id != self.display_name:
            bits.append(f"({self.id})")
        if self.languages:
            bits.append("· " + ", ".join(self.languages[:2]))
        return " ".join(bits)


@dataclass
class TtsResult:
    """Seslendirme çıktısı (WAV dosyası + meta)."""

    wav_path: Path
    duration: float
    sample_rate: int
    channels: int
    voice: str
    cached: bool = False


# --------------------------------------------------------------------------- #
# Yanıt biçimleri (saf fonksiyonlar → test edilebilir)
# --------------------------------------------------------------------------- #
def _iter_strings(node):
    """JSON içindeki tüm metinleri gezer (savunmacı ayrıştırma)."""
    if isinstance(node, dict):
        for value in node.values():
            yield from _iter_strings(value)
    elif isinstance(node, list):
        for item in node:
            yield from _iter_strings(item)
    elif isinstance(node, str):
        yield node


def _looks_base64(text: str) -> bool:
    if len(text) < 64:
        return False
    sample = text[:128].strip()
    return bool(sample) and all(c.isalnum() or c in "+/=\r\n" for c in sample)


def extract_audio_bytes(payload: object) -> bytes:
    """Yanıttan ses baytlarını çıkarır.

    Desteklenen biçimler:

    * ``{"candidates": [{"content": {"parts": [{"inlineData": {"data": ...}}]}}]}``
      (generateContent)
    * ``{"steps": [{"content": [{"data": ...}]}]}`` / ``output_audio.data``
      (Interactions API)
    * Düz ``{"audio": "..."}`` / ``{"data": "..."}``

    Base64 çözülemeyen/çok kısa alanlar yok sayılır.
    """
    candidates: list[str] = []

    def walk(node) -> None:
        if isinstance(node, dict):
            for key in ("data", "audio", "audio_data", "audioContent", "bytesBase64Encoded"):
                value = node.get(key)
                if isinstance(value, str) and _looks_base64(value):
                    candidates.append(value)
            for value in node.values():
                if isinstance(value, (dict, list)):
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    for text in candidates:
        try:
            raw = base64.b64decode("".join(text.split()), validate=False)
        except (ValueError, TypeError):
            continue
        if len(raw) > 256:
            return raw
    return b""


def is_wav(data: bytes) -> bool:
    return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"


def wrap_pcm_as_wav(pcm: bytes, sample_rate: int = PCM_FALLBACK_RATE,
                    channels: int = 1) -> bytes:
    """Başlıksız 16-bit PCM'i WAV'a sarar (savunmacı yol)."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(int(sample_rate))
        handle.writeframes(pcm)
    return buffer.getvalue()


def wav_info(data: bytes) -> tuple[int, int, float]:
    """(örnekleme hızı, kanal, süre) — WAV baytlarından."""
    with wave.open(io.BytesIO(data), "rb") as handle:
        rate = handle.getframerate()
        channels = handle.getnchannels()
        frames = handle.getnframes()
    return rate, channels, frames / float(rate or 1)


def voice_matches(name: str, needle: str = VOICE_SEARCH) -> bool:
    """Büyük/küçük harf duyarsız ses eşleşmesi (boşluk/noktalama toleranslı)."""
    def norm(text: str) -> str:
        return "".join(ch for ch in (text or "").lower() if ch.isalnum())

    target = norm(needle)
    if not target:
        return False
    return norm(name) == target


def find_voice(voices: list[VoiceInfo], needle: str = VOICE_SEARCH) -> VoiceInfo | None:
    """Listede "Fola" arar (kimlik veya görünen ad)."""
    for voice in voices:
        if voice_matches(voice.id, needle) or voice_matches(voice.display_name, needle):
            return voice
    return None


def parse_voices(payload: object) -> list[VoiceInfo]:
    """``GET /v1beta/voices`` yanıtını ``VoiceInfo`` listesine çevirir."""
    items: list = []
    if isinstance(payload, dict):
        for key in ("voices", "items", "data"):
            value = payload.get(key)
            if isinstance(value, list):
                items = value
                break
    elif isinstance(payload, list):
        items = payload
    voices: list[VoiceInfo] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        voice_id = str(item.get("voiceId") or item.get("voice_id")
                       or item.get("id") or item.get("name") or "").strip()
        # "models/gemini-3.8-flash-tts/voices/Fola" → "Fola"
        if "/voices/" in voice_id:
            voice_id = voice_id.rsplit("/voices/", 1)[1]
        elif voice_id.startswith("voices/"):
            voice_id = voice_id[len("voices/"):]
        display = str(item.get("displayName") or item.get("display_name") or "").strip()
        if not voice_id and display:
            voice_id = display
        if not voice_id:
            continue
        languages = item.get("languageCode") or item.get("language_codes") or []
        if isinstance(languages, str):
            languages = [languages]
        voices.append(VoiceInfo(
            id=voice_id,
            display_name=display or voice_id,
            description=str(item.get("description") or ""),
            languages=[str(lang) for lang in languages][:4],
        ))
    return voices


def field_violations(payload: object) -> list[str]:
    """``error.details[].fieldViolations[].field`` yollarını toplar."""
    found: list[str] = []

    def walk(node) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "fieldViolations" and isinstance(value, list):
                    for item in value:
                        if isinstance(item, dict) and isinstance(item.get("field"), str):
                            name = item["field"]
                            if name and name not in found:
                                found.append(name)
                elif isinstance(value, (dict, list)):
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    return found


def error_body_text(payload: object) -> str:
    """Hata gövdesini **tüm** satırlarıyla düz metne çevirir.

    Kısaltma **yok**: kullanıcı 400'ün sebebini tek bakışta görebilsin. Mesaj,
    tür ve alan ihlalleri alt alta yazılır; JSON çözülemezse ham gövde döner.
    """
    if payload is None:
        return ""
    if isinstance(payload, str):
        return payload.strip()
    lines: list[str] = []

    def walk(node) -> None:
        if isinstance(node, dict):
            message = node.get("message")
            status = node.get("status")
            code = node.get("code")
            head = ""
            if code not in (None, ""):
                head = f"[{code}]"
            if isinstance(status, str) and status:
                head = f"{head} {status}".strip()
            if isinstance(message, str) and message.strip():
                lines.append(f"{head} {message.strip()}".strip())
            elif head:
                lines.append(head)
            for key, value in node.items():
                if key in ("message", "code", "status"):
                    continue
                if key == "fieldViolations" and isinstance(value, list):
                    for item in value:
                        if isinstance(item, dict):
                            field = item.get("field") or "?"
                            desc = item.get("description") or ""
                            lines.append(f"  alan: {field} → {desc}".rstrip(" →"))
                elif isinstance(value, (dict, list)):
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    # Yinelenenleri at, sırayı koru.
    seen: set[str] = set()
    unique = [ln for ln in lines if not (ln in seen or seen.add(ln))]
    if not unique:
        try:
            return json.dumps(payload, ensure_ascii=False, indent=2)
        except (TypeError, ValueError):
            return str(payload)
    return "\n".join(unique)


def redact_secrets(text: str) -> str:
    """API anahtarlarını metinden **tamamen** siler (log/hata sızıntısı yok)."""
    return re.sub(r"AIza[0-9A-Za-z_\-]{10,}", "[anahtar gizlendi]", text or "")


def _log_error(status: int, payload: object) -> None:
    """400/429 gövdesini **tüm** satırlarıyla loglar; anahtarlar maskelenir."""
    body = redact_secrets(error_body_text(payload))
    _log.warning("Gemini TTS HTTP %s\n%s", status, body)


def parse_error(payload: object, status: int) -> tuple[str, str, bool]:
    """Hata gövdesini yorumlar → (Türkçe mesaj, tür, zero_limit)."""
    detail = ""
    quota_id = ""
    limit: int | None = None

    def walk(node) -> None:
        nonlocal detail, quota_id, limit
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "message" and isinstance(value, str) and not detail:
                    detail = value
                elif key in ("quotaId", "quotaMetric") and isinstance(value, str) and not quota_id:
                    quota_id = value
                elif key in ("quotaValue", "limit") and limit is None:
                    try:
                        limit = int(float(value))
                    except (TypeError, ValueError):
                        pass
                elif isinstance(value, (dict, list)):
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    detail = redact_secrets(detail)
    lowered = f"{quota_id} {detail}".lower()
    # "limit: 0" → model bu anahtarda **kapalı** (günlük limit 0)
    if limit is None and ("limit: 0" in lowered or "limit 0" in lowered):
        limit = 0
    zero = limit == 0
    if status == 429 or "resource_exhausted" in lowered or "quota" in lowered:
        if zero:
            kind = "zero_limit"
            message = ("Gemini TTS bu anahtar için kapalı (günlük limit 0) → "
                       "seslendirme yapılmadı.")
        elif "perday" in lowered.replace("_", "") or "daily" in lowered:
            kind = "daily"
            message = ("Gemini TTS ücretsiz günlük kotası doldu (429) → "
                       "seslendirme yapılmadı.")
        elif "perminute" in lowered.replace("_", "") or "rate" in lowered:
            kind = "rate"
            message = ("Gemini TTS istek hızı sınırına takıldı (429) → "
                       "seslendirme yapılmadı.")
        else:
            kind = "quota"
            message = "Gemini TTS kotası doldu (429) → seslendirme yapılmadı."
        if detail:
            message += f"\nSunucu: {detail[:300]}"
        return message, kind, zero
    if status == 400:
        # 400 = istemci hatası. Anahtar sorunu ise **auth** (kullanıcı anahtarı
        # düzeltmeli); şema/parametre sorunu ise **bad_request** (bizim hatamız,
        # 429 değil → "seslendirme yapılmadı" dışında bir mesaj).
        if "api key not valid" in lowered or "api_key_invalid" in lowered:
            return (redact_secrets(
                "Gemini API anahtarı geçersiz (HTTP 400). Ayarlar → API "
                "Anahtarları bölümünden anahtarı kontrol edin → "
                "seslendirme yapılmadı.\n"
                + (redact_secrets(error_body_text(payload)) or "(gövde boş)")),
                "auth", False)
        # Şema/parametre hatası: **tüm** hata gövdesi gösterilir; reddedilen
        # alanlar (``fieldViolations``) listelenir.
        fields = field_violations(payload)
        lines = ["Gemini TTS isteği reddedildi (HTTP 400) → seslendirme yapılmadı."]
        if fields:
            lines.append("Reddedilen alanlar: " + ", ".join(fields))
        lines.append(redact_secrets(error_body_text(payload)) or "(gövde boş)")
        return "\n".join(lines), "bad_request", False
    if status in (401, 403):
        # 400 çoğunlukla "API key not valid"; 403 ise yetki/permission.
        auth_hint = ("api key" in lowered or "api_key" in lowered or "permission" in lowered
                     or status in (401, 403))
        return (
            (f"Gemini TTS isteği reddedildi (HTTP {status}). Anahtarı kontrol edin → "
             "seslendirme yapılmadı.\n" if auth_hint else
             f"Gemini TTS isteği reddedildi (HTTP {status}) → seslendirme yapılmadı.\n")
            + detail[:300],
            "auth" if auth_hint else "other", False)
    if status == 404:
        return (f"Gemini TTS modeli bulunamadı ({TTS_MODEL}) → seslendirme yapılmadı.\n"
                + detail[:300], "model", False)
    if status >= 500:
        return (f"Gemini sunucu hatası (HTTP {status}) → seslendirme yapılmadı.\n"
                + detail[:300], "server", False)
    return (f"Gemini TTS hatası (HTTP {status}) → seslendirme yapılmadı.\n"
            + detail[:300], "other", False)


# --------------------------------------------------------------------------- #
# İstek gövdesi: generateContent şeması (izinli alanlar)
# --------------------------------------------------------------------------- #
#: ``models/<model>:generateContent`` gövdesinde **izinli** alanlar.
#: Şema dışı bir alan gönderilirse API ``Unknown name "<alan>"`` ile 400 döner;
#: bu yüzden gövde bu kümeye karşı test edilir.
TT_ALLOWED_TOP_LEVEL = frozenset({
    "contents", "generationConfig", "safetySettings", "systemInstruction", "tools",
})
TT_ALLOWED_GENERATION = frozenset({
    "responseModalities", "speechConfig", "temperature", "topP", "topK",
    "maxOutputTokens", "candidateCount", "stopSequences", "seed",
    "presencePenalty", "frequencyPenalty", "thinkingConfig", "mediaResolution",
})
TT_ALLOWED_CONTENT = frozenset({"role", "parts"})
TT_ALLOWED_PART = frozenset({"text", "inlineData", "fileData", "functionCall",
                             "functionResponse"})
TT_ALLOWED_SPEECH = frozenset({"voiceConfig", "languageCode", "multiSpeakerVoiceConfig"})
TT_ALLOWED_VOICE = frozenset({"prebuiltVoiceConfig", "customVoiceConfig"})
TT_ALLOWED_PREBUILT_VOICE = frozenset({"voiceName"})


def build_tts_payload(text: str, *, voice: str = TTS_VOICE, style: str = "") -> dict:
    """``generateContent`` gövdesini **şemaya birebir** kurar.

    v1.3.0 hatası: gövdeye üst düzeyde ``response_format`` ve ``speech_metadata``
    alanları ekleniyordu. ``response_format`` **Interactions API**'ye aittir;
    ``generateContent`` bunları tanımaz → ``HTTP 400 Unknown name
    "response_format"``. Stil alanı da desteklenmediği için gönderilmez.

    Ses seçimi **yalnızca** ``generationConfig.speechConfig.voiceConfig``
    içindedir; başka sese sessizce geçilmez. Yanıt modalitesi
    ``responseModalities: ["AUDIO"]``. Varsayılan çıktı **WAV (RIFF)** olduğu
    için mime türü ayrıca istenmez.
    """
    # Not: ``speech_metadata`` / ``style`` yalnızca **Interactions API**'de var.
    # ``generateContent`` bunu tanımadığı için stil alanı gövdeye **konmaz**
    # (parametre geriye dönük uyumluluk için duruyor).
    body = {
        "contents": [{"role": "user", "parts": [{"text": text}]}],
        "generationConfig": {
            # Yanıt modalitesi: ses. Varsayılan çıktı WAV (RIFF); mime istenmez.
            "responseModalities": ["AUDIO"],
            # Ses seçimi *yalnızca* burada; başka sese sessizce geçilmez.
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": voice or TTS_VOICE},
                },
            },
        },
    }
    return body


def validate_payload(body: dict) -> list[str]:
    """Gövdedeki **şema dışı** alanları döndürür (boş = geçerli).

    Testler bunu kullanır; üretim kodunda da savunma olarak çağrılır (hata
    varsa istek gönderilmez, anlaşılır mesaj verilir).
    """
    problems: list[str] = []

    def check(node: dict, allowed: frozenset, where: str) -> None:
        if not isinstance(node, dict):
            return
        for key in node:
            if key not in allowed:
                problems.append(f"{where}.{key}")

    check(body, TT_ALLOWED_TOP_LEVEL, "body")
    check(body.get("generationConfig", {}), TT_ALLOWED_GENERATION,
          "generationConfig")
    for content in body.get("contents", []) or []:
        check(content, TT_ALLOWED_CONTENT, "contents[]")
        for part in (content or {}).get("parts", []) or []:
            check(part, TT_ALLOWED_PART, "parts[]")
    speech = (body.get("generationConfig", {}) or {}).get("speechConfig", {}) or {}
    check(speech, TT_ALLOWED_SPEECH, "speechConfig")
    voice_cfg = speech.get("voiceConfig", {}) or {}
    check(voice_cfg, TT_ALLOWED_VOICE, "voiceConfig")
    check(voice_cfg.get("prebuiltVoiceConfig", {}) or {}, TT_ALLOWED_PREBUILT_VOICE,
          "prebuiltVoiceConfig")
    return problems


# --------------------------------------------------------------------------- #
# İstemci
# --------------------------------------------------------------------------- #
class GeminiTtsClient:
    """Tek anahtar ile seslendirme; anahtar döndürme üst katmanda yapılır."""

    def __init__(self, api_key: str, session: requests.Session | None = None,
                 timeout: float = 120.0):
        self.api_key = (api_key or "").strip()
        self.session = session or requests.Session()
        self.timeout = timeout

    # ------------------------------------------------------------------ #
    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}

    def _require_key(self) -> None:
        if not self.api_key:
            raise NarrationUnavailable(
                "Gemini API anahtarı girilmemiş → seslendirme yapılmadı. "
                "Ayarlar → API Anahtarları", kind="auth")

    def list_voices(self) -> list[VoiceInfo]:
        """``GET /v1beta/voices`` (Fola'yı bulmak için)."""
        self._require_key()
        params = {"pageSize": 1000}
        try:
            voices_url, _model = _urls()
            resp = self.session.get(voices_url, headers=self._headers(),
                                    params=params, timeout=min(45.0, self.timeout))
        except requests.exceptions.RequestException as exc:
            raise NarrationError(
                f"Ses listesi alınamadı ({exc.__class__.__name__}) → seslendirme yapılmadı.",
                kind="network") from None
        if resp.status_code != 200:
            payload = _json(resp)
            _log_error(resp.status_code, payload)
            message, kind, zero = parse_error(payload, resp.status_code)
            raise NarrationError(message, kind=kind, zero_limit=zero)
        return parse_voices(_json(resp))

    def resolve_voice(self) -> tuple[str, str]:
        """"Fola" sesini bulur → (ses kimliği, uyarı metni).

        Bulunamazsa uyarı döner; çağıran katman kullanıcıya seçim sunar.
        """
        voices = self.list_voices()
        found = find_voice(voices)
        if found is not None:
            return found.id, ""
        return "", ("Ses listesinde “Fola” bulunamadı. Ayarlar → Seslendirme "
                    "bölümünden listeden bir ses seçin (yalnızca Fola önerilir).")

    # ------------------------------------------------------------------ #
    def synthesize(self, text: str, *, voice: str = TTS_VOICE,
                   style: str = "") -> tuple[bytes, str]:
        """Metni seslendirir → (WAV baytları, kullanılan ses).

        Tek istek; metin birebir okunur. Stil şemada yeri olmadığı için
        gönderilmez.
        """
        self._require_key()
        if not (text or "").strip():
            raise NarrationError("Seslendirilecek metin boş.", kind="input")
        body = build_tts_payload(text, voice=voice or TTS_VOICE, style=style)
        # Savunma: şema dışı alan varsa isteği **gönderme** (API 400 dönerdi).
        invalid = validate_payload(body)
        if invalid:
            raise NarrationError(
                "Gemini TTS istek gövdesi şema dışı alan içeriyor: "
                + ", ".join(invalid) + " → seslendirme yapılmadı.", kind="schema")
        try:
            _voices, model_path = _urls()
            resp = self.session.post(model_path + ":generateContent",
                                     headers=self._headers(),
                                     data=json.dumps(body, ensure_ascii=False),
                                     timeout=self.timeout)
        except requests.exceptions.Timeout:
            raise NarrationError(
                "Gemini TTS zaman aşımına uğradı → seslendirme yapılmadı.",
                kind="network") from None
        except requests.exceptions.RequestException as exc:
            raise NarrationError(
                f"Gemini TTS bağlantı hatası ({exc.__class__.__name__}) → "
                "seslendirme yapılmadı.", kind="network") from None
        if resp.status_code != 200:
            payload = _json(resp)
            _log_error(resp.status_code, payload)
            message, kind, zero = parse_error(payload, resp.status_code)
            raise NarrationError(
                message, kind="quota" if kind in ("quota", "zero_limit", "daily", "rate")
                else kind, quota_kind=kind, zero_limit=zero)
        data = extract_audio_bytes(_json(resp))
        if not data:
            raise NarrationError("Gemini TTS ses döndürmedi → seslendirme yapılmadı.",
                                 kind="empty")
        if not is_wav(data):
            # Belge WAV diyor; yine de başlıksız PCM gelirse sarmala.
            data = wrap_pcm_as_wav(data)
        return data, voice or TTS_VOICE


def _json(resp) -> object:
    try:
        return resp.json()
    except (ValueError, TypeError, AttributeError):
        return {}


# --------------------------------------------------------------------------- #
# Disk önbelleği: (metin + ses + stil) → WAV
# --------------------------------------------------------------------------- #
def cache_key(text: str, voice: str, style: str) -> str:
    payload = f"{TTS_MODEL}|{voice}|{style}|{text}"
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]


def cache_path(key: str) -> Path:
    folder = cache_dir() / "narration"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{key}.wav"


def load_cached(key: str) -> TtsResult | None:
    path = cache_path(key)
    if not path.is_file() or path.stat().st_size < 1024:
        return None
    try:
        with wave.open(str(path), "rb") as handle:
            rate = handle.getframerate()
            channels = handle.getnchannels()
            duration = handle.getnframes() / float(rate or 1)
    except (wave.Error, OSError):
        return None
    return TtsResult(path, duration, rate, channels, "", cached=True)


def store_cached(key: str, data: bytes) -> TtsResult:
    path = cache_path(key)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(path)
    rate, channels, duration = wav_info(data)
    return TtsResult(path, duration, rate, channels, "", cached=False)


def synthesize_to_cache(client: GeminiTtsClient, text: str, *, voice: str,
                        style: str) -> TtsResult:
    """Önbellek varsa onu döndürür; yoksa üretip diske yazar."""
    key = cache_key(text, voice, style)
    cached = load_cached(key)
    if cached is not None:
        cached.voice = voice
        return cached
    data, used = client.synthesize(text, voice=voice, style=style)
    result = store_cached(key, data)
    result.voice = used
    return result


def wav_duration(path: str | Path) -> float:
    """WAV süresi (saniye)."""
    try:
        with wave.open(str(path), "rb") as handle:
            return handle.getnframes() / float(handle.getframerate() or 1)
    except (wave.Error, OSError):
        return 0.0


def pcm_from_wav(path: str | Path) -> tuple[bytes, int, int]:
    """(PCM baytları, örnekleme hızı, kanal) — 16-bit."""
    with wave.open(str(path), "rb") as handle:
        rate = handle.getframerate()
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        frames = handle.readframes(handle.getnframes())
    if width != 2:                 # 16-bit değilse ffmpeg'e bırak (çağıran karar verir)
        return frames, rate, channels
    return frames, rate, channels


def read_wav_mono(path: str | Path) -> tuple["object", int]:
    """WAV'ı float32 mono dizi olarak okur (efektler için)."""
    import numpy as np

    with wave.open(str(path), "rb") as handle:
        rate = handle.getframerate()
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        raw = handle.readframes(handle.getnframes())
    if width != 2:
        raise NarrationError(f"Desteklenmeyen WAV örnek genişliği: {width} bayt")
    data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return data, rate


def write_wav_mono(path: str | Path, audio, sample_rate: int) -> Path:
    """float32 mono diziyi 16-bit WAV olarak yazar."""
    import numpy as np

    data = np.asarray(audio, dtype=np.float32)
    if data.ndim > 1:
        data = data.mean(axis=1)
    pcm = (np.clip(data, -1.0, 1.0) * 32767.0).astype("<i2")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(int(sample_rate))
        handle.writeframes(pcm.tobytes())
    return path


def probe_wav_header(data: bytes) -> tuple[int, int, int]:
    """(rate, kanal, bit) — savunmacı; bozuksa (0, 0, 0)."""
    if not is_wav(data):
        return 0, 0, 0
    try:
        with wave.open(io.BytesIO(data), "rb") as handle:
            return handle.getframerate(), handle.getnchannels(), handle.getsampwidth() * 8
    except (wave.Error, struct.error, EOFError):
        return 0, 0, 0


__all__ = [
    "API_ROOT", "TTS_MODEL", "TTS_VOICE", "MODEL_PATH", "VOICES_URL",
    "NarrationError", "NarrationUnavailable", "VoiceInfo", "TtsResult",
    "GeminiTtsClient", "extract_audio_bytes", "is_wav", "wrap_pcm_as_wav",
    "parse_voices", "parse_error", "field_violations", "error_body_text",
    "redact_secrets", "build_tts_payload", "validate_payload", "find_voice", "voice_matches", "wav_info",
    "cache_key", "cache_path", "load_cached", "store_cached", "synthesize_to_cache",
    "wav_duration", "read_wav_mono", "write_wav_mono", "probe_wav_header",
]
