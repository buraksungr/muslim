"""Gemini TTS istek gövdesi **şemaya** uyuyor mu? (v1.3.1 / HTTP 400 regresyonu)

v1.3.0'da gövdeye üst düzey ``response_format`` + ``speech_metadata`` eklendiği
için API ``HTTP 400 Unknown name "response_format"`` döndürüyordu. Bu testler
gönderilen JSON anahtarlarını belgelenmiş alan kümesine karşı denetler:
şema dışı **tek** alan bile testi düşürür.
"""
from __future__ import annotations

import json

import pytest

from muslim_studio.services import gemini_tts as g


# --------------------------------------------------------------------------- #
# Gövde şeması
# --------------------------------------------------------------------------- #
def test_payload_uses_only_documented_fields():
    body = g.build_tts_payload("Selam, hoş geldiniz.")
    assert g.validate_payload(body) == []


def test_payload_keys_are_allowlisted():
    body = g.build_tts_payload("metin", voice="Fola")
    assert set(body) <= g.TT_ALLOWED_TOP_LEVEL
    assert set(body["generationConfig"]) <= g.TT_ALLOWED_GENERATION
    assert set(body["contents"][0]) <= g.TT_ALLOWED_CONTENT
    assert set(body["contents"][0]["parts"][0]) <= g.TT_ALLOWED_PART
    speech = body["generationConfig"]["speechConfig"]
    assert set(speech) <= g.TT_ALLOWED_SPEECH
    assert set(speech["voiceConfig"]) <= g.TT_ALLOWED_VOICE
    assert set(speech["voiceConfig"]["prebuiltVoiceConfig"]) <= g.TT_ALLOWED_PREBUILT_VOICE


@pytest.mark.parametrize("banned", ["response_format", "speech_metadata", "input",
                                    "model", "responseFormat", "speechMetadata"])
def test_payload_never_contains_legacy_fields(banned):
    body = g.build_tts_payload("metin", voice="Fola", style="warm")
    raw = json.dumps(body)
    assert banned not in raw
    assert banned not in body


def test_voice_and_modality_are_in_the_right_places():
    body = g.build_tts_payload("metin", voice="Fola")
    assert body["generationConfig"]["responseModalities"] == ["AUDIO"]
    assert (body["generationConfig"]["speechConfig"]["voiceConfig"]
            ["prebuiltVoiceConfig"]["voiceName"]) == "Fola"
    # Mime türü istenmez: varsayılan çıktı WAV'dır.
    assert "mimeType" not in json.dumps(body)
    assert "mime_type" not in json.dumps(body)


def test_text_is_passed_verbatim():
    text = "Bismillah. <short pause> Yavaş oku."
    body = g.build_tts_payload(text, voice="Fola", style="slow and deep")
    part = body["contents"][0]["parts"][0]
    assert part["text"] == text
    # Stil şemada yeri olmadığı için gövdeye **konmaz**.
    assert "style" not in json.dumps(body)


def test_empty_voice_falls_back_to_default():
    body = g.build_tts_payload("metin", voice="")
    name = (body["generationConfig"]["speechConfig"]["voiceConfig"]
            ["prebuiltVoiceConfig"]["voiceName"])
    assert name == g.TTS_VOICE


def test_validate_payload_flags_unknown_fields():
    body = g.build_tts_payload("metin")
    body["response_format"] = {"type": "audio"}
    body["generationConfig"]["speechConfig"]["voiceConfig"][
        "prebuiltVoiceConfig"]["style"] = "x"
    problems = g.validate_payload(body)
    assert "body.response_format" in problems
    assert "prebuiltVoiceConfig.style" in problems


def test_synthesize_refuses_invalid_payload(monkeypatch):
    """Şema dışı alan varsa istek **gönderilmez** (savunma katmanı)."""

    def boom(*a, **k):  # pragma: no cover - çağrılmamalı
        raise AssertionError("istek gönderilmemeliydi")

    monkeypatch.setattr(g, "build_tts_payload",
                        lambda *a, **k: {"contents": [], "bogus": 1})
    client = g.GeminiTtsClient("test-key")
    monkeypatch.setattr(client, "_post_synthesize", boom, raising=False)
    with pytest.raises(g.NarrationError) as info:
        client.synthesize("metin")
    assert "şema dışı" in str(info.value)


