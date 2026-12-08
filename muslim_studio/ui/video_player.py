"""9:16 çerçeve içinde **gerçek video** önizleme oynatıcısı.

Kullanıcı isteği (v1.2.0)
-------------------------
* "Önizle" proxy videosunu üretir ve 9:16 çerçevede **otomatik oynatır**.
* Oynat/duraklat, ileri-geri sarma (seek), **döngü**, **sesi kapat**.
* Qt Multimedia başlatılamazsa proxy **sistem oynatıcısıyla** açılır ve
  kullanıcıya **neden** önizlemenin uygulama içinde oynatılamadığı açıklanır
  (sessiz başarısızlık yok).

Tasarım notları
---------------
``QVideoWidget`` yerine kendi çizimimizi kullanıyoruz: kare yuvarlak köşeli
telefon çerçevesinin içine tam oturur ve pencere yeniden boyutlandığında
doğru ölçeklenir. ``QGraphicsVideoItem`` benzeri bir çözüm Qt6'da sahne
yönetimi gerektirir; ``QVideoSink`` + ``QImage`` en taşınabilir yoldur.

Tarayıcı/başsız ortamda (CI) Qt Multimedia arka ucu olmayabilir; bu durumda
widget yine de çizilir ve ``UnavailableNotice`` gösterilir.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QPushButton, QSlider,
                               QVBoxLayout, QWidget)

from . import icons

ASPECT = 1080 / 1920
FRAME_RADIUS = 20


def qt_multimedia_available() -> tuple[bool, str]:
    """Qt Multimedia import edilebiliyor mu? (paketleme hatasını raporlar)"""
    try:
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer  # noqa: F401
    except Exception as exc:                      # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"
    return True, ""


class VideoSurface(QWidget):
    """Proxy karelerini 9:16 çerçeve içinde çizer (yuvarlatılmış köşe)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._image: QImage | None = None
        self._placeholder = "Önizleme için “Önizle”ye basın"
        self.setMinimumSize(220, 380)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)

    def set_image(self, image: QImage | None) -> None:
        self._image = image
        self.update()

    def clear(self) -> None:
        self._image = None
        self.update()

    def set_placeholder(self, text: str) -> None:
        self._placeholder = text
        self.update()

    def video_rect(self):
        from PySide6.QtCore import QRectF

        margin = 4.0
        avail_w = max(10.0, self.width() - 2 * margin)
        avail_h = max(10.0, self.height() - 2 * margin)
        h = avail_h
        w = h * ASPECT
        if w > avail_w:
            w = avail_w
            h = w / ASPECT
        return QRectF((self.width() - w) / 2.0, (self.height() - h) / 2.0, w, h)

    def paintEvent(self, event) -> None:          # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform, True)
        painter.fillRect(self.rect(), QColor("#0E0D11"))
        rect = self.video_rect()
        painter.save()
        painter.setBrush(QColor("#08070A"))
        painter.setPen(QPen(QColor("#3A3644"), 1.2))
        painter.drawRoundedRect(rect, FRAME_RADIUS, FRAME_RADIUS)
        from PySide6.QtGui import QPainterPath

        clip = QPainterPath()
        clip.addRoundedRect(rect, FRAME_RADIUS, FRAME_RADIUS)
        painter.setClipPath(clip)
        if self._image is not None and not self._image.isNull():
            scaled = self._image.scaled(rect.size().toSize(), Qt.KeepAspectRatioByExpanding,
                                        Qt.SmoothTransformation)
            painter.drawImage(rect, scaled)
        else:
            painter.setPen(QColor("#6E6878"))
            font = QFont(painter.font())
            font.setPointSizeF(9.5)
            painter.setFont(font)
            painter.drawText(rect, Qt.AlignCenter | Qt.TextWordWrap, self._placeholder)
        painter.restore()
        painter.end()


