"""Muslim Studio giriş noktası.

Kullanım:
    python -m muslim_studio                    # arayüz
    python -m muslim_studio --selftest         # ortam/kurulum tanılaması (GUI açmadan)
    python -m muslim_studio --selftest --with-gui   # + Qt eklentilerini offscreen doğrula
    python -m muslim_studio --render-test      # gerçek video render smoke testi (CI)

Not: Bu modül hem ``-m`` ile hem de PyInstaller'ın paketlediği ``launcher.py``
üzerinden çalışabilir. Bu yüzden tüm importlar **mutlak** (absolute) yazılmıştır.
Paket içinde ``console=False`` olduğu için ``sys.stdout`` None olabilir; tüm
çıktılar ``_out()`` üzerinden güvenli biçimde yazılır.
"""
from __future__ import annotations

import argparse
import os
import sys
import traceback

# Script olarak çalıştırılırsa (``python muslim_studio/__main__.py`` veya PyInstaller
# tarafından kopyalanmış hâli) paket kökü sys.path'te olmayabilir. Ekleyelim ki
# mutlak importlar (``from muslim_studio...``) her iki durumda da çalışsın.
if __package__ in (None, ""):
    _ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _ROOT not in sys.path:
        sys.path.insert(0, _ROOT)


# Türkçe harflerin ASCII karşılıkları: Windows konsolu cp1252/cp437 ise
# çıktı yine okunabilir olur (UnicodeEncodeError yerine).
_TR_ASCII = str.maketrans({
    "ç": "c", "Ç": "C", "ğ": "g", "Ğ": "G", "ı": "i", "İ": "I",
    "ö": "o", "Ö": "O", "ş": "s", "Ş": "S", "ü": "u", "Ü": "U",
    "â": "a", "Â": "A", "î": "i", "Î": "I", "û": "u", "Û": "U",
    "—": "-", "–": "-", "→": "->", "✓": "[OK]", "✗": "[X]", "×": "x",
})


def _write_safe(stream, message: str) -> None:
    """Kodlama desteklemiyorsa önce ASCII'ye sadeleştirip yazar."""
    try:
        stream.write(message + "\n")
        stream.flush()
        return
    except (UnicodeEncodeError, ValueError):
        pass
    except OSError:
        return
    try:
        stream.write(message.translate(_TR_ASCII).encode("ascii", "replace").decode() + "\n")
        stream.flush()
    except (OSError, ValueError):
        pass


#: ``--log DOSYA`` ile açılan günlük akışları (GUI .exe'de konsol olmasa da yazar)
_LOG_STREAMS: list = []


def _out(message: str = "") -> None:
    """Konsol yoksa (GUI .exe, sys.stdout None) sessizce yut; varsa güvenle yaz.

    ``--log`` verildiyse aynı satır oraya da UTF-8 olarak yazılır: konsolsuz
    (``console=False``) exe'nin kendi kendine test çıktısı böylece okunabilir.
    """
    if sys.stdout is not None:
        _write_safe(sys.stdout, message)
    for stream in _LOG_STREAMS:
        try:
            stream.write(message + "\n")
            stream.flush()
        except (OSError, ValueError):
            pass


def _configure_environment() -> None:
    """Windows'ta görev çubuğu ikonu ve yüksek DPI ayarları."""
    if sys.platform.startswith("win"):
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MuslimStudio.App.1")
        except (AttributeError, OSError):
            pass
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")


def _handle_exception(exc_type, exc, tb) -> None:
    """Beklenmeyen hataları günlüğe ve kullanıcıya bildir (uygulama çökmesin)."""
    from muslim_studio import logging_setup

    text = "".join(traceback.format_exception(exc_type, exc, tb))
    try:
        logging_setup.get_logger("crash").critical("Yakalanmamış istisna:\n%s", text)
    except Exception:  # noqa: BLE001
        pass
    if sys.stderr is not None:          # konsolsuz exe'de None (köprü kurulu olsa da)
        try:
            sys.stderr.write(text)
        except (OSError, ValueError):
            pass
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox

        app = QApplication.instance()
        if app is not None:
            QMessageBox.critical(None, "Beklenmeyen hata",
                                 "Bir hata oluştu ama uygulama çalışmaya devam ediyor.\n\n"
                                 + text[-1500:])
    except Exception:  # noqa: BLE001
        pass


