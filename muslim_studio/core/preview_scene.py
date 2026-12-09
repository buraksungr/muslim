"""Önizleme sahnesi: katman önbelleği + düşük çözünürlük (anlık önizleme).

Neden?
------
v1.2.1'de kullanıcı en küçük ayarı değiştirdiğinde (yazı, konum, boyut, renk,
efekt) uygulama **videoyu baştan kare kare render ediyordu** ("Önizleme kare
223/408"). Bu modül tam video yerine:

1. **Duran kare** üretir — yalnızca gösterilen tek kare yeniden çizilir,
2. **Katman önbelleği** tutar — arka plan yalnızca *arka plan* değişince
   yeniden hazırlanır; yazı değişince arka plana hiç dokunulmaz,
3. Kare bütçesini ölçer (``<= 20 ms``).

Tasarım
-------
``renderer.Scene`` **aynı** çizim hattıdır (önizleme = render birebir); burada
yapılan tek şey onu akıllıca yeniden kullanmak:

* **Arka plan anahtarı**: mod, görsel yolu, prosedürel hazır ayar, tohum,
  sığdırma, odak, hareket/Ken Burns, parçacık, vinyet, grain, ışıma noktaları,
  çözünürlük. Yalnızca bu değişince arka plan + efekt katmanları yeniden kurulur.
* **Yazı anahtarı**: tüm ``TextSpec`` alanları + süre. Değişince yalnızca
  ``TextOverlay`` yeniden kurulur (arka plan dokusu **aynı nesne** kalır).
* **Kare anahtarı**: ``(t oranı, kare indeksi)``. Aynı kare tekrar istenirse
  önbellekten döner (zaman çubuğu sürüklerken anında).

Qt bağımlılığı yoktur; başsız test edilebilir.
"""
from __future__ import annotations

import hashlib
import json
import time
from collections import OrderedDict
from dataclasses import dataclass, field

import numpy as np

#: Varsayılan önizleme çözünürlükleri (Ayarlar: "Hızlı" / "Keskin")
PREVIEW_SIZES = {
    "fast": (540, 960),        # Hızlı (varsayılan)
    "sharp": (720, 1280),      # Keskin
}
DEFAULT_PREVIEW_QUALITY = "fast"
#: Kare bütçesi (ms) — hedef: kare başına <= 20 ms
FRAME_BUDGET_MS = 20.0
#: Duran kare hedefi (ms) — debounce sonrası gösterime kadar
STILL_BUDGET_MS = 100.0
#: Ayar değişikliğinden sonra bekleme (ms)
DEBOUNCE_MS = 80
#: Zaman çubuğu önbelleğinde tutulacak kare sayısı
FRAME_CACHE_SIZE = 64


# --------------------------------------------------------------------------- #
# Anahtarlar
# --------------------------------------------------------------------------- #
def _round(value: float, digits: int = 4) -> float:
    return round(float(value), digits)


