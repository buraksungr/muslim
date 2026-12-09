"""Oynatma saati: ses saati (audio clock) + halka tampon + kare atlama.

Kullanıcı isteği
----------------
"Oynatma sırasında kareler anlık üretilsin (ayrı iş parçacığında, 1-2 sn ileriye
bakan halka tampon). Ses saati esas alınsın, yetişemezse kare atla; görüntü ve
ses senkron kalsın. Hedef: 540×960'ta ≥ 24 FPS."

Tasarım
-------
* **Ses saati kaynaktır.** Video konumu, ses aygıtının çaldığı konumdan türetilir
  (``AudioClock``). Ses yoksa duvar saati (monotonic) kullanılır.
* **Üretici iş parçacığı** (``FrameProducer``) halka tamponu doldurur; tampon
  ``BUFFER_AHEAD_S`` kadar ileriye bakar. Tüketici (Qt zamanlayıcısı) tamponu
  okur, en yakın kareyi gösterir ve **yetemediği kareleri atlar** (düşürür).
* Qt **yok**: buradaki mantık saf Python + ``threading``; başsız test edilebilir.
  Qt tarafı yalnızca ``latest()`` çağırıp kareyi çizer.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

#: Tamponun ileriye bakış süresi (sn) — kullanıcı isteği: 1-2 sn
BUFFER_AHEAD_S = 1.5
#: Hedef kare hızı (önizleme oynatma)
TARGET_FPS = 24
#: Tamponda tutulacak en fazla kare
MAX_BUFFERED_FRAMES = 72
#: Ses saatiyle bu kadar sapan kare "eski" sayılır ve atlanır (sn)
DROP_THRESHOLD_S = 0.18
#: Ses süresi bittiğinde saatin geri sayımı bu kadar sürer (sn)
CLOCK_STALL_S = 0.35


# --------------------------------------------------------------------------- #
# Saat
# --------------------------------------------------------------------------- #
class AudioClock:
    """Oynatma konumu: **ses aygıtı** esas alınır, yoksa duvar saati.

    Ses oynatıcı (QMediaPlayer / winsound) ``notify(position_s)`` ile aygıtın
    gerçek konumunu bildirir; saat bu konumları yumuşakça takip eder
    (aradaki fark büyükse sıçrar, küçükse yumuşatır).
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._started_wall = 0.0
        self._started_pos = 0.0
        self._device_pos: float | None = None
        self._device_at = 0.0
        self._duration = 0.0
        self._playing = False
        self._rate = 1.0
        #: Ses aygıtından gelen son konum ile duvar tahmini arasındaki fark
        self.drift = 0.0

    # ------------------------------------------------------------------ API
    def configure(self, duration: float, rate: float = 1.0) -> None:
        with self._lock:
            self._duration = max(0.0, float(duration))
            self._rate = max(0.1, float(rate))

    def start(self, position: float = 0.0) -> None:
        with self._lock:
            self._started_wall = time.monotonic()
            self._started_pos = max(0.0, float(position))
            self._device_pos = None
            self._playing = True

    def pause(self) -> None:
        with self._lock:
            if not self._playing:
                return
            self._started_pos = self._estimate_locked()
            self._playing = False

    def resume(self) -> None:
        with self._lock:
            if self._playing:
                return
            self._started_wall = time.monotonic()
            self._playing = True

    def stop(self) -> None:
        with self._lock:
            self._playing = False
            self._started_pos = 0.0
            self._started_wall = time.monotonic()
            self._device_pos = None

    def seek(self, position: float) -> None:
        with self._lock:
            self._started_pos = max(0.0, min(self._duration or 1e9, float(position)))
            self._started_wall = time.monotonic()
            self._device_pos = None

    def notify(self, device_position: float) -> None:
        """Ses aygıtı gerçek konumunu bildirdi (senkron referansı)."""
        with self._lock:
            self._device_pos = max(0.0, float(device_position))
            self._device_at = time.monotonic()

    @property
    def playing(self) -> bool:
        return self._playing

    @property
    def duration(self) -> float:
        return self._duration

    def position(self) -> float:
        with self._lock:
            return self._estimate_locked()

    # -------------------------------------------------------------- iç hesap
    def _estimate_locked(self) -> float:
        if not self._playing:
            return self._started_pos
        wall = time.monotonic()
        estimated = self._started_pos + (wall - self._started_wall) * self._rate
        if self._device_pos is not None:
            # Aygıt konumu son bildirimden bu yana ilerletilir
            device = self._device_pos + (wall - self._device_at) * self._rate
            self.drift = device - estimated
            # Büyük sapma (seek / takılma) → aygıta sıçra; küçük sapma → yumuşat
            if abs(self.drift) > 0.30:
                self._started_pos = device
                self._started_wall = wall
                self._started_pos = device
                return device
            return estimated + self.drift * 0.25
        if self._duration and estimated > self._duration:
            return self._duration
        return estimated


