"""Apple tarzı sade arayüz: renkler, tipografi, QSS, gömülü Inter fontu.

Tasarım ilkeleri (v1.1.0):
  * **Tek vurgu rengi**: altın (#C9A227) — başka renkli aksan yok.
  * Geniş boşluklar, 10–12 px yuvarlak köşeler, ince (1 px) ayırıcılar.
  * Yarı saydam yüzeyler (``rgba``), yumuşak durum geçişleri.
  * Tipografi: **Inter** (SIL OFL, gömülü) — Windows'ta Segoe UI yerine geçer;
    Türkçe glifler (İ ı ş ğ ç ö ü â î û) tam desteklidir.
  * Yalnızca gerçekten kullanılan widget'lar biçimlendirilir; gereksiz çerçeve yok.
"""
from __future__ import annotations

import sys
from pathlib import Path

ACCENT = "#C9A227"
ACCENT_HOVER = "#DDB33A"
ACCENT_PRESSED = "#A98A1F"
ACCENT_SOFT = "#8A6E1B"

BG = "#111013"
SIDEBAR = "#16151A"
SURFACE = "#1B1A20"
SURFACE_2 = "#232129"
SURFACE_3 = "#2B2833"
BORDER = "#2E2B36"
BORDER_SOFT = "#262430"
TEXT = "#EFEBE4"
TEXT_2 = "#C7C1B8"
MUTED = "#8E8894"
OK = "#5FBF7F"
WARN = "#E0A83C"
ERROR = "#E0655A"

#: Trafik ışığı renkleri (macOS)
LIGHT_CLOSE = "#FF5F57"
LIGHT_MIN = "#FEBC2E"
LIGHT_MAX = "#28C840"
LIGHT_INACTIVE = "#3A3844"

#: Köşe yarıçapı ölçeği
RADIUS = 11
RADIUS_SM = 8

#: Gömülü UI fontu
UI_FONT_FAMILY = "Inter"
_FONT_FILE = "InterVariable.ttf"