def background_key(spec, size: tuple[int, int]) -> str:
    """Yalnızca **arka planı** etkileyen alanlar (yazı burada YOK).

    Amaç: yazı/konum/renk değiştiğinde bu anahtar **aynı** kalır → pahalı arka
    plan üretimi (prosedürel duvar ~0,6 sn) tekrarlanmaz.
    """
    bg = spec.background
    motion = spec.motion
    payload = {
        "v": 1,
        "size": [int(size[0]), int(size[1])],
        "bg": {
            "mode": bg.mode,
            "image": bg.image_path,
            "preset": bg.procedural_preset,
            "seed": int(bg.seed or 0),
            "fit": bg.fit_mode,
            "focus": [_round(bg.focus_x), _round(bg.focus_y)],
            "glow": [[_round(p[0]), _round(p[1])] for p in (bg.glow_points or [])],
        },
        "motion": {
            "enabled": bool(motion.enabled),
            "zoom": [_round(motion.zoom_start), _round(motion.zoom_end)],
            "pan": [_round(motion.pan_x), _round(motion.pan_y)],
            "ease": getattr(motion, "ease", ""),
            "particles": int(motion.particles),
            "particle_strength": _round(motion.particle_strength),
            "vignette": _round(motion.vignette),
            "grain": _round(motion.grain),
            "glow_strength": _round(motion.glow_strength),
        },
    }
    return hashlib.sha1(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def text_key(spec, size: tuple[int, int]) -> str:
    """Yalnızca **yazıyı** etkileyen alanlar + çözünürlük + süre."""
    text = spec.text
    payload = {
        "v": 1,
        "size": [int(size[0]), int(size[1])],
        "duration": _round(spec.duration, 3),
        "text": {name: getattr(text, name) for name in (
            "title", "subtitle", "body", "color", "accent_color", "title_size",
            "subtitle_size", "body_size", "position", "align", "offset_x",
            "offset_y", "font_family", "font_weight", "line_spacing",
            "reveal_mode", "panel", "panel_strength", "scrim", "ornament",
            "shadow", "body_start_ratio", "done_ratio", "fade_out",
            "line_pause", "safe_area",
        ) if hasattr(text, name)},
    }
    return hashlib.sha1(json.dumps(payload, sort_keys=True, default=str)
                        .encode()).hexdigest()[:16]


# --------------------------------------------------------------------------- #
# İstatistik
# --------------------------------------------------------------------------- #
@dataclass
class SceneStats:
    """Ölçüm: ne yeniden kuruldu, kare ne kadar sürdü."""

    rebuilds_background: int = 0
    rebuilds_text: int = 0
    frames: int = 0
    frame_ms: list[float] = field(default_factory=list)
    last_build_ms: float = 0.0

    def record_frame(self, ms: float) -> None:
        self.frames += 1
        self.frame_ms.append(ms)
        if len(self.frame_ms) > 600:
            del self.frame_ms[:200]

    @property
    def mean_ms(self) -> float:
        return sum(self.frame_ms) / max(1, len(self.frame_ms))

    @property
    def max_ms(self) -> float:
        return max(self.frame_ms, default=0.0)

    @property
    def p95_ms(self) -> float:
        if not self.frame_ms:
            return 0.0
        ordered = sorted(self.frame_ms)
        return ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]

    def within_budget(self, budget_ms: float = FRAME_BUDGET_MS) -> bool:
        return self.frames > 0 and self.p95_ms <= budget_ms

    def reset(self) -> None:
        self.__init__()                      # noqa: PLC2801 - basit sıfırlama