def run_selftest(with_gui: bool = False) -> int:
    """GUI olmadan temel ortam kontrolü: fontlar, FFmpeg, klasörler, (opsiyonel) Qt."""
    from muslim_studio.config import app_home, backgrounds_dir, config_path
    from muslim_studio.core.fonts import load_font
    from muslim_studio.core.writer import ffmpeg_info, resolve_ffmpeg

    ok = True
    _out("Muslim Studio — kendi kendini test")
    _out("=" * 52)

    # --- Fontlar (Türkçe glifler dahil) ---
    for family, weight in (("EB Garamond", "regular"), ("EB Garamond", "semibold"),
                           ("Cormorant Garamond", "regular")):
        path = font_path_for(family, weight)
        if not path:
            ok = False
        _out(f" {'✓' if path else '✗'} Font: {family} / {weight} → "
             f"{path.name if path else 'BULUNAMADI'}")
    try:
        font = load_font("EB Garamond", "regular", 48)
        width = float(font.getlength("İnşirah"))
        _out(f" ✓ Türkçe glif testi (İnşirah) genişlik: {width:.1f}px")
        if width < 40:
            ok = False
            _out(" ✗ Font metni çizemedi (glifler eksik olabilir)")
    except Exception as exc:  # noqa: BLE001
        ok = False
        _out(f" ✗ Font yüklenemedi: {exc}")

    # --- FFmpeg (imageio-ffmpeg ile gelir, paket içinde de bulunur) ---
    info = ffmpeg_info()
    _out(f" {'✓' if info['exists'] else '✗'} FFmpeg: {info['path']}")
    if info["version"]:
        _out(f"   {info['version'][:100]}")
    if not info["exists"]:
        ok = False
        alt = resolve_ffmpeg()
        _out(f"   Aranan diğer konum: {alt or 'yok'}")

    # --- Klasörler ---
    _out(f" ✓ Veri klasörü: {app_home()}")
    _out(f" ✓ Arka planlar: {backgrounds_dir()}")
    _out(f" ✓ Ayar dosyası: {config_path()}")

    # --- Python paketleri ---
    try:
        import PySide6

        _out(f" ✓ PySide6 {PySide6.__version__}")
    except ImportError:
        ok = False
        _out(" ✗ PySide6 kurulu değil")
    for mod in ("PIL", "numpy", "cv2", "requests", "imageio_ffmpeg"):
        try:
            __import__(mod)
            _out(f" ✓ {mod}")
        except ImportError:
            ok = False
            _out(f" ✗ {mod} eksik")

    # --- Müzik: yerleşik üretici (offline) ve kütüphane erişilebilir mi? ---
    try:
        import numpy as np

        from muslim_studio.core.music_builtin import generate_music
        from muslim_studio.core.music_library import music_dir
        from muslim_studio.core.music_model import MAQAMS, MusicSpec

        audio, sr = generate_music(MusicSpec(seed=1), 0.5)
        quiet = bool(np.isfinite(audio).all()) and audio.shape[1] == 2
        _out(f" {'✓' if quiet else '✗'} Müzik üreticisi: {audio.shape[0]} örnek @ {sr} Hz, "
             f"{len(MAQAMS)} makam")
        ok = ok and quiet
        _out(f" ✓ Müzik kütüphanesi: {music_dir()}")
    except Exception as exc:  # noqa: BLE001
        ok = False
        _out(f" ✗ Müzik üreticisi çalışmadı: {exc}")

    # --- Opsiyonel: Qt platform eklentisi gerçekten yükleniyor mu? ---
    if with_gui:
        gui_ok, detail = _check_qt_offscreen()
        ok = ok and gui_ok
        _out(f" {'✓' if gui_ok else '✗'} Qt arayüz (offscreen): {detail}")

    _out("=" * 52)
    _out("Sonuç: " + ("TÜM KONTROLLER GEÇTİ" if ok else "EKSİKLER VAR"))
    # Kodlamadan bağımsız işaret (Windows cp1252'de de bozulmaz):
    _out(f"SELFTEST_RESULT={'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def font_path_for(family: str, weight: str):
    """``fonts.font_path`` sarmalayıcısı (selftest okunabilirliği için)."""
    from muslim_studio.core.fonts import font_path

    return font_path(family, weight)


def _check_qt_offscreen() -> tuple[bool, str]:
    """QApplication'ı offscreen platformunda kurup bir pencere oluşturur.

    Bu, paketlenmiş exe'de Qt platform eklentisinin (qwindows/qoffscreen) ve
    yazı tipi motorunun gerçekten çalıştığını doğrular.
    """
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from PySide6.QtWidgets import QApplication, QLabel, QWidget

        app = QApplication.instance() or QApplication(["muslim_studio_selftest"])
        window = QWidget()
        label = QLabel("İnşirah Şüphesiz gölge çiçek", window)
        label.adjustSize()
        window.resize(320, 120)
        app.processEvents()
        text_ok = label.sizeHint().width() > 40
        window.deleteLater()
        return text_ok, f"platform={app.platformName()}, etiket genişliği={label.sizeHint().width()}px"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="muslim_studio", description="Muslim Studio")
    parser.add_argument("--selftest", action="store_true", help="ortam tanılaması yap ve çık")
    parser.add_argument("--with-gui", action="store_true",
                        help="--selftest ile birlikte Qt arayüzünü de (offscreen) doğrula")
    parser.add_argument("--version", action="store_true", help="sürümü yazdır")
    parser.add_argument("--render-test", action="store_true", dest="render_test",
                        help="gerçek uçtan uca render smoke testi yapıp çık (CI)")
    parser.add_argument("--render-out", metavar="KLASÖR", default="",
                        help="--render-test çıktı klasörü (boşsa geçici klasör)")
    parser.add_argument("--render-keep", action="store_true",
                        help="--render-test dosyalarını silme (hata ayıklama)")
    parser.add_argument("--log", metavar="DOSYA",
                        help="çıktıyı ayrıca bu dosyaya yaz (konsolsuz .exe için)")
    args, _unknown = parser.parse_known_args(argv)

    # Günlükçü + sys.stdout/sys.stderr köprüsü (konsolsuz exe'de None olabilir).
    from muslim_studio import logging_setup

    logging_setup.setup_logging(args.log)
    logging_setup.install_exception_hooks()
    if args.log:
        # --log dosyasına da yaz (günlükçü zaten aynı dosyaya yazıyor)
        try:
            _LOG_STREAMS.append(open(args.log, "a", encoding="utf-8"))  # noqa: SIM115
        except OSError:
            pass

    if args.version:
        from muslim_studio import APP_NAME, APP_VERSION

        _out(f"{APP_NAME} {APP_VERSION}")
        return 0
    if args.selftest:
        return run_selftest(with_gui=args.with_gui)
    if args.render_test:
        from muslim_studio.render_test import run_render_test

        return run_render_test(output_dir=args.render_out or None, keep=args.render_keep)

    try:
        return _run_gui()
    except BaseException as exc:  # noqa: BLE001 - çökme yerine açıklayıcı pencere
        detail = logging_setup.log_exception("Arayüz başlatılamadı", exc)
        logging_setup.show_error_dialog(
            "Muslim Studio — başlatma hatası",
            f"Arayüz başlatılamadı.\n\n{type(exc).__name__}: {exc}\n\n{detail[-1200:]}",
            logging_setup.current_log_path,
        )
        return 1


def _run_gui() -> int:
    """QApplication + ana pencere (hatalar ``main`` içinde yakalanır)."""
    _configure_environment()
    sys.excepthook = _handle_exception

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from muslim_studio import APP_NAME, APP_VERSION
    from muslim_studio.config import ASSETS_DIR
    from muslim_studio.ui import theme
    from muslim_studio.ui.main_window import MainWindow

    QApplication.setAttribute(Qt.AA_DontUseNativeMenuBar, False)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName("MuslimStudio")
    icon_path = ASSETS_DIR / "icon.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    check_icon = (ASSETS_DIR / "check.png").as_posix()
    # Gömülü Inter fontu + Apple tarzı tema (tek vurgu: altın)
    theme.CHECK_ICON = check_icon
    theme.apply(app)

    window = MainWindow()
    window.show()
    try:
        from muslim_studio import logging_setup

        logging_setup.get_logger("gui").info(
            "ana pencere açıldı (sürüm=%s, platform=%s)", APP_VERSION, app.platformName())
    except Exception:  # noqa: BLE001
        pass
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
