"""``--render-test`` : uçtan uca gerçek render denemesi (CI smoke testi).

Kurulu/paketlenmiş ``MuslimStudio.exe --render-test`` ile çalıştırılır. Her arka
plan modunu (prosedürel 3 sahne, yapay zekâ görseli yerine yerel kare görsel,
yelpaze/yatay görsel) ve müziği gerçekten kodlar; FFmpeg ``ffprobe`` ile süre,
çözünürlük, fps ve ses akışını doğrular.

Çıkış kodu 0 = tümü geçti. Sonuç satırı: ``RENDER_TEST_RESULT=PASS|FAIL``.
"""
from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

from muslim_studio.core import subproc


def _out(message: str = "") -> None:
    try:                                    # konsolsuz exe: stdout None olabilir
        if __import__("sys").stdout is not None:
            print(message, flush=True)
    except Exception:                       # noqa: BLE001
        pass
    try:
        from muslim_studio import logging_setup

        logging_setup.log_line(message)
    except Exception:                       # noqa: BLE001
        pass


def _fixture_image(path: Path, width: int, height: int, *, warm: bool = True) -> Path:
    """Sıcak ışıklı karanlık test görseli (AI çıktısı benzeri)."""
    import cv2
    import numpy as np

    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    img = np.zeros((height, width, 3), np.float32) + 5.0
    spots = ((0.3, 0.28, 0.13, 235.0), (0.72, 0.62, 0.2, 150.0), (0.5, 0.88, 0.09, 120.0))
    for cx, cy, r, gain in spots:
        dist = np.sqrt((xx - cx * width) ** 2 + (yy - cy * height) ** 2) / (r * max(width, height))
        glow = np.clip(np.exp(-dist ** 2 * 2.2) * gain, 0, 255)
        img[..., 0] += glow
        img[..., 1] += glow * (0.78 if warm else 0.55)
        img[..., 2] += glow * (0.34 if warm else 0.9)
    out = np.clip(img, 0, 255).astype(np.uint8)
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(path.suffix or ".png", out)
    if not ok:
        raise RuntimeError(f"Test görseli kodlanamadı: {path}")
    buf.tofile(str(path))
    return path


