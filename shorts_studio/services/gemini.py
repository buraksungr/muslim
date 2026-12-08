"""Opsiyonel Gemini (Google AI Studio, ücretsiz anahtar) yardımcıları.

Yalnızca şunlar için kullanılır:
  * YouTube başlık / açıklama / hashtag önerisi
  * Arka plan prompt varyasyonları

KUTSAL METİN ÜRETMEK İÇİN KULLANILMAZ. Ayet metni modele gönderilmez; yalnızca
konu/başlık gönderilir ve model "ayet yazma" konusunda açıkça sınırlanır.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

import requests

API_ROOT = "https://generativelanguage.googleapis.com/v1beta"
# Ücretsiz katmanda çalışan modeller; ilk uygun olan kullanılır.
MODELS = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]

SYSTEM_GUARD = (
    "Sen bir YouTube Shorts video editörüsün. Görevin yalnızca meta veri (başlık, açıklama, "
    "hashtag) veya görsel prompt üretmektir. ASLA ayet, hadis ya da kutsal metin yazma, "
    "alıntılama ya da yeniden ifade etme. Kutsal metin kullanıcı tarafından ayrıca eklenir."
)


class GeminiError(RuntimeError):
    """Gemini isteği başarısız (anahtar yok, kota, ağ...)."""


@dataclass
class MetadataSuggestion:
    title: str = ""
    description: str = ""
    hashtags: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.hashtags is None:
            self.hashtags = []


class GeminiClient:
    def __init__(self, api_key: str, session: requests.Session | None = None):
        self.api_key = (api_key or "").strip()
        self.session = session or requests.Session()
        self.model = MODELS[0]

    def configured(self) -> bool:
        return bool(self.api_key)

    # ------------------------------------------------------------------ #
    def _generate(self, prompt: str, *, json_mode: bool = True, temperature: float = 0.9,
                  timeout: float = 45.0) -> str:
        if not self.configured():
            raise GeminiError(
                "Gemini API anahtarı girilmemiş. Ayarlar → API Anahtarları bölümünden "
                "Google AI Studio'dan aldığınız ücretsiz anahtarı girin."
            )
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "systemInstruction": {"parts": [{"text": SYSTEM_GUARD}]},
            "generationConfig": {"temperature": temperature, "maxOutputTokens": 1024},
        }
        if json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"
        last_error = "Gemini yanıt vermedi."
        for model in MODELS:
            url = f"{API_ROOT}/models/{model}:generateContent"
            try:
                resp = self.session.post(url, params={"key": self.api_key}, json=body, timeout=timeout,
                                         headers={"Content-Type": "application/json"})
            except requests.exceptions.Timeout:
                last_error = "Gemini isteği zaman aşımına uğradı."
                continue
            except requests.exceptions.RequestException as exc:
                raise GeminiError(f"Gemini bağlantı hatası: {exc.__class__.__name__}")
            if resp.status_code == 200:
                try:
                    payload = resp.json()
                    candidates = payload.get("candidates") or []
                    parts = candidates[0]["content"]["parts"]
                    text = "".join(p.get("text", "") for p in parts).strip()
                except (ValueError, KeyError, IndexError, TypeError):
                    last_error = "Gemini yanıtı okunamadı."
                    continue
                if text:
                    self.model = model
                    return text
                last_error = "Gemini boş yanıt döndürdü."
            elif resp.status_code in (400, 403):
                raise GeminiError("Gemini: API anahtarı geçersiz veya yetkisiz (400/403).")
            elif resp.status_code == 404:
                last_error = f"Model bulunamadı: {model}"
                continue
            elif resp.status_code == 429:
                raise GeminiError("Gemini: ücretsiz kota / istek sınırı aşıldı (429). Biraz sonra deneyin.")
            else:
                last_error = f"Gemini hatası (HTTP {resp.status_code})."
        raise GeminiError(last_error)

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
