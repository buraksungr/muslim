"""Seslendirme zinciri — **HTTP taşıma katmanında** sahte sunucu ile testler.

Kullanıcı isteği: testler fonksiyon taklidi (monkeypatch) değil, gerçek HTTP
taşıma katmanını taklit etmeli; böylece "module has no attribute" gibi **kablo
hataları** yakalanır. Bu dosya gerçek bir soket üzerinde çalışan küçük bir HTTP
sunucusu kullanır ve ``requests`` gerçek istek atar:

* ``GET  /v1beta/voices``                    → ses listesi
* ``POST /v1beta/models/...:generateContent`` → WAV (RIFF) gövdesi
* 429 (günlük limit / sıfır limit / hız sınırı), 400 (geçersiz anahtar)

Test edilen zincir: ``narration_service → keys.KeyRotator → GeminiTtsClient``.
"""
from __future__ import annotations

import json
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from muslim_studio.services import gemini_tts, narration_service


# --------------------------------------------------------------------------- #
# WAV yardımcıları
# --------------------------------------------------------------------------- #
def make_wav(seconds: float = 1.2, rate: int = 24000, freq: float = 220.0) -> bytes:
    import math

    frames = int(seconds * rate)
    data = bytearray()
    for i in range(frames):
        sample = int(9000 * math.sin(2 * math.pi * freq * i / rate))
        data += struct.pack("<h", sample)
    header = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt "
    header += struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
    header += b"data" + struct.pack("<I", len(data))
    return header + bytes(data)


# --------------------------------------------------------------------------- #
# Sahte Gemini sunucusu
# --------------------------------------------------------------------------- #
class FakeGemini:
    """Küçük, durum tutan HTTP sunucusu (gerçek soket, gerçek ``requests``)."""

    def __init__(self):
        self.requests: list[dict] = []
        self.voices = ["Fola", "Puck", "Charon"]
        self.wav = make_wav()
        self.key_status: dict[str, int] = {}      # anahtar → HTTP kodu
        self.fail_voices: int = 0
        self.fail_tts: int = 0
        self.zero_limit_keys: set[str] = set()
        self.rate_limit_keys: set[str] = set()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    # -- yaşam döngüsü -------------------------------------------------- #
    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    @property
    def root(self) -> str:
        host, port = self._server.server_address
        return f"http://{host}:{port}"

    # -- yardımcılar ------------------------------------------------------ #
    def calls(self, path_part: str) -> list[dict]:
        return [r for r in self.requests if path_part in r["path"]]

    def _error(self, code: int, status: str, message: str) -> tuple[int, bytes]:
        body = {"error": {"code": code, "status": status, "message": message}}
        return code, json.dumps(body).encode()

    def _handler(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):        # sessiz
                pass

            def _send(self, code: int, body: bytes, ctype: str = "application/json"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _key(self) -> str:
                query = parse_qs(urlparse(self.path).query)
                header = self.headers.get("x-goog-api-key", "")
                return header or (query.get("key", [""])[0])

            def do_GET(self):                # noqa: N802
                fake.requests.append({"method": "GET", "path": self.path})
                if fake.fail_voices:
                    code = fake.fail_voices
                    self._send(*fake._error(code, "RESOURCE_EXHAUSTED", "quota"))
                    return
                if not self.path.startswith("/v1beta/voices"):
                    self._send(*fake._error(404, "NOT_FOUND", "yok"))
                    return
                body = {"voices": [
                    {"name": f"models/gemini-3.8-flash-tts/voices/{v}",
                     "voiceId": v, "languageCodes": ["tr-TR"]} for v in fake.voices
                ]}
                self._send(200, json.dumps(body).encode())

            def do_POST(self):                # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                payload = self.rfile.read(length) if length else b"{}"
                key = self._key()
                fake.requests.append({"method": "POST", "path": self.path,
                                      "key": key, "body": payload.decode()})
                if key in fake.zero_limit_keys:
                    self._send(*fake._error(
                        429, "RESOURCE_EXHAUSTED",
                        "Quota exceeded for metric generate_content_free_tier_requests, "
                        "limit: 0, model: gemini-3.8-flash-tts"))
                    return
                if key in fake.rate_limit_keys:
                    self._send(*fake._error(
                        429, "RESOURCE_EXHAUSTED",
                        "Resource has been exhausted (e.g. check quota). Please retry"))
                    return
                if fake.fail_tts:
                    self._send(*fake._error(fake.fail_tts, "INVALID_ARGUMENT",
                                            "API key not valid"))
                    return
                if not key.startswith("AIza"):
                    self._send(*fake._error(400, "INVALID_ARGUMENT", "API key not valid"))
                    return
                if "generateContent" not in self.path:
                    self._send(*fake._error(404, "NOT_FOUND", "yok"))
                    return
                body = {
                    "candidates": [{
                        "content": {"parts": [{
                            "inlineData": {"mimeType": "audio/wav",
                                           "data": __import__("base64").b64encode(fake.wav).decode()}
                        }]}
                    }]
                }
                self._send(200, json.dumps(body).encode())

        return Handler


# --------------------------------------------------------------------------- #
# Fikstürler
# --------------------------------------------------------------------------- #
@pytest.fixture()
def fake(monkeypatch):
    with FakeGemini() as server:
        # Gerçek istemci bu adrese gitsin (API_ROOT taşıma katmanı seviyesinde)
        monkeypatch.setattr(gemini_tts, "API_ROOT", server.root + "/v1beta")
        monkeypatch.setattr(gemini_tts, "VOICES_URL", server.root + "/v1beta/voices")
        monkeypatch.setattr(narration_service, "gemini_tts", gemini_tts)
        yield server


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MUSLIM_STUDIO_HOME", str(tmp_path))
    from muslim_studio import config

    monkeypatch.setattr(config, "APP_DIR", tmp_path, raising=False)
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "cache", raising=False)
    return tmp_path


