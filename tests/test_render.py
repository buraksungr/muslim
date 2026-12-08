"""Render hattı testleri: efektler, FFmpeg çıktısı, iptal, .txt yan dosyası.

Bunlar gerçek video kodlar; toplam süre ~1-2 dakika. Yalnızca hızlı doğrulama
için ``pytest -m "not slow"`` ile kısa testler seçilebilir.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from muslim_studio.core.effects import (  # noqa: E402
    DustField, GlowField, GrainField, OversizeSource, blur_fill_to_vertical, fit_cover,
    make_vignette,
)
from muslim_studio.core.models import VideoSpec  # noqa: E402
from muslim_studio.core.renderer import preview_frame, render_video  # noqa: E402
from muslim_studio.core.runner import CancelledError, JobContext  # noqa: E402
from muslim_studio.core.writer import ffmpeg_path  # noqa: E402

W, H = 1080, 1920


def _probe(path: Path) -> dict:
    """FFmpeg ile çıktıyı doğrular; (genişlik, yükseklik, fps, süre, codec)."""
    out = subprocess.run(
        [ffmpeg_path(), "-hide_banner", "-i", str(path)],
        capture_output=True, text=True, timeout=60,
    ).stderr
    info = {"raw": out}
    for line in out.splitlines():
        if "Video:" in line and "h264" in line:
            info["codec"] = "h264"
        if "Video:" in line and "yuv420p" in line:
            info["pix_fmt"] = "yuv420p"
        if "fps" in line and "Video:" in line:
            for token in line.split(","):
                if "fps" in token:
                    info["fps"] = int(float(token.strip().split(" ")[0]))
        if "Duration:" in line:
            stamp = line.split("Duration:")[1].split(",")[0].strip()
            hh, mm, ss = stamp.split(":")
            info["duration"] = int(hh) * 3600 + int(mm) * 60 + float(ss)
        if "Stream #0:0" in line and "1080x1920" in line:
            info["size"] = (1080, 1920)
        if "Video:" in line and "Audio:" in out:
            info["audio"] = True
    return info


def _spec(duration: float = 3.0) -> VideoSpec:
    spec = VideoSpec()
    spec.duration = duration
    spec.background.mode = "procedural"
    spec.background.procedural_preset = "archway"
    spec.background.glow_points = [[0.3, 0.5]]
    spec.text.body = "Bir\nİki"
    spec.text.title = "Test"
    return spec


# --------------------------------------------------------------------------- #
def test_ffmpeg_available() -> None:
    assert Path(ffmpeg_path()).exists()


def test_fit_cover_and_blur_fill() -> None:
    square = np.full((512, 512, 3), 128, np.uint8)
    out = fit_cover(square, 1080, 1920)
    assert out.shape == (1920, 1080, 3)
    blurred = blur_fill_to_vertical(square, 1080, 1920)
    assert blurred.shape == (1920, 1080, 3)
    # Ortadaki asıl görsel arka plandan farklı olmalı (blur+karartma)
    assert abs(int(blurred[10, 540].mean()) - int(blurred[960, 540].mean())) > 2


def test_oversize_source_margin() -> None:
    img = np.random.randint(0, 255, (H, W, 3), np.uint8)
    src = OversizeSource(img, W, H, 1.0, 1.07, 0.006, -0.01, "inout")
    need = src.kb.required_margin()
    assert src.source.shape[1] >= W * need * 0.99
    frame = src.render(0.5)
    assert frame.shape == (H, W, 3)
    # Kenar boşluğu/distorsiyon olmamalı: köşeler siyah değil
    assert frame[:20, :20].mean() > 5


def test_effects_do_not_crash() -> None:
    frame = np.zeros((H, W, 3), np.uint8)
    GlowField([[0.2, 0.2]], W, H).apply(frame, 1.0)
    DustField(10, W, H).apply(frame, 1.0)
    GrainField(W, H, 0.05).apply(frame, 3)
    vig = make_vignette(W, H, 0.5)
    assert frame.shape == (H, W, 3) and frame.dtype == np.uint8
    assert vig.shape == (H, W, 3)


def test_glow_is_additive() -> None:
    frame = np.zeros((H, W, 3), np.uint8)
    GlowField([[0.5, 0.5]], W, H, strength=1.0).apply(frame, 0.5)
    assert frame.sum() > 0
    assert frame[960, 540].mean() > frame[10, 10].mean()


def test_preview_frame_shape() -> None:
    frame = preview_frame(_spec(), 0.8, size=(360, 640), fast=True)
    assert frame.shape == (640, 360, 3)


# --------------------------------------------------------------------------- #
@pytest.mark.slow
def test_render_produces_valid_mp4(tmp_path: Path) -> None:
    spec = _spec(duration=3.0)
    spec.overlay.title = "Test Başlık"
    spec.overlay.hashtags = ["shorts"]
    result = render_video(spec, tmp_path, {}, JobContext(), crf=28, preset="ultrafast")
    assert result.video_path.exists()
    assert result.frames == 90
    info = _probe(result.video_path)
    assert info.get("codec") == "h264"
    assert info.get("pix_fmt") == "yuv420p"
    assert info.get("size") == (1080, 1920)
    assert info.get("fps") == 30
    assert abs(info.get("duration", 0) - 3.0) < 1.0
    assert "moov" not in info["raw"] or "faststart" not in info["raw"]
    # .txt yan dosyası
    assert result.sidecar_path is not None and result.sidecar_path.exists()
    text = result.sidecar_path.read_text(encoding="utf-8")
    assert "Test Başlık" in text and "#shorts" in text


@pytest.mark.slow
def test_cancel_removes_partial_file(tmp_path: Path) -> None:
    spec = _spec(duration=5.0)
    ctx = JobContext()

    calls = {"n": 0}

    def progress(value: float, message: str) -> None:
        calls["n"] += 1
        if calls["n"] > 3:
            ctx.cancel()

    ctx.progress_cb = progress
    with pytest.raises(CancelledError):
        render_video(spec, tmp_path, {}, ctx, crf=28, preset="ultrafast")
    leftovers = list(tmp_path.glob("*.mp4"))
    assert leftovers == [], "iptal edilen render yarım dosya bırakmamalı"


@pytest.mark.slow
def test_render_with_missing_audio_falls_back(tmp_path: Path) -> None:
    spec = _spec(duration=2.0)
    spec.audio.path = str(tmp_path / "yok.mp3")
    result = render_video(spec, tmp_path, {}, JobContext(), crf=30, preset="ultrafast")
    assert result.video_path.exists()


@pytest.mark.slow
def test_scenario_image_background(tmp_path: Path) -> None:
    """Kendi görseli: kare görsel 9:16'ya genişletilir."""
    img = np.zeros((600, 600, 3), np.uint8)
    img[200:400, 200:400] = (200, 120, 40)
    path = tmp_path / "kare.png"
    cv2.imwrite(str(path), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
    spec = _spec(duration=2.0)
    spec.background.mode = "image"
    spec.background.image_path = str(path)
    result = render_video(spec, tmp_path, {}, JobContext(), crf=30, preset="ultrafast")
    assert result.video_path.exists()
    assert result.background_mode == "image"


@pytest.mark.slow
def test_ai_without_keys_falls_back_to_procedural(tmp_path: Path) -> None:
    spec = _spec(duration=2.0)
    spec.background.mode = "ai"
    result = render_video(spec, tmp_path, {}, JobContext(), crf=30, preset="ultrafast")
    assert result.video_path.exists()
    assert result.background_mode == "procedural"
    assert any("prosedürel" in w.lower() for w in result.warnings)


def test_project_json_persists_spec(tmp_path: Path) -> None:
    from muslim_studio.core.models import Project

    project = Project(name="T")
    project.items = [_spec(4.0)]
    path = project.save(tmp_path / "p.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["items"][0]["duration"] == 4.0


def _make_tone(path: Path, seconds: float = 3.0) -> Path:
    subprocess.run(
        [ffmpeg_path(), "-y", "-v", "error", "-f", "lavfi",
         "-i", f"sine=frequency=220:duration={seconds}", "-c:a", "pcm_s16le", str(path)],
        check=True, capture_output=True, timeout=60,
    )
    return path


def _pcm_rms(path: Path, start: float, duration: float) -> float:
    """Videodan kısa bir ses parçasını çözüp RMS hesaplar (fade doğrulaması)."""
    proc = subprocess.run(
        [ffmpeg_path(), "-v", "error", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}",
         "-i", str(path), "-vn", "-f", "s16le", "-ac", "1", "-ar", "8000", "-"],
        capture_output=True, timeout=60,
    )
    audio = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32)
    if audio.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(audio ** 2)))


