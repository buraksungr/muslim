"""QThread tabanlı işçiler: render, arka plan üretimi, ağ istekleri.

Arayüz hiçbir zaman ana iş parçacığında ağ/render yapmaz; tüm uzun işler
buradaki işçilere devredilir ve ``JobContext`` ile iptal edilebilir.
"""
from __future__ import annotations

import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QThread, Signal

from ..core.renderer import RenderResult, render_video
from ..core.runner import CancelledError, JobContext
from ..core.models import VideoSpec


class _WorkerBase(QThread):
    progress = Signal(float, str)      # 0..100
    log = Signal(str)
    failed = Signal(str)               # kullanıcıya gösterilecek hata metni
    cancelled = Signal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._ctx = JobContext(progress_cb=self._on_progress)

    def _on_progress(self, value: float, message: str) -> None:
        if value < 0:
            self.log.emit(message)
        else:
            self.progress.emit(value, message)

    def request_cancel(self) -> None:
        self._ctx.cancel()

    @property
    def context(self) -> JobContext:
        return self._ctx

    def run(self) -> None:  # pragma: no cover - QThread içinde
        try:
            self.work()
        except CancelledError:
            self.cancelled.emit()
        except Exception as exc:  # noqa: BLE001 - kullanıcıya gösterilir
            detail = traceback.format_exc(limit=3)
            self.failed.emit(f"{exc}\n\n{detail}")


class RenderWorker(_WorkerBase):
    """Tek video render işçisi."""

    finished_ok = Signal(object)       # RenderResult
    preview = Signal(object, float)    # numpy RGB kare, zaman (sn)

    def __init__(self, spec: VideoSpec, output_dir: str | Path, settings: dict,
                 crf: int = 18, preset: str = "fast", parent: QObject | None = None):
        super().__init__(parent)
        self.spec = spec
        self.output_dir = str(output_dir)
        self.settings = dict(settings)
        self.crf = crf
        self.preset = preset

    def work(self) -> None:
        result = render_video(
            self.spec, self.output_dir, self.settings, self._ctx,
            crf=self.crf, preset=self.preset,
            on_preview=lambda frame, t: self.preview.emit(frame, t),
        )
        self.finished_ok.emit(result)


@dataclass
class QueueItemResult:
    index: int
    spec_name: str
    result: RenderResult | None = None
    error: str = ""
    cancelled: bool = False


class QueueWorker(_WorkerBase):
    """Toplu kuyruk: videoları sırayla render eder."""

    item_started = Signal(int, str)
    item_done = Signal(object)         # QueueItemResult
    all_done = Signal(list)            # list[QueueItemResult]
    preview = Signal(object, float)

    def __init__(self, specs: list[VideoSpec], output_dir: str | Path, settings: dict,
                 crf: int = 18, preset: str = "fast", parent: QObject | None = None):
        super().__init__(parent)
        self.specs = specs
        self.output_dir = str(output_dir)
        self.settings = dict(settings)
        self.crf = crf
        self.preset = preset

    def work(self) -> None:
        results: list[QueueItemResult] = []
        total = max(1, len(self.specs))
        for index, spec in enumerate(self.specs):
            if self._ctx.cancelled:
                results.append(QueueItemResult(index, spec.display_name, cancelled=True))
                for rest in range(index + 1, len(self.specs)):
                    results.append(QueueItemResult(rest, self.specs[rest].display_name, cancelled=True))
                break
            self.item_started.emit(index, spec.display_name)
            base = index * (100.0 / total)

            def local_progress(value: float, message: str, base=base) -> None:
                if value < 0:
                    self.log.emit(message)
                else:
                    self.progress.emit(base + value / total, message)

            ctx = JobContext(progress_cb=local_progress)
            outer = self._ctx

            # Dış iptali iç bağlama yansıt (basit yoklama)
            import threading

            def relay() -> None:
                while not outer.cancelled and not ctx.cancelled:
                    outer._cancel.wait(0.15)  # type: ignore[attr-defined]
                if outer.cancelled:
                    ctx.cancel()

            relay_thread = threading.Thread(target=relay, daemon=True)
            relay_thread.start()
            try:
                result = render_video(
                    spec, self.output_dir, self.settings, ctx,
                    crf=self.crf, preset=self.preset,
                    on_preview=lambda frame, t: self.preview.emit(frame, t),
                )
                item = QueueItemResult(index, spec.display_name, result=result)
            except CancelledError:
                item = QueueItemResult(index, spec.display_name, cancelled=True)
            except Exception as exc:  # noqa: BLE001
                self.log.emit(f"HATA: {exc}")
                item = QueueItemResult(index, spec.display_name, error=str(exc))
            finally:
                ctx.cancel()
            results.append(item)
            self.item_done.emit(item)
            if item.cancelled:
                for rest in range(index + 1, len(self.specs)):
                    results.append(QueueItemResult(rest, self.specs[rest].display_name, cancelled=True))
                break
        self.all_done.emit(results)


class FunctionWorker(_WorkerBase):
    """Herhangi bir fonksiyonu QThread içinde çalıştırır.

    ``func(ctx, *args)`` imzası beklenir; dönüş değeri ``finished_ok`` ile yayınlanır.
    Ağ isteklerinde (meal, Gemini, Cloudflare) kullanılır.
    """

    finished_ok = Signal(object)

    def __init__(self, func: Callable[..., Any], *args, parent: QObject | None = None, **kwargs):
        super().__init__(parent)
        self._func = func
        self._args = args
        self._kwargs = kwargs

    def work(self) -> None:
        result = self._func(self._ctx, *self._args, **self._kwargs)
        self.finished_ok.emit(result)