KEY = "AIza" + "A" * 35


def settings_with(key: str = KEY) -> dict:
    return {"gemini_api_keys": [{"key": key, "status": "ok", "added": 0.0}],
            "gemini_api_key": key}


# --------------------------------------------------------------------------- #
# 1) Ses listesi
# --------------------------------------------------------------------------- #
def test_list_voices_finds_fola(fake, home):
    outcome = narration_service.list_voices(settings_with())
    assert outcome.ok, outcome.detail
    assert outcome.voice_found is True
    assert outcome.voice == "Fola"
    assert len(outcome.voices) == 3
    assert fake.calls("/v1beta/voices")


def test_list_voices_case_insensitive(fake, home):
    fake.voices = ["FOLA", "puck"]
    outcome = narration_service.list_voices(settings_with())
    assert outcome.ok
    assert outcome.voice_found is True
    assert outcome.voice.upper() == "FOLA"


def test_list_voices_warns_when_fola_absent(fake, home):
    fake.voices = ["Puck", "Charon"]
    outcome = narration_service.list_voices(settings_with())
    assert outcome.ok                 # liste alındı
    assert outcome.voice_found is False
    assert outcome.voice == "Fola"    # başka sese geçilmez
    assert any("Fola" in w for w in outcome.warnings)


def test_list_voices_without_key(home):
    outcome = narration_service.list_voices({})
    assert not outcome.ok
    assert "anahtar" in outcome.message.lower()


# --------------------------------------------------------------------------- #
# 2) Ses üretimi (WAV/RIFF)
# --------------------------------------------------------------------------- #
def test_synthesize_writes_wav(fake, home):
    outcome = narration_service.synthesize("Merhaba dünya, bu bir deneme.", settings_with())
    assert outcome.ok, outcome.detail
    assert outcome.path is not None and outcome.path.exists()
    assert outcome.duration > 0.5
    assert gemini_tts.is_wav(outcome.path.read_bytes())
    posts = fake.calls("generateContent")
    assert posts, fake.requests
    body = json.loads(posts[0]["body"])
    # Model + generateContent şeması (v1.3.1: üst düzey ek alan YOK)
    assert "gemini-3.8-flash-tts" in posts[0]["path"]
    assert body["generationConfig"]["responseModalities"] == ["AUDIO"]
    assert (body["generationConfig"]["speechConfig"]["voiceConfig"]
            ["prebuiltVoiceConfig"]["voiceName"]) == "Fola"
    assert "response_format" not in body and "speech_metadata" not in body
    assert gemini_tts.validate_payload(body) == []


def test_synthesize_uses_cache_second_time(fake, home):
    first = narration_service.synthesize("önbellek denemesi", settings_with())
    assert first.ok and not first.cached
    second = narration_service.synthesize("önbellek denemesi", settings_with())
    assert second.ok and second.cached
    assert len(fake.calls("generateContent")) == 1


