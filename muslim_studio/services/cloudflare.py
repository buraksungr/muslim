"""Cloudflare Workers AI REST istemcisi — FLUX.1 [schnell] görsel üretimi.

Tamamen ücretsiz katmanla çalışır (Workers AI ücretsiz kotası vardır).
API anahtarı kodda tutulmaz; ayarlardan okunur.

Endpoint:
    POST https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}
    Authorization: Bearer {token}
    {"prompt": "...", "steps": 4}
Yanıt: doğrudan görüntü baytları (image/jpeg) ya da JSON içinde base64.
"""
from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass

import requests

from ..core.runner import CancelledError, JobContext

MODEL_FLUX = "@cf/black-forest-labs/flux-1-schnell"
#: Ayarlar'da önerilen diğer ücretsiz görsel modelleri (kullanıcı serbestçe değiştirebilir)
SUGGESTED_IMAGE_MODELS = [
    "@cf/black-forest-labs/flux-1-schnell",
    "@cf/stabilityai/stable-diffusion-xl-base-1.0",
    "@cf/bytedance/stable-diffusion-xl-lightning",
    "@cf/lykon/dreamshaper-8-lcm",
]
API_BASE = "https://api.cloudflare.com/client/v4"

# FLUX schnell 1024x1024, 768x1344, 896x1152 vb. ebatları destekler.
# 9:16'ya en yakın desteklenen dikey ebat:
SUPPORTED_SIZES = {
    "1024x1024": (1024, 1024, 1.0),
    "768x1344": (768, 1344, 0.5714),
    "896x1152": (896, 1152, 0.7778),
    "1344x768": (1344, 768, 1.75),
}


class BackgroundError(RuntimeError):
    """Arka plan üretimi başarısız; arayüz yedek moda düşer."""


@dataclass
class GeneratedImage:
    data: bytes
    content_type: str
    width: int | None = None
    height: int | None = None
    is_square: bool = True        # dikey değilse yansıtma ile genişletilir

    @property
    def extension(self) -> str:
        if "png" in (self.content_type or ""):
            return ".png"
        return ".jpg"