@pytest.mark.slow
def test_render_with_audio_and_fades(tmp_path: Path) -> None:
    tone = _make_tone(tmp_path / "tone.wav", 2.5)   # videodan kısa → döngü
    spec = _spec(duration=4.0)
    spec.audio.path = str(tone)
    spec.audio.volume = 0.5
    result = render_video(spec, tmp_path, {}, JobContext(), crf=30, preset="ultrafast")
    info = _probe(result.video_path)
    assert "Audio: aac" in info["raw"], "ses akışı eklenmeli"
    assert abs(info.get("duration", 0) - 4.0) < 1.0
    # 1 sn fade-in: ilk 0.2 sn'de ses çok düşük; ortada yüksek
    start_rms = _pcm_rms(result.video_path, 0.0, 0.2)
    mid_rms = _pcm_rms(result.video_path, 1.8, 0.2)
    end_rms = _pcm_rms(result.video_path, 3.85, 0.1)
    assert mid_rms > 0
    assert start_rms < mid_rms * 0.35, (start_rms, mid_rms)
    assert end_rms < mid_rms * 0.60, (end_rms, mid_rms)


# --------------------------------------------------------------------------- #
# Paketleme / dağıtım sözleşmeleri (CI'da kırılmasın diye burada doğrulanır)
# --------------------------------------------------------------------------- #
ROOT = Path(__file__).resolve().parent.parent