QSS = f"""
/*
 * Muslim Studio — sade, Apple tarzı koyu tema.
 * Tek vurgu rengi: altın. Tüm renkler yukarıdaki sabitlerden gelir.
 */
QWidget {{
    font-family: "{UI_FONT_FAMILY}", "Segoe UI", "Helvetica Neue", sans-serif;
    font-size: 13px;
    color: {TEXT};
    background-color: transparent;
}}
#RootWindow, #RootFrame {{
    background-color: {BG};
    border: 1px solid {BORDER_SOFT};
    border-radius: 12px;
}}
QMainWindow, QDialog {{
    background-color: {BG};
}}

/* ---------------- kenar çubuğu ---------------- */
#Sidebar {{
    background-color: {SIDEBAR};
    border-right: 1px solid {BORDER_SOFT};
    border-top-left-radius: 12px;
    border-bottom-left-radius: 12px;
}}
#SidebarTitle {{
    font-size: 15px;
    font-weight: 600;
    color: {TEXT};
    padding: 2px 0 0 0;
}}
#SidebarSubtitle {{ color: {MUTED}; font-size: 11px; }}

QPushButton#NavItem {{
    background: transparent;
    border: none;
    border-radius: {RADIUS_SM}px;
    padding: 9px 12px;
    text-align: left;
    color: {TEXT_2};
    font-size: 13px;
    font-weight: 500;
    text-align: left;
}}
QPushButton#NavItem:hover {{ background-color: rgba(255, 255, 255, 0.055); color: {TEXT}; }}
QPushButton#NavItem:checked {{
    background-color: rgba(201, 162, 39, 0.16);
    color: {ACCENT};
    font-weight: 600;
}}

/* ---------------- paneller / kartlar ---------------- */
QGroupBox {{
    background-color: rgba(255, 255, 255, 0.022);
    border: 1px solid {BORDER_SOFT};
    border-radius: {RADIUS}px;
    margin-top: 18px;
    padding: 14px 12px 10px 12px;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 6px;
    color: {MUTED};
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.6px;
}}
QFrame#Card {{
    background-color: rgba(255, 255, 255, 0.022);
    border: 1px solid {BORDER_SOFT};
    border-radius: {RADIUS}px;
}}
QFrame#Divider {{ background-color: {BORDER_SOFT}; max-height: 1px; border: none; }}

QLabel {{ background: transparent; }}
QLabel[role="hint"] {{ color: {MUTED}; font-size: 12px; }}
QLabel[role="section"] {{ color: {TEXT}; font-weight: 600; font-size: 14px; }}
QLabel[role="caption"] {{ color: {MUTED}; font-size: 11px; letter-spacing: 0.4px; }}
QLabel[role="status"] {{ color: {MUTED}; }}
QLabel[role="ok"] {{ color: {OK}; }}
QLabel[role="warn"] {{ color: {WARN}; }}
QLabel[role="error"] {{ color: {ERROR}; }}
QLabel[role="hero"] {{ font-size: 20px; font-weight: 600; }}

/* ---------------- girdiler ---------------- */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background-color: {SURFACE_2};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_SM}px;
    padding: 7px 10px;
    selection-background-color: {ACCENT_SOFT};
    selection-color: {TEXT};
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus,
QDoubleSpinBox:focus, QComboBox:focus {{ border: 1px solid {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background-color: {SURFACE_3};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_SM}px;
    padding: 4px;
    selection-background-color: rgba(201, 162, 39, 0.22);
    outline: none;
}}

/* ---------------- düğmeler ---------------- */
QPushButton {{
    background-color: rgba(255, 255, 255, 0.05);
    border: 1px solid {BORDER};
    border-radius: {RADIUS_SM}px;
    padding: 8px 16px;
    min-height: 20px;
    color: {TEXT};
    font-weight: 500;
}}
QPushButton:hover {{ background-color: rgba(255, 255, 255, 0.085); border-color: #3A3644; }}
QPushButton:pressed {{ background-color: rgba(255, 255, 255, 0.03); }}
QPushButton:disabled {{ color: #6B6672; background-color: rgba(255, 255, 255, 0.02); }}
QPushButton[accent="true"] {{
    background-color: {ACCENT};
    border: 1px solid {ACCENT};
    color: #17140C;
    font-weight: 600;
}}
QPushButton[accent="true"]:hover {{ background-color: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton[accent="true"]:pressed {{ background-color: {ACCENT_PRESSED}; }}
QPushButton[accent="true"]:disabled {{ background-color: #4A4023; color: #9A9384; border-color: #4A4023; }}
QPushButton[danger="true"] {{ color: {ERROR}; border-color: rgba(224, 101, 90, 0.35); }}
QPushButton[danger="true"]:hover {{ background-color: rgba(224, 101, 90, 0.12); }}
QPushButton[flat="true"] {{
    background: transparent; border: none; color: {TEXT_2}; padding: 6px 10px;
}}
QPushButton[flat="true"]:hover {{ background-color: rgba(255, 255, 255, 0.06); color: {TEXT}; }}

/* Ana Render düğmesi */
QPushButton#RenderButton {{
    background-color: {ACCENT};
    border: none;
    border-radius: 12px;
    color: #17140C;
    font-size: 15px;
    font-weight: 700;
    padding: 13px 20px;
    letter-spacing: 0.3px;
}}
QPushButton#RenderButton:hover {{ background-color: {ACCENT_HOVER}; }}
QPushButton#RenderButton:pressed {{ background-color: {ACCENT_PRESSED}; }}
QPushButton#RenderButton:disabled {{ background-color: #4A4023; color: #9A9384; }}

QToolButton {{
    background: transparent;
    border: none;
    border-radius: {RADIUS_SM}px;
    padding: 5px 8px;
    color: {TEXT_2};
}}
QToolButton:hover {{ background-color: rgba(255, 255, 255, 0.07); color: {TEXT}; }}

/* ---------------- sekmeler / segmentli kontrol ---------------- */
QTabWidget::pane {{ border: none; background: transparent; top: -1px; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{
    background: transparent;
    border: none;
    padding: 9px 16px;
    margin-right: 4px;
    color: {MUTED};
    border-radius: {RADIUS_SM}px;
    font-weight: 500;
}}
QTabBar::tab:hover {{ color: {TEXT_2}; background-color: rgba(255, 255, 255, 0.04); }}
QTabBar::tab:selected {{ color: {TEXT}; background-color: rgba(255, 255, 255, 0.08); font-weight: 600; }}

/* ---------------- listeler ---------------- */
QListWidget, QListView, QTreeWidget {{
    background-color: {SURFACE};
    border: 1px solid {BORDER_SOFT};
    border-radius: {RADIUS_SM}px;
    padding: 4px;
    outline: none;
}}
QListWidget::item {{ padding: 7px 8px; border-radius: {RADIUS_SM}px; }}
QListWidget::item:hover {{ background-color: rgba(255, 255, 255, 0.05); }}
QListWidget::item:selected {{ background-color: rgba(201, 162, 39, 0.18); color: {TEXT}; }}

/* ---------------- kaydırıcılar ---------------- */
QSlider::groove:horizontal {{
    height: 4px; background: {SURFACE_3}; border-radius: 2px;
}}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: {TEXT}; width: 14px; height: 14px; margin: -6px 0;
    border-radius: 7px; border: 1px solid rgba(0, 0, 0, 0.3);
}}
QSlider::handle:horizontal:hover {{ background: #FFFFFF; }}
QProgressBar {{
    background-color: {SURFACE_2}; border: none; border-radius: 5px;
    min-height: 8px; max-height: 8px;
    text-align: center; color: {TEXT}; font-size: 10px;
}}
QProgressBar::chunk {{ background-color: {ACCENT}; border-radius: 5px; }}

/* ---------------- onay kutuları / radyolar ---------------- */
QCheckBox, QRadioButton {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 16px; height: 16px; border-radius: 4px;
    border: 1px solid #4A4654; background: {SURFACE_2};
}}
QRadioButton::indicator {{ border-radius: 8px; }}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background-color: {ACCENT}; border-color: {ACCENT};
}}

/* ---------------- kaydırma çubukları (sade) ---------------- */
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{
    background: rgba(255, 255, 255, 0.14); border-radius: 4px; min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{ background: rgba(255, 255, 255, 0.22); }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{
    background: rgba(255, 255, 255, 0.14); border-radius: 4px; min-width: 28px;
}}

/* ---------------- menü / ipucu ---------------- */
QMenu {{
    background-color: {SURFACE_3}; border: 1px solid {BORDER};
    border-radius: {RADIUS_SM}px; padding: 6px;
}}
QMenu::item {{ padding: 7px 20px 7px 14px; border-radius: 6px; }}
QMenu::item:selected {{ background-color: rgba(201, 162, 39, 0.2); }}
QToolTip {{
    background-color: {SURFACE_3}; color: {TEXT}; border: 1px solid {BORDER};
    border-radius: 6px; padding: 6px 8px;
}}
QSplitter::handle {{ background: transparent; width: 1px; }}
"""