class WallClock:
    """Ses yokken kullanılan basit monotonic saat (aynı arayüz)."""

    def __init__(self) -> None:
        self._clock = AudioClock()

    def configure(self, duration: float, rate: float = 1.0) -> None:
        self._clock.configure(duration, rate)

    def start(self, position: float = 0.0) -> None:
        self._clock.start(position)

    def pause(self) -> None:
        self._clock.pause()

    def resume(self) -> None:
        self._clock.resume()

    def stop(self) -> None:
        self._clock.stop()

    def seek(self, position: float) -> None:
        self._clock.seek(position)

    def notify(self, device_position: float) -> None:      # ses yok: yok sayılır
        return

    def position(self) -> float:
        return self._clock.position()

    @property
    def playing(self) -> bool:
        return self._clock.playing

    @property
    def duration(self) -> float:
        return self._clock.duration


# --------------------------------------------------------------------------- #
# Halka tampon
# --------------------------------------------------------------------------- #
@dataclass
class FrameItem:
    """Tampondaki tek kare: zaman + görüntü."""

    t: float                       # sn (video konumu)
    index: int                     # kare numarası
    image: object                  # np.ndarray (RGB)
    made_at: float = field(default_factory=time.monotonic)


class FrameBuffer:
    """Halka tampon: üretici yazar, tüketici **en yakın** kareyi alır."""

    def __init__(self, max_frames: int = MAX_BUFFERED_FRAMES):
        self._lock = threading.Condition()
        self._items: list[FrameItem] = []
        self._max = max(2, int(max_frames))
        self.produced = 0
        self.dropped = 0

    def put(self, item: FrameItem) -> None:
        with self._lock:
            self._items.append(item)
            self._items.sort(key=lambda i: i.t)
            while len(self._items) > self._max:
                self._items.pop(0)                 # en eskiyi düşür
            self.produced += 1
            self._lock.notify_all()

    def latest(self, position: float, *, keep_ahead: bool = True) -> FrameItem | None:
        """``position`` anına **en yakın** (tercihen ≤) kareyi döndür.

        Yetişilemeyen (çok geride kalmış) kareler düşürülür → görüntü sesi
        yakalar, kare atlanır (kullanıcı isteği: "yetişemezse kare atla").
        """
        with self._lock:
            if not self._items:
                return None
            best: FrameItem | None = None
            for item in self._items:
                if item.t <= position + 1e-6:
                    best = item
                else:
                    break
            if best is None:
                best = self._items[0]              # henüz başlamadı
            # Geride kalanları at
            if keep_ahead:
                stale = [i for i in self._items if i.t < position - DROP_THRESHOLD_S]
                if stale:
                    self.dropped += len(stale)
                    self._items = [i for i in self._items if i.t >= position - DROP_THRESHOLD_S]
            return best

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._lock.notify_all()

    def size(self) -> int:
        with self._lock:
            return len(self._items)

    def wait_for(self, count: int = 1, timeout: float = 0.5) -> bool:
        """En az ``count`` kare olana kadar bekle (üretici/tüketici eşleşmesi)."""
        with self._lock:
            return self._lock.wait_for(lambda: len(self._items) >= count, timeout)

    def oldest_t(self) -> float | None:
        with self._lock:
            return self._items[0].t if self._items else None

    def newest_t(self) -> float | None:
        with self._lock:
            return self._items[-1].t if self._items else None


# --------------------------------------------------------------------------- #
# Üretici
# --------------------------------------------------------------------------- #
class FrameProducer:
    """Kareleri ayrı iş parçacığında üretir (halka tamponu doldurur).

    ``render(t) -> np.ndarray`` verilir (t = saniye). Üretici, oynatma konumunun
    ``BUFFER_AHEAD_S`` ilerisine kadar kare üretir ve bekler (CPU boşa yanmasın).
    """

    def __init__(self, render, clock, buffer: FrameBuffer | None = None, *,
                 fps: int = TARGET_FPS, ahead: float = BUFFER_AHEAD_S):
        self.render = render
        self.clock = clock
        self.buffer = buffer or FrameBuffer()
        self.fps = max(1, int(fps))
        self.ahead = max(0.1, float(ahead))
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._paused = threading.Event()
        self.frames_rendered = 0
        self.last_frame_ms = 0.0

    # ------------------------------------------------------------------ API
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="preview-frames",
                                        daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 1.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        self._thread = None

    def pause(self) -> None:
        self._paused.set()

    def resume(self) -> None:
        self._paused.clear()

    def seek(self, position: float) -> None:
        """Konum değişti: tamponu boşalt, üretim yeni konumdan sürsün."""
        self.clock.seek(position)
        self.buffer.clear()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # ------------------------------------------------------------------ döngü
    def _run(self) -> None:
        step = 1.0 / self.fps
        while not self._stop.is_set():
            if self._paused.is_set() or not self.clock.playing:
                self._stop.wait(0.02)
                continue
            newest = self.buffer.newest_t()
            position = self.clock.position()
            duration = self.clock.duration
            # Tampon yeterince ileride mi?
            if newest is not None and newest >= position + self.ahead:
                self._stop.wait(0.004)
                continue
            start = (newest + step) if newest is not None else position
            # Geri kalmışsak (önbellek boş / yeni konum) mevcut andan başla
            if start < position - step:
                start = position
            t = start
            if duration and t > duration:
                self._stop.wait(0.02)
                continue
            started = time.monotonic()
            try:
                image = self.render(t)
            except Exception:                 # noqa: BLE001 - üretim hatası oynatmayı durdurmaz
                self._stop.wait(0.05)
                continue
            self.last_frame_ms = (time.monotonic() - started) * 1000.0
            if image is not None:
                self.buffer.put(FrameItem(t=t, index=int(round(t * self.fps)),
                                          image=image))
                self.frames_rendered += 1


