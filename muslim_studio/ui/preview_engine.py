"""Anlık önizleme motoru (Qt bağlantısı).

`core.preview_scene` (katman önbelleği) + `core.preview_clock` (ses saati,
halka tampon) + `core.preview_refresh` (80 ms debounce, iptal) üçlüsünü Qt'ye
bağlar. **Proxy video varsayılan akışta yoktur**; yalnızca "Tam kalite"
düğmesi tam videoyu üretir.

Akış
----
1. Ayar değişti → `request_refresh()` → 80 ms debounce (denetleyici).
2. Debounce dolunca `_rebuild()`: sahneyi günceller (arka plan aynıysa
   yeniden üretilmez) ve yeni bir kare üretir.
3. "Oynat" → `PlaybackController`: kareler arka planda üretilir, ses saati
   esas alınır, yetişilemeyen kareler atlanır.
4. Zamanlayıcı (`FRAME_TIMER_MS`) tampondan kare çeker ve `frame_ready`
   sinyaliyle gösterir.
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal

from ..core.preview_clock import TARGET_FPS, PlaybackController
from ..core.preview_refresh import PreviewRefreshController
from ..core.preview_scene import PREVIEW_SIZES, PreviewScene

#: Kare tüketicisi zamanlayıcısı (~24 FPS)
FRAME_TIMER_MS = 1000 // TARGET_FPS
#: Durunca tek kare üretmek için kullanılan oran (yazı ortası)
STILL_RATIO = 0.78
#: Arayüzde debounce (ms): 35 ms bekleme + ~41 ms kare < 100 ms bütçesi
UI_SETTLE_MS = 35


class PreviewEngine(QObject):
    """Önizleme karelerini üretir ve oynatır (Qt ana iş parçacığında yönetilir)."""

    #: Yeni kare hazır (RGB ndarray)
    frame_ready = Signal(object)
    #: Durum satırı için kısa bilgi ("Önizleme hazırlanıyor…" gibi)
    status = Signal(str)
    #: Oynatma bitti
    playback_finished = Signal()
    #: Oynatma durumu değişti (oynatılıyor mu)
    playing_changed = Signal(bool)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.scene: PreviewScene | None = None
        self._spec = None
        self._bg_key: str | None = None
        self._text_key: str | None = None
        self._quality = "fast"
        self._ratio = STILL_RATIO
        # Denetleyicinin kendi beklemesi de arayüz beklemesiyle AYNI olmalı;
        # yoksa zamanlayıcı erken tetiklenir, ``ready()`` False döner ve bir
        # tur daha beklenir (ölçülen 160 ms gecikmenin sebebi buydu).
        self._controller = PreviewRefreshController(self._apply_refresh,
                                                    settle_ms=UI_SETTLE_MS)
        self._playback: PlaybackController | None = None
        self._last_frame: np.ndarray | None = None
        self._shown = 0
        self._dropped = 0
        #: Son kareyi üretme süresi (ms) — tanılama
        self.last_frame_ms = 0.0
        #: Proxy (tam video) kaç kez istendi — varsayılan akışta 0 kalmalı
        self.proxy_requests = 0

        #: Arayüzde kullanılan bekleme (ms). Kullanıcı isteği: yazı değişikliği
        #: önizlemede **100 ms** altında görünsün. Ölçülen kare maliyeti ~41 ms
        #: olduğu için bekleme 45 ms'ye çekildi: 45 + 41 = ~86 ms.
        #: ``DEBOUNCE_MS`` (80) patlama birleştirme sabiti olarak kalır; her yeni
        #: düzenleme bu pencereyi baştan başlatır ve uçuştaki işi iptal eder.
        self.ui_settle_ms = self._controller.settle_ms
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(self.ui_settle_ms)
        self._settle.timeout.connect(self._on_settle)

        self._frame_timer = QTimer(self)
        self._frame_timer.setInterval(FRAME_TIMER_MS)
        self._frame_timer.timeout.connect(self._on_frame_tick)

    # ------------------------------------------------------------------ kurulum
    @property
    def quality(self) -> str:
        return self._quality

    @property
    def size(self) -> tuple[int, int]:
        return PREVIEW_SIZES.get(self._quality, PREVIEW_SIZES["fast"])

    def set_quality(self, quality: str) -> None:
        """Hızlı 540×960 / Keskin 720×1280. Değişince sahne yeniden kurulur."""
        quality = "sharp" if str(quality).lower() in {"sharp", "high"} else "fast"
        if quality == self._quality and self.scene is not None:
            return
        self._quality = quality
        self.stop()
        self.scene = None
        self._bg_key = self._text_key = None      # çözünürlük anahtara girer
        if self._spec is not None:
            self.request_refresh(background=True, text=True, delay_ms=0)

    # ------------------------------------------------------------------ istekler
    def request_refresh(self, *, background: bool = False, text: bool = True,
                        delay_ms: int | None = None) -> None:
        """Ayar değişti: 80 ms debounce ile tazele (sıfır gecikme istenebilir)."""
        self._controller.request("edit", background=background, text=text)
        interval = self.ui_settle_ms if delay_ms is None else max(0, delay_ms)
        self._settle.start(interval)

    def set_spec(self, spec, *, ratio: float | None = None) -> None:
        """Proje durumunu ayarla ve (gerekirse) yenilemeyi planla."""
        if ratio is not None:
            self._ratio = max(0.0, min(1.0, float(ratio)))
        from ..core.preview_scene import background_key, text_key

        self._spec = spec
        size = self.size
        new_bg = background_key(spec, size)
        new_text = text_key(spec, size)
        # Anahtarlar **saklanır**: çağıran aynı spec nesnesini yerinde
        # değiştirdiğinde (Qt formları öyle yapar) nesne karşılaştırması
        # "değişmedi" derdi; anahtar karşılaştırması doğru sonucu verir.
        first = self._bg_key is None
        bg_changed = new_bg != self._bg_key
        txt_changed = new_text != self._text_key
        self._bg_key, self._text_key = new_bg, new_text
        if first:
            self.request_refresh(background=True, text=True, delay_ms=0)
            return
        if not (bg_changed or txt_changed):
            return
        # Metin değişimi 80 ms debounce ister; arka plan değişimi zaten ağır
        self.request_refresh(background=bg_changed, text=txt_changed)

    def set_ratio(self, ratio: float) -> None:
        """"An:" kaydırıcısı — oynatmıyorsa kareyi tazele."""
        self._ratio = max(0.0, min(1.0, float(ratio)))
        if self._playback is None:
            self._show_still()

    # ------------------------------------------------------------------ sahne
    def _on_settle(self) -> None:
        if not self._controller.ready():
            # Erken tetiklendi: **kalan** süre kadar bekle (tam pencere değil),
            # yoksa gecikme iki katına çıkar.
            self._settle.start(max(1, int(round(self._controller.remaining_ms()))))
            return
        self._controller.tick()

    def _apply_refresh(self, request, token) -> None:
        if self._spec is None:
            return
        started = time.monotonic()
        if self.scene is None:
            self.status.emit("Önizleme hazırlanıyor…")
            self.scene = PreviewScene(quality=self._quality)
        token.check()
        try:
            changed = self.scene.update(self._spec)
        except Exception as exc:                 # noqa: BLE001 - önizleme uygulamayı düşürmez
            self.status.emit(f"Önizleme üretilemedi: {exc}")
            return
        self.last_frame_ms = (time.monotonic() - started) * 1000.0
        if self._playback is not None:
            # Oynatma sürüyor: sahne değişti, tamponu tazele
            self._playback.seek(self._playback.position)
            return
        if changed == (False, False) and self._last_frame is not None:
            return
        self._show_still()

    def _show_still(self) -> None:
        if self.scene is None or not self.scene.ready:
            return
        started = time.monotonic()
        frame = self.scene.frame(self._ratio)
        self.last_frame_ms = (time.monotonic() - started) * 1000.0
        self._last_frame = frame
        self.frame_ready.emit(frame)

    # ------------------------------------------------------------------ oynatma
    @property
    def playing(self) -> bool:
        return self._playback is not None

    def play(self, position: float | None = None) -> None:
        """Kareleri ses saatiyle oynat (proxy yok)."""
        if self.scene is None or not self.scene.ready:
            self.request_refresh(background=True, text=True, delay_ms=0)
            self.status.emit("Önizleme hazırlanıyor…")
            return
        if self._playback is not None:
            self.stop()
        duration = float(getattr(self.scene, "duration", 0.0) or 0.0)
        start = duration * self._ratio if position is None else max(0.0, position)
        scene = self.scene

        def render(t: float):
            return scene.frame(t / duration if duration else 0.0)

        controller = PlaybackController(render, fps=TARGET_FPS, duration=duration,
                                        with_audio=False)
        controller.play(start)
        self._playback = controller
        self._frame_timer.start()
        self.playing_changed.emit(True)
        self.status.emit("Oynatılıyor — kareler anlık üretiliyor")

    def pause(self) -> None:
        if self._playback is None:
            return
        if self._playback.clock.playing:
            self._playback.pause()
            self.playing_changed.emit(False)
        else:
            self._playback.resume()
            self.playing_changed.emit(True)

    def stop(self) -> None:
        self._frame_timer.stop()
        if self._playback is not None:
            self._playback.stop()
            self._playback = None
            self.playing_changed.emit(False)

    def _on_frame_tick(self) -> None:
        controller = self._playback
        if controller is None:
            return
        item = controller.buffer.latest(controller.clock.position())
        if item is not None:
            controller.stats.record_show()
            self._last_frame = item.image
            self._shown += 1
            self.frame_ready.emit(item.image)
        self._dropped = controller.buffer.dropped
        if controller.done:
            position = controller.clock.duration
            self.stop()
            self._ratio = 0.78
            self._show_still()
            self.status.emit(f"Önizleme bitti · {self.fps:.0f} FPS")
            self.playback_finished.emit()
            _ = position

    @property
    def fps(self) -> float:
        if self._playback is None:
            return 0.0
        return self._playback.stats.fps

    @property
    def dropped_frames(self) -> int:
        return self._dropped

    # ------------------------------------------------------------- tam kalite
    def request_full_quality(self) -> None:
        """Yalnızca **manuel** "Tam kalite" düğmesi bu yolu çağırır."""
        self.proxy_requests += 1
        self._controller.request_full_quality()

    # ------------------------------------------------------------------ temizlik
    def shutdown(self) -> None:
        self.stop()
        self._settle.stop()
        self._frame_timer.stop()
        self.scene = None

    def save_png(self, path: str | Path) -> bool:
        """Son kareyi PNG olarak yaz (dışa aktarma)."""
        if self._last_frame is None:
            return False
        try:
            from PIL import Image

            Image.fromarray(np.asarray(self._last_frame, np.uint8)).save(str(path))
            return True
        except Exception:                        # noqa: BLE001 - dosya yazılamadı
            return False


__all__ = ["FRAME_TIMER_MS", "STILL_RATIO", "UI_SETTLE_MS", "PreviewEngine"]