class VideoPreviewPlayer(QWidget):
    """Önizleme oynatıcısı + denetimler (oynat, seek, döngü, sessiz)."""

    #: Oynatma başarısız → (özet, ayrıntı)
    playback_failed = Signal(str, str)
    #: Kullanıcı "Önizle"ye bastı → ana pencere proxy üretir
    refresh_requested = Signal()
    #: Seek istendi (saniye)
    seek_requested = Signal(float)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._path: Path | None = None
        self._duration = 0.0
        self._available, self._reason = qt_multimedia_available()
        # Oyuncu **tembel** kurulur: pencere açılışında ses aygıtı/arka uç
        # yoklamak (özellikle başsız CI'da) gereksiz risk yaratıyor.
        self._player = None
        self._audio = None
        self._sink = None
        self._initialized = False
        self._external = False
        self._user_seek = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.surface = VideoSurface(self)
        layout.addWidget(self.surface, 1)

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(6)
        self.btn_play = QPushButton()
        self.btn_play.setIcon(icons.icon("play"))
        self.btn_play.setIconSize(icons.icon_size(16))
        self.btn_play.setFixedWidth(40)
        self.btn_play.setToolTip("Oynat / duraklat (Boşluk)")
        self.btn_play.clicked.connect(self.toggle)
        bar.addWidget(self.btn_play)

        self.seek = QSlider(Qt.Horizontal)
        self.seek.setRange(0, 1000)
        self.seek.setValue(0)
        self.seek.setFixedHeight(18)
        self.seek.sliderPressed.connect(self._on_seek_pressed)
        self.seek.sliderReleased.connect(self._on_seek_released)
        bar.addWidget(self.seek, 1)

        self.time_label = QLabel("0:00 / 0:00")
        self.time_label.setProperty("role", "hint")
        self.time_label.setMinimumWidth(86)
        bar.addWidget(self.time_label)

        self.loop_btn = QPushButton()
        self.loop_btn.setIcon(icons.icon("repeat"))
        self.loop_btn.setIconSize(icons.icon_size(16))
        self.loop_btn.setCheckable(True)
        self.loop_btn.setChecked(True)
        self.loop_btn.setFixedWidth(34)
        self.loop_btn.setToolTip("Döngü (sürekli oynat)")
        bar.addWidget(self.loop_btn)

        self.mute_btn = QPushButton()
        self.mute_btn.setIcon(icons.icon("volume"))
        self.mute_btn.setIconSize(icons.icon_size(16))
        self.mute_btn.setCheckable(True)
        self.mute_btn.setFixedWidth(34)
        self.mute_btn.setToolTip("Sesi kapat / aç")
        self.mute_btn.toggled.connect(self.set_muted)
        bar.addWidget(self.mute_btn)

        self.speed_combo = QComboBox()
        self.speed_combo.addItem("1×", 1.0)
        self.speed_combo.addItem("1,5×", 1.5)
        self.speed_combo.setFixedWidth(58)
        self.speed_combo.currentIndexChanged.connect(self._on_speed)
        bar.addWidget(self.speed_combo)
        layout.addLayout(bar)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setProperty("role", "hint")
        layout.addWidget(self.status)

        self.warning = QLabel("")
        self.warning.setWordWrap(True)
        self.warning.setProperty("role", "error")
        self.warning.setVisible(False)
        layout.addWidget(self.warning)

        if not self._available:
            self.status.setText("Uygulama içi oynatıcı kullanılamıyor; önizleme "
                                "sistem oynatıcısıyla açılır.")

    # ------------------------------------------------------------------ #
    def _ensure_player(self) -> None:
        """Oynatıcıyı ilk kullanımda kurar (bir kez)."""
        if self._initialized or not self._available:
            return
        self._initialized = True
        self._init_qt()

    def _init_qt(self) -> None:
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink

            self._player = QMediaPlayer(self)
            # Ses aygıtı yoksa QAudioOutput oluşturmayız: bazı sürücülerde
            # çıkışta çökme sebebi. Video yine oynar, ses sessiz kalır.
            try:
                from PySide6.QtMultimedia import QMediaDevices

                has_output = not QMediaDevices.defaultAudioOutput().isNull()
            except Exception:                     # noqa: BLE001
                has_output = False
            if has_output:
                self._audio = QAudioOutput(self)
                self._audio.setVolume(0.9)
                self._player.setAudioOutput(self._audio)
            else:
                self.mute_btn.setEnabled(False)
                self.mute_btn.setToolTip("Bu sistemde ses çıkışı yok")
            self._sink = QVideoSink(self)
            self._player.setVideoSink(self._sink)
            self._sink.videoFrameChanged.connect(self._on_frame)
            self._player.positionChanged.connect(self._on_position)
            self._player.durationChanged.connect(self._on_duration)
            self._player.playbackStateChanged.connect(self._on_state)
            self._player.mediaStatusChanged.connect(self._on_media_status)
            self._player.errorOccurred.connect(self._on_error)
            # Qt Multimedia'nın arka ucu gerçekten var mı? (paketleme/sürücü)
            if not self._player.isAvailable():
                self._degrade("Bu sistemde Qt Multimedia oynatıcı arka ucu yok")

        except Exception as exc:                  # noqa: BLE001
            self._degrade(f"{type(exc).__name__}: {exc}")

    def _degrade(self, reason: str) -> None:
        self._available = False
        self._reason = reason
        self.status.setText("Uygulama içi oynatıcı başlatılamadı; önizleme sistem "
                            "oynatıcısıyla açılır.")

    # ------------------------------------------------------------------ #
    @property
    def path(self) -> Path | None:
        return self._path

    def duration(self) -> float:
        return self._duration

    def load(self, path: str | Path, *, autoplay: bool = True,
             duration: float | None = None) -> bool:
        """Proxy'yi yükler; ``autoplay`` ise hemen oynatır."""
        path = Path(path)
        if not path.is_file():
            self.warning.setText(f"Önizleme dosyası bulunamadı: {path.name}")
            self.warning.setVisible(True)
            return False
        self._path = path
        self._duration = float(duration or self._duration or 0.0)
        self.warning.setVisible(False)
        self.status.setText("Önizleme hazır · %s" % path.name)
        self._ensure_player()
        if self._player is not None:
            self._player.stop()
            self._player.setSource(QUrl.fromLocalFile(str(path)))
            self._on_duration(int(self._duration * 1000))
            if autoplay:
                self.play()
            return True
        # Qt yok: sistem oynatıcısı
        self._open_external(path)
        return False

    def _open_external(self, path: Path) -> None:
        opened = False
        try:
            import os
            import sys

            from ..core import subproc

            if sys.platform.startswith("win"):
                os.startfile(str(path))          # noqa: S606 - Windows API
                opened = True
            elif sys.platform == "darwin":
                opened = subproc.detach(["open", str(path)])
            else:
                opened = subproc.detach(["xdg-open", str(path)])
        except Exception as exc:                  # noqa: BLE001
            self._reason = f"{type(exc).__name__}: {exc}"
        self._external = opened
        if opened:
            self.status.setText("Önizleme sistem oynatıcısında açıldı. Uygulama içinde "
                                "oynatma için Qt Multimedia gerekir.")
        else:
            self.warning.setText(
                "Önizleme oynatılamadı. Nedeni: "
                + (self._reason or "bu sistemde Qt Multimedia/ses aygıtı yok")
                + "\nDosyayı çıktı klasöründen elle açabilirsiniz.")
            self.warning.setVisible(True)
            self.playback_failed.emit("Önizleme oynatılamadı",
                                      self._reason or "Qt Multimedia yok")

    # ------------------------------------------------------------------ #
    def play(self) -> bool:
        self._ensure_player()
        if self._player is None:
            if self._path is not None:
                self._open_external(self._path)
            return False
        try:
            self._player.play()
            self._set_play_icon(True)
            return True
        except Exception as exc:                  # noqa: BLE001
            self.warning.setText(f"Oynatma başlatılamadı: {exc}")
            self.warning.setVisible(True)
            self.playback_failed.emit("Önizleme oynatılamadı", str(exc))
            return False

    def pause(self) -> None:
        if self._player is not None:
            self._player.pause()
        self._set_play_icon(False)

    def _set_play_icon(self, playing: bool) -> None:
        """Oynat/duraklat simgesi gömülü SVG'den gelir (glif karakteri yok)."""
        self.btn_play.setIcon(icons.icon("pause" if playing else "play"))
        self.btn_play.setIconSize(icons.icon_size(16))
        self.btn_play.setToolTip("Duraklat (Boşluk)" if playing else "Oynat (Boşluk)")

    def toggle(self) -> None:
        if self._player is None:
            return
        if self._player.playbackState() == self._player.PlaybackState.PlayingState:
            self.pause()
        else:
            self.play()

    def stop(self) -> None:
        if self._player is not None:
            self._player.stop()
        self._set_play_icon(False)
        self.surface.clear()
        self.seek.setValue(0)
        self.time_label.setText("0:00 / " + _fmt(self._duration))

    def seek_to(self, seconds: float) -> None:
        if self._player is not None:
            self._player.setPosition(int(max(0.0, seconds) * 1000))

    def set_muted(self, muted: bool) -> None:
        if self._audio is not None:
            self._audio.setMuted(bool(muted))
        self.mute_btn.setIcon(icons.icon("mute" if muted else "volume"))

    def is_playing(self) -> bool:
        if self._player is None:
            return False
        return self._player.playbackState() == self._player.PlaybackState.PlayingState

    # ------------------------------------------------------------------ #
    def _on_frame(self, frame) -> None:
        try:
            image = frame.toImage()
        except Exception:                         # noqa: BLE001
            return
        if image is None or image.isNull():
            return
        self.surface.set_image(image)

    def _on_position(self, position: int) -> None:
        if not self._user_seek:
            self.seek.blockSignals(True)
            self.seek.setValue(int(max(0.0, min(1.0, position / max(1.0, self._duration * 1000)))
                                    * 1000))
            self.seek.blockSignals(False)
        self.time_label.setText(f"{_fmt(position / 1000)} / {_fmt(self._duration)}")

    def _on_duration(self, duration_ms: int) -> None:
        if duration_ms > 0:
            self._duration = duration_ms / 1000.0
        self.time_label.setText("0:00 / " + _fmt(self._duration))

    def _on_state(self, state) -> None:
        playing = state == (self._player.PlaybackState.PlayingState
                            if self._player is not None else None)
        self._set_play_icon(bool(playing))

    def _on_media_status(self, status) -> None:
        if self._player is None:
            return
        if status == self._player.MediaStatus.EndOfMedia:
            if self.loop_btn.isChecked():
                self._player.setPosition(0)
                self._player.play()
            else:
                self._set_play_icon(False)

    def _on_error(self, *_args) -> None:
        message = ""
        try:
            message = self._player.errorString() if self._player is not None else ""
        except Exception:                         # noqa: BLE001
            pass
        self.warning.setText(f"Önizleme oynatılamadı: {message or 'bilinmeyen hata'}")
        self.warning.setVisible(True)

    def _on_seek_pressed(self) -> None:
        self._user_seek = True

    def _on_seek_released(self) -> None:
        self._user_seek = False
        seconds = self.seek.value() / 1000.0 * max(0.0, self._duration)
        self.seek_to(seconds)
        self.seek_requested.emit(seconds)

    def _on_speed(self, *_args) -> None:
        if self._player is not None:
            self._player.setPlaybackRate(float(self.speed_combo.currentData() or 1.0))

    def cleanup(self) -> None:
        if self._player is not None:
            try:
                self._player.stop()
                self._player.setSource(QUrl())
            except Exception:                     # noqa: BLE001
                pass


def _fmt(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


__all__ = ["VideoPreviewPlayer", "VideoSurface", "qt_multimedia_available"]