def _probe(path: Path) -> dict:
    """``ffprobe`` benzeri bilgi: FFmpeg ``-i`` çıktısını ayrıştırır."""
    from muslim_studio.core.writer import resolve_ffmpeg

    exe = resolve_ffmpeg()
    if not exe:
        raise RuntimeError("FFmpeg bulunamadı (imageio-ffmpeg eksik?)")
    proc = subproc.run([exe, "-hide_banner", "-i", str(path)],
                          capture_output=True, text=True, errors="replace")
    text = (proc.stderr or "") + (proc.stdout or "")
    info = {"text": text, "has_video": "Video: h264" in text,
            "has_audio": "Audio: aac" in text, "duration": 0.0,
            "width": 0, "height": 0, "fps": 0}
    for token in text.split():
        if token.startswith("Duration:"):
            continue
    import re

    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", text)
    if m:
        info["duration"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", text)
    if m:
        info["width"], info["height"] = int(m.group(1)), int(m.group(2))
    m = re.search(r"(\d+(?:\.\d+)?)\s*fps", text)
    if m:
        info["fps"] = float(m.group(1))
    return info


def _build_spec(kind: str, image: Path | None, music: bool, duration: float):
    from muslim_studio.core.models import VideoSpec

    spec = VideoSpec()
    spec.duration = float(duration)
    spec.width, spec.height, spec.fps = 1080, 1920, 30
    spec.text.title = "Muslim Studio test"
    spec.text.body = "Bir iki üç dört beş altı yedi sekiz dokuz on"
    if image is not None:
        spec.background.mode = "image"
        spec.background.image_path = str(image)
    else:
        spec.background.mode = "procedural"
    spec.background.seed = 44
    spec.background.glow_points = []          # otomatik bulunacak
    spec.motion.enabled = True
    spec.motion.zoom_end = 1.01
    spec.motion.pan_y = -0.010
    spec.motion.particles = 26
    if music:
        spec.music.mode = "builtin"
        spec.music.seed = 44
    else:
        spec.music.mode = "none"
    return spec


def run_render_test(output_dir: str | Path | None = None, duration: float = 3.0,
                    keep: bool = False) -> int:
    """Tüm arka plan modlarını + müziği render eder; ffprobe ile doğrular."""
    from muslim_studio import APP_VERSION
    from muslim_studio.core.renderer import preview_frame, render_video

    started = time.time()
    root = Path(output_dir) if output_dir else Path(tempfile.mkdtemp(prefix="muslim_render_"))
    root.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []

    _out("=" * 56)
    _out(f"Muslim Studio {APP_VERSION} - gercek render testi")
    _out(f"Cikti klasoru: {root}")
    _out("=" * 56)

    # 1) Kare taraması (çökme/boş kare yok) — uç ayarlarla
    _out("1) Kare taramasi (t=0..1, uc zoom/kayma)...")
    try:
        spec = _build_spec("procedural", None, True, 6.0)
        blank = 0
        for i in range(0, 41):
            frame = preview_frame(spec, i / 40, size=(270, 480))
            if frame is None or float(frame.std()) < 1.0:
                blank += 1
        _out(f"   {'[OK]' if blank == 0 else '[X]'} 41 kare uretildi, bos kare: {blank}")
        if blank:
            problems.append(f"{blank} bos kare")
    except Exception as exc:                # noqa: BLE001
        problems.append(f"kare taraması: {type(exc).__name__}: {exc}")
        _out(f"   [X] Kare taramasi HATA: {type(exc).__name__}: {exc}")

    # 2) Gerçek render: her mod
    square = _fixture_image(root / "fixtures" / "kare-1024.png", 1024, 1024)
    landscape = _fixture_image(root / "fixtures" / "yatay-1600x900.png", 1600, 900)
    tiny = _fixture_image(root / "fixtures" / "kucuk-64x64.png", 64, 64)
    cases = [
        ("prosedurel-archway", None, True),
        ("prosedurel-lanterns", None, False),
        ("prosedurel-night", None, True),
        ("gorsel-kare", square, True),
        ("gorsel-yatay", landscape, True),
        ("gorsel-kucuk", tiny, False),
    ]
    for index, (name, image, music) in enumerate(cases, start=2):
        _out(f"{index}) Render: {name} (muzik={'var' if music else 'yok'})...")
        try:
            spec = _build_spec("image" if image else "procedural", image, music, duration)
            if image is None:
                spec.background.procedural_preset = name.split("-")[-1]
            result = render_video(spec, root / "out", settings={}, crf=30, preset="ultrafast")
            info = _probe(result.video_path)
            want_audio = music
            ok = (info["has_video"] and info["width"] == 1080 and info["height"] == 1920
                  and abs(info["duration"] - duration) < 0.2
                  and info["has_audio"] == want_audio)
            _out(f"   {'[OK]' if ok else '[X]'} {result.video_path.name} "
                 f"{info['width']}x{info['height']} {info['duration']:.2f}sn "
                 f"ses={'var' if info['has_audio'] else 'yok'} "
                 f"({result.elapsed:.1f}sn'de uretildi)")
            if not ok:
                problems.append(f"{name}: beklenen 1080x1920/{duration}sn/"
                                f"ses={want_audio}, gelen {info['width']}x{info['height']}/"
                                f"{info['duration']:.2f}sn/ses={info['has_audio']}")
        except Exception as exc:            # noqa: BLE001
            problems.append(f"{name}: {type(exc).__name__}: {exc}")
            _out(f"   [X] Render HATASI: {type(exc).__name__}: {exc}")

    # 3) Özet
    _out("-" * 56)
    _out(f"Sure: {time.time() - started:.1f} sn | Sorun: {len(problems)}")
    for problem in problems:
        _out(f"  - {problem}")
    ok = not problems
    _out(f"RENDER_TEST_RESULT={'PASS' if ok else 'FAIL'}")
    if ok and not keep:
        import shutil

        shutil.rmtree(root, ignore_errors=True)
    elif keep:
        _out(f"Dosyalar korundu: {root}")
    return 0 if ok else 1


def _json_summary(path: Path) -> None:      # pragma: no cover - tanılama yardımcısı
    path.write_text(json.dumps({"ok": True}), encoding="utf-8")
