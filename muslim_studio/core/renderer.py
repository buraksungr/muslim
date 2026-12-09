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
                      fit_cover, make_vignette)
from .safe_draw import safe_multiply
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


def fit_background(image: np.ndarray, spec: BackgroundSpec,
                   width: int, height: int) -> np.ndarray:
    """Görseli 9:16'ya yerleştirir: ``fill`` (kırp) veya ``blur`` (bulanık genişlet).

    Kare (1024×1024 gibi) ve yatay görsellerde kullanıcı seçer. Sonuç her zaman
    tam olarak ``width × height``; boş/siyah yan bant yok.
    """
    if image is None or getattr(image, "size", 0) == 0:
        raise ValueError("Görsel boş")
    if (spec.fit_mode or "fill") == "blur":
        return blur_fill_to_vertical(image, width, height)
    return fit_cover(image, width, height, getattr(spec, "focus_x", 0.5),
                     getattr(spec, "focus_y", 0.5))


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
                return PreparedBackground(fit_background(img, spec, width, height),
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
                return PreparedBackground(fit_background(img, spec, width, height),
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
        if music.mode in ("library", "search"):
            # "search": Openverse/Freesound'dan indirilip kütüphaneye eklenmiş
            # telifsiz parça — davranışı kendi dosyamla aynıdır.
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
        # Müzik karışım hattında bu dosyayla kullanılacak
        music.path = str(target)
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
# Ses karışımı (anlatım + müzik): önizleme ve render AYNI dosyayı kullanır
# --------------------------------------------------------------------------- #
def audio_context(spec) -> tuple[str, ...]:
    """Karışımı etkileyen ayarların özeti (proxy önbellek anahtarı için)."""
    music = getattr(spec, "music", None)
    narration = getattr(spec, "narration", None)
    bits = []
    if music is not None:
        bits += [music.mode, music.path, f"{music.volume:.3f}", music.maqam,
                 str(music.seed), music.mood, str(bool(music.percussion))]
    if narration is not None:
        bits += [str(bool(narration.enabled)), narration.path, f"{narration.echo:.2f}",
                 narration.voice, f"{narration.lead_in:.2f}", f"{narration.tail:.2f}"]
    if spec.audio is not None and spec.audio.path:
        bits += [spec.audio.path, f"{spec.audio.volume:.3f}"]
    return tuple(bits)


def mix_cache_path(spec) -> Path:
    """Karışımın diske yazıldığı yol (içerik özetine göre)."""
    import hashlib

    from ..config import cache_dir

    folder = cache_dir() / "mix"
    folder.mkdir(parents=True, exist_ok=True)
    payload = "|".join([f"{spec.duration:.3f}", *audio_context(spec),
                        getattr(spec, "id", "")])
    digest = hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]
    return folder / f"mix-{digest}.wav"


def resolve_narration(spec, settings: dict | None, ctx: JobContext) -> tuple[str, list[str]]:
    """Anlatım WAV'ını hazırlar → ``(yol, uyarılar)``.

    * Dosya zaten varsa (arayüz "Ön izleme/Yeniden üret" ile ürettiyse) kullanılır.
    * Yoksa :func:`services.narration_service.prepare_for_render` çağrılır.
    * Hata/kota: **istisna atılmaz**; ``("", [neden])`` döner ve video müzikle
      üretilir (kullanıcı isteği: "sessizce devam et ve nedenini söyle").
    """
    narration = getattr(spec, "narration", None)
    if narration is None or not narration.enabled:
        return "", []
    path = str(getattr(narration, "path", "") or "")
    if path and Path(path).is_file():
        return path, []
    try:
        from ..services import narration_service

        return narration_service.prepare_for_render(spec, settings or {}, ctx=ctx)
    except Exception as exc:                     # noqa: BLE001 - render durmasın
        from ..services.narration_service import friendly_error

        summary, detail, _kind, _q = friendly_error(exc)
        narration.error = summary
        return "", [summary + (f" ({detail.splitlines()[0][:160]})" if detail else "")]


def build_render_mix(spec, ctx: JobContext, out_dir: Path | None = None) -> tuple[str, list[str]]:
    """Anlatım + müzik karışımını hazırlar → (WAV yolu, uyarılar).

    * Seslendirme yoksa ve müzik dosyası yoksa: ("", []) — eski davranış korunur.
    * Yerleşik müzik üretimi (mode=builtin, dosya yok) burada **yapılmaz**;
      o iş ``resolve_music`` tarafından yapılır ve yolu ``spec.music.path``e yazılır.
    * Final hedef: ≈ −14 LUFS / −1,5 dBTP (ffmpeg ``loudnorm``, iki geçiş).
    """
    from . import mix as mix_mod

    warnings: list[str] = []
    narration = getattr(spec, "narration", None)
    music = getattr(spec, "music", None)
    narration_path = ""
    if narration is not None and narration.enabled and narration.path:
        if Path(narration.path).is_file():
            narration_path = narration.path
        else:
            warnings.append("Seslendirme dosyası bulunamadı; müzikle devam ediliyor.")
    music_path = ""
    if music is not None and music.mode != "none" and music.path and Path(music.path).is_file():
        music_path = music.path
    if not narration_path and not music_path:
        return "", warnings

    target = mix_cache_path(spec)
    try:
        if not target.is_file() or target.stat().st_size < 4096:
            ctx.progress(5.0, "Ses karışımı hazırlanıyor…", force=True)
            result = mix_mod.build_mix(
                target,
                total_seconds=float(spec.duration),
                music_path=music_path or None,
                narration_wav=narration_path or None,
                narration_echo=(narration.echo_amount() if narration is not None else 0.0),
                narration_lead_in=(narration.lead_in if narration is not None else 0.0),
                music_gain=(music.volume if music is not None and music_path else 1.0),
                duck_db=(narration.duck_db if narration is not None else -7.0),
            )
            warnings.extend(result.warnings)
            # 2 geçişli loudnorm → aynı dosyaya yaz (final ≈ −14 LUFS)
            normalized = target.with_suffix(".norm.wav")
            try:
                mix_mod.normalize_loudness(target, normalized)
                normalized.replace(target)
            except RuntimeError as exc:
                warnings.append(f"Ses yüksekliği normalize edilemedi: {exc}")
            finally:
                normalized.unlink(missing_ok=True)
        ctx.log(f"Ses karışımı: {target.name}")
    except Exception as exc:                     # noqa: BLE001 - video yine üretilsin
        warnings.append(f"Ses karışımı hazırlanamadı: {type(exc).__name__}: {exc}")
        ctx.log("Ses karışımı hatası: " + str(exc))
        return "", warnings
    return str(target), warnings


# --------------------------------------------------------------------------- #
# Sahne: önizleme ve render aynı hattı kullanır (önizleme = render)
# --------------------------------------------------------------------------- #
class Scene:
    """Bir ``VideoSpec`` için pahalı katmanları bir kez hazırlar, kare üretir.

    Önizleme ve render **aynı** sınıfı kullanır; böylece çıktı birebir aynıdır.
    Önizleme düşük çözünürlükte (ör. 540×960) kurulur — hem hızlıdır hem de
    büyük ekranda daha keskin görünür (1080p kareyi küçültmek yerine doğrudan
    hedef çözünürlükte çizim).
    """

    def __init__(self, spec: VideoSpec, width: int, height: int,
                 background: np.ndarray | None = None,
                 fast_background: bool = False):
        self.spec = spec
        self.width = int(width)
        self.height = int(height)
        self.duration = float(spec.duration)
        bg_spec = spec.background
        if bg_spec.mode == "ai" and not (bg_spec.image_path and Path(bg_spec.image_path).exists()):
            # AI görseli yok: prosedürel yedeğe düş (ağ isteği yapılmaz)
            bg_spec = BackgroundSpec(mode="procedural",
                                     procedural_preset=bg_spec.procedural_preset,
                                     glow_points=bg_spec.glow_points, seed=bg_spec.seed)
        self.effective_background = bg_spec
        if background is None:
            if fast_background and not (bg_spec.image_path and Path(bg_spec.image_path).exists()):
                small = (max(2, self.width // 3), max(2, self.height // 3))
                bg = _quick_background_cached(bg_spec, *small)
                bg = cv2.resize(bg, (self.width, self.height), interpolation=cv2.INTER_LINEAR)
            else:
                bg = _quick_background(bg_spec, self.width, self.height)
        else:
            bg = background
        img = fit_cover(bg, self.width, self.height) \
            if bg.shape[:2] != (self.height, self.width) else bg.copy()
        motion = spec.motion
        self.overlay = TextOverlay(spec.text, self.width, self.height, self.duration)
        self.source = None
        if motion.enabled:
            self.source = OversizeSource(img, self.width, self.height, motion.zoom_start,
                                         motion.zoom_end, motion.pan_x, motion.pan_y,
                                         motion.ease)
            self.static = None
        else:
            self.static = img
        # Statik yazı katmanları (scrim + panel) **bir kez** arka plana gömülür.
        # Böylece kare başına iki tam ekran bindirme yapılmaz (önizleme bütçesi).
        self.overlay.bake_static(img, consume=True)
        points = self.points()
        self.glow = GlowField(points, self.width, self.height, motion.glow_strength,
                              damp_rect=self.overlay.layout.panel_rect)
        self.dust = DustField(motion.particles, self.width, self.height,
                              strength=motion.particle_strength)
        self.vignette = make_vignette(self.width, self.height, motion.vignette)
        self.grain = GrainField(self.width, self.height, motion.grain, frames=2)

    # ------------------------------------------------------------------ #
    def points(self) -> list:
        """Işıma noktaları: kullanıcı/motor tarafından bulunmuşsa onlar.

        Hiç yoksa arka plandan **otomatik** çıkarılır (bkz. ``light_points``).
        """
        points = list(getattr(self.effective_background, "glow_points", None) or [])
        if points:
            return points
        image = None
        if self.source is not None:
            image = self.source.source
        elif self.static is not None:
            image = self.static
        if image is None:
            return []
        try:
            from .light_points import find_light_points

            found = find_light_points(image, max_points=8,
                                      exclude_top=float(self.overlay.layout.panel_rect[1])
                                      / max(1, self.height))
        except Exception:            # noqa: BLE001 - nokta bulma asla render'ı bozmaz
            return []
        return [[p.x, p.y] for p in found]

    # ------------------------------------------------------------------ #
    def frame(self, t_ratio: float, out: np.ndarray | None = None,
              frame_index: int = 0) -> np.ndarray:
        """t oranı 0..1 için kareyi üretir."""
        if out is None:
            out = np.empty((self.height, self.width, 3), np.uint8)
        ratio = max(0.0, min(1.0, float(t_ratio)))
        t = ratio * self.duration
        if self.source is not None:
            self.source.render(ratio, out=out)
        else:
            np.copyto(out, self.static)
        motion = self.spec.motion
        if motion.enabled:
            self.glow.apply(out, t)
            self.dust.apply(out, t)
        self.overlay.composite(out, t)
        if self.vignette is not None:
            out[:] = safe_multiply(out, self.vignette)
        self.grain.apply(out, frame_index)
        return out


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

    # ------------------------------------------------- 1a) seslendirme
    # Arayüz üretmişse dosya hazır; değilse ve anlatım açıksa **burada** üretilir
    # (kota/anahtar hatasında video müzikle devam eder — istisna yok).
    narration_path, narration_warnings = resolve_narration(spec, settings, ctx)
    warnings.extend(narration_warnings)
    for warning in narration_warnings:
        ctx.log(warning)
    if narration_path:
        ctx.log(f"Anlatım: {Path(narration_path).name}")
    # DİKKAT: anlatım süresi ``spec.duration``ı değiştirebilir (lead/tail).
    # Kare sayısı **buradan sonra** hesaplanır; aksi hâlde ffmpeg ``-t`` ile
    # erken kapanır ve boru kırılır ("Broken pipe", v1.2.1'de yakalandı).
    total_frames = max(1, int(round(spec.duration * fps)))
    ctx.progress(4.5, "Seslendirme hazır", force=True)

    # ------------------------------------------------------------ 1b) müzik
    music_path, music_source = resolve_music(spec, ctx)
    if music_source:
        ctx.log(f"Müzik: {music_source}")
        # Hazırlanan müziği projeye yaz: karışım/proxy aynı dosyayı kullansın
        music_spec = getattr(spec, "music", None)
        if music_spec is not None and music_path and not Path(music_spec.path or "").is_file():
            music_spec.path = str(music_path)
    elif getattr(spec, "music", None) is not None and spec.music.has_music:
        warnings.append("Müzik hazırlanamadı; video sessiz üretiliyor.")

    # ------------------------------------------------- 2) statik katmanlar
    ctx.progress(5.0, "Katmanlar hazırlanıyor…", force=True)
    # Önizleme ile AYNI hat: Scene (böylece önizleme = render)
    scene = Scene(spec, width, height, background=bg.image)
    motion = spec.motion
    if not scene.glow.sprites and motion.enabled:
        # Işık noktası bulunamadıysa sahne yine de üretilir (ışıma katmanı boş)
        ctx.log("Otomatik ışık noktası bulunamadı; ışıma katmanı atlandı.")
    elif motion.enabled and bg.glow_points:
        ctx.log(f"Işıma noktaları: {len(bg.glow_points)}")
    ctx.progress(8.0, "Katmanlar hazır", force=True)

    # ------------------------------------------------------ 2b) ses karışımı
    # Anlatım (varsa) + müzik: yankı, ducking, süre uyumu. Önizleme proxy'si
    # de aynı WAV'ı kullanır → "önizleme = render" ses tarafında da geçerli.
    mix_path, mix_warnings = build_render_mix(spec, ctx, out_dir)
    warnings.extend(mix_warnings)

    # ---------------------------------------------------------- 3) kodlama
    options = EncodeOptions(
        width=width, height=height, fps=fps, duration=spec.duration, crf=crf, preset=preset,
        # Karışım hazırsa ambiyans ayrı beslenmez (çift ses olmasın)
        audio_path="" if mix_path else (spec.audio.path if spec.audio else ""),
        audio_volume=spec.audio.volume if spec.audio else 0.0,
        audio_fade_in=spec.audio.fade_in if spec.audio else 1.0,
        audio_fade_out=spec.audio.fade_out if spec.audio else 1.0,
        audio_loop=spec.audio.loop if spec.audio else True,
        music_path=str(mix_path) if mix_path else music_path,
        # Karışım hazırsa seviye 1.0; değilse kullanıcı müzik seviyesi
        music_volume=1.0 if mix_path else (
            getattr(spec, "music", None).volume if getattr(spec, "music", None) else 0.0),
        music_only=bool(mix_path),
        loudnorm=not mix_path,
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

            try:
                scene.frame(progress_t, out=frame, frame_index=index)
            except Exception as exc:      # noqa: BLE001 - tek kare tüm işi bitirmesin
                ctx.log(f"Kare {index} üretilemedi ({type(exc).__name__}: {exc}); "
                        "önceki kare tekrarlandı.")
                warnings.append(f"Kare {index} atlandı: {type(exc).__name__}")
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

    Önizleme ölçeğinde (``size``) doğrudan çizilir: 1080p kareyi küçültmekten
    daha hızlı ve daha keskindir. Render ile **aynı** ``Scene`` hattı kullanılır.
    """
    spec.validate()
    width, height = (int(size[0]), int(size[1])) if size else (spec.width, spec.height)
    width = max(16, width)
    height = max(16, height)
    scene = Scene(spec, width, height, fast_background=fast)
    return scene.frame(max(0.0, min(1.0, t_ratio)))


def _quick_background(spec: BackgroundSpec, width: int, height: int) -> np.ndarray:
    if spec.image_path and Path(spec.image_path).exists():
        try:
            return load_image(spec.image_path, rgb=True)
        except (OSError, ValueError):
            pass
    img, _ = procedural.render(spec.procedural_preset, width, height, seed=spec.seed or 94)
    return img