def test_launcher_entrypoint_is_importable() -> None:
    """PyInstaller giriş noktası (launcher.py) mutlak importlarla çalışmalı."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("ss_launcher", ROOT / "launcher.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)          # göreli import kırılırsa burada patlar
    assert callable(module.main if hasattr(module, "main") else module._run)


def test_selftest_module_runs_as_script() -> None:
    """``__main__.py`` script olarak da (frozen/dry-run) çalışabilmeli."""
    import subprocess
    import sys

    proc = subprocess.run(
        [sys.executable, str(ROOT / "muslim_studio" / "__main__.py"), "--version"],
        capture_output=True, text=True, timeout=120,
        env={**os.environ, "MUSLIM_STUDIO_HOME": str(ROOT / "userdata_test")},
    )
    assert proc.returncode == 0, proc.stderr[-800:]
    assert "Muslim Studio" in proc.stdout


def test_selftest_reports_ascii_marker(tmp_path) -> None:
    """Kodlamadan bağımsız sonuç işareti (Windows cp1252 konsolu) ve --log dosyası."""
    import subprocess
    import sys

    log = tmp_path / "selftest.log"
    proc = subprocess.run(
        [sys.executable, str(ROOT / "launcher.py"), "--selftest", "--log", str(log)],
        capture_output=True, text=True, timeout=180,
        encoding="cp1252", errors="replace",     # çocuk süreç cp1252 yazıyor
        env={**os.environ, "MUSLIM_STUDIO_HOME": str(tmp_path / "home"),
             "PYTHONIOENCODING": "cp1252"},   # Windows konsolunu taklit et
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "SELFTEST_RESULT=PASS" in proc.stdout
    assert "SELFTEST_RESULT=PASS" in log.read_text(encoding="utf-8")


def test_verify_bundle_is_encoding_safe(tmp_path) -> None:
    """cp1252 konsolunda Türkçe çıktı UnicodeEncodeError vermemeli (CI'da patladı)."""
    import subprocess
    import sys

    dist = tmp_path / "dist"
    dist.mkdir()
    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "verify_bundle.py"), str(dist)],
        capture_output=True, text=True, timeout=120,
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
    )
    assert proc.returncode == 1                       # eksikler var → 1
    assert "UnicodeEncodeError" not in proc.stderr
    assert "Traceback" not in proc.stderr
    assert "FFmpeg" in proc.stderr and "qwindows" in proc.stderr


