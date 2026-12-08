"""Video render hattı (UI'dan bağımsız, test edilebilir).

Akış:
  1. Arka planı hazırla (AI → görsel → prosedürel; hata olursa otomatik yedek)
  2. Statik katmanları önceden üret: oversize arka plan, panel+süs, satır maskeleri,
     vinyet, grain kareleri, ışıma sprite'ları, toz parçacıkları
  3. Kare döngüsü: dönüşüm → ışıma → toz → metin → vinyet → grain → FFmpeg'e yaz
  4. Ses varsa karıştır, .txt (başlık/açıklama/hashtag) yaz
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from ..backgrounds import procedural
from ..backgrounds.store import load_image
from ..services.cloudflare import BackgroundError, CloudflareClient
from .effects import (DustField, GlowField, GrainField, OversizeSource, blur_fill_to_vertical,
                      fit_cover)
from .models import BackgroundSpec, VideoSpec
from .runner import CancelledError, JobContext
from .text import TextOverlay
from .writer import EncodeOptions, VideoWriter, WriterError


@dataclass
class PreparedBackground:
    image: np.ndarray                    # RGB, tam kare
    glow_points: list = field(default_factory=list)
    used_mode: str = "procedural"        # gerçekte kullanılan mod
    warning: str = ""                    # yedek moda düşüldüyse açıklama
    source_path: str = ""


def resolve_background(spec: BackgroundSpec, settings: dict, ctx: JobContext,
                       width: int, height: int) -> PreparedBackground:
    """Arka planı moda göre hazırlar; hata durumunda prosedürel yedeğe düşer."""
    mode = spec.mode
    warning = ""

    # --- 1) Kullanıcının görseli ---
    if mode == "image":
        path = spec.image_path
        if path and Path(path).exists():
            try:
                img = load_image(path, rgb=True)
                return PreparedBackground(fit_cover(img, width, height),
                                          list(spec.glow_points), "image", "", path)
            except (OSError, ValueError) as exc:
                warning = f"Görsel okunamadı ({exc}); prosedürel arka plana geçildi."
        else:
            warning = "Görsel seçilmedi; prosedürel arka plana geçildi."
        return _procedural(spec, width, height, warning)

    # --- 2) Yapay zekâ ---
    if mode == "ai":
        # Daha önce üretilmiş bir görsel seçildiyse onu kullan
        if spec.image_path and Path(spec.image_path).exists():
            try:
                img = load_image(spec.image_path, rgb=True)
                return PreparedBackground(fit_cover(img, width, height),
                                          list(spec.glow_points), "ai", "", spec.image_path)
            except (OSError, ValueError):
                pass
        client = CloudflareClient(settings.get("cloudflare_account_id", ""),
                                  settings.get("cloudflare_api_token", ""),
                                  model=settings.get("cloudflare_model", ""))
        if not client.configured():
            return _procedural(spec, width, height,
                               "Cloudflare API anahtarları girilmemiş; prosedürel arka plana geçildi.")
        ctx.progress(1.0, "Arka plan üretiliyor (Cloudflare FLUX)…", force=True)
        try:
            generated = client.generate(spec.prompt, steps=4, ctx=ctx)
            from ..backgrounds import store

            asset = store.save_bytes(generated.data, source="ai", prompt=spec.prompt,
                                     model="@cf/black-forest-labs/flux-1-schnell")
            img = load_image(asset.path, rgb=True)
            if img.shape[0] == img.shape[1]:
                warning = "Model kare görsel üretti; 9:16 için blur'lı yansıtma uygulandı."
            prepared = fit_cover(img, width, height) if img.shape[0] != img.shape[1] else \
                blur_fill_to_vertical(img, width, height)
            pts = spec.glow_points or asset.glow_points
            return PreparedBackground(prepared, list(pts or []), "ai", warning, asset.path)
        except (BackgroundError, OSError, WriterError) as exc:
            return _procedural(spec, width, height,
                               f"Yapay zekâ arka planı üretilemedi ({exc}); prosedürel arka plana geçildi.")
        except CancelledError:
            raise

    # --- 3) Prosedürel (varsayılan yedek) ---
    return _procedural(spec, width, height, warning)


def _procedural(spec: BackgroundSpec, width: int, height: int, warning: str) -> PreparedBackground:
    img, pts = procedural.render(spec.procedural_preset, width, height, seed=spec.seed or 94)
    glow = spec.glow_points or pts
    return PreparedBackground(img, list(glow), "procedural", warning)


# --------------------------------------------------------------------------- #
def resolve_music(spec, ctx: JobContext, cache_dir: Path | None = None) -> tuple[str, str]:
    """Müzik ayarını FFmpeg'e verilecek hazır WAV dosyasına çevirir.

    Dönüş: ``(dosya yolu, kullanılan kaynağın açıklaması)``. Müzik yoksa
    ``("", "")``. Hata olursa **yerleşik üreticiye düşer** (internetsiz,
    telifsiz) ve durumu loglar — video sessiz de kalmaz.

    Fade ve süreye uydurma burada (Python'da, deterministik) yapılır; FFmpeg
    yalnızca ses seviyesini uygular ve AAC 192k/48 kHz'e kodlar.
    """
    from .music_audio import prepare_file
    from .music_library import music_dir, save_ai_audio, save_generated

    music = getattr(spec, "music", None)
    if music is None or not music.has_music:
        return "", ""
    duration = float(spec.duration)
    out_dir = cache_dir or music_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    # Aynı spec → aynı dosya adı (yeniden kullanım)
    name = (f"render-{music.mode}-{getattr(spec, 'id', 'x')[:8]}-{duration:.0f}s-"
            f"{music.seed if music.mode == 'builtin' else abs(hash(music.path)) % 10000}.wav")
    target = out_dir / name

    try:
        if music.mode == "library":
            if not music.path:
                raise FileNotFoundError("Müzik dosyası seçilmemiş.")
            prepare_file(music.path, duration, target, fade_in=music.fade_in,
                         fade_out=music.fade_out, loop=music.loop)
            return str(target), music.describe()

        if music.mode == "ai":
            from ..services import lyria

            settings = {}
            try:
                from ..config import load_settings

                settings = load_settings()
            except Exception:  # noqa: BLE001
                pass
            key = settings.get("gemini_api_key", "")
            try:
                ctx.progress(3.0, "Müzik üretiliyor (Lyria, deneysel)…", force=True)
                result = lyria.generate(music.prompt_text if hasattr(music, "prompt_text") else
                                        lyria.DEFAULT_PROMPTS[0],
                                        duration, api_key=key,
                                        bpm=music_bpm(music))
                from .music_builtin import apply_reverb, normalize

                audio = normalize(apply_reverb(result.audio, result.sample_rate, mix=0.25))
                save_ai_audio(audio, result.sample_rate, prompt=result.prompt, duration=duration)
                prepare_file(_write_temp_wav(audio, result.sample_rate, target),
                             duration, target, fade_in=music.fade_in,
                             fade_out=music.fade_out, loop=False)
                return str(target), "Lyria RealTime (yapay zekâ, deneysel)"
            except Exception as exc:  # noqa: BLE001 - her hata yerleşik üreticiye düşer
                ctx.log(f"Lyria kullanılamadı ({type(exc).__name__}: {exc}). "
                        "Yerleşik üreticiye geçildi.")
                music.mode = "builtin"

        # --- yerleşik üretim (varsayılan ve yedek) ---
        from .music_builtin import generate_music

        ctx.progress(3.0, "Müzik üretiliyor (yerleşik, telifsiz)…", force=True)
        audio, sr = generate_music(music, duration, seed=music.seed)
        save_generated(audio, sr, spec=music)
        _write_temp_wav(audio, sr, target)
        return str(target), music.describe()
    except Exception as exc:  # noqa: BLE001 - müzik yüzünden render düşmesin
        ctx.log(f"Müzik hazırlanamadı: {type(exc).__name__}: {exc}. Video sessiz üretilecek.")
        return "", ""


def music_bpm(music) -> int:
    from .music_model import mood_of

    return int(mood_of(music).get("bpm", 52))


def _write_temp_wav(audio, sample_rate: int, target: Path) -> str:
    """Üretilen diziyi FFmpeg girişi olarak WAV'a yazar."""
    from .music_library import write_wav

    write_wav(target, audio, sample_rate)
    return str(target)


# --------------------------------------------------------------------------- #
@dataclass
class RenderResult:
    video_path: Path
    sidecar_path: Path | None
    duration: float
    frames: int
    elapsed: float
    warnings: list = field(default_factory=list)
    background_mode: str = "procedural"
    background_path: str = ""


def render_video(
    spec: VideoSpec,
    output_dir: str | Path,
    settings: dict | None = None,
    ctx: JobContext | None = None,
    crf: int = 18,
    preset: str = "fast",
    on_preview: Callable[[np.ndarray, float], None] | None = None,
    write_sidecar: bool = True,
) -> RenderResult:
    """Tek bir videoyu üretir. ``ctx`` ile iptal edilebilir."""
    settings = settings or {}
    ctx = ctx or JobContext()
    spec.validate()
    started = time.time()
    warnings: list[str] = []

    width, height, fps = spec.width, spec.height, spec.fps
    total_frames = max(1, int(round(spec.duration * fps)))
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = spec.file_stem
    video_path = out_dir / f"{stem}.mp4"

    ctx.progress(0.0, "Hazırlanıyor…", force=True)

    # ---------------------------------------------------------- 1) arka plan
    bg = resolve_background(spec.background, settings, ctx, width, height)
    if bg.warning:
        warnings.append(bg.warning)
        ctx.log(bg.warning)
    ctx.progress(4.0, "Arka plan hazır", force=True)

    # ------------------------------------------------------------ 1b) müzik
    music_path, music_source = resolve_music(spec, ctx)
    if music_source:
        ctx.log(f"Müzik: {music_source}")
    elif getattr(spec, "music", None) is not None and spec.music.has_music:
        warnings.append("Müzik hazırlanamadı; video sessiz üretiliyor.")

    # ------------------------------------------------- 2) statik katmanlar
    ctx.progress(5.0, "Katmanlar hazırlanıyor…", force=True)
    motion = spec.motion
    if motion.enabled:
        source = OversizeSource(bg.image, width, height, motion.zoom_start, motion.zoom_end,
                                motion.pan_x, motion.pan_y, motion.ease)
        static_background = None
    else:
        source = None
        static_background = bg.image.copy()

    overlay = TextOverlay(spec.text, width, height, spec.duration)
    panel_rect = overlay.layout.panel_rect
    glow = GlowField(bg.glow_points, width, height, strength=motion.glow_strength,
                     seed=abs(hash(stem)) % 1000, damp_rect=panel_rect, damp_factor=0.5)
    from .effects import make_vignette

    vignette = make_vignette(width, height, motion.vignette)
    grain = GrainField(width, height, motion.grain, frames=4)
    dust = DustField(motion.particles, width, height, strength=motion.particle_strength)
    ctx.progress(8.0, "Katmanlar hazır", force=True)

    # ---------------------------------------------------------- 3) kodlama
    options = EncodeOptions(
        width=width, height=height, fps=fps, duration=spec.duration, crf=crf, preset=preset,
        audio_path=spec.audio.path if spec.audio else "",
        audio_volume=spec.audio.volume if spec.audio else 0.0,
        audio_fade_in=spec.audio.fade_in if spec.audio else 1.0,
        audio_fade_out=spec.audio.fade_out if spec.audio else 1.0,
        audio_loop=spec.audio.loop if spec.audio else True,
        music_path=music_path,
        music_volume=getattr(spec, "music", None).volume if getattr(spec, "music", None) else 0.0,
    )
    writer = VideoWriter(video_path, options)
    if not spec.text.lines() and not spec.text.title.strip():
        warnings.append("Metin boş: video yalnızca arka plan animasyonundan oluşuyor.")
    try:
        writer.start()
        if writer.warnings:
            warnings.extend(writer.warnings)
            for w in writer.warnings:
                ctx.log(w)
        frame = np.empty((height, width, 3), np.uint8)
        preview_every = max(1, int(fps / 3)) if on_preview else 0
        last_t = time.time()
        for index in range(total_frames):
            if index % 4 == 0:
                ctx.check()
            t = index / float(fps)
            progress_t = index / max(1, total_frames - 1)

            if source is not None:
                source.render(progress_t, out=frame)
            else:
                assert static_background is not None
                np.copyto(frame, static_background)

            if motion.enabled:
                glow.apply(frame, t)
                dust.apply(frame, t)
            overlay.composite(frame, t)
            if vignette is not None:
                cv2.multiply(frame, vignette, dst=frame, scale=1.0 / 255.0, dtype=cv2.CV_8U)
            grain.apply(frame, index)

            writer.write(frame)

            if index % 10 == 0:
                elapsed = max(1e-3, time.time() - last_t)
                fps_now = 10 / elapsed
                last_t = time.time()
                remaining = (total_frames - index) / max(fps_now, 0.1)
                ctx.progress(8.0 + 88.0 * (index + 1) / total_frames,
                             f"Kare {index + 1}/{total_frames} · ~{remaining:.0f} sn kaldı")
            if preview_every and (index % preview_every == 0):
                on_preview(frame.copy(), t)
            if index % 750 == 0:
                # uzun render'larda metin önbelleği büyümesin
                pass

        ctx.progress(96.0, "Kodlama tamamlanıyor…", force=True)
        writer.close()
    except CancelledError:
        writer.abort()
        raise
    except (WriterError, OSError) as exc:
        writer.abort()
        raise WriterError(str(exc)) from exc

    # ------------------------------------------------------------- 4) yan dosya
    sidecar: Path | None = None
    if write_sidecar:
        text = spec.overlay.as_text(fallback_title=spec.text.title)
        music_line = f"Müzik: {spec.music.describe()}" if getattr(spec, "music", None) else ""
        if music_line:
            text = text.rstrip() + "\n\n" + music_line + "\n"
        if text.strip():
            sidecar = out_dir / f"{stem}.txt"
            try:
                sidecar.write_text(text, encoding="utf-8")
            except OSError as exc:
                warnings.append(f".txt yazılamadı: {exc}")
                sidecar = None
                ctx.log(f".txt yazılamadı: {exc}")

    elapsed = time.time() - started
    ctx.progress(100.0, "Bitti", force=True)
    return RenderResult(
        video_path=video_path, sidecar_path=sidecar, duration=spec.duration,
        frames=total_frames, elapsed=elapsed, warnings=warnings,
        background_mode=bg.used_mode, background_path=bg.source_path,
    )


# --------------------------------------------------------------------------- #
# Önizleme / hızlı testler için tek kare
# --------------------------------------------------------------------------- #
_QUICK_BG_CACHE: dict = {}


def _quick_background_cached(spec: BackgroundSpec, width: int, height: int) -> np.ndarray:
    """Prosedürel önizlemeyi süreç içinde önbellekler (yazarken hızlı kalsın)."""
    key = (spec.procedural_preset, spec.seed or 94, width, height)
    if key not in _QUICK_BG_CACHE:
        if len(_QUICK_BG_CACHE) > 8:
            _QUICK_BG_CACHE.clear()
        img, _ = procedural.render(spec.procedural_preset, width, height, seed=spec.seed or 94)
        _QUICK_BG_CACHE[key] = img
    return _QUICK_BG_CACHE[key]


def preview_frame(spec: VideoSpec, t_ratio: float = 0.8,
                  size: tuple[int, int] | None = None, fast: bool = False) -> np.ndarray:
    """Belirli bir andaki kareyi döndürür (ağ isteği yapmaz).

    ``fast=True``: prosedürel arka plan daha düşük çözünürlükte üretilir
    (yazarken hızlı önizleme için). AI modunda görsel yoksa prosedürel yedek kullanılır.
    """
    spec.validate()
    width, height = spec.width, spec.height
    bg_spec = spec.background
    if bg_spec.mode == "ai" and not (bg_spec.image_path and Path(bg_spec.image_path).exists()):
        bg_spec = BackgroundSpec(mode="procedural", procedural_preset=bg_spec.procedural_preset,
                                 glow_points=bg_spec.glow_points, seed=bg_spec.seed)
    if fast and not (bg_spec.image_path and Path(bg_spec.image_path).exists()):
        small = (width // 3, height // 3)
        bg = _quick_background_cached(bg_spec, *small)
        bg = cv2.resize(bg, (width, height), interpolation=cv2.INTER_LINEAR)
    else:
        bg = _quick_background(bg_spec, width, height)
    img = fit_cover(bg, width, height) if bg.shape[:2] != (height, width) else bg.copy()

    t = max(0.0, min(1.0, t_ratio)) * spec.duration
    motion = spec.motion
    if motion.enabled:
        src = OversizeSource(img, width, height, motion.zoom_start, motion.zoom_end,
                             motion.pan_x, motion.pan_y, motion.ease)
        frame = src.render(max(0.0, min(1.0, t_ratio)))
    else:
        frame = img.copy()

    overlay_preview = TextOverlay(spec.text, width, height, spec.duration)
    GlowField(bg_spec.glow_points, width, height, motion.glow_strength,
              damp_rect=overlay_preview.layout.panel_rect).apply(frame, t)
    DustField(motion.particles, width, height, strength=motion.particle_strength).apply(frame, t)
    overlay_preview.composite(frame, t)
    vign = None
    from .effects import make_vignette

    vign = make_vignette(width, height, motion.vignette)
    if vign is not None:
        cv2.multiply(frame, vign, dst=frame, scale=1.0 / 255.0, dtype=cv2.CV_8U)
    GrainField(width, height, motion.grain, frames=2).apply(frame, 0)
    if size:
        frame = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
    return frame


def _quick_background(spec: BackgroundSpec, width: int, height: int) -> np.ndarray:
    if spec.image_path and Path(spec.image_path).exists():
        try:
            return load_image(spec.image_path, rgb=True)
        except (OSError, ValueError):
            pass
    img, _ = procedural.render(spec.procedural_preset, width, height, seed=spec.seed or 94)
    return img