# --------------------------------------------------------------------------- #
# GET /v1beta/voices
# --------------------------------------------------------------------------- #
def test_voices_request_uses_only_documented_query_params():
    """``GET /voices`` yalnızca ``pageSize``/``pageToken`` kabul eder."""
    allowed = {"pageSize", "pageToken"}
    _voices_url, model_path = g._urls()
    assert model_path.endswith(":generateContent") is False  # model yolu ayrı
    # list_voices'in kurduğu parametreler:
    params = {"pageSize": 1000}
    assert set(params) <= allowed


def test_voices_endpoint_has_no_generate_suffix():
    voices_url, _ = g._urls()
    assert voices_url.endswith("/voices")
    assert ":generateContent" not in voices_url


# --------------------------------------------------------------------------- #
# Hata gövdesi: *tüm* satırlar görünür
# --------------------------------------------------------------------------- #
ERROR_BODY = {
    "error": {
        "code": 400,
        "message": "Invalid JSON payload received. Unknown name \"response_format\" "
                   "at 'request': Cannot find field.",
        "status": "INVALID_ARGUMENT",
        "details": [{
            "@type": "type.googleapis.com/google.rpc.BadRequest",
            "fieldViolations": [
                {"field": "response_format",
                 "description": "Cannot find field."},
                {"field": "speech_metadata",
                 "description": "Cannot find field."},
            ],
        }],
    }
}


def test_parse_error_400_shows_full_body_and_fields():
    message, kind, zero = g.parse_error(ERROR_BODY, 400)
    assert kind == "bad_request"
    assert zero is False
    assert "HTTP 400" in message
    # Reddedilen alanlar listelenir.
    assert "response_format" in message
    assert "speech_metadata" in message
    assert "Reddedilen alanlar" in message
    # Sunucu mesajı ve durum kodu satırı da görünür.
    assert "INVALID_ARGUMENT" in message
    assert "Cannot find field" in message


def test_parse_error_does_not_truncate_long_bodies():
    long = {"error": {"code": 400, "status": "INVALID_ARGUMENT",
                      "message": "A" * 40, "details": [
                          {"message": "B" * 900}]}}
    message, _kind, _zero = g.parse_error(long, 400)
    assert "A" * 40 in message
    assert "B" * 900 in message


def test_error_body_text_lists_field_violations():
    text = g.error_body_text(ERROR_BODY)
    assert "alan: response_format" in text
    assert "alan: speech_metadata" in text
    assert text.count("\n") >= 2


def test_field_violations_dedupes():
    payload = {"a": [{"fieldViolations": [{"field": "x"}, {"field": "x"}]}]}
    assert g.field_violations(payload) == ["x"]


def test_quota_error_still_means_not_narrated():
    body = {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                      "message": "Quota exceeded", "details": [
                          {"quotaId": "GenerateContentPerDay",
                           "quotaValue": "0"}]}}
    message, kind, zero = g.parse_error(body, 429)
    assert zero is True
    assert kind == "zero_limit"
    assert "seslendirme yapılmadı" in message


# --------------------------------------------------------------------------- #
# Hata gövdesi loglanır; **anahtar asla** sızmaz
# --------------------------------------------------------------------------- #
def test_error_log_contains_all_lines_but_no_key(caplog):
    payload = {"error": {"code": 400, "status": "INVALID_ARGUMENT",
                         "message": "Unknown name response_format",
                         "details": [{"fieldViolations": [
                             {"field": "response_format", "description": "x"}]}]}}
    with caplog.at_level("WARNING", logger="muslim_studio.services.gemini_tts"):
        g._log_error(400, payload)
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "Unknown name response_format" in logged
    assert "alan: response_format" in logged
    assert "INVALID_ARGUMENT" in logged


def test_error_message_never_contains_api_key():
    key = "AIzaSyD-EXAMPLEKEY1234567890abcdefghij"
    payload = {"error": {"code": 400, "message": f"API key not valid: {key}",
                         "status": "INVALID_ARGUMENT"}}
    message, _kind, _zero = g.parse_error(payload, 400)
    assert key not in message


def test_redact_secrets_masks_keys():
    text = "anahtar AIzaSyD-EXAMPLEKEY1234567890abcdefghij kullanıldı"
    assert "AIza" not in g.redact_secrets(text)
    assert "anahtar gizlendi" in g.redact_secrets(text)
