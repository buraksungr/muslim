"""Gemini model keşfi/yedekleme ve Cloudflare model seçimi testleri.

Sahte (fake) API yanıtlarıyla; **ağa çıkılmaz**. Amaç: Google bir modeli
emekliye ayırdığında uygulamanın kırılmaması ("Model bulunamadı:
gemini-1.5-flash" hatasının geri dönmemesi).
"""
from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import urlencode

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from muslim_studio.services import gemini  # noqa: E402
from muslim_studio.services.cloudflare import CloudflareClient  # noqa: E402


# --------------------------------------------------------------------------- #
# Sahte oturum
# --------------------------------------------------------------------------- #
class FakeResponse:
    def __init__(self, status_code: int = 200, payload=None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text or str(self._payload)
        self.headers: dict[str, str] = {}
        self.ok = 200 <= status_code < 300

    def json(self):
        return self._payload

    def raise_for_status(self) -> None:
        if not self.ok:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


class FakeSession:
    """Yol → yanıt listesi. Yollar sırayla tüketilir (gerçek ağ yok)."""

    def __init__(self, routes: dict[str, list[FakeResponse]]) -> None:
        self.routes = {key: list(value) for key, value in routes.items()}
        self.calls: list[tuple[str, str, dict]] = []
        self.headers: dict[str, str] = {}

    def _dispatch(self, method: str, url: str, kwargs: dict) -> FakeResponse:
        self.calls.append((method, url, kwargs))
        params = kwargs.get("params") or {}
        full = url + ("?" + urlencode(params) if params else "")
        # En uzun eşleşen anahtar kazanır; tükenmiş anahtarlar atlanır
        matches = [k for k in sorted(self.routes, key=len, reverse=True) if k in full]
        for key in matches:
            responses = self.routes[key]
            if responses:
                return responses.pop(0)
        if matches:
            raise AssertionError(f"Beklenmeyen ekstra istek: {full}")
        raise AssertionError(f"Tanımsız yol: {full}")

    def get(self, url: str, **kwargs):
        return self._dispatch("GET", url, kwargs)

    def post(self, url: str, **kwargs):
        return self._dispatch("POST", url, kwargs)

    def request(self, method: str, url: str, **kwargs):
        return self._dispatch(method, url, kwargs)


def _model(name: str, methods=("generateContent",)) -> dict:
    return {
        "name": f"models/{name}",
        "displayName": name,
        "supportedGenerationMethods": list(methods),
        "inputTokenLimit": 1000,
        "outputTokenLimit": 100,
    }


def _list_payload(*names: str, methods=("generateContent",)) -> dict:
    return {"models": [_model(n, methods) for n in names]}


def _generate_payload(text: str = '{"title": "Başlık", "description": "Açıklama"}') -> dict:
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


# --------------------------------------------------------------------------- #
# Sıralama mantığı (saf fonksiyonlar)
# --------------------------------------------------------------------------- #
def test_pick_best_model_prefers_stable_flash() -> None:
    payload = _list_payload(
        "gemini-1.5-flash",            # eski/emekli
        "gemini-2.5-pro",
        "gemini-2.5-flash",
        "gemini-2.5-flash-preview-09-2025",
        "gemini-2.5-flash-lite",
        "text-embedding-004",
        "gemini-2.5-flash-image",
    )
    models = gemini.parse_models_payload(payload)
    best = gemini.pick_best_model(models)
    assert best == "gemini-2.5-flash", best
    # ham model adları daima "models/" öneki olmadan tutulur
    assert all(not m.name.startswith("models/") for m in models)


def test_pick_best_model_skips_vision_only_and_tts() -> None:
    payload = {"models": [
        _model("gemini-2.0-flash-live", methods=("bidiGenerateContent",)),
        _model("gemini-2.0-flash-preview-tts"),
        _model("gemini-2.0-flash-001"),
    ]}
    models = gemini.parse_models_payload(payload)
    # ayrıştırma tüm modelleri tutar; seçim yalnızca uygun olanı alır
    assert len(models) == 3
    assert gemini.pick_best_model(models) == "gemini-2.0-flash-001"


def test_pick_best_model_falls_back_to_flash_lite_then_any() -> None:
    lite = gemini.parse_models_payload(_list_payload("gemini-3.1-flash-lite"))
    assert gemini.pick_best_model(lite) == "gemini-3.1-flash-lite"
    other = gemini.parse_models_payload(_list_payload("gemini-9-mega"))
    assert gemini.pick_best_model(other) == "gemini-9-mega"
    assert gemini.pick_best_model([]) is None


def _info(name: str) -> gemini.ModelInfo:
    return gemini.ModelInfo(name=name, methods=["generateContent"])


def test_is_stable_flash_excludes_preview_lite_and_special() -> None:
    assert gemini.is_stable_flash(_info("gemini-2.5-flash"))
    assert gemini.is_stable_flash(_info("gemini-2.5-flash-001"))
    assert not gemini.is_stable_flash(_info("gemini-2.5-flash-preview-09-2025"))
    assert not gemini.is_stable_flash(_info("gemini-2.5-flash-lite"))
    assert not gemini.is_stable_flash(_info("gemini-2.5-flash-image"))
    assert not gemini.is_stable_flash(_info("gemini-2.5-flash-exp"))
    assert gemini.is_flash_lite(_info("gemini-2.5-flash-lite"))


def test_rank_models_is_deterministic() -> None:
    models = gemini.parse_models_payload(
        _list_payload("gemini-2.0-flash", "gemini-2.5-flash", "gemini-2.5-pro"))
    first = [m.name for m in gemini.rank_models(models)]
    second = [m.name for m in gemini.rank_models(models)]
    assert first == second
    assert first[0] == "gemini-2.5-flash"


def test_parse_models_payload_tolerates_garbage() -> None:
    assert gemini.parse_models_payload({}) == []
    assert gemini.parse_models_payload({"models": "bozuk"}) == []
    assert gemini.parse_models_payload({"models": [{"name": ""}, {"foo": 1}]}) == []


# --------------------------------------------------------------------------- #
# API çağrıları
# --------------------------------------------------------------------------- #
def test_list_models_uses_header_and_paginates() -> None:
    session = FakeSession({
        "&pageToken=": [FakeResponse(200, {
            "models": [_model("gemini-2.5-flash-lite")]})],
        "v1beta/models?": [FakeResponse(200, {
            "models": [_model("gemini-2.5-flash")], "nextPageToken": "T2"})],
    })
    client = gemini.GeminiClient(api_key="test-key", session=session)
    models = client.list_models()
    assert [m.name for m in models] == ["gemini-2.5-flash", "gemini-2.5-flash-lite"]
    for _method, url, kwargs in session.calls:
        assert kwargs["headers"]["x-goog-api-key"] == "test-key"
        assert "key=" not in url          # anahtar URL'de olmamalı
    assert session.calls[1][2]["params"]["pageToken"] == "T2"   # sayfa jetonu params'ta


def test_resolve_model_uses_preference_then_best() -> None:
    session = FakeSession({"v1beta/models?": [
        FakeResponse(200, _list_payload("gemini-2.5-flash", "gemini-2.5-pro"))]})
    client = gemini.GeminiClient(api_key="k", session=session)
    assert client.resolve_model() == "gemini-2.5-flash"
    session2 = FakeSession({"v1beta/models?": [
        FakeResponse(200, _list_payload("gemini-2.5-flash", "gemini-2.5-pro"))]})
    preferred = gemini.GeminiClient(api_key="k", session=session2, preferred_model="gemini-2.5-pro")
    assert preferred.resolve_model() == "gemini-2.5-pro"


def test_retired_model_404_is_retried_with_next_model() -> None:
    """Eski model emekliye ayrıldıysa (404) yeni modelle devam edilmeli."""
    session = FakeSession({
        "gemini-1.5-flash:generateContent": [
            FakeResponse(404, {"error": {"message": "models/gemini-1.5-flash is not found"}})],
        "v1beta/models?": [FakeResponse(200, _list_payload(
            "gemini-1.5-flash", "gemini-2.5-flash")),
            FakeResponse(200, _list_payload("gemini-2.5-flash"))],
        "gemini-2.5-flash:generateContent": [FakeResponse(200, _generate_payload())],
    })
    client = gemini.GeminiClient(api_key="k", session=session,
                                 preferred_model="gemini-1.5-flash")
    result = client.suggest_metadata(title="Deneme")
    assert result.title == "Başlık"
    assert client.model == "gemini-2.5-flash"       # yeni modelle başarılı oldu
    assert any("gemini-1.5-flash" in note for note in client.notices)


def test_all_models_missing_raises_model_error() -> None:
    session = FakeSession({
        "generateContent": [FakeResponse(404, {"error": {"message": "not found"}})
                            for _ in range(6)],
        "v1beta/models?": [FakeResponse(200, _list_payload("gemini-1.5-flash"))] * 4,
    })
    client = gemini.GeminiClient(api_key="k", session=session,
                                 preferred_model="gemini-1.5-flash")
    try:
        client.suggest_metadata(title="x")
    except gemini.GeminiError as exc:
        assert exc.kind == "model"
        assert "model" in str(exc).lower() or "Model" in str(exc)
    else:                                  # pragma: no cover
        raise AssertionError("Model hatası bekleniyordu")


def test_quota_429_gives_clear_turkish_message() -> None:
    session = FakeSession({
        "v1beta/models?": [FakeResponse(200, _list_payload("gemini-2.5-flash"))],
        "gemini-2.5-flash:generateContent": [
            FakeResponse(429, {"error": {"message": "Resource exhausted"}})]})
    client = gemini.GeminiClient(api_key="k", session=session,
                                 preferred_model="gemini-2.5-flash")
    try:
        client.suggest_metadata(title="x")
    except gemini.GeminiError as exc:
        assert exc.kind == "quota"
        message = str(exc) or gemini.quota_message()
        assert "kota" in message.lower()
        assert "429" in gemini.quota_message()
    else:                                  # pragma: no cover
        raise AssertionError("Kota hatası bekleniyordu")


def test_invalid_key_401_is_auth_error() -> None:
    session = FakeSession({"v1beta/models?": [
        FakeResponse(400, {"error": {"message": "API key not valid"}})]})
    client = gemini.GeminiClient(api_key="bad", session=session)
    try:
        client.list_models()
    except gemini.GeminiError as exc:
        assert exc.kind == "auth"
        assert "anahtar" in str(exc).lower()
    else:                                  # pragma: no cover
        raise AssertionError("Anahtar hatası bekleniyordu")


def test_test_connection_reports_model_name() -> None:
    session = FakeSession({
        "v1beta/models?": [FakeResponse(200, _list_payload("gemini-2.5-flash"))],
        "generateContent": [FakeResponse(200, _generate_payload("Merhaba"))],
    })
    client = gemini.GeminiClient(api_key="k", session=session)
    model, notices = client.test_connection()
    assert model == "gemini-2.5-flash"
    assert isinstance(notices, list)


def test_system_guard_forbids_sacred_text() -> None:
    guard = gemini.SYSTEM_GUARD.lower()
    assert "ayet" in guard
    assert "yazma" in guard or "üretme" in guard


# --------------------------------------------------------------------------- #
# Cloudflare görsel modeli
# --------------------------------------------------------------------------- #
def test_cloudflare_model_is_configurable() -> None:
    client = CloudflareClient("acc", "tok")
    assert client.model == "@cf/black-forest-labs/flux-1-schnell"
    assert "flux-1-schnell" in client._url()
    custom = CloudflareClient("acc", "tok", model="@cf/stabilityai/stable-diffusion-xl-base-1.0")
    assert "stable-diffusion-xl" in custom._url()
    from muslim_studio.services import cloudflare as cf

    assert len(cf.SUGGESTED_IMAGE_MODELS) >= 2


def test_cloudflare_404_and_429_messages_are_readable() -> None:
    session = FakeSession({"flux": [FakeResponse(404, text="model not found")]})
    client = CloudflareClient("acc", "tok", session=session)
    try:
        client.generate("test")
    except Exception as exc:                       # noqa: BLE001
        message = str(exc)
        assert "model" in message.lower()
        assert "stderr" not in message.lower()
    else:                                          # pragma: no cover
        raise AssertionError("Hata bekleniyordu")


# --------------------------------------------------------------------------- #
# 429 ayrımı (v1.1.0): "limit: 0" ile gerçek kota farklı davranmalı
# --------------------------------------------------------------------------- #
def _quota_payload(quota_id: str, value: str, retry: str = "") -> dict:
    details = [{
        "@type": "type.googleapis.com/google.rpc.QuotaFailure",
        "violations": [{"quotaId": quota_id, "quotaValue": value}],
    }]
    if retry:
        details.append({"@type": "type.googleapis.com/google.rpc.RetryInfo",
                        "retryDelay": retry})
    return {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                      "message": "You exceeded your current quota", "details": details}}


