"""Ses dinleme paneli: "Sesi dinle" / "Müziği dinle" / "Karışımı dinle".

Kullanıcı isteği
----------------
* Seslendirme ve Müzik sekmelerinden ayrı ayrı dinleme: anlatım (yankıyla),
  müzik, karışım (ducking + yankı + seviye).
* Video render etmeden, proxy üretmeden — yalnızca ses.
* **Yankı kaydırıcısı Gemini'yi çağırmaz**: ham TTS sesi + yerel DSP
  (`core.audio_monitor`), < 1 sn.
* Oynat/durdur, süre, ilerleme çubuğu.
* Hata olursa **nedenini** göster (`winsound` yedeği dahil).

Tasarım
-------
`AudioMonitor` (Qt'siz, test edilmiş) dosyayı üretir; bu widget yalnızca düğme,
ilerleme ve oynatıcıyı yönetir. Üretim ayrı iş parçacığında yapılır ki arayüz
donmasın.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from ..core.audio_monitor import (KIND_LABELS, KIND_MIX, KIND_MUSIC, KIND_NARRATION,
                                  LOCAL_EFFECT_BUDGET_S, AudioMonitor)

#: İlerleme çubuğu yenileme aralığı (ms)
PROGRESS_MS = 120


class _BuildWorker(QObject):
    """Ses üretimini ayrı iş parçacığında yapar (arayüz donmaz)."""

    done = Signal(object)
    failed = Signal(str)

    def __init__(self, monitor: AudioMonitor, kind: str, kwargs: dict):
        super().__init__()
        self.monitor = monitor
        self.kind = kind
        self.kwargs = kwargs

    def run(self) -> None:
        try:
            preview = self.monitor.build(self.kind, **self.kwargs)
            self.done.emit(preview)
        except Exception as exc:                     # noqa: BLE001 - kullanıcıya göster
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class AudioAuditionPanel(QWidget):
    """Üç dinleme düğmesi + tek oynatıcı + ilerleme çubuğu."""

    #: Hata oldu (başlık, ayrıntı) — ana pencere kutu gösterir
    error = Signal(str, str)
    #: Durum satırı metni
    status = Signal(str)

    def __init__(self, parent=None, *, monitor: AudioMonitor | None = None):
        super().__init__(parent)
        self.monitor = monitor
        self._player = None
        self._previews: dict[str, object] = {}
        self._current: str = ""
        self._kwargs: dict = {}
        self._worker = None
        self._thread = None
        self._timer = QTimer(self)
        self._timer.setInterval(PROGRESS_MS)
        self._timer.timeout.connect(self._on_tick)

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.buttons: dict[str, QPushButton] = {}
        for kind in (KIND_NARRATION, KIND_MUSIC, KIND_MIX):
            btn = QPushButton(KIND_LABELS[kind])
            btn.setObjectName(f"audition_{kind}")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip({
                KIND_NARRATION: "Yalnızca anlatımı yankısıyla dinle (video üretilmez)",
                KIND_MUSIC: "Yalnızca müziği dinle (video üretilmez)",
                KIND_MIX: "Anlatım + müzik karışımını dinle (ducking dahil)",
            }[kind])
            btn.clicked.connect(lambda _checked=False, k=kind: self.toggle(k))
            self.buttons[kind] = btn
            row.addWidget(btn)

        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        row.addWidget(self.progress, 1)

        self.time_label = QLabel("—")
        self.time_label.setMinimumWidth(84)
        self.time_label.setProperty("role", "muted")
        row.addWidget(self.time_label)

    # ------------------------------------------------------------------ kurulum
    def set_monitor(self, monitor: AudioMonitor) -> None:
        self.monitor = monitor

    def set_source(self, **kwargs) -> None:
        """Kaynaklar değişti (yeni TTS dosyası / müzik seçimi).

        ``narration_wav``, ``music_path``, ``total_seconds``, ``echo``,
        ``lead_in``, ``music_gain``, ``duck_db`` anahtarlarını alır.
        """
        previous = dict(self._kwargs)
        self._kwargs = dict(kwargs)
        # Kaynak dosya değiştiyse önbellekleri geçersiz kıl
        for key in ("narration_wav", "music_path"):
            if str(previous.get(key) or "") != str(kwargs.get(key) or ""):
                self._previews.clear()
                break
        self._refresh_labels()

    def _refresh_labels(self) -> None:
        has_voice = bool(self._kwargs.get("narration_wav"))
        has_music = bool(self._kwargs.get("music_path"))
        self.buttons[KIND_NARRATION].setEnabled(has_voice)
        self.buttons[KIND_MUSIC].setEnabled(has_music)
        self.buttons[KIND_MIX].setEnabled(has_voice or has_music)

    # ------------------------------------------------------------------ oynatma
    def toggle(self, kind: str) -> None:
        """Düğme: çalıyorsa durdur, yoksa (gerekirse üretip) çal."""
        if self._player is not None and self._current == kind and self._player.is_playing():
            self.stop()
            return
        if self.monitor is None:
            self.error.emit("Ses dinleme kullanılamıyor",
                            "Ses dinleme motoru hazır değil (audio_monitor yüklenemedi).")
            return
        preview = self._previews.get(kind)
        if preview is not None and Path(preview.path).is_file():
            self._play(kind, preview)
            return
        self._build(kind)

    def stop(self) -> None:
        for btn in self.buttons.values():
            btn.setText(KIND_LABELS[btn.objectName().removeprefix("audition_")])
        if self._player is not None:
            self._player.stop()
        self._timer.stop()
        self.progress.setValue(0)
        self._current = ""
        self.status.emit("Dinleme durduruldu.")

    def _player_for(self):
        if self._player is None:
            from .audio_player import AudioPlayer

            self._player = AudioPlayer(self)
        return self._player

    def _build(self, kind: str) -> None:
        """Sesi üret (yerel, Gemini YOK) — ayrı iş parçacığında."""
        from PySide6.QtCore import QThread

        self._set_busy(kind, "Ses hazırlanıyor…")
        worker = _BuildWorker(self.monitor, kind, dict(self._kwargs))
        thread = QThread(self)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.done.connect(lambda preview, k=kind: self._on_built(k, preview))
        worker.failed.connect(lambda message, k=kind: self._on_failed(k, message))
        worker.done.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        self._worker, self._thread = worker, thread
        thread.start()

    def _set_busy(self, kind: str, message: str) -> None:
        self._current = kind
        for key, btn in self.buttons.items():
            btn.setText(f"⏳ {KIND_LABELS[key]}" if key == kind else KIND_LABELS[key])
        self.status.emit(message)

    def _on_built(self, kind: str, preview) -> None:
        self._previews[kind] = preview
        elapsed = getattr(preview, "elapsed_ms", 0.0) or 0.0
        note = f"{preview.label}: {preview.duration:.1f} sn"
        if elapsed:
            note += f" · yerel işlem {elapsed:.0f} ms"
        if elapsed > LOCAL_EFFECT_BUDGET_S * 1000:
            note += " (bütçe aşıldı)"
        self.status.emit(note)
        self._play(kind, preview)

    def _on_failed(self, kind: str, message: str) -> None:
        self._current = ""
        for key, btn in self.buttons.items():
            btn.setText(KIND_LABELS[key])
        self.status.emit("Ses hazırlanamadı.")
        self.error.emit("Ses hazırlanamadı",
                        f"{KIND_LABELS.get(kind, kind)} için ses üretilemedi.\n\n{message}")

    def _play(self, kind: str, preview) -> None:
        player = self._player_for()
        loaded = player.load_file(preview.path)
        if not loaded:
            detail = getattr(player, "error", "") or "Ses dosyası açılamadı."
            self.error.emit("Ses çalınamadı",
                            "Bu sistemde ses oynatıcı çalışmadı (Qt Multimedia ve "
                            f"winsound yedeği denendi).\n\n{preview.path}\n\n{detail}")
            return
        if not player.play():
            detail = getattr(player, "error", "") or "Oynatıcı başlatılamadı."
            self.error.emit("Ses çalınamadı", detail)
            return
        self._current = kind
        for key, btn in self.buttons.items():
            btn.setText("⏹ Durdur" if key == kind else KIND_LABELS[key])
        self.progress.setValue(0)
        self._timer.start()
        self.time_label.setText(f"0:00 / {self._format(preview.duration)}")
        self.status.emit(f"{KIND_LABELS[kind]} — oynatılıyor")

    def _on_tick(self) -> None:
        player = self._player
        if player is None:
            self._timer.stop()
            return
        duration = player.duration or 0.0
        position = player.position or 0.0
        if duration > 0:
            self.progress.setValue(int(max(0.0, min(1.0, position / duration)) * 1000))
        self.time_label.setText(f"{self._format(position)} / {self._format(duration)}")
        if not player.is_playing() and position >= max(0.0, duration - 0.15):
            self.stop()

    @staticmethod
    def _format(seconds: float) -> str:
        seconds = max(0.0, float(seconds or 0.0))
        return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"

    # ------------------------------------------------------------------ yardım
    def is_playing(self) -> bool:
        return self._player is not None and self._player.is_playing()

    def cleanup(self) -> None:
        self._timer.stop()
        if self._thread is not None:
            try:
                self._thread.quit()
                self._thread.wait(1000)
            except RuntimeError:
                pass
            self._thread = None
        if self._player is not None:
            self._player.cleanup()
            self._player = None

    def describe(self) -> str:
        """Tanılama: hangi ses arka ucu kullanılıyor."""
        from .audio_player import describe_backends

        return describe_backends()


class NarrationAudition(AudioAuditionPanel):
    """Seslendirme sekmesi için hazır panel (yalnız anlatım + karışım)."""

    def __init__(self, parent=None, *, monitor: AudioMonitor | None = None):
        super().__init__(parent, monitor=monitor)
        self.buttons[KIND_MUSIC].setVisible(False)


class MusicAudition(AudioAuditionPanel):
    """Müzik sekmesi için hazır panel (müzik + karışım)."""

    def __init__(self, parent=None, *, monitor: AudioMonitor | None = None):
        super().__init__(parent, monitor=monitor)
        self.buttons[KIND_NARRATION].setVisible(False)


def audition_row(panel: AudioAuditionPanel, title: str = "") -> QWidget:
    """Panel + başlık etiketi (panellere eklemek için yardımcı)."""
    holder = QWidget()
    layout = QVBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    if title:
        label = QLabel(title)
        label.setProperty("role", "muted")
        layout.addWidget(label)
    layout.addWidget(panel)
    return holder


__all__ = ["AudioAuditionPanel", "MusicAudition", "NarrationAudition", "PROGRESS_MS",
           "audition_row"]