# --------------------------------------------------------------------------- #
# İstatistik
# --------------------------------------------------------------------------- #
@dataclass
class PlaybackStats:
    """Oynatma ölçümü: FPS, atlanan kare, tampon derinliği."""

    shown_frames: int = 0
    dropped_frames: int = 0
    started_at: float = 0.0
    last_show_at: float = 0.0
    intervals: list[float] = field(default_factory=list)

    def record_show(self) -> None:
        now = time.monotonic()
        if self.last_show_at:
            gap = now - self.last_show_at
            if 0 < gap < 2.0:
                self.intervals.append(gap)
                if len(self.intervals) > 400:
                    del self.intervals[:100]
        if not self.started_at:
            self.started_at = now
        self.last_show_at = now
        self.shown_frames += 1

    @property
    def fps(self) -> float:
        if not self.intervals:
            return 0.0
        mean = sum(self.intervals) / len(self.intervals)
        return 1.0 / mean if mean > 0 else 0.0

    @property
    def elapsed(self) -> float:
        if not self.started_at:
            return 0.0
        return max(0.0, (self.last_show_at or time.monotonic()) - self.started_at)

    def meets_target(self, target: int = TARGET_FPS) -> bool:
        return self.fps >= float(target)

    def reset(self) -> None:
        self.__init__()                       # noqa: PLC2801 - basit sıfırlama


# --------------------------------------------------------------------------- #
# Tüketici (Qt zamanlayıcısı bunu çağırır)
# --------------------------------------------------------------------------- #
class PlaybackController:
    """Oynatmayı yönetir: saat + tampon + istatistik (Qt'siz).

    Qt tarafı bir zamanlayıcıyla ``tick()`` çağırır ve dönen kareyi çizer.
    """

    def __init__(self, render, *, fps: int = TARGET_FPS,
                 duration: float = 0.0, with_audio: bool = False):
        self.clock = AudioClock() if with_audio else WallClock()
        self.clock.configure(duration)
        self.buffer = FrameBuffer()
        self.producer = FrameProducer(render, self.clock, self.buffer, fps=fps)
        self.stats = PlaybackStats()
        self.fps = max(1, int(fps))

    # ------------------------------------------------------------------ API
    def play(self, position: float = 0.0) -> None:
        self.clock.start(position)
        self.buffer.clear()
        self.stats.reset()
        self.producer.resume()
        self.producer.start()

    def pause(self) -> None:
        self.clock.pause()
        self.producer.pause()

    def resume(self) -> None:
        self.clock.resume()
        self.producer.resume()

    def stop(self) -> None:
        self.clock.stop()
        self.producer.stop()
        self.buffer.clear()

    def seek(self, position: float) -> None:
        self.producer.seek(position)
        self.stats.reset()

    def tick(self):
        """Gösterilecek kareyi döndür (yoksa None). Kare atlama burada sayılır."""
        item = self.buffer.latest(self.clock.position())
        if item is None:
            return None
        self.stats.record_show()
        self.stats.dropped_frames = self.buffer.dropped
        return item.image

    @property
    def position(self) -> float:
        return self.clock.position()

    @property
    def done(self) -> bool:
        duration = self.clock.duration
        return bool(duration) and self.clock.position() >= duration - 1e-3


__all__ = [
    "BUFFER_AHEAD_S", "DROP_THRESHOLD_S", "MAX_BUFFERED_FRAMES", "TARGET_FPS",
    "AudioClock", "FrameBuffer", "FrameItem", "FrameProducer", "PlaybackController",
    "PlaybackStats", "WallClock",
]
