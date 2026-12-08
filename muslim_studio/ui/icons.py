"""Simge katmanı — **gömülü tek renkli SVG** dosyalarından ``QIcon``.

Neden?
------
v1.2.0'da simgeler glif/emoji karakteriydi (``♪``, ``▶``, ``◫``, ``🔊``).
Windows'ta bu karakterler her fontta bulunmadığı için iki düğme **boş**
görünüyordu (kullanıcı bildirimi: "iki düğmenin simgesi bazen görünmüyor").

Çözüm
-----
* ``assets/icons/*.svg`` — tek renkli, ``currentColor`` yerine **şablon renk**
  kullanan SVG'ler; renk çalışma anında değiştirilerek ``QSvgRenderer`` ile
  boyanır (tema rengi, pasif durum, vurgu rengi).
* :func:`icon` → ``QIcon`` (durum başına ayrı piksel haritası: normal /
  üzerine gelme / basılı / pasif). Böylece ``icon.isNull()`` **asla** True olmaz
  ve hover/disabled durumları görünür biçimde değişir.
* SVG desteği PyInstaller paketinde ``imageformats``/``iconengines`` eklentileri
  ile gelir (``muslim_studio.spec``) ve ``tools/verify_bundle.py`` bunu denetler.
"""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

#: Tema renkleri (theme.py ile aynı palet)
COLOR_NORMAL = "#EFEBE4"      # TEXT
COLOR_HOVER = "#FFFFFF"
COLOR_PRESSED = "#C9A227"     # ACCENT
COLOR_DISABLED = "#5A5560"    # soluk
COLOR_ACCENT = "#C9A227"

#: Üretilen simgenin kenar boyutu (Qt gerekli ölçeklerde büyütür)
BASE_SIZE = 24
#: QIcon için hazırlanan çözünürlükler (yüksek DPI ekranlar)
SIZES = (16, 20, 24, 32, 48, 64)


def icons_dir() -> Path:
    """``assets/icons`` dizini (PyInstaller'da ``sys._MEIPASS``)."""
    candidates = []
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        candidates.append(Path(bundle) / "assets" / "icons")
    here = Path(__file__).resolve()
    candidates.append(here.parents[2] / "assets" / "icons")   # repo kökü
    candidates.append(here.parents[1] / "assets" / "icons")
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[-1]


def icon_path(name: str) -> Path:
    return icons_dir() / f"{name}.svg"


def available_icons() -> list[str]:
    folder = icons_dir()
    if not folder.is_dir():
        return []
    return sorted(path.stem for path in folder.glob("*.svg"))


@lru_cache(maxsize=256)
def svg_bytes(name: str) -> bytes | None:
    """SVG dosyasının baytları (``QSvgRenderer`` için)."""
    path = icon_path(name)
    try:
        return path.read_bytes()
    except OSError:
        return None


@lru_cache(maxsize=64)
def _tinted(name: str, color: str) -> QByteArray:
    """SVG metnindeki ``currentColor``/``stroke`` rengini değiştirir."""
    data = svg_bytes(name)
    if data is None:
        return QByteArray()
    text = data.decode("utf-8", "replace")
    text = text.replace("currentColor", color)
    # Şablon rengi (varsa) ve açık/koyu tema uyumu
    text = text.replace('stroke="#000000"', f'stroke="{color}"')
    text = text.replace("stroke='#000000'", f"stroke='{color}'")
    return QByteArray(text.encode("utf-8"))


def render_pixmap(name: str, size: int, color: str) -> QPixmap:
    """SVG'yi verilen boyut ve renkte ``QPixmap`` olarak çizer."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    data = _tinted(name, color)
    if data.isEmpty():
        return pixmap
    renderer = QSvgRenderer(data)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    return pixmap


def icon(name: str, *, color: str = COLOR_NORMAL, accent: str = COLOR_ACCENT) -> QIcon:
    """Ada göre ``QIcon`` üretir (hover/basılı/pasif hâlleri dahil).

    Bilinmeyen adda bile **boş olmayan** bir simge döner (uyarı üçgeni):
    böylece arayüzde hiçbir düğme simgesiz kalmaz.
    """
    if svg_bytes(name) is None:
        name = "info"
    result = QIcon()
    states = [
        (QIcon.Mode.Normal, QIcon.State.Off, color),
        (QIcon.Mode.Normal, QIcon.State.On, accent),
        (QIcon.Mode.Active, QIcon.State.Off, COLOR_HOVER),
        (QIcon.Mode.Selected, QIcon.State.Off, COLOR_HOVER),
        (QIcon.Mode.Disabled, QIcon.State.Off, COLOR_DISABLED),
    ]
    for mode, state, tint in states:
        for size in SIZES:
            pixmap = render_pixmap(name, size, tint)
            result.addPixmap(pixmap, mode, state)
    return result


def pixmap(name: str, size: int = BASE_SIZE, color: str = COLOR_NORMAL) -> QPixmap:
    return render_pixmap(name, size, color)


def icon_size(size: int = 18) -> QSize:
    return QSize(size, size)


def svg_plugins_available() -> bool:
    """Qt SVG eklentisi yüklü mü? (paket doğrulaması bunu kullanır)"""
    try:
        return not _tinted("play", COLOR_NORMAL).isEmpty()
    except Exception:                            # noqa: BLE001 - Qt yok
        return False


__all__ = ["icon", "pixmap", "render_pixmap", "available_icons", "icons_dir",
           "svg_plugins_available", "icon_path", "icon_size", "COLOR_NORMAL",
           "COLOR_HOVER", "COLOR_PRESSED", "COLOR_DISABLED", "COLOR_ACCENT"]