def test_resolve_ffmpeg_finds_binary() -> None:
    from muslim_studio.core.writer import resolve_ffmpeg

    exe = resolve_ffmpeg()
    assert exe and Path(exe).exists()


def test_spec_declares_ffmpeg_and_fonts() -> None:
    """spec dosyası FFmpeg ikilisini ve fontları pakete koymayı bildirmeli."""
    spec = (ROOT / "muslim_studio.spec").read_text(encoding="utf-8")
    assert "imageio_ffmpeg/binaries" in spec
    assert "assets/fonts" in spec
    assert "launcher.py" in spec           # göreli import tuzağına geri dönülmesin
    assert "console=False" in spec


def test_spec_is_pyinstaller6_compatible() -> None:
    """PyInstaller 6 ``cipher``/``win_no_prefer_redirects`` verilirse derlemeyi durdurur."""
    spec = (ROOT / "muslim_studio.spec").read_text(encoding="utf-8")
    # Yorumları çıkar: "cipher" yalnızca açıklamada geçebilir, kodda geçmemeli
    code = "\n".join(
        line.split("#", 1)[0] for line in spec.splitlines()
    )
    for banned in ("cipher=", "cipher =", "win_no_prefer_redirects=False",
                   "win_private_assemblies=False"):
        assert banned not in code, f"spec PyInstaller 6'da patlar: {banned}"
    # dist/ derleme ÖNCESİ var olmaz: spec içinde dist doğrulaması olmamalı
    assert "dist" not in code and "raise SystemExit" not in code


def test_verify_bundle_passes_on_built_repo_layout(tmp_path) -> None:
    """Gerçek depo dosyalarıyla PyInstaller 6 düzenini kur: veriler _internal altında."""
    import shutil
    import subprocess
    import sys

    dist = tmp_path / "MuslimStudio"
    internal = dist / "_internal"
    (internal / "assets" / "fonts").mkdir(parents=True)
    for f in ("EBGaramond-Regular.ttf", "EBGaramond-SemiBold.ttf",
              "CormorantGaramond-Regular.ttf", "InterVariable.ttf"):
        shutil.copy(ROOT / "assets" / "fonts" / f, internal / "assets" / "fonts" / f)
    for f in ("icon.png", "check.png"):
        shutil.copy(ROOT / "assets" / f, internal / "assets" / f)
    (dist / "MuslimStudio.exe").write_bytes(b"x" * 1024)
    (internal / "imageio_ffmpeg" / "binaries").mkdir(parents=True)
    (internal / "imageio_ffmpeg" / "binaries" / "ffmpeg-win-x86_64-v9.0.2.exe").write_bytes(b"x")
    (internal / "PySide6" / "plugins" / "platforms").mkdir(parents=True)
    (internal / "PySide6" / "plugins" / "platforms" / "qwindows.dll").write_bytes(b"x")
    # v1.1.0: Qt Multimedia ("Ön dinle") + gömülü Inter arayüz fontu
    (internal / "PySide6" / "Qt6Multimedia.dll").write_bytes(b"x")
    (internal / "PySide6" / "plugins" / "multimedia").mkdir(parents=True)
    (internal / "PySide6" / "plugins" / "multimedia" / "windowsmediaplugin.dll").write_bytes(b"x")
    # v1.2.1: SVG simge seti + Qt SVG motoru (imageformats/iconengines)
    shutil.copytree(ROOT / "assets" / "icons", internal / "assets" / "icons")
    (internal / "PySide6" / "Qt6Svg.dll").write_bytes(b"x")
    (internal / "PySide6" / "plugins" / "imageformats").mkdir(parents=True)
    (internal / "PySide6" / "plugins" / "imageformats" / "qsvg.dll").write_bytes(b"x")
    (internal / "PySide6" / "plugins" / "iconengines").mkdir(parents=True)
    (internal / "PySide6" / "plugins" / "iconengines" / "qsvgicon.dll").write_bytes(b"x")
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / "verify_bundle.py"), str(dist)],
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert "doğrulandı" in proc.stdout

    # PyInstaller 5 düzeni (veriler kökte) da kabul edilmeli
    flat = tmp_path / "flat"
    shutil.copytree(dist, flat)
    shutil.move(str(flat / "_internal" / "assets"), str(flat / "assets"))
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / "verify_bundle.py"), str(flat)],
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)


