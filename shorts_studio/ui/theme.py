"""Karanlık, kehribar vurgulu arayüz teması (QSS)."""
from __future__ import annotations

ACCENT = "#C9A227"
ACCENT_SOFT = "#8A6E1B"
BG = "#12110F"
SURFACE = "#1A1815"
SURFACE_2 = "#221F1A"
BORDER = "#332D24"
TEXT = "#EDE3D2"
MUTED = "#A2957F"
OK = "#6FBF73"
WARN = "#E0A83C"
ERROR = "#E0655A"

QSS = f"""
* {{
    font-family: "Segoe UI", "Inter", "Cantarell", sans-serif;
    font-size: 13px;
    color: {TEXT};
}}
QWidget {{ background-color: {BG}; }}
QMainWindow, QDialog {{ background-color: {BG}; }}

QGroupBox {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 10px;
    margin-top: 14px;
    padding: 10px 10px 8px 10px;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 6px;
    color: {ACCENT};
    letter-spacing: 0.4px;
}}

QLabel {{ background: transparent; }}
QLabel[role="hint"] {{ color: {MUTED}; font-size: 12px; }}
QLabel[role="section"] {{ color: {ACCENT}; font-weight: 600; }}
QLabel[role="status"] {{ color: {MUTED}; }}
QLabel[role="ok"] {{ color: {OK}; }}
QLabel[role="warn"] {{ color: {WARN}; }}
QLabel[role="error"] {{ color: {ERROR}; }}

QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background-color: {SURFACE_2};
    border: 1px solid {BORDER};
    border-radius: 7px;
    padding: 6px 8px;
    selection-background-color: {ACCENT_SOFT};
    selection-color: {TEXT};
}}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QComboBox:focus {{
    border: 1px solid {ACCENT};
}}
QLineEdit:disabled, QComboBox:disabled, QPlainTextEdit:disabled {{
    color: {MUTED};
    background-color: #17150F;
}}

QPushButton {{
    background-color: {SURFACE_2};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}}
QPushButton:hover {{ border-color: {ACCENT_SOFT}; background-color: #2A251D; }}
QPushButton:pressed {{ background-color: #1E1A14; }}
QPushButton:disabled {{ color: #6E6557; border-color: #2A251D; }}

QPushButton[accent="true"] {{
    background-color: {ACCENT};
    border-color: {ACCENT};
    color: #1A1405;
}}
QPushButton[accent="true"]:hover {{ background-color: #DCB63A; }}
QPushButton[accent="true"]:disabled {{ background-color: #5C4C15; color: #2C260F; border-color: #5C4C15; }}

QPushButton[danger="true"] {{ border-color: #5A2A24; color: #F0A79F; }}

QToolButton {{
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 4px;
    background: transparent;
}}
QToolButton:hover {{ background-color: {SURFACE_2}; border-color: {BORDER}; }}

QTabWidget::pane {{
    border: 1px solid {BORDER};
    border-radius: 10px;
    background-color: {SURFACE};
    top: -1px;
}}
QTabBar::tab {{
    background: {SURFACE_2};
    border: 1px solid {BORDER};
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    padding: 7px 16px;
    margin-right: 3px;
    color: {MUTED};
}}
QTabBar::tab:selected {{ background: {SURFACE}; color: {ACCENT}; }}

QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: {BG}; width: 11px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #3A342A; border-radius: 5px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: #4C4436; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar:horizontal {{ background: {BG}; height: 11px; }}
QScrollBar::handle:horizontal {{ background: #3A342A; border-radius: 5px; min-width: 28px; }}

QProgressBar {{
    background-color: {SURFACE_2};
    border: 1px solid {BORDER};
    border-radius: 8px;
    text-align: center;
    height: 20px;
    color: {TEXT};
}}
QProgressBar::chunk {{
    background-color: {ACCENT};
    border-radius: 7px;
}}

QSlider::groove:horizontal {{
    height: 5px;
    background: {BORDER};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{ background: {ACCENT_SOFT}; border-radius: 3px; }}
QSlider::handle:horizontal {{
    background: {ACCENT};
    width: 15px;
    margin: -6px 0;
    border-radius: 8px;
}}

QCheckBox, QRadioButton {{ spacing: 7px; background: transparent; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 15px; height: 15px;
    border: 1px solid {BORDER};
    background: {SURFACE_2};
}}
QCheckBox::indicator {{ border-radius: 4px; }}
QRadioButton::indicator {{ border-radius: 8px; }}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background: {ACCENT};
    border-color: {ACCENT};
}}
QCheckBox::indicator:checked {{
    image: url(__CHECK_ICON__);
}}
QRadioButton::indicator:checked {{
    border: 3px solid {SURFACE_2};
    background: {ACCENT};
}}

QListWidget, QTreeWidget, QTableWidget {{
    background-color: {SURFACE_2};
    border: 1px solid {BORDER};
    border-radius: 8px;
    alternate-background-color: #1D1A15;
}}
QListWidget::item {{ padding: 5px; border-radius: 5px; }}
QListWidget::item:selected {{ background-color: {ACCENT_SOFT}; color: {TEXT}; }}
QListWidget::item:hover {{ background-color: #2A251D; }}

QHeaderView::section {{
    background-color: {SURFACE};
    color: {MUTED};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 6px;
}}

QMenu {{ background-color: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 5px; }}
QMenu::item:selected {{ background-color: {ACCENT_SOFT}; }}

QStatusBar {{ background-color: {SURFACE}; border-top: 1px solid {BORDER}; color: {MUTED}; }}
QSplitter::handle {{ background: {BORDER}; }}
QToolTip {{
    background-color: #2A251D;
    color: {TEXT};
    border: 1px solid {ACCENT_SOFT};
    padding: 5px;
    border-radius: 5px;
}}
QFrame[role="card"] {{
    background-color: {SURFACE_2};
    border: 1px solid {BORDER};
    border-radius: 9px;
}}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
"""