def test_classify_quota_zero_limit_vs_rate_vs_daily() -> None:
    zero = _quota_payload("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "0")
    kind, limit, _retry, quota_id = gemini.classify_quota(zero)
    assert kind == "zero_limit" and limit == 0
    assert "PerDay" in quota_id

    daily = _quota_payload("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "20")
    assert gemini.classify_quota(daily)[0] == "daily"

    rate = _quota_payload("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "5",
                          retry="23s")
    kind, limit, retry, _qid = gemini.classify_quota(rate)
    assert kind == "rate" and limit == 5 and retry == 23.0

    assert gemini.classify_quota({"error": {"message": "boom"}})[0] == "unknown"
    assert gemini.classify_quota(None)[0] == "unknown"


def test_zero_limit_falls_back_to_next_model() -> None:
    """limit: 0 → beklemek anlamsız; otomatik olarak flash-lite denenmeli."""
    zero = _quota_payload("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "0")
    session = FakeSession({
        "v1beta/models?": [FakeResponse(200, _list_payload(
            "gemini-2.5-flash", "gemini-2.5-flash-lite"))],
        "gemini-2.5-flash:generateContent": [FakeResponse(429, zero)],
        "gemini-2.5-flash-lite:generateContent": [
            FakeResponse(200, _generate_payload())],
    })
    client = gemini.GeminiClient(api_key="k", session=session,
                                 preferred_model="gemini-2.5-flash")
    suggestion = client.suggest_metadata(title="Sabır")
    assert suggestion.title == "Başlık"
    assert client.model == "gemini-2.5-flash-lite"
    assert any("limit 0" in note for note in client.notices)
    urls = [call[1] for call in session.calls]
    assert any("gemini-2.5-flash-lite:generateContent" in url for url in urls)


def test_zero_limit_on_all_models_reports_zero_limit() -> None:
    zero = _quota_payload("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "0")
    session = FakeSession({
        "v1beta/models?": [FakeResponse(200, _list_payload("gemini-2.5-flash"))],
        "gemini-2.5-flash:generateContent": [FakeResponse(429, zero)] * 4,
        "gemini-flash-latest:generateContent": [FakeResponse(429, zero)] * 4,
    })
    client = gemini.GeminiClient(api_key="k", session=session,
                                 preferred_model="gemini-2.5-flash")
    try:
        client.suggest_metadata(title="x")
    except gemini.GeminiQuotaError as exc:
        assert exc.zero_limit is True
        assert exc.failed_models
        message = str(exc)
        assert "beklemek işe yaramaz" in message.lower()
        assert "Denenen modeller" in message
    else:                                   # pragma: no cover
        raise AssertionError("Kota hatası bekleniyordu")


def test_real_rate_limit_raises_immediately_with_retry_hint() -> None:
    """limit: 0 değilse model değiştirmek anlamsız: hemen anlaşılır hata."""
    rate = _quota_payload("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "5",
                          retry="23s")
    session = FakeSession({
        "v1beta/models?": [FakeResponse(200, _list_payload(
            "gemini-2.5-flash", "gemini-2.5-flash-lite"))],
        "gemini-2.5-flash:generateContent": [FakeResponse(429, rate)],
    })
    client = gemini.GeminiClient(api_key="k", session=session,
                                 preferred_model="gemini-2.5-flash")
    try:
        client.suggest_metadata(title="x")
    except gemini.GeminiQuotaError as exc:
        assert exc.zero_limit is False
        assert exc.retry_after == 23.0
        assert "23 sn" in str(exc)
    else:                                   # pragma: no cover
        raise AssertionError("Kota hatası bekleniyordu")
    # sıradaki model denenmedi (yalnızca bir generateContent isteği)
    posts = [c for c in session.calls if c[0] == "POST"]
    assert len(posts) == 1