def test_verify_bundle_detects_missing_parts(tmp_path) -> None:
    """tools/verify_bundle.py eksikleri yakalamalı (CI'da erken hata)."""
    import subprocess
    import sys

    script = ROOT / "tools" / "verify_bundle.py"
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "MuslimStudio.exe").write_bytes(b"x")
    proc = subprocess.run([sys.executable, str(script), str(dist)],
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 1
    assert "FFmpeg" in proc.stderr and "qwindows" in proc.stderr
    # v1.1.0: Qt Multimedia eksikse "Ön dinle sessiz kalır" uyarısı da çıkmalı
    assert "Multimedia" in proc.stderr
    # v1.2.1: SVG simge seti / Qt SVG eklentileri eksikse hata
    assert "SVG" in proc.stderr

    # Şimdi tüm parçaları yerleştir → geçmeli
    import shutil

    (dist / "assets" / "fonts").mkdir(parents=True)
    for f in ("EBGaramond-Regular.ttf", "EBGaramond-SemiBold.ttf",
              "CormorantGaramond-Regular.ttf", "InterVariable.ttf"):
        shutil.copy(ROOT / "assets" / "fonts" / f, dist / "assets" / "fonts" / f)
    shutil.copy(ROOT / "assets" / "icon.png", dist / "assets" / "icon.png")
    shutil.copy(ROOT / "assets" / "check.png", dist / "assets" / "check.png")
    # v1.2.1: gömülü SVG simge seti + Qt SVG motoru/eklentileri
    shutil.copytree(ROOT / "assets" / "icons", dist / "assets" / "icons")
    (dist / "PySide6").mkdir(parents=True, exist_ok=True)
    (dist / "PySide6" / "Qt6Svg.dll").write_bytes(b"x")
    (dist / "PySide6" / "plugins" / "imageformats").mkdir(parents=True)
    (dist / "PySide6" / "plugins" / "imageformats" / "qsvg.dll").write_bytes(b"x")
    (dist / "PySide6" / "plugins" / "iconengines").mkdir(parents=True)
    (dist / "PySide6" / "plugins" / "iconengines" / "qsvgicon.dll").write_bytes(b"x")
    (dist / "imageio_ffmpeg" / "binaries").mkdir(parents=True)
    (dist / "imageio_ffmpeg" / "binaries" / "ffmpeg-win-x86_64.exe").write_bytes(b"x")
    (dist / "PySide6" / "plugins" / "platforms").mkdir(parents=True)
    (dist / "PySide6" / "plugins" / "platforms" / "qwindows.dll").write_bytes(b"x")
    (dist / "PySide6" / "Qt6Multimedia.dll").write_bytes(b"x")
    (dist / "PySide6" / "plugins" / "multimedia").mkdir(parents=True)
    (dist / "PySide6" / "plugins" / "multimedia" / "windowsmediaplugin.dll").write_bytes(b"x")
    proc = subprocess.run([sys.executable, str(script), str(dist)],
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    assert "doğrulandı" in proc.stdout


def test_workflow_contract() -> None:
    """release.yml temel gereksinimleri karşılamalı (tag tetiği, windows, artifact, release)."""
    wf = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "tags:" in wf and '"v*"' in wf
    assert "workflow_dispatch" in wf
    assert "windows-latest" in wf
    assert 'python-version: ${{ env.PYTHON_VERSION }}' in wf or "3.11" in wf
    assert "cache: pip" in wf
    assert 'pytest -m "not slow"' in wf
    assert "build_windows.bat" in wf
    assert "softprops/action-gh-release" in wf
    assert "generate_release_notes: true" in wf
    assert "contents: write" in wf
    assert "upload-artifact" in wf            # elle çalıştırma → artifact
    assert "--selftest" in wf                 # exe smoke testi korunuyor


def test_bat_has_no_blocking_pause_in_ci() -> None:
    """build_windows.bat CI modunda pause yapmamalı; her pause koşullu olmalı."""
    bat = (ROOT / "build_windows.bat").read_text(encoding="utf-8", errors="replace")
    assert "/ci" in bat.lower()
    assert "verify_bundle.py" in bat
    for line in bat.splitlines():
        stripped = line.strip().lower()
        if stripped.startswith("rem ") or stripped.startswith("::"):
            continue                      # yorum satırları komut değildir
        if stripped == "pause":
            raise AssertionError("Koşulsuz 'pause' satırı CI'yı kilitler")
        if "pause" in stripped and "ci_mode" not in stripped:
            raise AssertionError(f"Koşulsuz pause: {line.strip()}")


# --------------------------------------------------------------------------- #
# Konsolsuz (windowed) exe ve kurulum sözleşmeleri
# --------------------------------------------------------------------------- #
def test_logging_setup_survives_none_streams(tmp_path) -> None:
    """``console=False`` exe'de sys.stdout/stderr None; bu çökmemeli (saha hatası)."""
    import subprocess
    import sys

    logdir = tmp_path / "logs"
    script = tmp_path / "none_streams.py"
    script.write_text(
        "import sys, runpy\n"
        "sys.stdout = None\n"
        "sys.stderr = None\n"
        "sys.argv = ['launcher.py', '--selftest']\n"
        "runpy.run_path(r'" + str(ROOT / "launcher.py") + "', run_name='__main__')\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(script)], capture_output=True, text=True, timeout=180,
        env={**os.environ, "SETUP_LOG_DIR": str(logdir),
             "MUSLIM_STUDIO_HOME": str(tmp_path / "home")},
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    log = (logdir / "app.log").read_text(encoding="utf-8")
    assert "SELFTEST_RESULT=PASS" in log
    assert "sys.stderr is None" not in (proc.stdout + proc.stderr + log)


def test_log_stream_fallback_records_prints(tmp_path) -> None:
    """stdout None iken print() çağrıları günlüğe düşmeli (AttributeError yok)."""
    from muslim_studio import logging_setup

    logfile = tmp_path / "app.log"
    saved_out, saved_err = sys.stdout, sys.stderr
    logging_setup.setup_logging(logfile, force=True)
    try:
        sys.stdout = None
        sys.stderr = None
        logging_setup.setup_logging(logfile, force=True)
        print("konsol yok ama bu satir loglanmali")
        sys.stderr.write("stderr yazimi\n")
        sys.stdout.flush()
    finally:
        sys.stdout, sys.stderr = saved_out, saved_err
        logging_setup.setup_logging(tmp_path / "restore.log", force=True)
    text = logfile.read_text(encoding="utf-8")
    assert "konsol yok ama bu satir loglanmali" in text
    assert "stderr yazimi" in text


def test_app_data_uses_roaming_appdata(tmp_path, monkeypatch) -> None:
    """Ayarlar %APPDATA%\\MuslimStudio altında olmalı; program klasörüne yazılmaz."""
    from muslim_studio import config, logging_setup

    monkeypatch.delenv("MUSLIM_STUDIO_HOME", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    # Windows yol kuralını test etmek için platformu taklit et
    monkeypatch.setattr(logging_setup, "is_windows", lambda: True)

    assert logging_setup.app_data_root() == tmp_path / "Roaming" / "MuslimStudio"
    assert logging_setup.local_app_data_root() == tmp_path / "Local" / "MuslimStudio"
    home = config.app_home()
    assert home == tmp_path / "Roaming" / "MuslimStudio"
    # Paket klasörünün altında userdata oluşmamalı
    assert "userdata" not in str(home)
    assert config.config_path().parent == home


def test_logs_dir_honours_setup_log_dir(tmp_path, monkeypatch) -> None:
    from muslim_studio import logging_setup

    monkeypatch.setenv("SETUP_LOG_DIR", str(tmp_path / "kurulum-loglari"))
    assert logging_setup.logs_dir() == tmp_path / "kurulum-loglari"
    assert (tmp_path / "kurulum-loglari").is_dir()


def test_crash_handler_writes_and_notifies(tmp_path, monkeypatch) -> None:
    """Yakalanmamış istisna günlüğe yazılmalı; MessageBox çağrısı yapılmalı."""
    from muslim_studio import logging_setup

    logfile = tmp_path / "crash.log"
    logging_setup.setup_logging(logfile, force=True)
    calls: list[tuple] = []

    class _FakeUser32:
        def MessageBoxW(self, hwnd, text, title, flags):
            calls.append((text, title, flags))
            return 1

    class _FakeWindll:
        user32 = _FakeUser32()

    class _FakeCtypes:
        windll = _FakeWindll()

    monkeypatch.setattr(logging_setup, "is_windows", lambda: True)
    monkeypatch.setitem(sys.modules, "ctypes", _FakeCtypes())  # type: ignore[arg-type]
    try:
        raise RuntimeError("test çökmesi")
    except RuntimeError as exc:
        logging_setup.log_exception("deneme", exc)
        logging_setup.show_error_dialog("Başlık", "Gövde", logfile)

    text = logfile.read_text(encoding="utf-8")
    assert "test çökmesi" in text
    assert "Traceback" in text
    assert calls and "Gövde" in calls[0][0] and "crash.log" in calls[0][0]


def test_installer_script_contract() -> None:
    """Inno Setup betiği: sürüm parametresi, kullanıcı klasörü, dil, kaldırıcı."""
    iss = (ROOT / "installer" / "MuslimStudio.iss").read_text(encoding="utf-8")
    assert "OutputBaseFilename=MuslimStudio-Setup-{#AppVersion}" in iss
    assert "PrivilegesRequired=lowest" in iss
    assert r"{localappdata}\Programs\MuslimStudio" in iss
    assert "compression=lzma2" in iss.lower()
    assert "Turkish.isl" in iss and "Default.isl" in iss
    assert "UninstallDisplayIcon" in iss
    assert r'Source: "{#SourceDir}\*"' in iss and "recursesubdirs" in iss
    assert "#define AppVersion" in iss and "ifndef AppVersion" in iss
    assert "postinstall skipifsilent" in iss


def test_workflow_uses_installer_not_zip() -> None:
    """İş akışı setup exe üretmeli; zip üretmemeli/yüklememeli."""
    wf = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "innosetup" in wf.lower()
    assert "/DAppVersion=" in wf
    assert "MuslimStudio-Setup-${{ steps.ver.outputs.version }}.exe" in wf
    assert "Compress-Archive" not in wf
    assert ".zip" not in wf.replace("${{", "")
    assert "/VERYSILENT" in wf and "/SUPPRESSMSGBOXES" in wf
    assert "unins" in wf                      # kaldırıcı testi
    assert "test_gui_launch.ps1" in wf        # gerçek kullanıcı senaryosu
    assert "smoke_test_exe.ps1" in wf         # --selftest adımı korunuyor


def test_gui_launch_test_checks_window_handle() -> None:
    """Smoke betiği argümansız açar, 15 sn bekler, MainWindowHandle != 0 ister."""
    ps1 = (ROOT / "tools" / "test_gui_launch.ps1").read_text(encoding="utf-8")
    assert "MainWindowHandle" in ps1
    assert "WaitSeconds = 15" in ps1
    assert "Traceback" in ps1
    assert "Start-Process -FilePath $exePath -PassThru" in ps1   # argüman yok
    # offscreen platformda hwnd oluşmaz → gerçek platform zorlanmalı
    assert "Remove-Item Env:\\QT_QPA_PLATFORM" in ps1


def test_smoke_test_does_not_nest_gui_test() -> None:
    """--selftest betiği offscreen kullanır; GUI testini iç içe çağırmamalı."""
    smoke = (ROOT / "tools" / "smoke_test_exe.ps1").read_text(encoding="utf-8")
    assert 'QT_QPA_PLATFORM = "offscreen"' in smoke
    assert "& pwsh -NoProfile -File $guiTest" not in smoke
    assert "test_gui_launch.ps1" in smoke      # yalnızca not olarak anılır
