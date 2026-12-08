"""Shorts Studio giriş noktası.

Kullanım:
    python -m shorts_studio            # arayüz
    python -m shorts_studio --selftest # ortam/kurulum tanılaması (GUI açmadan)
"""
from __future__ import annotations

import argparse
import os
import sys
import traceback


def _configure_environment() -> None:
    """Windows'ta görev çubuğu ikonu ve yüksek DPI ayarları."""
    if sys.platform.startswith("win"):
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ShortsStudio.App.1")
        except (AttributeError, OSError):
            pass
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")


def _excepthook(exc_type, exc, tb) -> None:
    """Beklenmeyen hataları kullanıcıya kutu olarak göster (uygulama çökmesin)."""
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    print(text, file=sys.stderr)
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox

        app = QApplication.instance()
        if app is not None:
            QMessageBox.critical(None, "Beklenmeyen hata",
                                 "Bir hata oluştu ama uygulama çalışmaya devam ediyor.\n\n"
                                 + text[-1500:])
    except Exception:  # pragma: no cover
        pass


def run_selftest() -> int:
    """GUI olmadan temel ortam kontrolü: fontlar, FFmpeg, klasörler."""
    from .config import app_home, backgrounds_dir, config_path
    from .core.fonts import font_path, load_font
    from .core.writer import ffmpeg_info

    ok = True
    print("Shorts Studio — kendi kendini test")
    print("=" * 52)
    for family, weight in (("EB Garamond", "regular"), ("EB Garamond", "semibold"),
                           ("Cormorant Garamond", "regular")):
        path = font_path(family, weight)
        status = "✓" if path else "✗"
        if not path:
            ok = False
        print(f" {status} Font: {family} / {weight} → {path.name if path else 'BULUNAMADI'}")
    try:
        font = load_font("EB Garamond", "regular", 48)
        width = font.getlength("İnşirah")
        print(f" ✓ Türkçe glif testi (İnşirah) genişlik: {width:.1f}px")
        if width < 40:
            ok = False
            print(" ✗ Font metni çizemedi (glifler eksik olabilir)")
    except Exception as exc:  # noqa: BLE001
        ok = False
        print(f" ✗ Font yüklenemedi: {exc}")

    info = ffmpeg_info()
    print(f" {'✓' if info['exists'] else '✗'} FFmpeg: {info['path']}")
    print(f"   {info['version']}")
    if not info["exists"]:
        ok = False
    print(f" ✓ Veri klasörü: {app_home()}")
    print(f" ✓ Arka planlar: {backgrounds_dir()}")
    print(f" ✓ Ayar dosyası: {config_path()}")
    try:
        import PySide6  # noqa: F401  (varlık kontrolü)

        assert PySide6.__version__
        print(f" ✓ PySide6 {PySide6.__version__}")
    except ImportError:
        ok = False
        print(" ✗ PySide6 kurulu değil")
    for mod in ("PIL", "numpy", "cv2", "requests", "imageio_ffmpeg"):
        try:
            __import__(mod)
            print(f" ✓ {mod}")
        except ImportError:
            ok = False
            print(f" ✗ {mod} eksik")
    print("=" * 52)
    print("Sonuç:", "TÜM KONTROLLER GEÇTİ" if ok else "EKSİKLER VAR")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shorts_studio", description="Shorts Studio")
    parser.add_argument("--selftest", action="store_true", help="ortam tanılaması yap ve çık")
    parser.add_argument("--version", action="store_true", help="sürümü yazdır")
    args, _unknown = parser.parse_known_args(argv)

    if args.version:
        from . import APP_NAME, APP_VERSION

        print(f"{APP_NAME} {APP_VERSION}")
        return 0
    if args.selftest:
        return run_selftest()

    _configure_environment()
    sys.excepthook = _excepthook

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from . import APP_NAME, APP_VERSION
    from .config import ASSETS_DIR
    from .ui.main_window import MainWindow
    from .ui.theme import QSS

    QApplication.setAttribute(Qt.AA_DontUseNativeMenuBar, False)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName("ShortsStudio")
    icon_path = ASSETS_DIR / "icon.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    check_icon = (ASSETS_DIR / "check.png").as_posix()
    app.setStyleSheet(QSS.replace("__CHECK_ICON__", check_icon))

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
