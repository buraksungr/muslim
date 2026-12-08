"""İptal edilebilir iş parçacığı altyapısı.

Tüm uzun işler (render, arka plan üretimi, ağ istekleri) bu ``JobContext``
üzerinden iptal edilir; ağ istekleri de soket zaman aşımıyla sınırlıdır.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable


class CancelledError(Exception):
    """Kullanıcı işi iptal etti."""


@dataclass
class JobContext:
    """Bir işin ilerleme + iptal durumu."""

    progress_cb: Callable[[float, str], None] | None = None
    _cancel: threading.Event = field(default_factory=threading.Event)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _last_emit: float = 0.0
    _last_value: float = -1.0
    _min_interval: float = 0.05

    # -- iptal ---------------------------------------------------------------
    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def check(self) -> None:
        if self._cancel.is_set():
            raise CancelledError()

    def sleep(self, seconds: float) -> None:
        """İptal edilebilir bekleme."""
        deadline = time.monotonic() + max(0.0, seconds)
        while True:
            self.check()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            self._cancel.wait(min(remaining, 0.1))

    # -- ilerleme ------------------------------------------------------------
    def progress(self, value: float, message: str = "", force: bool = False) -> None:
        """0..100 arası ilerleme bildirir; çok sık sinyal göndermeyi engeller."""
        value = max(0.0, min(100.0, float(value)))
        now = time.monotonic()
        with self._lock:
            if not force:
                if now - self._last_emit < self._min_interval and abs(value - self._last_value) < 0.5:
                    return
            self._last_emit = now
            self._last_value = value
        if self.progress_cb is not None:
            self.progress_cb(value, message)

    def log(self, message: str) -> None:
        if self.progress_cb is not None:
            self.progress_cb(-1.0, message)  # negatif değer = sadece bilgi satırı