def test_synthesize_empty_text(home):
    outcome = narration_service.synthesize("   ", settings_with())
    assert not outcome.ok
    assert outcome.kind == "input"
    assert "metin" in outcome.message.lower()


def test_invalid_key_gives_turkish_message(fake, home):
    fake.fail_tts = 400
    outcome = narration_service.synthesize("deneme", settings_with("AIza" + "B" * 35))
    assert not outcome.ok
    assert outcome.kind == "auth"
    assert "anahtar" in outcome.message.lower()
    # Ham sunucu metni kısa mesajda olmamalı; yalnızca "Ayrıntıyı göster"de
    assert "API key not valid" not in outcome.message
    assert "API key not valid" in outcome.detail


# --------------------------------------------------------------------------- #
# 3) Kota / anahtar döndürme
# --------------------------------------------------------------------------- #
def test_quota_zero_limit_rotates_to_next_key(fake, home):
    bad = "AIza" + "C" * 35
    good = "AIza" + "D" * 35
    fake.zero_limit_keys = {bad}
    settings = {"gemini_api_keys": [{"key": bad, "status": "ok", "added": 0.0},
                                    {"key": good, "status": "ok", "added": 0.0}]}
    outcome = narration_service.synthesize("kota testi", settings)
    assert outcome.ok, outcome.detail
    # İki anahtar denendi (bad → good)
    assert len(fake.calls("generateContent")) == 2
    # Kötü anahtar soğumaya alındı
    statuses = {k["key"]: k["status"] for k in settings["gemini_api_keys"]}
    assert statuses[bad] == "quota"


def test_all_keys_exhausted_no_narration(fake, home):
    bad = "AIza" + "E" * 35
    fake.zero_limit_keys = {bad}
    outcome = narration_service.synthesize("kota", {"gemini_api_keys": [
        {"key": bad, "status": "ok", "added": 0.0}]})
    assert not outcome.ok
    assert outcome.kind in {"quota", "auth"}
    assert "anahtar" in outcome.message.lower()


def test_rate_limit_message(fake, home):
    key = "AIza" + "F" * 35
    fake.rate_limit_keys = {key}
    outcome = narration_service.synthesize("hız", {"gemini_api_keys": [
        {"key": key, "status": "ok", "added": 0.0}]})
    assert not outcome.ok
    assert "sınır" in outcome.message.lower() or "kota" in outcome.message.lower()


# --------------------------------------------------------------------------- #
# 4) Render öncesi hazırlık (sessiz devam)
# --------------------------------------------------------------------------- #
class _Spec:
    """Render öncesi hazırlık için asgari spec (her testte taze metin)."""
    _counter = 0

    class text:
        title = "Başlık"
        subtitle = "Alt başlık"
        body = "Bu bir deneme gövdesidir."

    def __init__(self, body: str = ""):
        _Spec._counter += 1
        self.text = type("text", (), {
            "title": f"Başlık {_Spec._counter}",
            "subtitle": "Alt başlık",
            "body": body or f"Bu {_Spec._counter}. deneme gövdesidir.",
        })
        self.narration = _Spec.__init_narration(self)
        self.duration = 9.0

    def __init_narration(self):
        from types import SimpleNamespace

        return SimpleNamespace(enabled=True, path="", duration=0.0, spoken_text="",
                               voice="Fola", style="", lead_in=1.5, tail=2.5,
                               duration_locked=False, error="")


def test_prepare_for_render_returns_path(fake, home):
    spec = _Spec()
    path, warnings = narration_service.prepare_for_render(spec, settings_with())
    assert path and path.endswith(".wav")
    assert spec.narration.path == path
    # Video süresi anlatıma göre ayarlandıysa bu bir **bilgi** uyarısıdır
    assert all("ayarlandı" in w or "sn" in w for w in warnings)


def test_prepare_for_render_failure_continues(fake, home):
    fake.fail_tts = 400
    spec = _Spec()
    path, warnings = narration_service.prepare_for_render(
        spec, settings_with("AIza" + "G" * 35))
    assert path == ""                  # video müzikle devam eder
    assert warnings and "anahtar" in warnings[0].lower()
    assert spec.narration.error


def test_prepare_for_render_disabled(home):
    spec = _Spec()
    spec.narration.enabled = False
    assert narration_service.prepare_for_render(spec, settings_with()) == ("", [])
