"""Ayar değişince önizlemeyi tazeleyen denetleyici: 80 ms debounce + iptal.

Kullanıcı isteği
----------------
* Ayar değişikliği (yazı, renk, efekt, müzik…) önizlemeye **80 ms** içinde
  yansısın; kaydırıcıyı sürüklerken her pikselde render tetiklenmesin.
* Yeni değişiklik gelince **önceki iş iptal edilsin**; sıra kalmasın.
* Tam video proxy'si **varsayılan akışta olmasın** (yalnızca "Tam kalite"
  düğmesi); önizleme kare kare anlık üretilsin.

Bu modül Qt'den bağımsızdır: Qt tarafı (`ui/main_window.py`) bir zamanlayıcı
kurup ``tick()`` çağırır. Böylece "proxy asla çağrılmadı" ve "80 ms debounce"
şartları başsız test edilebilir.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from .preview_scene import DEBOUNCE_MS
from .runner import JobContext

#: Kullanıcı isteği: 80 ms debounce
SETTLE_MS = DEBOUNCE_MS
#: Önizleme kare üretiminde kabul edilen en uzun süre (sn)
PREVIEW_TIMEOUT_S = 8.0


@dataclass
class RefreshRequest:
    """Bekleyen önizleme tazeleme isteği (hangi parçalar değişti)."""

    reason: str = "edit"
    background: bool = False
    text: bool = False
    created_at: float = field(default_factory=time.monotonic)

    def merge(self, other: "RefreshRequest") -> "RefreshRequest":
        return RefreshRequest(reason=other.reason or self.reason,
                              background=self.background or other.background,
                              text=self.text or other.text,
                              created_at=max(self.created_at, other.created_at))


class CancellationToken:
    """Tek iş için iptal bayrağı (``JobContext`` ile aynı arayüz)."""

    def __init__(self) -> None:
        self._ctx = JobContext()
        self.started_at = time.monotonic()

    def cancel(self) -> None:
        self._ctx.cancel()

    @property
    def cancelled(self) -> bool:
        return self._ctx.cancelled

    def check(self) -> None:
        self._ctx.check()

    @property
    def age_ms(self) -> float:
        return (time.monotonic() - self.started_at) * 1000.0


class PreviewRefreshController:
    """Debounce + tek iş + iptal.

    Örnek (Qt)::

        ctl = PreviewRefreshController(on_rebuild=lambda req, tok: ...)
        slider.valueChanged.connect(lambda v: ctl.request("echo", text=True))
        # QTimer(10 ms) → if ctl.tick(): ...
    """

    def __init__(self, apply, *, settle_ms: int = SETTLE_MS):
        self.apply = apply
        self.settle_ms = max(0, int(settle_ms))
        self._lock = threading.Lock()
        self._pending: RefreshRequest | None = None
        self._token: CancellationToken | None = None
        #: Sayaçlar (testler ve tanılama için)
        self.requests = 0
        self.applied = 0
        self.cancelled = 0
        #: Tam video (proxy) yolu — varsayılan akışta **kullanılmaz**
        self.proxy_calls = 0

    # ------------------------------------------------------------------ API
    def request(self, reason: str = "edit", *, background: bool = False,
                text: bool = False) -> None:
        """Ayar değişti: debounce başlat (aynı anda gelenler birleştirilir)."""
        incoming = RefreshRequest(reason=reason, background=background, text=text)
        with self._lock:
            self.requests += 1
            if self._pending is None:
                self._pending = incoming
            else:
                self._pending = self._pending.merge(incoming)
            # Uçuştaki iş eski ayarlarla çalışıyorsa hemen iptal et
            if self._token is not None:
                self._token.cancel()
                self._token = None
                self.cancelled += 1

    def pending(self) -> RefreshRequest | None:
        with self._lock:
            return self._pending

    def ready(self, now: float | None = None) -> bool:
        """Debounce süresi doldu mu?"""
        with self._lock:
            if self._pending is None:
                return False
            elapsed_ms = ((now or time.monotonic()) - self._pending.created_at) * 1000.0
            return elapsed_ms >= self.settle_ms

    def remaining_ms(self, now: float | None = None) -> float:
        """Bekleyen isteğin debounce'undan kalan süre (ms).

        Zamanlayıcı erken tetiklenirse (Qt tekrar başlatmada tam pencere
        beklerdi) kalan süre kadar beklenir — toplam gecikme şişmez.
        """
        with self._lock:
            if self._pending is None:
                return 0.0
            elapsed = ((now or time.monotonic()) - self._pending.created_at) * 1000.0
            return max(0.0, self.settle_ms - elapsed)

    def tick(self, now: float | None = None) -> bool:
        """Zamanlayıcıdan çağrılır: hazırsa işi uygula, uygulandıysa True."""
        with self._lock:
            if self._pending is None:
                return False
            elapsed_ms = ((now or time.monotonic()) - self._pending.created_at) * 1000.0
            if elapsed_ms < self.settle_ms:
                return False
            job = self._pending
            self._pending = None
            token = CancellationToken()
            self._token = token
        try:
            if token.cancelled:
                return False
            self.apply(job, token)
            self.applied += 1
            return True
        finally:
            with self._lock:
                if self._token is token:
                    self._token = None

    def flush(self) -> bool:
        """Debounce'u beklemeden uygula (kullanıcı Enter'a bastı / sahne bitti)."""
        with self._lock:
            if self._pending is None:
                return False
        return self.tick(now=time.monotonic() + (self.settle_ms / 1000.0) + 1.0)

    @property
    def busy(self) -> bool:
        return self._token is not None

    def cancel_all(self) -> None:
        with self._lock:
            self._pending = None
            if self._token is not None:
                self._token.cancel()
                self._token = None
                self.cancelled += 1

    # ------------------------------------------------------------ tam kalite
    def request_full_quality(self, reason: str = "manual") -> None:
        """Kullanıcı **açıkça** "Tam kalite" düğmesine bastı → proxy yolu.

        Varsayılan akış bu yolu hiç çağırmaz; testle doğrulanır.
        """
        self.proxy_calls += 1
        self.request(reason=reason, background=True, text=True)


class PreviewPipeline:
    """Sahne + denetleyici: ayar değişimini doğru katmana yönlendirir.

    ``scene`` bir ``PreviewScene``; ``renderer`` testlerde sahte olabilir.
    """

    def __init__(self, scene, *, settle_ms: int = SETTLE_MS):
        self.scene = scene
        self.controller = PreviewRefreshController(self._apply, settle_ms=settle_ms)
        #: Son uygulanan istek (tanılama)
        self.last_request: RefreshRequest | None = None
        #: Sahne kurulumu kaç kez yapıldı (arka plan pahalı)
        self.scene_builds = 0
        self._spec = None

    def _apply(self, request: RefreshRequest, token: CancellationToken) -> None:
        self.last_request = request
        token.check()
        if self._spec is not None:
            started = time.monotonic()
            self.scene.update(self._spec)
            if (time.monotonic() - started) > 0.5:
                self.scene_builds += 1

    def set_spec(self, spec, reason: str = "edit") -> None:
        """Yeni proje durumu: hangi katmanların değiştiğini anahtarlardan bulur."""
        previous = self._spec
        self._spec = spec
        background = True
        text = True
        if previous is not None:
            from .preview_scene import background_key, text_key

            size = tuple(getattr(self.scene, "size", (540, 960)))
            background = background_key(previous, size) != background_key(spec, size)
            text = text_key(previous, size) != text_key(spec, size)
            if not (background or text):
                return                     # hiçbir şey değişmedi → iş yok
        self.controller.request(reason, background=background, text=text)

    def tick(self) -> bool:
        return self.controller.tick()

    @property
    def proxy_calls(self) -> int:
        return self.controller.proxy_calls

    def full_quality(self) -> None:
        self.controller.request_full_quality()


__all__ = ["CancellationToken", "PREVIEW_TIMEOUT_S", "PreviewPipeline",
           "PreviewRefreshController", "RefreshRequest", "SETTLE_MS"]
