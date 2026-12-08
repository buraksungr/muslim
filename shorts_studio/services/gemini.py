"""Opsiyonel Gemini (Google AI Studio, ücretsiz anahtar) yardımcıları.

Yalnızca şunlar için kullanılır:
  * YouTube başlık / açıklama / hashtag önerisi
  * Arka plan prompt varyasyonları

KUTSAL METİN ÜRETMEK İÇİN KULLANILMAZ. Ayet metni modele gönderilmez; yalnızca
konu/başlık gönderilir ve model "ayet yazma" konusunda açıkça sınırlanır.

Model adı KODA SABİTLENMEZ
--------------------------
Google modelleri zamanla kaldırıyor (``gemini-1.5-flash`` gibi). Bu yüzden:
  1. Anahtarla ``GET /v1beta/models`` çağrılır (``x-goog-api-key`` başlığı ile).
  2. ``generateContent`` destekleyen modeller süzülür.
  3. Tercih sırası: adında "flash" olan ve "lite/preview/exp/image/tts/live"
     içermeyen en yeni kararlı model → "flash-lite" → ilk uygun model.
  4. Seçim ``config.json``a yazılır; kullanıcı Ayarlar'dan elle değiştirebilir.
  5. Çağrı sırasında 404 gelirse liste yenilenir ve sıradaki modele geçilir.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import requests

API_ROOT = "https://generativelanguage.googleapis.com/v1beta"
MODELS_URL = f"{API_ROOT}/models"
LIST_PAGE_SIZE = 200

#: Son çare (ağdan liste alınamazsa) — yine de sabit kalmamak için tek aday.
LAST_RESORT_MODEL = "gemini-flash-latest"

#: Model adında bu parçalar geçiyorsa genel metin üretimi için uygun değildir.
NON_STABLE_HINTS = ("lite", "preview", "exp", "image", "tts", "live")
#: Sıralamada geriye atılan ekler (embedding/vision gibi metin dışı modeller).
NON_TEXT_HINTS = ("embedding", "embed", "aqa", "vision", "imagen", "veo", "robotics",
                  "learnlm", "gemma", "thinking")

SYSTEM_GUARD = (
    "Sen bir YouTube Shorts video editörüsün. Görevin yalnızca meta veri (başlık, açıklama, "
    "hashtag) veya görsel prompt üretmektir. ASLA ayet, hadis ya da kutsal metin yazma, "
    "alıntılama ya da yeniden ifade etme. Kutsal metin kullanıcı tarafından ayrıca eklenir."
)


class GeminiError(RuntimeError):
    """Gemini isteği başarısız (anahtar yok, kota, ağ...)."""

    def __init__(self, message: str, *, kind: str = "error", model: str = ""):
        super().__init__(message)
        #: ``quota`` (429), ``model`` (404), ``auth`` (400/403), ``network``, ``other``
        self.kind = kind
        self.model = model


@dataclass
class MetadataSuggestion:
    title: str = ""
    description: str = ""
    hashtags: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.hashtags is None:
            self.hashtags = []


@dataclass
class ModelInfo:
    name: str                       # "gemini-2.5-flash" (models/ öneki olmadan)
    display_name: str = ""
    version: str = ""               # "001", "2.5", ...
    methods: list[str] = field(default_factory=list)

    @property
    def supports_generate(self) -> bool:
        return any(m.lower() == "generatecontent" for m in self.methods)


# --------------------------------------------------------------------------- #
# Model listesi ve seçimi (saf fonksiyonlar — test edilebilir)
# --------------------------------------------------------------------------- #
def _version_key(model: ModelInfo) -> tuple:
    """Model adından sürüm numarası çıkarır: 'gemini-2.5-flash' → (2, 5)."""
    numbers = re.findall(r"\d+(?:\.\d+)?", model.name)
    version: tuple = ()
    for token in numbers:
        try:
            version += tuple(int(part) for part in token.split("."))
        except ValueError:
            continue
    # Tarih son ekleri (ör. -001, -09-2025) sıralamayı bozmaz; uzunluk eşitse ada göre
    return (version, model.name)


def is_stable_flash(model: ModelInfo) -> bool:
    """Adında flash geçen, deneysel/lite/görsel/ses olmayan kararlı model mi?"""
    name = model.name.lower()
    if "flash" not in name:
        return False
    if any(hint in name for hint in NON_STABLE_HINTS):
        return False
    if any(hint in name for hint in NON_TEXT_HINTS):
        return False
    return True


def is_flash_lite(model: ModelInfo) -> bool:
    name = model.name.lower()
    return "flash" in name and "lite" in name and "preview" not in name and "exp" not in name


def rank_models(models: list[ModelInfo]) -> list[ModelInfo]:
    """Tercih sırasına göre sıralı aday listesi üretir.

    1. kararlı ``flash`` (en yeni → en eski)
    2. ``flash-lite`` (en yeni → en eski)
    3. diğer ``generateContent`` destekleyen modeller (en yeni → en eski)
    """
    usable = [m for m in models if m.supports_generate and m.name]
    stable = sorted((m for m in usable if is_stable_flash(m)), key=_version_key, reverse=True)
    lite = sorted((m for m in usable if is_flash_lite(m) and m not in stable),
                  key=_version_key, reverse=True)
    rest = sorted((m for m in usable if m not in stable and m not in lite),
                  key=_version_key, reverse=True)
    return stable + lite + rest


def pick_best_model(models: list[ModelInfo]) -> str | None:
    """Otomatik seçim: ilk aday; liste boşsa ``None``."""
    ranked = rank_models(models)
    return ranked[0].name if ranked else None


def parse_models_payload(payload: object) -> list[ModelInfo]:
    """``models.list`` JSON yanıtını ``ModelInfo`` listesine çevirir (savunmacı)."""
    if not isinstance(payload, dict):
        return []
    raw = payload.get("models")
    if not isinstance(raw, list):
        return []
    result: list[ModelInfo] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if name.startswith("models/"):
            name = name[len("models/"):]
        if not name:
            continue
        methods = item.get("supportedGenerationMethods")
        if not isinstance(methods, list):
            methods = []
        result.append(ModelInfo(
            name=name,
            display_name=str(item.get("displayName") or ""),
            version=str(item.get("version") or ""),
            methods=[str(m) for m in methods],
        ))
    return result


# --------------------------------------------------------------------------- #
class GeminiClient:
    def __init__(self, api_key: str, session: requests.Session | None = None,
                 preferred_model: str = ""):
        self.api_key = (api_key or "").strip()
        self.session = session or requests.Session()
        #: Kullanıcının seçtiği model (Ayarlar); boşsa otomatik seçilir
        self.preferred_model = (preferred_model or "").strip()
        #: Son çağrıda kullanılan model
        self.model = self.preferred_model or LAST_RESORT_MODEL
        self.available_models: list[ModelInfo] = []
        #: Kullanıcıya gösterilecek bilgilendirme (model değişti vb.)
        self.notices: list[str] = []

    def configured(self) -> bool:
        return bool(self.api_key)

    # ------------------------------------------------------------------ #
    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}

    def _require_key(self) -> None:
        if not self.configured():
            raise GeminiError(
                "Gemini API anahtarı girilmemiş. Ayarlar → API Anahtarları bölümünden "
                "Google AI Studio'dan aldığınız ücretsiz anahtarı girin.",
                kind="auth",
            )

    def list_models(self, timeout: float = 20.0) -> list[ModelInfo]:
        """Anahtarın erişebildiği modelleri listeler (sayfalama destekli)."""
        self._require_key()
        models: list[ModelInfo] = []
        token = ""
        for _page in range(10):          # en fazla 10 sayfa (güvenlik sınırı)
            params = {"pageSize": LIST_PAGE_SIZE}
            if token:
                params["pageToken"] = token
            try:
                resp = self.session.get(MODELS_URL, headers=self._headers(),
                                        params=params, timeout=timeout)
            except requests.exceptions.Timeout:
                raise GeminiError("Model listesi alınamadı: istek zaman aşımına uğradı.",
                                  kind="network") from None
            except requests.exceptions.RequestException as exc:
                raise GeminiError(
                    f"Gemini bağlantı hatası (internet yok olabilir): {exc.__class__.__name__}",
                    kind="network") from None
            if resp.status_code == 400:
                raise GeminiError("Gemini: API anahtarı geçersiz (400).", kind="auth")
            if resp.status_code == 401:
                raise GeminiError("Gemini: API anahtarı geçersiz (401).", kind="auth")
            if resp.status_code == 403:
                raise GeminiError(
                    "Gemini: bu anahtarın erişimi yok ya da Generative Language API "
                    "projede etkin değil (403).", kind="auth")
            if resp.status_code == 429:
                raise GeminiError(quota_message(), kind="quota")
            if resp.status_code >= 400:
                raise GeminiError(f"Gemini model listesi alınamadı (HTTP {resp.status_code}).")
            try:
                payload = resp.json()
            except ValueError:
                raise GeminiError("Gemini model listesi okunamadı (geçersiz JSON).") from None
            models.extend(parse_models_payload(payload))
            token = str(payload.get("nextPageToken") or "") if isinstance(payload, dict) else ""
            if not token:
                break
        self.available_models = models
        return models

    def resolve_model(self, timeout: float = 20.0) -> str:
        """Kullanılacak modeli belirler.

        * Kullanıcı bir model seçtiyse ve listede varsa → o
        * Seçim listede yoksa → otomatik seçim +0uyarı
        * Liste hiç alınamazsa → ``LAST_RESORT_MODEL``
        """
        self._require_key()
        models = self.list_models(timeout=timeout)
        names = [m.name for m in models if m.supports_generate]
        if self.preferred_model:
            if self.preferred_model in names:
                self.model = self.preferred_model
                return self.model
            # kullanıcı seçimi artık yok (model kaldırıldı)
            self.notices.append(
                f"Seçili model ({self.preferred_model}) artık kullanılamıyor; "
                "en uygun model otomatik seçildi.")
        best = pick_best_model(models)
        if not best:
            if self.preferred_model:
                # Hiç generateContent modeli yok ama kullanıcı seçimi var → yine de dene
                self.model = self.preferred_model
                return self.model
            self.notices.append("Model listesi boş döndü; varsayılan model denenecek.")
            self.model = LAST_RESORT_MODEL
            return self.model
        self.model = best
        return self.model

    def model_choices(self) -> list[str]:
        """Açılır menü için: önce rank sırası, sonra kalan tüm generateContent modelleri."""
        ranked = [m.name for m in rank_models(self.available_models)]
        seen = set(ranked)
        extras = [m.name for m in self.available_models
                  if m.supports_generate and m.name not in seen]
        return ranked + sorted(extras)

    # ------------------------------------------------------------------ #
    def test_connection(self, timeout: float = 30.0) -> tuple[str, list[str]]:
        """Bağlantıyı sınar; (kullanılan model, bilgi notları) döndürür."""
        self.resolve_model(timeout=timeout)
        self._generate("Yalnızca 'OK' yaz.", json_mode=False, temperature=0.0,
                       timeout=timeout, max_tokens=32)
        return self.model, list(self.notices)

    # ------------------------------------------------------------------ #
    def _post_generate(self, model: str, body: dict, timeout: float):
        url = f"{API_ROOT}/models/{model}:generateContent"
        return self.session.post(url, headers=self._headers(), json=body, timeout=timeout)

    def _generate(self, prompt: str, *, json_mode: bool = True, temperature: float = 0.9,
                  timeout: float = 45.0, max_tokens: int = 1024) -> str:
        self._require_key()
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "systemInstruction": {"parts": [{"text": SYSTEM_GUARD}]},
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
        }
        if json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"

        # Aday sırası: mevcut/seçili model → otomatik rank → son çare
        try:
            if not self.available_models:
                self.resolve_model(timeout=timeout)
        except GeminiError:
            raise
        rotated = [self.model] + [name for name in self.model_choices() if name != self.model]
        if LAST_RESORT_MODEL not in rotated:
            rotated.append(LAST_RESORT_MODEL)

        last_error = "Gemini yanıt vermedi."
        for model in rotated:
            try:
                resp = self._post_generate(model, body, timeout)
            except requests.exceptions.Timeout:
                last_error = "Gemini isteği zaman aşımına uğradı."
                continue
            except requests.exceptions.RequestException as exc:
                raise GeminiError(
                    f"Gemini bağlantı hatası: {exc.__class__.__name__}", kind="network") from None

            if resp.status_code == 200:
                text = _extract_text(resp)
                if text:
                    self.model = model
                    return text
                last_error = "Gemini boş yanıt döndürdü."
                continue
            if resp.status_code in (400,):
                raise GeminiError("Gemini: API anahtarı geçersiz veya istek hatalı (400).",
                                  kind="auth")
            if resp.status_code in (401, 403):
                raise GeminiError(
                    "Gemini: anahtar yetkisiz (401/403). Anahtarı ve projede etkin API'leri "
                    "kontrol edin.", kind="auth")
            if resp.status_code == 404:
                # Model kaldırılmış olabilir: listeyi YENİLE ve sıradaki adaya geç
                last_error = f"Model bulunamadı: {model}"
                self.notices.append(f"“{model}” artık yok; sıradaki model denenecek.")
                try:
                    self.list_models(timeout=timeout)
                    fresh = [n for n in self.model_choices() if n != model]
                    rotated = fresh + [m for m in rotated if m not in fresh and m != model]
                except GeminiError:
                    pass
                continue
            if resp.status_code == 429:
                raise GeminiError(quota_message(), kind="quota", model=model)
            if resp.status_code >= 500:
                last_error = f"Gemini sunucu hatası (HTTP {resp.status_code})."
                continue
            last_error = f"Gemini hatası (HTTP {resp.status_code})."
        raise GeminiError(last_error, kind="model" if "bulunamadı" in last_error else "other")

    # ------------------------------------------------------------------ #
    def suggest_metadata(self, title: str, subtitle: str = "", topic: str = "",
                         language: str = "tr") -> MetadataSuggestion:
        """Başlık/açıklama/hashtag önerisi (ayet metni gönderilmez)."""
        prompt = (
            f"Dil: Türkçe. Video başlığı: {title!r}. Alt başlık: {subtitle!r}. "
            f"Konu/not: {topic!r}.\n"
            "Bu kısa dikey video (YouTube Shorts) için:\n"
            "1) 60 karakteri geçmeyen, merak uyandıran bir başlık,\n"
            "2) 2-3 cümlelik açıklama,\n"
            "3) 5-8 alakalı hashtag\n"
            "üret. Ayet/hadis metni yazma, alıntı yapma. Yalnızca JSON döndür: "
            '{"title": "...", "description": "...", "hashtags": ["#...", "..."]}'
        )
        text = self._generate(prompt, json_mode=True, temperature=0.85)
        data = _parse_json(text)
        if not isinstance(data, dict):
            raise GeminiError("Gemini yanıtı beklenen JSON biçiminde değil.")
        tags = data.get("hashtags") or []
        if isinstance(tags, str):
            tags = re.split(r"[\s,]+", tags)
        tags = [str(t).strip() for t in tags if str(t).strip()]
        tags = [t if t.startswith("#") else f"#{t.lstrip('#')}" for t in tags][:10]
        return MetadataSuggestion(
            title=str(data.get("title", "")).strip()[:100],
            description=str(data.get("description", "")).strip()[:900],
            hashtags=tags,
        )

    def suggest_background_prompts(self, base_prompt: str, count: int = 3) -> list[str]:
        """Mevcut prompt'tan İngilizce varyasyonlar üretir (görsel model İngilizce sever)."""
        prompt = (
            "Aşağıdaki İngilizce metin→görsel prompt'unun "
            f"{count} farklı varyasyonunu üret. Aynı atmosferi (sıcak kehribar, tarihi taş, "
            "fener ışığı, sinematik) koru; kompozisyonda sağ tarafta metin için boş alan bırak, "
            "dikey (9:16) olsun, insan ve yazı içermesin. Her varyasyon tek satır, en fazla 45 kelime.\n"
            'Yalnızca JSON döndür: {"prompts": ["...", "..."]}\n'
            f"Prompt: {base_prompt!r}"
        )
        text = self._generate(prompt, json_mode=True, temperature=1.0)
        data = _parse_json(text)
        prompts: list[str] = []
        if isinstance(data, dict):
            for item in data.get("prompts", []) or []:
                if isinstance(item, str) and item.strip():
                    prompts.append(item.strip())
        elif isinstance(data, list):
            prompts = [str(i).strip() for i in data if str(i).strip()]
        if not prompts:
            # JSON gelmezse satır bazında ayıkla
            prompts = [ln.strip(" -•\t") for ln in text.splitlines() if len(ln.strip()) > 25][:count]
        return prompts[:count]


# --------------------------------------------------------------------------- #
def quota_message() -> str:
    """429 için anlaşılır Türkçe mesaj."""
    return (
        "Gemini ücretsiz günlük kota doldu (429). Ücretsiz katman günde sınırlı sayıda "
        "istek verir; yarın tekrar deneyin ya da bir süre sonra yeniden deneyin. "
        "Anahtar geçerli — bu bir ücret/kredi hatası değil."
    )


def _extract_text(resp: requests.Response) -> str:
    try:
        payload = resp.json()
        candidates = payload.get("candidates") or []
        parts = candidates[0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts).strip()
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return ""


def _parse_json(text: str) -> object:
    """Modelin ```json bloklarıyla sarmalanmış yanıtlarını da kabul eder."""
    clean = text.strip()
    fence = re.search(r"```(?:json)?\s*(.+?)```", clean, re.S)
    if fence:
        clean = fence.group(1).strip()
    try:
        return json.loads(clean)
    except ValueError:
        pass
    # İlk { ... } ya da [ ... ] bloğunu dene
    for pattern in (r"\{.*\}", r"\[.*\]"):
        match = re.search(pattern, clean, re.S)
        if match:
            try:
                return json.loads(match.group(0))
            except ValueError:
                continue
    return None
