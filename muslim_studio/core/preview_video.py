"""Video önizleme proxy'si: düşük çözünürlüklü, hızlı, sesli MP4.

Kullanıcı isteği (v1.2.0)
-------------------------
"Önizle" artık **video** üretir (tek kare değil):

* 540×960 (veya daha düşük), 24–30 fps, ffmpeg ``ultrafast``.
* Ses dahil: **anlatım + müzik + yankı** — render ile aynı karışım hattı.
* İlerleme çubuğu gösterilir; bitince 9:16 çerçevede **otomatik oynar**.
* İçerik özeti (metin, arka plan, hareket, ses ayarları) değişmediyse
  **önbellekten anında** oynatılır.
* Hedef: 20 sn'lik video önizlemesi < 10 sn'de hazır.

Önbellek anahtarı içerik özetidir (``content_signature``); dosya
``%APPDATA%\\MuslimStudio\\cache\\preview\\<hash>.mp4`` altında tutulur.
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from ..config import cache_dir
from . import subproc
from .models import VideoSpec
from .renderer import Scene, resolve_background
from .runner import JobContext, CancelledError
from .writer import EncodeOptions, VideoWriter, resolve_ffmpeg

#: Proxy çözünürlükleri (dikey 9:16)
PROXY_SIZES = {
    "fast": (360, 640),
    "standard": (540, 960),
    "sharp": (720, 1280),
}
DEFAULT_PROXY = "standard"
#: Proxy fps (render 30; proxy 24 → %20 daha az kare)
PROXY_FPS = 24
#: Proxy CRF (ultrafast ile dengeli)
PROXY_CRF = 30


@dataclass
class PreviewProxy:
    path: Path
    duration: float
    width: int
    height: int
    fps: int
    from_cache: bool = False
    elapsed: float = 0.0
    has_audio: bool = False
    warnings: list = field(default_factory=list)


# --------------------------------------------------------------------------- #
# Önbellek
# --------------------------------------------------------------------------- #
def preview_dir() -> Path:
    folder = cache_dir() / "preview"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def content_signature(spec: VideoSpec, *, size: tuple[int, int], fps: int,
                      audio_signature: str = "") -> str:
    """İçerik özeti: metin, arka plan, hareket, ses + çözünürlük/fps.

    Aynı imza → aynı proxy dosyası (anında oynatma). Zaman damgası, dosya
    yollarının ``mtime``ı gibi **değişken** şeyler imzaya girmez; dosya
    yollarının kendisi girer (dosya değişirse yol da genelde değişir).
    """
    text = spec.text
    background = spec.background
    motion = spec.motion
    music = getattr(spec, "music", None)
    narration = getattr(spec, "narration", None)
    payload = {
        "v": 2,
        "size": list(size),
        "fps": int(fps),
        "duration": round(float(spec.duration), 3),
        "text": {
            "title": text.title, "subtitle": text.subtitle, "body": text.body,
            "title_size": text.title_size, "body_size": text.body_size,
            "subtitle_size": text.subtitle_size, "color": text.color,
            "accent": text.accent_color, "position": text.position,
            "align": text.align, "offset_x": round(float(text.offset_x), 4),
            "offset_y": round(float(text.offset_y), 4),
            "font": text.font_family, "weight": text.font_weight,
            "spacing": round(float(text.line_spacing), 3),
            "panel": bool(text.panel), "panel_strength": round(float(text.panel_strength), 3),
            "scrim": bool(getattr(text, "scrim", True)),
            "ornament": bool(text.ornament), "shadow": bool(text.shadow),
            "body_start_ratio": round(float(text.body_start_ratio), 3),
            "done_ratio": round(float(text.done_ratio), 3),
            "line_pause": round(float(text.line_pause), 3),
            "fade_out": round(float(text.fade_out), 3),
        },
        "background": {
            "mode": background.mode, "image_path": background.image_path,
            "preset": background.procedural_preset, "seed": int(background.seed),
            "fit": background.fit_mode, "focus": [round(float(background.focus_x), 4),
                                                  round(float(background.focus_y), 4)],
            "glow_points": [[round(float(p[0]), 4), round(float(p[1]), 4)]
                            for p in (background.glow_points or [])],
            "prompt": background.prompt[:120],
        },
        "motion": {
            "enabled": bool(motion.enabled), "zoom": [round(float(motion.zoom_start), 4),
                                                      round(float(motion.zoom_end), 4)],
            "pan": [round(float(motion.pan_x), 4), round(float(motion.pan_y), 4)],
            "particles": int(motion.particles), "vignette": round(float(motion.vignette), 3),
            "grain": round(float(motion.grain), 4),
            "glow": round(float(motion.glow_strength), 3),
        },
        "music": None if music is None else {
            "mode": music.mode, "path": music.path, "volume": round(float(music.volume), 3),
            "maqam": music.maqam, "seed": int(music.seed), "mood": music.mood,
            "percussion": bool(music.percussion),
            "fade_in": round(float(music.fade_in), 3),
            "fade_out": round(float(music.fade_out), 3),
        },
        "narration": None if narration is None else {
            "enabled": bool(narration.enabled), "path": narration.path,
            "echo": round(float(narration.echo), 2), "voice": narration.voice,
            "lead_in": round(float(narration.lead_in), 2),
            "tail": round(float(narration.tail), 2),
        },
        "audio": audio_signature,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def cached_path(signature: str) -> Path:
    return preview_dir() / f"{signature}.mp4"


def find_cached(signature: str) -> Path | None:
    path = cached_path(signature)
    if path.is_file() and path.stat().st_size > 4096:
        return path
    return None


def prune_cache(keep: int = 8) -> int:
    """Eski proxy'leri siler (en yeni ``keep`` tanesi kalır)."""
    folder = preview_dir()
    files = sorted((p for p in folder.glob("*.mp4") if p.is_file()),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    removed = 0
    for path in files[keep:]:
        try:
            path.unlink()
            removed += 1
        except OSError:
            pass
    return removed


# --------------------------------------------------------------------------- #
# Ses imzası (dosyaların boyutu + son değişiklik zamanı)
# --------------------------------------------------------------------------- #
def audio_signature(spec: VideoSpec, mix_ready: str = "") -> str:
    bits: list[str] = []
    if mix_ready:
        try:
            stat = Path(mix_ready).stat()
            bits.append(f"mix:{mix_ready}:{stat.st_size}:{int(stat.st_mtime)}")
        except OSError:
            bits.append(f"mix:{mix_ready}")
    music = getattr(spec, "music", None)
    if music is not None and music.path:
        try:
            stat = Path(music.path).stat()
            bits.append(f"music:{music.path}:{stat.st_size}:{int(stat.st_mtime)}")
        except OSError:
            bits.append(f"music:{music.path}")
    narration = getattr(spec, "narration", None)
    if narration is not None and narration.path:
        try:
            stat = Path(narration.path).stat()
            bits.append(f"voice:{narration.path}:{stat.st_size}:{int(stat.st_mtime)}")
        except OSError:
            bits.append(f"voice:{narration.path}")
    audio = getattr(spec, "audio", None)
    if audio is not None and audio.path:
        bits.append(f"amb:{audio.path}")
    return hashlib.sha1("|".join(bits).encode("utf-8")).hexdigest()[:12] if bits else ""


# --------------------------------------------------------------------------- #
# Proxy üretimi
# --------------------------------------------------------------------------- #
def build_proxy(spec: VideoSpec, *, size_name: str = DEFAULT_PROXY,
                mix_path: str | Path | None = None,
                ctx: JobContext | None = None,
                output_path: str | Path | None = None,
                force: bool = False, settings: dict | None = None) -> PreviewProxy:
    """Önizleme videosunu üretir (gerekirse önbellekten)."""
    started = time.time()
    ctx = ctx or JobContext()
    width, height = PROXY_SIZES.get(size_name, PROXY_SIZES[DEFAULT_PROXY])
    fps = PROXY_FPS
    mix_file = str(mix_path or "")
    signature = content_signature(spec, size=(width, height), fps=fps,
                                 audio_signature=audio_signature(spec, mix_file))
    target = Path(output_path) if output_path else cached_path(signature)
    if not force and output_path is None:
        cached = find_cached(signature)
        if cached is not None:
            return PreviewProxy(cached, float(spec.duration), width, height, fps,
                                from_cache=True, elapsed=time.time() - started,
                                has_audio=bool(mix_file))

    settings = settings or {}
    warnings: list[str] = []
    ctx.progress(2.0, "Önizleme arka planı hazırlanıyor…", force=True)

    # --- 1) arka plan (proxy çözünürlüğünde; ağ isteği yok) ----------------
    bg_spec = spec.background
    prepared = resolve_background(bg_spec, settings, ctx, width, height)
    if prepared.warning:
        warnings.append(prepared.warning)

    # --- 2) sahne ----------------------------------------------------------
    ctx.progress(18.0, "Sahne kuruluyor…", force=True)
    scene = Scene(spec, width, height, background=prepared.image)

    options = EncodeOptions(
        width=width, height=height, fps=fps, duration=spec.duration,
        crf=PROXY_CRF, preset="ultrafast",
        # Ses: hazır karışım (müzik + anlatım + yankı) doğrudan verilir
        music_path=mix_file, music_volume=1.0,
        music_only=True,
    )
    total_frames = max(1, int(round(spec.duration * fps)))
    tmp = target.with_suffix(".part.mp4")
    writer = VideoWriter(tmp, options)
    frame = np.empty((height, width, 3), np.uint8)
    try:
        writer.start()
        warnings.extend(writer.warnings)
        for index in range(total_frames):
            if index % 8 == 0:
                ctx.check()
            ratio = index / max(1, total_frames - 1)
            try:
                scene.frame(ratio, out=frame, frame_index=index)
            except Exception as exc:                  # noqa: BLE001 - tek kare işi bitirmesin
                warnings.append(f"Kare {index} atlandı: {type(exc).__name__}")
            writer.write(frame)
            if index % 6 == 0:
                ctx.progress(20.0 + 76.0 * (index + 1) / total_frames,
                             f"Önizleme kare {index + 1}/{total_frames}")
        ctx.progress(98.0, "Önizleme tamamlanıyor…", force=True)
        writer.close()
        tmp.replace(target)
    except CancelledError:
        _safe_abort(writer, tmp)
        raise
    except Exception:
        _safe_abort(writer, tmp)
        raise

    prune_cache(keep=10)
    ctx.progress(100.0, "Önizleme hazır", force=True)
    return PreviewProxy(target, float(spec.duration), width, height, fps,
                        from_cache=False, elapsed=time.time() - started,
                        has_audio=bool(mix_file), warnings=warnings)


def _safe_abort(writer, tmp: Path) -> None:
    """Yarım kalan proxy'yi güvenle temizler (kapanışta çökme olmasın)."""
    try:
        writer.abort()
    except Exception:                             # noqa: BLE001
        pass
    try:
        tmp.unlink(missing_ok=True)
    except OSError:
        pass


def proxy_info(path: str | Path) -> dict:
    """ffprobe (ffmpeg -i) ile proxy bilgisi — test/sağlama için."""
    exe = resolve_ffmpeg()
    if not exe:
        return {}
    cmd = [exe, "-hide_banner", "-i", str(path)]
    proc = subproc.run(cmd, capture_output=True, text=True)
    text = proc.stderr or ""
    info: dict = {"path": str(path)}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("Duration:"):
            try:
                clock = line.split("Duration:")[1].split(",")[0].strip()
                hours, minutes, seconds = clock.split(":")
                info["duration"] = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
            except (IndexError, ValueError):
                pass
        if line.startswith("Stream #"):
            if "Video:" in line:
                info["video"] = line
                for token in line.split(","):
                    token = token.strip()
                    if "x" in token and token.replace("x", "").isdigit():
                        width, height = token.split("x")
                        info["width"], info["height"] = int(width), int(height)
                    if token.endswith("fps"):
                        try:
                            info["fps"] = float(token.replace("fps", ""))
                        except ValueError:
                            pass
            elif "Audio:" in line:
                info["audio"] = line
                info["has_audio"] = True
    return info


def probe_duration(path: str | Path) -> float:
    """Video süresi (sn) — ffprobe yoksa 0."""
    return float(proxy_info(path).get("duration") or 0.0)


def extract_frame(path: str | Path, at_seconds: float = 1.0) -> np.ndarray | None:
    """Proxy'den bir kare oku (RGB) — testler ve küçük resim için."""
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            return None
        fps = capture.get(cv2.CAP_PROP_FPS) or 24.0
        capture.set(cv2.CAP_PROP_POS_FRAMES, int(max(0.0, at_seconds) * fps))
        ok, frame = capture.read()
        if not ok or frame is None:
            return None
        return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    finally:
        capture.release()


__all__ = [
    "PROXY_SIZES", "DEFAULT_PROXY", "PROXY_FPS", "PROXY_CRF", "PreviewProxy",
    "content_signature", "audio_signature", "cached_path", "find_cached",
    "preview_dir", "prune_cache", "build_proxy", "proxy_info", "probe_duration",
    "extract_frame",
]