# --------------------------------------------------------------------------- #
# Font
# --------------------------------------------------------------------------- #
def ui_font_path() -> Path | None:
    """Gömülü Inter dosyasını bulur (paket içinde ``assets/fonts``)."""
    from muslim_studio.config import app_home, bundle_dir

    roots = [bundle_dir() / "assets" / "fonts",
             Path(__file__).resolve().parent.parent.parent / "assets" / "fonts",
             app_home() / "assets" / "fonts"]
    for root in roots:
        candidate = root / _FONT_FILE
        if candidate.is_file():
            return candidate
    return None


def register_fonts() -> str:
    """Inter'i Qt'ye kaydeder; kullanılan aile adını döndürür.

    Kayıt başarısızsa sessizce sistem fontuna düşer (Segoe UI) — arayüz yine
    açılır, yalnızca tipografi değişir.
    """
    try:
        from PySide6.QtGui import QFontDatabase
    except Exception:                             # noqa: BLE001
        return "Segoe UI"
    path = ui_font_path()
    if path is None:
        return "Segoe UI"
    try:
        if not getattr(register_fonts, "_done", False):
            font_id = QFontDatabase.addApplicationFont(str(path))
            families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
            register_fonts._done = True            # type: ignore[attr-defined]
            if families:
                # Değişken (variable) font: aile adı "Inter" olarak gelir
                name = families[0]
                register_fonts._family = name      # type: ignore[attr-defined]
            else:
                register_fonts._family = "Segoe UI"   # type: ignore[attr-defined]
    except Exception:                             # noqa: BLE001
        return "Segoe UI"
    return getattr(register_fonts, "_family", "Segoe UI")


def platform_qss() -> str:
    """Platforma özel ek kurallar (Windows'ta gölge/kenarlık yok)."""
    if sys.platform.startswith("win"):
        return ""
    return ""


#: Onay işareti PNG'si (``__CHECK_ICON__`` yer tutucusuna yazılır)
CHECK_ICON = ""


def apply(app) -> str:
    """Temayı uygular ve kullanılan font ailesini döndürür.

    Gömülü Inter, Qt'de **"Inter Variable"** adıyla kayıtlıdır (değişken font).
    QSS'te "Inter" yazmak sessizce Segoe UI'ye düşerdi; bu yüzden aile adını
    çalışma zamanında yerine koyuyoruz.
    """
    family = register_fonts()
    if family and family != UI_FONT_FAMILY and not family.startswith("Segoe"):
        qss = QSS.replace(f'font-family: "{UI_FONT_FAMILY}"',
                          f'font-family: "{family}"')
    else:
        qss = QSS.replace(f'"{UI_FONT_FAMILY}", ', "")
    try:
        from PySide6.QtGui import QFont

        app.setFont(QFont(family, 10))
    except Exception:                             # noqa: BLE001
        pass
    combined = qss + platform_qss()
    if CHECK_ICON:
        combined = combined.replace("__CHECK_ICON__", CHECK_ICON.replace("\\", "/"))
    app.setStyleSheet(combined)
    return family