class CloudflareClient:
    """Workers AI üzerinden metinden görsel üretir."""

    def __init__(self, account_id: str, api_token: str, session: requests.Session | None = None,
                 model: str = MODEL_FLUX):
        self.account_id = (account_id or "").strip()
        self.api_token = (api_token or "").strip()
        #: Model adı Ayarlar'dan değiştirilebilir (Cloudflare modelleri kaldırılabilir)
        self.model = (model or MODEL_FLUX).strip()
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": "MuslimStudio/1.0"})

    def configured(self) -> bool:
        return bool(self.account_id and self.api_token)

    def _url(self, model: str | None = None) -> str:
        return f"{API_BASE}/accounts/{self.account_id}/ai/run/{model or self.model}"

    def generate(self, prompt: str, steps: int = 4, ctx: JobContext | None = None,
                 timeout: float = 90.0, retries: int = 1) -> GeneratedImage:
        if not self.configured():
            raise BackgroundError(
                "Cloudflare hesap kimliği ve API token'i ayarlanmamış. "
                "Ayarlar → API Anahtarları bölümünden girin."
            )
        payload = {"prompt": prompt.strip(), "steps": int(max(1, min(8, steps)))}
        last_error = ""
        for attempt in range(retries + 1):
            if ctx is not None:
                ctx.check()
            try:
                resp = self.session.post(
                    self._url(), headers={"Authorization": f"Bearer {self.api_token}",
                                          "Content-Type": "application/json"},
                    data=json.dumps(payload), timeout=timeout,
                )
            except requests.exceptions.Timeout:
                last_error = "Cloudflare isteği zaman aşımına uğradı."
            except requests.exceptions.RequestException as exc:
                last_error = f"Bağlantı kurulamadı (internet yok olabilir): {exc.__class__.__name__}"
            else:
                parsed = self._parse_response(resp)
                if parsed is not None:
                    return parsed
                last_error = self._describe_error(resp)
                if resp.status_code in (401, 403, 404):
                    break  # kimlik/izin hatası: tekrar denemek anlamsız
                if resp.status_code == 429:
                    # ücretsiz kota / hız sınırı: kısa bekleme
                    if ctx is not None:
                        ctx.sleep(min(5.0, 2.0 * (attempt + 1)))
                elif resp.status_code >= 500:
                    if ctx is not None:
                        ctx.sleep(1.5 * (attempt + 1))
            if attempt < retries:
                if ctx is not None:
                    try:
                        ctx.sleep(1.0 + attempt)
                    except CancelledError:
                        raise
        raise BackgroundError(last_error or "Cloudflare Workers AI görsel üretemedi.")

    # ------------------------------------------------------------------ #
    @staticmethod
    def _parse_response(resp: requests.Response) -> GeneratedImage | None:
        ctype = (resp.headers.get("content-type") or "").lower()
        if resp.status_code != 200:
            return None
        if ctype.startswith("image/"):
            return GeneratedImage(data=resp.content, content_type=ctype)
        try:
            data = resp.json()
        except ValueError:
            if resp.content[:3] == b"\xff\xd8\xff" or resp.content[:8].startswith(b"\x89PNG"):
                return GeneratedImage(data=resp.content, content_type="image/jpeg")
            return None
        # {"success": true, "result": {"image": "<base64>"}} veya {"result": "..."}
        result = data.get("result", data) if isinstance(data, dict) else None
        b64 = None
        if isinstance(result, dict):
            for key in ("image", "images", "image_b64", "b64_json"):
                value = result.get(key)
                if isinstance(value, str):
                    b64 = value
                    break
                if isinstance(value, list) and value and isinstance(value[0], str):
                    b64 = value[0]
                    break
        elif isinstance(result, str):
            b64 = result
        if not b64:
            return None
        if b64.startswith("data:"):
            b64 = b64.split(",", 1)[-1]
        try:
            raw = base64.b64decode(b64)
        except (ValueError, base64.binascii.Error):
            return None
        return GeneratedImage(data=raw, content_type="image/jpeg")

    @staticmethod
    def _describe_error(resp: requests.Response) -> str:
        try:
            payload = resp.json()
            errors = payload.get("errors") or []
            if errors and isinstance(errors, list):
                msg = "; ".join(str(e.get("message", e)) if isinstance(e, dict) else str(e) for e in errors)
                if msg:
                    return f"Cloudflare hatası ({resp.status_code}): {msg}"
        except ValueError:
            pass
        if resp.status_code == 401:
            return "Cloudflare: API token geçersiz (401). Ayarları kontrol edin."
        if resp.status_code == 403:
            return "Cloudflare: bu hesap/model için izin yok (403)."
        if resp.status_code == 404:
            return (
                "Cloudflare: model bulunamadı (404). Model adı değişmiş veya bu hesapta "
                "erişilemiyor olabilir — Ayarlar → Cloudflare → “Görsel modeli” alanını "
                "kontrol edin (ör. @cf/black-forest-labs/flux-1-schnell)."
            )
        if resp.status_code == 429:
            return ("Cloudflare: ücretsiz kota / istek sınırı doldu (429). "
                    "Ücretsiz katman günlük sınırlıdır; yarın veya bir süre sonra deneyin. "
                    "Bu sırada prosedürel arka plan kullanılabilir.")
        if resp.status_code >= 500:
            return (f"Cloudflare sunucu hatası (HTTP {resp.status_code}). Model "
                    f"“{MODEL_FLUX}” geçici olarak yanıt vermiyor olabilir; birkaç dakika "
                    "sonra tekrar deneyin.")
        return f"Cloudflare hatası (HTTP {resp.status_code})."


def fetch_models(account_id: str, api_token: str, timeout: float = 20.0) -> list[str]:
    """Hesabın erişebildiği Workers AI modellerini listeler (opsiyonel tanılama)."""
    url = f"{API_BASE}/accounts/{account_id}/ai/models/search"
    try:
        resp = requests.get(url, headers={"Authorization": f"Bearer {api_token}"}, timeout=timeout)
        data = resp.json()
        return [str(m.get("name")) for m in data.get("result", []) if isinstance(m, dict)]
    except (requests.RequestException, ValueError, AttributeError):
        return []


def wait_between_calls(seconds: float = 1.0) -> None:
    time.sleep(max(0.0, seconds))
