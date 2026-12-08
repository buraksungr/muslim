"""Ortak ön dinleme bileşeni: oynat/durdur, geçen süre, ilerleme çubuğu.

Aynı bileşen hem "Müzik üretici" hem "Kütüphane" bölümünde kullanılır.
Qt Multimedia yoksa ``winsound`` yedeğine düşer (bkz. ``audio_player``);
hiçbiri yoksa kullanıcıya **neden** çalınamadığı gösterilir (sessiz başarısızlık yok).
"""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget

from . import icons
from .audio_player import AudioPlayer


def _fmt(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


class PlayerWidget(QWidget):
    """Kompakt çalar: SVG oynat/durdur simgesi · 0:03 / 0:17 · ilerleme çubuğu."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.player = AudioPlayer(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        self.btn_play = QPushButton("  Oynat")
        self.btn_play.setIcon(icons.icon("play"))
        self.btn_play.setIconSize(icons.icon_size(14))
        self._playing_state = False
        self.btn_play.setProperty("accent", True)
        self.btn_play.setCursor(Qt.PointingHandCursor)
        self.btn_play.clicked.connect(self.toggle)
        row.addWidget(self.btn_play)
        self.time_label = QLabel("0:00 / 0:00")
        self.time_label.setProperty("role", "hint")
        row.addWidget(self.time_label)
        row.addStretch(1)
        self.backend_label = QLabel("")
        self.backend_label.setProperty("role", "caption")
        row.addWidget(self.backend_label)
        layout.addLayout(row)

        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setFixedHeight(6)
        layout.addWidget(self.progress)

        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setProperty("role", "error")
        self.error_label.setVisible(False)
        layout.addWidget(self.error_label)

        self._timer = QTimer(self)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self._tick)
        self._sync_backend_label()

    # ------------------------------------------------------------------ #
    def _sync_backend_label(self) -> None:
        backend = self.player.backend
        name = {"qt": "Qt", "winsound": "winsound", "none": "—"}.get(backend, backend)
        self.backend_label.setText(f"oynatıcı: {name}")
        self.btn_play.setEnabled(backend != "none")

    def load_file(self, path) -> bool:
        ok = self.player.load_file(path)
        self.error_label.setVisible(not ok)
        if not ok:
            self.error_label.setText(self.player.error or "Ses yüklenemedi.")
        self._sync_backend_label()
        self._tick()
        return ok

    def load_url(self, url: str) -> bool:
        ok = self.player.load_url(url)
        if not ok:
            self.error_label.setVisible(True)
            self.error_label.setText(self.player.error or "Ön dinleme açılamadı.")
            return False
        self.backend_label.setText("ön dinleme (ağ)")
        self.progress.setValue(0)
        return True

    def load_array(self, audio, sample_rate: int) -> bool:
        path = self.player.load_array(audio, sample_rate)
        if path is None:
            self.error_label.setVisible(True)
            self.error_label.setText(self.player.error or "Ses hazırlanamadı.")
            return False
        self.error_label.setVisible(False)
        self._sync_backend_label()
        self._tick()
        return True

    def _set_playing_label(self, playing: bool) -> None:
        """Düğme metni + SVG simgesi (glif karakteri yok)."""
        self.btn_play.setText("  Durdur" if playing else "  Oynat")
        self.btn_play.setIcon(icons.icon("pause" if playing else "play"))
        self.btn_play.setIconSize(icons.icon_size(14))
        self._playing_state = playing

    def toggle(self) -> None:
        if self.player.is_playing():
            self.player.pause()
            self._set_playing_label(False)
            self._timer.stop()
            return
        ok = self.player.play()
        if ok:
            self._set_playing_label(True)
            self._timer.start()
            self.error_label.setVisible(False)
        else:
            self.error_label.setVisible(True)
            self.error_label.setText(self.player.error or "Ses çalınamadı.")
            self._timer.stop()
        self._sync_backend_label()

    def stop(self) -> None:
        self.player.stop()
        self._set_playing_label(False)
        self._timer.stop()
        self.progress.setValue(0)
        self._tick()

    def _tick(self) -> None:
        duration = self.player.duration
        position = self.player.position
        self.time_label.setText(f"{_fmt(position)} / {_fmt(duration)}")
        if duration > 0:
            self.progress.setValue(int(min(1.0, position / duration) * 1000))
        else:
            self.progress.setValue(0)
        if self.player.is_playing() and not getattr(self, "_playing_state", False):
            self._set_playing_label(True)
        if not self.player.is_playing() and getattr(self, "_playing_state", False):
            if duration <= 0 or position >= duration - 0.15:
                self._set_playing_label(False)
                self._timer.stop()

    def cleanup(self) -> None:
        self._timer.stop()
        self.player.cleanup()


__all__ = ["PlayerWidget"]
