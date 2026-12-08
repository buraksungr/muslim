"""Uçtan uca: sahte Gemini sunucusu → seslendirme → karışım → MP4.

Kullanıcı kabul ölçütü: "fake TTS server → voice list, synthesis, preview plays,
render contains audio (ffprobe)". Bu test:

1. Gerçek bir yerel HTTP sunucusuyla ``/v1beta/voices`` ve ``generateContent``
   yanıtlar (taşıma katmanı, fonksiyon taklidi değil).
2. ``render_video`` çağırır — ara katman yok.
3. Çıkan MP4'te **ses akışı** olduğunu ffprobe ile doğrular.
4. Hata durumunda (geçersiz anahtar) videonun **yine üretildiğini** ve nedeninin
   kullanıcıya söylendiğini doğrular (sessiz devam).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys

import pytest

from tests.test_narration_transport import KEY, FakeGemini, make_wav

pytestmark = pytest.mark.slow


def ffmpeg_bin() -> str:
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
    from muslim_studio.core.writer import ffmpeg_path

    return ffmpeg_path()


def has_audio(mp4_path) -> bool:
    ffmpeg = ffmpeg_bin()
    ffprobe = str(__import__("pathlib").Path(ffmpeg).with_name(
        "ffprobe" + (".exe" if ffmpeg.endswith(".exe") else "")))
    if not __import__("pathlib").Path(ffprobe).is_file():
        # ffprobe yoksa ffmpeg ile sessizlik/gövde kontrolü
        result = subprocess.run([ffmpeg, "-hide_banner", "-i", str(mp4_path)],
                                capture_output=True, text=True)
        return "Audio:" in result.stderr
    result = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "a", "-show_entries",
         "stream=codec_type", "-of", "json", str(mp4_path)],
        capture_output=True, text=True)
    if result.returncode != 0:
        return False
    try:
        return bool(json.loads(result.stdout).get("streams"))
    except ValueError:
        return False


@pytest.fixture()
def fake(monkeypatch):
    from muslim_studio.services import gemini_tts

    with FakeGemini() as server:
        monkeypatch.setattr(gemini_tts, "API_ROOT", server.root + "/v1beta")
        server.wav = make_wav(seconds=2.0)
        yield server


def spec_with_narration(duration: float = 6.0):
    from muslim_studio.core.models import VideoSpec

    spec = VideoSpec()
    spec.duration = duration
    spec.fps = 24
    spec.width, spec.height = 540, 960
    spec.text.body = "Kısa bir deneme metni buraya."
    spec.narration.enabled = True
    spec.narration.lead_in = 0.5
    spec.narration.tail = 0.5
    spec.music.mode = "builtin"
    return spec


def test_render_contains_narration_audio(fake, tmp_path, monkeypatch):
    monkeypatch.setenv("MUSLIM_STUDIO_HOME", str(tmp_path))
    from muslim_studio.core.renderer import render_video
    from muslim_studio.core.runner import JobContext

    settings = {"gemini_api_keys": [{"key": KEY, "status": "ok", "added": 0.0}],
                "gemini_api_key": KEY}
    spec = spec_with_narration(6.0)
    out = tmp_path / "out"
    result = render_video(spec, out, settings, JobContext(), crf=28, preset="ultrafast")
    video = result.video_path
    assert video.is_file()
    assert has_audio(video), "render ses akışı içermeli (anlatım)"
    # Video süresi anlatıma uyar (2.0 sn ses + 0.5 giriş + 0.5 kuyruk)
    assert 2.8 <= result.duration <= 3.4
    assert result.frames == round(result.duration * spec.fps)
    # Anlatım WAV'ı önbelleğe yazıldı
    assert spec.narration.path and spec.narration.path.endswith(".wav")
    assert spec.narration.duration > 0


def test_render_continues_without_narration_on_bad_key(fake, tmp_path, monkeypatch):
    """Geçersiz anahtar → video **yine** üretilir; neden kullanıcıya söylenir."""
    monkeypatch.setenv("MUSLIM_STUDIO_HOME", str(tmp_path))
    from muslim_studio.core.renderer import render_video
    from muslim_studio.core.runner import JobContext

    fake.fail_tts = 400
    settings = {"gemini_api_keys": [{"key": "AIza" + "Z" * 35, "status": "ok",
                                     "added": 0.0}]}
    spec = spec_with_narration(5.0)
    out = tmp_path / "out2"
    result = render_video(spec, out, settings, JobContext(), crf=28, preset="ultrafast")
    assert result.video_path.is_file()
    # Uyarı Türkçe ve ham Python metni içermiyor
    joined = "\n".join(result.warnings)
    assert "anahtar" in joined.lower()
    assert "has no attribute" not in joined
    assert "AttributeError" not in joined