# --------------------------------------------------------------------------- #
# Sahne
# --------------------------------------------------------------------------- #
class PreviewScene:
    """Katman önbellekli önizleme sahnesi (render ile **aynı** hat).

    Kullanım::

        scene = PreviewScene(size=(540, 960))
        scene.update(spec)                 # yalnızca değişen katman yeniden kurulur
        frame = scene.frame(0.42)          # gösterilen tek kare

    ``update`` geri dönüşü ``(bg_rebuilt, text_rebuilt)``: hangi katmanın
    yeniden kurulduğunu söyler (testler ve ilerleme göstergesi için).
    """

    def __init__(self, size: tuple[int, int] | None = None,
                 quality: str = DEFAULT_PREVIEW_QUALITY):
        self.quality = quality if quality in PREVIEW_SIZES else DEFAULT_PREVIEW_QUALITY
        self.size: tuple[int, int] = tuple(size or PREVIEW_SIZES[self.quality])
        self.spec = None
        self._scene = None                 # renderer.Scene (asıl çizim)
        self._bg_key: str | None = None
        self._text_key: str | None = None
        self._frame_cache: OrderedDict[tuple, np.ndarray] = OrderedDict()
        #: Son istenen zaman oranı — yazı düzenlemesinde yalnız görünür satırlar
        #: hazırlanır (tembel glif üretimi).
        self.last_ratio: float = 0.78
        self.stats = SceneStats()

    # ------------------------------------------------------------------ API
    def set_quality(self, quality: str) -> bool:
        """Hızlı ↔ Keskin. Çözünürlük değişir → her iki katman yenilenir."""
        if quality not in PREVIEW_SIZES or quality == self.quality:
            return False
        self.quality = quality
        self.size = PREVIEW_SIZES[quality]
        self.invalidate(all=True)
        return True

    def invalidate(self, *, all: bool = True, background: bool = False) -> None:
        """Önbelleği bırak (sonraki ``update`` yeniden kurar)."""
        if all:
            self._bg_key = None
            self._text_key = None
            self._scene = None
        elif background:
            self._bg_key = None
            self._scene = None
        self._frame_cache.clear()

    def update(self, spec) -> tuple[bool, bool]:
        """Sahneyi ``spec`` ile eşitle; yalnızca değişen katmanı yeniden kur.

        Dönüş: ``(arka plan yeniden kuruldu, yazı yeniden kuruldu)``.
        """
        from .renderer import Scene
        from .text import TextOverlay

        self.spec = spec
        new_bg = background_key(spec, self.size)
        new_text = text_key(spec, self.size)
        bg_changed = new_bg != self._bg_key or self._scene is None
        text_changed = new_text != self._text_key or self._scene is None

        if not bg_changed and not text_changed:
            return (False, False)

        started = time.perf_counter()
        if bg_changed:
            # Tam sahne: arka plan + efekt katmanları sıfırdan
            self._scene = Scene(spec, self.size[0], self.size[1])
            self._bg_key = new_bg
            self._text_key = new_text
            self.stats.rebuilds_background += 1
            self.stats.rebuilds_text += 1
        else:
            # Yalnızca yazı: arka plan dokusu ve efekt alanları KORUNUR
            scene = self._scene
            scene.spec = spec
            scene.duration = float(spec.duration)
            previous_text = getattr(scene.spec.text, "title", None), \
                getattr(scene.spec.text, "body", None)
            inherited = getattr(scene.overlay, "_base_layers", None)
            scene.overlay = TextOverlay(spec.text, scene.width, scene.height,
                                        scene.duration, layer_cache=inherited)
            # Yalnızca **değişen** satırların glifleri hemen hazırlanır; kalan
            # satırlar ilk gösterildiklerinde (kare içinde) üretilir. Yazı
            # düzenlemesinde böylece 11 satırın tamamı yeniden rasterize edilmez.
            scene.overlay.prepare_changed(previous_text, t_ratio=self.last_ratio)
            self._text_key = new_text
            self.stats.rebuilds_text += 1
        self.stats.last_build_ms = (time.perf_counter() - started) * 1000.0
        self._frame_cache.clear()
        return (bg_changed, text_changed)

    # ----------------------------------------------------------------- kare
    def frame(self, t_ratio: float, *, frame_index: int = 0,
              cache: bool = True) -> np.ndarray | None:
        """``t_ratio`` (0..1) anındaki kare. Kare önbelleğe alınır."""
        if self._scene is None:
            return None
        ratio = max(0.0, min(1.0, float(t_ratio)))
        self.last_ratio = ratio
        key = (round(ratio, 5), int(frame_index) if _grain_active(self.spec) else 0)
        if cache:
            hit = self._frame_cache.get(key)
            if hit is not None:
                self._frame_cache.move_to_end(key)
                return hit
        started = time.perf_counter()
        out = self._scene.frame(ratio, frame_index=frame_index)
        elapsed = (time.perf_counter() - started) * 1000.0
        self.stats.record_frame(elapsed)
        if cache:
            # Kopya: çağıran tamponu değiştirse önbellek bozulmasın
            self._frame_cache[key] = out.copy()
            while len(self._frame_cache) > FRAME_CACHE_SIZE:
                self._frame_cache.popitem(last=False)
        return out

    @property
    def ready(self) -> bool:
        return self._scene is not None

    @property
    def duration(self) -> float:
        return float(self._scene.duration) if self._scene is not None else 0.0

    # ------------------------------------------------------------- yardımcı
    def glow_points(self) -> list:
        """Sahnenin kullandığı ışıma noktaları (arayüzde göstermek için)."""
        if self._scene is None:
            return []
        try:
            return list(self._scene.points())
        except Exception:                     # noqa: BLE001 - nokta bulma opsiyonel
            return []

    def panel_rect(self) -> tuple[int, int, int, int] | None:
        if self._scene is None:
            return None
        return getattr(self._scene.overlay.layout, "panel_rect", None)


def _grain_active(spec) -> bool:
    """Grain kare indeksine bağlıysa önbellek anahtarına indeks girer."""
    try:
        return float(spec.motion.grain) > 0.0
    except Exception:                          # noqa: BLE001
        return False


# --------------------------------------------------------------------------- #
# Tek karelik yardımcı (duran kare = tek kare)
# --------------------------------------------------------------------------- #
def still_frame(spec, t_ratio: float = 0.8,
                size: tuple[int, int] | None = None) -> np.ndarray:
    """Tek kare üret (kısa ömürlü; önbellek kurmadan).

    Önizleme sahnesi zaten önbellekli olduğu için arayüz bunu kullanır; bu
    fonksiyon testler ve küçük resimler içindir.
    """
    from .renderer import Scene

    width, height = size or PREVIEW_SIZES[DEFAULT_PREVIEW_QUALITY]
    scene = Scene(spec, int(width), int(height), fast_background=True)
    return scene.frame(max(0.0, min(1.0, float(t_ratio))))


__all__ = [
    "DEBOUNCE_MS", "DEFAULT_PREVIEW_QUALITY", "FRAME_BUDGET_MS", "FRAME_CACHE_SIZE",
    "PREVIEW_SIZES", "PreviewScene", "STILL_BUDGET_MS", "SceneStats",
    "background_key", "still_frame", "text_key",
]
